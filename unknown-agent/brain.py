"""Unknown's brain: the agent loop, per-chat sessions, and which AI provider each chat uses.

Design notes
- Each chat has one session file (~/.unknown/sessions/<chat_id>.json) with the frozen system prompt and
  the full message history in one canonical format, so you can switch provider mid-chat (/model).
- History is append-only (never edited). For Claude that keeps the prompt cache warm and its earlier
  reasoning valid; server-side compaction summarizes long chats. Other providers get the newest part
  of the history that fits their context window.
- Every few turns Unknown gets a quiet "memory check" so it keeps learning about you as you talk.
- /new ends a session (after a reflection pass that saves memories, style, lessons and skills).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from collections import defaultdict
from typing import Awaitable, Callable

import config
import memory
import persona
import providers
import tools

log = logging.getLogger("unknown.brain")

ProgressFn = Callable[[list[str], list[str]], Awaitable[None]]
SETTINGS = config.DATA_DIR / "settings.json"
ALIASES = config.DATA_DIR / "aliases.json"

# /use shortcuts → (provider, model or None for the provider's default). Provider names work too.
BUILTIN_ALIASES: dict[str, tuple[str, str | None]] = {
    "claude": ("anthropic", "claude-opus-5-5"), "opus": ("anthropic", "claude-opus-5-5"),
    "fable": ("anthropic", "claude-fable-5-2"), "sonnet": ("anthropic", "claude-sonnet-5-5"),
    "haiku": ("anthropic", "claude-haiku-5-5"),
    "gpt": ("openai", None), "gemini": ("gemini", None), "grok": ("xai", None),
    "deepseek": ("deepseek", "deepseek-chat"), "reasoner": ("deepseek", "deepseek-reasoner"),
    "groq": ("groq", None), "mistral": ("mistral", None), "codestral": ("mistral", "codestral-latest"),
    "free": ("openrouter-free", "openrouter/free"), "openrouter": ("openrouter", None), "nvidia": ("nvidia", None),
    "cerebras": ("cerebras", None), "kimi": ("moonshot", None), "qwen": ("qwen", None), "glm": ("zai", None),
    "hf": ("huggingface", None), "local": ("ollama", None),
}

MEMORY_NUDGE = ("(🧠 quiet memory check — not from the user, don't mention it: if you've learned something "
                "lasting about them, their projects, or how they talk and like replies, save it with `memory` "
                "now. Otherwise ignore this.)")


def _hash(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()[:16]


class Session:
    def __init__(self, chat_id: int, system: str, messages: list | None = None,
                 tools_hash: str = "", created: float | None = None):
        self.chat_id = chat_id
        self.system = system
        self.messages: list[dict] = messages or []
        self.tools_hash = tools_hash      # tool set Claude last saw (its reasoning is bound to it)
        self.created = created or time.time()

    @property
    def path(self):
        return config.SESSIONS_DIR / f"{self.chat_id}.json"

    @classmethod
    def load_or_new(cls, chat_id: int) -> "Session":
        path = config.SESSIONS_DIR / f"{chat_id}.json"
        if path.exists():
            try:
                d = json.loads(path.read_text(encoding="utf-8"))
                return cls(chat_id, d["system"], d["messages"], d.get("tools_hash", ""), d.get("created"))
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

    def user_turns(self) -> int:
        return sum(1 for m in self.messages if m["role"] == "user" and not (
            isinstance(m["content"], list) and m["content"] and m["content"][0].get("type") == "tool_result"))


def strip_thinking(messages: list[dict]) -> None:
    """One-time recovery when the history can no longer carry Claude's earlier reasoning."""
    for msg in messages:
        if msg["role"] == "assistant" and isinstance(msg["content"], list):
            kept = [b for b in msg["content"] if b.get("type") not in ("thinking", "redacted_thinking")]
            msg["content"] = kept or [{"type": "text", "text": "…"}]


class Brain:
    def __init__(self) -> None:
        self.configs = providers.load_providers()
        self.default = providers.default_provider(self.configs)
        self._clients: dict[str, object] = {}
        self.sessions: dict[int, Session] = {}
        self.locks: dict[int, asyncio.Lock] = defaultdict(asyncio.Lock)
        self.last_usage: dict[int, dict] = {}
        self.fallback_notes: dict[int, str] = {}
        try:
            self.settings: dict = json.loads(SETTINGS.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            self.settings = {}

    # ── provider selection ──────────────────────────────────────────────────
    def reload(self) -> None:
        """Re-read keys/providers (after /addkey, /delkey, /addprovider)."""
        self.configs = providers.load_providers()
        self.default = providers.default_provider(self.configs)
        self._clients.clear()

    def user_aliases(self) -> dict[str, list]:
        try:
            return json.loads(ALIASES.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return {}

    def save_alias(self, alias: str, name: str, model: str) -> None:
        data = self.user_aliases()
        data[alias.lower()] = [name, model]
        ALIASES.write_text(json.dumps(data, indent=1), encoding="utf-8")

    def delete_alias(self, alias: str) -> bool:
        data = self.user_aliases()
        found = data.pop(alias.lower(), None) is not None
        ALIASES.write_text(json.dumps(data, indent=1), encoding="utf-8")
        return found

    def available_aliases(self) -> dict[str, tuple[str, str]]:
        """Shortcuts whose provider is configured → (provider, model)."""
        out = {}
        for alias, (name, model) in list(BUILTIN_ALIASES.items()) + [(k, tuple(v)) for k, v in self.user_aliases().items()]:
            if name in self.configs and (model or self.configs[name].model):
                out[alias] = (name, model or self.configs[name].model)
        targets = set(out.values())
        for name, cfg in self.configs.items():  # every configured provider is a shortcut too
            if cfg.model and (name, cfg.model) not in targets and name not in out:
                out[name] = (name, cfg.model)
        return out

    def resolve(self, chat_id: int, args: list[str]) -> tuple[str, str]:
        """'/use claude', '/use groq', '/use openai gpt-x', '/use some-model-id' → (provider, model)."""
        if not args:
            raise ValueError("say what to switch to, e.g. /use claude")
        first = args[0].lower()
        aliases = self.available_aliases()
        all_aliases = {**BUILTIN_ALIASES, **{k: tuple(v) for k, v in self.user_aliases().items()}}
        if len(args) >= 2:
            name = first if first in self.configs else all_aliases.get(first, (None,))[0]
            if name not in self.configs:
                raise ValueError(f"no provider '{args[0]}' configured — see /providers")
            return name, args[1]
        if first in aliases:
            return aliases[first]
        if first in self.configs:
            return first, self.configs[first].model
        if first in all_aliases:
            raise ValueError(f"'{first}' needs the {all_aliases[first][0]} provider — add a key with "
                             f"/addkey {all_aliases[first][0]} YOUR_KEY")
        name, _ = self.current(chat_id)  # otherwise: a model id for the current provider
        return name, args[0]

    def client(self, name: str):
        if name not in self._clients:
            self._clients[name] = providers.make(self.configs[name])
        return self._clients[name]

    def current(self, chat_id: int) -> tuple[str, str]:
        """(provider name, model) for this chat."""
        s = self.settings.get(str(chat_id), {})
        name = s.get("provider") if s.get("provider") in self.configs else self.default
        if name is None:
            raise providers.ProviderError("No AI provider configured — add an API key to .env (see .env.example).")
        model = s.get("model") if s.get("provider") == name and s.get("model") else self.configs[name].model
        if not model:
            raise providers.ProviderError(f"No model set for {name} — use /model {name} <model-id>.")
        return name, model

    def set_model(self, chat_id: int, name: str, model: str | None = None) -> str:
        if name not in self.configs:
            raise KeyError(name)
        self.settings[str(chat_id)] = {"provider": name, "model": model or self.configs[name].model}
        SETTINGS.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS.write_text(json.dumps(self.settings, indent=1), encoding="utf-8")
        return self.settings[str(chat_id)]["model"]

    # ── sessions ────────────────────────────────────────────────────────────
    def session(self, chat_id: int) -> Session:
        if chat_id not in self.sessions:
            self.sessions[chat_id] = Session.load_or_new(chat_id)
        return self.sessions[chat_id]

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
    async def _call(self, s: Session, name: str, model: str) -> providers.Reply:
        client = self.client(name)
        if isinstance(client, providers.AnthropicProvider):
            tool_defs = tools.tool_list(client.server_tools(model))
            h = _hash(tool_defs)
            if s.tools_hash and s.tools_hash != h:  # tool set changed since Claude's last turn
                strip_thinking(s.messages)
            s.tools_hash = h
        else:
            tool_defs = tools.tool_list(None)
        return await client.complete(model, s.system, s.messages, tool_defs)

    async def _call_with_fallback(self, s: Session, name: str, model: str) -> providers.Reply:
        """Try the chat's provider; if it's rate-limited/overloaded, walk UNKNOWN_FALLBACKS."""
        chain = [(name, model)] + [(n, self.configs[n].model) for n in config.FALLBACKS
                                   if n in self.configs and n != name and self.configs[n].model]
        for i, (n, m) in enumerate(chain):
            try:
                reply = await self._call(s, n, m)
                if i:
                    self.fallback_notes[s.chat_id] = f"🔁 {self.configs[name].label} was busy — answered with {self.configs[n].label}"
                return reply
            except providers.ProviderError as e:
                if not e.busy or i == len(chain) - 1:
                    raise
                log.warning("%s busy (%s) → trying %s", n, e, chain[i + 1][0])
        raise providers.ProviderError("no provider available")

    # ── the agent loop ─────────────────────────────────────────────────────
    async def run_turn(self, chat_id: int, user_content, ctx: tools.ToolContext,
                       on_progress: ProgressFn | None = None, log_text: str | None = None) -> str:
        s = self.session(chat_id)
        name, model = self.current(chat_id)
        checkpoint = len(s.messages)

        if config.MEMORY_NUDGE_EVERY and log_text and (s.user_turns() + 1) % config.MEMORY_NUDGE_EVERY == 0:
            blocks = [{"type": "text", "text": user_content}] if isinstance(user_content, str) else list(user_content)
            user_content = blocks + [{"type": "text", "text": MEMORY_NUDGE}]
        s.messages.append({"role": "user", "content": user_content})
        if log_text:
            memory.log("user", log_text)
        stripped = False
        final = ""
        self.fallback_notes.pop(chat_id, None)

        for _ in range(config.MAX_TOOL_ROUNDS):
            try:
                reply = await self._call_with_fallback(s, name, model)
            except providers.HistoryMismatch:
                if stripped:
                    del s.messages[checkpoint:]
                    s.save()
                    raise providers.ProviderError("Claude couldn't verify this conversation — try /new.")
                strip_thinking(s.messages)
                stripped = True
                continue
            except providers.ProviderError as e:
                if e.rollback:
                    del s.messages[checkpoint:]  # a bad request would fail forever; undo this turn
                s.save()                          # otherwise keep progress (history ends on a user turn)
                raise

            self.last_usage[chat_id] = reply.usage

            if reply.stop == "refusal":
                del s.messages[checkpoint:]
                s.save()
                return "🙅 That one I won't do."

            s.messages.append({"role": "assistant", "content": reply.content})
            texts = [b["text"] for b in reply.content if b.get("type") == "text" and b.get("text", "").strip()]
            tool_uses = [b for b in reply.content if b.get("type") == "tool_use"]

            if not tool_uses:
                if reply.stop == "pause_turn":  # a long server-side web step; let it continue
                    continue
                final = "\n\n".join(texts)
                if reply.stop == "max_tokens":
                    final += "\n\n✂️ (cut off — say “continue”)"
                break

            if on_progress:
                try:
                    await on_progress(reply.notes, [tools.describe_call(t["name"], t.get("input")) for t in tool_uses])
                except Exception:
                    log.debug("progress update failed", exc_info=True)

            results = []
            for t in tool_uses:
                if reply.stop == "max_tokens":  # this call was cut off mid-input; don't run it
                    out, err = ("Your output hit the length limit and this call was cut off. Retry in smaller "
                                "pieces (e.g. write a big file with several write_file calls using mode=append)."), True
                else:
                    out, err = await tools.execute(t["name"], t.get("input") or {}, ctx)
                log.info("tool %s → %s", tools.describe_call(t["name"], t.get("input")), out[:120].replace("\n", " "))
                result = {"type": "tool_result", "tool_use_id": t["id"], "content": out}
                if err:
                    result["is_error"] = True
                results.append(result)
            s.messages.append({"role": "user", "content": results})
            s.save()
        else:
            final = "⏳ I hit my step limit for this task. Say “continue” and I'll keep going."

        s.save()
        final = final.strip() or "✅"
        if self.fallback_notes.get(chat_id):
            final += f"\n\n_{self.fallback_notes[chat_id]}_"
        memory.log("unknown", final)
        return final

    async def reflect(self, chat_id: int, ctx: tools.ToolContext) -> str | None:
        """Self-improvement pass before a session ends: save memories, style, lessons, skills."""
        if self.session(chat_id).user_turns() < 2:
            return None
        ctx.allow_send = False
        return await self.run_turn(chat_id, persona.REFLECT_PROMPT, ctx)
