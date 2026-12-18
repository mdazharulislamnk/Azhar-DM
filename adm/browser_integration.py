"""Browser detection, Native Messaging Host registration (Chrome/Edge/Firefox), and diagnostics."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.request import urlopen

from adm.binaries import get_app_root, get_extension_dir
from adm.config import BRIDGE_HOST, BRIDGE_PORT, get_app_data_dir

NATIVE_HOST_NAME = "com.azhar.dm"
FIREFOX_ADDON_ID = "azhar-dm@azhar.tools"

# Official Store Extension IDs & Store Listing URLs (keep empty until published).
# After uploading extension-packages\AzharDM-Microsoft-Edge-Extension.zip to Microsoft Edge
# Add-ons Store (or Chrome Web Store / Firefox AMO), paste your 32-char Store ID below and in
# installer\AzharDM.iss. Both Online Store AND Offline Load Unpacked modes will work simultaneously!
EDGE_STORE_EXT_ID = "plkfkbdjadacdeaknfcbocopkimcfhci"
CHROME_STORE_EXT_ID = ""
OPERA_STORE_EXT_ID = ""

OFFICIAL_STORE_URLS: dict[str, str] = {
    "edge": "https://microsoftedge.microsoft.com/addons/detail/plkfkbdjadacdeaknfcbocopkimcfhci",
    "chrome": "",   # e.g. "https://chromewebstore.google.com/detail/<CHROME_STORE_EXT_ID>"
    "firefox": "",  # e.g. "https://addons.mozilla.org/firefox/addon/azhar-download-manager/"
    "brave": "",    # Uses Chrome Web Store listing
    "opera": "",    # e.g. "https://addons.opera.com/extensions/details/<slug>/"
}


def get_official_store_ids() -> list[str]:
    """Return all configured 32-character official Chromium Store Extension IDs."""
    return [
        eid.strip()
        for eid in (EDGE_STORE_EXT_ID, CHROME_STORE_EXT_ID, OPERA_STORE_EXT_ID)
        if eid and len(eid.strip()) == 32
    ]


def get_official_store_url(browser: str) -> str:
    """Return the configured official extension store URL for the given browser, if published."""
    key = (browser or "edge").strip().lower()
    url = OFFICIAL_STORE_URLS.get(key, "").strip()
    if url:
        return url
    if key == "edge" and len(EDGE_STORE_EXT_ID.strip()) == 32:
        return f"https://microsoftedge.microsoft.com/addons/detail/{EDGE_STORE_EXT_ID.strip()}"
    if key in ("chrome", "brave") and len(CHROME_STORE_EXT_ID.strip()) == 32:
        return f"https://chromewebstore.google.com/detail/{CHROME_STORE_EXT_ID.strip()}"
    return ""

_BROWSER_EXES: dict[str, list[str]] = {
    "chrome": [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        str(Path(os.environ.get("LOCALAPPDATA", "")) / r"Google\Chrome\Application\chrome.exe"),
    ],
    "edge": [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ],
    "firefox": [
        r"C:\Program Files\Mozilla Firefox\firefox.exe",
        r"C:\Program Files (x86)\Mozilla Firefox\firefox.exe",
    ],
    "brave": [
        r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
        r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe",
        str(Path(os.environ.get("LOCALAPPDATA", "")) / r"BraveSoftware\Brave-Browser\Application\brave.exe"),
    ],
    "opera": [
        str(Path(os.environ.get("LOCALAPPDATA", "")) / r"Programs\Opera\opera.exe"),
        r"C:\Program Files\Opera\opera.exe",
    ],
}

_HKCU_NATIVE_KEYS: dict[str, str] = {
    "chrome": rf"Software\Google\Chrome\NativeMessagingHosts\{NATIVE_HOST_NAME}",
    "edge": rf"Software\Microsoft\Edge\NativeMessagingHosts\{NATIVE_HOST_NAME}",
    "firefox": rf"Software\Mozilla\NativeMessagingHosts\{NATIVE_HOST_NAME}",
    "brave": rf"Software\BraveSoftware\Brave-Browser\NativeMessagingHosts\{NATIVE_HOST_NAME}",
}

_EXT_PAGES: dict[str, str] = {
    "chrome": "chrome://extensions/",
    "edge": "edge://extensions/",
    "firefox": "about:debugging#/runtime/this-firefox",
    "brave": "brave://extensions/",
    "opera": "opera://extensions/",
}


def find_browser_exe(browser: str) -> Path | None:
    for candidate in _BROWSER_EXES.get(browser.lower(), []):
        p = Path(candidate)
        if p.is_file():
            return p
    return None


def detect_installed_browsers() -> dict[str, dict[str, Any]]:
    """Detect Chrome, Edge, Firefox, Brave, and Opera installations on Windows."""
    result: dict[str, dict[str, Any]] = {}
    for key, label in (
        ("chrome", "Google Chrome"),
        ("edge", "Microsoft Edge"),
        ("firefox", "Mozilla Firefox"),
        ("brave", "Brave Browser"),
        ("opera", "Opera Browser"),
    ):
        exe = find_browser_exe(key)
        result[key] = {
            "id": key,
            "name": label,
            "installed": exe is not None,
            "exe_path": str(exe) if exe else "",
            "native_host_registered": is_native_host_registered(key),
            "extension_dir": str(get_extension_dir(key) or ""),
        }
    return result


def get_native_host_dir() -> Path:
    d = get_app_data_dir() / "native_host"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _create_native_host_launcher() -> Path:
    """Create a Windows .bat launcher that invokes either frozen AzharDM.exe --native-host or Python."""
    host_dir = get_native_host_dir()
    bat_path = host_dir / "azhar_dm_native_host.bat"
    if getattr(sys, "frozen", False):
        exe_path = Path(sys.executable).resolve()
        content = f'@echo off\r\n"{exe_path}" --native-host %*\r\n'
    else:
        script_path = get_app_root() / "adm" / "native_host.py"
        content = f'@echo off\r\n"{sys.executable}" "{script_path}" %*\r\n'
    bat_path.write_text(content, encoding="utf-8")
    return bat_path


def _compute_chromium_unpacked_id(ext_path: Path) -> str:
    """Compute Chromium's deterministic 32-char unpacked extension ID for a Windows folder path."""
    raw = str(ext_path).encode("utf-16le")
    digest = hashlib.sha256(raw).hexdigest()[:32]
    return "".join(chr(ord("a") + int(ch, 16)) for ch in digest)


def _write_native_manifests(launcher_path: Path, chrome_extension_ids: list[str] | None = None) -> dict[str, Path]:
    host_dir = get_native_host_dir()
    chromium_path = host_dir / f"{NATIVE_HOST_NAME}.chromium.json"

    origins: set[str] = set()
    # Preserve any previously whitelisted extension IDs across re-registrations
    if chromium_path.is_file():
        try:
            old = json.loads(chromium_path.read_text(encoding="utf-8"))
            for orig in old.get("allowed_origins", []):
                if isinstance(orig, str) and orig.startswith("chrome-extension://") and "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa" not in orig:
                    origins.add(orig)
        except Exception:
            pass

    for eid in (chrome_extension_ids or []):
        if eid and len(eid) == 32:
            origins.add(f"chrome-extension://{eid}/")

    # Pre-whitelist official Store Extension IDs (Microsoft Edge Add-ons, Chrome Web Store, Opera)
    for store_id in get_official_store_ids():
        origins.add(f"chrome-extension://{store_id}/")

    # Pre-whitelist standard All-Users, Per-User & current app offline unpacked extension paths!
    candidate_dirs: list[Path | None] = [
        Path(r"C:\Program Files\AzharDM\extension"),
        get_extension_dir("chrome"),
    ]
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        candidate_dirs.append(Path(local_app) / "Programs" / "AzharDM" / "extension")
    for candidate_dir in candidate_dirs:
        if candidate_dir:
            origins.add(f"chrome-extension://{_compute_chromium_unpacked_id(candidate_dir)}/")

    allowed_origins = sorted(origins) if origins else ["chrome-extension://fplaogomcjnplfaophmbdpjjifbcpcoc/"]

    chromium_manifest = {
        "name": NATIVE_HOST_NAME,
        "description": "Azhar Download Manager Native Messaging Host",
        "path": str(launcher_path),
        "type": "stdio",
        "allowed_origins": allowed_origins,
    }
    firefox_manifest = {
        "name": NATIVE_HOST_NAME,
        "description": "Azhar Download Manager Native Messaging Host",
        "path": str(launcher_path),
        "type": "stdio",
        "allowed_extensions": [FIREFOX_ADDON_ID],
    }

    chromium_path = host_dir / f"{NATIVE_HOST_NAME}.chromium.json"
    firefox_path = host_dir / f"{NATIVE_HOST_NAME}.firefox.json"
    chromium_path.write_text(json.dumps(chromium_manifest, indent=2), encoding="utf-8")
    firefox_path.write_text(json.dumps(firefox_manifest, indent=2), encoding="utf-8")
    return {"chrome": chromium_path, "edge": chromium_path, "brave": chromium_path, "firefox": firefox_path}


def is_native_host_registered(browser: str) -> bool:
    if sys.platform != "win32":
        return False
    import winreg
    b_key = browser.lower()
    # Opera & other Chromium browsers read Chrome's NativeMessagingHosts key on Windows
    subkey = _HKCU_NATIVE_KEYS.get(b_key) or (_HKCU_NATIVE_KEYS["chrome"] if b_key == "opera" else None)
    if not subkey:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_READ) as k:
            val, _ = winreg.QueryValueEx(k, "")
            return bool(val) and Path(val).exists()
    except OSError:
        return False


def register_native_hosts(
    browsers: list[str] | None = None,
    chrome_extension_ids: list[str] | None = None,
) -> dict[str, bool]:
    """Register Native Messaging Host manifests in HKCU for Chrome, Edge, Brave, and Firefox (no admin required)."""
    targets = browsers or ["chrome", "edge", "firefox", "brave"]
    launcher = _create_native_host_launcher()
    manifests = _write_native_manifests(launcher, chrome_extension_ids)
    results: dict[str, bool] = {}

    if sys.platform != "win32":
        return {b: False for b in targets}

    import winreg
    for b in targets:
        key_path = _HKCU_NATIVE_KEYS.get(b)
        manifest_path = manifests.get(b)
        if not key_path or not manifest_path:
            results[b] = False
            continue
        try:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as k:
                winreg.SetValueEx(k, "", 0, winreg.REG_SZ, str(manifest_path))
            results[b] = True
        except OSError:
            results[b] = False
    return results


def unregister_native_hosts(browsers: list[str] | None = None) -> dict[str, bool]:
    """Remove HKCU Native Messaging Host registry keys cleanly."""
    targets = browsers or ["chrome", "edge", "firefox", "brave"]
    results: dict[str, bool] = {}
    if sys.platform != "win32":
        return {b: False for b in targets}
    import winreg
    for b in targets:
        key_path = _HKCU_NATIVE_KEYS.get(b)
        if not key_path:
            continue
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key_path)
            results[b] = True
        except FileNotFoundError:
            results[b] = True
        except OSError:
            results[b] = False
    return results


def test_bridge_connection() -> tuple[bool, dict[str, Any]]:
    """Ping the local Azhar DM desktop bridge server."""
    try:
        with urlopen(f"http://{BRIDGE_HOST}:{BRIDGE_PORT}/ping", timeout=3) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return bool(data.get("ok")), data
    except Exception as exc:
        return False, {"ok": False, "error": str(exc)}


def open_browser_extensions_page(browser: str) -> bool:
    """Launch the specified browser directly to its extension management page."""
    exe = find_browser_exe(browser)
    url = _EXT_PAGES.get(browser.lower())
    if not exe or not url:
        return False
    try:
        subprocess.Popen([str(exe), url])
        return True
    except Exception:
        return False


def open_official_store_page(browser: str) -> bool:
    """Open the official browser extension store listing if configured."""
    url = get_official_store_url(browser)
    if not url:
        return False
    exe = find_browser_exe(browser)
    try:
        if exe:
            subprocess.Popen([str(exe), url])
        else:
            import webbrowser
            webbrowser.open(url)
        return True
    except Exception:
        return False
