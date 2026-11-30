"""Long-term memory, lessons (self-improvement) and skills for Unknown.

Everything is plain markdown under ~/.unknown so you can read or edit it yourself.

  memory/MEMORY.md   facts about the world, projects, environment
  memory/USER.md     facts about you (name, preferences, life)
  memory/STYLE.md    how you talk and how you like replies (language, slang, emojis, length)
  memory/LESSONS.md  lessons Unknown learned about working better
  skills/<name>/SKILL.md   reusable procedures Unknown wrote for itself
  logs/YYYY-MM-DD.md       conversation log, searchable with search_history
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

import config

FILES = {
    "memory": config.MEMORY_DIR / "MEMORY.md",
    "user": config.MEMORY_DIR / "USER.md",
    "style": config.MEMORY_DIR / "STYLE.md",
    "lessons": config.MEMORY_DIR / "LESSONS.md",
}
LIMITS = {"memory": 6000, "user": 3000, "style": 2000, "lessons": 4000}  # characters, keeps the prompt lean


# ── memory entries ─────────────────────────────────────────────────────────────

def entries(target: str) -> list[str]:
    path = FILES[target]
    if not path.exists():
        return []
    return [line[2:].strip() for line in path.read_text(encoding="utf-8").splitlines() if line.startswith("- ")]


def _render(items: list[str]) -> str:
    return "".join(f"- {item}\n" for item in items)


def _write(target: str, items: list[str]) -> None:
    FILES[target].parent.mkdir(parents=True, exist_ok=True)
    FILES[target].write_text(_render(items), encoding="utf-8")


def _usage(target: str, items: list[str]) -> str:
    return f"{len(_render(items))}/{LIMITS[target]} chars"


def _match(items: list[str], needle: str) -> list[int]:
    n = needle.strip().lower()
    return [i for i, item in enumerate(items) if n and n in item.lower()]


def add(target: str, text: str) -> str:
    text = " ".join(text.split())
    if not text:
        return "error: nothing to save"
    items = entries(target)
    if text in items:
        return "already saved"
    new = items + [text]
    if len(_render(new)) > LIMITS[target]:
        return (f"error: {target} is full ({_usage(target, items)}). Consolidate first: use action=replace "
                f"to merge related entries or action=remove to drop stale ones, then add again.")
    _write(target, new)
    return f"saved to {target} ({_usage(target, new)})"


def replace(target: str, old: str, text: str) -> str:
    items = entries(target)
    hits = _match(items, old)
    if not hits:
        return f"error: no {target} entry contains {old!r}"
    if len(hits) > 1:
        return "error: ambiguous, matches:\n" + "\n".join(f"- {items[i]}" for i in hits)
    text = " ".join(text.split())
    new = items[:]
    new[hits[0]] = text
    if len(_render(new)) > LIMITS[target]:
        return f"error: replacement too long ({_usage(target, new)})"
    _write(target, new)
    return f"replaced in {target} ({_usage(target, new)})"


def remove(target: str, old: str) -> str:
    items = entries(target)
    hits = _match(items, old)
    if not hits:
        return f"error: no {target} entry contains {old!r}"
    if len(hits) > 1:
        return "error: ambiguous, matches:\n" + "\n".join(f"- {items[i]}" for i in hits)
    removed = items.pop(hits[0])
    _write(target, items)
    return f"removed from {target}: {removed}"


def snapshot(target: str) -> str:
    items = entries(target)
    return _render(items).strip() or "(empty)"


# ── skills ───────────────────────────────────────────────────────────────────

def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60] or "skill"


def save_skill(name: str, description: str, content: str) -> str:
    slug = _slug(name)
    path = config.SKILLS_DIR / slug / "SKILL.md"
    existed = path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    description = " ".join(description.split())
    path.write_text(f"---\nname: {slug}\ndescription: {description}\n---\n\n{content.strip()}\n", encoding="utf-8")
    return f"skill '{slug}' {'updated' if existed else 'created'} at {path}"


def list_skills() -> list[tuple[str, str]]:
    out = []
    if not config.SKILLS_DIR.exists():
        return out
    for path in sorted(config.SKILLS_DIR.glob("*/SKILL.md")):
        desc = ""
        for line in path.read_text(encoding="utf-8").splitlines()[:6]:
            if line.startswith("description:"):
                desc = line.split(":", 1)[1].strip()
        out.append((path.parent.name, desc))
    return out


def read_skill(name: str) -> str:
    path = config.SKILLS_DIR / _slug(name) / "SKILL.md"
    if not path.exists():
        known = ", ".join(s for s, _ in list_skills()) or "none yet"
        return f"error: no skill named {name!r}. Known skills: {known}"
    return path.read_text(encoding="utf-8")


# ── conversation log + search ───────────────────────────────────────────────

def log(role: str, text: str) -> None:
    now = datetime.now()
    path = config.LOGS_DIR / f"{now:%Y-%m-%d}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    flat = " ".join(text.split())
    with path.open("a", encoding="utf-8") as f:
        f.write(f"[{now:%H:%M}] {role}: {flat}\n")


def search(query: str, limit: int = 40) -> str:
    words = [w.lower() for w in query.split() if w.strip()]
    if not words:
        return "error: empty query"
    sources: list[Path] = sorted(config.LOGS_DIR.glob("*.md"), reverse=True)
    sources += [p for p in FILES.values() if p.exists()]
    sources += sorted(config.SKILLS_DIR.glob("*/SKILL.md"))
    hits = []
    for path in sources:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            low = line.lower()
            if all(w in low for w in words):
                label = path.stem if path.parent == config.LOGS_DIR else path.relative_to(config.DATA_DIR)
                hits.append(f"{label}: {line[:300]}")
                if len(hits) >= limit:
                    return "\n".join(hits) + "\n(more results truncated)"
    return "\n".join(hits) or "no matches"
