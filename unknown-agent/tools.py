"""Unknown's tools: definitions sent to Claude + the code that runs them on the phone."""
from __future__ import annotations

import asyncio
import os
import re
import shutil
import signal
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import config
import memory
import providers
import scheduler
import tg_format
import web

MAX_OUTPUT = 12000          # characters of tool output returned to the model
TELEGRAM_FILE_LIMIT = 50 * 1024 * 1024


@dataclass
class ToolContext:
    bot: Any                      # telegram.Bot (None during tests)
    chat_id: int
    message_id: int | None = None # the user's message (for reactions)
    allow_send: bool = True


def _tool(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {
        "name": name,
        "description": description,
        "input_schema": {"type": "object", "properties": properties, "required": required,
                         "additionalProperties": False},
        # Stream large inputs (whole files) as they're generated; inputs are validated in validate().
        "eager_input_streaming": True,
    }


S = {"type": "string"}
I = {"type": "integer"}

CORE_TOOLS = [
    _tool("memory",
          "Save, update or delete a long-term memory that persists across sessions. target='user' for facts about "
          "the user (name, life, likes); 'style' for HOW they talk and like replies (language/dialect, slang, emoji "
          "use, length, tone); 'memory' for projects, environment, decisions. add: needs text. replace: needs "
          "old_text (a unique substring of the entry) and text. remove: needs old_text.",
          {"action": {"type": "string", "enum": ["add", "replace", "remove"]},
           "target": {"type": "string", "enum": ["user", "style", "memory"]},
           "text": S, "old_text": S},
          ["action", "target"]),
    _tool("search_history",
          "Search past conversations (logs), memory files and skills for lines containing all the given words.",
          {"query": S}, ["query"]),
    _tool("learn_lesson",
          "Record a short lesson about how to work better (a fix that worked, a user correction, a pitfall). "
          "Lessons are loaded into every future session.",
          {"lesson": S}, ["lesson"]),
    _tool("save_skill",
          "Create or update a reusable skill: a markdown procedure (steps, commands, gotchas) for a task you may "
          "repeat. Saving with an existing name overwrites it.",
          {"name": {"type": "string", "description": "short-kebab-name"},
           "description": {"type": "string", "description": "one line: when to use this skill"},
           "content": {"type": "string", "description": "the full markdown procedure"}},
          ["name", "description", "content"]),
    _tool("read_skill", "Read one of your saved skills.", {"name": S}, ["name"]),
    _tool("run_shell",
          "Run a bash command in Termux. Default cwd is the workspace. Returns exit code and combined output "
          "(truncated if long). Don't run interactive programs or servers that never exit.",
          {"command": S, "timeout": {"type": "integer", "description": "seconds, default 120, max 900"},
           "cwd": S},
          ["command"]),
    _tool("clone_repo",
          "Download a git repository into workspace/repos (or update it if already there). Accepts a full URL "
          "or GitHub shorthand 'owner/name'. Returns the repo layout and README start.",
          {"url": S, "name": {"type": "string", "description": "optional folder name"}},
          ["url"]),
    _tool("list_files", "List files in a directory (2 levels deep, skips .git and node_modules).",
          {"path": {"type": "string", "description": "default: workspace"}}, []),
    _tool("read_file", "Read a text file with line numbers.",
          {"path": S, "start_line": I, "max_lines": {"type": "integer", "description": "default 400"}},
          ["path"]),
    _tool("write_file",
          "Create or overwrite a file (any text: markdown, HTML, code…). Relative paths go in the workspace. "
          "Use mode='append' to build a very large file in parts.",
          {"path": S, "content": S, "mode": {"type": "string", "enum": ["overwrite", "append"]}},
          ["path", "content"]),
    _tool("edit_file",
          "Replace one exact occurrence of old_text with new_text in a file.",
          {"path": S, "old_text": S, "new_text": S}, ["path", "old_text", "new_text"]),
    # ── Telegram powers ──
    _tool("send_file",
          "Send a file into the Telegram chat. Photos show as photos, videos as videos, audio as audio, "
          "everything else as a document (max 50 MB). Set as_document=true to send a photo/video uncompressed.",
          {"path": S, "caption": S, "as_document": {"type": "boolean"}}, ["path"]),
    _tool("send_album",
          "Send 2–10 photos/videos as one Telegram album, with an optional caption.",
          {"paths": {"type": "array", "items": {"type": "string"}}, "caption": S}, ["paths"]),
    _tool("send_message",
          "Send an extra chat message right now (e.g. a quick heads-up during a long task, or splitting a reply "
          "into several bubbles). Your final answer is sent automatically — don't repeat it here.",
          {"text": S}, ["text"]),
    _tool("react",
          "React to the user's latest message with one emoji (Telegram reaction), e.g. 🔥 👍 ❤ 😁 🤯 👀 🎉 🙏 💯 🤝 😎 🫡 ✍ 🤔.",
          {"emoji": S}, ["emoji"]),
    # ── internet ──
    _tool("download_url",
          "Download any file from a URL (image, video, pdf, zip, audio…) to the phone, default folder "
          "workspace/downloads. Then use send_file to deliver it.",
          {"url": S, "filename": S, "folder": S}, ["url"]),
    _tool("image_search",
          "Find photos on the internet (openly licensed: Openverse + Wikimedia Commons). Returns direct image "
          "URLs to download_url and send.",
          {"query": S, "count": {"type": "integer", "description": "1-20, default 6"}}, ["query"]),
    _tool("fetch_page",
          "Load a web page. want='text' (readable text), 'images' (all image URLs on the page), or 'links'.",
          {"url": S, "want": {"type": "string", "enum": ["text", "images", "links"]}}, ["url"]),
    # ── time ──
    _tool("schedule",
          "Reminders and scheduled tasks in the phone's local time. action=add needs text plus in_minutes or at "
          "('HH:MM' or 'YYYY-MM-DD HH:MM'); repeat none|hourly|daily|weekly; mode='message' sends the text as a "
          "reminder, mode='task' wakes you up to DO the text as an instruction (e.g. 'search today's tech news "
          "and send a summary'). action=list shows them; action=cancel needs id.",
          {"action": {"type": "string", "enum": ["add", "list", "cancel"]}, "text": S, "in_minutes": I, "at": S,
           "repeat": {"type": "string", "enum": ["none", "hourly", "daily", "weekly"]},
           "mode": {"type": "string", "enum": ["message", "task"]}, "id": S},
          ["action"]),
]

SEARCH_TOOL = _tool("search_web", "Search the web (DuckDuckGo). Returns titles, URLs and snippets.",
                    {"query": S, "count": {"type": "integer", "description": "default 8"}}, ["query"])
IMAGE_GEN_TOOL = _tool("generate_image",
                       "Create a brand-new image from a text prompt (AI image generation). Returns the saved path; "
                       "then send_file it.",
                       {"prompt": S, "size": {"type": "string", "enum": ["1024x1024", "1024x1536", "1536x1024"]}},
                       ["prompt"])

ALL_CLIENT_TOOLS = CORE_TOOLS + [SEARCH_TOOL, IMAGE_GEN_TOOL]
_SCHEMAS = {t["name"]: t["input_schema"] for t in ALL_CLIENT_TOOLS}


def tool_list(server_tools: list[dict] | None = None) -> list[dict]:
    """Tools for one model call. server_tools: Claude's built-in web tools (None for other providers)."""
    tools = list(CORE_TOOLS)
    if server_tools and config.WEB_TOOLS:
        tools += server_tools          # Claude searches/fetches on Anthropic's side
    else:
        tools.append(SEARCH_TOOL)      # everyone else uses our DuckDuckGo search
    if providers.can_generate_images():
        tools.append(IMAGE_GEN_TOOL)
    return tools


# ── input validation (eager streaming means inputs aren't validated server-side) ──

_TYPES = {"string": str, "integer": int, "boolean": bool, "object": dict, "array": list}


def validate(name: str, args: Any) -> str | None:
    schema = _SCHEMAS.get(name)
    if schema is None:
        return f"unknown tool {name!r}"
    if not isinstance(args, dict):
        return "tool input must be a JSON object"
    for key in schema["required"]:
        if key not in args:
            return f"missing required field {key!r}"
    for key, value in args.items():
        spec = schema["properties"].get(key)
        if spec is None:
            return f"unexpected field {key!r}"
        expected = _TYPES[spec["type"]]
        if not isinstance(value, expected) or (expected is int and isinstance(value, bool)):
            return f"field {key!r} must be {spec['type']}"
        if expected is list and not all(isinstance(x, str) for x in value):
            return f"field {key!r} must be a list of strings"
        if "enum" in spec and value not in spec["enum"]:
            return f"field {key!r} must be one of {spec['enum']}"
    return None


# ── helpers ──────────────────────────────────────────────────────────────────

def _resolve(path: str | None) -> Path:
    p = Path(os.path.expanduser(path or str(config.WORKSPACE)))
    if not p.is_absolute():
        p = config.WORKSPACE / p
    p = Path(os.path.abspath(p))
    allowed = [Path(os.path.abspath(config.HOME)), Path(os.path.abspath(config.WORKSPACE))]
    if not any(p == root or root in p.parents for root in allowed):
        raise PermissionError(f"{p} is outside your home directory")
    return p


def _clip(text: str, limit: int = MAX_OUTPUT) -> str:
    if len(text) <= limit:
        return text
    half = limit // 2
    return f"{text[:half]}\n\n… [{len(text) - limit} characters cut] …\n\n{text[-half:]}"


async def _exec(*argv: str, cwd: Path | None = None, timeout: int = 300) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(
        *argv, cwd=cwd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return -1, f"timed out after {timeout}s"
    return proc.returncode, out.decode("utf-8", errors="replace")


# ── tool implementations ─────────────────────────────────────────────────────

async def run_shell(command: str, timeout: int = 120, cwd: str | None = None) -> str:
    timeout = max(1, min(int(timeout), 900))
    workdir = _resolve(cwd) if cwd else config.WORKSPACE
    proc = await asyncio.create_subprocess_shell(
        command, cwd=workdir, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        stdin=asyncio.subprocess.DEVNULL, start_new_session=True,
        executable=shutil.which("bash"))
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        await proc.wait()
        return f"timed out after {timeout}s (process killed). Run long jobs in the background with nohup … &"
    text = out.decode("utf-8", errors="replace").strip()
    return f"exit code {proc.returncode}\n{_clip(text) if text else '(no output)'}"


async def clone_repo(url: str, name: str | None = None) -> str:
    url = url.strip()
    if re.fullmatch(r"[\w.-]+/[\w.-]+", url):
        url = f"https://github.com/{url}.git"
    if not re.match(r"^(https?://|git@|ssh://)", url):
        return "error: give a git URL (https://…, git@…) or GitHub owner/name"
    folder = re.sub(r"[^\w.-]+", "-", name or url.rstrip("/").split("/")[-1].removesuffix(".git")) or "repo"
    dest = config.WORKSPACE / "repos" / folder
    if (dest / ".git").exists():
        code, out = await _exec("git", "-C", str(dest), "pull", "--ff-only")
        action = "updated"
    else:
        code, out = await _exec("git", "clone", "--depth", "1", url, str(dest))
        action = "cloned"
    if code != 0:
        return f"error: git failed (exit {code})\n{_clip(out, 3000)}"
    layout = await list_files(str(dest))
    readme = next((p for p in dest.iterdir() if p.name.lower().startswith("readme")), None)
    head = ""
    if readme and readme.is_file():
        lines = readme.read_text(encoding="utf-8", errors="replace").splitlines()[:60]
        head = f"\n\n--- {readme.name} (first {len(lines)} lines) ---\n" + "\n".join(lines)
    return _clip(f"{action} {url} → {dest}\n\n{layout}{head}")


async def list_files(path: str | None = None) -> str:
    root = _resolve(path)
    if not root.exists():
        return f"error: {root} does not exist"
    if root.is_file():
        return f"{root} ({root.stat().st_size} bytes)"
    lines, skip = [], {".git", "node_modules", "__pycache__", ".venv", "venv"}
    for entry in sorted(root.iterdir(), key=lambda p: (p.is_file(), p.name.lower())):
        if entry.name in skip:
            continue
        if entry.is_dir():
            lines.append(f"{entry.name}/")
            try:
                children = sorted(entry.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
            except PermissionError:
                continue
            for child in children[:40]:
                if child.name not in skip:
                    lines.append(f"  {child.name}{'/' if child.is_dir() else ''}")
            if len(children) > 40:
                lines.append(f"  … {len(children) - 40} more")
        else:
            lines.append(f"{entry.name}  ({entry.stat().st_size} B)")
        if len(lines) > 300:
            lines.append("… (truncated)")
            break
    return f"{root}:\n" + ("\n".join(lines) or "(empty)")


async def read_file(path: str, start_line: int = 1, max_lines: int = 400) -> str:
    p = _resolve(path)
    if not p.is_file():
        return f"error: {p} is not a file"
    data = p.read_bytes()
    if b"\x00" in data[:4096]:
        return f"{p} is a binary file ({len(data)} bytes)"
    lines = data.decode("utf-8", errors="replace").splitlines()
    start = max(1, int(start_line))
    chunk = lines[start - 1:start - 1 + max(1, int(max_lines))]
    body = "\n".join(f"{n:>5}  {line}" for n, line in enumerate(chunk, start))
    more = f"\n… ({len(lines)} lines total)" if start - 1 + len(chunk) < len(lines) else ""
    return _clip(f"{p}\n{body}{more}")


async def write_file(path: str, content: str, mode: str = "overwrite") -> str:
    p = _resolve(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a" if mode == "append" else "w", encoding="utf-8") as f:
        f.write(content)
    return f"{'appended to' if mode == 'append' else 'wrote'} {p} ({p.stat().st_size} bytes)"


async def edit_file(path: str, old_text: str, new_text: str) -> str:
    p = _resolve(path)
    if not p.is_file():
        return f"error: {p} is not a file"
    text = p.read_text(encoding="utf-8")
    count = text.count(old_text)
    if count != 1:
        return f"error: old_text found {count} times; it must match exactly once (include more context)"
    p.write_text(text.replace(old_text, new_text, 1), encoding="utf-8")
    return f"edited {p}"


PHOTO_EXT = {".jpg", ".jpeg", ".png", ".webp"}
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}
AUDIO_EXT = {".mp3", ".m4a", ".wav", ".flac", ".aac"}
VOICE_EXT = {".ogg", ".oga", ".opus"}


def _media_kind(p: Path, as_document: bool) -> str:
    ext, size = p.suffix.lower(), p.stat().st_size
    if as_document:
        return "document"
    if ext in PHOTO_EXT and size <= 10 * 1024 * 1024:
        return "photo"
    if ext == ".gif":
        return "animation"
    if ext in VIDEO_EXT:
        return "video"
    if ext in AUDIO_EXT:
        return "audio"
    if ext in VOICE_EXT:
        return "voice"
    return "document"


def _sendable(ctx: ToolContext, path: str) -> Path:
    if not ctx.allow_send:
        raise PermissionError("sending to the chat is disabled right now")
    p = _resolve(path)
    if not p.is_file():
        raise FileNotFoundError(f"{p} is not a file")
    if p.stat().st_size > TELEGRAM_FILE_LIMIT:
        raise ValueError(f"{p.name} is {p.stat().st_size // 1048576} MB; Telegram bots can send at most 50 MB")
    return p


async def send_file(ctx: ToolContext, path: str, caption: str = "", as_document: bool = False) -> str:
    p = _sendable(ctx, path)
    kind = _media_kind(p, as_document)
    if ctx.bot is None:
        return f"(test mode) would send {p} as {kind}"
    cap = caption[:1024] or None
    timeouts = {"read_timeout": 180, "write_timeout": 180}
    with p.open("rb") as f:
        if kind == "photo":
            await ctx.bot.send_photo(ctx.chat_id, photo=f, caption=cap, **timeouts)
        elif kind == "animation":
            await ctx.bot.send_animation(ctx.chat_id, animation=f, caption=cap, **timeouts)
        elif kind == "video":
            await ctx.bot.send_video(ctx.chat_id, video=f, caption=cap, supports_streaming=True, **timeouts)
        elif kind == "audio":
            await ctx.bot.send_audio(ctx.chat_id, audio=f, caption=cap, **timeouts)
        elif kind == "voice":
            await ctx.bot.send_voice(ctx.chat_id, voice=f, caption=cap, **timeouts)
        else:
            await ctx.bot.send_document(ctx.chat_id, document=f, filename=p.name, caption=cap, **timeouts)
    return f"sent {p.name} as {kind} ({p.stat().st_size} bytes)"


async def send_album(ctx: ToolContext, paths: list[str], caption: str = "") -> str:
    from telegram import InputMediaPhoto, InputMediaVideo
    if not 2 <= len(paths) <= 10:
        return "error: an album needs 2–10 files (use send_file for one)"
    files = [_sendable(ctx, x) for x in paths]
    if ctx.bot is None:
        return f"(test mode) would send album of {len(files)}"
    handles, media = [], []
    try:
        for i, p in enumerate(files):
            fh = p.open("rb")
            handles.append(fh)
            cap = caption[:1024] if (i == 0 and caption) else None
            if p.suffix.lower() in VIDEO_EXT:
                media.append(InputMediaVideo(fh, caption=cap))
            elif p.suffix.lower() in PHOTO_EXT:
                media.append(InputMediaPhoto(fh, caption=cap))
            else:
                return f"error: {p.name} isn't a photo or video"
        await ctx.bot.send_media_group(ctx.chat_id, media=media, read_timeout=300, write_timeout=300)
    finally:
        for fh in handles:
            fh.close()
    return f"sent album of {len(files)}"


async def send_message(ctx: ToolContext, text: str) -> str:
    if not ctx.allow_send:
        return "error: sending to the chat is disabled right now"
    if ctx.bot is not None:
        await tg_format.send_reply(ctx.bot, ctx.chat_id, text)
    return "sent"


async def react(ctx: ToolContext, emoji: str) -> str:
    if ctx.message_id is None or not ctx.allow_send:
        return "error: there's no user message to react to right now"
    if ctx.bot is not None:
        try:
            await ctx.bot.set_message_reaction(ctx.chat_id, ctx.message_id, reaction=emoji.strip())
        except Exception as e:  # Telegram only allows a fixed set of reaction emojis
            return f"error: Telegram refused {emoji!r} as a reaction ({e}). Try 👍 🔥 ❤ 😁 🤯 👀 🎉 🙏 💯"
    return f"reacted {emoji}"


async def execute(name: str, args: dict, ctx: ToolContext) -> tuple[str, bool]:
    """Run one tool. Returns (output, is_error)."""
    problem = validate(name, args)
    if problem:
        return f"invalid input for {name}: {problem}. If your input was cut off, retry with smaller pieces.", True
    a = args.get
    try:
        if name == "memory":
            action, target = args["action"], args["target"]
            if action == "add":
                out = memory.add(target, a("text", ""))
            elif action == "replace":
                out = memory.replace(target, a("old_text", ""), a("text", ""))
            else:
                out = memory.remove(target, a("old_text", ""))
        elif name == "search_history":
            out = memory.search(args["query"])
        elif name == "learn_lesson":
            out = memory.add("lessons", args["lesson"])
        elif name == "save_skill":
            out = memory.save_skill(args["name"], args["description"], args["content"])
        elif name == "read_skill":
            out = memory.read_skill(args["name"])
        elif name == "run_shell":
            out = await run_shell(args["command"], a("timeout", 120), a("cwd"))
        elif name == "clone_repo":
            out = await clone_repo(args["url"], a("name"))
        elif name == "list_files":
            out = await list_files(a("path"))
        elif name == "read_file":
            out = await read_file(args["path"], a("start_line", 1), a("max_lines", 400))
        elif name == "write_file":
            out = await write_file(args["path"], args["content"], a("mode", "overwrite"))
        elif name == "edit_file":
            out = await edit_file(args["path"], args["old_text"], args["new_text"])
        elif name == "send_file":
            out = await send_file(ctx, args["path"], a("caption", ""), a("as_document", False))
        elif name == "send_album":
            out = await send_album(ctx, args["paths"], a("caption", ""))
        elif name == "send_message":
            out = await send_message(ctx, args["text"])
        elif name == "react":
            out = await react(ctx, args["emoji"])
        elif name == "download_url":
            out = await web.download_url(args["url"], a("filename"), a("folder"))
        elif name == "image_search":
            out = await web.image_search(args["query"], a("count", 6))
        elif name == "fetch_page":
            out = await web.fetch_page(args["url"], a("want", "text"))
        elif name == "search_web":
            out = await web.search_web(args["query"], a("count", 8))
        elif name == "generate_image":
            if not providers.can_generate_images():
                return "error: image generation needs OPENAI_API_KEY in .env", True
            path = await providers.generate_image(args["prompt"], a("size", "1024x1024"))
            out = f"created {path} — send it with send_file"
        elif name == "schedule":
            action = args["action"]
            if action == "add":
                out = scheduler.add(ctx.chat_id, a("text", ""), a("in_minutes"), a("at"), a("repeat", "none"),
                                    a("mode", "message"))
            elif action == "list":
                out = scheduler.list_for(ctx.chat_id)
            else:
                out = scheduler.cancel(ctx.chat_id, a("id", ""))
        else:
            return f"unknown tool {name}", True
    except Exception as e:  # report to the model so it can adapt
        return f"error: {type(e).__name__}: {e}", True
    return out, out.startswith("error")


def describe_call(name: str, args: dict) -> str:
    """One short line for the Telegram progress message."""
    if not isinstance(args, dict):
        return name
    key = next((k for k in ("command", "url", "path", "query", "prompt", "emoji", "name", "lesson", "text")
                if k in args), None)
    if key is None:
        return name
    value = " ".join(str(args[key]).split())
    return f"{name} · {value[:70]}{'…' if len(value) > 70 else ''}"
