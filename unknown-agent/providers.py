"""AI providers Unknown can think with.

- Claude (Anthropic) uses the official Anthropic SDK with its native features: adaptive thinking,
  server-side compaction, web search/fetch, refusal fallbacks.
- Everything else (OpenAI, Gemini, OpenRouter, Groq, DeepSeek, Mistral, xAI, Together, Moonshot,
  Qwen, Ollama, your own endpoint…) goes through the OpenAI-compatible Chat Completions protocol,
  which they all speak.

Conversations are stored in one canonical format (Anthropic-style content blocks), so you can switch
provider mid-conversation with /model and Unknown keeps the whole history.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import httpx

import config

log = logging.getLogger("unknown.providers")


# ── registry ─────────────────────────────────────────────────────────────────
# model defaults are only starting points — /model shows each provider's live model list.

PRESETS: dict[str, dict] = {
    "anthropic":  dict(label="Claude · Anthropic", kind="anthropic", key_env="ANTHROPIC_API_KEY",
                       model="claude-opus-5-5"),
    "openai":     dict(label="OpenAI", base_url="https://api.openai.com/v1", key_env="OPENAI_API_KEY",
                       model="gpt-6.2-astra"),
    "gemini":     dict(label="Google Gemini", base_url="https://generativelanguage.googleapis.com/v1beta/openai",
                       key_env="GEMINI_API_KEY", model="gemini-3.8-flash"),
    "openrouter": dict(label="OpenRouter (300+ models)", base_url="https://openrouter.ai/api/v1",
                       key_env="OPENROUTER_API_KEY", model="openrouter/auto"),
    "xai":        dict(label="xAI Grok", base_url="https://api.x.ai/v1", key_env="XAI_API_KEY", model="grok-latest"),
    "deepseek":   dict(label="DeepSeek", base_url="https://api.deepseek.com/v1", key_env="DEEPSEEK_API_KEY",
                       model="deepseek-chat"),
    "groq":       dict(label="Groq (fast)", base_url="https://api.groq.com/openai/v1", key_env="GROQ_API_KEY",
                       model="openai/gpt-oss-120b"),
    "mistral":    dict(label="Mistral", base_url="https://api.mistral.ai/v1", key_env="MISTRAL_API_KEY",
                       model="mistral-large-latest"),
    "together":   dict(label="Together AI", base_url="https://api.together.xyz/v1", key_env="TOGETHER_API_KEY",
                       model="meta-llama/Llama-3.3-70B-Instruct-Turbo"),
    "moonshot":   dict(label="Moonshot Kimi", base_url="https://api.moonshot.ai/v1", key_env="MOONSHOT_API_KEY",
                       model="kimi-latest"),
    "qwen":       dict(label="Qwen · Alibaba", base_url="https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
                       key_env="DASHSCOPE_API_KEY", model="qwen-max"),
    # ── free / free-tier friendly ──
    "openrouter-free": dict(label="🆓 OpenRouter Free models", base_url="https://openrouter.ai/api/v1",
                       key_env="OPENROUTER_API_KEY", model="openrouter/free", model_filter="free"),
    "nvidia":     dict(label="🆓 NVIDIA NIM", base_url="https://integrate.api.nvidia.com/v1", key_env="NVIDIA_API_KEY",
                       model="meta/llama-3.3-70b-instruct"),
    "cerebras":   dict(label="🆓 Cerebras (ultra fast)", base_url="https://api.cerebras.ai/v1",
                       key_env="CEREBRAS_API_KEY", model="gpt-oss-120b"),
    "sambanova":  dict(label="🆓 SambaNova", base_url="https://api.sambanova.ai/v1", key_env="SAMBANOVA_API_KEY",
                       model="Meta-Llama-3.3-70B-Instruct"),
    "huggingface": dict(label="🆓 Hugging Face", base_url="https://router.huggingface.co/v1", key_env="HF_TOKEN",
                       model="openai/gpt-oss-120b"),
    "zai":        dict(label="🆓 Z.ai GLM", base_url="https://api.z.ai/api/paas/v4", key_env="ZAI_API_KEY",
                       model="glm-4.5-flash"),
    "cohere":     dict(label="🆓 Cohere", base_url="https://api.cohere.ai/compatibility/v1", key_env="COHERE_API_KEY",
                       model="command-a-03-2025"),
    "cloudflare": dict(label="🆓 Cloudflare Workers AI",
                       base_url="https://api.cloudflare.com/client/v4/accounts/{CLOUDFLARE_ACCOUNT_ID}/ai/v1",
                       key_env="CLOUDFLARE_API_TOKEN", model="@cf/meta/llama-3.3-70b-instruct-fp8-fast",
                       needs_env="CLOUDFLARE_ACCOUNT_ID"),
    # ── more paid / pay-as-you-go ──
    "fireworks":  dict(label="Fireworks AI", base_url="https://api.fireworks.ai/inference/v1",
                       key_env="FIREWORKS_API_KEY", model="accounts/fireworks/models/llama-v3p3-70b-instruct"),
    "deepinfra":  dict(label="DeepInfra", base_url="https://api.deepinfra.com/v1/openai", key_env="DEEPINFRA_API_KEY",
                       model="meta-llama/Llama-3.3-70B-Instruct"),
    "novita":     dict(label="Novita AI", base_url="https://api.novita.ai/v3/openai", key_env="NOVITA_API_KEY",
                       model="meta-llama/llama-3.3-70b-instruct"),
    "nebius":     dict(label="Nebius AI Studio", base_url="https://api.studio.nebius.com/v1", key_env="NEBIUS_API_KEY",
                       model="meta-llama/Llama-3.3-70B-Instruct"),
    "hyperbolic": dict(label="Hyperbolic", base_url="https://api.hyperbolic.xyz/v1", key_env="HYPERBOLIC_API_KEY",
                       model="meta-llama/Llama-3.3-70B-Instruct"),
    # ── local / your own ──
    "ollama":     dict(label="Ollama (local)", base_url="http://localhost:11434/v1", key_env="", keyless=True,
                       model="llama3.2", enable_env="OLLAMA_MODEL"),
    "custom":     dict(label="Custom endpoint", base_url_env="CUSTOM_BASE_URL", key_env="CUSTOM_API_KEY",
                       keyless=True, model="", enable_env="CUSTOM_BASE_URL"),
}


# Suggested models per provider, shown first in /model (only if the provider's live list still has them).
SUGGESTED: dict[str, list[str]] = {
    "anthropic": ["claude-opus-5-5", "claude-fable-5-2", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-opus-5"],
    "openai": ["gpt-6.2-astra", "gpt-6.2-sol"],
    "gemini": ["gemini-3.8-flash", "gemini-3.7-flash"],
    "openrouter": ["openrouter/auto", "openrouter/free"],
    "openrouter-free": ["openrouter/free"],
    "xai": ["grok-latest", "grok-4.7", "grok-4.6"],
    "deepseek": ["deepseek-chat", "deepseek-reasoner"],
    "groq": ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "llama-3.3-70b-versatile"],
    "mistral": ["mistral-large-latest", "mistral-medium-latest", "codestral-latest", "mistral-small-latest"],
    "moonshot": ["kimi-latest"],
    "qwen": ["qwen-max", "qwen-plus", "qwen-turbo"],
    "nvidia": ["meta/llama-3.3-70b-instruct", "moonshotai/kimi-k2.6", "google/gemma-4-31b-it"],
    "cerebras": ["gpt-oss-120b", "llama-3.3-70b"],
    "huggingface": ["openai/gpt-oss-120b", "openai/gpt-oss-20b"],
    "zai": ["glm-4.5-flash"],
    "cohere": ["command-a-03-2025"],
}

SIGNUP = {
    "anthropic": "platform.claude.com", "openai": "platform.openai.com", "gemini": "aistudio.google.com/apikey",
    "openrouter": "openrouter.ai/keys", "openrouter-free": "openrouter.ai/keys", "xai": "console.x.ai",
    "deepseek": "platform.deepseek.com", "groq": "console.groq.com", "mistral": "console.mistral.ai",
    "together": "api.together.ai", "moonshot": "platform.moonshot.ai", "qwen": "dashscope-intl.aliyuncs.com",
    "nvidia": "build.nvidia.com", "cerebras": "cloud.cerebras.ai", "sambanova": "cloud.sambanova.ai",
    "huggingface": "huggingface.co/settings/tokens", "zai": "z.ai", "cohere": "dashboard.cohere.com",
    "cloudflare": "dash.cloudflare.com", "fireworks": "fireworks.ai", "deepinfra": "deepinfra.com",
    "novita": "novita.ai", "nebius": "studio.nebius.com", "hyperbolic": "hyperbolic.xyz",
}


@dataclass
class ProviderConfig:
    name: str
    label: str
    kind: str              # "anthropic" | "openai"
    model: str
    api_keys: list[str] = field(default_factory=list)   # several keys → rotated on rate limits / bad keys
    base_url: str = ""
    headers: dict = field(default_factory=dict)
    model_filter: str = ""    # "free" → only show free models in /model

    @property
    def api_key(self) -> str:
        return self.api_keys[0] if self.api_keys else ""


# ── keys & custom providers added from Telegram (stored in ~/.unknown, never in the repo) ──

KEYS_FILE = config.DATA_DIR / "keys.json"
CUSTOM_FILE = config.DATA_DIR / "custom_providers.json"


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _write_private(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1), encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def split_keys(value: str) -> list[str]:
    return [k for k in re.split(r"[,\s]+", value or "") if k]


def stored_keys() -> dict[str, list[str]]:
    return _read_json(KEYS_FILE, {})


def add_keys(name: str, keys: list[str]) -> int:
    data = stored_keys()
    current = data.setdefault(name, [])
    added = [k for k in keys if k not in current]
    current.extend(added)
    _write_private(KEYS_FILE, data)
    return len(added)


def remove_keys(name: str, which: str = "all") -> int:
    data = stored_keys()
    keys = data.get(name, [])
    if which == "all":
        removed = len(keys)
        data.pop(name, None)
    elif which.isdigit() and 1 <= int(which) <= len(keys):
        keys.pop(int(which) - 1)
        removed = 1
    else:
        return 0
    _write_private(KEYS_FILE, data)
    return removed


def custom_providers() -> list[dict]:
    return _read_json(CUSTOM_FILE, [])


def add_custom_provider(name: str, base_url: str, model: str, key: str = "") -> None:
    items = [i for i in custom_providers() if i["name"] != name]
    items.append({"name": name, "label": f"🔧 {name}", "base_url": base_url.rstrip("/"), "model": model})
    _write_private(CUSTOM_FILE, items)
    if key:
        add_keys(name, [key])


def remove_custom_provider(name: str) -> bool:
    items = custom_providers()
    keep = [i for i in items if i["name"] != name]
    _write_private(CUSTOM_FILE, keep)
    remove_keys(name)
    return len(keep) != len(items)


def mask(key: str) -> str:
    return f"…{key[-4:]}" if len(key) > 8 else "…"


def load_providers() -> dict[str, ProviderConfig]:
    """Every provider that has a key (or is explicitly enabled). Extra ones can come from providers.json."""
    found: dict[str, ProviderConfig] = {}
    saved = stored_keys()
    for name, p in PRESETS.items():
        keys = split_keys(os.environ.get(p["key_env"], "")) if p.get("key_env") else []
        keys += [k for k in saved.get(name, []) if k not in keys]
        if name == "openrouter-free":  # shares OpenRouter's keys
            keys += [k for k in saved.get("openrouter", []) if k not in keys]
        enable = os.environ.get(p.get("enable_env", ""), "").strip() if p.get("enable_env") else ""
        if not keys and not (p.get("keyless") and enable):
            continue
        if p.get("needs_env") and not os.environ.get(p["needs_env"], "").strip():
            continue
        up = re.sub(r"\W", "_", name.upper())
        model = os.environ.get(f"{up}_MODEL") or (os.environ.get("UNKNOWN_MODEL") if name == "anthropic" else "") \
            or p["model"]
        base = os.environ.get(p["base_url_env"], "") if p.get("base_url_env") else os.environ.get(f"{up}_BASE_URL", "")
        base = (base or p.get("base_url", "")).format_map(os.environ).rstrip("/")
        found[name] = ProviderConfig(name, p["label"], p.get("kind", "openai"), model.strip(), keys, base,
                                     model_filter=p.get("model_filter", ""))
    for name in ("openrouter", "openrouter-free"):
        if name in found:
            found[name].headers.update({"X-Title": "Unknown agent"})

    extra = config.BASE_DIR / "providers.json"
    items = _read_json(extra, []) if extra.exists() else []
    for item in items + custom_providers():
        try:
            keys = split_keys(item.get("api_key", "")) + split_keys(os.environ.get(item.get("api_key_env", ""), ""))
            keys += [k for k in saved.get(item["name"], []) if k not in keys]
            found[item["name"]] = ProviderConfig(item["name"], item.get("label", item["name"]),
                                                 item.get("kind", "openai"), item["model"], keys,
                                                 item.get("base_url", "").rstrip("/"), item.get("headers", {}))
        except (KeyError, TypeError) as e:
            log.error("custom provider ignored (%s): %s", e, item)
    return found


def default_provider(providers: dict[str, ProviderConfig]) -> str | None:
    wanted = os.environ.get("UNKNOWN_PROVIDER", "").strip()
    if wanted in providers:
        return wanted
    return next(iter(providers), None)


# ── common result type ──────────────────────────────────────────────────────

@dataclass
class Reply:
    content: list[dict]          # canonical (Anthropic-style) blocks to store in history
    stop: str                    # end_turn | tool_use | max_tokens | refusal | pause_turn
    notes: list[str]             # short progress notes for the Telegram status line
    usage: dict


class ProviderError(Exception):
    def __init__(self, message: str, rollback: bool = False, busy: bool = False):
        super().__init__(message)
        self.rollback = rollback   # the request itself was bad → undo this turn so history stays clean
        self.busy = busy           # rate limit / overload → worth trying a fallback provider


class HistoryMismatch(Exception):
    """Claude can't verify earlier reasoning blocks against the history → strip them and retry."""


# ── Claude ───────────────────────────────────────────────────────────────────

# Feature support by model family (see the Claude docs; older models get a plainer request).
_FALLBACK_MODELS = {"claude-opus-5-5", "claude-fable-5-2", "claude-fable-5-1", "claude-opus-5", "claude-sonnet-5-5"}
_UPDATES_MODELS = {"claude-opus-5-5", "claude-fable-5-2", "claude-fable-5-1", "claude-fable-5", "claude-sonnet-5-5"}
_LEGACY_MARKERS = ("claude-3", "haiku-4-5", "sonnet-4-5", "opus-4-5", "opus-4-1", "opus-4-0", "sonnet-4-0",
                   "sonnet-4-2", "opus-4-2")


class AnthropicProvider:
    def __init__(self, cfg: ProviderConfig):
        import anthropic  # imported lazily so other providers work even if it isn't installed
        self.anthropic = anthropic
        self.cfg = cfg
        self.keys = cfg.api_keys or [None]
        self.idx = 0
        self._clients: dict[int, object] = {}

    @property
    def client(self):
        if self.idx not in self._clients:
            self._clients[self.idx] = self.anthropic.AsyncAnthropic(
                api_key=self.keys[self.idx], max_retries=3 if len(self.keys) == 1 else 1,
                **({"base_url": self.cfg.base_url} if self.cfg.base_url else {}))
        return self._clients[self.idx]

    @client.setter
    def client(self, value):  # used by tests to inject a client
        self._clients[self.idx] = value

    async def complete(self, model: str, system: str, messages: list[dict], tools: list[dict]) -> Reply:
        """Rotate to the next API key when one is rate-limited or rejected."""
        a = self.anthropic
        for turn in range(len(self.keys)):
            try:
                return await self._complete(model, system, messages, tools)
            except ProviderError as e:
                cause = e.__cause__
                rotatable = isinstance(cause, (a.RateLimitError, a.AuthenticationError, a.PermissionDeniedError))
                if not rotatable or turn == len(self.keys) - 1:
                    raise
                log.warning("Claude key %s failed (%s) → next key", mask(self.keys[self.idx] or ""), type(cause).__name__)
                self.idx = (self.idx + 1) % len(self.keys)
        raise ProviderError("Claude: no working key")

    def _legacy(self, model: str) -> bool:
        return any(m in model for m in _LEGACY_MARKERS)

    def server_tools(self, model: str) -> list[dict]:
        if self._legacy(model):
            return [{"type": "web_search_20250305", "name": "web_search", "max_uses": 5},
                    {"type": "web_fetch_20250910", "name": "web_fetch", "max_uses": 5}]
        return [{"type": "web_search_20260209", "name": "web_search", "max_uses": 5},
                {"type": "web_fetch_20260209", "name": "web_fetch", "max_uses": 5}]

    async def _complete(self, model: str, system: str, messages: list[dict], tools: list[dict]) -> Reply:
        a = self.anthropic
        legacy = self._legacy(model)
        betas, params = [], {}
        if not legacy:
            betas.append("compact-2026-01-12")  # long chats get summarized server-side
            params["context_management"] = {"edits": [{"type": "compact_20260112"}]}
            params["output_config"] = {"effort": config.EFFORT}
            params["thinking"] = {"type": "adaptive"}
        if model in _UPDATES_MODELS:
            betas.append("thinking-display-updates-2026-08-18")  # progress notes between tool calls
            params["thinking"] = {"type": "adaptive", "display": "updates"}
        if model in _FALLBACK_MODELS:
            betas.append("server-side-fallback-2026-07-01")  # declined request → rerun on a fallback model
            params["fallbacks"] = "default"
        if betas:
            params["betas"] = betas
        try:
            async with self.client.beta.messages.stream(
                model=model, max_tokens=64000 if not legacy else 16000,
                system=[{"type": "text", "text": system}], messages=messages, tools=tools,
                cache_control={"type": "ephemeral"}, **params,
            ) as stream:
                resp = await stream.get_final_message()
        except a.BadRequestError as e:
            if "signature" in str(e):
                raise HistoryMismatch(str(e)) from e
            raise ProviderError(f"Claude rejected the request: {e.message}", rollback=True) from e
        except (a.AuthenticationError, a.PermissionDeniedError, a.NotFoundError) as e:
            raise ProviderError(f"Claude: {e.message} (check ANTHROPIC_API_KEY / the model name)", rollback=True) from e
        except a.APIError as e:
            busy = isinstance(e, a.APIConnectionError) or getattr(e, "status_code", 0) in (429, 529) \
                or getattr(e, "status_code", 0) >= 500
            raise ProviderError(f"Claude API error: {e}", busy=busy) from e

        content = [b.to_dict() for b in resp.content]
        texts = [b.text for b in resp.content if b.type == "text" and b.text.strip()]
        notes = [b.thinking for b in resp.content if b.type == "thinking" and b.thinking.strip()]
        has_tools = any(b.type == "tool_use" for b in resp.content)
        return Reply(content, resp.stop_reason or "end_turn", notes + (texts if has_tools else []),
                     resp.usage.to_dict() if resp.usage else {})

    async def list_models(self) -> list[str]:
        ids = []
        async for m in self.client.models.list(limit=100):
            ids.append(m.id)
        return ids


# ── OpenAI-compatible (everyone else) ───────────────────────────────────────

_SKIP_MODEL_WORDS = ("embed", "tts", "whisper", "dall-e", "moderation", "realtime", "transcribe", "audio",
                     "image", "rerank", "guard", "search-preview", "babbage", "davinci", "computer-use")


def _safe_id(raw: str | None, used: set[str]) -> str:
    tid = re.sub(r"[^a-zA-Z0-9_-]", "_", raw or "") or f"toolu_{uuid.uuid4().hex[:20]}"
    while tid in used:
        tid += "_"
    used.add(tid)
    return tid


def to_openai_messages(system: str, messages: list[dict], max_chars: int) -> list[dict]:
    """Canonical (Anthropic-style) history → OpenAI chat messages, trimmed to fit."""
    out: list[dict] = []
    # images older than the last 3 user messages become a placeholder (they're heavy)
    user_idx = [i for i, m in enumerate(messages) if m["role"] == "user"]
    keep_images_from = user_idx[-3] if len(user_idx) >= 3 else 0

    for i, m in enumerate(messages):
        content = m["content"]
        if isinstance(content, str):
            out.append({"role": m["role"], "content": content})
            continue
        if m["role"] == "assistant":
            texts, calls = [], []
            for b in content:
                t = b.get("type")
                if t == "text" and b.get("text"):
                    texts.append(b["text"])
                elif t == "compaction" and b.get("content"):
                    texts.append(f"[summary of the earlier conversation]\n{b['content']}")
                elif t == "tool_use":
                    calls.append({"id": b["id"], "type": "function",
                                  "function": {"name": b["name"], "arguments": json.dumps(b.get("input", {}),
                                                                                          ensure_ascii=False)}})
            if texts or calls:
                msg = {"role": "assistant", "content": "\n\n".join(texts) or None}
                if calls:
                    msg["tool_calls"] = calls
                out.append(msg)
            continue
        # user turn: tool results first, then text/images
        parts = []
        for b in content:
            t = b.get("type")
            if t == "tool_result":
                c = b.get("content", "")
                if isinstance(c, list):
                    c = "\n".join(x.get("text", "") for x in c if isinstance(x, dict))
                out.append({"role": "tool", "tool_call_id": b["tool_use_id"], "content": str(c) or "(empty)"})
            elif t == "text":
                parts.append({"type": "text", "text": b["text"]})
            elif t == "image":
                src = b.get("source", {})
                if i >= keep_images_from and src.get("type") == "base64":
                    parts.append({"type": "image_url",
                                  "image_url": {"url": f"data:{src['media_type']};base64,{src['data']}"}})
                else:
                    parts.append({"type": "text", "text": "[an image was shared here]"})
        if parts:
            if all(p["type"] == "text" for p in parts):
                out.append({"role": "user", "content": "\n".join(p["text"] for p in parts)})
            else:
                out.append({"role": "user", "content": parts})

    # trim from the front: keep the newest messages, start on a plain user message
    def size(msg):
        return len(json.dumps(msg, ensure_ascii=False))
    total = sum(size(x) for x in out)
    start = 0
    while total > max_chars and start < len(out) - 1:
        total -= size(out[start])
        start += 1
    while start < len(out) - 1 and (out[start]["role"] != "user"):
        start += 1
    trimmed = out[start:]
    if start:
        note = "[older messages were trimmed to fit the context window — use search_history if you need them]"
        if trimmed and trimmed[0]["role"] == "user" and isinstance(trimmed[0]["content"], str):
            trimmed[0] = {"role": "user", "content": f"{note}\n\n{trimmed[0]['content']}"}
        else:
            trimmed.insert(0, {"role": "user", "content": note})
    return [{"role": "system", "content": system}] + trimmed


def to_openai_tools(tools: list[dict]) -> list[dict]:
    out = []
    for t in tools:
        if "input_schema" not in t:
            continue  # Claude server tools have no OpenAI equivalent
        schema = {k: v for k, v in t["input_schema"].items() if k != "additionalProperties"}
        out.append({"type": "function", "function": {"name": t["name"], "description": t.get("description", ""),
                                                     "parameters": schema}})
    return out


class OpenAICompatProvider:
    def __init__(self, cfg: ProviderConfig, transport: httpx.AsyncBaseTransport | None = None):
        self.cfg = cfg
        self.keys = cfg.api_keys
        self.idx = 0
        headers = {"Content-Type": "application/json", **cfg.headers}
        self.http = httpx.AsyncClient(base_url=cfg.base_url, headers=headers, timeout=httpx.Timeout(600, connect=20),
                                      transport=transport)
        self._fallback_ready = bool(os.environ.get("UNKNOWN_FALLBACKS", "").strip())  # fail fast if we can fall back

    def _auth(self) -> dict:
        return {"Authorization": f"Bearer {self.keys[self.idx]}"} if self.keys else {}

    def _rotate(self, status: int) -> bool:
        if len(self.keys) < 2:
            return False
        log.warning("%s key %s got %s → next key", self.cfg.label, mask(self.keys[self.idx]), status)
        self.idx = (self.idx + 1) % len(self.keys)
        return True

    async def _post(self, path: str, payload: dict) -> dict:
        rotations = failures = 0
        while True:
            try:
                r = await self.http.post(path, json=payload, headers=self._auth())
            except httpx.HTTPError as e:
                failures += 1
                if failures >= 4:
                    raise ProviderError(f"{self.cfg.label}: network error {type(e).__name__}: {e}") from e
                await asyncio.sleep(2 ** failures)
                continue
            # bad / exhausted key → try the next key first
            if r.status_code in (401, 403, 429) and rotations < len(self.keys) - 1 and self._rotate(r.status_code):
                rotations += 1
                continue
            if r.status_code in (408, 429) or r.status_code >= 500:
                failures += 1
                if failures >= 4 or (failures >= 2 and self._fallback_ready):
                    raise ProviderError(f"{self.cfg.label} is busy or rate-limited ({r.status_code}): {r.text[:300]}",
                                        busy=True)
                try:
                    wait = float(r.headers.get("retry-after", 2 ** failures))
                except ValueError:
                    wait = 2 ** failures
                await asyncio.sleep(min(wait, 30))
                continue
            if r.status_code >= 400:
                hint = " (all keys tried)" if len(self.keys) > 1 and r.status_code in (401, 403) else ""
                raise ProviderError(f"{self.cfg.label} error {r.status_code}{hint}: {r.text[:500]}", rollback=True)
            return r.json()

    async def complete(self, model: str, system: str, messages: list[dict], tools: list[dict]) -> Reply:
        payload = {"model": model, "messages": to_openai_messages(system, messages, config.CONTEXT_CHARS)}
        oa_tools = to_openai_tools(tools)
        if oa_tools:
            payload["tools"] = oa_tools
        data = await self._post("/chat/completions", payload)
        if not data.get("choices"):
            raise ProviderError(f"{self.cfg.label} returned no answer: {str(data)[:300]}")
        choice = data["choices"][0]
        msg = choice.get("message") or {}
        text = msg.get("content") or ""
        if isinstance(text, list):
            text = "".join(p.get("text", "") for p in text if isinstance(p, dict))
        reasoning = msg.get("reasoning_content") or msg.get("reasoning") or ""

        content, used = [], set()
        if text.strip():
            content.append({"type": "text", "text": text})
        for call in msg.get("tool_calls") or []:
            fn = call.get("function", {})
            raw = fn.get("arguments") or "{}"
            try:
                args = json.loads(raw) if isinstance(raw, str) else raw
            except json.JSONDecodeError:
                args = {"__invalid_json__": raw[:500]}
            content.append({"type": "tool_use", "id": _safe_id(call.get("id"), used), "name": fn.get("name", "?"),
                            "input": args if isinstance(args, dict) else {"__invalid_json__": str(args)[:500]}})

        finish = choice.get("finish_reason")
        if any(b["type"] == "tool_use" for b in content):
            stop = "tool_use"
        elif finish == "length":
            stop = "max_tokens"
        elif finish == "content_filter":
            stop = "refusal"
        else:
            stop = "end_turn"
        u = data.get("usage") or {}
        notes = ([reasoning[-300:]] if reasoning and stop == "tool_use" else []) + \
                ([text] if text.strip() and stop == "tool_use" else [])
        return Reply(content or [{"type": "text", "text": "…"}], stop, notes,
                     {"input_tokens": u.get("prompt_tokens"), "output_tokens": u.get("completion_tokens")})

    async def list_models(self) -> list[str]:
        r = await self.http.get("/models", headers=self._auth())
        r.raise_for_status()
        data = r.json()
        items = [m for m in (data.get("data", data) if isinstance(data, dict) else data) if isinstance(m, dict)]
        if self.cfg.model_filter == "free":  # OpenRouter: free variants that can use tools
            items = [m for m in items if str(m.get("id", "")).endswith(":free")
                     and "tools" in (m.get("supported_parameters") or ["tools"])]
        ids = [(m.get("id") or m.get("name", "")).removeprefix("models/") for m in items]
        return [i for i in ids if i and not any(w in i.lower() for w in _SKIP_MODEL_WORDS)]


def make(cfg: ProviderConfig):
    return AnthropicProvider(cfg) if cfg.kind == "anthropic" else OpenAICompatProvider(cfg)


# ── extras: voice transcription + image generation ──────────────────────────

async def transcribe(audio: Path) -> str | None:
    """Speech → text with Groq or OpenAI Whisper, if either key is set."""
    options = [("GROQ_API_KEY", "https://api.groq.com/openai/v1", os.environ.get("GROQ_STT_MODEL", "whisper-large-v3-turbo")),
               ("OPENAI_API_KEY", "https://api.openai.com/v1", os.environ.get("OPENAI_STT_MODEL", "whisper-1"))]
    for env, base, model in options:
        key = os.environ.get(env, "").strip()
        if not key:
            continue
        try:
            async with httpx.AsyncClient(timeout=120) as http:
                r = await http.post(f"{base}/audio/transcriptions", headers={"Authorization": f"Bearer {key}"},
                                    data={"model": model},
                                    files={"file": (audio.name if audio.suffix else "voice.ogg", audio.read_bytes())})
            if r.status_code < 400:
                return r.json().get("text", "").strip()
            log.warning("transcription via %s failed: %s %s", env, r.status_code, r.text[:200])
        except httpx.HTTPError as e:
            log.warning("transcription via %s failed: %s", env, e)
    return None


def can_generate_images() -> bool:
    return bool(os.environ.get("OPENAI_API_KEY", "").strip())


async def generate_image(prompt: str, size: str = "1024x1024") -> Path:
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    model = os.environ.get("IMAGE_MODEL", "gpt-image-1")
    async with httpx.AsyncClient(timeout=300) as http:
        r = await http.post("https://api.openai.com/v1/images/generations",
                            headers={"Authorization": f"Bearer {key}"},
                            json={"model": model, "prompt": prompt, "size": size, "n": 1})
        if r.status_code >= 400:
            raise RuntimeError(f"image generation failed ({r.status_code}): {r.text[:300]} "
                               f"— set IMAGE_MODEL in .env if the model name changed")
        item = r.json()["data"][0]
        if item.get("b64_json"):
            data = base64.b64decode(item["b64_json"])
        else:
            data = (await http.get(item["url"])).content
    folder = config.WORKSPACE / "files" / "images"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{re.sub(r'[^a-z0-9]+', '-', prompt.lower())[:40].strip('-') or 'image'}-{uuid.uuid4().hex[:6]}.png"
    path.write_bytes(data)
    return path
