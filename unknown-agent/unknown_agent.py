#!/usr/bin/env python3
"""Unknown ◈ — a personal AI agent for Termux, controlled from Telegram.

Run:  python unknown_agent.py      (or ./run.sh to auto-restart and keep the phone awake)
"""
from __future__ import annotations

import asyncio
import base64
import logging
import re
import sys

from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatAction, ParseMode
from telegram.error import BadRequest, TelegramError
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler,
                          filters)

import config
import memory
import persona
import providers
import scheduler
from brain import Brain
from tg_format import send_reply
from tools import ToolContext

logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
for noisy in ("httpx", "httpx2", "telegram.ext.Updater"):
    logging.getLogger(noisy).setLevel(logging.WARNING)
log = logging.getLogger("unknown")

brain: Brain | None = None
restart_requested = False

COMMANDS = [
    ("new", "fresh session (Unknown saves what matters first)"),
    ("model", "switch AI provider / model"),
    ("memory", "what Unknown remembers about you"),
    ("skills", "skills Unknown taught itself"),
    ("reminders", "scheduled reminders & tasks"),
    ("files", "files Unknown made"),
    ("status", "provider, model, usage"),
    ("restart", "restart the agent"),
    ("help", "what Unknown can do"),
]

HELP = """◈ <b>Unknown</b> — your agent in the shadows

Just talk to me, in any language 💬 I can:
🧠 remember you, your projects and how you talk
📦 download repos & work on code
🌐 search the web, read pages, grab photos & videos
📝 make files — md, html, pdf, code — and send them here
🖼️ send photos, albums, videos, music
⏰ remind you & run tasks on a schedule
🖥️ run anything in Termux
🔁 learn from mistakes and write my own skills

Send me photos, files or voice notes too 🎤

/model — pick the brain (Claude, GPT, Gemini, Grok, DeepSeek…)
/new · /memory · /skills · /reminders · /files · /status"""


# ── helpers ──────────────────────────────────────────────────────────────────

def is_allowed(update: Update) -> bool:
    user = update.effective_user
    return bool(user and user.id in config.ALLOWED_USER_IDS)


async def guard(update: Update) -> bool:
    if is_allowed(update):
        return True
    user = update.effective_user
    if update.effective_message:
        await update.effective_message.reply_text(
            f"◈ I don't know you 👀\n\nYour Telegram id is {user.id if user else '?'} — if this is your bot, "
            f"add it to ALLOWED_USER_IDS in .env and restart me.")
    log.warning("blocked message from user %s", user.id if user else None)
    return False


async def keep_typing(bot, chat_id: int, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await bot.send_chat_action(chat_id, ChatAction.TYPING)
        except TelegramError:
            pass
        try:
            await asyncio.wait_for(stop.wait(), 4.5)
        except asyncio.TimeoutError:
            pass


async def run_agent(bot, chat_id: int, content, log_text: str | None, message_id: int | None = None) -> None:
    lock = brain.locks[chat_id]
    if lock.locked() and message_id:
        await bot.send_message(chat_id, "⏳ still on the last thing — this one's next in line.")
    async with lock:
        stop = asyncio.Event()
        typing = asyncio.create_task(keep_typing(bot, chat_id, stop))
        status = {"msg": None, "lines": []}

        async def on_progress(notes: list[str], calls: list[str]) -> None:
            for note in notes[-1:]:
                status["lines"].append("💭 " + " ".join(note.split())[:160])
            status["lines"].extend("⚡ " + c for c in calls)
            text = "◈ working…\n" + "\n".join(status["lines"][-8:])
            if status["msg"] is None:
                status["msg"] = await bot.send_message(chat_id, text, disable_web_page_preview=True)
            else:
                try:
                    await status["msg"].edit_text(text, disable_web_page_preview=True)
                except BadRequest:
                    pass

        try:
            reply = await brain.run_turn(chat_id, content, ToolContext(bot, chat_id, message_id), on_progress, log_text)
        except providers.ProviderError as e:
            reply = f"⚠️ {e}\n\nSay “continue” to retry, or switch brains with /model."
        except Exception as e:
            log.exception("turn failed")
            reply = f"💥 something broke: `{type(e).__name__}: {str(e)[:300]}`\nSay “continue” to retry."
        finally:
            stop.set()
            await typing
        if status["msg"] is not None:
            try:
                await status["msg"].delete()
            except TelegramError:
                pass
        await send_reply(bot, chat_id, reply)


def reply_context(msg) -> str:
    """If the user replied to a message, include what it said."""
    r = msg.reply_to_message
    if not r:
        return ""
    who = "your earlier message" if r.from_user and r.from_user.is_bot else "this message"
    quoted = (r.text or r.caption or ("[a photo]" if r.photo else "[a file]" if r.document else "[media]"))[:1500]
    return f"[replying to {who}: «{quoted}»]\n"


# ── message handlers ─────────────────────────────────────────────────────────

async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    msg = update.effective_message
    await run_agent(context.bot, msg.chat_id, reply_context(msg) + msg.text, msg.text, msg.message_id)


async def on_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    msg = update.effective_message
    tg_file = await msg.photo[-1].get_file()  # largest size
    data = bytes(await tg_file.download_as_bytearray())
    path = config.WORKSPACE / "inbox" / f"photo_{msg.message_id}.jpg"
    path.write_bytes(data)
    caption = msg.caption or "(no caption — look at it and respond naturally)"
    content = [
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                     "data": base64.standard_b64encode(data).decode()}},
        {"type": "text", "text": f"{reply_context(msg)}[photo saved at {path}]\n{caption}"},
    ]
    await run_agent(context.bot, msg.chat_id, content, f"[photo] {msg.caption or ''}", msg.message_id)


async def _save_attachment(msg, attachment, default_name: str):
    if attachment.file_size and attachment.file_size > 20 * 1024 * 1024:
        await msg.reply_text("😕 Telegram only lets bots download files up to 20 MB.")
        return None
    name = re.sub(r"[^\w.\- ]+", "_", getattr(attachment, "file_name", None) or default_name)
    path = config.WORKSPACE / "inbox" / name
    tg_file = await attachment.get_file()
    await tg_file.download_to_drive(path)
    return path


async def on_document(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    msg = update.effective_message
    path = await _save_attachment(msg, msg.document, f"file_{msg.message_id}")
    if path:
        text = (f"{reply_context(msg)}[the user sent a file: {path} ({path.stat().st_size} bytes, "
                f"{msg.document.mime_type or 'unknown type'})]\n{msg.caption or 'Take a look at it.'}")
        await run_agent(context.bot, msg.chat_id, text, f"[file {path.name}] {msg.caption or ''}", msg.message_id)


async def on_video(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    msg = update.effective_message
    media = msg.video or msg.video_note or msg.animation
    path = await _save_attachment(msg, media, f"video_{msg.message_id}.mp4")
    if path:
        text = f"{reply_context(msg)}[the user sent a video: {path}]\n{msg.caption or 'Take a look.'}"
        await run_agent(context.bot, msg.chat_id, text, f"[video] {msg.caption or ''}", msg.message_id)


async def on_voice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    msg = update.effective_message
    media = msg.voice or msg.audio
    path = await _save_attachment(msg, media, f"voice_{msg.message_id}.ogg")
    if not path:
        return
    await context.bot.send_chat_action(msg.chat_id, ChatAction.TYPING)
    transcript = await providers.transcribe(path)
    if transcript:
        text = f"{reply_context(msg)}[🎤 voice message, transcribed]: {transcript}"
        log_text = f"[voice] {transcript}"
    else:
        text = (f"{reply_context(msg)}[🎤 the user sent audio saved at {path}. No speech-to-text key is set "
                f"(GROQ_API_KEY or OPENAI_API_KEY) — tell them, or try another way.]")
        log_text = "[voice]"
    await run_agent(context.bot, msg.chat_id, text, log_text, msg.message_id)


async def on_sticker(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    msg = update.effective_message
    emoji = msg.sticker.emoji or "🙂"
    await run_agent(context.bot, msg.chat_id, f"[the user sent a sticker: {emoji}]", f"[sticker {emoji}]",
                    msg.message_id)


async def on_location(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    msg = update.effective_message
    loc = msg.location
    text = f"[the user shared a location: lat {loc.latitude}, lon {loc.longitude}]"
    await run_agent(context.bot, msg.chat_id, text, text, msg.message_id)


# ── commands ─────────────────────────────────────────────────────────────────

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    await update.effective_message.reply_text(HELP, parse_mode=ParseMode.HTML)


async def cmd_new(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    chat_id = update.effective_chat.id
    async with brain.locks[chat_id]:
        if config.REFLECT_ON_NEW:
            note = await context.bot.send_message(chat_id, "🧠 reflecting before I forget…")
            try:
                summary = await brain.reflect(chat_id, ToolContext(context.bot, chat_id))
            except Exception as e:
                log.exception("reflection failed")
                summary = f"(reflection failed: {type(e).__name__})"
            try:
                await note.delete()
            except TelegramError:
                pass
            if summary:
                await send_reply(context.bot, chat_id, f"💾 {summary}")
        brain.reset(chat_id)
    await update.effective_message.reply_text("◈ fresh session ✨ I still remember what matters.")


def _provider_keyboard(chat_id: int) -> InlineKeyboardMarkup:
    try:
        current = brain.current(chat_id)[0]
    except providers.ProviderError:
        current = None
    buttons = [InlineKeyboardButton(("✅ " if n == current else "") + c.label, callback_data=f"p:{n}")
               for n, c in brain.configs.items()]
    return InlineKeyboardMarkup([buttons[i:i + 2] for i in range(0, len(buttons), 2)])


async def cmd_model(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    chat_id = update.effective_chat.id
    if not brain.configs:
        await update.effective_message.reply_text("⚠️ No providers configured. Add an API key to .env and /restart.")
        return
    if context.args:  # /model openai gpt-x
        name = context.args[0].lower()
        if name not in brain.configs:
            await update.effective_message.reply_text(
                f"Unknown provider. Configured: {', '.join(brain.configs)}")
            return
        model = brain.set_model(chat_id, name, context.args[1] if len(context.args) > 1 else None)
        await update.effective_message.reply_text(f"🧠 now thinking with {brain.configs[name].label} · {model}")
        return
    name, model = brain.current(chat_id)
    await update.effective_message.reply_text(
        f"🧠 current brain: <b>{brain.configs[name].label}</b> · <code>{model}</code>\n\nPick a provider:",
        parse_mode=ParseMode.HTML, reply_markup=_provider_keyboard(chat_id))


async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not is_allowed(update):
        await query.answer("not for you 👀")
        return
    await query.answer()
    chat_id = query.message.chat_id
    kind, _, value = query.data.partition(":")
    if kind == "p":  # provider picked → show its models
        name = value
        cfg = brain.configs.get(name)
        if cfg is None:
            return
        await query.edit_message_text(f"🔎 loading {cfg.label} models…")
        try:
            models = await brain.client(name).list_models()
        except Exception as e:
            log.warning("listing models for %s failed: %s", name, e)
            models = []
        if cfg.model and cfg.model in models:
            models.remove(cfg.model)
        models = ([cfg.model] if cfg.model else []) + sorted(models, reverse=True)
        context.chat_data["models"] = (name, models[:40])
        rows = [[InlineKeyboardButton(("⭐ " if i == 0 and cfg.model else "") + m[:60], callback_data=f"m:{i}")]
                for i, m in enumerate(models[:40])]
        rows.append([InlineKeyboardButton("⬅️ back", callback_data="b:")])
        more = f"\n(showing 40 of {len(models)} — or type /model {name} &lt;model-id&gt;)" if len(models) > 40 else ""
        await query.edit_message_text(f"<b>{cfg.label}</b> — pick a model:{more}", parse_mode=ParseMode.HTML,
                                      reply_markup=InlineKeyboardMarkup(rows))
    elif kind == "m":
        name, models = context.chat_data.get("models", (None, []))
        if name is None or not value.isdigit() or int(value) >= len(models):
            await query.edit_message_text("⌛ that menu expired — send /model again")
            return
        model = brain.set_model(chat_id, name, models[int(value)])
        await query.edit_message_text(f"🧠 now thinking with <b>{brain.configs[name].label}</b> · <code>{model}</code>",
                                      parse_mode=ParseMode.HTML)
    elif kind == "b":
        await query.edit_message_text("Pick a provider:", reply_markup=_provider_keyboard(chat_id))


async def cmd_memory(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    text = (f"👤 **About you**\n{memory.snapshot('user')}\n\n🗣️ **How you talk**\n{memory.snapshot('style')}\n\n"
            f"🧠 **Memory**\n{memory.snapshot('memory')}\n\n🔁 **Lessons**\n{memory.snapshot('lessons')}")
    await send_reply(context.bot, update.effective_chat.id, text)


async def cmd_skills(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    skills = memory.list_skills()
    text = "\n".join(f"🛠️ `{n}` — {d}" for n, d in skills) or "No skills yet — I write them as I learn 🌱"
    await send_reply(context.bot, update.effective_chat.id, text)


async def cmd_reminders(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    chat_id = update.effective_chat.id
    if context.args and context.args[0] == "cancel" and len(context.args) > 1:
        text = scheduler.cancel(chat_id, context.args[1])
    else:
        text = "⏰ " + scheduler.list_for(chat_id) + "\n\n(/reminders cancel <id> to remove one)"
    await send_reply(context.bot, chat_id, text)


async def cmd_files(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    folder = config.WORKSPACE / "files"
    files = sorted((p for p in folder.rglob("*") if p.is_file()), key=lambda p: p.stat().st_mtime, reverse=True)
    lines = [f"📄 `{p.relative_to(folder)}` ({p.stat().st_size // 1024} KB)" for p in files[:30]]
    await send_reply(context.bot, update.effective_chat.id,
                     "\n".join(lines) or "Nothing yet — ask me to make something ✨")


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    chat_id = update.effective_chat.id
    try:
        name, model = brain.current(chat_id)
        brain_line = f"{brain.configs[name].label} · `{model}`"
    except providers.ProviderError as e:
        brain_line = str(e)
    s = brain.session(chat_id)
    u = brain.last_usage.get(chat_id, {})
    text = (f"◈ **status**\n🧠 {brain_line} · effort `{config.EFFORT}`\n"
            f"🔌 providers: {', '.join(brain.configs) or 'none'}\n"
            f"💬 session: {s.user_turns()} turns, {len(s.messages)} messages\n"
            f"🔢 last call — in: {u.get('input_tokens', '–')}, cached: {u.get('cache_read_input_tokens', '–')}, "
            f"out: {u.get('output_tokens', '–')}\n"
            f"💾 memory {len(memory.entries('memory'))} · you {len(memory.entries('user'))} · "
            f"style {len(memory.entries('style'))} · lessons {len(memory.entries('lessons'))} · "
            f"skills {len(memory.list_skills())}")
    await send_reply(context.bot, chat_id, text)


async def cmd_restart(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    global restart_requested
    if not await guard(update):
        return
    restart_requested = True
    await update.effective_message.reply_text("🔄 restarting… (needs ./run.sh to come back up)")
    context.application.stop_running()


# ── scheduler loop ───────────────────────────────────────────────────────────

async def scheduler_loop(app: Application) -> None:
    while True:
        await asyncio.sleep(20)
        try:
            for item in scheduler.pop_due():
                chat_id = item["chat_id"]
                if item.get("mode") == "task":
                    prompt = (f"[⏰ scheduled task #{item['id']} is due now — do it and send the result. "
                              f"Instruction: {item['text']}]")
                    asyncio.create_task(run_agent(app.bot, chat_id, prompt, f"[scheduled task] {item['text']}"))
                else:
                    await send_reply(app.bot, chat_id, f"⏰ **Reminder:** {item['text']}")
        except Exception:
            log.exception("scheduler tick failed")


async def post_init(app: Application) -> None:
    await app.bot.set_my_commands([BotCommand(c, d) for c, d in COMMANDS])
    me = await app.bot.get_me()
    app.bot_data["scheduler"] = asyncio.create_task(scheduler_loop(app))
    providers_line = ", ".join(brain.configs) or "NONE — add an API key to .env"
    log.info("Unknown is online as @%s · providers: %s · default: %s", me.username, providers_line, brain.default)


def main() -> None:
    global brain
    config.ensure_dirs()
    print(persona.BANNER)
    if not config.TELEGRAM_TOKEN:
        sys.exit("◈ TELEGRAM_BOT_TOKEN is missing. Copy .env.example to .env and fill it in.")
    if not config.ALLOWED_USER_IDS:
        log.warning("ALLOWED_USER_IDS is empty: I'll only reply with people's ids until you set it.")
    brain = Brain()
    if not brain.configs:
        log.warning("No AI provider keys found in .env — the bot will start but can't think yet.")

    app = (Application.builder().token(config.TELEGRAM_TOKEN).concurrent_updates(True)
           .post_init(post_init).build())
    app.add_handler(CommandHandler(["start", "help"], cmd_start))
    app.add_handler(CommandHandler("new", cmd_new))
    app.add_handler(CommandHandler("model", cmd_model))
    app.add_handler(CommandHandler("memory", cmd_memory))
    app.add_handler(CommandHandler("skills", cmd_skills))
    app.add_handler(CommandHandler("reminders", cmd_reminders))
    app.add_handler(CommandHandler("files", cmd_files))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("restart", cmd_restart))
    app.add_handler(CallbackQueryHandler(on_button))
    app.add_handler(MessageHandler(filters.PHOTO, on_photo))
    app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, on_voice))
    app.add_handler(MessageHandler(filters.VIDEO | filters.VIDEO_NOTE | filters.ANIMATION, on_video))
    app.add_handler(MessageHandler(filters.Document.ALL, on_document))
    app.add_handler(MessageHandler(filters.Sticker.ALL, on_sticker))
    app.add_handler(MessageHandler(filters.LOCATION, on_location))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.run_polling(allowed_updates=Update.ALL_TYPES)

    if restart_requested:
        sys.exit(config.RESTART_EXIT_CODE)


if __name__ == "__main__":
    main()
