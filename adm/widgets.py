"""Custom Qt6 widgets: Azhar breathing badge, IDM segmented chunk bar, table delegate, drop target."""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QLabel, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget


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
    """Floating always-on-top mini Drop Target widget (drag any URL here to download)."""

    url_dropped = Signal(str)

    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setWindowTitle("Azhar DM Drop Target")
        self.setFixedSize(148, 72)
        self.setAcceptDrops(True)
        self.setStyleSheet(
            "background-color: #0F172A; border: 2px dashed #38BDF8; border-radius: 10px;"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        lbl1 = QLabel("↓ Azhar DM")
        lbl1.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl1.setStyleSheet("color: #38BDF8; font-weight: 700; font-size: 13px; border: none;")
        lbl2 = QLabel("Drop link here")
        lbl2.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl2.setStyleSheet("color: #94A3B8; font-size: 11px; border: none;")
        layout.addWidget(lbl1)
        layout.addWidget(lbl2)

    def dragEnterEvent(self, event: Any) -> None:
        if event.mimeData().hasUrls() or event.mimeData().hasText():
            event.acceptProposedAction()

    def dropEvent(self, event: Any) -> None:
        md = event.mimeData()
        url = ""
        if md.hasUrls():
            url = md.urls()[0].toString()
        elif md.hasText():
            url = md.text().strip()
        if url:
            self.url_dropped.emit(url)
            event.acceptProposedAction()
