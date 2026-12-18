"""Custom Qt6 widgets: Azhar breathing badge, IDM segmented chunk bar, table delegate, drop target."""

from __future__ import annotations

import math
from typing import Any
from urllib.parse import urlparse

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QKeySequence,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QShortcut,
)
from PySide6.QtWidgets import QMenu, QStyle, QStyledItemDelegate, QWidget

from adm.utils import extract_urls_from_mime_data, format_speed


def _lerp_qcolor(c1: QColor, c2: QColor, t: float) -> QColor:
    return QColor(
        int(c1.red() + (c2.red() - c1.red()) * t),
        int(c1.green() + (c2.green() - c1.green()) * t),
        int(c1.blue() + (c2.blue() - c1.blue()) * t),
    )


class AzharBadgeWidget(QWidget):
    """Signature animated breathing color-cycling 5-point star + 'Azhar' glow pill."""

    _CYCLE = [QColor("#ef4444"), QColor("#22c55e"), QColor("#38bdf8"), QColor("#ec4899")]

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(118, 34)
        self._tick = 0
        self._timer = QTimer(self)
        self._timer.setInterval(55)
        self._timer.timeout.connect(self._advance)
        self._timer.start()

    def _advance(self) -> None:
        self._tick += 1
        self.update()

    def paintEvent(self, _event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        seg = 75
        idx = (self._tick // seg) % len(self._CYCLE)
        nxt = (idx + 1) % len(self._CYCLE)
        frac = (self._tick % seg) / seg
        base = _lerp_qcolor(self._CYCLE[idx], self._CYCLE[nxt], frac)

        breath = 0.5 - 0.5 * math.cos(self._tick * 0.085)
        glow_col = QColor(base)
        glow_col.setAlpha(int(75 + 75 * breath))

        # Outer breathing halo
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow_col)
        p.drawRoundedRect(QRectF(1, 1, self.width() - 2, self.height() - 2), 16, 16)

        # Inner pill
        inner = _lerp_qcolor(base, QColor("#ffffff"), 0.12 + 0.14 * breath)
        p.setBrush(inner)
        p.drawRoundedRect(QRectF(4, 4, self.width() - 8, self.height() - 8), 13, 13)

        # 5-point breathing star
        cx, cy = 22.0, self.height() / 2.0
        r_out = 6.5 + 1.0 * breath
        r_in = r_out * 0.45
        pts = []
        for i in range(10):
            ang = math.radians(-90 + i * 36)
            r = r_out if i % 2 == 0 else r_in
            pts.append(QPointF(cx + r * math.cos(ang), cy + r * math.sin(ang)))
        p.setBrush(QColor("#ffffff"))
        p.drawPolygon(QPolygonF(pts))

        # Name
        p.setPen(QColor("#ffffff"))
        font = QFont("Segoe UI", 10, QFont.Weight.Bold)
        p.setFont(font)
        p.drawText(QRectF(32, 0, self.width() - 36, self.height()), Qt.AlignmentFlag.AlignCenter, "Azhar")
        p.end()


class SegmentedProgressWidget(QWidget):
    """Iconic IDM-style multi-connection segmented download progress bar."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(24)
        self.setMaximumHeight(26)
        self._total_bytes: int = 0
        self._segments: list[dict[str, Any]] = []
        self._fallback_percent: float = 0.0
        self._dark: bool = True

    def set_dark_mode(self, dark: bool) -> None:
        self._dark = dark
        self.update()

    def set_data(self, total_bytes: int, segments: list[dict[str, Any]], percent: float = 0.0) -> None:
        self._total_bytes = max(0, int(total_bytes))
        self._segments = segments or []
        self._fallback_percent = max(0.0, min(100.0, float(percent)))
        self.update()

    def paintEvent(self, _event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = QRectF(1, 1, self.width() - 2, self.height() - 2)
        bg = QColor("#0B1221") if self._dark else QColor("#E2E8F0")
        border = QColor("#26344F") if self._dark else QColor("#CBD5E1")

        # Clip to rounded track
        clip_path = QPainterPath()
        clip_path.addRoundedRect(rect, 7, 7)
        p.setClipPath(clip_path)

        p.fillRect(rect, bg)

        w = rect.width()
        h = rect.height()

        if self._total_bytes > 0 and self._segments:
            for seg in self._segments:
                start = max(0, int(seg.get("start", 0)))
                end = min(self._total_bytes - 1, int(seg.get("end", 0)))
                cur = min(end + 1, max(start, int(seg.get("current", start))))
                status = seg.get("status", "")

                x1 = rect.left() + (start / self._total_bytes) * w
                x_cur = rect.left() + (cur / self._total_bytes) * w

                if x_cur > x1:
                    grad = QLinearGradient(x1, rect.top(), x1, rect.bottom())
                    if status == "Completed":
                        grad.setColorAt(0.0, QColor("#22C55E"))
                        grad.setColorAt(1.0, QColor("#16A34A"))
                    elif status == "Paused":
                        grad.setColorAt(0.0, QColor("#F59E0B"))
                        grad.setColorAt(1.0, QColor("#D97706"))
                    else:
                        grad.setColorAt(0.0, QColor("#38BDF8"))
                        grad.setColorAt(1.0, QColor("#0284C7"))
                    p.fillRect(QRectF(x1, rect.top(), max(1.5, x_cur - x1), h), QBrush(grad))

                # Subtle segment divider line
                if start > 0:
                    p.setPen(QPen(QColor(0, 0, 0, 75), 1))
                    p.drawLine(QPointF(x1, rect.top()), QPointF(x1, rect.bottom()))
        elif self._fallback_percent > 0:
            fill_w = (self._fallback_percent / 100.0) * w
            grad = QLinearGradient(0, rect.top(), 0, rect.bottom())
            if self._fallback_percent >= 100.0:
                grad.setColorAt(0.0, QColor("#22C55E"))
                grad.setColorAt(1.0, QColor("#16A34A"))
            else:
                grad.setColorAt(0.0, QColor("#38BDF8"))
                grad.setColorAt(1.0, QColor("#0284C7"))
            p.fillRect(QRectF(rect.left(), rect.top(), fill_w, h), QBrush(grad))

        p.setClipping(False)
        p.setPen(QPen(border, 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(rect, 7, 7)
        p.end()


class TableProgressDelegate(QStyledItemDelegate):
    """Renders crisp inline progress bars inside the main download table Status column."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.dark_mode = True

    def paint(self, painter: QPainter, option: Any, index: Any) -> None:
        data = index.data(Qt.ItemDataRole.UserRole)
        if not isinstance(data, dict):
            super().paint(painter, option, index)
            return

        status = data.get("status", "")
        pct = max(0.0, min(100.0, float(data.get("percent", 0.0))))

        painter.save()
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, option.palette.highlight())

        rect: QRect = option.rect.adjusted(6, 5, -6, -5)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        track_col = QColor("#0D1526") if self.dark_mode else QColor("#E2E8F0")
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(track_col)
        painter.drawRoundedRect(rect, 5, 5)

        if pct > 0:
            fill_w = max(6, int(rect.width() * (pct / 100.0)))
            fill_rect = QRect(rect.left(), rect.top(), fill_w, rect.height())
            if status == "Completed":
                bar_col = QColor("#16A34A")
            elif status == "Paused":
                bar_col = QColor("#D97706")
            elif status == "Error":
                bar_col = QColor("#DC2626")
            elif status == "Merging":
                bar_col = QColor("#0EA5E9")
            else:
                bar_col = QColor("#0284C7")
            painter.setBrush(bar_col)
            painter.drawRoundedRect(fill_rect, 5, 5)

        if status == "Downloading":
            label = f"{pct:.1f}%"
        elif status == "Paused" and pct > 0:
            label = f"Paused ({pct:.1f}%)"
        elif status == "Completed":
            label = "Completed"
        else:
            label = status

        text_col = QColor("#FFFFFF") if (self.dark_mode or pct >= 45) else QColor("#0F172A")
        painter.setPen(text_col)
        font = QFont("Segoe UI", 9, QFont.Weight.Bold)
        painter.setFont(font)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, label)
        painter.restore()


class DropTargetWidget(QWidget):
    """Frameless, always-on-top floating Drop Target basket with live feedback & quick actions."""

    url_dropped = Signal(str)
    urls_dropped = Signal(list)
    paste_requested = Signal()
    add_url_requested = Signal()
    batch_requested = Signal()
    open_main_requested = Signal()
    pause_all_requested = Signal()
    closed_by_user = Signal()
    position_changed = Signal(int, int)
    opacity_changed = Signal(float)

    def __init__(self, dark_mode: bool = True, opacity: float = 0.95) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool,
        )
        self.setWindowTitle("Azhar DM Drop Target")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(216, 78)
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.setToolTip(
            "Drag & drop any download or video link here.\n"
            "• Click + to paste URL from clipboard\n"
            "• Double-click to open Azhar Download Manager\n"
            "• Right-click for quick actions"
        )

        self._dark_mode = bool(dark_mode)
        self._opacity = max(0.55, min(1.0, float(opacity)))
        self.setWindowOpacity(self._opacity)

        # Visual states: "idle" | "valid" | "invalid" | "captured"
        self._drag_state = "idle"
        self._hover_urls: list[str] = []
        self._captured_count = 0

        # Live download stats shown when idle
        self._active_count = 0
        self._total_speed_bps = 0.0
        self._avg_progress = 0.0

        # Mouse drag & inline button hit state
        self._dragging = False
        self._drag_offset = QPoint()
        self._press_global = QPoint()
        self._moved_during_drag = False
        self._hovered_btn: str | None = None  # "paste" | "close" | None
        self._card_hovered = False

        # Flash reset timer
        self._flash_timer = QTimer(self)
        self._flash_timer.setSingleShot(True)
        self._flash_timer.timeout.connect(self._reset_flash_state)

        # Ctrl+V shortcut when the floating widget is focused
        paste_sc = QShortcut(QKeySequence.StandardKey.Paste, self)
        paste_sc.activated.connect(self.paste_requested.emit)

    # ---------------------- Public Configuration & State ---------------------- #
    def set_dark_mode(self, dark: bool) -> None:
        self._dark_mode = bool(dark)
        self.update()

    def set_target_opacity(self, opacity: float, emit_signal: bool = False) -> None:
        clamped = max(0.55, min(1.0, float(opacity)))
        self._opacity = clamped
        self.setWindowOpacity(clamped)
        if emit_signal:
            self.opacity_changed.emit(clamped)
        self.update()

    def set_live_stats(self, active_count: int, total_speed_bps: float, avg_progress: float = 0.0) -> None:
        new_active = max(0, int(active_count))
        new_speed = max(0.0, float(total_speed_bps))
        new_prog = max(0.0, min(100.0, float(avg_progress)))
        if (
            new_active != self._active_count
            or abs(new_speed - self._total_speed_bps) > 128.0
            or abs(new_prog - self._avg_progress) > 0.5
        ):
            self._active_count = new_active
            self._total_speed_bps = new_speed
            self._avg_progress = new_prog
            self.update()

    def move_to_default_position(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if not screen:
            return
        avail = screen.availableGeometry()
        x = avail.right() - self.width() - 24
        y = avail.bottom() - self.height() - 24
        self.move(max(avail.left(), x), max(avail.top(), y))

    def restore_position(self, x: int | None, y: int | None) -> None:
        if x is None or y is None:
            self.move_to_default_position()
            return
        target = QRect(int(x), int(y), self.width(), self.height())
        for screen in QGuiApplication.screens():
            inter = screen.availableGeometry().intersected(target)
            if inter.width() >= 48 and inter.height() >= 32:
                self.move(int(x), int(y))
                return
        self.move_to_default_position()

    def _clamp_to_screens(self, pos: QPoint) -> QPoint:
        screens = QGuiApplication.screens()
        if not screens:
            return pos
        center = QPoint(pos.x() + self.width() // 2, pos.y() + self.height() // 2)
        target_screen = QGuiApplication.screenAt(center) or QGuiApplication.primaryScreen()
        if not target_screen:
            return pos
        avail = target_screen.availableGeometry()
        min_x = avail.left() - self.width() + 48
        max_x = avail.right() - 48
        min_y = avail.top()
        max_y = avail.bottom() - 36
        return QPoint(max(min_x, min(max_x, pos.x())), max(min_y, min(max_y, pos.y())))

    # ---------------------- Hit Rects for Inline Buttons ---------------------- #
    def _card_rect(self) -> QRectF:
        return QRectF(5, 5, self.width() - 10, self.height() - 10)

    def _close_btn_rect(self) -> QRectF:
        card = self._card_rect()
        return QRectF(card.right() - 23, card.top() + 7, 17, 17)

    def _paste_btn_rect(self) -> QRectF:
        card = self._card_rect()
        return QRectF(card.right() - 44, card.top() + 7, 17, 17)

    # ---------------------- Drag & Drop Handling ---------------------- #
    @staticmethod
    def _accept_drag_action(event: Any) -> None:
        possible = event.possibleActions()
        if possible & Qt.DropAction.CopyAction:
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
        elif possible & Qt.DropAction.LinkAction:
            event.setDropAction(Qt.DropAction.LinkAction)
            event.accept()
        else:
            event.acceptProposedAction()

    def _reset_flash_state(self) -> None:
        if self._drag_state in ("captured", "invalid"):
            self._drag_state = "idle"
            self._captured_count = 0
            self.update()

    def _emit_captured_urls(self, urls: list[str]) -> None:
        if not urls:
            return
        self.urls_dropped.emit(urls)
        if len(urls) == 1:
            self.url_dropped.emit(urls[0])

    def dragEnterEvent(self, event: Any) -> None:
        self._flash_timer.stop()
        urls = extract_urls_from_mime_data(event.mimeData())
        if urls:
            self._hover_urls = urls
            self._drag_state = "valid"
            self._accept_drag_action(event)
        else:
            self._hover_urls = []
            self._drag_state = "invalid"
            event.ignore()
        self.update()

    def dragMoveEvent(self, event: Any) -> None:
        if self._drag_state == "valid":
            self._accept_drag_action(event)
        else:
            event.ignore()

    def dragLeaveEvent(self, _event: Any) -> None:
        self._hover_urls = []
        if self._drag_state in ("valid", "invalid"):
            self._drag_state = "idle"
        self.update()

    def dropEvent(self, event: Any) -> None:
        urls = extract_urls_from_mime_data(event.mimeData())
        self._hover_urls = []
        if urls:
            # Accept the OLE drag operation IMMEDIATELY before opening any modal dialog,
            # preventing Windows browsers (Edge/Chrome/Firefox) from freezing in DoDragDrop().
            self._accept_drag_action(event)
            self._drag_state = "captured"
            self._captured_count = len(urls)
            self._flash_timer.start(1600)
            self.update()
            captured = list(urls)
            QTimer.singleShot(0, lambda: self._emit_captured_urls(captured))
        else:
            event.ignore()
            self._drag_state = "invalid"
            self._flash_timer.start(1200)
            self.update()

    # ---------------------- Mouse Drag, Clicks & Context Menu ---------------------- #
    def enterEvent(self, event: Any) -> None:
        self._card_hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event: Any) -> None:
        self._card_hovered = False
        self._hovered_btn = None
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position()
            if self._close_btn_rect().contains(pos):
                event.accept()
                return
            if self._paste_btn_rect().contains(pos):
                event.accept()
                return
            self._dragging = True
            self._moved_during_drag = False
            self._press_global = event.globalPosition().toPoint()
            self._drag_offset = self._press_global - self.frameGeometry().topLeft()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: Any) -> None:
        if self._dragging and (event.buttons() & Qt.MouseButton.LeftButton):
            gpos = event.globalPosition().toPoint()
            if (gpos - self._press_global).manhattanLength() >= 4:
                self._moved_during_drag = True
            target = self._clamp_to_screens(gpos - self._drag_offset)
            self.move(target)
            event.accept()
            return

        pos = event.position()
        prev_btn = self._hovered_btn
        if self._close_btn_rect().contains(pos):
            self._hovered_btn = "close"
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        elif self._paste_btn_rect().contains(pos):
            self._hovered_btn = "paste"
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self._hovered_btn = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        if prev_btn != self._hovered_btn:
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position()
            if self._dragging:
                self._dragging = False
                self.setCursor(Qt.CursorShape.OpenHandCursor)
                if self._moved_during_drag:
                    self.position_changed.emit(self.x(), self.y())
                event.accept()
                return
            if self._close_btn_rect().contains(pos):
                self.hide()
                self.closed_by_user.emit()
                event.accept()
                return
            if self._paste_btn_rect().contains(pos):
                QTimer.singleShot(0, self.paste_requested.emit)
                event.accept()
                return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position()
            if not self._close_btn_rect().contains(pos) and not self._paste_btn_rect().contains(pos):
                self._dragging = False
                self.open_main_requested.emit()
                event.accept()
                return
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event: Any) -> None:
        menu = QMenu(self)
        act_paste = QAction("Paste && Download URL (Clipboard)", self)
        act_paste.triggered.connect(self.paste_requested.emit)
        menu.addAction(act_paste)

        act_add = QAction("+ Add URL...", self)
        act_add.triggered.connect(self.add_url_requested.emit)
        menu.addAction(act_add)

        act_batch = QAction("Batch Download...", self)
        act_batch.triggered.connect(self.batch_requested.emit)
        menu.addAction(act_batch)

        menu.addSeparator()

        act_open = QAction("Open Azhar Download Manager", self)
        act_open.triggered.connect(self.open_main_requested.emit)
        menu.addAction(act_open)

        if self._active_count > 0:
            act_pause = QAction("Pause All Downloads", self)
            act_pause.triggered.connect(self.pause_all_requested.emit)
            menu.addAction(act_pause)

        menu.addSeparator()

        op_menu = menu.addMenu("Opacity")
        for label, val in (("100% (Solid)", 1.0), ("90% (Default)", 0.90), ("75% (Translucent)", 0.75)):
            a = QAction(label, op_menu)
            a.setCheckable(True)
            a.setChecked(abs(self._opacity - val) < 0.06)
            a.triggered.connect(lambda _checked=False, v=val: self.set_target_opacity(v, emit_signal=True))
            op_menu.addAction(a)

        act_reset = QAction("Reset Position", self)
        act_reset.triggered.connect(self._reset_position_action)
        menu.addAction(act_reset)

        act_hide = QAction("Hide Drop Target", self)
        act_hide.triggered.connect(self._hide_by_user)
        menu.addAction(act_hide)

        menu.exec(event.globalPos() if hasattr(event, "globalPos") else QCursor.pos())

    def _reset_position_action(self) -> None:
        self.move_to_default_position()
        self.position_changed.emit(self.x(), self.y())

    def _hide_by_user(self) -> None:
        self.hide()
        self.closed_by_user.emit()

    # ---------------------- Custom Antialiased Painting ---------------------- #
    def paintEvent(self, _event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        card = self._card_rect()
        radius = 13.0

        # Soft outer shadow halo
        for spread, alpha in ((4.0, 22), (2.5, 38), (1.0, 55)):
            sh = QColor(2, 6, 23, alpha) if self._dark_mode else QColor(15, 23, 42, int(alpha * 0.65))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(sh)
            p.drawRoundedRect(card.adjusted(-spread, -spread + 1.5, spread, spread + 1.5), radius + spread * 0.5, radius + spread * 0.5)

        # Palette by theme & state
        if self._dark_mode:
            bg_top = QColor("#111C33")
            bg_bot = QColor("#0B1324")
            title_col = QColor("#F1F5F9")
            sub_col = QColor("#94A3B8")
            border_col = QColor("#38BDF8") if self._card_hovered else QColor("#2563EB")
            btn_fg = QColor("#94A3B8")
            btn_hover_bg = QColor(56, 189, 248, 45)
        else:
            bg_top = QColor("#FFFFFF")
            bg_bot = QColor("#F1F5F9")
            title_col = QColor("#0F172A")
            sub_col = QColor("#475569")
            border_col = QColor("#0284C7") if self._card_hovered else QColor("#93C5FD")
            btn_fg = QColor("#64748B")
            btn_hover_bg = QColor(2, 132, 199, 28)

        badge_top = QColor("#38BDF8")
        badge_bot = QColor("#0284C7")
        border_style = Qt.PenStyle.SolidLine
        border_width = 1.6

        if self._drag_state == "valid":
            bg_top = QColor("#064E3B") if self._dark_mode else QColor("#ECFDF5")
            bg_bot = QColor("#052E16") if self._dark_mode else QColor("#D1FAE5")
            border_col = QColor("#22C55E")
            badge_top = QColor("#4ADE80")
            badge_bot = QColor("#16A34A")
            border_width = 2.4
            border_style = Qt.PenStyle.DashLine
        elif self._drag_state == "captured":
            bg_top = QColor("#064E3B") if self._dark_mode else QColor("#ECFDF5")
            bg_bot = QColor("#052E16") if self._dark_mode else QColor("#D1FAE5")
            border_col = QColor("#22C55E")
            badge_top = QColor("#4ADE80")
            badge_bot = QColor("#16A34A")
            border_width = 2.0
        elif self._drag_state == "invalid":
            bg_top = QColor("#450A0A") if self._dark_mode else QColor("#FEF2F2")
            bg_bot = QColor("#2B0707") if self._dark_mode else QColor("#FEE2E2")
            border_col = QColor("#EF4444")
            badge_top = QColor("#F87171")
            badge_bot = QColor("#DC2626")
            border_width = 2.0

        # Card background clipped to rounded shape
        clip = QPainterPath()
        clip.addRoundedRect(card, radius, radius)
        p.save()
        p.setClipPath(clip)

        bg_grad = QLinearGradient(card.left(), card.top(), card.left(), card.bottom())
        bg_grad.setColorAt(0.0, bg_top)
        bg_grad.setColorAt(1.0, bg_bot)
        p.fillRect(card, QBrush(bg_grad))

        # Bottom subtle active progress accent bar
        if self._active_count > 0 and self._drag_state == "idle":
            track = QRectF(card.left(), card.bottom() - 3.5, card.width(), 3.5)
            p.fillRect(track, QColor("#1E293B") if self._dark_mode else QColor("#CBD5E1"))
            fill_w = max(14.0, card.width() * (self._avg_progress / 100.0)) if self._avg_progress > 0 else card.width() * 0.25
            p.fillRect(QRectF(card.left(), card.bottom() - 3.5, fill_w, 3.5), QColor("#22C55E"))

        p.restore()

        # Crisp border
        pen = QPen(border_col, border_width, border_style)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(card, radius, radius)

        # Left circular icon badge
        badge_rect = QRectF(card.left() + 11, card.center().y() - 18, 36, 36)
        bgrad = QLinearGradient(badge_rect.left(), badge_rect.top(), badge_rect.left(), badge_rect.bottom())
        bgrad.setColorAt(0.0, badge_top)
        bgrad.setColorAt(1.0, badge_bot)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(bgrad))
        p.drawEllipse(badge_rect)

        # Badge glyph (arrow / check / X)
        cx, cy = badge_rect.center().x(), badge_rect.center().y()
        glyph_pen = QPen(QColor("#FFFFFF"), 2.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(glyph_pen)
        if self._drag_state == "captured":
            p.drawLine(QPointF(cx - 6, cy + 0.5), QPointF(cx - 1.5, cy + 5))
            p.drawLine(QPointF(cx - 1.5, cy + 5), QPointF(cx + 6.5, cy - 4.5))
        elif self._drag_state == "invalid":
            p.drawLine(QPointF(cx - 5, cy - 5), QPointF(cx + 5, cy + 5))
            p.drawLine(QPointF(cx + 5, cy - 5), QPointF(cx - 5, cy + 5))
        else:
            # Crisp download arrow
            p.drawLine(QPointF(cx, cy - 7), QPointF(cx, cy + 4.5))
            p.drawLine(QPointF(cx - 5, cy + 0.5), QPointF(cx, cy + 5.5))
            p.drawLine(QPointF(cx + 5, cy + 0.5), QPointF(cx, cy + 5.5))
            p.drawLine(QPointF(cx - 6.5, cy + 8.5), QPointF(cx + 6.5, cy + 8.5))

        # Status text selection
        if self._drag_state == "valid":
            cnt = len(self._hover_urls)
            title_txt = "Release to Download" if cnt == 1 else f"Release {cnt} Links"
            if cnt == 1:
                host = (urlparse(self._hover_urls[0]).hostname or "").replace("www.", "")
                sub_txt = host[:24] if host else "Ready to download"
            else:
                sub_txt = "Opens Batch Download"
        elif self._drag_state == "captured":
            title_txt = "Link Captured!" if self._captured_count <= 1 else f"{self._captured_count} Links Captured!"
            sub_txt = "Opening download..."
        elif self._drag_state == "invalid":
            title_txt = "Not a Valid Link"
            sub_txt = "Drop an HTTP/HTTPS URL"
        elif self._active_count > 0:
            title_txt = f"Azhar DM • {self._active_count}"
            spd_txt = format_speed(self._total_speed_bps) if self._total_speed_bps > 0 else "Downloading..."
            sub_txt = f"{spd_txt}"
        else:
            title_txt = "Azhar DM"
            sub_txt = "Drop link or click +"

        text_left = badge_rect.right() + 10
        text_right = card.right() - 10
        title_right = self._paste_btn_rect().left() - 4 if self._drag_state == "idle" else text_right
        title_w = max(30.0, title_right - text_left)
        sub_w = max(30.0, text_right - text_left)

        title_font = QFont("Segoe UI", 9, QFont.Weight.Bold)
        p.setPen(title_col)
        p.setFont(title_font)
        elided_title = QFontMetrics(title_font).elidedText(title_txt, Qt.TextElideMode.ElideRight, int(title_w))
        p.drawText(
            QRectF(text_left, card.top() + 14, title_w, 20),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            elided_title,
        )

        sub_font = QFont("Segoe UI", 8)
        p.setPen(sub_col)
        p.setFont(sub_font)
        elided_sub = QFontMetrics(sub_font).elidedText(sub_txt, Qt.TextElideMode.ElideRight, int(sub_w))
        p.drawText(
            QRectF(text_left, card.top() + 36, sub_w, 18),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            elided_sub,
        )

        # Inline top-right '+' (Paste URL) and 'x' (Hide) buttons when idle
        if self._drag_state == "idle":
            for btn_name, rect in (("paste", self._paste_btn_rect()), ("close", self._close_btn_rect())):
                is_hov = self._hovered_btn == btn_name
                if is_hov:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor(239, 68, 68, 55) if btn_name == "close" else btn_hover_bg)
                    p.drawEllipse(rect)
                fg = (
                    QColor("#EF4444")
                    if (is_hov and btn_name == "close")
                    else (QColor("#38BDF8") if is_hov else btn_fg)
                )
                p.setPen(QPen(fg, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                bcx, bcy = rect.center().x(), rect.center().y()
                if btn_name == "paste":
                    p.drawLine(QPointF(bcx - 3.5, bcy), QPointF(bcx + 3.5, bcy))
                    p.drawLine(QPointF(bcx, bcy - 3.5), QPointF(bcx, bcy + 3.5))
                else:
                    p.drawLine(QPointF(bcx - 3.2, bcy - 3.2), QPointF(bcx + 3.2, bcy + 3.2))
                    p.drawLine(QPointF(bcx + 3.2, bcy - 3.2), QPointF(bcx - 3.2, bcy + 3.2))

        p.end()
