"""Unknown's brain: the Claude agent loop + per-chat sessions saved to disk.

Design notes
- Each chat has one session file (~/.unknown/sessions/<chat_id>.json) holding the frozen system
  prompt and the full message history. History is append-only (never edited), which keeps the
  prompt cache warm and the model's earlier reasoning valid. Server-side compaction summarizes
  old turns automatically when the conversation gets long.
- /new ends a session (after an optional reflection pass where Unknown saves memories,
  lessons and skills) and starts a fresh one with an updated system prompt.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from collections import defaultdict
from typing import Awaitable, Callable

import anthropic

import config
import memory
import persona
import tools

log = logging.getLogger("unknown.brain")

BETAS = [
    "compact-2026-01-12",                  # server-side compaction for long chats
    "server-side-fallback-2026-07-01",     # retry on a fallback model if a request is declined
    "thinking-display-updates-2026-08-18", # short progress notes between tool calls
]
TOOLS_HASH = hashlib.sha256(json.dumps(tools.all_tools(), sort_keys=True).encode()).hexdigest()[:16]

ProgressFn = Callable[[list[str], list[str]], Awaitable[None]]


class Session:
    def __init__(self, chat_id: int, system: str, messages: list | None = None,
                 tools_hash: str = TOOLS_HASH, created: float | None = None):
        self.chat_id = chat_id
        self.system = system
        self.messages: list[dict] = messages or []
        self.tools_hash = tools_hash
        self.created = created or time.time()

    @property
    def path(self):
        return config.SESSIONS_DIR / f"{self.chat_id}.json"

    @classmethod
    def load_or_new(cls, chat_id: int) -> "Session":
        path = config.SESSIONS_DIR / f"{chat_id}.json"
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                return cls(chat_id, data["system"], data["messages"], data.get("tools_hash", ""), data.get("created"))
            except (json.JSONDecodeError, KeyError) as e:
                log.warning("corrupt session %s (%s); starting fresh", path, e)
                path.rename(path.with_suffix(".corrupt.json"))
        return cls(chat_id, persona.build_system_prompt())

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"system": self.system, "messages": self.messages, "tools_hash": self.tools_hash,
                                   "created": self.created}, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)


def strip_thinking(messages: list[dict]) -> None:
    """One-time recovery when the history can no longer carry earlier reasoning (e.g. the tool set
    changed after an update). Text and tool calls stay; only thinking blocks go."""
    for msg in messages:
        if msg["role"] == "assistant" and isinstance(msg["content"], list):
            kept = [b for b in msg["content"] if b.get("type") not in ("thinking", "redacted_thinking")]
            msg["content"] = kept or [{"type": "text", "text": "…"}]


class Brain:
    def __init__(self) -> None:
        self.client = anthropic.AsyncAnthropic(max_retries=3)
        self.sessions: dict[int, Session] = {}
        self.locks: dict[int, asyncio.Lock] = defaultdict(asyncio.Lock)
        self.last_usage: dict[int, dict] = {}

    # ── sessions ────────────────────────────────────────────────────────────
    def session(self, chat_id: int) -> Session:
        s = self.sessions.get(chat_id)
        if s is None:
            s = self.sessions[chat_id] = Session.load_or_new(chat_id)
            if s.tools_hash != TOOLS_HASH:  # code was updated with a different tool set
                strip_thinking(s.messages)
                s.tools_hash = TOOLS_HASH
                s.save()
        return s

    def reset(self, chat_id: int) -> None:
        s = self.session(chat_id)
        if s.messages:
            archive = config.SESSIONS_DIR / "archive"
            archive.mkdir(parents=True, exist_ok=True)
            s.save()
            s.path.replace(archive / f"{chat_id}-{int(s.created)}.json")
        self.sessions[chat_id] = Session(chat_id, persona.build_system_prompt())
        self.sessions[chat_id].save()

    # ── one model call ─────────────────────────────────────────────────────
    async def _call(self, s: Session):
        async with self.client.beta.messages.stream(
            model=config.MODEL,
            max_tokens=64000,
            system=[{"type": "text", "text": s.system}],
            messages=s.messages,
            tools=tools.all_tools(),
            thinking={"type": "adaptive", "display": "updates"},
            output_config={"effort": config.EFFORT},
            context_management={"edits": [{"type": "compact_20260112"}]},
            cache_control={"type": "ephemeral"},
            fallbacks="default",
            betas=BETAS,
        ) as stream:
            return await stream.get_final_message()

    # ── the agent loop ─────────────────────────────────────────────────────
    async def run_turn(self, chat_id: int, user_content, ctx: tools.ToolContext,
                       on_progress: ProgressFn | None = None, log_text: str | None = None) -> str:
        s = self.session(chat_id)
        checkpoint = len(s.messages)
        s.messages.append({"role": "user", "content": user_content})
        if log_text:
            memory.log("user", log_text)
        stripped = False
        final = ""

        for _ in range(config.MAX_TOOL_ROUNDS):
            try:
                resp = await self._call(s)
            except anthropic.BadRequestError as e:
                if not stripped and "signature" in str(e):
                    strip_thinking(s.messages)  # history no longer matches its reasoning; drop it once
                    stripped = True
                    continue
                del s.messages[checkpoint:]  # a bad request would fail forever; undo this turn
                s.save()
                raise
            except anthropic.APIError:
                s.save()  # keep progress (history ends on a user turn, so it stays valid)
                raise

            self.last_usage[chat_id] = resp.usage.to_dict() if resp.usage else {}

            if resp.stop_reason == "refusal":
                del s.messages[checkpoint:]
                s.save()
                return "◈ That one I won't do."

            s.messages.append({"role": "assistant", "content": [b.to_dict() for b in resp.content]})
            texts = [b.text for b in resp.content if b.type == "text" and b.text.strip()]
            tool_uses = [b for b in resp.content if b.type == "tool_use"]

            if not tool_uses:
                if resp.stop_reason == "pause_turn":  # a long server-side web step; let it continue
                    continue
                final = "\n\n".join(texts)
                if resp.stop_reason == "max_tokens":
                    final += "\n\n◈ (cut off — say “continue”)"
                break

            if on_progress:
                notes = [b.thinking for b in resp.content if b.type == "thinking" and b.thinking.strip()] + texts
                try:
                    await on_progress(notes, [tools.describe_call(t.name, t.input) for t in tool_uses])
                except Exception:
                    log.debug("progress update failed", exc_info=True)

            results = []
            for t in tool_uses:
                if resp.stop_reason == "max_tokens":  # this call was cut off mid-input; don't run it
                    out, err = ("Your output hit the length limit and this call was cut off. Retry in smaller "
                                "pieces (e.g. write a big file with several write_file calls using mode=append)."), True
                else:
                    out, err = await tools.execute(t.name, t.input, ctx)
                log.info("tool %s → %s", tools.describe_call(t.name, t.input), out[:120].replace("\n", " "))
                result = {"type": "tool_result", "tool_use_id": t.id, "content": out}
                if err:
                    result["is_error"] = True
                results.append(result)
            s.messages.append({"role": "user", "content": results})
            s.save()
        else:
            final = "◈ I hit my step limit for this task. Say “continue” and I'll keep going."

        s.save()
        final = final.strip() or "◈ done."
        memory.log("unknown", final)
        return final

    async def reflect(self, chat_id: int, ctx: tools.ToolContext) -> str | None:
        """Self-improvement pass before a session ends: save memories, lessons, skills."""
        s = self.session(chat_id)
        real_turns = sum(1 for m in s.messages if m["role"] == "user" and not (
            isinstance(m["content"], list) and m["content"] and m["content"][0].get("type") == "tool_result"))
        if real_turns < 2:
            return None
        ctx.allow_send = False
        return await self.run_turn(chat_id, persona.REFLECT_PROMPT, ctx)
