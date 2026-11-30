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

from telegram import BotCommand, Update
from telegram.constants import ChatAction, ParseMode
from telegram.error import BadRequest, TelegramError
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

import config
import memory
import persona
import tg_format
from brain import Brain
from tools import ToolContext

logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpx2").setLevel(logging.WARNING)
log = logging.getLogger("unknown")

brain: Brain | None = None
restart_requested = False

COMMANDS = [
    ("new", "end this session (Unknown reflects & saves what matters) and start fresh"),
    ("memory", "show what Unknown remembers"),
    ("skills", "list skills Unknown taught itself"),
    ("files", "list generated files"),
    ("status", "model, session size, token usage"),
    ("restart", "restart the agent (after updating its code)"),
    ("help", "what Unknown can do"),
]

HELP = """◈ <b>Unknown</b>

Talk to me like a person. I can:
• remember things across sessions
• download repos and work on them
• run commands in Termux
• search the web and read pages
• create files (md, html, code…) and send them here
• learn from mistakes and write my own skills

Send me photos or files too — they land in my inbox.

/new — fresh session (I save what matters first)
/memory · /skills · /files · /status · /restart"""


# ── helpers ──────────────────────────────────────────────────────────────────

async def guard(update: Update) -> bool:
    user = update.effective_user
    if user and user.id in config.ALLOWED_USER_IDS:
        return True
    if update.effective_message:
        await update.effective_message.reply_text(
            f"◈ I don't know you.\n\nYour Telegram id is {user.id if user else '?'} — if this is your bot, "
            f"add it to ALLOWED_USER_IDS in .env and restart me.")
    log.warning("blocked message from user %s", user.id if user else None)
    return False


async def send_reply(bot, chat_id: int, text: str) -> None:
    for chunk in tg_format.split_markdown(text):
        try:
            await bot.send_message(chat_id, tg_format.to_html(chunk), parse_mode=ParseMode.HTML,
                                   disable_web_page_preview=True)
        except BadRequest:  # formatting Telegram didn't like → plain text
            await bot.send_message(chat_id, chunk, disable_web_page_preview=True)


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


async def run_agent(update: Update, context: ContextTypes.DEFAULT_TYPE, content, log_text: str) -> None:
    chat_id = update.effective_chat.id
    lock = brain.locks[chat_id]
    if lock.locked():
        await update.effective_message.reply_text("◈ still on the last thing — this is next in line.")
    async with lock:
        stop = asyncio.Event()
        typing = asyncio.create_task(keep_typing(context.bot, chat_id, stop))
        status = {"msg": None, "lines": []}

        async def on_progress(notes: list[str], calls: list[str]) -> None:
            for note in notes[-1:]:
                status["lines"].append("› " + " ".join(note.split())[:160])
            status["lines"].extend("→ " + c for c in calls)
            text = "◈ working…\n" + "\n".join(status["lines"][-8:])
            if status["msg"] is None:
                status["msg"] = await context.bot.send_message(chat_id, text, disable_web_page_preview=True)
            else:
                try:
                    await status["msg"].edit_text(text, disable_web_page_preview=True)
                except BadRequest:
                    pass

        try:
            reply = await brain.run_turn(chat_id, content, ToolContext(context.bot, chat_id), on_progress, log_text)
        except Exception as e:
            log.exception("turn failed")
            reply = f"◈ something broke: `{type(e).__name__}: {str(e)[:300]}`\nSay “continue” to retry."
        finally:
            stop.set()
            await typing
        if status["msg"] is not None:
            try:
                await status["msg"].delete()
            except TelegramError:
                pass
        await send_reply(context.bot, chat_id, reply)


# ── message handlers ─────────────────────────────────────────────────────────

async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    text = update.effective_message.text
    await run_agent(update, context, text, text)


async def on_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    msg = update.effective_message
    photo = msg.photo[-1]  # largest size
    tg_file = await photo.get_file()
    data = bytes(await tg_file.download_as_bytearray())
    path = config.WORKSPACE / "inbox" / f"photo_{msg.message_id}.jpg"
    path.write_bytes(data)
    caption = msg.caption or "(no caption — look at it and respond naturally)"
    content = [
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                     "data": base64.standard_b64encode(data).decode()}},
        {"type": "text", "text": f"[photo saved at {path}]\n{caption}"},
    ]
    await run_agent(update, context, content, f"[photo] {msg.caption or ''}")


async def on_document(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    msg = update.effective_message
    doc = msg.document
    if doc.file_size and doc.file_size > 20 * 1024 * 1024:
        await msg.reply_text("◈ Telegram only lets bots download files up to 20 MB.")
        return
    name = re.sub(r"[^\w.\- ]+", "_", doc.file_name or f"file_{msg.message_id}")
    path = config.WORKSPACE / "inbox" / name
    tg_file = await doc.get_file()
    await tg_file.download_to_drive(path)
    text = (f"[the user sent a file: {path} ({path.stat().st_size} bytes, {doc.mime_type or 'unknown type'})]\n"
            f"{msg.caption or 'Take a look at it.'}")
    await run_agent(update, context, text, f"[file {name}] {msg.caption or ''}")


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
            note = await context.bot.send_message(chat_id, "◈ reflecting before I forget…")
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
                await send_reply(context.bot, chat_id, f"◈ saved: {summary}")
        brain.reset(chat_id)
    await update.effective_message.reply_text("◈ fresh session. I still remember what matters.")


async def cmd_memory(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    text = (f"**About you**\n{memory.snapshot('user')}\n\n**Memory**\n{memory.snapshot('memory')}\n\n"
            f"**Lessons**\n{memory.snapshot('lessons')}")
    await send_reply(context.bot, update.effective_chat.id, text)


async def cmd_skills(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    skills = memory.list_skills()
    text = "\n".join(f"• `{n}` — {d}" for n, d in skills) or "No skills yet. I write them as I learn."
    await send_reply(context.bot, update.effective_chat.id, text)


async def cmd_files(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    folder = config.WORKSPACE / "files"
    files = sorted((p for p in folder.rglob("*") if p.is_file()), key=lambda p: p.stat().st_mtime, reverse=True)
    lines = [f"• `{p.relative_to(folder)}` ({p.stat().st_size // 1024} KB)" for p in files[:30]]
    await send_reply(context.bot, update.effective_chat.id,
                     "\n".join(lines) or "Nothing yet. Ask me to make something.")


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await guard(update):
        return
    chat_id = update.effective_chat.id
    s = brain.session(chat_id)
    u = brain.last_usage.get(chat_id, {})
    text = (f"◈ **status**\nmodel: `{config.MODEL}` · effort: `{config.EFFORT}`\n"
            f"session messages: {len(s.messages)}\n"
            f"last call tokens — in: {u.get('input_tokens', '–')}, cached: {u.get('cache_read_input_tokens', '–')}, "
            f"out: {u.get('output_tokens', '–')}\n"
            f"memory: {len(memory.entries('memory'))} · about you: {len(memory.entries('user'))} · "
            f"lessons: {len(memory.entries('lessons'))} · skills: {len(memory.list_skills())}")
    await send_reply(context.bot, chat_id, text)


async def cmd_restart(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    global restart_requested
    if not await guard(update):
        return
    restart_requested = True
    await update.effective_message.reply_text("◈ restarting… (needs ./run.sh to come back up)")
    context.application.stop_running()


async def post_init(app: Application) -> None:
    await app.bot.set_my_commands([BotCommand(c, d) for c, d in COMMANDS])
    me = await app.bot.get_me()
    log.info("Unknown is online as @%s", me.username)


def main() -> None:
    global brain
    config.ensure_dirs()
    print(persona.BANNER)
    if not config.TELEGRAM_TOKEN:
        sys.exit("◈ TELEGRAM_BOT_TOKEN is missing. Copy .env.example to .env and fill it in.")
    if not config.ALLOWED_USER_IDS:
        log.warning("ALLOWED_USER_IDS is empty: I'll only reply with people's ids until you set it.")
    brain = Brain()

    app = (Application.builder().token(config.TELEGRAM_TOKEN).concurrent_updates(True)
           .post_init(post_init).build())
    app.add_handler(CommandHandler(["start", "help"], cmd_start))
    app.add_handler(CommandHandler("new", cmd_new))
    app.add_handler(CommandHandler("memory", cmd_memory))
    app.add_handler(CommandHandler("skills", cmd_skills))
    app.add_handler(CommandHandler("files", cmd_files))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("restart", cmd_restart))
    app.add_handler(MessageHandler(filters.PHOTO, on_photo))
    app.add_handler(MessageHandler(filters.Document.ALL, on_document))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.run_polling(allowed_updates=Update.ALL_TYPES)

    if restart_requested:
        sys.exit(config.RESTART_EXIT_CODE)


if __name__ == "__main__":
    main()
