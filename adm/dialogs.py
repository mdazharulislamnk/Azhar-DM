"""IDM-style dialogs: Download File Info, YouTube Media Dialog, Segmented Progress, Properties, Batch, Scheduler, Settings."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from PySide6.QtCore import Qt, QTime, QTimer, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from adm.binaries import (
    get_asset_path,
    get_browser_guide_pdf,
    get_extension_dir,
    get_extension_packages_dir,
    get_yt_dlp_version,
    update_yt_dlp,
)
from adm.browser_integration import (
    detect_installed_browsers,
    get_official_store_url,
    open_browser_extensions_page,
    open_official_store_page,
    register_native_hosts,
    test_bridge_connection,
    unregister_native_hosts,
)
from adm.config import (
    APP_NAME,
    AUDIO_BITRATES,
    AUDIO_FORMATS,
    CATEGORIES,
    MEDIA_QUALITY_PRESETS,
    VIDEO_CONTAINERS,
    AppSettings,
)
from adm.http_engine import probe_http_url
from adm.manager import DownloadManager
from adm.media_engine import MediaProbeResult, probe_media_url
from adm.storage import DownloadRecord
from adm.utils import (
    detect_category,
    expand_batch_urls,
    format_bytes,
    format_eta,
    format_speed,
    guess_filename_from_url,
    is_media_site_url,
    is_valid_url,
    open_file,
    open_folder,
    reveal_file,
    to_canonical_media_url,
)
from adm.widgets import SegmentedProgressWidget


def _format_duration_hms(sec: int) -> str:
    if not sec or sec <= 0:
        return "--:--"
    h, rem = divmod(int(sec), 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"


# =============================================================================
# 1. IDM "Download File Info" Dialog (Direct / Browser Intercepted Files)
# =============================================================================
class AddDownloadDialog(QDialog):
    """IDM-style Download File Info dialog with MIME/category detection, options & probe."""

    _probe_ready = Signal(dict)

    def __init__(
        self,
        settings: AppSettings,
        initial_url: str = "",
        suggested_filename: str = "",
        extra_headers: dict[str, str] | None = None,
        cookies_str: str = "",
        source_browser: str = "",
        initial_size: int = 0,
        initial_mime: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.extra_headers = extra_headers or {}
        self.cookies_str = cookies_str or ""
        self.source_browser = source_browser
        self.start_immediately = True

        self._probed_total_bytes = max(0, int(initial_size))
        self._probed_resumable = True
        self._probed_final_url = ""
        self._probed_etag = ""
        self._probed_last_modified = ""
        self._probed_mime = initial_mime or ""

        self.setWindowTitle("Download File Info — Azhar Download Manager")
        self.setMinimumWidth(650)
        ico = get_asset_path("azhar.ico")
        if ico:
            self.setWindowIcon(QIcon(str(ico)))

        self._probe_ready.connect(self._apply_probe_result)
        self._build_ui()

        if initial_url.strip():
            self.url_edit.setText(initial_url.strip())
            if suggested_filename:
                self.filename_edit.setText(suggested_filename)
                cat = detect_category(suggested_filename, content_type=self._probed_mime)
                self.category_combo.setCurrentText(cat)
            self._trigger_probe()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(12)
        root.setContentsMargins(18, 16, 18, 16)

        url_row = QHBoxLayout()
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("Paste direct download link (HTTP / HTTPS)...")
        self.probe_btn = QPushButton("Check Link")
        self.probe_btn.clicked.connect(self._trigger_probe)
        url_row.addWidget(self.url_edit, 1)
        url_row.addWidget(self.probe_btn)

        form = QFormLayout()
        form.setSpacing(9)
        form.addRow("Download URL:", url_row)

        self.filename_edit = QLineEdit()
        self.filename_edit.setPlaceholderText("Auto-detected filename...")
        form.addRow("File Name:", self.filename_edit)

        cat_row = QHBoxLayout()
        self.category_combo = QComboBox()
        self.category_combo.addItems(CATEGORIES)
        self.category_combo.currentTextChanged.connect(self._on_category_changed)

        self.queue_combo = QComboBox()
        self.queue_combo.addItems(["Main Queue", "Secondary Queue"])

        cat_row.addWidget(self.category_combo, 1)
        cat_row.addWidget(QLabel("Queue:"))
        cat_row.addWidget(self.queue_combo, 1)
        form.addRow("Category:", cat_row)

        save_row = QHBoxLayout()
        self.save_dir_edit = QLineEdit(str(self.settings.get_category_dir("General")))
        browse_btn = QPushButton("Browse...")
        browse_btn.clicked.connect(self._browse_dir)
        save_row.addWidget(self.save_dir_edit, 1)
        save_row.addWidget(browse_btn)
        form.addRow("Destination:", save_row)

        self.desc_edit = QLineEdit()
        self.desc_edit.setPlaceholderText("Optional description...")
        form.addRow("Description:", self.desc_edit)
        root.addLayout(form)

        # Metadata Summary Box
        info_box = QGroupBox("File Details")
        grid = QGridLayout(info_box)
        self.size_lbl = QLabel(f"File Size: {format_bytes(self._probed_total_bytes) if self._probed_total_bytes else '-'}")
        self.type_lbl = QLabel(f"File Type: {self._probed_mime or '-'}")
        src_text = self.source_browser.capitalize() if self.source_browser else (
            urlparse(self.extra_headers.get("Referer", "")).hostname or "Direct Input"
        )
        self.source_lbl = QLabel(f"Source: {src_text}")
        self.resume_lbl = QLabel("Resume Capability: -")
        grid.addWidget(self.size_lbl, 0, 0)
        grid.addWidget(self.type_lbl, 0, 1)
        grid.addWidget(self.source_lbl, 1, 0)
        grid.addWidget(self.resume_lbl, 1, 1)
        root.addWidget(info_box)

        # Collapsible "Download with Options" panel
        self.options_box = QGroupBox("Advanced Download Options")
        opt_lay = QHBoxLayout(self.options_box)
        opt_lay.addWidget(QLabel("Connections:"))
        self.conn_spin = QSpinBox()
        self.conn_spin.setRange(1, 32)
        self.conn_spin.setValue(self.settings.max_connections)
        opt_lay.addWidget(self.conn_spin)
        opt_lay.addSpacing(16)
        opt_lay.addWidget(QLabel("Speed Limit (0 = Unlimited):"))
        self.limit_spin = QSpinBox()
        self.limit_spin.setRange(0, 500_000)
        self.limit_spin.setSingleStep(128)
        self.limit_spin.setSuffix(" KB/s")
        opt_lay.addWidget(self.limit_spin)
        opt_lay.addStretch(1)
        self.options_box.setVisible(False)
        root.addWidget(self.options_box)

        # Action Buttons (IDM style: Download Now, Download Later, Download with Options, Cancel)
        btn_row = QHBoxLayout()
        self.opts_toggle_btn = QPushButton("Download with Options ▾")
        self.opts_toggle_btn.setCheckable(True)
        self.opts_toggle_btn.clicked.connect(lambda checked: self.options_box.setVisible(checked))

        btn_row.addWidget(self.opts_toggle_btn)
        btn_row.addStretch(1)

        later_btn = QPushButton("Download Later")
        later_btn.clicked.connect(self._accept_later)

        start_btn = QPushButton("↓  Download Now")
        start_btn.setObjectName("PrimaryBtn")
        start_btn.setDefault(True)
        start_btn.clicked.connect(self._accept_now)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)

        btn_row.addWidget(later_btn)
        btn_row.addWidget(start_btn)
        btn_row.addWidget(cancel_btn)
        root.addLayout(btn_row)

    def _on_category_changed(self, cat: str) -> None:
        self.save_dir_edit.setText(str(self.settings.get_category_dir(cat)))

    def _browse_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Choose Save Folder", self.save_dir_edit.text())
        if chosen:
            self.save_dir_edit.setText(chosen)

    def _trigger_probe(self) -> None:
        raw = self.url_edit.text().strip()
        if not is_valid_url(raw):
            return
        self.probe_btn.setEnabled(False)
        if self._probed_total_bytes <= 0:
            self.size_lbl.setText("File Size: Checking...")
        self.resume_lbl.setText("Resume Capability: Checking...")

        def _w() -> None:
            res = probe_http_url(raw, self.extra_headers, self.cookies_str)
            self._probe_ready.emit({
                "final_url": res.final_url,
                "filename": res.filename,
                "total_bytes": res.total_bytes,
                "resumable": res.resumable,
                "content_type": res.content_type,
                "etag": res.etag,
                "last_modified": res.last_modified,
                "error": res.error,
            })

        threading.Thread(target=_w, daemon=True).start()

    def _apply_probe_result(self, info: dict[str, Any]) -> None:
        self.probe_btn.setEnabled(True)
        if info.get("total_bytes"):
            self._probed_total_bytes = int(info["total_bytes"])
        self._probed_resumable = bool(info.get("resumable", False))
        self._probed_final_url = info.get("final_url") or self.url_edit.text().strip()
        self._probed_mime = info.get("content_type") or self._probed_mime
        self._probed_etag = info.get("etag") or ""
        self._probed_last_modified = info.get("last_modified") or ""

        fn = info.get("filename") or guess_filename_from_url(self._probed_final_url)
        if not self.filename_edit.text().strip():
            self.filename_edit.setText(fn)
        cat = detect_category(self.filename_edit.text().strip() or fn, content_type=self._probed_mime)
        self.category_combo.setCurrentText(cat)

        self.size_lbl.setText(f"File Size: {format_bytes(self._probed_total_bytes)}")
        short_mime = (self._probed_mime.split(";")[0] if self._probed_mime else Path(fn).suffix.upper().lstrip(".") or "Unknown")
        self.type_lbl.setText(f"File Type: {short_mime}")
        self.resume_lbl.setText(
            "Resume Capability: Yes (Multi-Segment)" if self._probed_resumable else "Resume Capability: No (Single Stream)"
        )

    def _validate(self) -> bool:
        raw = self.url_edit.text().strip()
        if not is_valid_url(raw):
            QMessageBox.warning(self, "Invalid URL", "Please enter a valid HTTP or HTTPS URL.")
            return False
        if not self.filename_edit.text().strip():
            self.filename_edit.setText(guess_filename_from_url(raw))
        return True

    def _accept_now(self) -> None:
        if self._validate():
            self.start_immediately = True
            self.accept()

    def _accept_later(self) -> None:
        if self._validate():
            self.start_immediately = False
            self.accept()

    def get_result(self) -> dict[str, Any]:
        raw = self.url_edit.text().strip()
        return {
            "url": raw,
            "final_url": self._probed_final_url or raw,
            "filename": self.filename_edit.text().strip(),
            "save_dir": self.save_dir_edit.text().strip(),
            "category": self.category_combo.currentText(),
            "kind": "http",
            "total_bytes": self._probed_total_bytes,
            "resumable": self._probed_resumable,
            "headers": self.extra_headers,
            "cookies_str": self.cookies_str,
            "queue_name": self.queue_combo.currentText(),
            "description": self.desc_edit.text().strip(),
            "etag": self._probed_etag,
            "last_modified": self._probed_last_modified,
            "content_type": self._probed_mime,
            "source_browser": self.source_browser,
            "connections": self.conn_spin.value(),
            "speed_limit_kbps": self.limit_spin.value(),
            "start_now": self.start_immediately,
        }


# =============================================================================
# 2. Dedicated YouTube / Streaming Media Selection Dialog
# =============================================================================
class YouTubeMediaDialog(QDialog):
    """Dedicated YouTube & media selection dialog showing ONLY actually available formats & sizes."""

    _probe_done = Signal(object)
    _thumb_done = Signal(bytes)

    def __init__(
        self,
        settings: AppSettings,
        url: str,
        source_browser: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.url = to_canonical_media_url(url.strip())
        self.source_browser = source_browser
        self.start_immediately = True
        self._probe: MediaProbeResult | None = None

        self.setWindowTitle("Download Media — Azhar Download Manager")
        self.setMinimumSize(680, 520)

        self._probe_done.connect(self._on_probe_done)
        self._thumb_done.connect(self._on_thumb_done)
        self._build_ui()
        self._start_probe()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(12)
        root.setContentsMargins(16, 14, 16, 14)

        # Top Video Preview Card
        preview_box = QGroupBox("Video Information")
        p_lay = QHBoxLayout(preview_box)
        p_lay.setSpacing(14)

        self.thumb_lbl = QLabel("Loading...")
        self.thumb_lbl.setFixedSize(192, 108)
        self.thumb_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb_lbl.setStyleSheet("background-color: #0D1526; border-radius: 8px; color: #94A3B8;")
        p_lay.addWidget(self.thumb_lbl)

        meta_col = QVBoxLayout()
        self.title_edit = QLineEdit("Fetching video details...")
        self.title_edit.setPlaceholderText("Video title / filename")
        self.channel_lbl = QLabel("Channel: ...")
        self.channel_lbl.setObjectName("MutedLabel")
        self.duration_lbl = QLabel("Duration: --:--")
        self.duration_lbl.setObjectName("MutedLabel")
        meta_col.addWidget(QLabel("Title / File Name:"))
        meta_col.addWidget(self.title_edit)
        meta_col.addWidget(self.channel_lbl)
        meta_col.addWidget(self.duration_lbl)
        meta_col.addStretch(1)
        p_lay.addLayout(meta_col, 1)
        root.addWidget(preview_box)

        # Video vs Audio Selection Tabs
        self.tabs = QTabWidget()

        # ---- Tab 1: Download Video ---- #
        vid_tab = QWidget()
        v_lay = QVBoxLayout(vid_tab)
        v_lay.setSpacing(10)

        self.res_table = QTableWidget(0, 4)
        self.res_table.setHorizontalHeaderLabels(["Resolution", "Video Codec", "Est. File Size", "Merge Mode"])
        self.res_table.verticalHeader().setVisible(False)
        self.res_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.res_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.res_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        vh = self.res_table.horizontalHeader()
        vh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        vh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        vh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        vh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        v_lay.addWidget(self.res_table, 1)

        v_opts = QHBoxLayout()
        v_opts.addWidget(QLabel("Container Format:"))
        self.container_combo = QComboBox()
        self.container_combo.addItems(VIDEO_CONTAINERS)
        v_opts.addWidget(self.container_combo)
        v_opts.addSpacing(12)
        v_opts.addWidget(QLabel("Save To:"))
        self.vid_dir_edit = QLineEdit(str(self.settings.get_category_dir("Video")))
        v_browse = QPushButton("Browse")
        v_browse.clicked.connect(lambda: self._browse(self.vid_dir_edit))
        v_opts.addWidget(self.vid_dir_edit, 1)
        v_opts.addWidget(v_browse)
        v_lay.addLayout(v_opts)
        self.tabs.addTab(vid_tab, "Download Video")

        # ---- Tab 2: Download Audio ---- #
        aud_tab = QWidget()
        a_lay = QVBoxLayout(aud_tab)
        a_lay.setSpacing(12)

        a_form = QFormLayout()
        self.audio_fmt_combo = QComboBox()
        self.audio_fmt_combo.addItems(AUDIO_FORMATS)
        self.audio_fmt_combo.currentTextChanged.connect(self._update_audio_controls)
        a_form.addRow("Audio Format:", self.audio_fmt_combo)

        self.bitrate_combo = QComboBox()
        self.bitrate_combo.addItems(AUDIO_BITRATES)
        self.bitrate_combo.setCurrentText("192k")
        self.bitrate_combo.currentTextChanged.connect(self._update_audio_controls)
        a_form.addRow("Audio Bitrate (MP3):", self.bitrate_combo)

        self.audio_est_lbl = QLabel("-")
        a_form.addRow("Estimated Size:", self.audio_est_lbl)

        a_dir_row = QHBoxLayout()
        self.aud_dir_edit = QLineEdit(str(self.settings.get_category_dir("Audio")))
        a_browse = QPushButton("Browse")
        a_browse.clicked.connect(lambda: self._browse(self.aud_dir_edit))
        a_dir_row.addWidget(self.aud_dir_edit, 1)
        a_dir_row.addWidget(a_browse)
        a_form.addRow("Save To:", a_dir_row)
        a_lay.addLayout(a_form)
        a_lay.addStretch(1)
        self.tabs.addTab(aud_tab, "Download Audio")

        root.addWidget(self.tabs, 1)

        # Queue & Actions
        bot = QHBoxLayout()
        bot.addWidget(QLabel("Queue:"))
        self.queue_combo = QComboBox()
        self.queue_combo.addItems(["Main Queue", "Secondary Queue"])
        bot.addWidget(self.queue_combo)
        bot.addStretch(1)

        self.later_btn = QPushButton("Download Later")
        self.later_btn.setEnabled(False)
        self.later_btn.clicked.connect(lambda: self._finish(False))

        self.start_btn = QPushButton("↓  Download Now")
        self.start_btn.setObjectName("PrimaryBtn")
        self.start_btn.setEnabled(False)
        self.start_btn.clicked.connect(lambda: self._finish(True))

        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)

        bot.addWidget(self.later_btn)
        bot.addWidget(self.start_btn)
        bot.addWidget(cancel_btn)
        root.addLayout(bot)

    def _browse(self, edit: QLineEdit) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Choose Save Folder", edit.text())
        if chosen:
            edit.setText(chosen)

    def _start_probe(self) -> None:
        def _w() -> None:
            res = probe_media_url(self.url)
            self._probe_done.emit(res)
            if res.thumbnail_url:
                try:
                    req = Request(res.thumbnail_url, headers={"User-Agent": "Mozilla/5.0"})
                    with urlopen(req, timeout=10) as r:
                        self._thumb_done.emit(r.read())
                except Exception:
                    pass

        threading.Thread(target=_w, daemon=True).start()

    def _on_thumb_done(self, raw: bytes) -> None:
        pix = QPixmap()
        if pix.loadFromData(raw):
            self.thumb_lbl.setPixmap(
                pix.scaled(192, 108, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
            )

    def _on_probe_done(self, res: MediaProbeResult) -> None:
        self._probe = res
        if res.error:
            self.title_edit.setText("Could not inspect video")
            self.channel_lbl.setText(f"Error: {res.error}")
            QMessageBox.warning(self, "Media Probe Error", res.error)
            return

        self.title_edit.setText(res.title)
        self.channel_lbl.setText(f"Channel: {res.uploader or 'Unknown'}")
        self.duration_lbl.setText(f"Duration: {_format_duration_hms(res.duration_sec)}")

        # Populate ONLY actually available resolutions
        opts = res.video_options
        self.res_table.setRowCount(len(opts))
        for idx, opt in enumerate(opts):
            item0 = QTableWidgetItem(opt.label)
            item0.setData(Qt.ItemDataRole.UserRole, opt)
            self.res_table.setItem(idx, 0, item0)
            self.res_table.setItem(idx, 1, QTableWidgetItem(opt.vcodec.upper() or "AUTO"))
            self.res_table.setItem(idx, 2, QTableWidgetItem(format_bytes(opt.estimated_bytes)))
            self.res_table.setItem(idx, 3, QTableWidgetItem("Auto-merge with FFmpeg" if res.ffmpeg_available else "Direct stream"))
        if opts:
            self.res_table.selectRow(0)

        # Restrict audio formats if FFmpeg is missing
        if not res.ffmpeg_available:
            self.audio_fmt_combo.clear()
            self.audio_fmt_combo.addItems(["M4A"])

        self._update_audio_controls()
        self.start_btn.setEnabled(True)
        self.later_btn.setEnabled(True)

    def _update_audio_controls(self) -> None:
        fmt = self.audio_fmt_combo.currentText()
        self.bitrate_combo.setEnabled(fmt == "MP3")
        if not self._probe:
            return
        br = self.bitrate_combo.currentText()
        for a in self._probe.audio_options:
            if a.format_name == fmt and (fmt != "MP3" or a.bitrate == br):
                self.audio_est_lbl.setText(format_bytes(a.estimated_bytes))
                return
        self.audio_est_lbl.setText(format_bytes(self._probe.filesize_approx))

    def _finish(self, start_now: bool) -> None:
        if not self.title_edit.text().strip():
            QMessageBox.warning(self, "Missing Title", "Please enter a file name.")
            return
        self.start_immediately = start_now
        self.accept()

    def get_result(self) -> dict[str, Any]:
        stem = self.title_edit.text().strip() or (self._probe.title if self._probe else "video")
        is_audio = self.tabs.currentIndex() == 1

        if is_audio:
            aud_fmt = self.audio_fmt_combo.currentText() or "M4A"
            ext_map = {"MP3": ".mp3", "M4A": ".m4a", "WebM": ".webm", "WAV": ".wav"}
            ext = ext_map.get(aud_fmt, ".m4a")
            return {
                "url": self.url,
                "filename": f"{stem}{ext}",
                "save_dir": self.aud_dir_edit.text().strip(),
                "category": "Audio",
                "kind": "media",
                "quality": "Audio Only",
                "audio_format": aud_fmt,
                "audio_bitrate": self.bitrate_combo.currentText(),
                "queue_name": self.queue_combo.currentText(),
                "source_browser": self.source_browser,
                "start_now": self.start_immediately,
            }

        row = self.res_table.currentRow()
        sel_opt = self.res_table.item(row, 0).data(Qt.ItemDataRole.UserRole) if row >= 0 else None
        container = self.container_combo.currentText() or "MP4"
        ext = ".mkv" if container == "MKV" else ".mp4"
        return {
            "url": self.url,
            "filename": f"{stem}{ext}",
            "save_dir": self.vid_dir_edit.text().strip(),
            "category": "Video",
            "kind": "media",
            "quality": sel_opt.label if sel_opt else "Best Available",
            "media_format_id": sel_opt.format_selector if sel_opt else "",
            "video_container": container,
            "total_bytes": sel_opt.estimated_bytes if sel_opt else 0,
            "queue_name": self.queue_combo.currentText(),
            "source_browser": self.source_browser,
            "start_now": self.start_immediately,
        }


# =============================================================================
# 3. IDM Independent Minimizable Real-Time Progress Window (Own Taskbar Tab)
# =============================================================================
class ProgressPopupDialog(QDialog):
    """Independent top-level IDM-style real-time download window with its own taskbar tab."""

    def __init__(
        self,
        manager: DownloadManager,
        download_id: int,
        dark_mode: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        # Always parent=None + Qt.Window so Windows gives it its own distinct taskbar tab & minimize button!
        super().__init__(
            None,
            Qt.WindowType.Window
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowSystemMenuHint
            | Qt.WindowType.WindowMinimizeButtonHint
            | Qt.WindowType.WindowCloseButtonHint,
        )
        self.manager = manager
        self.download_id = download_id
        self.setMinimumSize(650, 470)
        ico = get_asset_path("azhar.ico")
        if ico:
            self.setWindowIcon(QIcon(str(ico)))

        self._build_ui(dark_mode)
        self.refresh_from_record()

        # Live 250ms UI refresh timer so stats & progress bar stay continuously dynamic
        self._live_timer = QTimer(self)
        self._live_timer.setInterval(250)
        self._live_timer.timeout.connect(self.refresh_from_record)
        self._live_timer.start()

    def closeEvent(self, event) -> None:
        if hasattr(self, "_live_timer"):
            self._live_timer.stop()
        super().closeEvent(event)

    def _build_ui(self, dark_mode: bool) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(10)
        root.setContentsMargins(14, 12, 14, 12)

        self.tabs = QTabWidget()

        status_tab = QWidget()
        s_lay = QVBoxLayout(status_tab)
        s_lay.setSpacing(8)

        info_form = QFormLayout()
        info_form.setSpacing(5)
        self.url_lbl = QLabel("-")
        self.status_lbl = QLabel("-")
        self.size_lbl = QLabel("-")
        self.downloaded_lbl = QLabel("-")
        self.speed_lbl = QLabel("-")
        self.eta_lbl = QLabel("-")
        self.resume_lbl = QLabel("-")

        info_form.addRow("URL:", self.url_lbl)
        info_form.addRow("Status:", self.status_lbl)
        info_form.addRow("File size:", self.size_lbl)
        info_form.addRow("Downloaded:", self.downloaded_lbl)
        info_form.addRow("Transfer rate:", self.speed_lbl)
        info_form.addRow("Time left:", self.eta_lbl)
        info_form.addRow("Resume capability:", self.resume_lbl)
        s_lay.addLayout(info_form)

        self.overall_bar = QProgressBar()
        self.overall_bar.setRange(0, 1000)
        self.overall_bar.setTextVisible(True)
        self.overall_bar.setFixedHeight(22)
        s_lay.addWidget(self.overall_bar)

        seg_hdr = QLabel("Parallel Connections Progress:")
        seg_hdr.setObjectName("MutedLabel")
        s_lay.addWidget(seg_hdr)

        self.seg_bar = SegmentedProgressWidget()
        self.seg_bar.set_dark_mode(dark_mode)
        s_lay.addWidget(self.seg_bar)

        self.conn_table = QTableWidget(0, 4)
        self.conn_table.setHorizontalHeaderLabels(["Conn #", "Downloaded", "Speed", "Status"])
        self.conn_table.verticalHeader().setVisible(False)
        self.conn_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.conn_table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        hdr = self.conn_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        s_lay.addWidget(self.conn_table, 1)
        self.tabs.addTab(status_tab, "Download Status")

        # Speed Limiter Tab
        lim_tab = QWidget()
        l_lay = QVBoxLayout(lim_tab)
        l_lay.setSpacing(12)
        self.limit_chk = QCheckBox("Use speed limiter for this download")
        l_row = QHBoxLayout()
        l_row.addWidget(QLabel("Maximum download speed (KB/s):"))
        self.limit_spin = QSpinBox()
        self.limit_spin.setRange(10, 500_000)
        self.limit_spin.setValue(512)
        self.limit_spin.setSingleStep(128)
        apply_lim_btn = QPushButton("Apply Limit")
        apply_lim_btn.setObjectName("PrimaryBtn")
        apply_lim_btn.clicked.connect(self._apply_speed_limit)
        l_row.addWidget(self.limit_spin)
        l_row.addWidget(apply_lim_btn)
        l_row.addStretch(1)
        l_lay.addWidget(self.limit_chk)
        l_lay.addLayout(l_row)
        l_lay.addStretch(1)
        self.tabs.addTab(lim_tab, "Speed Limiter")

        # Options on Completion Tab
        opt_tab = QWidget()
        o_lay = QVBoxLayout(opt_tab)
        o_lay.setSpacing(10)
        o_lay.addWidget(QLabel("When this download completes:"))
        self.complete_action_combo = QComboBox()
        self.complete_action_combo.addItems(["None", "Open File", "Open Folder"])
        self.complete_action_combo.currentTextChanged.connect(self._on_complete_action_changed)
        o_lay.addWidget(self.complete_action_combo)
        o_lay.addStretch(1)
        self.tabs.addTab(opt_tab, "Options on Completion")

        root.addWidget(self.tabs, 1)

        btns = QHBoxLayout()
        self.pause_resume_btn = QPushButton("‖ Pause")
        self.pause_resume_btn.setObjectName("WarningBtn")
        self.pause_resume_btn.clicked.connect(self._toggle_pause_resume)

        self.cancel_btn = QPushButton("✕ Cancel")
        self.cancel_btn.setObjectName("DangerBtn")
        self.cancel_btn.clicked.connect(self._cancel_download)

        self.open_file_btn = QPushButton("Open File")
        self.open_file_btn.setObjectName("PrimaryBtn")
        self.open_file_btn.clicked.connect(self._open_completed_file)
        self.open_file_btn.setVisible(False)

        self.open_folder_btn = QPushButton("Open Folder")
        self.open_folder_btn.clicked.connect(self._open_completed_folder)
        self.open_folder_btn.setVisible(False)

        self.min_btn = QPushButton("— Minimize")
        self.min_btn.clicked.connect(self.showMinimized)

        self.close_done_btn = QPushButton("Close")
        self.close_done_btn.clicked.connect(self.close)
        self.close_done_btn.setVisible(False)

        btns.addWidget(self.pause_resume_btn)
        btns.addWidget(self.cancel_btn)
        btns.addWidget(self.open_file_btn)
        btns.addWidget(self.open_folder_btn)
        btns.addStretch(1)
        btns.addWidget(self.min_btn)
        btns.addWidget(self.close_done_btn)
        root.addLayout(btns)

    def _open_completed_file(self) -> None:
        rec = self.manager.get_record(self.download_id)
        if rec:
            open_file(rec.full_path)

    def _open_completed_folder(self) -> None:
        rec = self.manager.get_record(self.download_id)
        if rec:
            reveal_file(rec.full_path)

    def _apply_speed_limit(self) -> None:
        kbps = self.limit_spin.value() if self.limit_chk.isChecked() else 0
        self.manager.set_download_speed_limit(self.download_id, kbps)

    def _on_complete_action_changed(self, text: str) -> None:
        rec = self.manager.get_record(self.download_id)
        if rec:
            rec.on_complete = text
            self.manager.store.update(rec)

    def _toggle_pause_resume(self) -> None:
        rec = self.manager.get_record(self.download_id)
        if not rec:
            return
        if rec.status in ("Downloading", "Merging", "Queued"):
            self.manager.pause_download(self.download_id)
        else:
            self.manager.start_download(self.download_id, force=True)

    def _cancel_download(self) -> None:
        self.manager.pause_download(self.download_id)
        self.close()

    def refresh_from_record(self) -> None:
        rec = self.manager.get_record(self.download_id)
        if not rec:
            return

        is_done = rec.status == "Completed"
        if is_done:
            self.setWindowTitle(f"Completed — {rec.filename}")
        else:
            self.setWindowTitle(f"{rec.percent:.1f}% — {rec.filename}")

        short_url = rec.url if len(rec.url) <= 78 else rec.url[:75] + "..."
        self.url_lbl.setText(short_url)
        self.status_lbl.setText(rec.status if not rec.error_msg else f"Error: {rec.error_msg}")
        self.size_lbl.setText(format_bytes(rec.total_bytes) if rec.total_bytes > 0 else "Detecting...")
        self.downloaded_lbl.setText(f"{format_bytes(rec.downloaded_bytes)} ({rec.percent:.2f}%)")
        self.speed_lbl.setText(format_speed(rec.speed_bps) if rec.speed_bps > 0 else ("0 B/s" if not is_done else "Done"))
        self.eta_lbl.setText("Done" if is_done else format_eta(rec.eta_seconds))
        self.resume_lbl.setText("Yes" if rec.resumable else "No")

        if rec.status == "Downloading" and rec.total_bytes <= 0 and rec.percent <= 0.0:
            self.overall_bar.setRange(0, 0)
            self.overall_bar.setFormat("Connecting...")
        else:
            if self.overall_bar.maximum() == 0:
                self.overall_bar.setRange(0, 1000)
            self.overall_bar.setValue(int(min(100.0, max(0.0, rec.percent)) * 10))
            self.overall_bar.setFormat(f"{rec.percent:.1f}%")

        self.seg_bar.set_data(rec.total_bytes, rec.segments_live, rec.percent)

        segs = rec.segments_live
        self.conn_table.setRowCount(len(segs))
        for idx, s in enumerate(segs):
            dl = max(0, int(s.get("current", 0)) - int(s.get("start", 0)))
            seg_tot = max(1, (int(s.get("end", 0)) - int(s.get("start", 0))) + 1)
            dl_txt = f"{format_bytes(dl)} / {format_bytes(seg_tot)}" if seg_tot > 1 else format_bytes(dl)
            self.conn_table.setItem(idx, 0, QTableWidgetItem(f"#{s.get('id', idx + 1)}"))
            self.conn_table.setItem(idx, 1, QTableWidgetItem(dl_txt))
            self.conn_table.setItem(idx, 2, QTableWidgetItem(format_speed(float(s.get("speed_bps", 0)))))
            self.conn_table.setItem(idx, 3, QTableWidgetItem(str(s.get("status", ""))))

        self.pause_resume_btn.setVisible(not is_done)
        self.cancel_btn.setVisible(not is_done)
        self.open_file_btn.setVisible(is_done)
        self.open_folder_btn.setVisible(is_done)
        self.close_done_btn.setVisible(is_done)

        if not is_done:
            if rec.status in ("Downloading", "Merging", "Queued"):
                self.pause_resume_btn.setText("‖ Pause")
                self.pause_resume_btn.setObjectName("WarningBtn")
            else:
                self.pause_resume_btn.setText("▶ Resume")
                self.pause_resume_btn.setObjectName("SuccessBtn")
            self.pause_resume_btn.style().unpolish(self.pause_resume_btn)
            self.pause_resume_btn.style().polish(self.pause_resume_btn)

        if rec.speed_limit_kbps > 0 and not self.limit_chk.isChecked():
            self.limit_chk.setChecked(True)
            self.limit_spin.setValue(rec.speed_limit_kbps)
        self.complete_action_combo.setCurrentText(rec.on_complete or "None")

        if is_done and hasattr(self, "_live_timer") and self._live_timer.isActive():
            self._live_timer.stop()


# =============================================================================
# 4. Download Properties & Expired-URL Refresh Dialog
# =============================================================================
class DownloadPropertiesDialog(QDialog):
    def __init__(self, manager: DownloadManager, rec: DownloadRecord, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.manager = manager
        self.rec = rec
        self.setWindowTitle(f"Properties — {rec.filename}")
        self.setMinimumWidth(580)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        lay.setContentsMargins(18, 16, 18, 16)

        form = QFormLayout()
        form.setSpacing(8)
        self.url_edit = QLineEdit(rec.url)
        form.addRow("Download URL (editable to refresh expired link):", self.url_edit)
        form.addRow("File Name:", QLabel(rec.filename))
        path_lbl = QLabel(str(rec.full_path))
        path_lbl.setWordWrap(True)
        form.addRow("Destination:", path_lbl)
        form.addRow("Category:", QLabel(rec.category))
        form.addRow("Status:", QLabel(rec.status))
        form.addRow("Size:", QLabel(f"{format_bytes(rec.downloaded_bytes)} / {format_bytes(rec.total_bytes)}"))
        form.addRow("Resume Capability:", QLabel("Yes" if rec.resumable else "No"))
        form.addRow("File Type (MIME):", QLabel(rec.content_type or "-"))
        form.addRow("ETag / Validator:", QLabel(rec.etag or rec.last_modified or "-"))
        form.addRow("Source Browser:", QLabel(rec.source_browser.capitalize() if rec.source_browser else "Direct"))
        form.addRow("Queue:", QLabel(rec.queue_name))
        form.addRow("Created:", QLabel(rec.created_at or "-"))
        form.addRow("Completed:", QLabel(rec.completed_at or "-"))
        if rec.error_msg:
            err_lbl = QLabel(rec.error_msg)
            err_lbl.setWordWrap(True)
            err_lbl.setStyleSheet("color: #EF4444;")
            form.addRow("Last Error:", err_lbl)
        lay.addLayout(form)

        btns = QHBoxLayout()
        open_dir = QPushButton("Open Folder")
        open_dir.clicked.connect(lambda: reveal_file(rec.full_path))
        btns.addWidget(open_dir)
        btns.addStretch(1)
        save_btn = QPushButton("Save URL Changes")
        save_btn.setObjectName("PrimaryBtn")
        save_btn.clicked.connect(self._save_url)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        btns.addWidget(save_btn)
        btns.addWidget(close_btn)
        lay.addLayout(btns)

    def _save_url(self) -> None:
        new_url = self.url_edit.text().strip()
        if not is_valid_url(new_url):
            QMessageBox.warning(self, "Invalid URL", "Please enter a valid HTTP or HTTPS URL.")
            return
        self.rec.url = new_url
        self.rec.final_url = new_url
        self.rec.error_msg = ""
        self.manager.store.update(self.rec)
        self.accept()


# =============================================================================
# 5. IDM Download Complete Dialog
# =============================================================================
class DownloadCompleteDialog(QDialog):
    def __init__(self, rec: DownloadRecord, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.rec = rec
        self.setWindowTitle("Download Complete — Azhar Download Manager")
        self.setMinimumWidth(520)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        lay.setContentsMargins(18, 16, 18, 16)

        hdr = QLabel("✓  Download completed successfully!")
        hdr.setStyleSheet("color: #22C55E; font-size: 15px; font-weight: 700;")
        lay.addWidget(hdr)

        form = QFormLayout()
        fn_lbl = QLabel(rec.filename)
        fn_lbl.setWordWrap(True)
        path_lbl = QLabel(str(rec.full_path))
        path_lbl.setWordWrap(True)
        form.addRow("File:", fn_lbl)
        form.addRow("Size:", QLabel(format_bytes(rec.total_bytes)))
        form.addRow("Saved as:", path_lbl)
        lay.addLayout(form)

        btns = QHBoxLayout()
        open_btn = QPushButton("▶ Open")
        open_btn.setObjectName("SuccessBtn")
        open_btn.clicked.connect(lambda: (open_file(rec.full_path), self.accept()))

        folder_btn = QPushButton("Open Folder")
        folder_btn.setObjectName("PrimaryBtn")
        folder_btn.clicked.connect(lambda: (reveal_file(rec.full_path), self.accept()))

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)

        btns.addWidget(open_btn)
        btns.addWidget(folder_btn)
        btns.addStretch(1)
        btns.addWidget(close_btn)
        lay.addLayout(btns)


# =============================================================================
# 6. IDM Batch / Wildcard / TXT Import Download Dialog
# =============================================================================
class BatchDownloadDialog(QDialog):
    def __init__(
        self,
        settings: AppSettings,
        parent: QWidget | None = None,
        initial_urls: list[str] | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.start_immediately = True
        self.setWindowTitle("Add Batch Download — Azhar Download Manager")
        self.setMinimumSize(660, 490)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        lay.setContentsMargins(16, 14, 16, 14)

        top_row = QHBoxLayout()
        tip = QLabel("Paste URLs (one per line), use wildcards like part[01-10].zip, or import a .txt file:")
        tip.setObjectName("MutedLabel")
        import_btn = QPushButton("Import from .TXT...")
        import_btn.clicked.connect(self._import_txt)
        top_row.addWidget(tip, 1)
        top_row.addWidget(import_btn)
        lay.addLayout(top_row)

        self.input_edit = QPlainTextEdit()
        self.input_edit.setPlaceholderText("https://example.com/file[01-05].zip\nhttps://youtu.be/...")
        self.input_edit.textChanged.connect(self._refresh_preview)
        lay.addWidget(self.input_edit, 1)

        self.preview_lbl = QLabel("0 valid URLs detected")
        lay.addWidget(self.preview_lbl)

        form = QFormLayout()
        row1 = QHBoxLayout()
        self.cat_combo = QComboBox()
        self.cat_combo.addItems(["Auto-detect"] + CATEGORIES)
        self.queue_combo = QComboBox()
        self.queue_combo.addItems(["Main Queue", "Secondary Queue"])
        self.quality_combo = QComboBox()
        self.quality_combo.addItems(list(MEDIA_QUALITY_PRESETS.keys()))
        self.quality_combo.setCurrentText(settings.default_media_quality)
        row1.addWidget(QLabel("Category:"))
        row1.addWidget(self.cat_combo)
        row1.addWidget(QLabel("Queue:"))
        row1.addWidget(self.queue_combo)
        row1.addWidget(QLabel("Video Quality:"))
        row1.addWidget(self.quality_combo)
        form.addRow(row1)

        dest_row = QHBoxLayout()
        self.dest_edit = QLineEdit()
        self.dest_edit.setPlaceholderText("Leave empty to auto-route by category folder...")
        browse_btn = QPushButton("Browse...")
        browse_btn.clicked.connect(self._browse_dest)
        dest_row.addWidget(self.dest_edit, 1)
        dest_row.addWidget(browse_btn)
        form.addRow("Bulk Destination:", dest_row)
        lay.addLayout(form)

        btns = QHBoxLayout()
        btns.addStretch(1)
        later_btn = QPushButton("Add to Queue")
        later_btn.clicked.connect(lambda: self._submit(False))
        start_btn = QPushButton("↓ Add & Start All")
        start_btn.setObjectName("PrimaryBtn")
        start_btn.clicked.connect(lambda: self._submit(True))
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btns.addWidget(later_btn)
        btns.addWidget(start_btn)
        btns.addWidget(cancel_btn)
        lay.addLayout(btns)

        if initial_urls:
            self.input_edit.setPlainText("\n".join(u for u in initial_urls if u))
            self._refresh_preview()

    def _import_txt(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import URLs from TXT File", "", "Text Files (*.txt);;All Files (*)")
        if path:
            try:
                content = Path(path).read_text(encoding="utf-8", errors="ignore")
                existing = self.input_edit.toPlainText().strip()
                combined = f"{existing}\n{content}".strip() if existing else content
                self.input_edit.setPlainText(combined)
            except Exception as exc:
                QMessageBox.warning(self, "Import Failed", str(exc))

    def _browse_dest(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Select Bulk Destination Folder", self.settings.base_download_dir)
        if chosen:
            self.dest_edit.setText(chosen)

    def _refresh_preview(self) -> None:
        urls = expand_batch_urls(self.input_edit.toPlainText())
        self.preview_lbl.setText(f"{len(urls)} valid URL(s) ready to download")

    def _submit(self, start_now: bool) -> None:
        urls = expand_batch_urls(self.input_edit.toPlainText())
        if not urls:
            QMessageBox.warning(self, "No URLs", "Please paste or import at least one valid HTTP/HTTPS URL.")
            return
        self.start_immediately = start_now
        self.accept()

    def get_batch(self) -> dict[str, Any]:
        cat = self.cat_combo.currentText()
        return {
            "urls": expand_batch_urls(self.input_edit.toPlainText()),
            "category": "" if cat == "Auto-detect" else cat,
            "save_dir": self.dest_edit.text().strip(),
            "queue_name": self.queue_combo.currentText(),
            "quality": self.quality_combo.currentText(),
            "start_now": self.start_immediately,
        }


# =============================================================================
# 7. IDM Scheduler & Queues Dialog
# =============================================================================
class SchedulerDialog(QDialog):
    def __init__(self, settings: AppSettings, manager: DownloadManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.manager = manager
        self.setWindowTitle("Scheduler & Queues — Azhar Download Manager")
        self.setMinimumWidth(490)

        sched = settings.scheduler
        lay = QVBoxLayout(self)
        lay.setSpacing(12)
        lay.setContentsMargins(18, 16, 18, 16)

        q_row = QHBoxLayout()
        q_row.addWidget(QLabel("Target Queue:"))
        self.queue_combo = QComboBox()
        self.queue_combo.addItems(["Main Queue", "Secondary Queue"])
        self.queue_combo.setCurrentText(sched.get("queue_name", "Main Queue"))
        q_row.addWidget(self.queue_combo, 1)
        lay.addLayout(q_row)

        sched_grp = QGroupBox("Schedule Timing & Queue Concurrency")
        sg_lay = QFormLayout(sched_grp)
        self.enable_chk = QCheckBox("Enable automatic schedule")
        self.enable_chk.setChecked(bool(sched.get("enabled", False)))
        sg_lay.addRow(self.enable_chk)

        self.start_time = QTimeEdit()
        self.start_time.setDisplayFormat("HH:mm")
        self.start_time.setTime(QTime.fromString(sched.get("start_time", "02:00"), "HH:mm"))
        sg_lay.addRow("Start queue at:", self.start_time)

        self.stop_chk = QCheckBox("Stop downloads at:")
        self.stop_chk.setChecked(bool(sched.get("stop_enabled", False)))
        self.stop_time = QTimeEdit()
        self.stop_time.setDisplayFormat("HH:mm")
        self.stop_time.setTime(QTime.fromString(sched.get("stop_time", "06:00"), "HH:mm"))
        sg_lay.addRow(self.stop_chk, self.stop_time)

        self.max_sim_spin = QSpinBox()
        self.max_sim_spin.setRange(1, 10)
        self.max_sim_spin.setValue(settings.max_concurrent)
        sg_lay.addRow("Max simultaneous downloads:", self.max_sim_spin)

        self.action_combo = QComboBox()
        self.action_combo.addItems(["None", "Exit App", "Sleep PC", "Shutdown PC"])
        self.action_combo.setCurrentText(sched.get("on_complete_action", "None"))
        sg_lay.addRow("When all queue downloads finish:", self.action_combo)
        lay.addWidget(sched_grp)

        ctrl_row = QHBoxLayout()
        start_q_btn = QPushButton("▶ Start Queue Now")
        start_q_btn.setObjectName("SuccessBtn")
        start_q_btn.clicked.connect(lambda: self.manager.start_queue(self.queue_combo.currentText()))

        stop_q_btn = QPushButton("■ Stop All Active")
        stop_q_btn.setObjectName("DangerBtn")
        stop_q_btn.clicked.connect(self.manager.pause_all)
        ctrl_row.addWidget(start_q_btn)
        ctrl_row.addWidget(stop_q_btn)
        lay.addLayout(ctrl_row)

        btns = QHBoxLayout()
        btns.addStretch(1)
        save_btn = QPushButton("Save Schedule")
        save_btn.setObjectName("PrimaryBtn")
        save_btn.clicked.connect(self._save)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.reject)
        btns.addWidget(save_btn)
        btns.addWidget(close_btn)
        lay.addLayout(btns)

    def _save(self) -> None:
        self.settings.max_concurrent = self.max_sim_spin.value()
        self.settings.scheduler = {
            "enabled": self.enable_chk.isChecked(),
            "start_time": self.start_time.time().toString("HH:mm"),
            "stop_enabled": self.stop_chk.isChecked(),
            "stop_time": self.stop_time.time().toString("HH:mm"),
            "queue_name": self.queue_combo.currentText(),
            "on_complete_action": self.action_combo.currentText(),
        }
        self.settings.save()
        self.manager.apply_settings()
        self.accept()


# =============================================================================
# 8. IDM Options / Settings Dialog (with Dedicated Browser Integration Panel)
# =============================================================================
class SettingsDialog(QDialog):
    _engine_update_done = Signal(bool, str)

    def __init__(
        self,
        settings: AppSettings,
        manager: DownloadManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.manager = manager
        self.setWindowTitle(f"Options — {APP_NAME}")
        self.setMinimumSize(700, 540)
        self._cat_edits: dict[str, QLineEdit] = {}
        self._intercept_chks: dict[str, QCheckBox] = {}
        self._engine_update_done.connect(self._on_engine_updated)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        tabs = QTabWidget()

        # ---- Tab 1: General ---- #
        gen = QWidget()
        g_lay = QVBoxLayout(gen)
        g_lay.setSpacing(9)
        self.clip_chk = QCheckBox("Monitor clipboard automatically for copied download & video links")
        self.clip_chk.setChecked(self.settings.clipboard_monitor)
        self.tray_chk = QCheckBox("Minimize to Windows System Tray when closing window")
        self.tray_chk.setChecked(self.settings.minimize_to_tray)
        self.popup_chk = QCheckBox("Show IDM live download progress window automatically")
        self.popup_chk.setChecked(self.settings.show_progress_popup)
        self.complete_chk = QCheckBox("Show Download Complete dialog when finished")
        self.complete_chk.setChecked(self.settings.show_complete_dialog)
        self.notify_start_chk = QCheckBox("Show tray notification when a download starts")
        self.notify_start_chk.setChecked(self.settings.notify_on_start)
        self.auto_start_chk = QCheckBox("Start intercepted browser downloads immediately (skip confirmation dialog)")
        self.auto_start_chk.setChecked(self.settings.auto_start_intercepted)
        self.drop_chk = QCheckBox("Show floating Drag-and-Drop target widget")
        self.drop_chk.setChecked(self.settings.show_drop_target)

        theme_row = QHBoxLayout()
        theme_row.addWidget(QLabel("Appearance Theme:"))
        self.theme_combo = QComboBox()
        self.theme_combo.addItems(["dark", "light"])
        self.theme_combo.setCurrentText(self.settings.theme)
        theme_row.addWidget(self.theme_combo)
        theme_row.addStretch(1)

        for w in (
            self.clip_chk, self.tray_chk, self.popup_chk,
            self.complete_chk, self.notify_start_chk, self.auto_start_chk, self.drop_chk,
        ):
            g_lay.addWidget(w)
        g_lay.addLayout(theme_row)
        g_lay.addStretch(1)
        tabs.addTab(gen, "General")

        # ---- Tab 2: Browser Integration (Dedicated Section) ---- #
        br_tab = QWidget()
        b_lay = QVBoxLayout(br_tab)
        b_lay.setSpacing(10)

        self.br_table = QTableWidget(5, 4)
        self.br_table.setHorizontalHeaderLabels(["Browser", "Installed", "Integration Status", "Native Host"])
        self.br_table.verticalHeader().setVisible(False)
        self.br_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.br_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.br_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.br_table.setFixedHeight(175)
        bh = self.br_table.horizontalHeader()
        bh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        bh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        bh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        bh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        b_lay.addWidget(self.br_table)

        # Browser integration action buttons
        br_btns1 = QHBoxLayout()
        btn_enable = QPushButton("Enable & Register Native Hosts")
        btn_enable.setObjectName("PrimaryBtn")
        btn_enable.clicked.connect(self._enable_browser_integration)

        btn_disable = QPushButton("Disable Integration")
        btn_disable.clicked.connect(self._disable_browser_integration)

        btn_test = QPushButton("Test Connection")
        btn_test.clicked.connect(self._test_browser_connection)

        btn_reconn = QPushButton("↻ Reconnect / Refresh")
        btn_reconn.clicked.connect(self._refresh_browser_table)

        btn_pdf = QPushButton("Open PDF Guide")
        btn_pdf.clicked.connect(self._open_pdf_guide)

        for b in (btn_enable, btn_disable, btn_test, btn_reconn, btn_pdf):
            br_btns1.addWidget(b)
        b_lay.addLayout(br_btns1)

        br_btns2 = QHBoxLayout()
        btn_copy_ext = QPushButton("Copy Extension Path")
        btn_copy_ext.clicked.connect(self._copy_ext_path)

        btn_open_ext_ch = QPushButton("Open Chrome/Edge/Brave Extension Folder")
        btn_open_ext_ch.clicked.connect(lambda: self._open_ext_folder("chrome"))

        btn_open_ext_ff = QPushButton("Open Firefox Extension Folder")
        btn_open_ext_ff.clicked.connect(lambda: self._open_ext_folder("firefox"))

        btn_open_page = QPushButton("Open Selected Browser Extensions Page")
        btn_open_page.setObjectName("SuccessBtn")
        btn_open_page.clicked.connect(self._open_selected_browser_page)

        for b in (btn_copy_ext, btn_open_ext_ch, btn_open_ext_ff, btn_open_page):
            br_btns2.addWidget(b)
        b_lay.addLayout(br_btns2)

        br_btns3 = QHBoxLayout()
        btn_open_zips = QPushButton("Open Extension ZIP Packs Folder")
        btn_open_zips.clicked.connect(self._open_ext_packages_folder)

        btn_open_store = QPushButton("Install from Official Browser Store (Online)")
        btn_open_store.clicked.connect(self._open_selected_store_page)

        br_btns3.addWidget(btn_open_zips)
        br_btns3.addWidget(btn_open_store)
        b_lay.addLayout(br_btns3)

        guide_row = QHBoxLayout()
        guide_lbl = QLabel(f"Extension Integration Guide folder:  {self.settings.get_extension_guide_dir()}")
        guide_lbl.setObjectName("MutedLabel")
        guide_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        btn_open_guide_dir = QPushButton("Open Guide Folder")
        btn_open_guide_dir.clicked.connect(self._open_guide_folder)
        guide_row.addWidget(guide_lbl, 1)
        guide_row.addWidget(btn_open_guide_dir)
        b_lay.addLayout(guide_row)

        # Global & Per-Category Interception Controls
        ic_grp = QGroupBox("Automatic Browser Download Interception")
        ic_lay = QVBoxLayout(ic_grp)
        self.intercept_global_chk = QCheckBox("Enable automatic browser download interception globally")
        self.intercept_global_chk.setChecked(self.settings.browser_interception_enabled)
        ic_lay.addWidget(self.intercept_global_chk)

        cat_grid = QGridLayout()
        for idx, cat in enumerate(CATEGORIES):
            chk = QCheckBox(cat)
            chk.setChecked(bool(self.settings.intercept_categories.get(cat, True)))
            self._intercept_chks[cat] = chk
            cat_grid.addWidget(chk, idx // 4, idx % 4)
        ic_lay.addLayout(cat_grid)
        b_lay.addWidget(ic_grp)

        # Media Engine Updater
        eng_grp = QGroupBox("YouTube & Streaming Media Engine (yt-dlp + FFmpeg)")
        ng_lay = QHBoxLayout(eng_grp)
        self.ver_lbl = QLabel(f"Installed yt-dlp version: {get_yt_dlp_version()}")
        self.upd_btn = QPushButton("↻ Check & Update Engine")
        self.upd_btn.clicked.connect(self._run_engine_update)
        ng_lay.addWidget(self.ver_lbl, 1)
        ng_lay.addWidget(self.upd_btn)
        b_lay.addWidget(eng_grp)

        self._refresh_browser_table()
        tabs.addTab(br_tab, "Browser Integration")

        # ---- Tab 3: Connection & Speed ---- #
        conn = QWidget()
        c_form = QFormLayout(conn)
        c_form.setSpacing(12)

        self.conn_spin = QSpinBox()
        self.conn_spin.setRange(1, 32)
        self.conn_spin.setValue(self.settings.max_connections)
        c_form.addRow("Max parallel connections per download (IDM segments):", self.conn_spin)

        self.concurrent_spin = QSpinBox()
        self.concurrent_spin.setRange(1, 10)
        self.concurrent_spin.setValue(self.settings.max_concurrent)
        c_form.addRow("Max simultaneous active downloads:", self.concurrent_spin)

        self.retry_spin = QSpinBox()
        self.retry_spin.setRange(0, 20)
        self.retry_spin.setValue(self.settings.auto_retry_count)
        c_form.addRow("Auto-retry attempts on network drop:", self.retry_spin)

        self.glob_lim_chk = QCheckBox("Enable global speed limiter")
        self.glob_lim_chk.setChecked(self.settings.speed_limiter_enabled)
        self.glob_lim_spin = QSpinBox()
        self.glob_lim_spin.setRange(0, 1_000_000)
        self.glob_lim_spin.setSingleStep(256)
        self.glob_lim_spin.setValue(self.settings.global_speed_limit_kbps)
        self.glob_lim_spin.setSuffix(" KB/s")
        c_form.addRow(self.glob_lim_chk, self.glob_lim_spin)

        self.def_qual_combo = QComboBox()
        self.def_qual_combo.addItems(list(MEDIA_QUALITY_PRESETS.keys()))
        self.def_qual_combo.setCurrentText(self.settings.default_media_quality)
        c_form.addRow("Default streaming video quality:", self.def_qual_combo)
        tabs.addTab(conn, "Connection & Speed")

        # ---- Tab 4: Save To (All 7 Categories + Incomplete/Temp info) ---- #
        save = QWidget()
        s_form = QFormLayout(save)
        s_form.setSpacing(8)
        for cat in CATEGORIES:
            row = QHBoxLayout()
            ed = QLineEdit(self.settings.category_dirs.get(cat, str(Path(self.settings.base_download_dir) / cat)))
            btn = QPushButton("Browse")
            btn.clicked.connect(lambda _=False, e=ed: self._pick_folder(e))
            row.addWidget(ed, 1)
            row.addWidget(btn)
            s_form.addRow(f"{cat}:", row)
            self._cat_edits[cat] = ed
        s_form.addRow("Incomplete Folder:", QLabel(str(self.settings.get_incomplete_dir())))
        s_form.addRow("Temporary Folder:", QLabel(str(self.settings.get_temporary_dir())))
        tabs.addTab(save, "Save To")

        root.addWidget(tabs, 1)

        btns = QHBoxLayout()
        btns.addStretch(1)
        ok_btn = QPushButton("Save Settings")
        ok_btn.setObjectName("PrimaryBtn")
        ok_btn.clicked.connect(self._save)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btns.addWidget(ok_btn)
        btns.addWidget(cancel_btn)
        root.addLayout(btns)

    def _refresh_browser_table(self) -> None:
        detected = detect_installed_browsers()
        connected = self.manager.get_connected_browsers() if self.manager else {}
        order = ["chrome", "edge", "firefox", "brave", "opera"]
        self.br_table.setRowCount(len(order))
        for row, key in enumerate(order):
            info = detected[key]
            is_conn = bool(connected.get(key, False))
            item0 = QTableWidgetItem(info["name"])
            item0.setData(Qt.ItemDataRole.UserRole, key)
            self.br_table.setItem(row, 0, item0)
            self.br_table.setItem(row, 1, QTableWidgetItem("Installed" if info["installed"] else "Not Detected"))
            self.br_table.setItem(row, 2, QTableWidgetItem("Connected" if is_conn else "Disconnected"))
            self.br_table.setItem(row, 3, QTableWidgetItem("Registered" if info["native_host_registered"] else "Not Registered"))
        self.br_table.selectRow(0)

    def _copy_ext_path(self) -> None:
        from PySide6.QtWidgets import QApplication
        row = self.br_table.currentRow()
        key = self.br_table.item(row, 0).data(Qt.ItemDataRole.UserRole) if row >= 0 else "chrome"
        d = get_extension_dir("firefox" if key == "firefox" else "chrome")
        if d:
            QApplication.clipboard().setText(str(d))
            QMessageBox.information(
                self,
                "Extension Path Copied",
                f"Copied to clipboard:\n{d}\n\n"
                "Now click 'Open Selected Browser Extensions Page', enable Developer Mode, "
                "click 'Load unpacked', and paste this path!",
            )

    def _enable_browser_integration(self) -> None:
        self.intercept_global_chk.setChecked(True)
        res = register_native_hosts(["chrome", "edge", "firefox", "brave"])
        self._refresh_browser_table()
        ok_list = [k.capitalize() for k, v in res.items() if v]
        QMessageBox.information(
            self,
            "Browser Integration Enabled",
            f"Native Messaging Host registered for: {', '.join(ok_list)}.\n\n"
            "Both Official Store AND Offline Load Unpacked installations are supported.\n"
            "Load the extension folder in Edge/Chrome/Brave/Opera or Firefox (about:debugging).",
        )

    def _disable_browser_integration(self) -> None:
        self.intercept_global_chk.setChecked(False)
        unregister_native_hosts(["chrome", "edge", "firefox", "brave"])
        self._refresh_browser_table()
        QMessageBox.information(
            self,
            "Browser Integration Disabled",
            "Automatic interception disabled and Native Messaging Host registry entries removed.",
        )

    def _test_browser_connection(self) -> None:
        ok, data = test_bridge_connection()
        self._refresh_browser_table()
        if ok:
            conn = data.get("connectedBrowsers") or {}
            active_browsers = [k.capitalize() for k, v in conn.items() if v]
            b_msg = ", ".join(active_browsers) if active_browsers else "None connected yet (open Chrome/Edge/Firefox with extension loaded)"
            QMessageBox.information(
                self,
                "Bridge Connection OK",
                f"Local Azhar DM Bridge is running on 127.0.0.1:45789.\nConnected browsers: {b_msg}",
            )
        else:
            QMessageBox.warning(self, "Bridge Error", f"Local bridge check failed: {data.get('error')}")

    def _open_pdf_guide(self) -> None:
        self.settings.ensure_workspace_dirs()
        pdf = self.settings.get_extension_guide_dir() / "AzharDM-Browser-Integration-Guide.pdf"
        if not pdf.is_file():
            pdf_fb = get_browser_guide_pdf()
            if pdf_fb:
                pdf = pdf_fb
        if pdf.is_file():
            open_file(pdf)
        else:
            QMessageBox.information(self, "PDF Guide", "Browser Integration Guide PDF was not found.")

    def _open_guide_folder(self) -> None:
        self.settings.ensure_workspace_dirs()
        open_folder(self.settings.get_extension_guide_dir())

    def _open_ext_folder(self, browser: str) -> None:
        d = get_extension_dir(browser)
        if d:
            open_folder(d)
        else:
            QMessageBox.warning(self, "Folder Missing", f"Extension folder for {browser} was not found.")

    def _open_ext_packages_folder(self) -> None:
        d = get_extension_packages_dir()
        if d:
            open_folder(d)
        else:
            QMessageBox.warning(self, "Folder Missing", "extension-packages folder was not found.")

    def _open_selected_store_page(self) -> None:
        row = self.br_table.currentRow()
        key = self.br_table.item(row, 0).data(Qt.ItemDataRole.UserRole) if row >= 0 else "edge"
        if get_official_store_url(key):
            open_official_store_page(key)
            return
        d = get_extension_packages_dir()
        pkg_hint = str(d) if d else "extension-packages\\"
        QMessageBox.information(
            self,
            "Official Store Extension",
            f"No published {key.capitalize()} Store URL is configured yet.\n\n"
            f"Store-ready ZIP packs are bundled in:\n{pkg_hint}\n\n"
            "You can also install immediately offline using 'Copy Extension Path' + 'Open Selected Browser Extensions Page' -> Load unpacked.",
        )

    def _open_selected_browser_page(self) -> None:
        row = self.br_table.currentRow()
        key = self.br_table.item(row, 0).data(Qt.ItemDataRole.UserRole) if row >= 0 else "chrome"
        if not open_browser_extensions_page(key):
            QMessageBox.information(
                self,
                "Browser Not Found",
                f"Could not launch {key.capitalize()} automatically. Open its extensions page manually.",
            )

    def _pick_folder(self, edit: QLineEdit) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Choose Folder", edit.text())
        if chosen:
            edit.setText(chosen)

    def _run_engine_update(self) -> None:
        self.upd_btn.setEnabled(False)
        self.upd_btn.setText("Checking...")

        def _w() -> None:
            ok, msg = update_yt_dlp()
            self._engine_update_done.emit(ok, msg)

        threading.Thread(target=_w, daemon=True).start()

    def _on_engine_updated(self, ok: bool, msg: str) -> None:
        self.upd_btn.setEnabled(True)
        self.upd_btn.setText("↻ Check & Update Engine")
        self.ver_lbl.setText(f"Installed yt-dlp version: {get_yt_dlp_version()}")
        if ok:
            QMessageBox.information(self, "Engine Update", msg)
        else:
            QMessageBox.warning(self, "Engine Update", msg)

    def _save(self) -> None:
        self.settings.clipboard_monitor = self.clip_chk.isChecked()
        self.settings.minimize_to_tray = self.tray_chk.isChecked()
        self.settings.show_progress_popup = self.popup_chk.isChecked()
        self.settings.show_complete_dialog = self.complete_chk.isChecked()
        self.settings.notify_on_start = self.notify_start_chk.isChecked()
        self.settings.auto_start_intercepted = self.auto_start_chk.isChecked()
        self.settings.show_drop_target = self.drop_chk.isChecked()
        self.settings.theme = self.theme_combo.currentText()
        self.settings.browser_interception_enabled = self.intercept_global_chk.isChecked()
        for cat, chk in self._intercept_chks.items():
            self.settings.intercept_categories[cat] = chk.isChecked()
        self.settings.max_connections = self.conn_spin.value()
        self.settings.max_concurrent = self.concurrent_spin.value()
        self.settings.auto_retry_count = self.retry_spin.value()
        self.settings.speed_limiter_enabled = self.glob_lim_chk.isChecked()
        self.settings.global_speed_limit_kbps = self.glob_lim_spin.value()
        self.settings.default_media_quality = self.def_qual_combo.currentText()
        for cat, ed in self._cat_edits.items():
            if ed.text().strip():
                self.settings.category_dirs[cat] = ed.text().strip()
        self.settings.save()
        self.accept()
