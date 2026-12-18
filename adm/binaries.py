"""Self-contained binary and asset resolution for yt-dlp, FFmpeg, QuickJS, and icons."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.request import Request, urlopen

from adm.config import get_app_data_dir


def get_app_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_meipass_dir() -> Path | None:
    mp = getattr(sys, "_MEIPASS", None)
    return Path(mp) if mp else None


def get_asset_path(filename: str) -> Path | None:
    root = get_app_root()
    mp = get_meipass_dir()
    candidates = [
        root / "assets" / filename,
        root / "_internal" / "assets" / filename,
        root / filename,
    ]
    if mp:
        candidates.extend([mp / "assets" / filename, mp / filename])
    for c in candidates:
        if c.exists():
            return c
    return None


def get_extension_dir(browser: str = "chrome") -> Path | None:
    folder_name = "extension-firefox" if browser.lower() == "firefox" else "extension"
    root = get_app_root()
    mp = get_meipass_dir()
    candidates = [root / folder_name, root / "_internal" / folder_name]
    if mp:
        candidates.append(mp / folder_name)
    for c in candidates:
        if c.is_dir():
            return c
    return None


def get_extension_packages_dir() -> Path | None:
    """Return the bundled extension-packages/ directory containing store & offline ZIP packs."""
    root = get_app_root()
    mp = get_meipass_dir()
    candidates = [root / "extension-packages", root / "_internal" / "extension-packages"]
    if mp:
        candidates.append(mp / "extension-packages")
    for c in candidates:
        if c.is_dir():
            return c
    return None


def get_browser_guide_pdf() -> Path | None:
    root = get_app_root()
    mp = get_meipass_dir()
    name = "AzharDM-Browser-Integration-Guide.pdf"
    guide_dir = "Extension Integration Guide"
    candidates = [
        root / guide_dir / name,
        root / "_internal" / guide_dir / name,
        root / "docs" / name,
        root / "_internal" / "docs" / name,
        root / name,
    ]
    if mp:
        candidates.extend([mp / guide_dir / name, mp / "docs" / name, mp / name])
    for c in candidates:
        if c.is_file():
            return c
    return None


def sync_browser_guide_to_dir(base_dir: Path) -> Path | None:
    """Ensure '<base_dir>/Extension Integration Guide/AzharDM-Browser-Integration-Guide.pdf' exists and is current."""
    src = get_browser_guide_pdf()
    if not src or not src.is_file():
        return None
    try:
        dest_dir = Path(base_dir) / "Extension Integration Guide"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / src.name
        if (
            not dest.is_file()
            or dest.stat().st_size != src.stat().st_size
            or src.stat().st_mtime > dest.stat().st_mtime + 1.0
        ):
            shutil.copy2(src, dest)
        return dest
    except Exception:
        return None


def get_user_bin_dir() -> Path:
    local_app = os.environ.get("LOCALAPPDATA") or str(get_app_data_dir())
    bin_dir = Path(local_app) / "AzharDM" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    return bin_dir


def _find_binary(name: str, check_user_bin: bool = False) -> Path | None:
    exe_name = f"{name}.exe" if sys.platform == "win32" and not name.endswith(".exe") else name
    candidates: list[Path] = []
    if check_user_bin:
        u = get_user_bin_dir() / exe_name
        if u.exists():
            candidates.append(u)
    root = get_app_root()
    mp = get_meipass_dir()
    candidates.extend([
        root / "bin" / exe_name,
        root / "_internal" / "bin" / exe_name,
        root / exe_name,
    ])
    if mp:
        candidates.extend([mp / "bin" / exe_name, mp / exe_name])
    for c in candidates:
        if c.is_file():
            return c
    found = shutil.which(name)
    return Path(found) if found else None


def find_yt_dlp() -> Path | None:
    return _find_binary("yt-dlp", check_user_bin=True)


def find_ffmpeg() -> Path | None:
    return _find_binary("ffmpeg", check_user_bin=False)


def find_quickjs() -> Path | None:
    return _find_binary("qjs", check_user_bin=False)


def subprocess_kwargs() -> dict:
    """Hide console windows on Windows and enforce unbuffered UTF-8 stdout/stderr for live progress."""
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    kwargs: dict = {"env": env}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    return kwargs


def get_yt_dlp_version() -> str:
    yt = find_yt_dlp()
    if not yt:
        return "Not found"
    try:
        res = subprocess.run(
            [str(yt), "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=15,
            **subprocess_kwargs(),
        )
        return res.stdout.strip() or "Unknown"
    except Exception:
        return "Unknown"


def _is_writable_dir(path: Path) -> bool:
    try:
        t = path / ".write_test"
        t.write_text("ok", encoding="utf-8")
        t.unlink(missing_ok=True)
        return True
    except Exception:
        return False


def update_yt_dlp() -> tuple[bool, str]:
    """Update yt-dlp via direct GitHub redirect (avoids GitHub API 403 rate limits)."""
    yt = find_yt_dlp()
    if not yt:
        return False, "yt-dlp.exe was not found in the application directory."
    current_ver = get_yt_dlp_version()
    try:
        req = Request(
            "https://github.com/yt-dlp/yt-dlp/releases/latest",
            headers={"User-Agent": "Mozilla/5.0 AzharDM/1.0"},
        )
        with urlopen(req, timeout=20) as resp:
            final_url = resp.geturl()
        if "/releases/tag/" not in final_url:
            return False, "Could not resolve latest release tag."
        latest_tag = final_url.rsplit("/releases/tag/", 1)[-1].strip().strip("/")
        if current_ver.strip() == latest_tag:
            return True, f"Media engine is already up to date (v{current_ver})."

        target = yt if _is_writable_dir(yt.parent) else get_user_bin_dir() / "yt-dlp.exe"
        tmp = target.with_suffix(".exe.new")
        dl_url = f"https://github.com/yt-dlp/yt-dlp/releases/download/{latest_tag}/yt-dlp.exe"
        req2 = Request(dl_url, headers={"User-Agent": "Mozilla/5.0 AzharDM/1.0"})
        with urlopen(req2, timeout=120) as resp2, open(tmp, "wb") as out_f:
            shutil.copyfileobj(resp2, out_f, length=256 * 1024)

        verify = subprocess.run(
            [str(tmp), "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=20,
            **subprocess_kwargs(),
        )
        if verify.returncode != 0 or not verify.stdout.strip():
            tmp.unlink(missing_ok=True)
            return False, "Downloaded update failed verification."
        os.replace(tmp, target)
        return True, f"Updated media engine: v{current_ver} → v{verify.stdout.strip()}!"
    except Exception as exc:
        return False, f"Update failed:\n{exc}"
