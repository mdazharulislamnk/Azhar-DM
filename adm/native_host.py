"""Native Messaging Host stdio bridge for Chrome, Edge, and Firefox extensions."""

from __future__ import annotations

import json
import struct
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

BRIDGE_BASE = "http://127.0.0.1:45789"


def _ensure_desktop_app_running(minimized: bool = True) -> bool:
    """Auto-launch AzharDM silently in tray if closed so browser extension always works like IDM."""
    try:
        with urlopen(f"{BRIDGE_BASE}/ping", timeout=0.6) as resp:
            if resp.status == 200:
                return True
    except Exception:
        pass

    try:
        kwargs: dict[str, Any] = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        extra = ["--minimized"] if minimized else []
        if getattr(sys, "frozen", False):
            subprocess.Popen([str(Path(sys.executable).resolve()), *extra], **kwargs)
        else:
            main_py = Path(__file__).resolve().parent.parent / "main.py"
            subprocess.Popen([sys.executable, str(main_py), *extra], **kwargs)
    except Exception:
        return False

    for _ in range(40):
        time.sleep(0.2)
        try:
            with urlopen(f"{BRIDGE_BASE}/ping", timeout=0.8) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            continue
    return False


def read_native_message(stream: Any = None) -> dict[str, Any] | None:
    inp = stream or sys.stdin.buffer
    raw_len = inp.read(4)
    if len(raw_len) < 4:
        return None
    msg_len = struct.unpack("<I", raw_len)[0]
    if msg_len <= 0 or msg_len > 10 * 1024 * 1024:
        return None
    data = inp.read(msg_len)
    if not data:
        return None
    return json.loads(data.decode("utf-8"))


def write_native_message(obj: dict[str, Any], stream: Any = None) -> None:
    out = stream or sys.stdout.buffer
    encoded = json.dumps(obj).encode("utf-8")
    out.write(struct.pack("<I", len(encoded)))
    out.write(encoded)
    out.flush()


def dispatch_message(msg: dict[str, Any]) -> dict[str, Any]:
    action = str(msg.get("action") or "add").lower()
    try:
        if action == "ping":
            if msg.get("wake"):
                _ensure_desktop_app_running(minimized=True)
            browser = str(msg.get("browser") or "")
            url = f"{BRIDGE_BASE}/ping?browser={browser}" if browser else f"{BRIDGE_BASE}/ping"
            with urlopen(url, timeout=4) as resp:
                return json.loads(resp.read().decode("utf-8"))
        if action == "history":
            _ensure_desktop_app_running(minimized=True)
            with urlopen(f"{BRIDGE_BASE}/history", timeout=5) as resp:
                return json.loads(resp.read().decode("utf-8"))
        if action == "settings":
            _ensure_desktop_app_running(minimized=True)
            with urlopen(f"{BRIDGE_BASE}/settings", timeout=5) as resp:
                return json.loads(resp.read().decode("utf-8"))
        if action == "probe-media":
            _ensure_desktop_app_running(minimized=True)
            req = Request(
                f"{BRIDGE_BASE}/probe-media",
                data=json.dumps(msg).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(req, timeout=45) as resp:
                return json.loads(resp.read().decode("utf-8"))
        # Default: add download (auto-launch desktop app silently in tray if currently closed!)
        _ensure_desktop_app_running(minimized=True)
        req = Request(
            f"{BRIDGE_BASE}/add",
            data=json.dumps(msg).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(req, timeout=8) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def main() -> None:
    while True:
        msg = read_native_message()
        if msg is None:
            break
        resp = dispatch_message(msg)
        write_native_message(resp)


if __name__ == "__main__":
    main()
