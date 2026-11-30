"""Web powers that work with every provider: search, read pages, find images, download anything."""
from __future__ import annotations

import html as htmllib
import mimetypes
import re
import uuid
from pathlib import Path
from urllib.parse import parse_qs, unquote, urljoin, urlparse

import httpx

import config

UA = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Mobile Safari/537.36"
MAX_DOWNLOAD = 200 * 1024 * 1024


def _client(timeout: float = 30) -> httpx.AsyncClient:
    return httpx.AsyncClient(headers={"User-Agent": UA, "Accept-Language": "en,fr;q=0.8,ar;q=0.6"},
                             follow_redirects=True, timeout=timeout)


def _strip(fragment: str) -> str:
    return " ".join(htmllib.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


async def search_web(query: str, count: int = 8) -> str:
    async with _client() as http:
        r = await http.post("https://html.duckduckgo.com/html/", data={"q": query})
    page = r.text
    links = re.findall(r'<a[^>]*class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', page, re.S)
    snippets = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', page, re.S)
    results = []
    for i, (href, title) in enumerate(links[:count]):
        href = htmllib.unescape(href)
        if "uddg=" in href:
            href = unquote(parse_qs(urlparse(href).query).get("uddg", [href])[0])
        elif href.startswith("//"):
            href = "https:" + href
        snippet = _strip(snippets[i]) if i < len(snippets) else ""
        results.append(f"{i + 1}. {_strip(title)}\n   {href}\n   {snippet}")
    if not results:
        return f"no results (status {r.status_code}). Try other words, or fetch_page a site's own search URL."
    return "\n".join(results)


async def fetch_page(url: str, want: str = "text") -> str:
    """want: text | images | links"""
    async with _client() as http:
        r = await http.get(url)
    ctype = r.headers.get("content-type", "")
    if r.status_code >= 400:
        return f"error: HTTP {r.status_code} for {url}"
    if "html" not in ctype and not ctype.startswith("text") and "json" not in ctype:
        return f"{url} is not a page ({ctype}, {len(r.content)} bytes). Use download_url to save it."
    page = r.text
    base = str(r.url)
    title = _strip(m.group(1)) if (m := re.search(r"<title[^>]*>(.*?)</title>", page, re.S | re.I)) else ""

    if want == "images":
        found = []
        for pat in (r'<meta[^>]+property="og:image(?::url)?"[^>]+content="([^"]+)"',
                    r'<img[^>]+(?:data-src|src)="([^"]+)"', r'<img[^>]+srcset="([^" ,]+)'):
            found += re.findall(pat, page, re.I)
        seen, imgs = set(), []
        for src in found:
            full = urljoin(base, htmllib.unescape(src))
            if full.startswith("data:") or full in seen or re.search(r"(sprite|icon|logo|pixel|blank)\.|\.svg", full, re.I):
                continue
            seen.add(full)
            imgs.append(full)
        return f"{title}\n{base}\nimages ({len(imgs)}):\n" + "\n".join(imgs[:40]) if imgs else f"no images found on {base}"

    if want == "links":
        out = []
        for href, text in re.findall(r'<a[^>]+href="([^"#]+)"[^>]*>(.*?)</a>', page, re.S | re.I)[:300]:
            label = _strip(text)
            if label:
                out.append(f"- {label[:80]} → {urljoin(base, htmllib.unescape(href))}")
        return f"{title}\n{base}\n" + "\n".join(out[:120])

    body = re.sub(r"<(script|style|noscript|svg|template)[^>]*>.*?</\1>", " ", page, flags=re.S | re.I)
    body = re.sub(r"<(br|/p|/div|/li|/h\d|/tr|/section|/article)[^>]*>", "\n", body, flags=re.I)
    text = htmllib.unescape(re.sub(r"<[^>]+>", " ", body))
    text = "\n".join(" ".join(line.split()) for line in text.splitlines())
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) > 15000:
        text = text[:15000] + "\n… (page truncated)"
    return f"{title}\n{base}\n\n{text}"


async def download_url(url: str, filename: str | None = None, folder: str | None = None) -> str:
    dest_dir = Path(folder).expanduser() if folder else config.WORKSPACE / "downloads"
    if not dest_dir.is_absolute():
        dest_dir = config.WORKSPACE / dest_dir
    dest_dir.mkdir(parents=True, exist_ok=True)
    async with _client(timeout=300) as http:
        async with http.stream("GET", url) as r:
            if r.status_code >= 400:
                return f"error: HTTP {r.status_code} for {url}"
            ctype = r.headers.get("content-type", "").split(";")[0].strip()
            name = filename
            if not name:
                cd = r.headers.get("content-disposition", "")
                m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)', cd)
                name = unquote(m.group(1)) if m else Path(urlparse(str(r.url)).path).name
            name = re.sub(r"[^\w.\- ]+", "_", name or "")[:120] or f"download-{uuid.uuid4().hex[:6]}"
            if not Path(name).suffix:
                name += mimetypes.guess_extension(ctype) or ""
            path = dest_dir / name
            if path.exists():
                path = dest_dir / f"{path.stem}-{uuid.uuid4().hex[:4]}{path.suffix}"
            size = 0
            with path.open("wb") as f:
                async for chunk in r.aiter_bytes(65536):
                    size += len(chunk)
                    if size > MAX_DOWNLOAD:
                        f.close()
                        path.unlink(missing_ok=True)
                        return "error: file is bigger than 200 MB"
                    f.write(chunk)
    warn = " ⚠️ this is an HTML page, not a media file" if ctype == "text/html" else ""
    return f"saved {path} ({size} bytes, {ctype or 'unknown type'}){warn}"


async def image_search(query: str, count: int = 6) -> str:
    """Free image search: Openverse (openly licensed images), then Wikimedia Commons."""
    count = max(1, min(count, 20))
    lines = []
    async with _client() as http:
        try:
            r = await http.get("https://api.openverse.org/v1/images/", params={"q": query, "page_size": count})
            if r.status_code == 200:
                for it in r.json().get("results", [])[:count]:
                    lines.append(f"- {it.get('title') or 'untitled'} | {it.get('url')} | by {it.get('creator') or '?'} "
                                 f"({it.get('license', '?')}) | page: {it.get('foreign_landing_url', '')}")
        except httpx.HTTPError:
            pass
        if len(lines) < count:
            try:
                r = await http.get("https://commons.wikimedia.org/w/api.php", params={
                    "action": "query", "generator": "search", "gsrsearch": f"filetype:bitmap {query}",
                    "gsrnamespace": 6, "gsrlimit": count, "prop": "imageinfo", "iiprop": "url",
                    "iiurlwidth": 1600, "format": "json"})
                for page in (r.json().get("query", {}).get("pages", {}) or {}).values():
                    info = (page.get("imageinfo") or [{}])[0]
                    url = info.get("thumburl") or info.get("url")
                    if url:
                        lines.append(f"- {page.get('title', '').removeprefix('File:')} | {url} | Wikimedia Commons")
            except (httpx.HTTPError, ValueError):
                pass
    if not lines:
        return "no images found — try different words, or search_web + fetch_page(want='images')"
    return f"images for {query!r} (direct links — use download_url, then send_file / send_album):\n" + "\n".join(lines[:count * 2])
