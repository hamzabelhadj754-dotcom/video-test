#!/data/data/com.termux/files/usr/bin/bash
# Unknown ◈ — one-time setup for Termux
set -e
cd "$(dirname "$0")"

echo "◈ updating Termux packages…"
pkg update -y
# rust + binutils: the Anthropic SDK needs pydantic-core and jiter, which compile from source on Termux
pkg install -y python git rust binutils

# maturin (used to build those Rust packages) needs to know the Android API level
export ANDROID_API_LEVEL="$(getprop ro.build.version.sdk)"

echo "◈ installing python packages (first time can take 10–20 min while Rust compiles)…"
pip install --upgrade pip
pip install -r requirements.txt

echo "◈ installing power tools (video downloads, media conversion)…"
pip install -U yt-dlp || echo "  (yt-dlp failed — Unknown can retry later)"
pkg install -y ffmpeg || echo "  (ffmpeg failed — optional)"

if [ ! -f .env ]; then
  cp .env.example .env
  echo "◈ created .env — open it and add your keys:  nano .env"
fi

chmod +x run.sh
echo
echo "◈ done. Next:"
echo "   1) nano .env            (TELEGRAM_BOT_TOKEN + at least one AI provider key)"
echo "   2) ./run.sh             (then message your bot on Telegram)"
echo "   optional: termux-setup-storage   (lets Unknown reach your Downloads/DCIM)"
echo "   optional: install the Termux:API app, then: pkg install termux-api  (battery, camera, clipboard, TTS…)"
