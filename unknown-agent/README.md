<p align="center"><img src="assets/avatar.png" width="160" alt="Unknown"></p>

<h1 align="center">Unknown ◈</h1>
<p align="center"><i>no name. no face. just results.</i></p>

Unknown is a personal AI agent. It lives on your Android phone inside **Termux**, and you talk to it through **Telegram**. It learns who you are and how you talk, and it uses tools to actually get things done. You choose which AI powers it: Claude, GPT, Gemini, Grok, DeepSeek, Groq, Mistral, OpenRouter (including the free models), NVIDIA NIM, Cerebras, Hugging Face, local Ollama, your own endpoint, and more.

## Powers

| | |
|---|---|
| 🧠 **Remembers you** | Keeps facts about you, your projects, **and the way you talk**: dialect (Darija, Arabic, French…), slang, emoji habits, and how long you like replies. It mirrors that style. Every few messages it quietly checks whether it learned something worth saving. |
| 🔁 **Improves itself** | Writes down **lessons** when it fixes a mistake. Writes its own **skills** (step-by-step guides) for tasks it repeats. When you send `/new`, it reflects on the session and saves what matters. |
| 🔌 **Any AI provider** | Supports 25+ providers (many with free tiers) plus custom endpoints, with automatic fallback when one is busy. Switch with `/model`, which has buttons and shows each provider's live model list. Your conversation history carries over when you switch. |
| 📦 **Repos & code** | Clones any repo, then reads, runs, and edits the code. Runs any command in Termux. |
| 🌐 **Internet** | Searches the web, reads pages, finds real photos (image search), and downloads any file. With yt-dlp it can also grab videos and music. |
| 📲 **Telegram powers** | Sends photos, **albums**, videos, audio, and documents. Reacts to your messages with emojis. Sends extra messages and shows live progress during long jobs. |
| 📝 **Makes files** | Creates `.md`, `.html` (in its own dark signature style), code, PDFs, and more, then sends them to you in the chat. |
| 🎨 **Images** | Generates new images (needs an OpenAI key). It can see the photos you send it. |
| 🎤 **Voice** | Transcribes your voice notes (needs a Groq or OpenAI key). |
| ⏰ **Time** | Reminders (*"remind me in 2h"*) and recurring tasks (*"every morning at 8 send me tech news"*). |
| 📱 **Phone** | With Termux:API installed: battery, clipboard, notifications, text-to-speech, torch, and more. |

## Providers

Put any of these keys in `.env`. Add as many as you like.

| Provider | `.env` key | Notes |
|---|---|---|
| **Claude** (Anthropic) | `ANTHROPIC_API_KEY` | ⭐ Best agent. Default model `claude-opus-5-5`. Uses Claude's built-in web search, auto-summarizing of long chats, and adaptive thinking |
| OpenAI | `OPENAI_API_KEY` | Also turns on voice transcription and image generation |
| Google Gemini | `GEMINI_API_KEY` | Has a free tier |
| OpenRouter | `OPENROUTER_API_KEY` | 300+ models with one key |
| xAI Grok | `XAI_API_KEY` | |
| DeepSeek | `DEEPSEEK_API_KEY` | Cheap |
| Groq | `GROQ_API_KEY` | Very fast, has a free tier, transcribes voice notes |
| Mistral | `MISTRAL_API_KEY` | |
| Together AI | `TOGETHER_API_KEY` | |
| Moonshot Kimi | `MOONSHOT_API_KEY` | |
| Qwen (Alibaba) | `DASHSCOPE_API_KEY` | |
| 🆓 **OpenRouter Free** | `OPENROUTER_API_KEY` (same key) | Free models only. Default `openrouter/free` routes to a free model that supports tools. `/model` lists the free models that can use tools |
| 🆓 **NVIDIA NIM** | `NVIDIA_API_KEY` | Free credits at build.nvidia.com, with many open models (Llama, Kimi, DeepSeek, Qwen, Nemotron…) |
| 🆓 Cerebras | `CEREBRAS_API_KEY` | Extremely fast |
| 🆓 SambaNova | `SAMBANOVA_API_KEY` | |
| 🆓 Hugging Face | `HF_TOKEN` | One token for many hosted models |
| 🆓 Z.ai GLM | `ZAI_API_KEY` | Has free "flash" models |
| 🆓 Cohere | `COHERE_API_KEY` | Free trial key |
| 🆓 Cloudflare Workers AI | `CLOUDFLARE_API_TOKEN` + `CLOUDFLARE_ACCOUNT_ID` | Free daily quota |
| Fireworks · DeepInfra · Novita · Nebius · Hyperbolic | `FIREWORKS_API_KEY` · `DEEPINFRA_API_KEY` · `NOVITA_API_KEY` · `NEBIUS_API_KEY` · `HYPERBOLIC_API_KEY` | Cheap pay-as-you-go hosts for open models |
| Ollama (local) | `OLLAMA_MODEL` | Runs models on your phone or PC, with no API key |
| **Custom** | `CUSTOM_BASE_URL`, `CUSTOM_API_KEY`, `CUSTOM_MODEL` | Any OpenAI-compatible server: LM Studio, vLLM, LiteLLM… |
| More custom ones | `providers.json` | Copy `providers.example.json` |

🆓 marks providers with a free tier. Free tiers have rate limits and their terms change often. Set **`UNKNOWN_FALLBACKS=openrouter-free,groq,nvidia,cerebras`** and when one provider is rate-limited or down, Unknown automatically answers with the next one. It tells you when that happens.

Model names change often, so the defaults are only starting points. `/model` always shows each provider's **live** model list. Smaller models are worse at using tools. For the smartest agent, use Claude or another provider's top model.

## Setup (≈15 min)

**1. Install Termux** from [F-Droid](https://f-droid.org/packages/com.termux/). Don't use the Play Store version, it's outdated.

**2. Create your bot:** in Telegram, message **@BotFather** → `/newbot`, then copy the token. Send `/setuserpic` and upload `assets/avatar.png`.

**3. Get at least one AI key** from the table above.

**4. In Termux:**

```bash
pkg install -y git
git clone <this-repo-url> ~/video-test
cp -r ~/video-test/unknown-agent ~/unknown-agent
cd ~/unknown-agent
bash install.sh
```

The first install compiles some Rust packages for the Anthropic SDK. That takes 10–20 minutes once, so leave the screen on. It also installs `yt-dlp` and `ffmpeg`.

**5. Add your keys:** run `nano .env`, then set `TELEGRAM_BOT_TOKEN` and at least one AI key. You can add more keys later from Telegram with `/addkey`.

**6. Start it:** run `./run.sh`, then message your bot. The first time, it shows your Telegram id. Put that id in `ALLOWED_USER_IDS` in `.env`, press Ctrl+C, and run `./run.sh` again. **Only the ids in that list can control it.** This matters because it can run commands on your phone.

**Optional extras:**
- `termux-setup-storage` lets Unknown reach your Downloads and DCIM folders.
- For phone features, install the **Termux:API** app, then run `pkg install termux-api`.
- To keep it running in the background, open Android Settings → Apps → Termux → Battery → *Unrestricted*. `run.sh` already holds a wake lock.
- To start it on boot, install **Termux:Boot**, then:
  ```bash
  mkdir -p ~/.termux/boot && cp termux-boot/start-unknown ~/.termux/boot/ && chmod +x ~/.termux/boot/start-unknown
  ```

## Talk to it

Write the way you normally write, in any language. Some examples:
- *"sift lia 5 photos dyal Chefchaouen"* 🖼️ (search → download → album)
- *"clone facebook/react w fhmni kifach khdam reconciler"*
- *"make me an HTML page comparing 3 phones under 3000 MAD and send it"*
- *"download this video: https://…"*
- *"remind me tomorrow at 9:00 to call the bank"*
- *"every day at 8:00 send me a short summary of AI news"*
- 🎤 a voice note, a photo, a PDF… it handles them

### 🧠 Switching brains (history stays when you switch)

| Command | What it does |
|---|---|
| `/use` | **Quick-switch buttons** for every provider and shortcut you have |
| `/use claude` · `/use sonnet` · `/use haiku` · `/use fable` | Claude models |
| `/use gpt` · `/use gemini` · `/use grok` · `/use deepseek` · `/use reasoner` · `/use kimi` · `/use qwen` · `/use glm` | Other big models |
| `/use free` · `/use nvidia` · `/use groq` · `/use cerebras` · `/use hf` · `/use local` | Free and fast options |
| `/use groq llama-3.3-70b-versatile` | A specific model from a specific provider |
| `/use some-model-id` | Another model from the provider you're already using |
| `/model` | Buttons: pick a provider, then a model from its **live model list** (⭐ = suggested) |
| `/model nvidia` | Go straight to one provider's model list |
| `/alias work` | Save the current provider and model as `/use work`. You can also create one directly: `/alias fast groq openai/gpt-oss-20b` · `/alias del work` |

### 🔑 Keys & providers, from inside Telegram

| Command | What it does |
|---|---|
| `/providers` | All 25+ providers: ✅ configured, ➕ where to get a key |
| `/addkey nvidia nvapi-AAA nvapi-BBB` | Adds one or more keys, tests them, and **deletes your message** so the key doesn't stay in the chat |
| `/keys` | Shows your keys (masked, e.g. `…a1b2`) |
| `/delkey groq 2` · `/delkey groq all` | Removes keys you added from Telegram |
| `/addprovider lmstudio http://192.168.1.20:1234/v1 qwen-coder [key]` | Adds any OpenAI-compatible server |
| `/delprovider lmstudio` | Removes a custom provider |

**Multiple keys:** give one provider several keys, either in `.env` separated by commas (`GROQ_API_KEY=gsk_a,gsk_b`) or with `/addkey`. When a key hits its limit or stops working, Unknown moves to the next one automatically. Combined with `UNKNOWN_FALLBACKS`, which switches to another *provider*, it rarely gets stuck.

Keys you add from Telegram are saved in `~/.unknown/keys.json`. Only your Termux user can read that file.

### Everything else

| Command | What it does |
|---|---|
| `/new` | Fresh session. It reflects and saves memories, style, lessons, and skills first |
| `/memory` | Shows what it knows about you and how you talk |
| `/skills` | Lists the skills it has written for itself |
| `/reminders` | Lists scheduled reminders and tasks (`/reminders cancel <id>` removes one) |
| `/files` | Lists the files it has made |
| `/status` | Shows the provider, model, session size, and token usage |
| `/restart` | Restarts the agent (after it edits its own code) |

## Where things live

```
~/unknown-agent/          the code (Unknown can improve it; /restart to apply)
~/.unknown/memory/        USER.md · STYLE.md · MEMORY.md · LESSONS.md   ← editable by hand
~/.unknown/skills/        <skill>/SKILL.md
~/.unknown/sessions/      conversation per chat (+ archive/)
~/.unknown/logs/          daily logs (searchable by Unknown)
~/.unknown/schedule.json  reminders & scheduled tasks
~/unknown-workspace/      repos/ · files/ · downloads/ · inbox/
```

## Cost & tuning

- `UNKNOWN_EFFORT` sets how hard Claude thinks: `high` is the default. Use `medium` or `low` to save money, or `xhigh` for hard coding tasks.
- `UNKNOWN_PROVIDER` sets the default provider. You can still switch per chat with `/model`.
- `UNKNOWN_FALLBACKS` lists the backup providers to try when the current one is rate-limited or down.
- **Free setup:** get a free OpenRouter key and a free NVIDIA key, set `UNKNOWN_PROVIDER=openrouter-free` and `UNKNOWN_FALLBACKS=nvidia,groq`, and Unknown costs you nothing. Free models are less capable than Claude or the top paid models, and they're weaker at using tools.
- `UNKNOWN_MEMORY_NUDGE_EVERY=6` sets how often it does its quiet memory check. Use `0` to turn it off.
- Long Claude chats are summarized automatically on the server. Other providers get the newest part of the conversation that fits (`UNKNOWN_CONTEXT_CHARS`). Send `/new` when you change topics.

## How it's built

- `unknown_agent.py`: the Telegram bot (commands, `/model` buttons, media, voice, reminders loop)
- `brain.py`: the agent loop, sessions per chat, and the provider chosen for each chat
- `providers.py`: Claude through the official SDK, and every other provider through the OpenAI-compatible API
- `tools.py`: the tools (shell, files, repos, Telegram media, reactions, schedule…)
- `web.py`: web search, page reading, image search, downloads
- `memory.py`: memory, style, lessons, skills, and logs
- `scheduler.py`: reminders and recurring tasks
- `persona.py`: Unknown's identity, voice, and system prompt
