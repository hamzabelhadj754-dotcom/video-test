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
    ("use", "quick switch: /use claude · gpt · free · groq…"),
    ("model", "pick provider & model with buttons"),
    ("providers", "all providers & how to add them"),
    ("keys", "your API keys (masked)"),
    ("addkey", "/addkey provider KEY — add API key(s)"),
    ("alias", "save the current model as a shortcut"),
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

🧠 <b>Brains</b> (switch any time, history stays):
/use — quick switch: <code>/use claude</code> · <code>/use gpt</code> · <code>/use free</code> · <code>/use groq</code>
/model — pick a provider, then a model, with buttons
/providers — all 25+ providers · /keys — your keys
/addkey <code>provider KEY</code> — add keys (several = auto-rotation)
/alias <code>name</code> — save the current model as a shortcut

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


def _current_line(chat_id: int) -> str:
    try:
        name, model = brain.current(chat_id)
        return f"🧠 <b>{brain.configs[name].label}</b> · <code>{model}</code>"
    except providers.ProviderError as e:
        return f"⚠️ {e}"


async def _switch(chat_id: int, name: str, model: str | None) -> str:
    model = brain.set_model(chat_id, name, model)
    return f"🧠 switched to <b>{brain.configs[name].label}</b> · <code>{model}</code> ✅"


async def _model_menu(name: str, chat_id: int, chat_data: dict) -> tuple[str, InlineKeyboardMarkup]:
    """Suggested models (that still exist) first, then the provider's live list."""
    cfg = brain.configs[name]
    try:
        live = await brain.client(name).list_models()
    except Exception as e:
        log.warning("listing models for %s failed: %s", name, e)
        live = []
    suggested = providers.SUGGESTED.get(name, [])
    if live:
        top = [m for m in [cfg.model] + suggested if m and (m in live or m in ("openrouter/free", "openrouter/auto"))]
    else:
        top = [m for m in [cfg.model] + suggested if m]
    top = list(dict.fromkeys(top))
    rest = [m for m in sorted(live, reverse=True) if m not in top]
    models = top + rest
    try:
        current_model = brain.current(chat_id)[1] if brain.current(chat_id)[0] == name else None
    except providers.ProviderError:
        current_model = None
    chat_data["models"] = (name, models[:60])
    rows = []
    for i, m in enumerate(models[:60]):
        mark = "✅ " if m == current_model else ("⭐ " if m in top else "")
        rows.append([InlineKeyboardButton(f"{mark}{m}"[:64], callback_data=f"m:{i}")])
    rows.append([InlineKeyboardButton("⬅️ providers", callback_data="b:")])
    note = "" if live else "\n(couldn't load the live list — showing suggestions)"
    more = f"\n(showing 60 of {len(models)} — or type <code>/use {name} model-id</code>)" if len(models) > 60 else ""
    return f"<b>{cfg.label}</b> — pick a model (⭐ = suggested):{note}{more}", InlineKeyboardMarkup(rows)


async def cmd_model(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/model → provider buttons · /model <provider> → its models · /model <provider> <model> → switch."""
    if not await guard(update):
        return
    chat_id = update.effective_chat.id
    msg = update.effective_message
    if not brain.configs:
        await msg.reply_text("⚠️ No providers yet. Add one: /addkey openrouter YOUR_KEY  (see /providers)")
        return
    if len(context.args) >= 2:
        await cmd_use(update, context)
        return
    if len(context.args) == 1:
        name = context.args[0].lower()
        if name not in brain.configs:
            await msg.reply_text(f"No provider '{name}' configured. Configured: {', '.join(brain.configs)}")
            return
        loading = await msg.reply_text("🔎 loading models…")
        text, kb = await _model_menu(name, chat_id, context.chat_data)
        await loading.edit_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)
        return
    await msg.reply_text(f"{_current_line(chat_id)}\n\nPick a provider:", parse_mode=ParseMode.HTML,
                         reply_markup=_provider_keyboard(chat_id))


async def cmd_use(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/use claude · /use gpt · /use free · /use groq llama-3.3-70b-versatile · /use <model-id>"""
    if not await guard(update):
        return
    chat_id = update.effective_chat.id
    msg = update.effective_message
    if not context.args:
        aliases = brain.available_aliases()
        if not aliases:
            await msg.reply_text("⚠️ No providers yet. Add one: /addkey openrouter YOUR_KEY  (see /providers)")
            return
        try:
            cur = brain.current(chat_id)
        except providers.ProviderError:
            cur = None
        buttons = [InlineKeyboardButton(("✅ " if (n, m) == cur else "") + f"{alias} · {m.split('/')[-1]}"[:60],
                                        callback_data=f"u:{alias}"[:64])
                   for alias, (n, m) in aliases.items()]
        await msg.reply_text(f"{_current_line(chat_id)}\n\n⚡ Quick switch:", parse_mode=ParseMode.HTML,
                             reply_markup=InlineKeyboardMarkup([buttons[i:i + 2] for i in range(0, len(buttons), 2)]))
        return
    try:
        name, model = brain.resolve(chat_id, context.args)
    except (ValueError, providers.ProviderError) as e:
        await msg.reply_text(f"⚠️ {e}")
        return
    await msg.reply_text(await _switch(chat_id, name, model), parse_mode=ParseMode.HTML)


async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not is_allowed(update):
        await query.answer("not for you 👀")
        return
    await query.answer()
    chat_id = query.message.chat_id
    kind, _, value = query.data.partition(":")
    if kind == "p" and value in brain.configs:  # provider picked → its models
        await query.edit_message_text(f"🔎 loading {brain.configs[value].label} models…")
        text, kb = await _model_menu(value, chat_id, context.chat_data)
        await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)
    elif kind == "m":
        name, models = context.chat_data.get("models", (None, []))
        if name not in brain.configs or not value.isdigit() or int(value) >= len(models):
            await query.edit_message_text("⌛ that menu expired — send /model again")
            return
        await query.edit_message_text(await _switch(chat_id, name, models[int(value)]), parse_mode=ParseMode.HTML)
    elif kind == "u":
        target = brain.available_aliases().get(value)
        if not target:
            await query.edit_message_text("⌛ that shortcut is gone — send /use again")
            return
        await query.edit_message_text(await _switch(chat_id, *target), parse_mode=ParseMode.HTML)
    elif kind == "b":
        await query.edit_message_text(f"{_current_line(chat_id)}\n\nPick a provider:", parse_mode=ParseMode.HTML,
                                      reply_markup=_provider_keyboard(chat_id))


async def cmd_alias(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/alias → list · /alias work → save current model as 'work' · /alias fast groq model-id · /alias del work"""
    if not await guard(update):
        return
    chat_id = update.effective_chat.id
    args = context.args
    if not args:
        mine = brain.user_aliases()
        lines = [f"• <code>/use {a}</code> → {n} · <code>{m}</code>" for a, (n, m) in mine.items()]
        builtin = ", ".join(sorted(a for a in brain.available_aliases() if a not in mine))
        text = ("⭐ <b>your shortcuts</b>\n" + ("\n".join(lines) or "none yet — /alias work saves the current model") +
                f"\n\n⚡ <b>built-in</b>: {builtin or 'add a provider first'}")
        await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML)
        return
    if args[0] == "del" and len(args) > 1:
        ok = brain.delete_alias(args[1])
        await update.effective_message.reply_text("🗑️ removed" if ok else "no such shortcut")
        return
    alias = args[0].lower()
    try:
        name, model = brain.resolve(chat_id, args[1:]) if len(args) > 1 else brain.current(chat_id)
    except (ValueError, providers.ProviderError) as e:
        await update.effective_message.reply_text(f"⚠️ {e}")
        return
    brain.save_alias(alias, name, model)
    await update.effective_message.reply_text(f"⭐ saved: <code>/use {alias}</code> → {brain.configs[name].label} · "
                                              f"<code>{model}</code>", parse_mode=ParseMode.HTML)


# ── keys & providers from Telegram ───────────────────────────────────────────

async def _delete_secret_message(update: Update) -> None:
    try:
        await update.effective_message.delete()
    except TelegramError:
        await update.effective_chat.send_message("⚠️ I couldn't delete your message with the key — delete it yourself.")


async def cmd_providers(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    lines = []
    for name, p in providers.PRESETS.items():
        if name in brain.configs:
            n = len(brain.configs[name].api_keys)
            lines.append(f"✅ <b>{p['label']}</b> <code>{name}</code>" + (f" · {n} key{'s' * (n > 1)}" if n else ""))
        elif p.get("keyless"):
            lines.append(f"⚙️ {p['label']} <code>{name}</code> · set {p.get('enable_env')} in .env")
        else:
            extra = f" + set {p['needs_env']} in .env" if p.get("needs_env") else ""
            lines.append(f"➕ {p['label']} <code>{name}</code> · {providers.SIGNUP.get(name, '')}{extra}")
    for c in providers.custom_providers():
        lines.append(f"🔧 <b>{c['name']}</b> · {c['base_url']} · <code>{c['model']}</code>")
    text = ("🔌 <b>Providers</b>\n" + "\n".join(lines) +
            "\n\nAdd a key: <code>/addkey nvidia nvapi-…</code> (several keys: separate with spaces)\n"
            "Your own endpoint: <code>/addprovider name https://host/v1 model-id [key]</code>")
    await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML, disable_web_page_preview=True)


async def cmd_keys(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    saved = providers.stored_keys()
    lines = []
    for name, cfg in brain.configs.items():
        if not cfg.api_keys:
            continue
        parts = [f"{i + 1}. {providers.mask(k)}{' (telegram)' if k in saved.get(name, []) else ' (.env)'}"
                 for i, k in enumerate(cfg.api_keys)]
        lines.append(f"🔑 <b>{name}</b>: " + ", ".join(parts))
    text = "\n".join(lines) or "No keys yet."
    text += "\n\n<code>/addkey provider KEY [KEY2 …]</code> · <code>/delkey provider [number|all]</code>"
    await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML)


async def cmd_addkey(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    args = context.args
    if len(args) < 2:
        await update.effective_message.reply_text("Usage: /addkey <provider> <key> [more keys…]\nProviders: /providers")
        return
    await _delete_secret_message(update)
    name = args[0].lower()
    known = set(providers.PRESETS) | {c["name"] for c in providers.custom_providers()}
    if name not in known:
        await update.effective_chat.send_message(f"⚠️ unknown provider '{name}' — see /providers")
        return
    added = providers.add_keys(name, args[1:])
    brain.reload()
    chat = update.effective_chat
    if name not in brain.configs:
        await chat.send_message(f"🔑 saved, but {name} also needs settings in .env (see /providers).")
        return
    status = await chat.send_message(f"🔑 saved {added} key(s) for {brain.configs[name].label} — testing…")
    try:
        models = await brain.client(name).list_models()
        check = f"✅ works — {len(models)} models available"
    except Exception as e:
        check = f"⚠️ couldn't verify ({type(e).__name__}) — it may still work for chatting"
    alias = next((a for a, (n, _) in brain.available_aliases().items() if n == name), name)
    await status.edit_text(f"🔑 {brain.configs[name].label}: {added} key(s) added · {check}\n"
                           f"Switch with /use {alias} or pick a model with /model {name}")


async def cmd_delkey(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    args = context.args
    if not args:
        await update.effective_message.reply_text("Usage: /delkey <provider> [number|all]  (numbers from /keys)")
        return
    name = args[0].lower()
    which = args[1] if len(args) > 1 else "all"
    saved = providers.stored_keys().get(name, [])
    if which.isdigit() and name in brain.configs:  # number from /keys → position among telegram-saved keys
        key = brain.configs[name].api_keys[int(which) - 1] if int(which) <= len(brain.configs[name].api_keys) else ""
        which = str(saved.index(key) + 1) if key in saved else "x"
    removed = providers.remove_keys(name, which)
    brain.reload()
    note = "" if removed else " (keys from .env can only be removed by editing .env)"
    await update.effective_message.reply_text(f"🗑️ removed {removed} key(s) from {name}{note}")


async def cmd_addprovider(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    args = context.args
    if len(args) < 3 or not args[1].startswith("http"):
        await update.effective_message.reply_text(
            "Usage: /addprovider <name> <base_url> <model> [key]\n"
            "e.g. /addprovider lmstudio http://192.168.1.20:1234/v1 qwen2.5-coder-14b")
        return
    name = re.sub(r"[^a-z0-9-]", "-", args[0].lower())
    if name in providers.PRESETS:
        await update.effective_message.reply_text("That name is taken by a built-in provider — pick another.")
        return
    if len(args) > 3:
        await _delete_secret_message(update)
    providers.add_custom_provider(name, args[1], args[2], args[3] if len(args) > 3 else "")
    brain.reload()
    await update.effective_chat.send_message(f"🔧 added {name} → {args[1]} · {args[2]}\nSwitch with /use {name}")


async def cmd_delprovider(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    if not context.args:
        await update.effective_message.reply_text("Usage: /delprovider <name>  (custom providers only)")
        return
    ok = providers.remove_custom_provider(context.args[0].lower())
    brain.reload()
    await update.effective_message.reply_text("🗑️ removed" if ok else "no custom provider with that name")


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
        log.warning("No AI provider keys yet — add one in .env or from Telegram: /addkey <provider> <key>")

    app = (Application.builder().token(config.TELEGRAM_TOKEN).concurrent_updates(True)
           .post_init(post_init).build())
    app.add_handler(CommandHandler(["start", "help"], cmd_start))
    app.add_handler(CommandHandler("new", cmd_new))
    app.add_handler(CommandHandler(["model", "models"], cmd_model))
    app.add_handler(CommandHandler(["use", "switch"], cmd_use))
    app.add_handler(CommandHandler("alias", cmd_alias))
    app.add_handler(CommandHandler("providers", cmd_providers))
    app.add_handler(CommandHandler("keys", cmd_keys))
    app.add_handler(CommandHandler("addkey", cmd_addkey))
    app.add_handler(CommandHandler("delkey", cmd_delkey))
    app.add_handler(CommandHandler("addprovider", cmd_addprovider))
    app.add_handler(CommandHandler("delprovider", cmd_delprovider))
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
