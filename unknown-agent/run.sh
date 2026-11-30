#!/data/data/com.termux/files/usr/bin/bash
# Keeps Unknown alive: holds a wake lock so Android doesn't freeze it, restarts on crash or /restart.
cd "$(dirname "$0")"
command -v termux-wake-lock >/dev/null && termux-wake-lock

while true; do
  python unknown_agent.py
  code=$?
  if [ "$code" -eq 0 ] || [ "$code" -eq 130 ]; then
    echo "◈ Unknown stopped."
    break
  fi
  if [ "$code" -eq 3 ]; then
    echo "◈ restarting…"
  else
    echo "◈ crashed (exit $code) — restarting in 5s (Ctrl+C to stop)"
    sleep 5
  fi
done

command -v termux-wake-unlock >/dev/null && termux-wake-unlock
