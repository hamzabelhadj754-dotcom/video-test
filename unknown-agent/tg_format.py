"""Turn Claude's markdown into Telegram-safe HTML and split long replies."""
import html
import re

LIMIT = 3800  # Telegram max is 4096; leave room for tags


def split_markdown(text: str, limit: int = LIMIT) -> list[str]:
    """Split on line boundaries, keeping ``` code fences balanced across chunks."""
    chunks, cur, in_fence, fence_open = [], "", False, "```"
    for line in text.splitlines(keepends=True):
        while len(line) > limit:  # a single monster line
            line_part, line = line[:limit], line[limit:]
            if cur:
                chunks.append(cur + ("```\n" if in_fence else ""))
                cur = fence_open + "\n" if in_fence else ""
            chunks.append(line_part)
        if len(cur) + len(line) > limit and cur:
            chunks.append(cur + ("\n```" if in_fence else ""))
            cur = fence_open + "\n" if in_fence else ""
        cur += line
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            if in_fence:
                fence_open = stripped
    if cur.strip():
        chunks.append(cur)
    return chunks or [text]


def _inline(text: str) -> str:
    text = html.escape(text, quote=False)
    codes: list[str] = []

    def keep_code(m):
        codes.append(m.group(1))
        return f"\x00{len(codes) - 1}\x00"

    text = re.sub(r"`([^`\n]+)`", keep_code, text)
    text = re.sub(r"^#{1,6}\s+(.+?)\s*#*$", r"<b>\1</b>", text, flags=re.M)
    text = re.sub(r"^(\s*)[-*+]\s+", r"\1• ", text, flags=re.M)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text, flags=re.S)
    text = re.sub(r"__(.+?)__", r"<b>\1</b>", text, flags=re.S)
    text = re.sub(r"(?<![\w*])\*(?![\s*])(.+?)(?<![\s*])\*(?![\w*])", r"<i>\1</i>", text)
    text = re.sub(r"(?<![\w_])_(?![\s_])(.+?)(?<![\s_])_(?![\w_])", r"<i>\1</i>", text)
    text = re.sub(r"~~(.+?)~~", r"<s>\1</s>", text)
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2">\1</a>', text)
    text = re.sub(r"^&gt;\s?(.*)$", r"<blockquote>\1</blockquote>", text, flags=re.M)
    return re.sub(r"\x00(\d+)\x00", lambda m: f"<code>{codes[int(m.group(1))]}</code>", text)


def to_html(markdown: str) -> str:
    parts = re.split(r"```[^\n`]*\n?(.*?)```", markdown, flags=re.S)
    out = []
    for i, part in enumerate(parts):
        if i % 2:
            out.append(f"<pre>{html.escape(part.rstrip(), quote=False)}</pre>")
        else:
            out.append(_inline(part))
    return "".join(out).strip()


async def send_reply(bot, chat_id: int, text: str, reply_to: int | None = None) -> None:
    """Send markdown as Telegram HTML, split into chunks; falls back to plain text if Telegram objects."""
    from telegram.constants import ParseMode
    from telegram.error import BadRequest

    for n, chunk in enumerate(split_markdown(text)):
        extra = {"reply_to_message_id": reply_to} if (reply_to and n == 0) else {}
        try:
            await bot.send_message(chat_id, to_html(chunk), parse_mode=ParseMode.HTML,
                                   disable_web_page_preview=True, **extra)
        except BadRequest:
            await bot.send_message(chat_id, chunk, disable_web_page_preview=True)
