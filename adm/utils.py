"""Utility functions: URL classification, RFC 5987 filename parsing, batch wildcards, OS actions."""

from __future__ import annotations

import html
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from adm.config import CATEGORY_EXTENSIONS

_WINDOWS_FORBIDDEN_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WHITESPACE_RE = re.compile(r"\s+")
_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_WILDCARD_RANGE_RE = re.compile(r"\[(\d+)-(\d+)\]")

# Streaming & social media platforms routed through bundled yt-dlp + FFmpeg
_MEDIA_HOST_KEYWORDS = (
    "youtube.com",
    "youtu.be",
    "youtube-nocookie.com",
    "vimeo.com",
    "dailymotion.com",
    "facebook.com",
    "fb.watch",
    "instagram.com",
    "tiktok.com",
    "twitter.com",
    "x.com",
    "twitch.tv",
    "soundcloud.com",
    "reddit.com",
    "v.redd.it",
    "bilibili.com",
    "rumble.com",
)


def is_valid_url(url: str) -> bool:
    if not url or not isinstance(url, str):
        return False
    parsed = urlparse(url.strip())
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def is_media_site_url(url: str) -> bool:
    """Return True if URL points to YouTube, HLS/m3u8, or a supported streaming video platform."""
    if not is_valid_url(url):
        return False
    parsed = urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    path = (parsed.path or "").lower()

    if path.endswith(".m3u8") or path.endswith(".mpd"):
        return True
    for kw in _MEDIA_HOST_KEYWORDS:
        if host == kw or host.endswith("." + kw):
            return True
    return False


def to_canonical_media_url(url: str) -> str:
    """Sanitize YouTube watch/shorts/live/embed/youtu.be URLs to canonical watch?v=<id>."""
    raw = (url or "").strip()
    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    path = parsed.path or ""
    query = parse_qs(parsed.query)
    vid = None

    if host in ("youtu.be", "www.youtu.be"):
        parts = [p for p in path.split("/") if p]
        if parts:
            vid = parts[0]
    elif host.endswith("youtube.com") or host.endswith("youtube-nocookie.com"):
        if "v" in query and query["v"]:
            vid = query["v"][0]
        else:
            parts = [p for p in path.split("/") if p]
            if len(parts) >= 2 and parts[0] in ("shorts", "live", "embed", "v"):
                vid = parts[1]

    if vid and re.match(r"^[A-Za-z0-9_-]{11}$", vid):
        return f"https://www.youtube.com/watch?v={vid}"
    return raw


def sanitize_filename(name: str, max_len: int = 170) -> str:
    """Clean Windows-forbidden chars while preserving full UTF-8 (Bangla, Arabic, Emoji, etc.)."""
    cleaned = _WINDOWS_FORBIDDEN_RE.sub(" ", name or "")
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip(" .")
    if not cleaned:
        cleaned = "download"
    if len(cleaned) > max_len:
        stem, dot, ext = cleaned.rpartition(".")
        if dot and len(ext) <= 10 and stem:
            cleaned = stem[: max_len - len(ext) - 1].rstrip(" .") + "." + ext
        else:
            cleaned = cleaned[:max_len].rstrip(" .")
    stem_check = cleaned.split(".")[0].upper()
    if stem_check in _RESERVED_NAMES:
        cleaned = f"_{cleaned}"
    return cleaned


def extract_filename_from_cd(content_disposition: str | None) -> str | None:
    """Parse RFC 5987 (filename*=UTF-8''...) or standard filename=\"...\" header."""
    if not content_disposition:
        return None
    # RFC 5987 UTF-8 extended filename
    m_ext = re.search(r"filename\*\s*=\s*(?:UTF-8|utf-8)''([^;]+)", content_disposition)
    if m_ext:
        return sanitize_filename(unquote(m_ext.group(1).strip().strip('"')))
    # Standard quoted or unquoted filename
    m_std = re.search(r'filename\s*=\s*"([^"]+)"', content_disposition)
    if m_std:
        return sanitize_filename(unquote(m_std.group(1).strip()))
    m_bare = re.search(r"filename\s*=\s*([^;]+)", content_disposition)
    if m_bare:
        return sanitize_filename(unquote(m_bare.group(1).strip().strip('"')))
    return None


def guess_filename_from_url(url: str, fallback: str = "download.bin") -> str:
    parsed = urlparse(url)
    base = unquote(Path(parsed.path).name)
    if base and base not in ("/", "."):
        return sanitize_filename(base)
    return fallback


def detect_category(
    filename: str,
    is_audio_media: bool = False,
    is_video_media: bool = False,
    content_type: str = "",
) -> str:
    """Classify file into Video/Audio/Programs/Documents/Compressed/Images/General using metadata, extension & MIME."""
    if is_audio_media:
        return "Audio"
    if is_video_media:
        return "Video"

    ext = Path(filename or "").suffix.lower()
    if ext:
        for cat, exts in CATEGORY_EXTENSIONS.items():
            if ext in exts:
                return cat

    # Fallback to HTTP Content-Type / MIME classification
    mime = (content_type or "").split(";", 1)[0].strip().lower()
    if mime:
        if mime.startswith("video/"):
            return "Video"
        if mime.startswith("audio/"):
            return "Audio"
        if mime.startswith("image/"):
            return "Images"
        if any(tok in mime for tok in ("zip", "rar", "7z", "tar", "gzip", "bzip", "xz", "compressed", "iso9660")):
            return "Compressed"
        if any(tok in mime for tok in ("msdownload", "msi", "android.package", "debian", "rpm", "apple-diskimage", "executable")):
            return "Programs"
        if mime.startswith("text/") or any(
            tok in mime for tok in ("pdf", "msword", "officedocument", "opendocument", "epub", "rtf", "spreadsheet", "presentation")
        ):
            return "Documents"

    return "General"


def check_free_disk_space(target_dir: Path, required_bytes: int, safety_margin: int = 10 * 1024 * 1024) -> tuple[bool, int]:
    """Return (has_enough_space, free_bytes) for target_dir."""
    import shutil
    try:
        probe = target_dir
        while not probe.exists() and probe.parent != probe:
            probe = probe.parent
        free = shutil.disk_usage(str(probe)).free
        if required_bytes <= 0:
            return True, free
        return free >= (required_bytes + safety_margin), free
    except Exception:
        return True, 0


def build_unique_path(folder: Path, filename: str) -> Path:
    """Return a non-colliding file path inside folder, adding ' (1)' if needed."""
    folder.mkdir(parents=True, exist_ok=True)
    safe = sanitize_filename(filename)
    candidate = folder / safe
    if not candidate.exists():
        return candidate
    stem = candidate.stem
    suffix = candidate.suffix
    idx = 1
    while True:
        alt = folder / f"{stem} ({idx}){suffix}"
        if not alt.exists():
            return alt
        idx += 1


def expand_batch_urls(text: str) -> list[str]:
    """Expand multi-line URLs and IDM-style numeric wildcard patterns like file[01-10].zip."""
    results: list[str] = []
    seen: set[str] = set()
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        m = _WILDCARD_RANGE_RE.search(line)
        if m:
            start_s, end_s = m.group(1), m.group(2)
            start_i, end_i = int(start_s), int(end_s)
            pad = len(start_s) if start_s.startswith("0") else 0
            step = 1 if end_i >= start_i else -1
            count = abs(end_i - start_i) + 1
            if count <= 500:
                for n in range(start_i, end_i + step, step):
                    token = str(n).zfill(pad) if pad else str(n)
                    expanded = line[: m.start()] + token + line[m.end() :]
                    if is_valid_url(expanded) and expanded not in seen:
                        seen.add(expanded)
                        results.append(expanded)
                continue
        if is_valid_url(line) and line not in seen:
            seen.add(line)
            results.append(line)
    return results


_URL_EXTRACT_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
_HTML_ANCHOR_HREF_RE = re.compile(r"<a\b[^>]*?\bhref\s*=\s*[\"']([^\"']+)[\"']", re.IGNORECASE)
_HTML_MEDIA_SRC_RE = re.compile(
    r"<(?:video|audio|source|img)\b[^>]*?\bsrc\s*=\s*[\"']([^\"']+)[\"']",
    re.IGNORECASE,
)


def _clean_extracted_url(raw: str) -> str:
    """Clean trailing punctuation/wrappers often captured when dragging selected text."""
    url = html.unescape((raw or "").strip())
    if not url:
        return ""
    if url.lower().startswith("www."):
        url = "https://" + url
    while url and url[-1] in ".,;:!?'\"<>":
        url = url[:-1]
    while url.endswith(")") and url.count(")") > url.count("("):
        url = url[:-1]
    while url.endswith("]") and url.count("]") > url.count("["):
        url = url[:-1]
    return url


def extract_urls_from_text(text: str) -> list[str]:
    """Extract all valid HTTP/HTTPS URLs from arbitrary plain text (preserving order)."""
    if not text:
        return []
    results: list[str] = []
    seen: set[str] = set()

    for m in _URL_EXTRACT_RE.finditer(text):
        cleaned = _clean_extracted_url(m.group(0))
        if is_valid_url(cleaned) and cleaned not in seen:
            seen.add(cleaned)
            results.append(cleaned)

    # Also support bare www.domain.tld/... lines
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.lower().startswith("www."):
            token = line.split()[0]
            cleaned = _clean_extracted_url(token)
            if is_valid_url(cleaned) and cleaned not in seen:
                seen.add(cleaned)
                results.append(cleaned)

    return results


def extract_urls_from_html(html_text: str) -> list[str]:
    """Extract HTTP/HTTPS URLs from HTML drag payloads (anchors prioritized over embedded media)."""
    if not html_text:
        return []
    results: list[str] = []
    seen: set[str] = set()

    for pattern in (_HTML_ANCHOR_HREF_RE, _HTML_MEDIA_SRC_RE):
        for m in pattern.finditer(html_text):
            cleaned = _clean_extracted_url(m.group(1))
            if is_valid_url(cleaned) and cleaned not in seen:
                seen.add(cleaned)
                results.append(cleaned)
        if results:
            return results
    return results


def extract_urls_from_local_file(path: Path) -> list[str]:
    """Extract URLs from a dropped Windows .url shortcut, .webloc, or .txt URL list."""
    try:
        if not path.is_file():
            return []
        suffix = path.suffix.lower()
        if suffix not in (".url", ".txt", ".lst", ".urls", ".webloc"):
            return []
        if path.stat().st_size > 512 * 1024:
            return []
        raw_bytes = path.read_bytes()
    except OSError:
        return []

    text = ""
    for enc in ("utf-8-sig", "utf-16", "latin-1"):
        try:
            text = raw_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue

    if not text:
        return []

    if suffix == ".url":
        urls: list[str] = []
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.lower().startswith("url="):
                candidate = _clean_extracted_url(stripped[4:])
                if is_valid_url(candidate) and candidate not in urls:
                    urls.append(candidate)
        return urls

    return extract_urls_from_text(text)


def extract_urls_from_mime_data(mime_data: Any) -> list[str]:
    """Extract all downloadable HTTP/HTTPS URLs from a Qt QMimeData drag/clipboard payload."""
    if mime_data is None:
        return []

    results: list[str] = []
    seen: set[str] = set()

    def _add(url: str) -> None:
        cleaned = _clean_extracted_url(url)
        if is_valid_url(cleaned) and cleaned not in seen:
            seen.add(cleaned)
            results.append(cleaned)

    # 1. Standard Qt URL list (links from browsers & dropped local .url/.txt files)
    if mime_data.hasUrls():
        for qurl in mime_data.urls():
            if qurl.isLocalFile():
                for u in extract_urls_from_local_file(Path(qurl.toLocalFile())):
                    _add(u)
            else:
                _add(qurl.toString())

    # 2. Firefox / Chromium text/x-moz-url ("url\ntitle" UTF-16LE pairs)
    if not results and mime_data.hasFormat("text/x-moz-url"):
        raw = bytes(mime_data.data("text/x-moz-url"))
        decoded = ""
        for enc in ("utf-16-le", "utf-8", "latin-1"):
            try:
                decoded = raw.decode(enc).replace("\x00", "")
                if "http" in decoded.lower():
                    break
            except UnicodeDecodeError:
                continue
        lines = [ln.strip() for ln in decoded.splitlines() if ln.strip()]
        for ln in lines[0::2]:
            _add(ln)

    # 3. Windows native UniformResourceLocatorW / UniformResourceLocator
    if not results:
        for fmt, enc in (("UniformResourceLocatorW", "utf-16-le"), ("UniformResourceLocator", "latin-1")):
            if mime_data.hasFormat(fmt):
                raw = bytes(mime_data.data(fmt))
                try:
                    decoded = raw.decode(enc, errors="ignore").split("\x00", 1)[0].strip()
                    _add(decoded)
                except Exception:
                    pass
                if results:
                    break

    # 4. HTML drag payload (e.g. dragging an embedded link, thumbnail, or image)
    if not results and mime_data.hasHtml():
        for u in extract_urls_from_html(mime_data.html()):
            _add(u)

    # 5. Plain text payload (single URL, multi-line URLs, or selected text containing URLs)
    if not results and mime_data.hasText():
        for u in extract_urls_from_text(mime_data.text()):
            _add(u)

    return results


def format_bytes(num_bytes: int | float | None) -> str:
    if num_bytes is None or num_bytes < 0:
        return "Unknown"
    val = float(num_bytes)
    units = ["B", "KB", "MB", "GB", "TB"]
    idx = 0
    while val >= 1024.0 and idx < len(units) - 1:
        val /= 1024.0
        idx += 1
    return f"{val:.2f} {units[idx]}" if idx >= 2 else f"{val:.0f} {units[idx]}"


def format_speed(bytes_per_sec: float | None) -> str:
    if not bytes_per_sec or bytes_per_sec <= 0:
        return "-"
    return f"{format_bytes(bytes_per_sec)}/s"


def format_eta(seconds: float | None) -> str:
    if seconds is None or seconds < 0 or seconds > 86400 * 30:
        return "--:--"
    total = int(round(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h}h {m:02d}m {s:02d}s"
    if m > 0:
        return f"{m:02d}m {s:02d}s"
    return f"{s}s"


def open_file(path: Path) -> None:
    if path.exists():
        if sys.platform == "win32":
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])


def reveal_file(path: Path) -> None:
    if sys.platform == "win32" and path.exists():
        subprocess.Popen(["explorer", "/select,", str(path)])
    elif path.parent.exists():
        open_folder(path.parent)


def open_folder(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(str(folder))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(folder)])
    else:
        subprocess.Popen(["xdg-open", str(folder)])


def run_completion_power_action(action: str) -> None:
    """Execute optional post-queue system power action on Windows."""
    if sys.platform != "win32":
        return
    if action == "Shutdown PC":
        subprocess.Popen(["shutdown", "/s", "/t", "30"], creationflags=subprocess.CREATE_NO_WINDOW)
    elif action == "Sleep PC":
        subprocess.Popen(
            ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
