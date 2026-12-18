"""Main IDM-style application window for Azhar Download Manager."""

from __future__ import annotations

import ctypes
from pathlib import Path
import sys
import time
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSplitter,
    QSystemTrayIcon,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from adm.binaries import get_asset_path, get_browser_guide_pdf
from adm.config import APP_AUTHOR, APP_NAME, APP_VERSION, CATEGORIES, DARK_QSS, LIGHT_QSS, AppSettings
from adm.dialogs import (
    AddDownloadDialog,
    BatchDownloadDialog,
    DownloadCompleteDialog,
    DownloadPropertiesDialog,
    ProgressPopupDialog,
    SchedulerDialog,
    SettingsDialog,
    YouTubeMediaDialog,
)
from adm.manager import DownloadManager
from adm.storage import DownloadRecord, DownloadStore
from adm.utils import (
    detect_category,
    extract_urls_from_mime_data,
    format_bytes,
    format_eta,
    format_speed,
    guess_filename_from_url,
    is_media_site_url,
    is_valid_url,
    open_file,
    open_folder,
    reveal_file,
)
from adm.widgets import AzharBadgeWidget, DropTargetWidget, TableProgressDelegate

# Extensions automatically recognized by the clipboard monitor
_CLIPBOARD_FILE_EXTS = {
    ".zip", ".rar", ".7z", ".exe", ".msi", ".iso", ".pdf", ".mp4", ".mkv",
    ".mp3", ".m4a", ".tar", ".gz", ".apk", ".dmg", ".mov", ".avi", ".docx", ".xlsx",
}


class MainWindow(QMainWindow):
    """Full IDM-style main window with category sidebar, download table, tray icon & dialogs."""

    def __init__(self, settings: AppSettings, store: DownloadStore, bridge_port: int | None = None) -> None:
        super().__init__()
        self.settings = settings
        self.store = store
        from adm.config import BRIDGE_PORT
        self.manager = DownloadManager(settings, store, bridge_port=BRIDGE_PORT if bridge_port is None else bridge_port)

        self._active_filter_type = "all"     # "all"|"unfinished"|"finished"|"category"|"queue"
        self._active_filter_value = ""
        self._search_text = ""
        self._last_clipboard_url = ""
        self._progress_popups: dict[int, ProgressPopupDialog] = {}
        self._row_by_id: dict[int, int] = {}
        self._really_quitting = False
        self._banner_min_until = time.monotonic() + 30.0

        self.drop_target = DropTargetWidget(
            dark_mode=(self.settings.theme == "dark"),
            opacity=self.settings.drop_target_opacity,
        )
        self.drop_target.urls_dropped.connect(lambda urls: self._handle_dropped_urls(urls, from_drop_target=True))
        self.drop_target.paste_requested.connect(self._handle_drop_target_paste)
        self.drop_target.add_url_requested.connect(
            lambda: self._open_add_dialog(independent_if_hidden=True, bring_to_front=True)
        )
        self.drop_target.batch_requested.connect(
            lambda: self._open_batch_dialog(independent_if_hidden=True, bring_to_front=True)
        )
        self.drop_target.open_main_requested.connect(self._restore_from_tray)
        self.drop_target.pause_all_requested.connect(self.manager.pause_all)
        self.drop_target.closed_by_user.connect(self._on_drop_target_closed)
        self.drop_target.position_changed.connect(self._on_drop_target_moved)
        self.drop_target.opacity_changed.connect(self._on_drop_target_opacity_changed)
        self.drop_target.restore_position(self.settings.drop_target_x, self.settings.drop_target_y)

        self._setup_window()
        self._build_ui()
        self._setup_tray()
        self._connect_signals()
        self._apply_theme()
        self._rebuild_table()

        if self.settings.show_drop_target:
            self.drop_target.show()
            self.drop_target.raise_()

        # Lightweight 500ms footer speed refresh timer
        self._ui_timer = QTimer(self)
        self._ui_timer.setInterval(500)
        self._ui_timer.timeout.connect(self._update_footer_stats)
        self._ui_timer.start()

    # ---------------------- Window & Tray ---------------------- #
    def _setup_window(self) -> None:
        self.setWindowTitle(APP_NAME)
        self.resize(1180, 740)
        self.setMinimumSize(940, 620)
        self.setAcceptDrops(True)

        ico = get_asset_path("azhar.ico")
        if ico:
            self._app_icon = QIcon(str(ico))
            self.setWindowIcon(self._app_icon)
        else:
            self._app_icon = QIcon()

    def _setup_tray(self) -> None:
        self.tray = QSystemTrayIcon(self._app_icon, self)
        self.tray.setToolTip(APP_NAME)
        tray_menu = QMenu()

        act_show = QAction("Open Azhar Download Manager", self)
        act_show.triggered.connect(self._restore_from_tray)
        act_add = QAction("+ Add URL...", self)
        act_add.triggered.connect(lambda: (self._restore_from_tray(), self._open_add_dialog()))
        self.tray_drop_act = QAction("Show Drop Target", self)
        self.tray_drop_act.setCheckable(True)
        self.tray_drop_act.setChecked(self.settings.show_drop_target)
        self.tray_drop_act.triggered.connect(lambda checked: self._set_drop_target_visible(checked))
        act_pause = QAction("Pause All Downloads", self)
        act_pause.triggered.connect(self.manager.pause_all)
        act_quit = QAction("Exit", self)
        act_quit.triggered.connect(self._quit_app)

        tray_menu.addAction(act_show)
        tray_menu.addAction(act_add)
        tray_menu.addAction(self.tray_drop_act)
        tray_menu.addSeparator()
        tray_menu.addAction(act_pause)
        tray_menu.addSeparator()
        tray_menu.addAction(act_quit)

        self.tray.setContextMenu(tray_menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._restore_from_tray()

    def _bring_window_to_front(self, win: QWidget) -> None:
        if win.isMinimized():
            win.showNormal()
        else:
            win.show()
        win.setWindowState(
            (win.windowState() & ~Qt.WindowState.WindowMinimized) | Qt.WindowState.WindowActive
        )
        win.raise_()
        win.activateWindow()
        if sys.platform == "win32":
            try:
                hwnd = int(win.winId())
                user32 = ctypes.windll.user32
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                user32.SetForegroundWindow(hwnd)
            except Exception:
                pass

    def _restore_from_tray(self) -> None:
        self._bring_window_to_front(self)

    # ---------------------- UI Layout ---------------------- #
    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("CentralRoot")
        self.setCentralWidget(central)

        main_lay = QVBoxLayout(central)
        main_lay.setSpacing(0)
        main_lay.setContentsMargins(0, 0, 0, 0)

        # ---- 1. Top Brand Header ---- #
        top_bar = QFrame()
        top_bar.setObjectName("TopBar")
        top_bar.setFixedHeight(58)
        top_lay = QHBoxLayout(top_bar)
        top_lay.setContentsMargins(16, 8, 16, 8)
        top_lay.setSpacing(12)

        self.badge = AzharBadgeWidget()
        top_lay.addWidget(self.badge)

        title_col = QVBoxLayout()
        title_col.setSpacing(0)
        lbl_title = QLabel(APP_NAME)
        lbl_title.setObjectName("TitleLabel")
        lbl_sub = QLabel("Multi-Connection Accelerated Download Manager & Video Grabber")
        lbl_sub.setObjectName("MutedLabel")
        lbl_sub.setStyleSheet("font-size: 11px;")
        title_col.addWidget(lbl_title)
        title_col.addWidget(lbl_sub)
        top_lay.addLayout(title_col)
        top_lay.addStretch(1)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search downloads...")
        self.search_edit.setFixedWidth(220)
        self.search_edit.textChanged.connect(self._on_search_changed)
        top_lay.addWidget(self.search_edit)

        self.drop_btn = QPushButton("Drop Target")
        self.drop_btn.setObjectName("ToolbarBtn")
        self.drop_btn.setCheckable(True)
        self.drop_btn.setChecked(self.settings.show_drop_target)
        self.drop_btn.clicked.connect(self._toggle_drop_target)
        top_lay.addWidget(self.drop_btn)

        self.theme_btn = QPushButton("☀ Light" if self.settings.theme == "dark" else "☾ Dark")
        self.theme_btn.setObjectName("ToolbarBtn")
        self.theme_btn.clicked.connect(self._toggle_theme)
        top_lay.addWidget(self.theme_btn)

        main_lay.addWidget(top_bar)

        # ---- 2. IDM Action Toolbar ---- #
        tb = QFrame()
        tb.setObjectName("ToolbarFrame")
        tb.setFixedHeight(48)
        tb_lay = QHBoxLayout(tb)
        tb_lay.setContentsMargins(14, 6, 14, 6)
        tb_lay.setSpacing(6)

        btn_add = QPushButton("+ Add URL")
        btn_add.setObjectName("PrimaryBtn")
        btn_add.clicked.connect(lambda: self._open_add_dialog())

        btn_batch = QPushButton("Batch")
        btn_batch.setObjectName("ToolbarBtn")
        btn_batch.clicked.connect(lambda: self._open_batch_dialog())

        btn_resume = QPushButton("▶ Resume")
        btn_resume.setObjectName("ToolbarBtn")
        btn_resume.clicked.connect(self._resume_selected)

        btn_pause = QPushButton("‖ Pause")
        btn_pause.setObjectName("ToolbarBtn")
        btn_pause.clicked.connect(self._pause_selected)

        btn_stop_all = QPushButton("■ Stop All")
        btn_stop_all.setObjectName("ToolbarBtn")
        btn_stop_all.clicked.connect(self.manager.pause_all)

        btn_delete = QPushButton("✕ Delete")
        btn_delete.setObjectName("ToolbarBtn")
        btn_delete.clicked.connect(self._delete_selected)

        btn_sched = QPushButton("Scheduler")
        btn_sched.setObjectName("ToolbarBtn")
        btn_sched.clicked.connect(self._open_scheduler)

        self.limiter_btn = QPushButton("Speed Limiter")
        self.limiter_btn.setObjectName("ToolbarBtn")
        self.limiter_btn.setCheckable(True)
        self.limiter_btn.setChecked(self.settings.speed_limiter_enabled)
        self.limiter_btn.clicked.connect(self._toggle_speed_limiter)

        btn_options = QPushButton("Options")
        btn_options.setObjectName("ToolbarBtn")
        btn_options.clicked.connect(self._open_settings)

        for b in (
            btn_add, btn_batch, btn_resume, btn_pause,
            btn_stop_all, btn_delete, btn_sched, self.limiter_btn, btn_options,
        ):
            tb_lay.addWidget(b)
        tb_lay.addStretch(1)
        main_lay.addWidget(tb)

        # ---- 3. Splitter: Left Category Tree + Right Download Table ---- #
        splitter = QSplitter(Qt.Orientation.Horizontal)

        self.cat_tree = QTreeWidget()
        self.cat_tree.setHeaderHidden(True)
        self.cat_tree.setMinimumWidth(195)
        self.cat_tree.setMaximumWidth(270)
        self._populate_category_tree()
        splitter.addWidget(self.cat_tree)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels([
            "File Name", "Size", "Status", "Time Left", "Transfer Rate", "Category", "Added",
        ])
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._show_table_context_menu)
        self.table.cellDoubleClicked.connect(self._on_row_double_clicked)

        self._progress_delegate = TableProgressDelegate(self.table)
        self.table.setItemDelegateForColumn(2, self._progress_delegate)

        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(2, 165)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)

        splitter.addWidget(self.table)
        self.cat_tree.itemSelectionChanged.connect(self._on_category_selected)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([215, 965])
        main_lay.addWidget(splitter, 1)

        # ---- 3b. Bottom Guided Browser Extension Banner (auto-hides once browser connects!) ---- #
        self.ext_banner = QFrame()
        self.ext_banner.setStyleSheet(
            "QFrame { background-color: #172554; border-top: 1px solid #1E40AF; }"
            "QLabel { color: #DBEAFE; font-size: 12px; }"
        )
        eb_lay = QHBoxLayout(self.ext_banner)
        eb_lay.setContentsMargins(16, 7, 16, 7)
        eb_lay.setSpacing(8)
        eb_lbl = QLabel(
            "If browser connection is not connected yet, follow the simple PDF guide in "
            "Downloads\\Azhar Download Manager\\Extension Integration Guide or click Open PDF Guide."
        )
        eb_lbl.setWordWrap(True)
        eb_folder_btn = QPushButton("Open Guide Folder")
        eb_folder_btn.clicked.connect(self._open_browser_guide_folder)
        eb_pdf_btn = QPushButton("Open PDF Guide")
        eb_pdf_btn.clicked.connect(self._open_browser_guide_pdf)
        eb_setup_btn = QPushButton("Setup Browser Integration")
        eb_setup_btn.setObjectName("PrimaryBtn")
        eb_setup_btn.clicked.connect(lambda: self._open_settings(initial_tab=1))
        eb_close_btn = QPushButton("✕")
        eb_close_btn.setToolTip("Hide notice")
        eb_close_btn.setStyleSheet("padding: 2px 9px;")
        eb_close_btn.clicked.connect(self.ext_banner.hide)
        eb_lay.addWidget(eb_lbl, 1)
        eb_lay.addWidget(eb_folder_btn)
        eb_lay.addWidget(eb_pdf_btn)
        eb_lay.addWidget(eb_setup_btn)
        eb_lay.addWidget(eb_close_btn)
        main_lay.addWidget(self.ext_banner)

        # ---- 4. Bottom Status Footer ---- #
        footer = QFrame()
        footer.setObjectName("StatusFooter")
        footer.setFixedHeight(34)
        f_lay = QHBoxLayout(footer)
        f_lay.setContentsMargins(16, 4, 16, 4)

        self.footer_stats_lbl = QLabel("Ready")
        self.footer_stats_lbl.setObjectName("MutedLabel")
        self.footer_ver_lbl = QLabel(f"v{APP_VERSION}  •  Built by {APP_AUTHOR}")
        self.footer_ver_lbl.setObjectName("MutedLabel")

        f_lay.addWidget(self.footer_stats_lbl, 1)
        f_lay.addWidget(self.footer_ver_lbl)
        main_lay.addWidget(footer)

    def _populate_category_tree(self) -> None:
        self.cat_tree.clear()

        root_all = QTreeWidgetItem(["All Downloads"])
        root_all.setData(0, Qt.ItemDataRole.UserRole, ("all", ""))
        self.cat_tree.addTopLevelItem(root_all)

        for cat in CATEGORIES:
            item = QTreeWidgetItem([cat])
            item.setData(0, Qt.ItemDataRole.UserRole, ("category", cat))
            root_all.addChild(item)
        root_all.setExpanded(True)

        unfinished = QTreeWidgetItem(["Unfinished"])
        unfinished.setData(0, Qt.ItemDataRole.UserRole, ("unfinished", ""))
        self.cat_tree.addTopLevelItem(unfinished)

        finished = QTreeWidgetItem(["Finished"])
        finished.setData(0, Qt.ItemDataRole.UserRole, ("finished", ""))
        self.cat_tree.addTopLevelItem(finished)

        queues = QTreeWidgetItem(["Queues"])
        queues.setData(0, Qt.ItemDataRole.UserRole, ("all", ""))
        for q_name in ("Main Queue", "Secondary Queue"):
            qi = QTreeWidgetItem([q_name])
            qi.setData(0, Qt.ItemDataRole.UserRole, ("queue", q_name))
            queues.addChild(qi)
        self.cat_tree.addTopLevelItem(queues)
        queues.setExpanded(True)

        guide_path = str(self.settings.get_extension_guide_dir())
        guide_root = QTreeWidgetItem(["Extension Integration Guide"])
        guide_root.setData(0, Qt.ItemDataRole.UserRole, ("action", "open_guide_folder"))
        guide_root.setToolTip(0, f"Guide Folder: {guide_path}")

        gi_pdf = QTreeWidgetItem(["Open PDF Guide"])
        gi_pdf.setData(0, Qt.ItemDataRole.UserRole, ("action", "open_guide_pdf"))
        gi_pdf.setToolTip(0, f"Open AzharDM-Browser-Integration-Guide.pdf ({guide_path})")
        guide_root.addChild(gi_pdf)

        gi_folder = QTreeWidgetItem(["Open Guide Folder"])
        gi_folder.setData(0, Qt.ItemDataRole.UserRole, ("action", "open_guide_folder"))
        gi_folder.setToolTip(0, guide_path)
        guide_root.addChild(gi_folder)

        self.cat_tree.addTopLevelItem(guide_root)
        guide_root.setExpanded(True)

        self._root_all_item = root_all
        self.cat_tree.setCurrentItem(root_all)

    # ---------------------- Signals & Clipboard ---------------------- #
    def _connect_signals(self) -> None:
        self.manager.record_added.connect(self._on_record_added)
        self.manager.record_started.connect(self._on_record_started)
        self.manager.record_updated.connect(self._on_record_updated)
        self.manager.record_completed.connect(self._on_record_completed)
        self.manager.record_error.connect(self._on_record_error)
        self.manager.record_removed.connect(lambda _id: self._rebuild_table())
        self.manager.browser_url_received.connect(self._on_browser_handoff)
        self.manager.activate_requested.connect(self._restore_from_tray)
        self.manager.queue_finished_action.connect(self._on_queue_finished_action)

        clipboard = QApplication.clipboard()
        if clipboard:
            clipboard.dataChanged.connect(self._on_clipboard_changed)

    def _on_clipboard_changed(self) -> None:
        if not self.settings.clipboard_monitor:
            return
        cb = QApplication.clipboard()
        if not cb:
            return
        text = (cb.text() or "").strip()
        if not text or text == self._last_clipboard_url or "\n" in text:
            return
        if not is_valid_url(text):
            return

        low_path = text.split("?")[0].lower()
        is_interesting = is_media_site_url(text) or any(
            low_path.endswith(ext) for ext in _CLIPBOARD_FILE_EXTS
        )
        if not is_interesting:
            return

        self._last_clipboard_url = text
        self._restore_from_tray()
        self._open_add_dialog(initial_url=text)

    def _on_browser_handoff(self, payload: dict[str, Any]) -> None:
        url = str(payload.get("url") or "").strip()
        if not is_valid_url(url):
            return
        filename = str(payload.get("filename") or "")
        referer = str(payload.get("referer") or "")
        ua = str(payload.get("userAgent") or "")
        cookies = str(payload.get("cookies") or "")
        mime = str(payload.get("mimeType") or "")
        file_size = int(payload.get("fileSize") or 0)
        source_browser = str(payload.get("sourceBrowser") or "")
        headers: dict[str, str] = {}
        if referer:
            headers["Referer"] = referer
        if ua:
            headers["User-Agent"] = ua

        # Direct 1-click download from YouTube on-page extension panel (resolution/audio already selected!)
        if payload.get("directMedia"):
            is_audio = bool(payload.get("isAudio"))
            aud_fmt = str(payload.get("audioFormat") or "M4A")
            aud_br = str(payload.get("audioBitrate") or "192k")
            vid_fmt_id = str(payload.get("formatSelector") or "")
            quality = "Audio Only" if is_audio else str(payload.get("qualityLabel") or "Best Available")
            cat = "Audio" if is_audio else "Video"
            ext_map = {"MP3": ".mp3", "M4A": ".m4a", "WebM": ".webm", "WAV": ".wav"}
            ext = ext_map.get(aud_fmt, ".m4a") if is_audio else ".mp4"
            stem = Path(filename).stem if filename else "video"
            self.manager.add_download(
                url=url,
                filename=f"{stem}{ext}",
                save_dir=self.settings.get_category_dir(cat),
                category=cat,
                kind="media",
                quality=quality,
                media_format_id=vid_fmt_id,
                audio_format=aud_fmt,
                audio_bitrate=aud_br,
                total_bytes=file_size,
                source_browser=source_browser,
                start_now=True,
            )
            return

        # Automatic silent start mode for direct browser downloads when user opted in
        if self.settings.auto_start_intercepted and not is_media_site_url(url):
            fn = filename or guess_filename_from_url(url)
            cat = detect_category(fn, content_type=mime)
            self.manager.add_download(
                url=url,
                filename=fn,
                save_dir=self.settings.get_category_dir(cat),
                category=cat,
                kind="http",
                total_bytes=file_size,
                headers=headers,
                cookies_str=cookies,
                content_type=mime,
                source_browser=source_browser,
                start_now=True,
            )
            return

        self._open_add_dialog(
            initial_url=url,
            suggested_filename=filename,
            extra_headers=headers,
            cookies_str=cookies,
            source_browser=source_browser,
            initial_size=file_size,
            initial_mime=mime,
            independent_if_hidden=True,
        )

    def _on_queue_finished_action(self, action: str) -> None:
        self.tray.showMessage(
            "Queue Completed",
            "All queued downloads in Azhar Download Manager have finished.",
            QSystemTrayIcon.MessageIcon.Information,
            4000,
        )
        if action == "Exit App":
            self._quit_app()

    # ---------------------- Drag & Drop on Main Window ---------------------- #
    def dragEnterEvent(self, event: Any) -> None:
        if extract_urls_from_mime_data(event.mimeData()):
            possible = event.possibleActions()
            if possible & Qt.DropAction.CopyAction:
                event.setDropAction(Qt.DropAction.CopyAction)
                event.accept()
            elif possible & Qt.DropAction.LinkAction:
                event.setDropAction(Qt.DropAction.LinkAction)
                event.accept()
            else:
                event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event: Any) -> None:
        if extract_urls_from_mime_data(event.mimeData()):
            possible = event.possibleActions()
            if possible & Qt.DropAction.CopyAction:
                event.setDropAction(Qt.DropAction.CopyAction)
                event.accept()
            elif possible & Qt.DropAction.LinkAction:
                event.setDropAction(Qt.DropAction.LinkAction)
                event.accept()
            else:
                event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: Any) -> None:
        urls = extract_urls_from_mime_data(event.mimeData())
        if urls:
            possible = event.possibleActions()
            if possible & Qt.DropAction.CopyAction:
                event.setDropAction(Qt.DropAction.CopyAction)
                event.accept()
            elif possible & Qt.DropAction.LinkAction:
                event.setDropAction(Qt.DropAction.LinkAction)
                event.accept()
            else:
                event.acceptProposedAction()
            captured = list(urls)
            QTimer.singleShot(0, lambda: self._handle_dropped_urls(captured, from_drop_target=False))
        else:
            event.ignore()

    def _handle_dropped_urls(self, urls: list[str], from_drop_target: bool = False) -> None:
        valid = [u for u in urls if is_valid_url(u)]
        if not valid:
            return
        if len(valid) == 1:
            self._open_add_dialog(
                initial_url=valid[0],
                independent_if_hidden=from_drop_target,
                bring_to_front=from_drop_target,
            )
        else:
            self._open_batch_dialog(
                initial_urls=valid,
                independent_if_hidden=from_drop_target,
                bring_to_front=from_drop_target,
            )

    def _handle_drop_target_paste(self) -> None:
        cb = QApplication.clipboard()
        urls = extract_urls_from_mime_data(cb.mimeData()) if cb else []
        if len(urls) == 1:
            self._open_add_dialog(initial_url=urls[0], independent_if_hidden=True, bring_to_front=True)
        elif len(urls) > 1:
            self._open_batch_dialog(initial_urls=urls, independent_if_hidden=True, bring_to_front=True)
        else:
            self._open_add_dialog(independent_if_hidden=True, bring_to_front=True)

    # ---------------------- Theme & Visuals ---------------------- #
    def _apply_theme(self) -> None:
        dark = self.settings.theme == "dark"
        app = QApplication.instance()
        if app:
            app.setStyleSheet(DARK_QSS if dark else LIGHT_QSS)
        self.theme_btn.setText("☀ Light" if dark else "☾ Dark")
        self._progress_delegate.dark_mode = dark
        self.drop_target.set_dark_mode(dark)
        for dlg in self._progress_popups.values():
            dlg.seg_bar.set_dark_mode(dark)
        self.table.viewport().update()

    def _toggle_theme(self) -> None:
        self.settings.theme = "light" if self.settings.theme == "dark" else "dark"
        self.settings.save()
        self._apply_theme()

    def _set_drop_target_visible(self, show: bool, save: bool = True) -> None:
        show = bool(show)
        self.settings.show_drop_target = show
        if save:
            self.settings.save()
        if hasattr(self, "drop_btn"):
            self.drop_btn.blockSignals(True)
            self.drop_btn.setChecked(show)
            self.drop_btn.blockSignals(False)
        if hasattr(self, "tray_drop_act"):
            self.tray_drop_act.blockSignals(True)
            self.tray_drop_act.setChecked(show)
            self.tray_drop_act.blockSignals(False)
        if show:
            self.drop_target.restore_position(self.settings.drop_target_x, self.settings.drop_target_y)
            self.drop_target.set_dark_mode(self.settings.theme == "dark")
            self.drop_target.show()
            self.drop_target.raise_()
        else:
            self.drop_target.hide()

    def _toggle_drop_target(self) -> None:
        self._set_drop_target_visible(self.drop_btn.isChecked(), save=True)

    def _on_drop_target_closed(self) -> None:
        self._set_drop_target_visible(False, save=True)

    def _on_drop_target_moved(self, x: int, y: int) -> None:
        self.settings.drop_target_x = int(x)
        self.settings.drop_target_y = int(y)
        self.settings.save()

    def _on_drop_target_opacity_changed(self, opacity: float) -> None:
        self.settings.drop_target_opacity = float(opacity)
        self.settings.save()

    def _toggle_speed_limiter(self) -> None:
        enabled = self.limiter_btn.isChecked()
        kbps = self.settings.global_speed_limit_kbps or 1024
        self.manager.set_global_speed_limiter(enabled, kbps)
        self._update_footer_stats()

    # ---------------------- Filtering & Table Rendering ---------------------- #
    def _on_category_selected(self) -> None:
        items = self.cat_tree.selectedItems()
        if not items:
            return
        ftype, fval = items[0].data(0, Qt.ItemDataRole.UserRole)
        if ftype == "action":
            if fval == "open_guide_pdf":
                self._open_browser_guide_pdf()
            elif fval == "open_guide_folder":
                self._open_browser_guide_folder()
            if hasattr(self, "_root_all_item"):
                self.cat_tree.blockSignals(True)
                self.cat_tree.setCurrentItem(self._root_all_item)
                self.cat_tree.blockSignals(False)
            return
        self._active_filter_type = ftype
        self._active_filter_value = fval
        self._rebuild_table()

    def _on_search_changed(self, text: str) -> None:
        self._search_text = text.strip().lower()
        self._rebuild_table()

    def _matches_filter(self, rec: DownloadRecord) -> bool:
        if self._search_text:
            if (
                self._search_text not in rec.filename.lower()
                and self._search_text not in rec.url.lower()
                and self._search_text not in rec.category.lower()
            ):
                return False
        if self._active_filter_type == "unfinished":
            return rec.status != "Completed"
        if self._active_filter_type == "finished":
            return rec.status == "Completed"
        if self._active_filter_type == "category":
            return rec.category == self._active_filter_value
        if self._active_filter_type == "queue":
            return rec.queue_name == self._active_filter_value
        return True

    def _rebuild_table(self) -> None:
        records = [r for r in self.manager.all_records() if self._matches_filter(r)]
        self.table.setRowCount(len(records))
        self._row_by_id.clear()
        for row, rec in enumerate(records):
            self._row_by_id[rec.id] = row
            self._populate_row(row, rec)
        self._update_footer_stats()

    def _populate_row(self, row: int, rec: DownloadRecord) -> None:
        name_item = QTableWidgetItem(rec.filename)
        name_item.setData(Qt.ItemDataRole.UserRole, rec.id)
        name_item.setToolTip(rec.url)

        size_item = QTableWidgetItem(format_bytes(rec.total_bytes))
        size_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        status_item = QTableWidgetItem()
        status_item.setData(
            Qt.ItemDataRole.UserRole,
            {"status": rec.status, "percent": rec.percent},
        )

        eta_item = QTableWidgetItem(format_eta(rec.eta_seconds) if rec.status == "Downloading" else "-")
        eta_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

        spd_item = QTableWidgetItem(format_speed(rec.speed_bps) if rec.status == "Downloading" else "-")
        spd_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        cat_item = QTableWidgetItem(rec.category)
        cat_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

        date_item = QTableWidgetItem(rec.created_at[:16])
        date_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

        self.table.setItem(row, 0, name_item)
        self.table.setItem(row, 1, size_item)
        self.table.setItem(row, 2, status_item)
        self.table.setItem(row, 3, eta_item)
        self.table.setItem(row, 4, spd_item)
        self.table.setItem(row, 5, cat_item)
        self.table.setItem(row, 6, date_item)

    def _selected_download_ids(self) -> list[int]:
        ids: list[int] = []
        seen: set[int] = set()
        for idx in self.table.selectionModel().selectedRows():
            item = self.table.item(idx.row(), 0)
            if item:
                did = int(item.data(Qt.ItemDataRole.UserRole))
                if did not in seen:
                    seen.add(did)
                    ids.append(did)
        return ids

    # ---------------------- Download Events ---------------------- #
    def _on_record_added(self, download_id: int) -> None:
        self._rebuild_table()

    def _on_record_started(self, download_id: int) -> None:
        rec = self.manager.get_record(download_id)
        if not rec:
            return
        if self.settings.show_progress_popup:
            self._open_progress_popup(download_id)
        if self.settings.notify_on_start:
            self.tray.showMessage(
                "Download Started",
                f"{rec.filename}",
                QSystemTrayIcon.MessageIcon.Information,
                2500,
            )

    def _on_record_updated(self, download_id: int) -> None:
        rec = self.manager.get_record(download_id)
        if not rec:
            return
        row = self._row_by_id.get(download_id)
        if row is not None and row < self.table.rowCount():
            self._populate_row(row, rec)
        popup = self._progress_popups.get(download_id)
        if popup is not None:
            popup.refresh_from_record()

    def _on_record_completed(self, download_id: int) -> None:
        self._rebuild_table()
        popup = self._progress_popups.get(download_id)
        popup_was_open = bool(popup and popup.isVisible())
        if popup is not None:
            popup.refresh_from_record()

        rec = self.manager.get_record(download_id)
        if not rec:
            return

        if rec.on_complete == "Open File":
            open_file(rec.full_path)
        elif rec.on_complete == "Open Folder":
            reveal_file(rec.full_path)
        elif self.settings.show_complete_dialog and not popup_was_open:
            dlg = DownloadCompleteDialog(rec, self)
            dlg.show()
        else:
            self.tray.showMessage(
                "Download Complete",
                f"{rec.filename} ({format_bytes(rec.total_bytes)})",
                QSystemTrayIcon.MessageIcon.Information,
                4000,
            )

    def _on_record_error(self, download_id: int, message: str) -> None:
        rec = self.manager.get_record(download_id)
        self._on_record_updated(download_id)
        if rec:
            self.tray.showMessage(
                "Download Error",
                f"{rec.filename}: {message}",
                QSystemTrayIcon.MessageIcon.Warning,
                5000,
            )

    def _update_footer_stats(self) -> None:
        active = self.manager.active_count()
        spd = self.manager.total_active_speed()
        total_items = len(self.manager.all_records())
        parts = [f"Downloads: {total_items}", f"Active: {active}"]
        if spd > 0:
            parts.append(f"Total Speed: {format_speed(spd)}")
        if self.settings.speed_limiter_enabled and self.settings.global_speed_limit_kbps > 0:
            parts.append(f"Limit: {self.settings.global_speed_limit_kbps} KB/s")
        connected = [k.capitalize() for k, v in self.manager.get_connected_browsers().items() if v]
        if connected:
            parts.append(f"Browser: {', '.join(connected)}")
            if self.ext_banner.isVisible() and time.monotonic() >= self._banner_min_until:
                self.ext_banner.hide()
        self.footer_stats_lbl.setText("   •   ".join(parts))
        if self.drop_target.isVisible():
            avg_prog = 0.0
            if active > 0:
                active_recs = [
                    r for r in self.manager.all_records() if r.status in ("Downloading", "Merging")
                ]
                if active_recs:
                    avg_prog = sum(max(0.0, min(100.0, float(r.percent))) for r in active_recs) / len(active_recs)
            self.drop_target.set_live_stats(active, spd, avg_prog)

    # ---------------------- Dialog Launchers & Actions ---------------------- #
    def _open_add_dialog(
        self,
        initial_url: str = "",
        suggested_filename: str = "",
        extra_headers: dict[str, str] | None = None,
        cookies_str: str = "",
        source_browser: str = "",
        initial_size: int = 0,
        initial_mime: str = "",
        independent_if_hidden: bool = False,
        bring_to_front: bool = False,
    ) -> None:
        main_hidden = (not self.isVisible()) or self.isMinimized()
        dlg_parent = None if (independent_if_hidden and main_hidden) else self
        # Dedicated YouTube / Streaming Media Dialog when a media URL is supplied
        if initial_url and is_media_site_url(initial_url):
            mdlg = YouTubeMediaDialog(
                self.settings,
                url=initial_url,
                source_browser=source_browser,
                parent=dlg_parent,
            )
            if dlg_parent is None:
                mdlg.setWindowIcon(self._app_icon)
                mdlg.setWindowFlag(Qt.WindowType.Window, True)
            if bring_to_front or dlg_parent is None:
                QTimer.singleShot(0, lambda d=mdlg: self._bring_window_to_front(d))
            if mdlg.exec() == YouTubeMediaDialog.DialogCode.Accepted:
                self.manager.add_download(**mdlg.get_result())
            return

        dlg = AddDownloadDialog(
            self.settings,
            initial_url=initial_url,
            suggested_filename=suggested_filename,
            extra_headers=extra_headers,
            cookies_str=cookies_str,
            source_browser=source_browser,
            initial_size=initial_size,
            initial_mime=initial_mime,
            parent=dlg_parent,
        )
        if dlg_parent is None:
            dlg.setWindowIcon(self._app_icon)
            dlg.setWindowFlag(Qt.WindowType.Window, True)
        if bring_to_front or dlg_parent is None:
            QTimer.singleShot(0, lambda d=dlg: self._bring_window_to_front(d))
        if dlg.exec() == AddDownloadDialog.DialogCode.Accepted:
            data = dlg.get_result()
            # If user pasted a YouTube/streaming link inside the empty Add URL box, open YouTubeMediaDialog!
            if is_media_site_url(data["url"]):
                mdlg = YouTubeMediaDialog(
                    self.settings,
                    url=data["url"],
                    source_browser=source_browser,
                    parent=dlg_parent,
                )
                if dlg_parent is None:
                    mdlg.setWindowIcon(self._app_icon)
                    mdlg.setWindowFlag(Qt.WindowType.Window, True)
                if bring_to_front or dlg_parent is None:
                    QTimer.singleShot(0, lambda d=mdlg: self._bring_window_to_front(d))
                if mdlg.exec() == YouTubeMediaDialog.DialogCode.Accepted:
                    self.manager.add_download(**mdlg.get_result())
                return
            self.manager.add_download(**data)

    def _open_batch_dialog(
        self,
        initial_urls: list[str] | None = None,
        independent_if_hidden: bool = False,
        bring_to_front: bool = False,
    ) -> None:
        urls_prefill = initial_urls if isinstance(initial_urls, list) else None
        main_hidden = (not self.isVisible()) or self.isMinimized()
        dlg_parent = None if (independent_if_hidden and main_hidden) else self
        dlg = BatchDownloadDialog(self.settings, parent=dlg_parent, initial_urls=urls_prefill)
        if dlg_parent is None:
            dlg.setWindowIcon(self._app_icon)
            dlg.setWindowFlag(Qt.WindowType.Window, True)
        if bring_to_front or dlg_parent is None:
            QTimer.singleShot(0, lambda d=dlg: self._bring_window_to_front(d))
        if dlg.exec() == BatchDownloadDialog.DialogCode.Accepted:
            batch = dlg.get_batch()
            override_cat = batch.get("category", "")
            override_dir = batch.get("save_dir", "")
            for url in batch["urls"]:
                is_media = is_media_site_url(url)
                is_audio = is_media and batch["quality"] == "Audio Only"
                fn = (
                    ("video.m4a" if is_audio else "video.mp4")
                    if is_media
                    else guess_filename_from_url(url)
                )
                cat = override_cat or detect_category(fn, is_audio_media=is_audio, is_video_media=is_media and not is_audio)
                save_dir = override_dir or self.settings.get_category_dir(cat)
                self.manager.add_download(
                    url=url,
                    filename=fn,
                    save_dir=save_dir,
                    category=cat,
                    kind="media" if is_media else "http",
                    quality=batch["quality"],
                    queue_name=batch["queue_name"],
                    start_now=batch["start_now"],
                )

    def _open_progress_popup(self, download_id: int) -> None:
        popup = self._progress_popups.get(download_id)
        if popup is None:
            popup = ProgressPopupDialog(
                self.manager,
                download_id,
                dark_mode=(self.settings.theme == "dark"),
                parent=None,
            )
            self._progress_popups[download_id] = popup
        popup.refresh_from_record()
        if popup.isMinimized():
            popup.showNormal()
        else:
            popup.show()
        popup.raise_()
        popup.activateWindow()

    def _open_scheduler(self) -> None:
        dlg = SchedulerDialog(self.settings, self.manager, self)
        dlg.exec()

    def _open_browser_guide_pdf(self) -> None:
        pdf = self.settings.get_extension_guide_dir() / "AzharDM-Browser-Integration-Guide.pdf"
        if not pdf.is_file():
            fallback = get_browser_guide_pdf()
            if fallback:
                pdf = fallback
        if pdf.is_file():
            open_file(pdf)
        else:
            QMessageBox.information(self, "PDF Guide", "Browser Integration Guide PDF was not found.")

    def _open_browser_guide_folder(self) -> None:
        self.settings.ensure_workspace_dirs()
        open_folder(self.settings.get_extension_guide_dir())

    def _open_settings(self, initial_tab: int = 0) -> None:
        dlg = SettingsDialog(self.settings, manager=self.manager, parent=self)
        if initial_tab > 0:
            tabs = dlg.findChild(QTabWidget)
            if tabs:
                tabs.setCurrentIndex(initial_tab)
        if dlg.exec() == SettingsDialog.DialogCode.Accepted:
            self.manager.apply_settings()
            self.limiter_btn.setChecked(self.settings.speed_limiter_enabled)
            self._set_drop_target_visible(self.settings.show_drop_target, save=False)
            self._apply_theme()

    def _resume_selected(self) -> None:
        for did in self._selected_download_ids():
            if self.manager.start_download(did, force=True) and self.settings.show_progress_popup:
                self._open_progress_popup(did)

    def _pause_selected(self) -> None:
        for did in self._selected_download_ids():
            self.manager.pause_download(did)

    def _delete_selected(self, ask_disk: bool = False) -> None:
        ids = self._selected_download_ids()
        if not ids:
            return
        msg = f"Remove {len(ids)} selected download(s) from the list?"
        box = QMessageBox(self)
        box.setWindowTitle("Remove Downloads")
        box.setText(msg)
        chk = None
        if ask_disk or any(
            (r := self.manager.get_record(d)) and r.status == "Completed" for d in ids
        ):
            from PySide6.QtWidgets import QCheckBox
            chk = QCheckBox("Also delete downloaded file(s) from disk")
            box.setCheckBox(chk)
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if box.exec() == QMessageBox.StandardButton.Yes:
            del_disk = bool(chk.isChecked()) if chk else False
            for did in ids:
                popup = self._progress_popups.pop(did, None)
                if popup:
                    popup.close()
                self.manager.delete_download(did, delete_from_disk=del_disk)

    def _on_row_double_clicked(self, row: int, _col: int) -> None:
        item = self.table.item(row, 0)
        if not item:
            return
        did = int(item.data(Qt.ItemDataRole.UserRole))
        rec = self.manager.get_record(did)
        if not rec:
            return
        if rec.status == "Completed":
            open_file(rec.full_path)
        else:
            self._open_progress_popup(did)

    def _restart_selected(self) -> None:
        for did in self._selected_download_ids():
            if self.manager.restart_download(did) and self.settings.show_progress_popup:
                self._open_progress_popup(did)

    def _open_properties(self, download_id: int) -> None:
        rec = self.manager.get_record(download_id)
        if not rec:
            return
        dlg = DownloadPropertiesDialog(self.manager, rec, self)
        if dlg.exec() == DownloadPropertiesDialog.DialogCode.Accepted:
            self._rebuild_table()

    def _show_table_context_menu(self, pos: Any) -> None:
        ids = self._selected_download_ids()
        if not ids:
            return
        rec = self.manager.get_record(ids[0])
        if not rec:
            return

        menu = QMenu(self)
        if rec.status == "Completed":
            menu.addAction("▶ Open", lambda: open_file(rec.full_path))
            menu.addAction("Open Folder", lambda: reveal_file(rec.full_path))
        else:
            menu.addAction("Show Progress Window", lambda: self._open_progress_popup(rec.id))
            if rec.status == "Error":
                menu.addAction("↻ Retry", self._resume_selected)
            else:
                menu.addAction("▶ Resume", self._resume_selected)
            menu.addAction("‖ Pause", self._pause_selected)
            menu.addAction("Open Folder", lambda: reveal_file(rec.full_path))

        menu.addAction("↻ Restart Download", self._restart_selected)
        menu.addSeparator()
        menu.addAction("Copy URL", lambda: QApplication.clipboard().setText(rec.url))
        menu.addAction("Copy Download Path", lambda: QApplication.clipboard().setText(str(rec.full_path)))
        menu.addSeparator()
        menu.addAction("✕ Delete", lambda: self._delete_selected(ask_disk=True))
        menu.addAction("Properties...", lambda: self._open_properties(rec.id))
        menu.exec(self.table.viewport().mapToGlobal(pos))

    # ---------------------- Close / Quit ---------------------- #
    def closeEvent(self, event: Any) -> None:
        if not self._really_quitting and self.settings.minimize_to_tray:
            event.ignore()
            self.hide()
            self.tray.showMessage(
                APP_NAME,
                "Running in the system tray. Downloads will continue in the background.",
                QSystemTrayIcon.MessageIcon.Information,
                2500,
            )
            return
        self._shutdown_cleanly()
        event.accept()

    def _quit_app(self) -> None:
        if self.manager.active_count() > 0:
            ans = QMessageBox.question(
                self,
                "Active Downloads",
                "Downloads are currently active. Pause them and exit Azhar Download Manager?",
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        self._really_quitting = True
        self.close()
        QApplication.quit()

    def _shutdown_cleanly(self) -> None:
        self._ui_timer.stop()
        for p in list(self._progress_popups.values()):
            p.close()
        self.drop_target.close()
        self.tray.hide()
        self.manager.shutdown()
