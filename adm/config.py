"""Configuration, IDM categories, quality presets, persistent settings, and Qt6 QSS themes."""

from __future__ import annotations

import json
import os
import secrets
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

APP_NAME = "Azhar Download Manager"
APP_SHORT_NAME = "Azhar DM"
APP_VERSION = "1.0.0"
APP_AUTHOR = "Azhar"
BRIDGE_HOST = "127.0.0.1"
BRIDGE_PORT = 45789

# Classic IDM file categories and their extension + MIME mappings
CATEGORIES: list[str] = [
    "Video",
    "Audio",
    "Programs",
    "Documents",
    "Compressed",
    "Images",
    "General",
]

CATEGORY_EXTENSIONS: dict[str, set[str]] = {
    "Video": {
        ".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v",
        ".mpg", ".mpeg", ".3gp", ".ts", ".m3u8", ".ogv",
    },
    "Audio": {
        ".mp3", ".m4a", ".wav", ".flac", ".aac", ".ogg", ".opus", ".wma",
        ".aiff", ".mid", ".m4r", ".weba",
    },
    "Programs": {
        ".exe", ".msi", ".msix", ".appx", ".bat", ".cmd", ".ps1", ".apk",
        ".deb", ".rpm", ".dmg", ".pkg", ".dll", ".jar", ".appimage",
    },
    "Documents": {
        ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt",
        ".rtf", ".csv", ".odt", ".epub", ".mobi", ".md", ".json", ".xml",
    },
    "Compressed": {
        ".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".zst", ".tgz",
        ".iso", ".img", ".cab",
    },
    "Images": {
        ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".bmp", ".ico",
        ".tiff", ".tif", ".avif", ".heic", ".psd",
    },
}

AUDIO_FORMATS: list[str] = ["MP3", "M4A", "WebM", "WAV"]
AUDIO_BITRATES: list[str] = ["320k", "256k", "192k", "128k"]
VIDEO_CONTAINERS: list[str] = ["MP4", "MKV", "Original"]

MEDIA_QUALITY_PRESETS: dict[str, str] = {
    "Best Available": "bestvideo+bestaudio/best",
    "4K (2160p)": "bestvideo[height<=2160]+bestaudio/best[height<=2160]",
    "2K (1440p)": "bestvideo[height<=1440]+bestaudio/best[height<=1440]",
    "1080p": (
        "bestvideo[height<=1080][vcodec^=avc]+bestaudio[acodec^=mp4a]/"
        "bestvideo[height<=1080]+bestaudio/best[height<=1080]"
    ),
    "720p": (
        "bestvideo[height<=720][vcodec^=avc]+bestaudio[acodec^=mp4a]/"
        "bestvideo[height<=720]+bestaudio/best[height<=720]"
    ),
    "480p": (
        "bestvideo[height<=480][vcodec^=avc]+bestaudio[acodec^=mp4a]/"
        "bestvideo[height<=480]+bestaudio/best[height<=480]"
    ),
    "360p": (
        "bestvideo[height<=360][vcodec^=avc]+bestaudio[acodec^=mp4a]/"
        "bestvideo[height<=360]+bestaudio/best[height<=360]"
    ),
    "144p": (
        "bestvideo[height<=144][vcodec^=avc]+bestaudio[acodec^=mp4a]/"
        "bestvideo[height<=144]+bestaudio/best[height<=144]"
    ),
    "Audio Only": "bestaudio[ext=m4a]/bestaudio",
}


def get_app_data_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    data_dir = Path(base) / "AzharDM"
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir


def get_default_base_download_dir() -> Path:
    return Path.home() / "Downloads" / "Azhar Download Manager"


def default_category_dirs(base_dir: Path | None = None) -> dict[str, str]:
    root = base_dir or get_default_base_download_dir()
    return {cat: str(root / cat) for cat in CATEGORIES}


def default_intercept_categories() -> dict[str, bool]:
    return {cat: True for cat in CATEGORIES}


@dataclass
class SchedulerConfig:
    enabled: bool = False
    start_time: str = "02:00"
    stop_enabled: bool = False
    stop_time: str = "06:00"
    queue_name: str = "Main Queue"
    on_complete_action: str = "None"  # "None" | "Exit App" | "Sleep PC" | "Shutdown PC"


@dataclass
class AppSettings:
    base_download_dir: str = field(default_factory=lambda: str(get_default_base_download_dir()))
    category_dirs: dict[str, str] = field(default_factory=default_category_dirs)
    max_connections: int = 8           # Default IDM parallel segments per file (1..32)
    max_concurrent: int = 3            # Max simultaneous active downloads (1..10)
    global_speed_limit_kbps: int = 0   # 0 = Unlimited
    speed_limiter_enabled: bool = False
    theme: str = "dark"                # "dark" | "light"
    clipboard_monitor: bool = True
    minimize_to_tray: bool = True
    show_progress_popup: bool = True
    show_complete_dialog: bool = True
    show_drop_target: bool = False
    drop_target_x: int | None = None
    drop_target_y: int | None = None
    drop_target_opacity: float = 0.95
    auto_start_intercepted: bool = False  # If True, start browser downloads without showing dialog
    browser_interception_enabled: bool = True
    intercept_categories: dict[str, bool] = field(default_factory=default_intercept_categories)
    notify_on_start: bool = True
    default_media_quality: str = "Best Available"
    auto_retry_count: int = 5
    bridge_token: str = field(default_factory=lambda: secrets.token_hex(16))
    scheduler: dict[str, Any] = field(default_factory=lambda: asdict(SchedulerConfig()))

    @classmethod
    def settings_file(cls) -> Path:
        return get_app_data_dir() / "settings.json"

    @classmethod
    def load(cls) -> "AppSettings":
        path = cls.settings_file()
        if path.exists():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                defaults = cls()
                merged_cats = default_category_dirs(Path(raw.get("base_download_dir", defaults.base_download_dir)))
                if isinstance(raw.get("category_dirs"), dict):
                    for k, v in raw["category_dirs"].items():
                        mapped = "Audio" if k == "Music" else k
                        if mapped in CATEGORIES and isinstance(v, str) and v.strip():
                            merged_cats[mapped] = v

                merged_intercept = default_intercept_categories()
                if isinstance(raw.get("intercept_categories"), dict):
                    for k, v in raw["intercept_categories"].items():
                        mapped = "Audio" if k == "Music" else k
                        if mapped in CATEGORIES:
                            merged_intercept[mapped] = bool(v)

                merged_sched = asdict(SchedulerConfig())
                if isinstance(raw.get("scheduler"), dict):
                    merged_sched.update(raw["scheduler"])

                return cls(
                    base_download_dir=raw.get("base_download_dir") or defaults.base_download_dir,
                    category_dirs=merged_cats,
                    max_connections=max(1, min(32, int(raw.get("max_connections", 8)))),
                    max_concurrent=max(1, min(10, int(raw.get("max_concurrent", 3)))),
                    global_speed_limit_kbps=max(0, int(raw.get("global_speed_limit_kbps", 0))),
                    speed_limiter_enabled=bool(raw.get("speed_limiter_enabled", False)),
                    theme=raw.get("theme") if raw.get("theme") in ("dark", "light") else "dark",
                    clipboard_monitor=bool(raw.get("clipboard_monitor", True)),
                    minimize_to_tray=bool(raw.get("minimize_to_tray", True)),
                    show_progress_popup=bool(raw.get("show_progress_popup", True)),
                    show_complete_dialog=bool(raw.get("show_complete_dialog", True)),
                    show_drop_target=bool(raw.get("show_drop_target", False)),
                    drop_target_x=(
                        int(raw["drop_target_x"])
                        if isinstance(raw.get("drop_target_x"), (int, float))
                        and not isinstance(raw.get("drop_target_x"), bool)
                        else None
                    ),
                    drop_target_y=(
                        int(raw["drop_target_y"])
                        if isinstance(raw.get("drop_target_y"), (int, float))
                        and not isinstance(raw.get("drop_target_y"), bool)
                        else None
                    ),
                    drop_target_opacity=max(
                        0.55,
                        min(1.0, float(raw.get("drop_target_opacity", 0.95))),
                    ),
                    auto_start_intercepted=bool(raw.get("auto_start_intercepted", False)),
                    browser_interception_enabled=bool(raw.get("browser_interception_enabled", True)),
                    intercept_categories=merged_intercept,
                    notify_on_start=bool(raw.get("notify_on_start", True)),
                    default_media_quality=(
                        raw.get("default_media_quality")
                        if raw.get("default_media_quality") in MEDIA_QUALITY_PRESETS
                        else "Best Available"
                    ),
                    auto_retry_count=max(0, min(20, int(raw.get("auto_retry_count", 5)))),
                    bridge_token=raw.get("bridge_token") or defaults.bridge_token,
                    scheduler=merged_sched,
                )
            except Exception:
                pass
        s = cls()
        s.save()
        return s

    def save(self) -> None:
        path = self.settings_file()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        except Exception:
            pass

    def ensure_workspace_dirs(self) -> None:
        """Ensure all category folders plus Temporary/, Incomplete/, and Extension Integration Guide/ exist."""
        for cat in CATEGORIES:
            self.get_category_dir(cat)
        self.get_incomplete_dir()
        self.get_temporary_dir()
        self.get_extension_guide_dir()
        try:
            from adm.binaries import sync_browser_guide_to_dir

            sync_browser_guide_to_dir(Path(self.base_download_dir))
        except Exception:
            pass

    def get_extension_guide_dir(self) -> Path:
        p = Path(self.base_download_dir) / "Extension Integration Guide"
        p.mkdir(parents=True, exist_ok=True)
        return p

    def get_category_dir(self, category: str) -> Path:
        mapped = "Audio" if category == "Music" else category
        path_str = self.category_dirs.get(mapped) or str(Path(self.base_download_dir) / mapped)
        p = Path(path_str)
        p.mkdir(parents=True, exist_ok=True)
        return p

    def get_incomplete_dir(self) -> Path:
        p = Path(self.base_download_dir) / "Incomplete"
        p.mkdir(parents=True, exist_ok=True)
        return p

    def get_temporary_dir(self) -> Path:
        p = Path(self.base_download_dir) / "Temporary"
        p.mkdir(parents=True, exist_ok=True)
        return p


DARK_QSS = """
QMainWindow, QDialog, QWidget#CentralRoot {
    background-color: #0B1120;
    color: #F1F5F9;
    font-family: "Segoe UI";
    font-size: 13px;
}
QWidget {
    color: #F1F5F9;
    font-family: "Segoe UI";
}
QFrame#TopBar, QFrame#HeaderFrame {
    background-color: #111A2E;
    border-bottom: 1px solid #1E293B;
}
QFrame#ToolbarFrame {
    background-color: #0F172A;
    border-bottom: 1px solid #1E293B;
}
QFrame#CardFrame {
    background-color: #162036;
    border: 1px solid #26344F;
    border-radius: 10px;
}
QFrame#StatusFooter {
    background-color: #111A2E;
    border-top: 1px solid #1E293B;
}
QLabel#MutedLabel {
    color: #94A3B8;
}
QLabel#TitleLabel {
    color: #F8FAFC;
    font-size: 17px;
    font-weight: 700;
}
QPushButton {
    background-color: #1E293B;
    color: #F1F5F9;
    border: 1px solid #334155;
    border-radius: 7px;
    padding: 6px 12px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #2B3B55;
    border-color: #475569;
}
QPushButton:pressed {
    background-color: #172033;
}
QPushButton:disabled {
    background-color: #151E30;
    color: #475569;
    border-color: #1E293B;
}
QPushButton#PrimaryBtn {
    background-color: #38BDF8;
    color: #06101F;
    border: none;
    font-weight: 700;
}
QPushButton#PrimaryBtn:hover {
    background-color: #0EA5E9;
}
QPushButton#SuccessBtn {
    background-color: #22C55E;
    color: #052E16;
    border: none;
    font-weight: 700;
}
QPushButton#SuccessBtn:hover {
    background-color: #16A34A;
}
QPushButton#WarningBtn {
    background-color: #F59E0B;
    color: #1E1302;
    border: none;
    font-weight: 700;
}
QPushButton#WarningBtn:hover {
    background-color: #D97706;
}
QPushButton#DangerBtn {
    background-color: #EF4444;
    color: #FFFFFF;
    border: none;
    font-weight: 700;
}
QPushButton#DangerBtn:hover {
    background-color: #DC2626;
}
QPushButton#ToolbarBtn {
    background-color: transparent;
    color: #E2E8F0;
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 6px 11px;
    font-weight: 600;
}
QPushButton#ToolbarBtn:hover {
    background-color: #1E293B;
    border-color: #334155;
}
QPushButton#ToolbarBtn:checked {
    background-color: #1D4ED8;
    color: #FFFFFF;
    border-color: #3B82F6;
}
QLineEdit, QPlainTextEdit, QComboBox, QSpinBox, QTimeEdit {
    background-color: #0D1526;
    color: #F1F5F9;
    border: 1px solid #26344F;
    border-radius: 7px;
    padding: 6px 10px;
    selection-background-color: #0284C7;
}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QTimeEdit:focus {
    border-color: #38BDF8;
}
QComboBox::drop-down {
    border: none;
    width: 24px;
}
QComboBox QAbstractItemView {
    background-color: #162036;
    color: #F1F5F9;
    border: 1px solid #334155;
    selection-background-color: #0284C7;
}
QTreeWidget {
    background-color: #111A2E;
    color: #E2E8F0;
    border: none;
    border-right: 1px solid #1E293B;
    padding: 6px;
    outline: 0;
}
QTreeWidget::item {
    padding: 6px 8px;
    border-radius: 6px;
}
QTreeWidget::item:hover {
    background-color: #1B2942;
}
QTreeWidget::item:selected {
    background-color: #0EA5E9;
    color: #06101F;
    font-weight: 700;
}
QTableWidget {
    background-color: #0B1120;
    alternate-background-color: #0F172A;
    color: #F1F5F9;
    gridline-color: #1E293B;
    border: none;
    selection-background-color: #1E3A5F;
    selection-color: #FFFFFF;
    outline: 0;
}
QTableWidget::item {
    padding: 6px 8px;
}
QHeaderView::section {
    background-color: #111A2E;
    color: #94A3B8;
    border: none;
    border-bottom: 1px solid #26344F;
    border-right: 1px solid #1E293B;
    padding: 7px 10px;
    font-weight: 700;
}
QTabWidget::pane {
    border: 1px solid #26344F;
    background-color: #111A2E;
    border-radius: 8px;
}
QTabBar::tab {
    background-color: #162036;
    color: #94A3B8;
    padding: 8px 16px;
    border-top-left-radius: 7px;
    border-top-right-radius: 7px;
    margin-right: 3px;
    font-weight: 600;
}
QTabBar::tab:selected {
    background-color: #0284C7;
    color: #FFFFFF;
}
QGroupBox {
    border: 1px solid #26344F;
    border-radius: 8px;
    margin-top: 12px;
    padding-top: 10px;
    font-weight: 700;
    color: #CBD5E1;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
}
QMenu {
    background-color: #162036;
    color: #F1F5F9;
    border: 1px solid #334155;
    padding: 4px;
}
QMenu::item {
    padding: 6px 24px 6px 12px;
    border-radius: 5px;
}
QMenu::item:selected {
    background-color: #0284C7;
    color: #FFFFFF;
}
QScrollBar:vertical {
    background: #0F172A;
    width: 10px;
    border-radius: 5px;
}
QScrollBar::handle:vertical {
    background: #334155;
    border-radius: 5px;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover {
    background: #38BDF8;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QScrollBar:horizontal {
    background: #0F172A;
    height: 10px;
    border-radius: 5px;
}
QScrollBar::handle:horizontal {
    background: #334155;
    border-radius: 5px;
    min-width: 24px;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}
QCheckBox {
    spacing: 8px;
}
QSplitter::handle {
    background-color: #1E293B;
}
"""

LIGHT_QSS = """
QMainWindow, QDialog, QWidget#CentralRoot {
    background-color: #F1F5F9;
    color: #0F172A;
    font-family: "Segoe UI";
    font-size: 13px;
}
QWidget {
    color: #0F172A;
    font-family: "Segoe UI";
}
QFrame#TopBar, QFrame#HeaderFrame {
    background-color: #FFFFFF;
    border-bottom: 1px solid #CBD5E1;
}
QFrame#ToolbarFrame {
    background-color: #F8FAFC;
    border-bottom: 1px solid #CBD5E1;
}
QFrame#CardFrame {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 10px;
}
QFrame#StatusFooter {
    background-color: #FFFFFF;
    border-top: 1px solid #CBD5E1;
}
QLabel#MutedLabel {
    color: #475569;
}
QLabel#TitleLabel {
    color: #0F172A;
    font-size: 17px;
    font-weight: 700;
}
QPushButton {
    background-color: #E2E8F0;
    color: #0F172A;
    border: 1px solid #CBD5E1;
    border-radius: 7px;
    padding: 6px 12px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #CBD5E1;
}
QPushButton:disabled {
    background-color: #F1F5F9;
    color: #94A3B8;
    border-color: #E2E8F0;
}
QPushButton#PrimaryBtn {
    background-color: #0284C7;
    color: #FFFFFF;
    border: none;
    font-weight: 700;
}
QPushButton#PrimaryBtn:hover {
    background-color: #0369A1;
}
QPushButton#SuccessBtn {
    background-color: #16A34A;
    color: #FFFFFF;
    border: none;
    font-weight: 700;
}
QPushButton#SuccessBtn:hover {
    background-color: #15803D;
}
QPushButton#WarningBtn {
    background-color: #D97706;
    color: #FFFFFF;
    border: none;
    font-weight: 700;
}
QPushButton#WarningBtn:hover {
    background-color: #B45309;
}
QPushButton#DangerBtn {
    background-color: #DC2626;
    color: #FFFFFF;
    border: none;
    font-weight: 700;
}
QPushButton#DangerBtn:hover {
    background-color: #B91C1C;
}
QPushButton#ToolbarBtn {
    background-color: transparent;
    color: #1E293B;
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 6px 11px;
    font-weight: 600;
}
QPushButton#ToolbarBtn:hover {
    background-color: #E2E8F0;
    border-color: #CBD5E1;
}
QPushButton#ToolbarBtn:checked {
    background-color: #0284C7;
    color: #FFFFFF;
}
QLineEdit, QPlainTextEdit, QComboBox, QSpinBox, QTimeEdit {
    background-color: #FFFFFF;
    color: #0F172A;
    border: 1px solid #CBD5E1;
    border-radius: 7px;
    padding: 6px 10px;
    selection-background-color: #0284C7;
    selection-color: #FFFFFF;
}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QTimeEdit:focus {
    border-color: #0284C7;
}
QComboBox QAbstractItemView {
    background-color: #FFFFFF;
    color: #0F172A;
    border: 1px solid #CBD5E1;
    selection-background-color: #0284C7;
    selection-color: #FFFFFF;
}
QTreeWidget {
    background-color: #FFFFFF;
    color: #1E293B;
    border: none;
    border-right: 1px solid #CBD5E1;
    padding: 6px;
    outline: 0;
}
QTreeWidget::item {
    padding: 6px 8px;
    border-radius: 6px;
}
QTreeWidget::item:hover {
    background-color: #F1F5F9;
}
QTreeWidget::item:selected {
    background-color: #0284C7;
    color: #FFFFFF;
    font-weight: 700;
}
QTableWidget {
    background-color: #FFFFFF;
    alternate-background-color: #F8FAFC;
    color: #0F172A;
    gridline-color: #E2E8F0;
    border: none;
    selection-background-color: #BAE6FD;
    selection-color: #0F172A;
    outline: 0;
}
QTableWidget::item {
    padding: 6px 8px;
}
QHeaderView::section {
    background-color: #F8FAFC;
    color: #475569;
    border: none;
    border-bottom: 1px solid #CBD5E1;
    border-right: 1px solid #E2E8F0;
    padding: 7px 10px;
    font-weight: 700;
}
QTabWidget::pane {
    border: 1px solid #CBD5E1;
    background-color: #FFFFFF;
    border-radius: 8px;
}
QTabBar::tab {
    background-color: #E2E8F0;
    color: #475569;
    padding: 8px 16px;
    border-top-left-radius: 7px;
    border-top-right-radius: 7px;
    margin-right: 3px;
    font-weight: 600;
}
QTabBar::tab:selected {
    background-color: #0284C7;
    color: #FFFFFF;
}
QGroupBox {
    border: 1px solid #CBD5E1;
    border-radius: 8px;
    margin-top: 12px;
    padding-top: 10px;
    font-weight: 700;
    color: #334155;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
}
QMenu {
    background-color: #FFFFFF;
    color: #0F172A;
    border: 1px solid #CBD5E1;
    padding: 4px;
}
QMenu::item {
    padding: 6px 24px 6px 12px;
    border-radius: 5px;
}
QMenu::item:selected {
    background-color: #0284C7;
    color: #FFFFFF;
}
QScrollBar:vertical {
    background: #F1F5F9;
    width: 10px;
    border-radius: 5px;
}
QScrollBar::handle:vertical {
    background: #CBD5E1;
    border-radius: 5px;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover {
    background: #0284C7;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QCheckBox {
    spacing: 8px;
}
"""
