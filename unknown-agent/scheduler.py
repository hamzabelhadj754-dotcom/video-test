"""Reminders and scheduled tasks ("remind me in 2h", "every morning at 8 send me the weather")."""
from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timedelta

import config

PATH = config.DATA_DIR / "schedule.json"
REPEATS = {"none": None, "hourly": 3600, "daily": 86400, "weekly": 7 * 86400}


def _load() -> list[dict]:
    try:
        return json.loads(PATH.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def _save(items: list[dict]) -> None:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")


def _fmt(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%a %d %b %H:%M")


def add(chat_id: int, text: str, in_minutes: int | None = None, at: str | None = None,
        repeat: str = "none", mode: str = "message") -> str:
    if repeat not in REPEATS:
        return f"error: repeat must be one of {list(REPEATS)}"
    if at:
        try:
            due = datetime.strptime(at.strip(), "%Y-%m-%d %H:%M")
        except ValueError:
            try:  # "HH:MM" → next occurrence
                t = datetime.strptime(at.strip(), "%H:%M").time()
                due = datetime.combine(datetime.now().date(), t)
                if due <= datetime.now():
                    due += timedelta(days=1)
            except ValueError:
                return "error: 'at' must be 'YYYY-MM-DD HH:MM' or 'HH:MM' (phone local time)"
        ts = due.timestamp()
    elif in_minutes is not None:
        ts = time.time() + max(1, in_minutes) * 60
    else:
        return "error: give in_minutes or at"
    item = {"id": uuid.uuid4().hex[:6], "chat_id": chat_id, "due": ts, "text": text, "repeat": repeat, "mode": mode}
    items = _load()
    items.append(item)
    _save(items)
    return f"scheduled #{item['id']} for {_fmt(ts)} ({mode}, repeat {repeat})"


def list_for(chat_id: int) -> str:
    items = sorted((i for i in _load() if i["chat_id"] == chat_id), key=lambda i: i["due"])
    if not items:
        return "nothing scheduled"
    return "\n".join(f"#{i['id']} · {_fmt(i['due'])} · {i['mode']} · repeat {i['repeat']} · {i['text'][:80]}"
                     for i in items)


def cancel(chat_id: int, item_id: str) -> str:
    items = _load()
    keep = [i for i in items if not (i["chat_id"] == chat_id and i["id"] == item_id.lstrip("#"))]
    if len(keep) == len(items):
        return f"error: no scheduled item #{item_id}"
    _save(keep)
    return f"cancelled #{item_id.lstrip('#')}"


def pop_due() -> list[dict]:
    """Return items that are due; reschedule repeating ones, drop one-shots."""
    now = time.time()
    items, due, keep = _load(), [], []
    for i in items:
        if i["due"] <= now:
            due.append(dict(i))
            step = REPEATS.get(i.get("repeat", "none"))
            if step:
                while i["due"] <= now:
                    i["due"] += step
                keep.append(i)
        else:
            keep.append(i)
    if due:
        _save(keep)
    return due
