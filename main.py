"""Entry point for Azhar Download Manager (ADM) — GUI (single-instance) and --native-host mode."""

from __future__ import annotations

import ctypes
import sys
import time
from urllib.request import Request, urlopen

SINGLE_INSTANCE_MUTEX = "Local\\AzharDownloadManager_SingleInstance_v1"
ERROR_ALREADY_EXISTS = 183


class SingleInstanceGuard:
    """Windows named-mutex guard ensuring only 1 GUI/background instance of Azhar DM runs."""

    def __init__(self, mutex_name: str = SINGLE_INSTANCE_MUTEX) -> None:
        self.mutex_name = mutex_name
        self._handle = None
        self.already_running = False

    def acquire(self) -> bool:
        if sys.platform != "win32":
            return True
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        handle = kernel32.CreateMutexW(None, False, self.mutex_name)
        last_err = ctypes.get_last_error()
        if not handle:
            return True
        self._handle = handle
        if last_err == ERROR_ALREADY_EXISTS:
            self.already_running = True
            self.release()
            return False
        return True

    def release(self) -> None:
        if self._handle and sys.platform == "win32":
            try:
                kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
                kernel32.CloseHandle(self._handle)
            except Exception:
                pass
            self._handle = None


def notify_existing_instance(port: int = 45789, retries: int = 6) -> bool:
    """Tell the already-running Azhar DM process to restore & focus its existing window."""
    url = f"http://127.0.0.1:{port}/activate"
    for _ in range(max(1, retries)):
        try:
            req = Request(url, data=b"{}", headers={"Content-Type": "application/json"}, method="POST")
            with urlopen(req, timeout=1.5) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.25)
    return False


def _set_windows_app_id() -> None:
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "Azhar.DownloadManager.1.0"
            )
        except Exception:
            pass


def main() -> None:
    # Support running as Chrome/Edge/Firefox Native Messaging Host without loading Qt GUI
    if "--native-host" in sys.argv:
        from adm.native_host import main as native_host_main

        native_host_main()
        return

    # Enforce strictly one running desktop + tray instance; re-opening focuses existing window
    from adm.config import APP_NAME, BRIDGE_PORT, AppSettings

    start_minimized = "--minimized" in sys.argv
    guard = SingleInstanceGuard()
    if not guard.acquire():
        if not start_minimized:
            notify_existing_instance(port=BRIDGE_PORT)
        sys.exit(0)

    try:
        _set_windows_app_id()
        from PySide6.QtWidgets import QApplication
        from adm.main_window import MainWindow
        from adm.storage import DownloadStore

        app = QApplication(sys.argv)
        app.setApplicationName(APP_NAME)
        app.setQuitOnLastWindowClosed(False)

        settings = AppSettings.load()
        store = DownloadStore()
        window = MainWindow(settings, store)
        if not start_minimized:
            window.show()
        code = app.exec()
    finally:
        guard.release()
    sys.exit(code)


if __name__ == "__main__":
    main()
