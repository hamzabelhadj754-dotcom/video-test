"""Configuration for Unknown. Values come from the environment or a local .env file."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _load_env(path: Path) -> None:
    """Tiny .env reader (no extra dependency). Real env vars win over the file."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if " #" in value:  # strip trailing inline comments
            value = value.split(" #", 1)[0].strip()
        os.environ.setdefault(key.strip(), value.strip('"').strip("'"))


_load_env(BASE_DIR / ".env")


def _flag(name: str, default: str = "on") -> bool:
    return os.environ.get(name, default).strip().lower() not in ("0", "off", "false", "no")


def _path(name: str, default: str) -> Path:
    return Path(os.path.expanduser(os.environ.get(name) or default))


HOME = Path.home()
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
ALLOWED_USER_IDS = {
    int(x) for x in os.environ.get("ALLOWED_USER_IDS", "").replace(" ", "").split(",") if x.strip().lstrip("-").isdigit()
}

MODEL = os.environ.get("UNKNOWN_MODEL", "claude-opus-5-5")
EFFORT = os.environ.get("UNKNOWN_EFFORT", "high")
WEB_TOOLS = _flag("UNKNOWN_WEB_TOOLS")
REFLECT_ON_NEW = _flag("UNKNOWN_REFLECT_ON_NEW")
MAX_TOOL_ROUNDS = int(os.environ.get("UNKNOWN_MAX_TOOL_ROUNDS", "40"))

DATA_DIR = _path("UNKNOWN_HOME", "~/.unknown")
WORKSPACE = _path("UNKNOWN_WORKSPACE", "~/unknown-workspace")

MEMORY_DIR = DATA_DIR / "memory"
SKILLS_DIR = DATA_DIR / "skills"
SESSIONS_DIR = DATA_DIR / "sessions"
LOGS_DIR = DATA_DIR / "logs"
TEMPLATES_DIR = BASE_DIR / "templates"

RESTART_EXIT_CODE = 3


def ensure_dirs() -> None:
    for d in (MEMORY_DIR, SKILLS_DIR, SESSIONS_DIR, LOGS_DIR, WORKSPACE, WORKSPACE / "repos",
              WORKSPACE / "files", WORKSPACE / "inbox"):
        d.mkdir(parents=True, exist_ok=True)
