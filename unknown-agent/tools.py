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

MAX_OUTPUT = 12000          # characters of tool output returned to the model
TELEGRAM_FILE_LIMIT = 50 * 1024 * 1024


@dataclass
class ToolContext:
    bot: Any            # telegram.Bot (None during tests)
    chat_id: int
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

CLIENT_TOOLS = [
    _tool("memory",
          "Save, update or delete a long-term memory that persists across sessions. target='user' for facts "
          "about the user (name, preferences, style); target='memory' for projects, environment, decisions. "
          "add: needs text. replace: needs old_text (a unique substring of the entry) and text. remove: needs old_text.",
          {"action": {"type": "string", "enum": ["add", "replace", "remove"]},
           "target": {"type": "string", "enum": ["user", "memory"]},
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
    _tool("send_file",
          "Send a file from the phone into the Telegram chat (max 50 MB), with an optional caption.",
          {"path": S, "caption": S}, ["path"]),
]

SERVER_TOOLS = [
    {"type": "web_search_20260209", "name": "web_search", "max_uses": 5},
    {"type": "web_fetch_20260209", "name": "web_fetch", "max_uses": 5},
]

_SCHEMAS = {t["name"]: t["input_schema"] for t in CLIENT_TOOLS}


def all_tools() -> list[dict]:
    return CLIENT_TOOLS + (SERVER_TOOLS if config.WEB_TOOLS else [])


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


async def send_file(ctx: ToolContext, path: str, caption: str = "") -> str:
    if not ctx.allow_send:
        return "error: sending files is disabled right now"
    p = _resolve(path)
    if not p.is_file():
        return f"error: {p} is not a file"
    size = p.stat().st_size
    if size > TELEGRAM_FILE_LIMIT:
        return f"error: {p.name} is {size // 1048576} MB; Telegram bots can send at most 50 MB"
    if ctx.bot is None:
        return f"(test mode) would send {p}"
    with p.open("rb") as f:
        await ctx.bot.send_document(chat_id=ctx.chat_id, document=f, filename=p.name,
                                    caption=caption[:1024] or None, read_timeout=120, write_timeout=120)
    return f"sent {p.name} ({size} bytes) to the chat"


async def execute(name: str, args: dict, ctx: ToolContext) -> tuple[str, bool]:
    """Run one tool. Returns (output, is_error)."""
    problem = validate(name, args)
    if problem:
        return f"invalid input for {name}: {problem}. If your input was cut off, retry with smaller pieces.", True
    try:
        if name == "memory":
            action, target = args["action"], args["target"]
            if action == "add":
                out = memory.add(target, args.get("text", ""))
            elif action == "replace":
                out = memory.replace(target, args.get("old_text", ""), args.get("text", ""))
            else:
                out = memory.remove(target, args.get("old_text", ""))
        elif name == "search_history":
            out = memory.search(args["query"])
        elif name == "learn_lesson":
            out = memory.add("lessons", args["lesson"])
        elif name == "save_skill":
            out = memory.save_skill(args["name"], args["description"], args["content"])
        elif name == "read_skill":
            out = memory.read_skill(args["name"])
        elif name == "run_shell":
            out = await run_shell(args["command"], args.get("timeout", 120), args.get("cwd"))
        elif name == "clone_repo":
            out = await clone_repo(args["url"], args.get("name"))
        elif name == "list_files":
            out = await list_files(args.get("path"))
        elif name == "read_file":
            out = await read_file(args["path"], args.get("start_line", 1), args.get("max_lines", 400))
        elif name == "write_file":
            out = await write_file(args["path"], args["content"], args.get("mode", "overwrite"))
        elif name == "edit_file":
            out = await edit_file(args["path"], args["old_text"], args["new_text"])
        elif name == "send_file":
            out = await send_file(ctx, args["path"], args.get("caption", ""))
        else:
            return f"unknown tool {name}", True
    except Exception as e:  # report to the model so it can adapt
        return f"error: {type(e).__name__}: {e}", True
    return out, out.startswith("error:")


def describe_call(name: str, args: dict) -> str:
    """One short line for the Telegram progress message."""
    if not isinstance(args, dict):
        return name
    key = next((k for k in ("command", "url", "path", "query", "name", "lesson", "text") if k in args), None)
    if key is None:
        return name
    value = " ".join(str(args[key]).split())
    return f"{name} · {value[:70]}{'…' if len(value) > 70 else ''}"
