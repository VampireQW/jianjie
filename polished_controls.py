"""Small raster controls; window shadows never rasterize their foreground children."""
import math

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QCheckBox, QFrame, QGraphicsDropShadowEffect, QLineEdit, QPushButton


def _surface(painter, widget, fill, border=None, radius=8):
    scale = widget.devicePixelRatioF()
    pixels = max(1, math.floor(scale + .5))
    inset = pixels / scale / 2
    rect = QRectF(inset, inset, math.floor(widget.width() * scale) / scale - inset * 2,
                  math.floor(widget.height() * scale) / scale - inset * 2)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setBrush(QColor(fill))
    painter.setPen(QPen(QColor(border), pixels / scale) if border else Qt.NoPen)
    painter.drawRoundedRect(rect, radius, radius)


class CrispLineEdit(QLineEdit):
    def __init__(self, text="", parent=None, pixels=13, padding="9px 14px"):
        super().__init__(text, parent)
        self._pixels = int(round(pixels))
        self._padding = padding
        self._theme = "dark"
        self.setFrame(False)
        self.set_theme("dark")

    def set_theme(self, theme="dark"):
        self._theme = "light" if theme == "light" else "dark"
        if self._theme == "light":
            fg, dis, sel = "#0b0f19", "#94a3b8", "rgba(37,99,235,0.22)"
        else:
            fg, dis, sel = "#f4f6fa", "#7d8594", "#2563eb"
        self.setStyleSheet(
            "QLineEdit{background:transparent;border:none;border-radius:0;"
            f"padding:{self._padding};font-size:{self._pixels}px;color:{fg};"
            f"font-family:'Segoe UI','Microsoft YaHei UI';selection-background-color:{sel};}}"
            "QLineEdit:focus{border:none;}"
            f"QLineEdit:disabled{{color:{dis};}}")
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        if self._theme == "light":
            fill = "#ffffff"
            bd = "#2563eb" if self.hasFocus() else "#cbd5e1"
        else:
            fill = "#101218"
            bd = "#60a5fa" if self.hasFocus() else "#2d313d"
        _surface(painter, self, fill, bd, 8)
        painter.end()
        super().paintEvent(event)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.update()


class SurfaceButton(QPushButton):
    def __init__(self, text, parent=None, variant="secondary", dropdown=False, pixels=11, theme="dark"):
        super().__init__(text, parent)
        self.variant, self.dropdown = variant, dropdown
        self._theme = "light" if theme == "light" else "dark"
        self.setAutoDefault(False)
        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet(f"QPushButton{{background:transparent;border:none;padding:0;"
                          f"font-size:{pixels}px;font-weight:{600 if variant == 'primary' else 500};"
                          f"font-family:'Segoe UI','Microsoft YaHei UI';}}")
        self.setMinimumHeight(30 if variant != "primary" else 52)

    def set_theme(self, theme="dark"):
        self._theme = "light" if theme == "light" else "dark"
        self.update()

    def sizeHint(self):
        self.ensurePolished()
        return QSize(self.fontMetrics().horizontalAdvance(self.text()) + (34 if self.dropdown else 24),
                     52 if self.variant == "primary" else 32)

    def paintEvent(self, event):
        painter = QPainter(self)
        active = self.isDown() or self.isChecked()
        enabled = self.isEnabled()
        is_light = (self._theme == "light")
        border = None
        if self.variant == "primary":
            if is_light:
                fill = "#cbd5e1" if not enabled else "#1e40af" if active else "#1d4ed8" if self.underMouse() else "#2563eb"
                color = "#64748b" if not enabled else "#ffffff"
            else:
                fill = "#262932" if not enabled else "#1d4ed8" if active else "#3b82f6" if self.underMouse() else "#2563eb"
                color = "#717787" if not enabled else "#ffffff"
        elif self.variant in ("link", "tab"):
            if is_light:
                fill = "#e2e8f0" if enabled and (active or self.underMouse()) else "#00000000"
                color = "#94a3b8" if not enabled else "#2563eb" if active or self.underMouse() else "#475569"
            else:
                fill = "#23252c" if enabled and (active or self.underMouse()) else "#00000000"
                color = "#636978" if not enabled else "#93c5fd" if active or self.underMouse() else "#9ea6b6"
        else:
            if is_light:
                fill = "#e2e8f0" if not enabled else "#cbd5e1" if active else "#dbe4f3" if self.underMouse() else "#e6ecf7"
                color = "#94a3b8" if not enabled else "#0b0f19"
                border = "#cbd5e1" if enabled else "#e2e8f0"
            else:
                fill = "#1c1e24" if not enabled else "#2e323d" if active else "#2c303a" if self.underMouse() else "#23252c"
                color = "#636978" if not enabled else "#eef2f8"
                border = "#323642" if enabled else "#242730"
        if self.hasFocus() and enabled:
            border = "#2563eb" if is_light else "#60a5fa"
        _surface(painter, self, fill, border, 8)
        painter.setFont(self.font())
        painter.setPen(QColor(color))
        rect = self.rect().adjusted(10, 0, -24 if self.dropdown else -10, 0)
        painter.drawText(rect, Qt.AlignCenter, self.text())
        if self.dropdown:
            x, y = self.width() - 14, self.height() / 2
            pen = QPen(QColor(color), 1.25, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            painter.setPen(pen)
            painter.drawPolyline(QPolygonF([QPointF(x - 3, y - 1.5), QPointF(x, y + 1.5), QPointF(x + 3, y - 1.5)]))
        if self.variant == "tab" and self.isChecked():
            scale = self.devicePixelRatioF()
            painter.setPen(QPen(QColor("#2563eb" if is_light else "#60a5fa"), 2 / scale))
            y = (math.floor(self.height() * scale) - 1) / scale
            painter.drawLine(QPointF(10, y), QPointF(self.width() - 10, y))


class SurfaceCheckBox(QCheckBox):
    def __init__(self, text="", parent=None, theme="dark"):
        super().__init__(text, parent)
        self._theme = "light" if theme == "light" else "dark"

    def set_theme(self, theme="dark"):
        self._theme = "light" if theme == "light" else "dark"
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        y = (self.height() - 16) / 2
        box = QRectF(.5, y + .5, 15, 15)
        checked, enabled = self.isChecked(), self.isEnabled()
        is_light = (self._theme == "light")
        if is_light:
            fill = "#2563eb" if (enabled and checked) else "#94a3b8" if checked else "#ffffff"
            bd = "#94a3b8"
            fg = "#0b0f19" if enabled else "#94a3b8"
            focus_c = "#2563eb"
        else:
            fill = "#2563eb" if (enabled and checked) else "#2c3240" if checked else "#16181e"
            bd = "#636b7a"
            fg = "#f4f6fa" if enabled else "#787f8e"
            focus_c = "#60a5fa"
        painter.setBrush(QColor(fill))
        painter.setPen(Qt.NoPen if checked else QPen(QColor(bd), 1))
        painter.drawRoundedRect(box, 4, 4)
        if checked:
            painter.setPen(QPen(QColor("#ffffff" if enabled else "#cbd5e1"), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPolyline(QPolygonF([QPointF(4, y + 8), QPointF(7, y + 11), QPointF(12, y + 5)]))
        if self.hasFocus():
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(focus_c), 1.2))
            painter.drawRoundedRect(box.adjusted(-.5, -.5, .5, .5), 4, 4)
        painter.setFont(self.font())
        painter.setPen(QColor(fg))
        painter.drawText(self.rect().adjusted(23, 0, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, self.text())


class _ShadowUnderlay(QFrame):
    def __init__(self, body, owner, radius):
        super().__init__(owner)
        self.body = body
        self._radius = radius
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.NoFocus)
        self.setObjectName("surfaceShadow")
        self._effect = QGraphicsDropShadowEffect(self)
        self._effect.setBlurRadius(26)
        self._effect.setOffset(0, 5)
        self.setGraphicsEffect(self._effect)
        self.set_theme("dark")
        body.installEventFilter(self)
        self.sync()

    def set_theme(self, theme="dark"):
        if theme == "light":
            self.setStyleSheet(f"QFrame#surfaceShadow{{background:#edf2fb;border:none;border-radius:{self._radius}px;}}")
            self._effect.setColor(QColor(36, 54, 108, 62))
        else:
            self.setStyleSheet(f"QFrame#surfaceShadow{{background:#14151a;border:none;border-radius:{self._radius}px;}}")
            self._effect.setColor(QColor(0, 0, 0, 130))

    def sync(self):
        self.setGeometry(self.body.geometry())
        self.setVisible(self.body.isVisible())
        self.stackUnder(self.body)

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Move, QEvent.Resize, QEvent.Show, QEvent.Hide):
            self.sync()
        return False


def crisp_window_shadow(owner, body, radius=10):
    """Keep the soft shadow on a sibling; paint text and strokes at native DPR."""
    body.setGraphicsEffect(None)
    shadow = _ShadowUnderlay(body, owner, radius)
    owner._crisp_shadow = shadow
    return shadow
