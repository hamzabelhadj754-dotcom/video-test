<p align="center"><img src="assets/avatar.png" width="160" alt="Unknown"></p>

<h1 align="center">Unknown ◈</h1>
<p align="center"><i>no name. no face. just results.</i></p>

Unknown is a personal AI agent. It runs on your Android phone inside **Termux**, and you talk to it through **Telegram**. Claude is the brain behind it.

## Powers

| Power | How it works |
|---|---|
| 🧠 **Memory** | Saves facts about you and your projects in `~/.unknown/memory/*.md`. Every new session starts with them loaded. It can also search old conversations. |
| 🔁 **Self-improvement** | Records **lessons** when it fixes a mistake or you correct it. Writes its own **skills** (step-by-step procedures) for tasks it will repeat. When you send `/new`, it reflects on the session and saves what matters. |
| 📦 **Repos** | `clone_repo owner/name` downloads any git repo into its workspace. It can then read, run, and change the code. |
| 📝 **Files → chat** | Creates `.md`, `.html` (in its own signature dark style), code, or any other file, then **sends the file to you in Telegram**. |
| 🖥️ **Shell** | Runs commands in Termux (`pkg`, `git`, `python`, `node`, …). |
| 🌐 **Web** | Searches the web and reads pages. |
| 👁️ **Eyes** | Send it photos or documents. It can see images and read your files. |

## Setup (≈15 min)

**1. Install Termux** from [F-Droid](https://f-droid.org/packages/com.termux/). Don't use the Play Store version, it's outdated.

**2. Create your bot:** in Telegram, message **@BotFather** → `/newbot`. Pick a name (e.g. *Unknown*) and copy the token. Send `/setuserpic` and upload `assets/avatar.png` to give it its face.

**3. Get a Claude API key** at <https://platform.claude.com> → API keys.

**4. In Termux:**

```bash
pkg install -y git
git clone <this-repo-url> ~/video-test
cp -r ~/video-test/unknown-agent ~/unknown-agent
cd ~/unknown-agent
bash install.sh
```

The first install compiles some Rust packages for the Anthropic SDK. That takes 10–20 minutes once, so leave the screen on.

**5. Add your keys:** run `nano .env` and set `TELEGRAM_BOT_TOKEN` and `ANTHROPIC_API_KEY`.

**6. Start it:** run `./run.sh`, then message your bot. The first time, it answers *"I don't know you"* and shows your Telegram id. Put that id in `ALLOWED_USER_IDS` in `.env`, press Ctrl+C, and run `./run.sh` again. **Only the ids in that list can control it.** This matters because Unknown can run commands on your phone.

**Optional:**
- `termux-setup-storage` lets Unknown reach your Downloads and DCIM folders (`~/storage/shared`).
- To keep it running in the background, open Android Settings → Apps → Termux → Battery → *Unrestricted*. `run.sh` already holds a wake lock.
- To start it on boot, install the **Termux:Boot** app, then:
  ```bash
  mkdir -p ~/.termux/boot && cp termux-boot/start-unknown ~/.termux/boot/ && chmod +x ~/.termux/boot/start-unknown
  ```

## Talking to it

Just write normally, in any language. Some examples:
- *"clone facebook/react and tell me how the reconciler works"*
- *"make me an HTML page that compares 3 phones under 3000 MAD and send it"*
- *"write a study plan for my exams as markdown"*
- *"remember that my laptop is a ThinkPad and I code in Python"*

| Command | What it does |
|---|---|
| `/new` | Ends the session (Unknown reflects and saves memories, lessons, and skills first) and starts fresh |
| `/memory` | Shows what it remembers about you |
| `/skills` | Lists the skills it has written for itself |
| `/files` | Lists the files it has made |
| `/status` | Shows the model, session size, and token usage |
| `/restart` | Restarts the agent (use this after it edits its own code) |

## Where things live

```
~/unknown-agent/          the code (Unknown can improve it; /restart to apply)
~/.unknown/memory/        USER.md · MEMORY.md · LESSONS.md   ← editable by hand
~/.unknown/skills/        <skill>/SKILL.md
~/.unknown/sessions/      conversation state per chat (+ archive/)
~/.unknown/logs/          daily logs (searchable)
~/unknown-workspace/      repos/ · files/ · inbox/
```

## Cost & tuning (`.env`)

- `UNKNOWN_EFFORT` defaults to `high`. Use `medium` or `low` for cheaper, faster replies, or `xhigh` for hard coding work.
- `UNKNOWN_MODEL` defaults to `claude-opus-5-5`.
- `UNKNOWN_WEB_TOOLS=off` turns off web search and fetch.
- `UNKNOWN_REFLECT_ON_NEW=off` skips the reflection call when you send `/new`.

Long chats are summarized automatically on the server, so they don't grow forever. Prompt caching keeps repeat turns cheaper. Send `/new` when you switch topics.

## How it's built

- `unknown_agent.py`: the Telegram bot (commands, photos, files, progress messages)
- `brain.py`: the Claude agent loop and the sessions saved per chat
- `tools.py`: tool definitions and their implementations on the phone
- `memory.py`: memory, lessons, skills, and logs
- `persona.py`: Unknown's identity and system prompt
- `templates/unknown.html`: the signature look for HTML files it creates
