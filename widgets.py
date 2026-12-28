# -*- coding: utf-8 -*-
"""简截 JianJie for Windows — 小组件：待办 / 日历(2026节假日) / 番茄钟 / 快记 / 剪贴板历史 / 网速。"""
import os
import json
import ctypes
import threading
import time
import winsound
from datetime import date
from ctypes import wintypes
from urllib.parse import urlsplit

from PySide6.QtCore import (Qt, QTimer, QDate, QRect, QRectF, QSize, QPoint, QPointF, QEvent,
                            QObject, QPropertyAnimation, QEasingCurve, Signal, SIGNAL)
from PySide6.QtGui import (QColor, QFont, QGuiApplication, QImage, QImageReader, QKeySequence, QPainter,
                           QPen, QPixmap, QShortcut, QTextCursor)
from PySide6.QtWidgets import (QAbstractButton, QBoxLayout, QButtonGroup, QCalendarWidget, QCheckBox, QDialog, QFrame,
                               QGraphicsDropShadowEffect, QGridLayout, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QPlainTextEdit, QPushButton,
                               QScrollArea, QSizePolicy, QStackedWidget, QTextEdit, QTableView,
                               QToolButton, QVBoxLayout, QWidget, QTextBrowser)

import common as C
import glass_ui as G
import icons
from polished_controls import SurfaceCheckBox

BASE_QSS = """
QWidget{background:#14151a;color:#f4f6fa;font-family:'Segoe UI','Microsoft YaHei UI';}
QLabel{background:transparent;}
QPushButton{background:#23252c;color:#f4f6fa;border:1px solid rgba(255,255,255,24);
border-radius:8px;padding:6px 14px;font-size:12.5px;}
QPushButton:hover{background:#2d303a;}
QLineEdit,QTextEdit{background:#111216;color:#f4f6fa;border:1px solid rgba(255,255,255,30);
border-radius:8px;padding:7px 10px;font-size:13px;}
QListWidget{background:transparent;border:none;font-size:13px;}
QListWidget::item{background:rgba(255,255,255,14);border-radius:8px;margin:3px 0;padding:10px;}
QListWidget::item:selected{background:rgba(37,99,235,120);}
"""   # R332：统一至中性深炭黑曜石暗房体系（#14151a + #23252c + Segoe UI/微软雅黑）


def build_plugin_qss(theme="dark"):
    """R332 统一插件窗浅/暗双主题样式表（消费 glass_ui 令牌；实底不透底、不显乱）。"""
    t = G.tokens("light" if theme == "light" else "dark")
    is_dark = t["is_dark"]
    head_hv = "rgba(255,255,255,16)" if is_dark else "rgba(15,23,42,14)"
    btn_bg = t["choice_bg_css"]
    btn_hv = t["choice_hover_css"]
    btn_pr = "rgba(255,255,255,26)" if is_dark else "#d6e2f8"
    item_hv = "rgba(255,255,255,20)" if is_dark else "rgba(37,99,235,16)"
    item_sel = "rgba(59,130,246,95)" if is_dark else "rgba(37,99,235,34)"
    scroll_hv = "rgba(255,255,255,84)" if is_dark else "rgba(15,23,42,84)"
    return f"""
QFrame#pluginBody {{ background:{t['window_css']}; border-radius:10px;
  border:1px solid {t['group_border_css']}; }}
QLabel {{ background:transparent; color:{t['tx']}; font-family:'Segoe UI','Microsoft YaHei UI'; }}
QToolButton#headBtn {{ background:transparent; border:none; color:{t['tx2']};
  font-size:13px; padding:2px 6px; border-radius:6px; }}
QToolButton#headBtn:hover {{ background:{head_hv}; color:{t['tx']}; }}
QToolButton#headBtn:checked {{ color:{t['accent']}; background:{t['accent_soft_css']}; }}
QPushButton {{ background:{btn_bg}; color:{t['tx']}; border:1px solid {t['group_border_css']};
  border-radius:8px; padding:6px 14px; font-size:12.5px; font-family:'Segoe UI','Microsoft YaHei UI'; }}
QPushButton:hover {{ background:{btn_hv}; }}
QPushButton:pressed {{ background:{btn_pr}; }}
QPushButton#primaryBtn {{ background:{t['btn_primary']}; color:#ffffff; border:none; font-weight:600; }}
QPushButton#primaryBtn:hover {{ background:{t['btn_primary_hover']}; }}
QPushButton#primaryBtn:pressed {{ background:#1d4ed8; }}
QLineEdit, QTextEdit, QPlainTextEdit {{ background:{t['input_bg_css']}; color:{t['tx']};
  border:1px solid {t['input_border_css']}; border-radius:8px; padding:8px 12px;
  font-size:13px; font-family:'Segoe UI','Microsoft YaHei UI';
  selection-background-color:rgba(37,99,235,110); }}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus {{ border:1px solid {t['accent']}; }}
QListWidget {{ background:transparent; border:none; font-size:13px; outline:0; }}
QListWidget::item {{ background:transparent; border-radius:8px; margin:2px 4px; padding:9px 12px;
  color:{t['tx']}; }}
QListWidget::item:hover {{ background:{item_hv}; }}
QListWidget::item:selected {{ background:{item_sel}; color:{t['tx']}; }}
QScrollArea {{ background:transparent; border:none; }}
QScrollBar:vertical {{ background:transparent; width:6px; margin:2px; }}
QScrollBar::handle:vertical {{ background:{t['scroll_handle']}; border-radius:3px; min-height:30px; }}
QScrollBar::handle:vertical:hover {{ background:{scroll_hv}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height:0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background:transparent; }}
{G.tooltip_qss(t['name'])}
"""


PLUGIN_QSS = build_plugin_qss("dark")


class _DragFilter(QObject):
    """R146 统一壳标题栏拖动（各窗不再各写 eventFilter）。"""

    def __init__(self, win):
        super().__init__(win)
        self._win = win
        self._off = None

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.MouseButtonPress and ev.button() == Qt.LeftButton:
            self._off = ev.globalPosition().toPoint() - self._win.frameGeometry().topLeft()
        elif ev.type() == QEvent.MouseMove and self._off is not None:
            self._win.move(ev.globalPosition().toPoint() - self._off)
        elif ev.type() == QEvent.MouseButtonRelease:
            self._off = None
        return False


class _PluginHeaderIconButton(QToolButton):
    """插件窗标题图标钮：悬停换亮色图标，支持浅深双主题与移动事件中重申手型光标。"""

    def __init__(self, name, size, parent=None, checkable=False):
        super().__init__(parent)
        self._icon_name = name
        self._icon_size = size
        self._hovered = False
        self._selected = False
        self._theme = "dark"
        self.setCheckable(checkable)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_Hover, True)
        self.setIconSize(QSize(size, size))
        self._sync_icon()

    def set_theme(self, theme="dark"):
        self._theme = "light" if theme == "light" else "dark"
        self._sync_icon()

    def _sync_icon(self):
        if self._theme == "light":
            color = ("#1d4ed8" if self._hovered else "#2563eb") if self._selected \
                else ("#0f172a" if self._hovered else "#475569")
        else:
            color = ("#93c5fd" if self._hovered else "#60a5fa") if self._selected \
                else ("#eef1f7" if self._hovered else "#9ca3af")
        self._cur = icons.lucide_icon(self._icon_name, color, self._icon_size, sw=1.9)
        self.setIcon(self._cur)

    def set_selected(self, selected):
        self._selected = bool(selected)
        self._sync_icon()

    def enterEvent(self, ev):
        self._hovered = True
        self.setCursor(Qt.PointingHandCursor)
        self._sync_icon()
        super().enterEvent(ev)

    def leaveEvent(self, ev):
        self._hovered = False
        self._sync_icon()
        super().leaveEvent(ev)

    def mouseMoveEvent(self, ev):
        # EdgeResizer 会在顶层窗上切光标；鼠标位于按钮内时重申按钮自己的手型。
        self.setCursor(Qt.PointingHandCursor)
        super().mouseMoveEvent(ev)


class _HoverLucidePushButton(QPushButton):
    """QPushButton 图标钮：QSS 无法改写已着色 QIcon，悬停时直接换亮色图标，支持浅深双主题。"""

    def __init__(self, name, size, parent=None, theme="dark"):
        super().__init__(parent)
        self._ic_name = name
        self._ic_size = size
        self._hovered = False
        self.setIconSize(QSize(size, size))
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_Hover, True)
        self.set_theme(theme)

    def set_theme(self, theme="dark"):
        is_light = (theme == "light")
        self._icon_idle = icons.lucide_icon(self._ic_name, "#475569" if is_light else "#9ca3af", self._ic_size)
        self._icon_hover = icons.lucide_icon(self._ic_name, "#0b0f19" if is_light else "#f4f6fa", self._ic_size)
        self.setIcon(self._icon_hover if self._hovered else self._icon_idle)

    def _set_hovered(self, hovered):
        hovered = bool(hovered)
        if self._hovered == hovered:
            return
        self._hovered = hovered
        self.setIcon(self._icon_hover if hovered else self._icon_idle)
        self.update()

    def event(self, ev):
        # Windows 上浮动窗的 Enter/Hover 顺序会随合成器变化；两种事件及真实
        # MouseMove 都同步状态，避免只收到其中一种时图标/底色仍停在常态。
        t = ev.type()
        if t in (QEvent.Enter, QEvent.HoverEnter, QEvent.HoverMove, QEvent.MouseMove):
            self._set_hovered(True)
            self.setCursor(Qt.PointingHandCursor)
        elif t in (QEvent.Leave, QEvent.HoverLeave):
            self._set_hovered(False)
        return super().event(ev)

    def mouseMoveEvent(self, ev):
        self.setCursor(Qt.PointingHandCursor)
        self._set_hovered(True)
        super().mouseMoveEvent(ev)


class _UtilityWindowStateFilter(QObject):
    def eventFilter(self, win, event):
        if event.type() == QEvent.Show:
            C.ensure_utility_taskbar_entry(win)
        if (event.type() == QEvent.WindowStateChange
                and event.oldState() & Qt.WindowMinimized and not win.isMinimized()
                and (getattr(win, '_pinned', False) or win.windowFlags() & Qt.WindowStaysOnTopHint)):
            QTimer.singleShot(0, lambda: C.set_topmost(win, True))
        return False


def add_minimize_button(win, layout, size=34):
    button = _PluginHeaderIconButton("minus", 16, layout.parentWidget())
    button.setObjectName("windowMinimizeButton")
    button.setFixedSize(size, size)
    button.setToolTip("最小化")
    button.setAccessibleName("最小化")
    button.setStyleSheet(
        "QToolButton#windowMinimizeButton{background:transparent;border:none;padding:0;border-radius:6px;}"
        "QToolButton#windowMinimizeButton:hover{background:rgba(255,255,255,20);}"
        "QToolButton#windowMinimizeButton:pressed{background:rgba(255,255,255,30);}")
    button.clicked.connect(win.showMinimized)
    layout.addWidget(button)
    win.btn_minimize = button
    win.setWindowIcon(C.app_qicon())
    win._utility_state_filter = _UtilityWindowStateFilter(win)
    win.installEventFilter(win._utility_state_filter)
    return button


def apply_plugin_shell_theme(win, theme="dark"):
    """R332 统一刷新 _plugin_shell 标题、副标、阴影与置顶/最小化/关闭三枚标题栏按钮。"""
    theme = "light" if theme == "light" else "dark"
    win._theme = theme
    t = G.tokens(theme)
    is_dark = t["is_dark"]
    if hasattr(win, "_shell_title") and win._shell_title is not None:
        win._shell_title.setStyleSheet(f"color:{t['tx']};font-size:17px;font-weight:700;background:transparent;")
    if hasattr(win, "_shell_sub") and win._shell_sub is not None:
        win._shell_sub.setStyleSheet(f"color:{t['tx3']};font-size:12px;background:transparent;")
    for btn_name in ("_shell_pin", "_shell_close", "btn_minimize"):
        btn = getattr(win, btn_name, None)
        if btn is not None and hasattr(btn, "set_theme"):
            btn.set_theme(theme)
    if hasattr(win, "btn_minimize") and win.btn_minimize is not None:
        hv = "rgba(255,255,255,20)" if is_dark else "rgba(15,23,42,16)"
        pr = "rgba(255,255,255,30)" if is_dark else "rgba(15,23,42,26)"
        win.btn_minimize.setStyleSheet(
            "QToolButton#windowMinimizeButton{background:transparent;border:none;padding:0;border-radius:6px;}"
            f"QToolButton#windowMinimizeButton:hover{{background:{hv};}}"
            f"QToolButton#windowMinimizeButton:pressed{{background:{pr};}}")
    sh = getattr(win, "_shell_shadow", None)
    if sh is not None:
        sh.setColor(QColor(0, 0, 0, 130) if is_dark else QColor(36, 54, 108, 62))


def _plugin_shell(win, title, sub="", on_hide=None, min_size=(280, 240), theme=None):
    """R146/R332 统一独立工具窗壳（支持浅/暗双主题实时切换 + 标题栏/钉×/拖动/Esc/阴影/八向缩放）。"""
    win.setWindowFlags(C.utility_window_flags())
    win.setAttribute(Qt.WA_TranslucentBackground, True)
    win._pinned = False                                       # 钉态真相源（_toggle_pin 翻转）
    resolved_theme = theme if theme in ("light", "dark") else getattr(win, "_theme", "dark")
    win._theme = "light" if resolved_theme == "light" else "dark"
    win.setMinimumSize(*min_size)
    root = QVBoxLayout(win)
    root.setContentsMargins(12, 12, 12, 12)                   # 四边留白给自绘阴影
    body = QFrame(win)
    body.setObjectName("pluginBody")
    sh = QGraphicsDropShadowEffect(win)                       # 无边框窗无系统阴影：自绘提升层次感
    sh.setBlurRadius(26)
    sh.setOffset(0, 4)
    sh.setColor(QColor(0, 0, 0, 130))
    body.setGraphicsEffect(sh)
    win._shell_shadow = sh
    root.addWidget(body)
    bl = QVBoxLayout(body)
    bl.setContentsMargins(12, 6, 12, 10)
    bl.setSpacing(6)

    head = QWidget(body)
    head.setFixedHeight(38)
    hl = QHBoxLayout(head)
    hl.setContentsMargins(4, 0, 0, 0)
    hl.setSpacing(8)
    t = QLabel(title, head)
    hl.addWidget(t)
    sub_lbl = QLabel(sub, head)
    hl.addWidget(sub_lbl)
    hl.addStretch()
    pin = _PluginHeaderIconButton("pin", 14, head, checkable=True)
    pin.setObjectName("headBtn")
    pin.setFixedSize(34, 34)
    pin.setChecked(False)                                     # R150：默认不钉
    pin.setToolTip("置顶：钉在最前 / 再点取消")

    def _toggle_pin(on):
        win._pinned = on
        C.set_topmost(win, on)                                # R150：Win32 换 Z 序句柄不重建零闪烁（原 setWindowFlag+show 必闪）
        pin.set_selected(on)

    pin.toggled.connect(_toggle_pin)
    hl.addWidget(pin)
    add_minimize_button(win, hl)
    x = _PluginHeaderIconButton("x", 16, head)
    x.setObjectName("headBtn")
    x.setFixedSize(34, 34)
    x.setToolTip("关闭（Esc）")
    x.clicked.connect(on_hide or win.close)
    hl.addWidget(x)
    bl.addWidget(head)

    drag = _DragFilter(win)                                   # 标题栏拖动（父子关系保活）
    head.installEventFilter(drag)
    esc = QShortcut(QKeySequence("Esc"), win)                 # Esc 关闭（窗级上下文）
    esc.setContext(Qt.WindowShortcut)
    esc.activated.connect(on_hide or win.close)
    win._shell_body = body
    win._shell_title = t
    win._shell_sub = sub_lbl
    win._shell_pin = pin
    win._shell_close = x
    win._edge_resizer = C.EdgeResizer(win, *min_size)         # 八向缩放（引用保活）
    apply_plugin_shell_theme(win, win._theme)
    return bl, sub_lbl


# ---------- 待办 ----------
class TodoWindow(QWidget):
    """R146 mac 化：统一插件壳，R332 接入浅/暗光学双主题同步；
    勾选框复用 sticky._RowCheck 自绘矢量框（DPR 锐利，与任务清单同源）；
    回车添加（添加钮退役——mac 提醒事项范式，输入即回车）。"""

    def __init__(self, theme="dark"):
        super().__init__(None)
        self._theme = "light" if theme == "light" else "dark"
        self.setWindowTitle(f"{C.APP_NAME} · 待办")
        self.resize(400, 460)
        bl, self.cnt, = _plugin_shell(self, "待办", theme=self._theme)
        self.inp = QLineEdit()
        self.inp.setPlaceholderText("新建待办，回车添加")
        self.inp.returnPressed.connect(self.add)
        bl.addWidget(self.inp)
        self.listw = QListWidget()
        self.listw.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)   # 长文本截断不横滚（提醒事项范式）
        bl.addWidget(self.listw, 1)
        self.items = C.load_todos()
        self.apply_theme(self._theme)
        QTimer.singleShot(50, self.inp.setFocus)

    def apply_theme(self, theme="dark"):
        self._theme = "light" if theme == "light" else "dark"
        apply_plugin_shell_theme(self, self._theme)
        self.setStyleSheet(build_plugin_qss(self._theme))
        self.render()

    def render(self):
        from sticky import _RowCheck                    # R146 自绘矢量勾选框同源（局部 import 防顶层环）
        t = G.tokens(self._theme)
        self.listw.clear()
        n_left = 0
        for i, it in enumerate(self.items):
            w = QWidget()
            w.setFixedHeight(34)           # R146 修复：行不定高会被 QListWidget 布局压成 0 高（首开列表空白）；mac 提醒事项行高统一
            wl = QHBoxLayout(w)
            wl.setContentsMargins(4, 0, 4, 0)
            cb = _RowCheck(w, it.get("done", False))
            cb.toggled.connect(lambda v, ix=i: self.toggle(ix, v))
            lbl = QLabel(it["t"])
            if it.get("done"):
                lbl.setStyleSheet(f"font-size:13px;color:{t['tx3']};text-decoration:line-through;background:transparent;")
            else:
                lbl.setStyleSheet(f"font-size:13px;color:{t['tx']};background:transparent;")
                n_left += 1
            wl.addWidget(cb)
            wl.addWidget(lbl, 1)
            bi = QListWidgetItem()
            bi.setSizeHint(QSize(-1, 34))
            self.listw.addItem(bi)
            self.listw.setItemWidget(bi, w)
        self.cnt.setText(f"剩余 {n_left} 项")
        C.save_todos(self.items)

    def toggle(self, ix, v):
        self.items[ix]["done"] = bool(v)
        self.render()

    def add(self):
        t = self.inp.text().strip()
        if t:
            self.items.insert(0, {"t": t, "done": False})
            self.inp.clear()
            self.render()


# ---------- 日历（2026 法定节假日/调休角标） ----------
class HolidayCalendar(QCalendarWidget):
    """整格自绘：大号数字统一竖向节奏，休/班角标压在数字正下方成组；选中蓝底、
    今日蓝环微蓝底、非本月置灰。支持浅/暗双主题实时切换。"""

    def __init__(self, marks, theme="dark"):
        super().__init__()
        self._marks = marks          # QDate -> (节日名, 是否休)
        self._theme = "light" if theme == "light" else "dark"

    def set_theme(self, theme="dark"):
        self._theme = "light" if theme == "light" else "dark"
        self.updateCells()

    def paintCell(self, painter, rect, date):
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        is_dark = (self._theme == "dark")
        h = self._marks.get(date)
        sel = date == self.selectedDate()
        today = date == QDate.currentDate()
        other = date.month() != self.monthShown()
        body = rect.adjusted(3, 3, -3, -3)     # R90：格子多一分呼吸
        if sel:                              # 选中日：实心宝石蓝圆角底
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#2563eb"))
            painter.drawRoundedRect(body, 8, 8)
        elif today:                          # 今日：蓝描边 + 微蓝底
            painter.setPen(QPen(QColor("#2563eb" if not is_dark else "#3b82f6"), 1.6))
            painter.setBrush(QColor(37, 99, 235, 24 if not is_dark else 38))
            painter.drawRoundedRect(body, 8, 8)
        # 日期数字：全部格子同一竖向节奏（略高于中心），整表对齐不散
        if sel:
            col = QColor("#ffffff")
        elif h and h[1]:
            col = QColor("#f87171" if is_dark else "#dc2626")
        elif h:
            col = QColor("#22d3ee" if is_dark else "#0891b2")
        elif other:
            col = QColor("#565d6e" if is_dark else "#94a3b8")
        elif date.dayOfWeek() >= 6:
            col = QColor("#e08e8e" if is_dark else "#e11d48")
        else:
            col = QColor("#f4f6fa" if is_dark else "#0b0f19")
        f = G.crisp_font(21, QFont.Bold if (bool(h) or sel or today) else QFont.Normal, latin=True)
        painter.setFont(f)
        painter.setPen(col)
        num_top = rect.top() + int(rect.height() * 0.20)
        painter.drawText(QRect(rect.left(), num_top, rect.width(), 30),
                         Qt.AlignCenter, str(date.day()))
        if h:                                # 角标压在数字正下方，与数字成组
            side = 20
            by = min(num_top + 34, rect.bottom() - side - 2)
            badge = QRect(rect.left() + (rect.width() - side) // 2, by, side, side)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#ef4444") if h[1] else QColor("#0891b2"))
            painter.drawRoundedRect(badge, 6, 6)
            painter.setPen(QColor("#ffffff"))
            bf = G.crisp_font(12, QFont.Bold)
            painter.setFont(bf)
            painter.drawText(badge, Qt.AlignCenter, "休" if h[1] else "班")
        painter.restore()


class _CalendarPicker(QFrame):
    """年/月选择面板：显式绘制实色底，透明只保留在圆角外部。"""

    def __init__(self, parent=None, flags=Qt.WindowFlags(), theme="dark"):
        super().__init__(parent, flags)
        self._theme = "light" if theme == "light" else "dark"

    def set_theme(self, theme="dark"):
        self._theme = "light" if theme == "light" else "dark"
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if self._theme == "light":
            painter.setBrush(QColor("#ffffff"))
            painter.setPen(QPen(QColor(58, 80, 138, 42), 1))
        else:
            painter.setBrush(QColor("#1c1e24"))
            painter.setPen(QPen(QColor(255, 255, 255, 22), 1))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 8, 8)


class CalendarWindow(QWidget):
    """R90 重设计 + R332 双主题同步：无边框实底卡片壳、徽章标题栏、钉置顶、×/Esc 关闭。"""

    def __init__(self, theme="dark"):
        super().__init__(None)
        self._theme = "light" if theme == "light" else "dark"
        self.setWindowTitle(f"{C.APP_NAME} · 日历")
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setWindowFlags(C.utility_window_flags())
        self._pinned = False                                  # 钉态真相源（toggle_pin 翻转）
        self.setFixedSize(604, 728)          # 固定尺寸：防止拉大后网格行高被撑爆、角标与数字脱节；R148 +18 全投顶部呼吸
        self._drag_off = None

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)     # 四边留白给自绘阴影
        root.setSpacing(0)
        self.body = QFrame(self)
        self.body.setObjectName("calBody")
        _shadow = QGraphicsDropShadowEffect(self)   # 无边框窗无系统阴影：自绘提升层次感
        _shadow.setBlurRadius(26)
        _shadow.setOffset(0, 5)
        _shadow.setColor(QColor(0, 0, 0, 130))
        self.body.setGraphicsEffect(_shadow)
        root.addWidget(self.body)
        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(12, 8, 12, 10)
        lay.setSpacing(6)

        # 标题栏（拖动把手）：徽章 + 标题 + 副标 + 钉/×
        self.head = QWidget(self.body)
        self.head.setFixedHeight(34)
        self.head.installEventFilter(self)
        hl = QHBoxLayout(self.head)
        hl.setContentsMargins(2, 0, 0, 0)
        hl.setSpacing(8)
        badge = QLabel(self.head)
        badge.setFixedSize(24, 24)
        badge.setAlignment(Qt.AlignCenter)
        self._cal_badge = badge
        hl.addWidget(badge)
        self.title = QLabel("日历", self.head)
        hl.addWidget(self.title)
        self._sub_lbl = QLabel("节假日与调休", self.head)
        hl.addWidget(self._sub_lbl)
        hl.addStretch()
        self.btn_pin = self._head_btn("", "置顶：钉在最前 / 再点取消", checkable=True)
        self.btn_pin.setIconSize(QSize(14, 14))          # 钉图标：与任务清单同款矢量
        self.btn_pin.clicked.connect(self.toggle_pin)
        add_minimize_button(self, hl, 26)
        self.btn_close = self._head_btn("", "关闭（Esc）")
        self.btn_close.setIconSize(QSize(16, 16))
        self.btn_close.clicked.connect(self.close)
        lay.addWidget(self.head)

        self._marks = {}
        for dstr, name, off in C.HOLIDAYS_ALL:
            y, m, d = (int(x) for x in dstr.split("-"))
            self._marks[QDate(y, m, d)] = (name, bool(off))

        # 自绘导航：四个步进按钮保留；年份、月份中间值本身也可点击选择。
        self.cal = HolidayCalendar(self._marks, theme=self._theme)
        self._year_min = self.cal.minimumDate().year()
        self._year_max = self.cal.maximumDate().year()
        self._year_picker_last_start = ((self._year_max - 1) // 12) * 12 + 1
        self.cal.setDateEditEnabled(False)
        self.cal.setGridVisible(False)       # 去网格线：靠留白分隔，去表格感
        self.cal.setVerticalHeaderFormat(QCalendarWidget.NoVerticalHeader)
        self.cal.setNavigationBarVisible(False)
        self.cal.setAutoFillBackground(False)    # R148：cal 壳 autoFill 用 palette Base 填底（offscreen/fusion 下露白版），QSS 管不到，代码级关（R95/R146 同判例）
        _view = self.cal.findChild(QTableView, "qt_calendar_calendarview")
        if _view is not None:
            _vh = _view.verticalHeader()
            _vh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)   # 关 Stretch：表头不再均分
            _vh.setMinimumSectionSize(22)
            _vh.setDefaultSectionSize(87)                    # 模型翻页重置时新行也取此高
            _vh.resizeSection(0, 32)                         # R148：表头行 26→32——星期头上下各 ~10px 呼吸（原矮条与导航行贴死）
            for _r in range(1, 7):
                _vh.resizeSection(_r, 87)                    # 6 个日期行：32+6×87=554≤视口（728 窗高预算内）

        nav = QHBoxLayout()
        nav.setSpacing(2)
        nav.addSpacing(58)                   # 右侧多 今天钮 52+间距6：左侧补等宽，页码标题真居中
        # R137：导航箭头 lucide 化（程序化 chevl 系小窗退役，全窗图标同源 lucide）
        self._nav_arrows = [
            ("chevrons-left", icons.tool_button(None, "上一年", self.cal.showPreviousYear,
                                                color="#a7adbc", w=30, h=30, lucide="chevrons-left")),
            ("chevron-left", icons.tool_button(None, "上一月", self.cal.showPreviousMonth,
                                               color="#a7adbc", w=30, h=30, lucide="chevron-left")),
            ("chevron-right", icons.tool_button(None, "下一月", self.cal.showNextMonth,
                                                color="#a7adbc", w=30, h=30, lucide="chevron-right")),
            ("chevrons-right", icons.tool_button(None, "下一年", self.cal.showNextYear,
                                                 color="#a7adbc", w=30, h=30, lucide="chevrons-right")),
        ]
        nav.addWidget(self._nav_arrows[0][1])
        nav.addWidget(self._nav_arrows[1][1])
        self.page_lbl = QWidget(self.body)
        self.page_lbl.setFixedHeight(30)
        self.page_lbl.setStyleSheet("background:transparent;font-size:16px;")
        _page_lay = QHBoxLayout(self.page_lbl)
        _page_lay.setContentsMargins(0, 0, 0, 0)
        _page_lay.setSpacing(3)
        _page_lay.addStretch(1)
        self.year_btn = QPushButton("", self.page_lbl)
        self.year_btn.setObjectName("calYearPicker")
        self.year_btn.setToolTip("选择年份")
        self.year_btn.setCursor(Qt.PointingHandCursor)
        self.year_btn.setFixedHeight(28)
        self.year_btn.clicked.connect(self._open_year_picker)
        _page_lay.addWidget(self.year_btn)
        self.month_btn = QPushButton("", self.page_lbl)
        self.month_btn.setObjectName("calMonthPicker")
        self.month_btn.setToolTip("选择月份")
        self.month_btn.setCursor(Qt.PointingHandCursor)
        self.month_btn.setFixedHeight(28)
        self.month_btn.clicked.connect(self._open_month_picker)
        _page_lay.addWidget(self.month_btn)
        _page_lay.addStretch(1)
        self._year_picker = None
        self._month_picker = None
        self._year_picker_start = 1
        nav.addWidget(self.page_lbl, 1)
        nav.addWidget(self._nav_arrows[2][1])
        nav.addWidget(self._nav_arrows[3][1])
        nav.addSpacing(6)
        self.today_btn = QPushButton("今天", self.body)
        self.today_btn.setFixedSize(52, 30)
        self.today_btn.setToolTip("回到今天")
        self.today_btn.setCursor(Qt.PointingHandCursor)
        self.today_btn.clicked.connect(self._go_today)
        nav.addWidget(self.today_btn)
        lay.addLayout(nav)
        lay.addSpacing(8)     # R148：导航↔星期头呼吸位

        lay.addWidget(self.cal, 1)
        self.info = QLabel("")
        lay.addWidget(self.info)
        self._leg_lbl = QLabel("红「休」= 法定节假日　·　青「班」= 调休上班日　·　点日期看节日名称")
        lay.addWidget(self._leg_lbl)
        self.cal.clicked.connect(self._show_day)
        self.cal.currentPageChanged.connect(self._sync_page)
        self.apply_theme(self._theme)
        self._sync_page(self.cal.yearShown(), self.cal.monthShown())
        self._show_day(date.today())

    def apply_theme(self, theme="dark"):
        self._theme = "light" if theme == "light" else "dark"
        t = G.tokens(self._theme)
        is_dark = t["is_dark"]
        hv = "rgba(255,255,255,22)" if is_dark else "rgba(15,23,42,16)"
        pr = "rgba(255,255,255,32)" if is_dark else "rgba(15,23,42,24)"
        chk_bg = "rgba(59,130,246,32)" if is_dark else "rgba(37,99,235,24)"
        self._cal_badge.setStyleSheet(
            f"background:rgba(14,165,233,{46 if is_dark else 28}); border-radius:7px;"
        )
        self._cal_badge.setPixmap(icons.lucide("calendar-days", "#38bdf8" if is_dark else "#0284c7", 14, sw=2.0))
        self.title.setStyleSheet(f"color:{t['tx']}; font-size:14.5px; font-weight:700; background:transparent;")
        self._sub_lbl.setStyleSheet(f"color:{t['tx3']}; font-size:11px; background:transparent;")
        self.btn_close.setIcon(icons.lucide_icon("x", t["tx2"], 16))
        if hasattr(self, "btn_minimize") and self.btn_minimize is not None:
            self.btn_minimize.setStyleSheet(
                "QToolButton#windowMinimizeButton{background:transparent;border:none;padding:0;border-radius:6px;}"
                f"QToolButton#windowMinimizeButton:hover{{background:{hv};}}"
                f"QToolButton#windowMinimizeButton:pressed{{background:{pr};}}"
            )
            if hasattr(self.btn_minimize, "set_theme"):
                self.btn_minimize.set_theme(self._theme)
            else:
                self.btn_minimize.setIcon(icons.lucide_icon("minus", t["tx2"], 16))
        self._sync_pin_icon(self._pinned)
        eff = self.body.graphicsEffect()
        if isinstance(eff, QGraphicsDropShadowEffect):
            eff.setColor(QColor(0, 0, 0, 130) if is_dark else QColor(36, 54, 108, 62))
        self.setStyleSheet(f"""
        QFrame#calBody {{ background:{t['window_css']}; border-radius:10px;
          border:1px solid {t['group_border_css']}; }}
        QLabel {{ background:transparent; color:{t['tx']}; font-family:'Segoe UI','Microsoft YaHei UI'; }}
        QToolButton {{ background:transparent; border:none; color:{t['tx2']};
          font-size:13px; padding:2px 6px; border-radius:6px; }}
        QToolButton:hover {{ background:{hv}; color:{t['tx']}; }}
        QToolButton:checked {{ color:{t['accent']}; background:{chk_bg}; }}
        QCalendarWidget QAbstractItemView{{background:transparent;outline:0;
          selection-background-color:transparent;font-family:'Segoe UI','Microsoft YaHei UI';}}
        QCalendarWidget #qt_calendar_calendarview::item,
        QCalendarWidget #qt_calendar_calendarview::item:selected{{background:transparent;}}
        {G.tooltip_qss(t['name'])}
        """)
        for ic_name, btn in self._nav_arrows:
            btn.setIcon(icons.lucide_icon(ic_name, t["tx2"], 15))
            btn.setStyleSheet(
                "QToolButton{background:transparent;border:none;border-radius:7px;padding:0;}"
                f"QToolButton:hover{{background:{hv};}}"
                f"QToolButton:pressed{{background:{pr};}}"
            )
        picker_qss = (
            f"QPushButton{{background:transparent;color:{t['tx']};border:none;"
            f"border-radius:7px;padding:0 6px;font-size:16px;font-weight:700;"
            f"font-family:'Segoe UI','Microsoft YaHei UI';}}"
            f"QPushButton:hover{{background:{hv};color:{t['tx']};}}"
            f"QPushButton:pressed{{background:{t['btn_primary']};color:#ffffff;}}"
        )
        self.year_btn.setStyleSheet(picker_qss)
        self.month_btn.setStyleSheet(picker_qss)
        today_bg = "rgba(59,130,246,36)" if is_dark else "rgba(37,99,235,24)"
        today_fg = "#93c5fd" if is_dark else "#1d4ed8"
        self.today_btn.setStyleSheet(
            f"QPushButton{{background:{today_bg};color:{today_fg};border:none;"
            f"border-radius:7px;font-size:12px;font-weight:600;}}"
            f"QPushButton:hover{{background:{t['btn_primary']};color:#ffffff;}}"
            f"QPushButton:pressed{{background:{t['btn_primary_hover']};color:#ffffff;}}"
        )
        self.info.setStyleSheet(f"color:{t['tx']};font-size:13px;font-weight:500;background:transparent;border:none;")
        self._leg_lbl.setStyleSheet(f"color:{t['tx3']};font-size:11px;background:transparent;border:none;")
        self.cal.set_theme(self._theme)
        self._style_header()
        for picker in (self._year_picker, self._month_picker):
            if picker is not None:
                self._style_calendar_picker(picker)

    def _head_btn(self, text, tip, checkable=False):
        b = QToolButton(self.head)
        b.setText(text)
        b.setToolTip(tip)
        b.setCheckable(checkable)
        b.setFixedSize(26, 26)
        b.setCursor(Qt.PointingHandCursor)
        self.head.layout().addWidget(b)
        return b

    def _sync_pin_icon(self, on):
        """钉选中=蓝图标，未选=次文本灰图标；checked 与置顶标志同源（同任务清单 R88）。"""
        t = G.tokens(getattr(self, "_theme", "dark"))
        self.btn_pin.setChecked(on)
        self.btn_pin.setIcon(icons.lucide_icon("pin", t["accent"] if on else t["tx2"], 14))

    def toggle_pin(self):
        on = not self._pinned
        self._pinned = on
        C.set_topmost(self, on)                    # R150：Win32 换 Z 序句柄不重建零闪烁（原 setWindowFlag+show 必闪，用户点名）
        self._sync_pin_icon(on)

    def _style_calendar_picker(self, popup):
        t = G.tokens(self._theme)
        is_dark = t["is_dark"]
        bg = "#1c1e24" if is_dark else "#ffffff"
        bd = "rgba(255,255,255,22)" if is_dark else "rgba(58,80,138,42)"
        hv = "rgba(255,255,255,18)" if is_dark else "rgba(15,23,42,14)"
        popup.set_theme(self._theme)
        popup.setStyleSheet(f"""
        QFrame#calPicker {{ background:{bg}; border:1px solid {bd}; border-radius:8px; }}
        QLabel {{ background:transparent; color:{t['tx2']}; font-family:'Segoe UI','Microsoft YaHei UI';
          font-size:12px; font-weight:600; }}
        QToolButton#calPickerNav {{ background:transparent; color:{t['tx2']}; border:none;
          border-radius:6px; min-width:28px; max-width:28px; min-height:28px; max-height:28px; }}
        QToolButton#calPickerNav:hover {{ background:{hv}; color:{t['tx']}; }}
        QToolButton#calPickerCell {{ background:transparent; color:{t['tx']}; border:none;
          border-radius:6px; min-width:46px; max-width:46px; min-height:32px; max-height:32px;
          padding:0 3px; font-family:'Segoe UI','Microsoft YaHei UI'; font-size:12px; }}
        QToolButton#calPickerCell:hover {{ background:{hv}; color:{t['tx']}; }}
        QToolButton#calPickerCell:checked {{ background:{t['btn_primary']}; color:#ffffff; font-weight:600; }}
        QToolButton#calPickerCell:disabled {{ color:{t['tx3']}; }}
        """)
        if popup is self._year_picker and hasattr(self, "_year_picker_prev"):
            self._year_picker_prev.setIcon(icons.lucide_icon("chevron-left", t["tx2"], 14))
            self._year_picker_next.setIcon(icons.lucide_icon("chevron-right", t["tx2"], 14))

    def _new_calendar_picker(self):
        popup = _CalendarPicker(self, Qt.Popup | Qt.FramelessWindowHint, theme=self._theme)
        popup.setObjectName("calPicker")
        popup.setAttribute(Qt.WA_TranslucentBackground, True)  # 仅供圆角外轮廓透明；面板内容使用实色底
        self._style_calendar_picker(popup)
        return popup

    def _picker_header(self, popup, title, arrows=False):
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        if arrows:
            prev = QToolButton(popup)
            prev.setObjectName("calPickerNav")
            prev.setIcon(icons.lucide_icon("chevron-left", "#9ca3af", 14))
            prev.setIconSize(QSize(14, 14))
            prev.setCursor(Qt.PointingHandCursor)
            row.addWidget(prev)
        label = QLabel(title, popup)
        label.setObjectName("calPickerTitle")
        label.setAlignment(Qt.AlignCenter)
        row.addWidget(label, 1)
        if arrows:
            nxt = QToolButton(popup)
            nxt.setObjectName("calPickerNav")
            nxt.setIcon(icons.lucide_icon("chevron-right", "#9ca3af", 14))
            nxt.setIconSize(QSize(14, 14))
            nxt.setCursor(Qt.PointingHandCursor)
            row.addWidget(nxt)
            return row, label, prev, nxt
        return row, label, None, None

    def _create_year_picker(self):
        popup = self._new_calendar_picker()
        layout = QVBoxLayout(popup)
        layout.setContentsMargins(9, 8, 9, 9)
        layout.setSpacing(7)
        header, label, prev, nxt = self._picker_header(popup, "", arrows=True)
        layout.addLayout(header)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(4)
        grid.setVerticalSpacing(4)
        buttons = []
        for i in range(12):
            button = QToolButton(popup)
            button.setObjectName("calPickerCell")
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda _=False, index=i: self._select_picker_year(index))
            grid.addWidget(button, i // 4, i % 4)
            buttons.append(button)
        layout.addLayout(grid)
        prev.clicked.connect(lambda: self._shift_year_picker(-12))
        nxt.clicked.connect(lambda: self._shift_year_picker(12))
        self._year_picker = popup
        self._year_picker_title = label
        self._year_picker_prev = prev
        self._year_picker_next = nxt
        self._year_picker_buttons = buttons
        return popup

    def _refresh_year_picker(self):
        if self._year_picker is None:
            return
        start = self._year_picker_start
        end = min(start + 11, self._year_max)
        self._year_picker_title.setText(f"{start} — {end}")
        current = self.cal.yearShown()
        for i, button in enumerate(self._year_picker_buttons):
            year = start + i
            valid = self._year_min <= year <= self._year_max
            button.setText(str(year) if valid else "")
            button.setEnabled(valid)
            button.setChecked(year == current)
        self._year_picker_prev.setEnabled(start > self._year_min)
        self._year_picker_next.setEnabled(start < self._year_picker_last_start)

    def _shift_year_picker(self, delta):
        self._year_picker_start = max(self._year_min, min(
            self._year_picker_last_start, self._year_picker_start + delta))
        self._refresh_year_picker()

    def _create_month_picker(self):
        popup = self._new_calendar_picker()
        layout = QVBoxLayout(popup)
        layout.setContentsMargins(9, 8, 9, 9)
        layout.setSpacing(7)
        header, label, _, _ = self._picker_header(popup, "选择月份")
        layout.addLayout(header)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(4)
        grid.setVerticalSpacing(4)
        buttons = []
        for i in range(12):
            month = i + 1
            button = QToolButton(popup)
            button.setObjectName("calPickerCell")
            button.setText(f"{month} 月")
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda _=False, value=month: self._select_picker_month(value))
            grid.addWidget(button, i // 4, i % 4)
            buttons.append(button)
        layout.addLayout(grid)
        self._month_picker = popup
        self._month_picker_buttons = buttons
        return popup

    def _position_picker(self, popup, anchor):
        popup.adjustSize()
        anchor_top = anchor.mapToGlobal(QPoint(0, 0))
        anchor_bottom = anchor.mapToGlobal(QPoint(0, anchor.height()))
        x, y = anchor_top.x(), anchor_bottom.y() + 5
        screen = QGuiApplication.screenAt(anchor.mapToGlobal(anchor.rect().center()))
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            x = max(area.left(), min(x, area.right() - popup.width() + 1))
            if y + popup.height() > area.bottom() + 1:
                y = anchor_top.y() - popup.height() - 5
            y = max(area.top(), min(y, area.bottom() - popup.height() + 1))
        popup.move(x, y)
        popup.show()
        popup.raise_()
        popup.activateWindow()

    def _open_year_picker(self):
        if self._month_picker is not None:
            self._month_picker.hide()
        if self._year_picker is None:
            self._create_year_picker()
        year = self.cal.yearShown()
        self._year_picker_start = max(self._year_min, ((year - 1) // 12) * 12 + 1)
        self._refresh_year_picker()
        self._position_picker(self._year_picker, self.year_btn)

    def _open_month_picker(self):
        if self._year_picker is not None:
            self._year_picker.hide()
        if self._month_picker is None:
            self._create_month_picker()
        month = self.cal.monthShown()
        for i, button in enumerate(self._month_picker_buttons, start=1):
            button.setChecked(i == month)
        self._position_picker(self._month_picker, self.month_btn)

    def _select_picker_year(self, index):
        year = self._year_picker_start + index
        if self._year_min <= year <= self._year_max:
            self._year_picker.hide()
            self.cal.setCurrentPage(year, self.cal.monthShown())

    def _select_picker_month(self, month):
        self._month_picker.hide()
        self.cal.setCurrentPage(self.cal.yearShown(), month)

    def eventFilter(self, obj, ev):
        if obj is self.head:                         # 标题栏拖动（同任务清单）
            t = ev.type()
            if t == QEvent.MouseButtonPress and ev.button() == Qt.LeftButton:
                self._drag_off = ev.globalPosition().toPoint() - self.frameGeometry().topLeft()
                return True
            if t == QEvent.MouseMove and self._drag_off is not None:
                self.move(ev.globalPosition().toPoint() - self._drag_off)
                return True
            if t == QEvent.MouseButtonRelease and self._drag_off is not None:
                self._drag_off = None
                return True
        return super().eventFilter(obj, ev)

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key_Escape:
            self.close()                             # 无边框窗：Esc 即关
            return
        super().keyPressEvent(ev)

    def _sync_page(self, y, m):
        self.year_btn.setText(f"{y} 年  ▾")
        self.month_btn.setText(f"{m} 月  ▾")
        self._refresh_year_picker()
        if self._month_picker is not None:
            for i, button in enumerate(self._month_picker_buttons, start=1):
                button.setChecked(i == m)
        if y not in C.HOL_YEARS:
            if y > QDate.currentDate().year():
                self.info.setText(f"{y} 年放假安排暂未公布 · 公布后随版本更新")
            else:
                self.info.setText(f"{y} 年节假日与调休数据未收录")

    def _go_today(self):
        t = QDate.currentDate()
        self.cal.setSelectedDate(t)
        self.cal.setCurrentPage(t.year(), t.month())
        self._show_day(date.today())

    def _style_header(self):
        from PySide6.QtGui import QTextCharFormat
        is_dark = (getattr(self, "_theme", "dark") == "dark")
        wknd_c = "#e08e8e" if is_dark else "#e11d48"
        wkdy_c = "#9aa1b3" if is_dark else "#475569"
        for dow, weekend in ((Qt.Monday, False), (Qt.Tuesday, False), (Qt.Wednesday, False),
                             (Qt.Thursday, False), (Qt.Friday, False), (Qt.Saturday, True),
                             (Qt.Sunday, True)):
            hf = QTextCharFormat()
            hf.setForeground(QColor(wknd_c if weekend else wkdy_c))
            hf.setFontPointSize(11)
            self.cal.setWeekdayTextFormat(dow, hf)

    def _show_day(self, d):
        if not isinstance(d, QDate):          # 兼容 python date（.year 是属性）与 QDate（.year() 方法）
            d = QDate(d.year, d.month, d.day)
        key = f"{d.year():04d}-{d.month():02d}-{d.day():02d}"
        h = C.HOL_MAP.get(key)
        if h:
            tag = "休" if h[2] else "班（调休上班）"
            self.info.setText(f"{key} · {h[1]} · {tag}")
        else:
            self.info.setText(f"{key} · 普通日期")


# ---------- 全局基准：模态卡片对话（R91，MASTER §4 模态卡片） ----------
class CardDialog(QDialog):
    """无边框光学模态对话壳：徽章标题栏（兼拖动把手）＋ ×/Esc 关闭，支持浅/深光学双主题同步。"""

    def __init__(self, glyph, title, subtitle="", on_top=True, parent=None, theme="dark"):
        super().__init__(parent)
        self.setWindowTitle(f"{C.APP_NAME} · {title}")
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setWindowFlags(C.utility_window_flags(on_top))
        self._drag_off = None
        self._glyph = glyph
        self._theme = "light" if theme == "light" else "dark"
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)     # 四边留白给自绘阴影
        root.setSpacing(0)
        self.body = QFrame(self)
        self.body.setObjectName("cardBody")
        _shadow = QGraphicsDropShadowEffect(self)
        _shadow.setBlurRadius(26)
        _shadow.setOffset(0, 5)
        _shadow.setColor(QColor(0, 0, 0, 130))
        self.body.setGraphicsEffect(_shadow)
        root.addWidget(self.body)
        bl = QVBoxLayout(self.body)
        bl.setContentsMargins(14, 10, 14, 14)
        bl.setSpacing(10)
        # 标题栏（拖动把手）：徽章 + 标题 + 副标 + ×
        self.head = QWidget(self.body)
        self.head.setFixedHeight(34)
        self.head.installEventFilter(self)
        hl = QHBoxLayout(self.head)
        hl.setContentsMargins(2, 0, 0, 0)
        hl.setSpacing(8)
        self._badge = QLabel(self.head)
        self._badge.setFixedSize(26, 26)
        self._badge.setAlignment(Qt.AlignCenter)
        hl.addWidget(self._badge)
        self.title = QLabel(title, self.head)
        hl.addWidget(self.title)
        self._sub_lbl = None
        if subtitle:
            self._sub_lbl = QLabel(subtitle, self.head)
            hl.addWidget(self._sub_lbl)
        hl.addStretch()
        add_minimize_button(self, hl, 26)
        self._close_btn = QToolButton(self.head)
        self._close_btn.setIconSize(QSize(16, 16))
        self._close_btn.setToolTip("关闭（Esc）")
        self._close_btn.setFixedSize(26, 26)
        self._close_btn.setCursor(Qt.PointingHandCursor)
        self._close_btn.clicked.connect(self.reject)
        hl.addWidget(self._close_btn)
        bl.addWidget(self.head)
        self.content_lay = QVBoxLayout()
        self.content_lay.setSpacing(8)
        bl.addLayout(self.content_lay, 1)
        self._card_base_qss = ""
        self.apply_theme(self._theme)

    def _build_card_qss(self, theme):
        t = G.tokens(theme)
        is_dark = t["is_dark"]
        btn_bg = "rgba(255,255,255,14)" if is_dark else "#e6ecf7"
        btn_hv = "rgba(255,255,255,24)" if is_dark else "#d8e1f0"
        tb_hv = "rgba(255,255,255,22)" if is_dark else "rgba(15,23,42,16)"
        return f"""
        QFrame#cardBody {{ background:{t['window_css']}; border-radius:10px;
          border:1px solid {t['group_border_css']}; }}
        QLabel {{ background:transparent; color:{t['tx']}; font-size:13px;
          font-family:'Segoe UI','Microsoft YaHei UI'; }}
        QToolButton {{ background:transparent; border:none; color:{t['tx2']};
          font-size:13px; padding:2px 6px; border-radius:6px; }}
        QToolButton:hover {{ background:{tb_hv}; color:{t['tx']}; }}
        QPushButton {{ background:{btn_bg}; border:none; border-radius:8px;
          color:{t['tx']}; padding:7px 16px; font-size:12px;
          font-family:'Segoe UI','Microsoft YaHei UI'; }}
        QPushButton:hover {{ background:{btn_hv}; }}
        QPushButton#primary {{ background:{t['btn_primary']}; color:#ffffff; font-weight:600; }}
        QPushButton#primary:hover {{ background:{t['btn_primary_hover']}; }}
        QPlainTextEdit, QLineEdit {{ background:{t['input_bg_css']};
          border:1px solid {t['input_border_css']}; border-radius:8px; color:{t['tx']};
          padding:7px 10px; font-size:13px; font-family:'Segoe UI','Microsoft YaHei UI';
          selection-background-color:rgba(37,99,235,100); }}
        QPlainTextEdit:focus, QLineEdit:focus {{ border-color:{t['accent']}; }}
        {G.tooltip_qss(t['name'])}
        """

    def apply_theme(self, theme="dark"):
        self._theme = "light" if theme == "light" else "dark"
        t = G.tokens(self._theme)
        is_dark = t["is_dark"]
        _ic_map = {"设": ("settings", "#2563eb"), "传": ("smartphone", "#2563eb"),
                   "位": ("toast-position", "#2563eb"), "键": ("keyboard", "#6366f1"),
                   "码": ("qr-code", "#0891b2"), "存": ("folder", "#2563eb"),
                   "投": ("airplay", "#4f46e5"), "剪": ("film", "#ea580c"),
                   "文": ("scan-text", "#d97706"), "历": ("history", "#6366f1"),
                   "表": ("table", "#059669"), "盾": ("shield", "#2563eb")}
        _ic_spec = _ic_map.get(self._glyph)
        if _ic_spec:
            _bc = QColor(_ic_spec[1])
            self._badge.setStyleSheet(
                f"background:rgba({_bc.red()},{_bc.green()},{_bc.blue()},{46 if is_dark else 28}); border-radius:7px;")
            self._badge.setPixmap(icons.lucide(_ic_spec[0], "#60a5fa" if is_dark else _ic_spec[1], 14, sw=2.0))
        else:
            self._badge.setText(self._glyph)
            self._badge.setStyleSheet(
                "background:qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #60a5fa, stop:1 #2563eb);"
                " color:#ffffff; font-size:11px; font-weight:700; border-radius:7px;")
        self.title.setStyleSheet(f"color:{t['tx']}; font-size:15px; font-weight:700; background:transparent;")
        if self._sub_lbl is not None:
            self._sub_lbl.setStyleSheet(f"color:{t['tx3']}; font-size:11px; background:transparent;")
        self._close_btn.setIcon(icons.lucide_icon("x", t["tx2"], 16, sw=1.9))
        if hasattr(self, "btn_minimize") and self.btn_minimize is not None:
            hv = "rgba(255,255,255,20)" if is_dark else "rgba(15,23,42,16)"
            pr = "rgba(255,255,255,30)" if is_dark else "rgba(15,23,42,26)"
            self.btn_minimize.setStyleSheet(
                "QToolButton#windowMinimizeButton{background:transparent;border:none;padding:0;border-radius:6px;}"
                f"QToolButton#windowMinimizeButton:hover{{background:{hv};}}"
                f"QToolButton#windowMinimizeButton:pressed{{background:{pr};}}")
            if hasattr(self.btn_minimize, "set_theme"):
                self.btn_minimize.set_theme(self._theme)
            else:
                self.btn_minimize.setIcon(icons.lucide_icon("minus", t["tx2"], 16, sw=1.9))
        eff = self.body.graphicsEffect()
        if isinstance(eff, QGraphicsDropShadowEffect):
            eff.setColor(QColor(0, 0, 0, 130) if is_dark else QColor(36, 54, 108, 62))
        if hasattr(self, "_crisp_shadow") and hasattr(self._crisp_shadow, "set_theme"):
            self._crisp_shadow.set_theme(self._theme)
        self._card_base_qss = self._build_card_qss(self._theme)
        self.setStyleSheet(self._card_base_qss)

    def eventFilter(self, obj, ev):
        if obj is self.head:                         # 标题栏拖动（同插件窗）
            t = ev.type()
            if t == QEvent.MouseButtonPress and ev.button() == Qt.LeftButton:
                self._drag_off = ev.globalPosition().toPoint() - self.frameGeometry().topLeft()
                return True
            if t == QEvent.MouseMove and self._drag_off is not None:
                self.move(ev.globalPosition().toPoint() - self._drag_off)
                return True
            if t == QEvent.MouseButtonRelease and self._drag_off is not None:
                self._drag_off = None
                return True
        return super().eventFilter(obj, ev)

    def showEvent(self, ev):
        super().showEvent(ev)
        app = QGuiApplication.instance()
        if app is not None and app.platformName().lower() == "offscreen":
            self.setWindowOpacity(1.0)
            return
        if getattr(self, "_fade_anim", None) is None:
            self._fade_anim = QPropertyAnimation(self, b"windowOpacity", self)
            self._fade_anim.setDuration(120)
            self._fade_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._fade_anim.stop()
        self.setWindowOpacity(0.0)
        self._fade_anim.setStartValue(0.0)
        self._fade_anim.setEndValue(1.0)
        self._fade_anim.start()

    def hideEvent(self, ev):
        anim = getattr(self, "_fade_anim", None)
        if anim is not None:
            anim.stop()
        self.setWindowOpacity(1.0)
        super().hideEvent(ev)

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key_Escape:
            self.reject()                            # 无边框窗：Esc 即关
            return
        super().keyPressEvent(ev)


class ToastPositionDialog(CardDialog):
    positionSelected = Signal(str)

    def __init__(self, corner, parent=None, theme="dark"):
        super().__init__("位", "提示位置", parent=parent, theme=theme)
        self.setFixedWidth(360)
        self._desc_lbl = QLabel("选择提示出现的位置，点击后立即保存。", self.body)
        self._desc_lbl.setWordWrap(True)
        self.content_lay.addWidget(self._desc_lbl)
        grid = QGridLayout()
        grid.setSpacing(8)
        self.buttons = {}
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        arrows = ("↖", "↗", "↙", "↘")
        for index, (key, label) in enumerate(C.TOAST_CORNERS):
            button = QPushButton(f"{arrows[index]}  {label}", self.body)
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.setMinimumHeight(54)
            button.setCursor(Qt.PointingHandCursor)
            button.setAccessibleName(label)
            button.clicked.connect(lambda _=False, value=key: self.positionSelected.emit(value))
            self.group.addButton(button)
            self.buttons[key] = button
            grid.addWidget(button, index // 2, index % 2)
        self.content_lay.addLayout(grid)
        self.info = QLabel("文字提示与截图完成卡片使用同一位置。", self.body)
        self.info.setWordWrap(True)
        self.content_lay.addWidget(self.info)
        footer = QHBoxLayout()
        footer.addStretch()
        done = QPushButton("完成", self.body)
        done.setObjectName("primary")
        done.setAutoDefault(False)
        done.setCursor(Qt.PointingHandCursor)
        done.clicked.connect(self.accept)
        footer.addWidget(done)
        self.content_lay.addLayout(footer)
        self.set_corner(corner)
        self.apply_theme(self._theme)

    def apply_theme(self, theme="dark"):
        super().apply_theme(theme)
        if not hasattr(self, "buttons"):
            return
        t = G.tokens(self._theme)
        self._desc_lbl.setStyleSheet(f"color:{t['tx2']};font-size:12px;background:transparent;")
        self.info.setStyleSheet(f"color:{t['tx2']};font-size:11px;background:transparent;")
        btn_qss = (
            f"QPushButton{{background:{t['input_bg_css']};color:{t['tx']};"
            f"border:1px solid {t['input_border_css']};border-radius:8px;font-size:13px;font-weight:500;}}"
            f"QPushButton:hover{{border-color:{t['accent']};}}"
            f"QPushButton:checked{{background:{t['btn_primary']};color:#ffffff;"
            f"border-color:{t['btn_primary']};font-weight:600;}}"
            f"QPushButton:checked:hover{{background:{t['btn_primary_hover']};}}"
            f"QPushButton:focus{{border:1.5px solid {t['accent']};}}"
        )
        for button in self.buttons.values():
            button.setStyleSheet(btn_qss)

    def set_corner(self, corner):
        self.buttons.get(corner, self.buttons["bottom_right"]).setChecked(True)


class _PhoneReceiveSwitch(QAbstractButton):
    def __init__(self, parent, theme="dark"):
        super().__init__(parent)
        self._theme = "light" if theme == "light" else "dark"
        self.setCheckable(True)
        self.setFixedSize(48, 30)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName("接收手机图片")
        self.setToolTip("开启后常驻接收；关闭设置窗口不会停止接收")

    def set_theme(self, theme="dark"):
        self._theme = "light" if theme == "light" else "dark"
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        is_dark = (self._theme == "dark")
        checked = self.isChecked()
        track = QColor("#2563eb" if not is_dark else "#3b82f6") if checked else QColor("#cbd5e1" if not is_dark else "#2d3344")
        painter.setPen(Qt.NoPen)
        painter.setBrush(track)
        painter.drawRoundedRect(QRectF(4, 4, 40, 22), 11, 11)
        painter.setBrush(QColor("#ffffff"))
        painter.drawEllipse(QRectF(24 if checked else 6, 6, 18, 18))
        if self.hasFocus():
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor("#60a5fa"), 1.6))
            painter.drawRoundedRect(QRectF(1.5, 1.5, 45, 27), 12.5, 12.5)


class _MonitorCornerChoice(QPushButton):
    """R318 迷你显示器图形化 Toast 方位选择器（对齐 Demo，浅深双主题自动同步）。"""

    def __init__(self, corner_key, label, parent=None, theme="light"):
        super().__init__(label, parent)
        self.corner_key = corner_key
        self._label_text = label
        self._theme = "light" if theme == "light" else "dark"
        self.setCheckable(True)
        self.setAutoDefault(False)
        self.setFixedHeight(74)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        self.setAccessibleName(label)

    def set_theme(self, theme="light"):
        self._theme = "light" if theme == "light" else "dark"
        self.update()

    def enterEvent(self, e):
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, ev):
        t = G.tokens(self._theme)
        checked = self.isChecked()
        hovered = self.underMouse()
        dpr = self.devicePixelRatioF()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)

        fill = t["accent_soft_q"] if checked else (
            QColor(t["choice_hover_css"]) if hovered else QColor(t["choice_bg_css"]))
        bd = QColor(t["accent"]) if checked else (
            t["card_border_hover"] if hovered else t["card_border_frost"])
        G.paint_crisp_rect(p, r, 10, fill, border=bd, dpr=dpr)

        mw, mh = 42.0, 27.0
        mx = round(r.center().x() - mw / 2)
        my = round(r.top() + 10.0)
        mon = QRectF(mx, my, mw, mh)
        p.setPen(QPen(QColor(t["accent"] if checked else t["tx2"]), 1.4))
        p.setBrush(QColor(t["window_css"]))
        p.drawRoundedRect(mon, 4, 4)
        p.drawLine(QPointF(mon.center().x(), mon.bottom()), QPointF(mon.center().x(), mon.bottom() + 4))
        p.drawLine(QPointF(mon.center().x() - 7, mon.bottom() + 4), QPointF(mon.center().x() + 7, mon.bottom() + 4))

        tw, th = 12.0, 7.0
        tx = mon.left() + 3.5 if self.corner_key.endswith("left") else mon.right() - tw - 3.5
        ty = mon.top() + 3.5 if self.corner_key.startswith("top") else mon.bottom() - th - 3.5
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(t["accent"] if checked else t["tx3"]))
        p.drawRoundedRect(QRectF(tx, ty, tw, th), 2, 2)

        f = G.crisp_font(12, QFont.DemiBold if checked else QFont.Normal)
        p.setFont(f)
        p.setPen(QColor(t["accent"] if checked else t["tx2"]))
        p.drawText(QRectF(r.left(), mon.bottom() + 7, r.width(), 18), Qt.AlignCenter, self._label_text)
        p.end()


class AppSettingsDialog(CardDialog):
    hotkeysRequested = Signal()
    aboutSupportRequested = Signal()
    positionSelected = Signal(str)
    cursorSelected = Signal(str)
    autostartToggled = Signal(bool)
    glassToggled = Signal(bool)
    taskNudgeChanged = Signal(dict)

    def __init__(self, settings, autostart=False, parent=None):
        theme = settings.get("theme", "light")
        super().__init__("设", "设置", parent=parent, theme=theme)
        from polished_controls import crisp_window_shadow
        crisp_window_shadow(self, self.body)
        if hasattr(self, "_crisp_shadow"):
            self._crisp_shadow.set_theme(self._theme)
        self.setWindowModality(Qt.NonModal)
        self.setFixedWidth(500)
        screen = self.screen() or QGuiApplication.primaryScreen()
        height = min(590, screen.availableGeometry().height() - 48) if screen else 590
        self.resize(500, max(360, height))
        self.setMinimumHeight(360)

        self._section_labels = []
        self._muted_labels = []
        self._cursor_icon_specs = {}

        scroll = QScrollArea(self.body)
        self.settings_scroll = scroll
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 6, 0)
        layout.setSpacing(12)
        scroll.setWidget(content)
        self.content_lay.addWidget(scroll, 1)

        def section(title):
            frame = QFrame(content)
            frame.setObjectName("settingsGroup")
            group = QVBoxLayout(frame)
            group.setContentsMargins(14, 12, 14, 13)
            group.setSpacing(10)
            label = QLabel(title, frame)
            self._section_labels.append(label)
            group.addWidget(label)
            layout.addWidget(frame)
            return frame, group

        frame, general = section("常规")
        row = QHBoxLayout()
        row.setSpacing(12)
        text = QVBoxLayout()
        text.setSpacing(2)
        text.addWidget(QLabel("快捷键", frame))
        detail = QLabel("全局快捷键与截图工具键", frame)
        self._muted_labels.append(detail)
        text.addWidget(detail)
        row.addLayout(text, 1)
        hotkeys = QPushButton("编辑快捷键", frame)
        hotkeys.setAutoDefault(False)
        hotkeys.setCursor(Qt.PointingHandCursor)
        hotkeys.clicked.connect(lambda: self.hotkeysRequested.emit())
        row.addWidget(hotkeys)
        general.addLayout(row)

        row = QHBoxLayout()
        row.addWidget(QLabel("开机自启动", frame), 1)
        self.autostart_button = _PhoneReceiveSwitch(frame, theme=self._theme)
        self.autostart_button.setAccessibleName("开机自启动")
        self.autostart_button.setToolTip("登录 Windows 后自动启动简截")
        self.autostart_button.setChecked(autostart)
        self.autostart_button.toggled.connect(self.autostartToggled.emit)
        row.addWidget(self.autostart_button)
        general.addLayout(row)

        row = QHBoxLayout()
        gtxt = QVBoxLayout()
        gtxt.setSpacing(2)
        gtxt.addWidget(QLabel("微透液态玻璃（Win11 Acrylic）", frame))
        gdesc = QLabel("默认开启，呈现微透光学玻璃质感；关闭后切换为纯实底釉面", frame)
        gdesc.setWordWrap(True)
        self._muted_labels.append(gdesc)
        gtxt.addWidget(gdesc)
        row.addLayout(gtxt, 1)
        self.glass_button = _PhoneReceiveSwitch(frame, theme=self._theme)
        self.glass_button.setAccessibleName("光学玻璃质感")
        self.glass_button.setToolTip("开启 Win11 硬件微透液态玻璃（配合 FreeType 兼顾通透与字体平滑）；关闭则切换为纯实底釉面")
        self.glass_button.setChecked(bool(settings.get("liquid_glass", C.DEFAULTS.get("liquid_glass", True))))
        self.glass_button.toggled.connect(self.glassToggled.emit)
        row.addWidget(self.glass_button)
        general.addLayout(row)

        from jj_variant import LITE as _JJ_LITE
        self._ocr_pill = None
        self._ocr_installed = False
        if not _JJ_LITE:
            ocr_row = QHBoxLayout()
            ocr_row.setSpacing(12)
            otxt = QVBoxLayout()
            otxt.setSpacing(3)
            otitle_row = QHBoxLayout()
            otitle_row.setContentsMargins(0, 0, 0, 0)
            otitle_row.setSpacing(8)
            otitle_row.addWidget(QLabel("高精度离线 OCR 组件（PP-OCRv4）", frame))
            self._ocr_pill = QLabel(frame)
            otitle_row.addWidget(self._ocr_pill)
            otitle_row.addStretch(1)
            otxt.addLayout(otitle_row)
            try:
                import ocr_engine as _oe
                _ost = _oe.pro_status()
                self._ocr_installed = bool(_ost["installed"])
                _odesc_txt = "本地离线提字 / 自动脱敏 / 表格提取已启用" if self._ocr_installed else "按需安装本地离线组件，提升小字、小数点与表格精度"
            except Exception:
                _odesc_txt = "按需安装本地离线高精度 OCR 组件"
            self._ocr_status_lbl = QLabel(_odesc_txt, frame)
            self._ocr_status_lbl.setWordWrap(True)
            self._muted_labels.append(self._ocr_status_lbl)
            otxt.addWidget(self._ocr_status_lbl)
            ocr_row.addLayout(otxt, 1)
            self.ocr_pack_btn = QPushButton("管理组件", frame)
            self.ocr_pack_btn.setAutoDefault(False)
            self.ocr_pack_btn.setMinimumWidth(92)
            self.ocr_pack_btn.setCursor(Qt.PointingHandCursor)
            def _open_ocr_mgr():
                import ocr_engine as _oe
                _oe.open_component_manager(self, theme=self._theme)
                _st = _oe.pro_status()
                self._ocr_installed = bool(_st["installed"])
                self._ocr_status_lbl.setText("本地离线提字 / 自动脱敏 / 表格提取已启用" if self._ocr_installed else "未安装高精度组件，当前使用 Windows 基础 OCR")
                self._sync_ocr_pill_style()
            self.ocr_pack_btn.clicked.connect(_open_ocr_mgr)
            ocr_row.addWidget(self.ocr_pack_btn, 0, Qt.AlignVCenter)
            general.addLayout(ocr_row)

        frame, positions = section("Toast 提示位置")
        pos_row = QHBoxLayout()
        pos_row.setSpacing(8)
        self.position_buttons = {}
        self.position_group = QButtonGroup(self)
        self.position_group.setExclusive(True)
        for key, label in C.TOAST_CORNERS:
            button = _MonitorCornerChoice(key, label, frame, theme=self._theme)
            button.clicked.connect(lambda _=False, value=key: self.positionSelected.emit(value))
            self.position_group.addButton(button)
            self.position_buttons[key] = button
            pos_row.addWidget(button, 1)
        positions.addLayout(pos_row)
        self.set_corner(settings.get("toast_corner", "bottom_right"))

        from jj_variant import LITE
        self.nudge_controls = None
        if not LITE:
            from task_nudges import NudgeSettings
            frame, reminders = section("今日待办轻提醒")
            self.nudge_section = frame
            self.nudge_controls = NudgeSettings(frame, settings, _PhoneReceiveSwitch)
            self.nudge_controls.changed.connect(self.taskNudgeChanged.emit)
            reminders.addWidget(self.nudge_controls)

        frame, cursors = section("截图框选指针")
        choices = QHBoxLayout()
        choices.setSpacing(8)
        self.cursor_buttons = {}
        self.cursor_group = QButtonGroup(self)
        self.cursor_group.setExclusive(True)
        for key, label, icon in C.SHOT_CURSOR_STYLES:
            button = QPushButton("  " + label, frame)
            button.setObjectName("settingChoice")
            button.setIconSize(QSize(18, 18))
            button.setAutoDefault(False)
            button.setCheckable(True)
            button.setMinimumHeight(44)
            button.setCursor(C.shot_selection_cursor({"shot_cursor": key}))
            button.clicked.connect(lambda _=False, value=key: self.cursorSelected.emit(value))
            self.cursor_group.addButton(button)
            self.cursor_buttons[key] = button
            self._cursor_icon_specs[key] = icon
            choices.addWidget(button, 1)
        cursors.addLayout(choices)
        detail = QLabel("默认使用十字指针；下次框选时生效。", frame)
        self._muted_labels.append(detail)
        cursors.addWidget(detail)
        self.set_cursor(settings.get("shot_cursor", "crosshair"))

        frame, about_group = section("关于与许可")
        support_row = QHBoxLayout()
        support_row.setSpacing(12)
        stxt = QVBoxLayout()
        stxt.setSpacing(2)
        stxt.addWidget(QLabel("反馈与支持", frame))
        sdesc = QLabel(
            "问题反馈、早鸟共创、初代共创者和关于简截",
            frame,
        )
        sdesc.setWordWrap(True)
        self._muted_labels.append(sdesc)
        stxt.addWidget(sdesc)
        support_row.addLayout(stxt, 1)
        self.about_support_btn = QPushButton("打开", frame)
        self.about_support_btn.setAutoDefault(False)
        self.about_support_btn.setMinimumWidth(92)
        self.about_support_btn.setCursor(Qt.PointingHandCursor)
        self._fallback_about_dialog = None

        def _open_about_support():
            if self.receivers(SIGNAL("aboutSupportRequested()")) > 0:
                self.aboutSupportRequested.emit()
                return
            dlg = self._fallback_about_dialog
            if dlg is None:
                dlg = AboutSupportDialog(parent=self, theme=self._theme)
                self._fallback_about_dialog = dlg
            else:
                dlg.apply_theme(self._theme)
            if dlg.isMinimized():
                dlg.showNormal()
            dlg.show()
            dlg.raise_()
            dlg.activateWindow()

        self.about_support_btn.clicked.connect(_open_about_support)
        support_row.addWidget(self.about_support_btn, 0, Qt.AlignVCenter)
        about_group.addLayout(support_row)

        notice_row = QHBoxLayout()
        notice_row.setSpacing(12)
        ntxt = QVBoxLayout()
        ntxt.setSpacing(2)
        ntxt.addWidget(QLabel("开源许可与第三方声明", frame))
        ndesc = QLabel(
            f"当前版本 v{C.APP_VERSION} · 查看 PySide6 / NumPy / Pillow / UxPlay / OCR 等组件许可说明",
            frame,
        )
        ndesc.setWordWrap(True)
        self._muted_labels.append(ndesc)
        ntxt.addWidget(ndesc)
        notice_row.addLayout(ntxt, 1)
        self.notices_btn = QPushButton("查看声明", frame)
        self.notices_btn.setAutoDefault(False)
        self.notices_btn.setMinimumWidth(92)
        self.notices_btn.setCursor(Qt.PointingHandCursor)
        self._notices_dialog = None

        def _open_notices():
            dlg = self._notices_dialog
            if dlg is None:
                dlg = ThirdPartyNoticesDialog(parent=self, theme=self._theme)
                self._notices_dialog = dlg
            else:
                dlg.apply_theme(self._theme)
            dlg.show()
            dlg.raise_()
            dlg.activateWindow()

        self.notices_btn.clicked.connect(_open_notices)
        notice_row.addWidget(self.notices_btn, 0, Qt.AlignVCenter)
        about_group.addLayout(notice_row)

        layout.addStretch()

        self.info = QLabel("更改后自动保存，下次启动继续使用。", self.body)
        self.info.setWordWrap(True)
        self._muted_labels.append(self.info)
        self.content_lay.addWidget(self.info)
        footer = QHBoxLayout()
        footer.addStretch()
        done = QPushButton("完成", self.body)
        done.setObjectName("primary")
        done.setAutoDefault(False)
        done.setCursor(Qt.PointingHandCursor)
        done.clicked.connect(self.accept)
        footer.addWidget(done)
        self.content_lay.addLayout(footer)
        self.apply_theme(self._theme)

    def apply_theme(self, theme="light"):
        super().apply_theme(theme)
        t = G.tokens(self._theme)
        self.setStyleSheet(self._card_base_qss + f"""
        QScrollArea, QScrollArea > QWidget > QWidget {{background:transparent;border:none;}}
        QFrame#settingsGroup {{background:{t['group_bg_css']};border:1px solid {t['group_border_css']};border-radius:10px;}}
        QPushButton#settingChoice {{background:{t['choice_bg_css']};color:{t['tx2']};
          border:1px solid {t['group_border_css']};border-radius:8px;padding:6px 10px;font-size:12px;}}
        QPushButton#settingChoice:hover {{background:{t['choice_hover_css']};color:{t['tx']};}}
        QPushButton#settingChoice:checked {{background:{t['choice_checked_css']};color:{t['accent']};
          border-color:{t['accent']};font-weight:600;}}
        QPushButton#settingChoice:focus {{border-color:{t['accent']};}}
        QScrollBar:vertical {{background:transparent;width:5px;margin:2px 0;}}
        QScrollBar::handle:vertical {{background:{t['scroll_handle']};border-radius:2px;min-height:24px;}}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{height:0;}}
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{background:transparent;}}
        """)
        for lb in getattr(self, "_section_labels", ()):
            lb.setStyleSheet(f"color:{t['tx']};font-size:13px;font-weight:700;background:transparent;")
        for lb in getattr(self, "_muted_labels", ()):
            lb.setStyleSheet(f"color:{t['tx3']};font-size:11px;background:transparent;")
        for sw in (getattr(self, "autostart_button", None), getattr(self, "glass_button", None)):
            if sw is not None:
                sw.set_theme(self._theme)
        for btn in getattr(self, "position_buttons", {}).values():
            btn.set_theme(self._theme)
        for key, btn in getattr(self, "cursor_buttons", {}).items():
            ic = self._cursor_icon_specs.get(key, "crosshair")
            col = t["accent"] if btn.isChecked() else t["tx2"]
            btn.setIcon(icons.lucide_icon(ic, col, 18, sw=1.9))
        if getattr(self, "nudge_controls", None) is not None:
            self.nudge_controls.apply_theme(self._theme)
        if getattr(self, "_notices_dialog", None) is not None:
            self._notices_dialog.apply_theme(self._theme)
        if getattr(self, "_fallback_about_dialog", None) is not None:
            self._fallback_about_dialog.apply_theme(self._theme)
        self._sync_ocr_pill_style()

    def _sync_ocr_pill_style(self):
        pill = getattr(self, "_ocr_pill", None)
        if pill is None:
            return
        is_dark = (self._theme == "dark")
        on = bool(getattr(self, "_ocr_installed", False))
        pill.setText("已启用" if on else "未安装")
        if is_dark:
            fg = "#86efac" if on else "#9aa3b2"
            bg = "rgba(34,197,94,28)" if on else "rgba(255,255,255,10)"
        else:
            fg = "#15803d" if on else "#64748b"
            bg = "#dcfce7" if on else "#eef2f8"
        pill.setStyleSheet(
            f"color:{fg};background:{bg};border-radius:6px;font-size:11px;font-weight:600;padding:2px 8px;"
        )

    def set_corner(self, corner):
        self.position_buttons.get(corner, self.position_buttons["bottom_right"]).setChecked(True)

    def set_cursor(self, cursor):
        self.cursor_buttons.get(cursor, self.cursor_buttons["crosshair"]).setChecked(True)
        t = G.tokens(self._theme)
        for key, btn in getattr(self, "cursor_buttons", {}).items():
            ic = self._cursor_icon_specs.get(key, "crosshair")
            btn.setIcon(icons.lucide_icon(ic, t["accent"] if btn.isChecked() else t["tx2"], 18, sw=1.9))

    def set_autostart(self, enabled):
        blocked = self.autostart_button.blockSignals(True)
        self.autostart_button.setChecked(enabled)
        self.autostart_button.blockSignals(blocked)

    def set_glass(self, enabled):
        blocked = self.glass_button.blockSignals(True)
        self.glass_button.setChecked(bool(enabled))
        self.glass_button.blockSignals(blocked)

    def focus_nudges(self):
        if self.nudge_controls is not None:
            QTimer.singleShot(0, lambda: self.settings_scroll.ensureWidgetVisible(self.nudge_section))


def load_third_party_notices():
    """查找并读取随包或源码目录中的 THIRD_PARTY_NOTICES.md，返回 (路径, 文本内容)。"""
    import sys
    candidates = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(os.path.join(meipass, "THIRD_PARTY_NOTICES.md"))
    try:
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        candidates.append(os.path.join(exe_dir, "THIRD_PARTY_NOTICES.md"))
    except Exception:
        pass
    candidates.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "THIRD_PARTY_NOTICES.md"))
    seen = set()
    for path in candidates:
        norm = os.path.normcase(os.path.abspath(path))
        if norm in seen:
            continue
        seen.add(norm)
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    return path, fh.read()
            except OSError:
                continue
    return "", "未找到 THIRD_PARTY_NOTICES.md 声明文件。请确认应用安装目录完整。"


class ThirdPartyNoticesDialog(CardDialog):
    """第三方开源组件与许可声明只读查看器（支持关键词定位、复制与深浅双主题）。"""

    def __init__(self, parent=None, theme="light"):
        super().__init__("盾", "开源许可与第三方声明", f"{C.APP_NAME} v{C.APP_VERSION}",
                         on_top=True, parent=parent, theme=theme)
        self.setMinimumSize(540, 420)
        self.resize(680, 560)
        self._notice_path, self._notice_text = load_third_party_notices()

        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)
        self._search_edit = QLineEdit(self.body)
        self._search_edit.setPlaceholderText("搜索组件或协议关键字（如 PySide6、LGPL、UxPlay、NumPy、RapidOCR）…")
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.returnPressed.connect(self._find_next)
        top_bar.addWidget(self._search_edit, 1)
        self._find_btn = QPushButton("查找下一处", self.body)
        self._find_btn.setAutoDefault(False)
        self._find_btn.setCursor(Qt.PointingHandCursor)
        self._find_btn.clicked.connect(self._find_next)
        top_bar.addWidget(self._find_btn)
        self.content_lay.addLayout(top_bar)

        self._viewer = QPlainTextEdit(self.body)
        self._viewer.setObjectName("noticeViewer")
        self._viewer.setReadOnly(True)
        self._viewer.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        self._viewer.setPlainText(self._notice_text)
        self.content_lay.addWidget(self._viewer, 1)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        src_hint = "随包内嵌声明文件" if self._notice_path else "声明文件缺失"
        if self._notice_path:
            kb = max(1, round(len(self._notice_text.encode("utf-8")) / 1024))
            src_hint = f"{os.path.basename(self._notice_path)} · {kb} KB"
        self._meta_lbl = QLabel(src_hint, self.body)
        footer.addWidget(self._meta_lbl, 1)

        self._copy_btn = QPushButton("复制全文", self.body)
        self._copy_btn.setAutoDefault(False)
        self._copy_btn.setCursor(Qt.PointingHandCursor)
        self._copy_btn.clicked.connect(self._copy_all)
        footer.addWidget(self._copy_btn)

        close_btn = QPushButton("关闭", self.body)
        close_btn.setObjectName("primary")
        close_btn.setAutoDefault(False)
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.clicked.connect(self.accept)
        footer.addWidget(close_btn)
        self.content_lay.addLayout(footer)
        self.apply_theme(self._theme)

    def _find_next(self):
        kw = self._search_edit.text().strip()
        if not kw:
            return
        if not self._viewer.find(kw):
            cur = self._viewer.textCursor()
            cur.movePosition(QTextCursor.Start)
            self._viewer.setTextCursor(cur)
            if not self._viewer.find(kw):
                self._meta_lbl.setText(f"未找到“{kw}”")
                return
        self._viewer.centerCursor()
        self._meta_lbl.setText(f"已定位“{kw}”")

    def _copy_all(self):
        cb = QGuiApplication.clipboard()
        if cb is not None:
            cb.setText(self._notice_text)
            self._meta_lbl.setText("已复制完整声明到剪贴板")

    def apply_theme(self, theme="light"):
        super().apply_theme(theme)
        t = G.tokens(self._theme)
        self.setStyleSheet(self._card_base_qss + f"""
        QPlainTextEdit#noticeViewer {{
          background:{t['group_bg_css']};
          border:1px solid {t['group_border_css']};
          border-radius:10px;
          color:{t['tx']};
          padding:10px 12px;
          font-size:12px;
          font-family:'Cascadia Mono','Consolas','Microsoft YaHei UI',monospace;
          selection-background-color:rgba(37,99,235,110);
        }}
        QScrollBar:vertical {{background:transparent;width:6px;margin:4px 0;}}
        QScrollBar::handle:vertical {{background:{t['scroll_handle']};border-radius:3px;min-height:28px;}}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{height:0;}}
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{background:transparent;}}
        """)
        if getattr(self, "_meta_lbl", None) is not None:
            self._meta_lbl.setStyleSheet(f"color:{t['tx3']};font-size:11px;background:transparent;")


WECHAT_OA_NAME = "KY的效率箱"
FEEDBACK_GROUP = "1135225424"
OFFICIAL_SITE_URL = "https://jianjie-4b7.pages.dev/"
FEEDBACK_FORM_URL = "https://docs.qq.com/form/page/DY1pqck9pekF0eGJJ"


def resolve_wechat_oa_qr():
    """查找本地随包或源码目录下的公众号二维码 assets/ui/wechat_oa_qr.png（不请求外网）。"""
    import sys
    rel = os.path.join("assets", "ui", "wechat_oa_qr.png")
    candidates = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(os.path.join(meipass, rel))
    try:
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        candidates.append(os.path.join(exe_dir, rel))
    except Exception:
        pass
    candidates.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), rel))
    seen = set()
    for path in candidates:
        norm = os.path.normcase(os.path.abspath(path))
        if norm in seen:
            continue
        seen.add(norm)
        if os.path.isfile(path):
            return path
    return ""


class CoCreatorsDialog(CardDialog):
    """适合直接截图分享的公开署名名单。"""

    def __init__(self, parent=None, theme="light"):
        super().__init__("盾", "简截 JianJie", on_top=True, parent=parent, theme=theme)
        self.setWindowTitle("简截 · 初代共创者")
        self.setWindowModality(Qt.WindowModal)
        self.btn_minimize.hide()
        from polished_controls import crisp_window_shadow
        crisp_window_shadow(self, self.body)

        scroll = QScrollArea(self.body)
        scroll.setObjectName("creatorScroll")
        scroll.viewport().setObjectName("creatorViewport")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        page = QWidget()
        page.setObjectName("creatorPage")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 8, 20, 10)
        layout.setSpacing(12)
        scroll.setWidget(page)
        self.content_lay.addWidget(scroll, 1)

        heading = self._label("初代共创者", "creatorTitle")
        heading.setAlignment(Qt.AlignCenter)
        layout.addWidget(heading)
        self._rule(layout)

        quote = QHBoxLayout()
        quote.setSpacing(10)
        mark = self._label("“", "creatorMark")
        quote.addWidget(mark, 0, Qt.AlignTop)
        message = QVBoxLayout()
        message.setSpacing(6)
        message.addWidget(self._label("也许你今天提出一个小需求，就会成为简截下个版本的新功能。\n"
                                     "感谢你在它还不完美的时候就愿意支持它。", "creatorQuote"))
        signed = self._label("—— KY", "creatorMeta")
        signed.setAlignment(Qt.AlignRight)
        message.addWidget(signed)
        quote.addLayout(message, 1)
        layout.addLayout(quote)

        from co_creators import published_creators
        for number, name, role in published_creators():
            row = QFrame(page)
            row.setObjectName("creatorRow")
            fields = QHBoxLayout(row)
            fields.setContentsMargins(14, 10, 14, 10)
            fields.setSpacing(14)
            fields.addWidget(self._label(f"No.{number}", "creatorNumber"))
            fields.addWidget(self._label(name, "creatorName"), 1)
            role_label = self._label(role, "creatorRole")
            fields.addWidget(role_label)
            layout.addWidget(row)

        footer = self._label("这里只展示同意公开的共创者。", "creatorMeta")
        footer.setAlignment(Qt.AlignCenter)
        layout.addWidget(footer)
        layout.addStretch(1)
        screen = parent.screen() if parent is not None else self.screen()
        area = screen.availableGeometry()
        self.resize(min(550, area.width() - 24), min(365, area.height() - 24))
        self.move(area.center() - self.rect().center())
        self._close_btn.setAccessibleName("关闭")
        self.apply_theme(theme)

    @staticmethod
    def _label(text, name):
        label = QLabel(text)
        label.setObjectName(name)
        label.setTextFormat(Qt.PlainText)
        label.setWordWrap(True)
        return label

    @staticmethod
    def _rule(layout):
        line = QFrame()
        line.setObjectName("creatorRule")
        line.setFixedHeight(1)
        layout.addWidget(line)

    def apply_theme(self, theme="light"):
        super().apply_theme(theme)
        t = G.tokens(self._theme)
        dark = t["is_dark"]
        ink = "#a9ccbd" if dark else "#315e4b"
        line = "#3f4b48" if dark else "#c5d5ca"
        row = "#202927" if dark else "#f3f7f4"
        dpr = self.devicePixelRatioF()
        icon = C.app_icon(round(20 * dpr))
        icon.setDevicePixelRatio(dpr)
        self._badge.setPixmap(icon)
        self._badge.setStyleSheet("background:transparent;")
        self.setStyleSheet(self._card_base_qss + f"""
        QScrollArea#creatorScroll, QWidget#creatorViewport, QWidget#creatorPage {{
          background:{t['window_css']}; border:0;
        }}
        QLabel#creatorTitle {{ font-size:26px; font-weight:700; }}
        QFrame#creatorRule {{ background:{line}; }}
        QLabel#creatorMark {{ color:{ink}; font-family:'Georgia'; font-size:36px; }}
        QLabel#creatorQuote {{ color:{t['tx']}; font-size:14px; }}
        QLabel#creatorMeta {{ color:{t['tx2']}; font-size:12px; }}
        QFrame#creatorRow {{ background:{row}; border:1px solid {line}; border-radius:8px; }}
        QLabel#creatorNumber {{ color:{ink}; font-family:'Consolas'; font-size:13px; font-weight:600; }}
        QLabel#creatorName {{ font-size:19px; font-weight:700; }}
        QLabel#creatorRole {{ color:{ink}; font-size:12px; font-weight:600; }}
        """)


class AboutSupportDialog(CardDialog):
    """免费反馈与早鸟计划入口。"""

    def __init__(self, parent=None, theme="light", toast_cb=None):
        self._toast_cb = toast_cb
        self._notices_dialog = None
        self._creators_dialog = None
        super().__init__("盾", "反馈与支持 · 关于简截", "", on_top=True,
                         parent=parent, theme=theme)
        self.setWindowTitle("反馈与支持 · 关于简截")
        from polished_controls import crisp_window_shadow
        crisp_window_shadow(self, self.body)
        self.setWindowModality(Qt.NonModal)

        brand, brand_lay = self._card("aboutBrand")
        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        icon = QLabel(brand)
        dpr = self.devicePixelRatioF()
        pixmap = C.app_icon(round(32 * dpr))
        pixmap.setDevicePixelRatio(dpr)
        icon.setPixmap(pixmap)
        brand_row.addWidget(icon)
        brand_row.addWidget(self._label("简截 JianJie", "aboutHeading"))
        brand_row.addStretch()
        brand_row.addWidget(self._label(f"v{C.APP_VERSION} · {C.APP_BUILD_ID}", "aboutMuted"))
        brand_lay.addLayout(brand_row)
        self.content_lay.addWidget(brand)

        self._overview, overview = self._scroll_page()
        self.content_lay.addWidget(self._overview, 1)
        columns = QBoxLayout(QBoxLayout.LeftToRight)
        self._columns = columns
        columns.setSpacing(12)
        overview.addLayout(columns)
        overview.addStretch()

        feedback, left = self._card()
        columns.addWidget(feedback, 1)
        left.addWidget(self._label("问题反馈与内测", "aboutHeading"))
        left.addWidget(self._label("遇到问题、想提需求或免费体验新版？", "aboutMuted"))
        left.addSpacing(6)
        left.addWidget(self._label(f"简截问题反馈 QQ 群 · {FEEDBACK_GROUP}", selectable=True))
        self._copy_group_btn = self._button("复制 QQ 群号", lambda: self._copy(
            self._copy_group_btn, "复制 QQ 群号", FEEDBACK_GROUP, "QQ 群号"))
        left.addWidget(self._copy_group_btn, 0, Qt.AlignLeft)
        left.addSpacing(6)
        left.addWidget(self._label("不想加群？也可以直接填表。", "aboutMuted"))
        self._feedback_btn = self._button("填写反馈表", self._open_feedback_form)
        left.addWidget(self._feedback_btn, 0, Qt.AlignLeft)
        left.addSpacing(6)
        left.addWidget(self._label("说说你在做什么，最想省掉哪一步。两句话就够了。", "aboutMuted"))
        left.addStretch()

        support, right = self._card()
        columns.addWidget(support, 1)
        right.addWidget(self._label("支持简截 · 早鸟共创计划", "aboutHeading"))
        right.addWidget(self._label("29 元／人 · 限 100 席 · 自愿参加", "aboutMuted"))
        oa_card, oa_layout = self._card("aboutOa")
        oa = QHBoxLayout()
        oa.setSpacing(12)
        oa_layout.addLayout(oa)
        qr_path = resolve_wechat_oa_qr()
        qr_pixmap = QPixmap(qr_path) if qr_path else QPixmap()
        if not qr_pixmap.isNull():
            qr = QLabel(oa_card)
            qr.setObjectName("aboutQr")
            qr.setFixedSize(108, 108)
            qr.setAlignment(Qt.AlignCenter)
            qr.setAccessibleName("KY的效率箱公众号二维码")
            qr_pixmap = qr_pixmap.scaled(round(100 * dpr), round(100 * dpr),
                                         Qt.KeepAspectRatio, Qt.FastTransformation)
            qr_pixmap.setDevicePixelRatio(dpr)
            qr.setPixmap(qr_pixmap)
            oa.addWidget(qr)
        oa_info = QVBoxLayout()
        oa_info.setSpacing(4)
        oa_info.addWidget(self._label("公众号", "aboutMuted"))
        oa_info.addWidget(self._label(WECHAT_OA_NAME, "aboutHeading", selectable=True))
        oa_info.addWidget(self._label("回复「早鸟」了解详情"
                                     if not qr_pixmap.isNull() else "微信搜索公众号，回复「早鸟」了解详情",
                                     "aboutMuted"))
        self._copy_oa_btn = self._button("复制公众号名", lambda: self._copy(
            self._copy_oa_btn, "复制公众号名", WECHAT_OA_NAME, "公众号名"))
        oa_info.addWidget(self._copy_oa_btn, 0, Qt.AlignLeft)
        oa.addLayout(oa_info, 1)
        right.addWidget(oa_card)

        self._creators_btn = self._button("查看初代共创者", self._open_creators, "aboutAccent")
        right.addWidget(self._creators_btn, 0, Qt.AlignLeft)

        matching = self._label(
            "想参加，请在公众号留言「我想参加」。KY 核对名额后私下告知加微信方式。"
            "核实支持记录后，私下确认编号和署名意愿，可自愿加入简截早鸟共创群。"
            "下载、反馈和普通内测无需付费。", "aboutMuted")
        perks = (
            "未来 Pro 版永久买断，正式推出后不用补差价",
            "初代共创者专属编号，软件内永久鸣谢（自愿署名，可匿名）",
            "参与首批 Pro 功能投票和产品设计讨论",
            "优先体验开放测试的 Pro 新功能",
            "获得《效率与 MCP 配置速查手册》",
        )
        self._add_details(right, "五项权益与参与详情",
                          [self._label("• " + perk) for perk in perks] + [matching])
        right.addStretch()

        footer = QHBoxLayout()
        footer.setSpacing(8)
        self._site_btn = self._button("访问官网", self._open_official_site, "aboutLinkBtn")
        footer.addWidget(self._site_btn)
        self._notice_btn = self._button("查看第三方开源许可声明", self._open_notices, "aboutLinkBtn")
        footer.addWidget(self._notice_btn)
        footer.addStretch()
        self._close_ok_btn = self._button("关闭", self.accept)
        footer.addWidget(self._close_ok_btn)
        self.content_lay.addLayout(footer)
        self.apply_theme(self._theme)
        self.fit_to_screen()

    def _card(self, name="aboutColCard"):
        frame = QFrame(self.body)
        frame.setObjectName(name)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)
        return frame, layout

    def _scroll_page(self):
        scroll = QScrollArea(self.body)
        scroll.setObjectName("aboutScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.viewport().setObjectName("aboutViewport")
        body = QWidget()
        body.setObjectName("aboutPage")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 4, 2)
        layout.setSpacing(10)
        scroll.setWidget(body)
        return scroll, layout

    @staticmethod
    def _label(text, name="aboutText", selectable=False):
        label = QLabel(text)
        label.setObjectName(name)
        label.setTextFormat(Qt.PlainText)
        label.setWordWrap(True)
        if selectable:
            label.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        return label

    def _button(self, text, slot, name="aboutBtn"):
        btn = QPushButton(text, self.body)
        btn.setObjectName(name)
        btn.setAutoDefault(False)
        btn.setCursor(Qt.PointingHandCursor)
        if slot is not None:
            btn.clicked.connect(slot)
        return btn

    def _add_details(self, layout, title, labels):
        detail = QWidget()
        contents = QVBoxLayout(detail)
        contents.setContentsMargins(0, 2, 0, 2)
        contents.setSpacing(8)
        for label in labels:
            contents.addWidget(label)
        button = self._button(f"展开{title}", None, "aboutLinkBtn")
        button.setCheckable(True)
        button.toggled.connect(detail.setVisible)
        button.toggled.connect(lambda opened: button.setText(f"{'收起' if opened else '展开'}{title}"))
        layout.addWidget(button, 0, Qt.AlignLeft)
        layout.addWidget(detail)
        detail.hide()

    def fit_to_screen(self, screen=None):
        area = (screen or self.screen()).availableGeometry()
        self.resize(min(780, area.width() - 24), min(490, area.height() - 24))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_columns"):
            self._columns.setDirection(QBoxLayout.LeftToRight if self.width() >= 650 else QBoxLayout.TopToBottom)

    def _open_creators(self):
        dialog = self._creators_dialog
        if dialog is None:
            dialog = CoCreatorsDialog(parent=self, theme=self._theme)
            self._creators_dialog = dialog
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _copy(self, button, title, value, field):
        clipboard = QGuiApplication.clipboard()
        copied = False
        try:
            if clipboard is not None:
                clipboard.setText(value)
                copied = clipboard.text() == value
        except RuntimeError:
            pass
        timer = getattr(button, "_copy_timer", None)
        if timer is None:
            timer = QTimer(button)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda: button.setText(title))
            button._copy_timer = timer
        button.setText("已复制" if copied else "请选择文字复制")
        timer.start(1800)
        if callable(self._toast_cb):
            self._toast_cb(f"已复制{field}" if copied else f"复制失败，请选中{field}手动复制")

    def _open_official_site(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl(OFFICIAL_SITE_URL))

    def _open_feedback_form(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl(FEEDBACK_FORM_URL))

    def _open_notices(self):
        dlg = self._notices_dialog
        if dlg is None:
            dlg = ThirdPartyNoticesDialog(parent=self, theme=self._theme)
            self._notices_dialog = dlg
        else:
            dlg.apply_theme(self._theme)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def apply_theme(self, theme="light"):
        super().apply_theme(theme)
        t = G.tokens(self._theme)
        dark = t["is_dark"]
        accent_surface = "#1c365b" if dark else "#e5eeff"
        accent_hover = "#274570" if dark else "#d6e5ff"
        accent_text = "#b9d7ff" if dark else "#204fa5"
        self.setStyleSheet(self._card_base_qss + f"""
        QFrame#aboutColCard, QFrame#aboutBrand {{
          background:{t['group_bg_css']}; border:1px solid {t['group_border_css']}; border-radius:10px;
        }}
        QFrame#aboutOa {{ background:{accent_surface}; border-radius:8px; }}
        QLabel#aboutQr {{ background:#ffffff; border-radius:5px; }}
        QLabel#aboutHeading {{ color:{t['tx']}; font-size:15px; font-weight:700; }}
        QLabel#aboutMuted {{ color:{t['tx2']}; font-size:12px; }}
        QScrollArea#aboutScroll, QWidget#aboutViewport, QWidget#aboutPage {{
          background:{t['window_css']}; border:0;
        }}
        QPushButton#aboutAccent, QPushButton#aboutLinkBtn, QPushButton#aboutBtn {{
          border:1px solid transparent; padding:6px 10px; text-align:left;
        }}
        QPushButton#aboutAccent {{ background:{accent_surface}; color:{accent_text}; font-weight:600; }}
        QPushButton#aboutAccent:hover {{ background:{accent_hover}; }}
        QPushButton#aboutLinkBtn {{ background:transparent; color:{accent_text}; font-weight:600; }}
        QPushButton#aboutLinkBtn:hover {{ background:{accent_surface}; }}
        QPushButton#aboutAccent:focus, QPushButton#aboutLinkBtn:focus, QPushButton#aboutBtn:focus {{
          border-color:{t['accent']};
        }}
        """)
        if self._notices_dialog is not None:
            self._notices_dialog.apply_theme(self._theme)
        if self._creators_dialog is not None:
            self._creators_dialog.apply_theme(self._theme)


_PHONE_QR_SIDE = 128


def _phone_shortcut_qr(url):
    # 固定逻辑尺寸，在屏幕像素网格上直接绘制；保留四格扫码留白。
    import qrcode
    code = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=4)
    code.add_data(url)
    code.make(fit=True)
    matrix = code.get_matrix()
    screen = QGuiApplication.primaryScreen()
    dpr = screen.devicePixelRatio() if screen else 1
    side = round(_PHONE_QR_SIDE * dpr)
    scale = side / len(matrix)
    image = QImage(side, side, QImage.Format_RGB32)
    image.fill(QColor(C.LIGHT['card']))
    painter = QPainter(image)
    for y, row in enumerate(matrix):
        for x, dark in enumerate(row):
            if dark:
                left, top = round(x * scale), round(y * scale)
                painter.fillRect(left, top, round((x + 1) * scale) - left,
                                 round((y + 1) * scale) - top, QColor(C.UI_BG_CARD))
    painter.end()
    image.setDevicePixelRatio(dpr)
    return QPixmap.fromImage(image)


class PhoneReceiveDialog(CardDialog):
    """宽屏左右分舱互传工作台：左栏发送＋最近互传一屏直达，右栏扫码配对＋快捷指令引导。"""

    def __init__(self, config, on_toggle, on_save, on_allow, on_exchange=None, theme="dark"):
        from phone_receive import SHORTCUT_URL, SHORTCUT_NAME
        super().__init__("传", "简捷互传", "手机与电脑 · 图片 / 文字 / 文件", on_top=False, theme=theme)
        self.setWindowTitle("简捷互传")
        self._config = config
        self._on_toggle, self._on_save, self._on_allow = on_toggle, on_save, on_allow
        self._firewall_files = None
        self._fields = {}
        screen = QGuiApplication.primaryScreen()
        avail = screen.availableGeometry() if screen else None
        wide_w = 848 if on_exchange else 520
        self.setFixedWidth(min(wide_w, max(460, avail.width() - 36)) if avail else wide_w)
        self.setFixedHeight(min(596, max(420, avail.height() - 48)) if avail else 596)

        # 右栏滚动宿主（常态一屏全显，展开高级连接设置或帮助时平滑可滚）
        scroll = QScrollArea(self.body)
        scroll.setObjectName("phoneScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        page = QWidget()
        page.setObjectName("phonePage")
        right_layout = QVBoxLayout(page)
        right_layout.setContentsMargins(0, 0, 4, 0)
        right_layout.setSpacing(10)
        scroll.setWidget(page)
        self.scroll = scroll

        self.exchange_pane = None
        if on_exchange:
            from exchange_ui import ExchangePane
            workspace = QHBoxLayout()
            workspace.setSpacing(12)
            left_col = QVBoxLayout()
            left_col.setSpacing(12)
            self.exchange_pane = ExchangePane(on_exchange, self.body, separate_records=True, theme=self._theme)
            left_col.addWidget(self.exchange_pane)
            left_col.addWidget(self.exchange_pane.record_panel, 1)
            workspace.addLayout(left_col, 54)
            workspace.addWidget(scroll, 46)
            self.content_lay.addLayout(workspace, 1)
        else:
            self.content_lay.addWidget(scroll, 1)

        self.connection_group = QFrame(page)
        self.connection_group.setObjectName("phoneSubGroup")
        self.connection_group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        connection = QVBoxLayout(self.connection_group)
        connection.setContentsMargins(10, 8, 10, 10)
        connection.setSpacing(6)
        status_row = QHBoxLayout()
        self.connection_title = self._label("快捷指令连接信息", "phoneStepTitle")
        status_row.addWidget(self.connection_title)
        status_row.addStretch()
        self.status = self._label("", "phoneStatus")
        status_row.addWidget(self.status)
        self.toggle = _PhoneReceiveSwitch(self.connection_group, theme=self._theme)
        self.toggle.clicked.connect(self._toggle)
        status_row.addWidget(self.toggle)
        connection.addLayout(status_row)
        connection.addWidget(self._label("修改后保存生效；账号密码变更后，手机需重新配对。", "phoneHint"))

        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)
        for index, (key, title) in enumerate((("url", "URL"), ("user", "User"), ("password", "Password"))):
            label = QLabel(title, page)
            label.setFixedWidth(62)
            edit = QLineEdit(page)
            edit.setAccessibleName(title)
            edit.setFixedHeight(28)
            edit.setMaxLength(256 if key == "url" else (64 if key == "user" else 128))
            edit.textChanged.connect(self._changed)
            self._fields[key] = edit
            grid.addWidget(label, index, 0)
            grid.addWidget(edit, index, 1)
            copy = self._button("复制", lambda checked=False, name=key: self._copy_field(name))
            copy.setObjectName("phoneCopy")
            copy.setFixedHeight(28)
            copy.setMinimumWidth(42)
            copy.setToolTip(f"复制 {title}")
            grid.addWidget(copy, index, 2)
            label.setBuddy(edit)
        self.url_edit, self.user_edit, self.password_edit = (self._fields[k] for k in ("url", "user", "password"))
        self.url_edit.setPlaceholderText("http://本机局域网 IP:端口")
        connection.addLayout(grid)

        self.feedback = self._label("", "phoneFeedback")
        self.feedback.setMinimumHeight(16)
        self.feedback.setMinimumWidth(0)
        feedback_policy = self.feedback.sizePolicy()
        feedback_policy.setHorizontalPolicy(QSizePolicy.Ignored)
        feedback_policy.setHeightForWidth(True)
        self.feedback.setSizePolicy(feedback_policy)
        save_row = QHBoxLayout()
        save_row.setContentsMargins(0, 4, 0, 0)
        save_row.setSpacing(8)
        save_row.addWidget(self._label("填写到 iPhone 的 URL / Username / Password。", "phoneHint"), 1, Qt.AlignVCenter)
        self.save = self._button("保存配置", self._save)
        self.save.setObjectName("phoneSave")
        self.save.setFixedHeight(28)
        save_row.addWidget(self.save)
        connection.addLayout(save_row)

        self.mobile_group = QFrame(page)
        self.mobile_group.setObjectName("phoneGroup")
        self.mobile_group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        mobile = QVBoxLayout(self.mobile_group)
        mobile.setContentsMargins(14, 11, 14, 10)
        mobile.setSpacing(8)
        mobile_header = QHBoxLayout()
        mobile_header.addWidget(self._label("连接设备", "phoneSection"))
        mobile_header.addStretch()
        mobile.addLayout(mobile_header)

        # 分段切换托盘
        self._platform_track = QWidget(self.mobile_group)
        self._platform_track.setObjectName("phonePlatformTrack")
        self._platform_track.setAttribute(Qt.WA_StyledBackground, True)
        track_lay = QHBoxLayout(self._platform_track)
        track_lay.setContentsMargins(3, 3, 3, 3)
        track_lay.setSpacing(4)
        self.android_button = self._button("网页互传 · Mac / 手机", lambda: self._select_phone_platform(1))
        self.ios_button = self._button("iPhone 快捷指令", lambda: self._select_phone_platform(0))
        for button in (self.android_button, self.ios_button):
            button.setObjectName("phonePlatform")
            button.setCheckable(True)
            button.setFixedHeight(26)
            button.setMinimumWidth(0)
            track_lay.addWidget(button, 1)
        self.ios_button.setChecked(True)
        mobile.addWidget(self._platform_track)
        right_layout.addWidget(self.mobile_group)

        # iPhone 快捷指令页
        ios_setup, self.qr, ios_link_host, instructions = self._phone_setup(page)
        self.shortcut_url = SHORTCUT_URL
        self.qr.setAccessibleName(f"扫码添加 {SHORTCUT_NAME} 快捷指令")
        self.qr.setToolTip("微信或 iPhone 相机扫码；微信无法打开时，将链接复制到 Safari")
        self.qr.setPixmap(_phone_shortcut_qr(SHORTCUT_URL))
        link = QLineEdit(SHORTCUT_URL, page)
        link.setReadOnly(True)
        link.setAccessibleName("快捷指令链接")
        link.setObjectName("phoneLink")
        link.setToolTip(SHORTCUT_URL)
        link.setFixedHeight(26)
        link.setCursorPosition(0)
        self.shortcut_link = link
        ios_link_host.addWidget(link, 1)
        self.copy_link = self._button("复制链接", lambda: self._copy_text(SHORTCUT_URL, self.copy_link))
        self.copy_link.setObjectName("phoneLinkCopy")
        self.copy_link.setFixedHeight(26)
        self.copy_link.setMinimumWidth(66)
        ios_link_host.addWidget(self.copy_link)
        instructions.addLayout(self._step("1", "扫码获取快捷指令", "相机扫码或复制上方链接在 Safari 打开。"))
        instructions.addLayout(self._step("2", "填入下方连接信息", "将 URL、User（Username）、Password 填入配置页。"))
        instructions.addLayout(self._step("3", "一次配置，双向收发", f"运行 {SHORTCUT_NAME} 选“获取/发送”，照片也可直接分享发送。"))
        instructions.addWidget(self._label(f"当前快捷指令：{SHORTCUT_NAME}", "phoneHint"))

        self.phone_pages = QStackedWidget(page)
        self.phone_pages.addWidget(ios_setup)
        self.phone_pages.addWidget(self._android_setup(page))
        mobile.addWidget(self.phone_pages)

        self.advanced_button = self._button("高级连接设置", self._toggle_advanced)
        self.advanced_button.setObjectName("phoneHelp")
        self.advanced_button.setCheckable(True)
        self.advanced_button.setFixedHeight(24)
        self.advanced_button.setMinimumWidth(0)
        mobile.addWidget(self.connection_group)

        self.mobile_footer = QFrame(self.mobile_group)
        self.mobile_footer.setObjectName("phoneFooter")
        footer = QVBoxLayout(self.mobile_footer)
        footer.setContentsMargins(0, 8, 0, 0)
        footer.setSpacing(6)
        self.help_button = self._button("使用帮助", self._toggle_help)
        self.help_button.setObjectName("phoneHelp")
        self.help_button.setCheckable(True)
        self.help_button.setAccessibleName("手机设置使用帮助")
        self.help_button.setFixedHeight(24)
        self.help_button.setMinimumWidth(0)
        help_row = QHBoxLayout()
        help_row.setSpacing(10)
        help_row.addWidget(self.advanced_button)
        help_row.addStretch()
        help_row.addWidget(self.help_button)
        footer.addLayout(help_row)
        footer.addWidget(self.feedback)
        self.help_panel = QWidget(page)
        help_content = QVBoxLayout(self.help_panel)
        help_content.setContentsMargins(0, 2, 0, 0)
        help_content.setSpacing(6)
        self.help_text = self._label("", "phoneHint")
        help_content.addWidget(self.help_text)
        repair_row = QHBoxLayout()
        self.allow = self._button("修复局域网连接", self._allow_lan)
        self.allow.setToolTip("仅放行本程序、当前网卡和局域网；Windows 会请求管理员授权")
        repair_row.addWidget(self.allow)
        repair_row.addStretch()
        help_content.addLayout(repair_row)
        self.help_panel.hide()
        footer.addWidget(self.help_panel)
        mobile.addWidget(self.mobile_footer)
        right_layout.addStretch(1)

        self._firewall_timer = QTimer(self)
        self._firewall_timer.setInterval(800)
        self._firewall_timer.timeout.connect(self._check_firewall)
        self._refresh(config)
        self._select_phone_platform(1)
        if self.exchange_pane is not None:
            self.exchange_pane.header.addWidget(self.status)
            self.exchange_pane.header.addWidget(self.toggle)
            self.toggle.setAccessibleName("启用简捷互传")
        else:
            mobile_header.addWidget(self.status)
            mobile_header.addWidget(self.toggle)
        self.apply_theme(self._theme)

    def apply_theme(self, theme="dark"):
        super().apply_theme(theme)
        if not hasattr(self, "connection_group"):
            return
        t = G.tokens(self._theme)
        is_dark = t["is_dark"]
        grp_bg = "#1c1e24" if is_dark else "#ffffff"
        grp_bd = "rgba(255,255,255,14)" if is_dark else "rgba(58,80,138,24)"
        sub_bg = "#15171d" if is_dark else "#f5f8fe"
        sub_bd = "rgba(255,255,255,14)" if is_dark else "rgba(58,80,138,26)"
        row_bg = "#171920" if is_dark else "#f6f9fe"
        row_hv = "#222530" if is_dark else "#edf3fc"
        btn_bg = "#23252c" if is_dark else "#e6ecf7"
        btn_hv = "#2d303a" if is_dark else "#d8e1f0"
        btn_pr = "#343844" if is_dark else "#cbd5e1"
        btn_bd = "rgba(255,255,255,18)" if is_dark else "rgba(15,23,42,16)"
        dis_bg = "#1b1d23" if is_dark else "#e2e8f0"
        err_fg = "#fb7185" if is_dark else "#dc2626"
        step_bg = "rgba(59,130,246,34)" if is_dark else "#dbeafe"
        step_fg = "#93c5fd" if is_dark else "#1d4ed8"
        tag_in_bg = "rgba(34,197,94,28)" if is_dark else "#dcfce7"
        tag_in_fg = "#86efac" if is_dark else "#15803d"
        tag_out_bg = "rgba(59,130,246,28)" if is_dark else "#dbeafe"
        tag_out_fg = "#93c5fd" if is_dark else "#1d4ed8"
        track_bg = "rgba(255,255,255,10)" if is_dark else "rgba(226,234,248,210)"
        track_bd = "rgba(255,255,255,16)" if is_dark else "rgba(58,80,138,24)"
        tab_fg = "#9aa5b8" if is_dark else "#475569"
        tab_hv_bg = "rgba(255,255,255,14)" if is_dark else "rgba(255,255,255,155)"
        tab_hv_fg = "#e2e8f0" if is_dark else "#0b0f19"
        tab_chk_bg = "rgba(59,130,246,56)" if is_dark else "#ffffff"
        tab_chk_fg = "#ffffff" if is_dark else "#1d4ed8"
        tab_chk_bd = "rgba(96,165,250,130)" if is_dark else "rgba(37,99,235,76)"
        phone_qss = self._card_base_qss + f"""
        QLabel {{ font-size:12px; color:{t['tx']}; }}
        QLabel#phoneSection {{ font-size:13.5px; font-weight:700; color:{t['tx']}; }}
        QLabel#phoneStepTitle {{ font-size:12px; font-weight:600; color:{t['tx']}; }}
        QLabel#phoneHint {{ font-size:11px; color:{t['tx2']}; }}
        QLabel#phoneStatus {{ font-size:11px; font-weight:600; }}
        QLabel#phoneStep {{ color:{step_fg}; background:{step_bg}; border-radius:10px;
          font-size:11px; font-weight:700; }}
        QLabel#phoneFeedback {{ color:{t['tx2']}; font-size:11px; }}
        QLabel#phoneFeedback[tone=error] {{ color:{err_fg}; }}
        QFrame#phoneGroup {{ background:{grp_bg}; border:1px solid {grp_bd}; border-radius:12px; }}
        QFrame#phoneSubGroup {{ background:{sub_bg}; border:1px solid {sub_bd}; border-radius:10px; }}
        QFrame#phoneQrCard {{ background:#ffffff; border:1px solid rgba(58,80,138,28); border-radius:10px; }}
        QFrame#exchangeRow {{ background:{row_bg}; border:1px solid {sub_bd}; border-radius:9px; }}
        QFrame#exchangeRow:hover {{ background:{row_hv}; }}
        QLabel#exchangeTagIn {{ background:{tag_in_bg}; color:{tag_in_fg}; border-radius:6px; font-size:10.5px; font-weight:600; }}
        QLabel#exchangeTagOut {{ background:{tag_out_bg}; color:{tag_out_fg}; border-radius:6px; font-size:10.5px; font-weight:600; }}
        QWidget#phonePlatformTrack {{ background:{track_bg}; border:1px solid {track_bd}; border-radius:9px; }}
        QLineEdit {{ background:{t['input_bg_css']}; color:{t['tx']};
          border:1px solid {t['input_border_css']}; border-radius:8px;
          padding:4px 8px; font-size:12px; font-family:'Segoe UI','Microsoft YaHei UI'; }}
        QLineEdit:hover {{ border-color:{t['tx3']}; }}
        QLineEdit:focus {{ border-color:{t['accent']}; }}
        QLineEdit:disabled {{ color:{t['tx3']}; }}
        QPushButton {{ background:{btn_bg}; color:{t['tx']}; border:1px solid {btn_bd};
          padding:4px 10px; border-radius:8px; }}
        QPushButton:hover {{ background:{btn_hv}; }}
        QPushButton:pressed {{ background:{btn_pr}; }}
        QPushButton:focus {{ border-color:{t['accent']}; }}
        QPushButton:disabled {{ color:{t['tx3']}; border-color:{t['div_css']}; }}
        QPushButton#phoneSave {{ background:{t['btn_primary']}; color:#ffffff;
          border-color:{t['btn_primary']}; font-weight:600; }}
        QPushButton#phoneSave:hover {{ background:{t['btn_primary_hover']}; }}
        QPushButton#phoneSave:disabled {{ background:{dis_bg}; color:{t['tx3']}; border-color:{t['div_css']}; }}
        QPushButton#phoneSave:focus {{ border-color:{t['accent']}; }}
        QPushButton#phoneCopy {{ background:transparent; border:none; color:{t['tx2']}; }}
        QPushButton#phoneCopy:hover {{ background:{btn_bg}; color:{t['tx']}; }}
        QPushButton#phoneCopy:focus {{ border:1px solid {t['accent']}; }}
        QPushButton#phoneHelp {{ background:transparent; border:none; color:{t['accent']};
          padding:2px 4px; font-size:11.5px; font-weight:500; }}
        QPushButton#phoneHelp:hover {{ color:{t['tx']}; }}
        QPushButton#phoneHelp:focus {{ border:1px solid {t['accent']}; }}
        QPushButton#phonePlatform {{ background:transparent; color:{tab_fg};
          border:1px solid transparent; font-size:11.5px; font-weight:500; padding:0 8px; border-radius:7px; }}
        QPushButton#phonePlatform:hover {{ background:{tab_hv_bg}; color:{tab_hv_fg}; }}
        QPushButton#phonePlatform:checked {{ background:{tab_chk_bg}; color:{tab_chk_fg};
          border:1px solid {tab_chk_bd}; font-weight:600; }}
        QPushButton#phonePlatform:focus {{ border-color:{t['accent']}; }}
        QFrame#phoneFooter {{ background:transparent; border:none;
          border-top:1px solid {t['div_css']}; border-radius:0; }}
        QLineEdit#phoneLink {{ font-size:11px; padding:2px 8px; }}
        QPushButton#phoneLinkCopy {{ font-size:11px; padding:2px 10px; }}
        QScrollArea#phoneScroll, QWidget#phonePage {{ background:transparent; border:none; }}
        QScrollBar:vertical {{ background:transparent; width:5px; margin:0; }}
        QScrollBar::handle:vertical {{ background:{t['scroll_handle']}; border-radius:2px; min-height:24px; }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height:0; }}
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background:none; }}
        """
        self.setStyleSheet(phone_qss)
        self.body.setStyleSheet(phone_qss)
        if hasattr(self, "toggle"):
            self.toggle.set_theme(self._theme)
        if hasattr(self, "status"):
            enabled = bool(self._config.get("enabled"))
            self.status.setStyleSheet(f"color:{t['accent'] if enabled else t['tx2']};background:transparent;")
        if self.exchange_pane is not None:
            self.exchange_pane.apply_theme(self._theme)

    def _scroll_phone_setup(self):
        position = self.mobile_group.mapTo(self.scroll.widget(), QPoint(0, 0)).y()
        self.scroll.verticalScrollBar().setValue(position)

    def _toggle_advanced(self):
        expanded = self.advanced_button.isChecked()
        self.connection_group.setVisible(expanded)
        self.advanced_button.setText("收起连接设置" if expanded else "高级连接设置")
        if expanded:
            QTimer.singleShot(0, lambda: self.scroll.ensureWidgetVisible(self.save))

    def _phone_setup(self, parent):
        page = QWidget(parent)
        setup = QVBoxLayout(page)
        setup.setContentsMargins(0, 0, 0, 0)
        setup.setSpacing(6)
        qr_wrap = QHBoxLayout()
        qr_wrap.addStretch()
        qr_card = QFrame(page)
        qr_card.setObjectName("phoneQrCard")
        qr_card_lay = QVBoxLayout(qr_card)
        qr_card_lay.setContentsMargins(5, 5, 5, 5)
        qr_card_lay.setSpacing(0)
        qr = QLabel(qr_card)
        qr.setFixedSize(_PHONE_QR_SIDE, _PHONE_QR_SIDE)
        qr.setAlignment(Qt.AlignCenter)
        qr.setStyleSheet("color:#475569;font-size:12px;background:transparent;")
        qr_card_lay.addWidget(qr)
        qr_wrap.addWidget(qr_card)
        qr_wrap.addStretch()
        setup.addLayout(qr_wrap)
        caption = self._label("微信 / 手机相机扫码，或复制下方配对链接", "phoneHint")
        caption.setAlignment(Qt.AlignCenter)
        setup.addWidget(caption)
        link_row = QHBoxLayout()
        link_row.setSpacing(6)
        setup.addLayout(link_row)
        steps = QWidget(page)
        steps.setMinimumWidth(0)
        steps.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        instructions = QVBoxLayout(steps)
        instructions.setContentsMargins(0, 2, 0, 0)
        instructions.setSpacing(6)
        setup.addWidget(steps)
        setup.addStretch(1)
        return page, qr, link_row, instructions

    def _android_setup(self, parent):
        page, self.android_qr, link_row, instructions = self._phone_setup(parent)
        self.android_qr.setAccessibleName("连接简捷互传网页，Mac、Windows、iPhone 与安卓通用")
        self.android_qr.setToolTip("微信或手机相机扫码；微信无法选图时，用浏览器打开")
        self._android_qr_url = None
        self.android_link = QLineEdit(page)
        self.android_link.setReadOnly(True)
        self.android_link.setObjectName("phoneLink")
        self.android_link.setAccessibleName("浏览器局域网互传链接")
        self.android_link.setPlaceholderText("开启接收后生成局域网传图链接")
        self.android_link.setFixedHeight(26)
        self.android_link.setCursorPosition(0)
        link_row.addWidget(self.android_link, 1)
        self.android_copy_link = self._button("复制链接", lambda: self._copy_text(self.android_link.text(), self.android_copy_link))
        self.android_copy_link.setObjectName("phoneLinkCopy")
        self.android_copy_link.setFixedHeight(26)
        self.android_copy_link.setMinimumWidth(66)
        link_row.addWidget(self.android_copy_link)
        instructions.addLayout(self._step("1", "同一局域网扫码或打开链接", "Mac / Windows / iPhone / 安卓通用，免装 App。"))
        instructions.addLayout(self._step("2", "电脑发送，设备领取", "左侧发送后，在网页“最近互传”复制或下载。"))
        instructions.addLayout(self._step("3", "设备发送，电脑直达", "网页传图/文件/文字，电脑自动接收并在左侧显示。"))
        return page

    def _select_phone_platform(self, index):
        self.phone_pages.setCurrentIndex(index)
        self.advanced_button.setVisible(index == 1)
        self.connection_group.setVisible(index == 0 or self.advanced_button.isChecked())
        self.connection_title.setText("快捷指令连接信息" if index == 0 else "高级连接设置")
        self.ios_button.setChecked(index == 0)
        self.android_button.setChecked(index == 1)
        self.ios_button.setAccessibleDescription("已选择" if index == 0 else "未选择")
        self.android_button.setAccessibleDescription("已选择" if index == 1 else "未选择")
        common = "手机连接不上：确认同一局域网和 URL 地址；仍失败或换过端口时，可修复局域网连接。"
        from phone_receive import SHORTCUT_NAME
        ios = f"微信无法打开：复制链接到 Safari，再点“获取快捷指令”。\n使用新版：添加 {SHORTCUT_NAME}，将 URL、Username 和 Password 配置为下方连接信息。\n单独运行：选择“获取”接收电脑发送的内容，选择“发送”上传手机剪贴板。\n分享照片或文件：在分享菜单中选择此快捷指令。电脑收到请求后会在这里显示处理结果。\nHEIC 等格式按文件接收，可在资源管理器粘贴保存。"
        android = "无需安装 App：扫码即可收发，无需填写账号密码。Mac / Windows / iPhone / 安卓均可使用。\n微信不能选图：用常用浏览器打开；必要时复制配对链接。\n图片最大 32 MiB；其他文件最大 2 GiB，可通过“选择文件”发送 HEIC / WebP 原文件。\n最近 9 条临时保留 30 分钟，请及时下载或保存。"
        self.help_text.setText((ios if index == 0 else android) + "\n" + common)
        if self.mobile_group.isVisible():
            QTimer.singleShot(0, self._scroll_phone_setup)

    def _button(self, title, callback):
        button = QPushButton(title, self.body)
        button.setCursor(Qt.PointingHandCursor)
        button.setAutoDefault(False)
        button.setFixedHeight(30)
        button.setMinimumWidth(max(60, button.fontMetrics().horizontalAdvance(title) + 28))
        button.clicked.connect(callback)
        return button

    def _label(self, text, name):
        label = QLabel(text, self.body)
        label.setObjectName(name)
        label.setWordWrap(True)
        return label

    def _step(self, number, title, detail):
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(9)
        badge = self._label(number, "phoneStep")
        badge.setFixedSize(20, 20)
        badge.setAlignment(Qt.AlignCenter)
        row.addWidget(badge, 0, Qt.AlignTop)
        column = QVBoxLayout()
        column.setSpacing(2)
        column.addWidget(self._label(title, "phoneStepTitle"))
        detail_label = self._label(detail, "phoneHint")
        detail_label.setMinimumWidth(0)
        policy = detail_label.sizePolicy()
        policy.setHorizontalPolicy(QSizePolicy.Ignored)
        policy.setHeightForWidth(True)
        detail_label.setSizePolicy(policy)
        column.addWidget(detail_label)
        row.addLayout(column, 1)
        return row

    def _toggle_help(self):
        self.help_panel.setVisible(self.help_panel.isHidden())
        self.help_button.setText("收起帮助" if not self.help_panel.isHidden() else "使用帮助")
        self.help_button.setChecked(not self.help_panel.isHidden())
        if not self.help_panel.isHidden():
            QTimer.singleShot(0, lambda: self.scroll.ensureWidgetVisible(self.allow))

    def _dirty(self):
        return any(edit.text() != self._config.get(key, "") for key, edit in self._fields.items())

    def _changed(self):
        if hasattr(self, "save"):
            dirty = self._dirty()
            self.save.setEnabled(dirty)
            if dirty:
                self._feedback("修改后保存，再更新手机端的连接信息。")

    def _feedback(self, message, error=False):
        self.feedback.setText(message)
        self.feedback.setProperty("tone", "error" if error else "normal")
        self.feedback.style().unpolish(self.feedback)
        self.feedback.style().polish(self.feedback)

    def _refresh(self, config, preserve_edits=False):
        draft = {key: edit.text() for key, edit in self._fields.items()} if preserve_edits and self._dirty() else None
        self._config = config
        for key, edit in self._fields.items():
            edit.blockSignals(True)
            edit.setText(draft[key] if draft else config.get(key, ""))
            edit.blockSignals(False)
        enabled = config["enabled"]
        t = G.tokens(self._theme)
        self.status.setText("● 简捷互传已开启" if enabled else "○ 简捷互传已关闭")
        self.status.setStyleSheet(f"color:{t['accent'] if enabled else t['tx2']};background:transparent;")
        self.toggle.setChecked(enabled)
        self.toggle.setAccessibleDescription("已开启" if enabled else "已关闭")
        self.toggle.update()
        self.save.setEnabled(bool(draft and self._dirty()))
        android_url = config.get("android_url", "") if enabled else ""
        self.android_link.setText(android_url)
        self.android_link.setCursorPosition(0)
        self.android_copy_link.setEnabled(bool(android_url))
        if android_url != self._android_qr_url:
            self._android_qr_url = android_url
            if android_url:
                self.android_qr.setPixmap(_phone_shortcut_qr(android_url))
            else:
                self.android_qr.clear()
                self.android_qr.setText("开启接收后\n显示二维码")
        self._feedback(config.get("message") or ("同一局域网内收发；关闭窗口不影响互传。" if config["url"] else "未发现局域网地址，请连接 Wi-Fi 后重新打开。"))

    def _save(self):
        self.save.setEnabled(False)
        ok, config = self._on_save(*(self._fields[k].text() for k in ("url", "user", "password")))
        if ok:
            self._refresh(config)
        else:
            self.save.setEnabled(True)
            self._feedback(config["message"], True)
        return ok

    def _toggle(self):
        if not self._config["enabled"] and self._dirty() and not self._save():
            return
        config = self._on_toggle(not self._config["enabled"])
        # 关闭接收保留尚未保存的表单内容。
        if self._dirty() and not config["enabled"]:
            edits = {key: edit.text() for key, edit in self._fields.items()}
            self._refresh(config)
            for key, value in edits.items():
                self._fields[key].setText(value)
        else:
            self._refresh(config)

    def _copy_text(self, text, button=None):
        QGuiApplication.clipboard().setText(text)
        if button is not None:
            original = button.text()
            button.setText("已复制")
            QTimer.singleShot(1400, lambda: button.setText(original))

    def _copy_field(self, key):
        self._copy_text(self._fields[key].text())
        self._feedback(f"已复制 { {'url':'URL','user':'User','password':'Password'}[key] }")

    def _allow_lan(self):
        if self._dirty() and not self._save():
            return
        self.allow.setEnabled(False)
        self.allow.setText("等待授权…")
        self._feedback("请在 Windows 管理员提示中点“是”，无需在 PowerShell 中输入命令。")
        try:
            self._firewall_files = self._on_allow()
        except (ValueError, OSError) as error:
            self.allow.setEnabled(True)
            self.allow.setText("修复局域网连接")
            self._feedback(str(error), True)
            return
        self.allow.setText("正在修复…")
        self._firewall_deadline = time.monotonic() + 120
        self._feedback("正在配置局域网连接，请稍候…")
        self._firewall_timer.start()

    def _check_firewall(self):
        if self._firewall_files is None:
            self._firewall_timer.stop()
            return
        root, result = self._firewall_files
        try:
            with open(result, encoding="utf-8-sig") as stream:
                outcome = json.load(stream)
            if (not isinstance(outcome, dict) or type(outcome.get("ok")) is not bool or
                    not isinstance(outcome.get("message"), str)):
                raise ValueError("修复结果内容不完整")
            message, failed = outcome["message"], not outcome["ok"]
        except (FileNotFoundError, json.JSONDecodeError, UnicodeDecodeError):
            if time.monotonic() < self._firewall_deadline:
                return
            message, failed = "未收到修复结果。请确认 Windows 管理员提示已点“是”，然后重试。", True
        except (OSError, ValueError) as error:
            if getattr(error, "winerror", None) in (32, 33) and time.monotonic() < self._firewall_deadline:
                return
            message, failed = "无法读取修复结果：" + str(error), True
        self._firewall_timer.stop()
        self.allow.setEnabled(True)
        self.allow.setText("修复局域网连接")
        self._feedback(message, failed)
        for name in ("configure.ps1", "result.json"):
            try:
                os.remove(os.path.join(root, name))
            except OSError:
                pass
        try:
            os.rmdir(root)
        except OSError:
            pass
        self._firewall_files = None


class QrInputDialog(CardDialog):
    """二维码生成 · 输入卡片：多行文本 + 取消/生成（主钮）。"""

    def __init__(self, on_top=True, parent=None, theme="dark"):
        super().__init__("码", "二维码生成", "文本 / 链接均可", on_top=on_top, parent=parent, theme=theme)
        self.edit = QPlainTextEdit(self.body)
        self.edit.setPlaceholderText("输入文本或链接，例如 https://…")
        self.edit.setMinimumHeight(120)
        self.content_lay.addWidget(self.edit)
        row = QHBoxLayout()
        row.addStretch()
        cancel = QPushButton("取消", self.body)
        cancel.setCursor(Qt.PointingHandCursor)
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        self.ok = QPushButton("生成", self.body)
        self.ok.setObjectName("primary")
        self.ok.setCursor(Qt.PointingHandCursor)
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.accept)
        row.addWidget(self.ok)
        self.content_lay.addLayout(row)
        self.edit.setFocus()

    def text(self):
        return self.edit.toPlainText().strip()


class QrResultDialog(CardDialog):
    """二维码生成 · 结果卡片：白底码图（扫码可靠性底线）＋保存路径 + 复制路径/完成。"""

    def __init__(self, pm, path, on_top=True, parent=None, theme="dark"):
        super().__init__("码", "二维码已生成", "已复制到剪贴板", on_top=on_top, parent=parent, theme=theme)
        self.path = path
        self._holder = QFrame(self.body)
        self._holder.setObjectName("qrHolder")
        hv = QVBoxLayout(self._holder)
        hv.setContentsMargins(14, 14, 14, 14)
        img = QLabel(self._holder)
        img.setAlignment(Qt.AlignCenter)
        img.setPixmap(pm.scaled(220, 220, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        hv.addWidget(img)
        self.content_lay.addWidget(self._holder, 0, Qt.AlignHCenter)
        self._tip_lbl = QLabel(f"已保存：{path}", self.body)
        self._tip_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.content_lay.addWidget(self._tip_lbl)
        row = QHBoxLayout()
        row.addStretch()
        self.btn_copy = QPushButton("复制路径", self.body)
        self.btn_copy.setCursor(Qt.PointingHandCursor)
        self.btn_copy.clicked.connect(self._copy_path)
        row.addWidget(self.btn_copy)
        done = QPushButton("完成", self.body)
        done.setObjectName("primary")
        done.setCursor(Qt.PointingHandCursor)
        done.clicked.connect(self.accept)
        row.addWidget(done)
        self.content_lay.addLayout(row)
        self.apply_theme(self._theme)

    def apply_theme(self, theme="dark"):
        super().apply_theme(theme)
        if not hasattr(self, "_holder"):
            return
        t = G.tokens(self._theme)
        bd = "none" if t["is_dark"] else "1px solid rgba(15,23,42,16)"
        self._holder.setStyleSheet(f"QFrame#qrHolder {{ background:#ffffff; border:{bd}; border-radius:10px; }}")
        self._tip_lbl.setStyleSheet(f"color:{t['tx2']}; font-size:11px; background:transparent;")

    def _copy_path(self):
        QGuiApplication.clipboard().setText(self.path)
        self.btn_copy.setText("已复制 ✓")


class HotkeyDialog(CardDialog):
    """快捷键设置卡（R92）：行=动作名+组合按钮；点按钮进捕获态后直接按新组合，
    Esc 取消捕获；保存前校验有效组合与相互冲突，结果从 self.cur 带出。
    hk_parse 由调用方注入（避免 widgets → main 反向依赖）。"""

    def __init__(self, actions, cur, hk_parse, on_top=True, parent=None, extra=None, theme="dark"):
        super().__init__("键", "快捷键设置", "点组合按钮后按新键 · Esc 取消捕获",
                         on_top=on_top, parent=parent, theme=theme)
        self._actions = list(actions)
        self._hk_parse = hk_parse
        self.cur = dict(cur)
        # R131 第二组（可选）：截图工具单键——extra={"title","actions","cur"}，
        # btns 键加 "tool:" 前缀与全局组同表，结果从 self.cur2 带出；无修饰单键即有效。
        self._extra = extra
        self._eactions = list(extra["actions"]) if extra else []
        self.cur2 = dict(extra["cur"]) if extra else {}
        self.cap = {"key": None}
        self._key_filter_on = False
        self._held_capture_keys = set()
        self.btns = {}
        self._action_labels = []
        self._extra_title_lbl = None
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(6)
        for row, (key, label) in enumerate(self._actions):
            lb = QLabel(label, self.body)
            self._action_labels.append(lb)
            grid.addWidget(lb, row, 0)
            b = QPushButton(self.cur[key], self.body)
            b.setObjectName("hk")
            b.setMinimumWidth(190)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self._start_cap(k))
            grid.addWidget(b, row, 1)
            self.btns[key] = b
        self.content_lay.addLayout(grid)
        if self._extra:
            self._extra_title_lbl = QLabel(self._extra["title"], self.body)
            self.content_lay.addWidget(self._extra_title_lbl)
            grid2 = QGridLayout()
            grid2.setHorizontalSpacing(12)
            grid2.setVerticalSpacing(6)
            for row, (key, label) in enumerate(self._eactions):
                lb = QLabel(label, self.body)
                self._action_labels.append(lb)
                grid2.addWidget(lb, row, 0)
                b = QPushButton(self.cur2[key], self.body)
                b.setObjectName("hk")
                b.setMinimumWidth(90)
                b.setCursor(Qt.PointingHandCursor)
                b.clicked.connect(lambda _=False, k="tool:" + key: self._start_cap(k))
                grid2.addWidget(b, row, 1)
                self.btns["tool:" + key] = b
            self.content_lay.addLayout(grid2)
        self.info = QLabel("", self.body)
        self.content_lay.addWidget(self.info)
        row = QHBoxLayout()
        row.addStretch()
        cancel = QPushButton("取消", self.body)
        cancel.setCursor(Qt.PointingHandCursor)
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        save = QPushButton("保存并应用", self.body)
        save.setObjectName("primary")
        save.setCursor(Qt.PointingHandCursor)
        save.clicked.connect(self._save)
        row.addWidget(save)
        self.content_lay.addLayout(row)
        self.apply_theme(self._theme)

    def apply_theme(self, theme="dark"):
        super().apply_theme(theme)
        if not hasattr(self, "_action_labels"):
            return
        t = G.tokens(self._theme)
        is_dark = t["is_dark"]
        for lb in self._action_labels:
            lb.setStyleSheet(f"color:{t['tx']}; font-size:12.5px; background:transparent;")
        if self._extra_title_lbl is not None:
            self._extra_title_lbl.setStyleSheet(
                f"color:{t['tx2']}; font-size:11.5px; background:transparent;"
                f"border-top:1px solid {t['div_css']}; padding-top:10px; margin-top:4px;"
            )
        self.info.setStyleSheet(f"color:{'#fbbf24' if is_dark else '#d97706'}; font-size:11.5px; background:transparent;")
        cap_bd = "#60a5fa" if is_dark else "#2563eb"
        cap_fg = "#93c5fd" if is_dark else "#1d4ed8"
        cap_bg = "rgba(59,130,246,30)" if is_dark else "rgba(37,99,235,20)"
        hk_bg = "#23252c" if is_dark else "#ffffff"
        hk_hv = "#2d303a" if is_dark else "#eef4ff"
        hk_bd = "rgba(255,255,255,20)" if is_dark else "rgba(15,23,42,20)"
        self.setStyleSheet(self._card_base_qss + f"""
        QPushButton#hk {{ font-family:Consolas,'Microsoft YaHei UI'; font-size:12.5px;
          background:{hk_bg}; border:1px solid {hk_bd}; border-radius:8px; padding:6px 14px; color:{t['tx']}; }}
        QPushButton#hk:hover {{ background:{hk_hv}; border-color:{t['accent']}; }}
        QPushButton#hk[cap="true"] {{ border:1.5px solid {cap_bd}; color:{cap_fg};
          background:{cap_bg}; font-weight:600; }}
        """)

    def _start_cap(self, k):
        self.cap["key"] = None if self.cap["key"] == k else k   # 再点同一钮=退出捕获
        self.info.setText("")
        self._paint()
        if self.cap["key"]:
            self.btns[k].setFocus(Qt.MouseFocusReason)

    def showEvent(self, ev):
        super().showEvent(ev)
        if not self._key_filter_on:
            QGuiApplication.instance().installEventFilter(self)
            self._key_filter_on = True

    def hideEvent(self, ev):
        if self._key_filter_on:
            QGuiApplication.instance().removeEventFilter(self)
            self._key_filter_on = False
        self.cap["key"] = None
        self._held_capture_keys.clear()
        super().hideEvent(ev)

    def eventFilter(self, obj, ev):
        if obj is self and ev.type() == QEvent.WindowDeactivate:
            if getattr(self, "cap", {}).get("key"):
                self.cap["key"] = None
                self._paint()
            if hasattr(self, "_held_capture_keys"):
                self._held_capture_keys.clear()
        owned = isinstance(obj, QWidget) and (obj is self or self.isAncestorOf(obj))
        if owned and hasattr(self, "_held_capture_keys"):
            kind = ev.type()
            if kind in (QEvent.ShortcutOverride, QEvent.KeyPress, QEvent.KeyRelease):
                active = bool(self.cap["key"])
                held = ev.key() in self._held_capture_keys
                if active or held:
                    ev.accept()
                    if kind == QEvent.KeyPress:
                        self._held_capture_keys.add(ev.key())
                        if active and not ev.isAutoRepeat():
                            self._capture_key(ev)
                    elif kind == QEvent.KeyRelease:
                        if not ev.isAutoRepeat():
                            self._held_capture_keys.discard(ev.key())
                        if active:
                            self._preview_modifiers(ev.modifiers())
                    return True
        return super().eventFilter(obj, ev)

    @staticmethod
    def _modifier_names(mods):
        return [name for flag, name in ((Qt.ControlModifier, "Ctrl"), (Qt.AltModifier, "Alt"),
                                       (Qt.ShiftModifier, "Shift"), (Qt.MetaModifier, "Win"))
                if mods & flag]

    def _preview_modifiers(self, mods):
        k = self.cap["key"]
        if k:
            parts = self._modifier_names(mods)
            tip = "按下新键…" if k.startswith("tool:") else "按下新组合…"
            self.btns[k].setText("+".join(parts + ["…"]) if parts else tip)

    def _paint(self):
        for k, b in self.btns.items():
            on = self.cap["key"] == k
            tool = k.startswith("tool:")
            cur = self.cur2[k[5:]] if tool else self.cur[k]
            tip = "按下新键…" if tool else "按下新组合…"   # 老锁断言后者，文案分组保留
            b.setText(tip if on else cur)
            b.setProperty("cap", "true" if on else "false")
            b.style().unpolish(b)
            b.style().polish(b)

    def keyPressEvent(self, ev):
        if not self.cap["key"]:
            super().keyPressEvent(ev)              # 未捕获：走 CardDialog（Esc 关窗）
            return
        ev.accept()
        self._capture_key(ev)

    def _capture_key(self, ev):
        k = self.cap["key"]
        if not k or ev.isAutoRepeat():
            return
        if ev.key() in (Qt.Key_Control, Qt.Key_Alt, Qt.Key_Shift, Qt.Key_Meta,
                        Qt.Key_AltGr, Qt.Key_NumLock, Qt.Key_CapsLock):
            self._preview_modifiers(ev.modifiers())
            return                                  # 等修饰键后的主键
        parts = self._modifier_names(ev.modifiers())
        if ev.key() == Qt.Key_Escape:               # 捕获中 Esc=取消捕获（不关窗）
            self.cap["key"] = None
            self.info.setText("")
            self._paint()
            return
        name = QKeySequence(ev.key()).toString(QKeySequence.PortableText)
        if not name:
            self.info.setText("暂不支持此按键，请换一个键")
            return                                  # 不支持的键
        if k.startswith("tool:"):                   # 截图工具键：无修饰单键（拒 Ctrl/Alt/Win）
            if parts and parts != ["Shift"]:
                self.info.setText("截图工具键只支持单键，可配合 Shift")
                return
            if len(name) != 1 and not name.startswith("F"):
                self.info.setText("截图工具键请使用字母、数字或功能键")
                return                              # 单字符或功能键
            self.cur2[k[5:]] = name.upper()
        else:
            if not parts:                           # 全局热键必须带修饰键
                self.info.setText("全局快捷键需要包含 Ctrl、Alt、Shift 或 Win")
                return
            if self._hk_parse("+".join(parts + [name])) is None:
                self.info.setText("暂不支持此组合，请换一个键")
                return                              # 不支持的键
            self.cur[k] = "+".join(parts + [name])
        self.cap["key"] = None
        self.info.setText("")
        self._paint()

    def _save(self):
        seen = {}
        for key, label in self._actions:
            if self._hk_parse(self.cur[key]) is None:
                self.info.setText(f"「{self.cur[key]}」不是有效组合")
                return
            if self.cur[key] in seen:
                self.info.setText(f"与「{seen[self.cur[key]]}」的快捷键冲突")
                return
            seen[self.cur[key]] = key
        seen2 = {}
        for key, label in self._eactions:           # R131 工具键组内查重（与全局组命名空间独立）
            v = self.cur2[key]
            if not v:
                self.info.setText(f"「{label}」的键位不能为空")
                return
            if v in seen2:
                self.info.setText(f"工具键与「{seen2[v]}」重复")
                return
            seen2[v] = label
        self.accept()


# ---------- 番茄钟（真实节拍：专注→休息自动循环、第 4 个进长休、提示音+托盘通知、今日计数落盘） ----------
class PomodoroWindow(QWidget):
    """R146 mac 化 + R332 双主题同步：统一插件壳；开始钮 accent 实心主钮，重置次钮。"""

    def __init__(self, settings, notify=None, save=None, theme=None):
        super().__init__(None)
        self._theme = theme or (settings.get("theme", "dark") if isinstance(settings, dict) else "dark")
        self._theme = "light" if self._theme == "light" else "dark"
        self.setWindowTitle(f"{C.APP_NAME} · 番茄钟")
        self.resize(340, 330)
        self.work = int(settings.get("pomodoro_work", 25))
        self.rest = int(settings.get("pomodoro_rest", 5))
        self.long_rest = self.rest * 3
        self.settings = settings
        self._save = save or (lambda: C.save_settings(settings))   # 冒烟可传 no-op，不污染真设置
        self.notify = notify
        today = date.today().isoformat()
        if settings.get("pomodoro_done_date") != today:
            self._done_today = 0
        else:
            self._done_today = int(settings.get("pomodoro_done", 0))
        settings["pomodoro_done_date"] = today
        self.state = "idle"      # idle / work / rest / pause
        self.left = 0
        self._long_rest_now = False
        self._paused_from = "work"
        bl, _sub, = _plugin_shell(self, "番茄钟", min_size=(300, 280), theme=self._theme)
        lay = QVBoxLayout()
        lay.setContentsMargins(6, 6, 6, 4)
        lay.setSpacing(10)
        self.phase = QLabel("番茄钟")
        self.phase.setAlignment(Qt.AlignCenter)
        self.clock = QLabel(f"{self.work:02d}:00")
        self.clock.setAlignment(Qt.AlignCenter)
        self.count = QLabel(f"今日完成 ×{self._done_today}")
        self.count.setAlignment(Qt.AlignCenter)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.go = QPushButton("开始")
        self.go.setObjectName("primaryBtn")           # R146：主操作 accent 实心（mac 主钮语义）
        self.go.setCursor(Qt.PointingHandCursor)
        self.go.clicked.connect(self.toggle)
        rst = QPushButton("重置")
        rst.setCursor(Qt.PointingHandCursor)
        rst.clicked.connect(self.reset)
        row.addWidget(self.go)
        row.addWidget(rst)
        lay.addWidget(self.phase)
        lay.addWidget(self.clock)
        lay.addWidget(self.count)
        lay.addLayout(row)
        bl.addLayout(lay, 1)
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.tick)
        self.apply_theme(self._theme)

    def apply_theme(self, theme="dark"):
        self._theme = "light" if theme == "light" else "dark"
        t = G.tokens(self._theme)
        is_dark = t["is_dark"]
        apply_plugin_shell_theme(self, self._theme)
        self.setStyleSheet(build_plugin_qss(self._theme))
        self.phase.setStyleSheet(f"color:{t['tx2']};font-size:12px;background:transparent;")
        self.clock.setStyleSheet(
            f"font-size:52px;font-weight:800;letter-spacing:2px;color:{t['tx']};"
            f"font-family:'Segoe UI','Microsoft YaHei UI';background:transparent;"
        )
        self.count.setStyleSheet(
            f"color:{'#22c55e' if is_dark else '#16a34a'};font-size:12px;font-weight:600;background:transparent;"
        )

    def toggle(self):
        if self.state == "idle":
            self.state = "work"
            self.left = self.work * 60
            self.timer.start()
        elif self.state in ("work", "rest"):
            self._paused_from = self.state
            self.state = "pause"
            self.timer.stop()
        elif self.state == "pause":
            self.state = self._paused_from
            self.timer.start()
        self.refresh()

    def reset(self):
        self.timer.stop()
        self.state = "idle"
        self.left = 0
        self._long_rest_now = False
        self.refresh()

    def tick(self):
        self.left -= 1
        if self.left <= 0:
            if self.isVisible():
                winsound.MessageBeep()
            if self.state == "work":
                self._done_today += 1
                self.settings["pomodoro_done"] = self._done_today
                self._save()
                if self._done_today % 4 == 0:
                    self.state = "rest"
                    self.left = self.long_rest * 60
                    self._long_rest_now = True
                    self._flash(f"第 {self._done_today} 个番茄完成，长休 {self.long_rest} 分钟")
                else:
                    self.state = "rest"
                    self.left = self.rest * 60
                    self._long_rest_now = False
                    self._flash(f"专注完成，休息 {self.rest} 分钟")
            else:
                self.state = "work"
                self.left = self.work * 60
                self._long_rest_now = False
                self._flash("休息结束，开始下一个番茄")
        self.refresh()

    def _flash(self, msg):
        self.phase.setText(msg)
        if self.notify:
            self.notify(f"{C.APP_NAME} · 番茄钟", msg)
        QTimer.singleShot(3000, self.refresh)

    def refresh(self):
        self.count.setText(f"今日完成 ×{self._done_today}")
        if self.state == "idle":
            self.setWindowTitle(f"{C.APP_NAME} · 番茄钟")
            self.phase.setText("番茄钟")
            self.clock.setText(f"{self.work:02d}:00")
            self.go.setText("开始")
        elif self.state == "work":
            self.setWindowTitle(f"{C.APP_NAME} · 番茄钟 [{self.left // 60:02d}:{self.left % 60:02d}] 专注")
            self.phase.setText("专注中")
            self.clock.setText(f"{self.left // 60:02d}:{self.left % 60:02d}")
            self.go.setText("暂停")
        elif self.state == "pause":
            self.setWindowTitle(f"{C.APP_NAME} · 番茄钟 [已暂停]")
            self.phase.setText("已暂停")
            self.clock.setText(f"{self.left // 60:02d}:{self.left % 60:02d}")
            self.go.setText("继续")
        elif self.state == "rest":
            tag = "长休" if self._long_rest_now else "休息"
            self.setWindowTitle(f"{C.APP_NAME} · 番茄钟 [{self.left // 60:02d}:{self.left % 60:02d}] {tag}")
            self.phase.setText("长休息中" if self._long_rest_now else "休息中")
            self.clock.setText(f"{self.left // 60:02d}:{self.left % 60:02d}")
            self.go.setText("暂停")


# ---------- 快记 ----------
class NotesWindow(QWidget):
    """R146 mac 化 + R332 双主题同步：统一插件壳（「已自动保存」副信息并入标题栏副位）。"""

    def __init__(self, seed=None, theme="dark"):
        super().__init__(None)
        self._theme = "light" if theme == "light" else "dark"
        self.setWindowTitle(f"{C.APP_NAME} · 快记")
        self.resize(520, 420)
        bl, self.saved, = _plugin_shell(self, "快记", "已自动保存至 notes.md", theme=self._theme)
        self.edit = QTextEdit()
        base = C.load_notes()
        self.edit.setPlainText(seed + "\n\n" + base if seed else base)
        bl.addWidget(self.edit, 1)
        self._save_timer = QTimer(self)
        self._save_timer.setInterval(800)
        self._save_timer.setSingleShot(True)
        self._save_timer.timeout.connect(self._save)
        self.edit.textChanged.connect(lambda: self._save_timer.start())
        if seed:
            self.edit.document().setModified(True)
            self._save_timer.start()
        self.apply_theme(self._theme)
        QTimer.singleShot(50, self.edit.setFocus)

    def apply_theme(self, theme="dark"):
        self._theme = "light" if theme == "light" else "dark"
        t = G.tokens(self._theme)
        apply_plugin_shell_theme(self, self._theme)
        self.setStyleSheet(build_plugin_qss(self._theme))
        self.edit.setStyleSheet(
            f"background:{t['input_bg_css']};color:{t['tx']};border:1px solid {t['input_border_css']};"
            f"border-radius:8px;padding:8px 10px;font-size:13.5px;line-height:1.5;"
            f"font-family:'Segoe UI','Microsoft YaHei UI';"
        )

    def prepend_text(self, text):
        """剪贴板内容插入现有快记顶部，保留正在编辑且尚未保存的内容。"""
        cursor = self.edit.textCursor()
        cursor.movePosition(QTextCursor.Start)
        cursor.insertText(text + ("\n\n" if not self.edit.document().isEmpty() else ""))
        self.edit.setTextCursor(cursor)
        self.edit.ensureCursorVisible()
        self.edit.setFocus()

    def _save(self):
        try:
            C.save_notes(self.edit.toPlainText())
        except OSError:
            self.saved.setText("保存失败，请检查数据目录")
            return False
        self.edit.document().setModified(False)
        self.saved.setText("已自动保存至 notes.md")
        return True

    def closeEvent(self, event):
        # UI 销毁前完成尚在 800 ms 防抖期内的保存。
        if self._save_timer.isActive() or self.edit.document().isModified():
            self._save_timer.stop()
            if not self._save():
                event.ignore()
                return
        super().closeEvent(event)


# ---------- 剪贴板历史（R68 起只收图片；R156 方卡网格；R332 双主题同步） ----------
def build_clip_qss(theme="dark"):
    t = G.tokens("light" if theme == "light" else "dark")
    is_dark = t["is_dark"]
    card_bg = "#1c1e24" if is_dark else "#ffffff"
    card_bd = "rgba(255,255,255,18)" if is_dark else "rgba(58,80,138,32)"
    card_hv = "#252830" if is_dark else "#f5f8ff"
    thumb_bg = "#111216" if is_dark else "#edf2fb"
    meta_bg = "rgba(16,18,24,205)" if is_dark else "rgba(15,23,42,190)"
    meta_fg = "#d1d7e4" if is_dark else "#ffffff"
    btns_bg = "rgba(24,26,32,240)" if is_dark else "rgba(255,255,255,246)"
    btn_hv = "rgba(255,255,255,24)" if is_dark else "rgba(15,23,42,14)"
    return f"""
QScrollArea{{border:none;background:transparent;}}
QScrollArea > QWidget{{background:transparent;}}
#clipCard{{background:{card_bg};border:1px solid {card_bd};border-radius:10px;}}
#clipCard:hover{{background:{card_hv};border-color:{t['accent']};}}
#clipThumb{{background:{thumb_bg};border-radius:7px;}}
#clipMeta{{color:{meta_fg};font-size:10px;background:{meta_bg};border-radius:5px;padding:0 5px;}}
#clipBtns{{background:{btns_bg};border:none;border-radius:15px;}}
#clipBtns QToolButton{{background:transparent;border:none;border-radius:6px;}}
#clipBtns QToolButton:hover{{background:{btn_hv};}}
QToolButton{{background:transparent;color:{t['tx2']};border:none;border-radius:13px;font-size:13px;padding:0;}}
QToolButton:hover{{background:rgba(37,99,235,160);color:#fff;}}
QToolButton:pressed{{background:{t['btn_primary']};}}
"""


CLIP_QSS = build_clip_qss("dark")


class ClipHistoryWindow(QWidget):
    """剪贴板历史 2.1：图片与文本统一时间线混排、左键直接点击即复制、悬停浮显扩展操作、置顶常用片段与隐私过滤。"""

    CARD = 148
    MAX_CARD = 192
    GAP = 7

    def __init__(self, history, on_pin=None, on_edit_text=None, on_edit_img=None,
                 on_delete=None, on_send=None, theme="dark",
                 text_store=None, on_toggle_pause=None, is_paused=False,
                 record_sensitive=False, on_toggle_sensitive=None):
        super().__init__(None)
        self._theme = "light" if theme == "light" else "dark"
        self.setWindowTitle(f"{C.APP_NAME} · 剪贴板历史")
        self.resize(560, 580)
        bl, self.cnt = _plugin_shell(self, "剪贴板历史", theme=self._theme)
        self.history = history
        self.text_store = text_store
        self.on_toggle_pause = on_toggle_pause
        self.on_toggle_sensitive = on_toggle_sensitive
        self._paused = bool(is_paused)
        self.on_pin = on_pin
        self.on_edit_text = on_edit_text
        self.on_edit_img = on_edit_img
        self.on_delete = on_delete
        self.on_send = on_send
        self.rows = []                  # 兼容引用：当前显示的图片卡片
        self._all_cards = []
        self._mode = "all"              # all | img | text | pinned

        # 顶部控制栏：分段筛选轨道（全部 / 图片 / 文字 / 置顶）+ 隐私监听 + 清空
        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)
        self._tab_track = QFrame(self)
        self._tab_track.setObjectName("clipTabTrack")
        tl = QHBoxLayout(self._tab_track)
        tl.setContentsMargins(3, 3, 3, 3)
        tl.setSpacing(3)

        self._tab_btns = {}
        tab_specs = [("all", "全部"), ("img", "图片")]
        if self.text_store is not None:
            tab_specs += [("text", "文字"), ("pinned", "置顶")]
        for key, label in tab_specs:
            b = QPushButton(label, self._tab_track)
            b.setObjectName("clipSegTab")
            b.setCheckable(True)
            b.setFixedHeight(26)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self._switch_mode(k))
            tl.addWidget(b)
            self._tab_btns[key] = b
        self.btn_tab_img = self._tab_btns["img"]
        self.btn_tab_text = self._tab_btns.get("text", self._tab_btns["all"])
        top_bar.addWidget(self._tab_track)
        top_bar.addStretch(1)

        self.btn_pause = QPushButton("已暂停" if self._paused else "暂停记录", self)
        self.btn_pause.setFixedHeight(30)
        self.btn_pause.setIconSize(QSize(13, 13))
        self.btn_pause.setCheckable(True)
        self.btn_pause.setChecked(self._paused)
        self.btn_pause.setToolTip("临时暂停或恢复剪贴板图片和文字记录")
        self.btn_pause.setCursor(Qt.PointingHandCursor)
        self.btn_pause.toggled.connect(self._on_pause_toggled)
        top_bar.addWidget(self.btn_pause)

        self.btn_clear_text = QPushButton("清空", self)
        self.btn_clear_text.setFixedHeight(30)
        self.btn_clear_text.setIconSize(QSize(13, 13))
        self.btn_clear_text.setToolTip("清空未置顶的文本历史（保留已置顶常用片段）")
        self.btn_clear_text.setCursor(Qt.PointingHandCursor)
        self.btn_clear_text.clicked.connect(self._clear_unpinned_text)
        self.btn_clear_text.setVisible(self.text_store is not None)
        top_bar.addWidget(self.btn_clear_text)
        bl.addLayout(top_bar)

        # 搜索框（常驻，支持搜索文本正文或图片规格/时间）
        self.search_edit = QLineEdit(self)
        self.search_edit.setFixedHeight(32)
        self.search_edit.setPlaceholderText("搜索剪贴板文字或图片规格…")
        self.search_edit.setClearButtonEnabled(True)
        self._search_act = self.search_edit.addAction(
            icons.lucide_icon("search", "#64748b", 13, sw=2.0), QLineEdit.LeadingPosition)
        self.search_edit.textChanged.connect(self._rebuild_feed)
        search_row = QHBoxLayout()
        search_row.setSpacing(12)
        search_row.addWidget(self.search_edit, 1)
        self.sensitive_check = SurfaceCheckBox("记录敏感文本", self, theme=self._theme)
        self.sensitive_check.setCursor(Qt.PointingHandCursor)
        self.sensitive_check.setStyleSheet("background:transparent;font-size:12px;")
        self.sensitive_check.setFixedWidth(30 + self.sensitive_check.fontMetrics().horizontalAdvance(
            self.sensitive_check.text()))
        self.sensitive_check.setToolTip(
            "勾选后，密码等敏感文字也可能以明文保存在本机。\n"
            "取消勾选后，按来源和内容特征过滤新复制的文字。\n"
            "普通文字形式的密码可能漏判，复制前可暂停记录。")
        self.sensitive_check.setChecked(record_sensitive)
        self.sensitive_check.setVisible(self.text_store is not None and callable(on_toggle_sensitive))
        self.sensitive_check.clicked.connect(self._on_sensitive_clicked)
        search_row.addWidget(self.sensitive_check)
        bl.addLayout(search_row)

        # 统一图文混排流
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._feed_body = QWidget()
        self.body_lay = QVBoxLayout(self._feed_body)
        self.body_lay.setContentsMargins(0, 2, 2, 4)
        self.body_lay.setSpacing(self.GAP)
        self.empty = QLabel("暂无剪贴板记录 · 截图或复制文字会自动混排显示在这里")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        self.body_lay.addWidget(self.empty)
        self.scroll.setWidget(self._feed_body)
        self.scroll.viewport().setAutoFillBackground(False)
        self._feed_body.setAutoFillBackground(False)
        bl.addWidget(self.scroll, 1)

        self.hint = QLabel("左键直接点击即复制 · 悬停显示编辑/钉图/置顶等操作 · Shift+点击纯文本复制")
        bl.addWidget(self.hint)

        self._switch_mode("all")
        self.apply_theme(self._theme)

    def _sync_clip_icons(self):
        t = G.tokens(self._theme)
        is_dark = t["is_dark"]
        if self._paused:
            p_col = "#fbbf24" if is_dark else "#b45309"
            self.btn_pause.setIcon(icons.lucide_icon("pause", p_col, 13, sw=2.1))
        else:
            p_col = "#4ade80" if is_dark else "#15803d"
            self.btn_pause.setIcon(icons.lucide_icon("shield", p_col, 13, sw=2.0))
        self.btn_clear_text.setIcon(icons.lucide_icon("trash-2", t["tx2"], 13, sw=2.0))
        if hasattr(self, "_search_act") and self._search_act is not None:
            self._search_act.setIcon(icons.lucide_icon("search", t["tx3"], 13, sw=2.0))

    def _switch_mode(self, mode):
        if mode not in self._tab_btns:
            mode = "all"
        self._mode = mode
        for k, btn in self._tab_btns.items():
            btn.setChecked(k == mode)
        self._rebuild_feed()

    def _on_pause_toggled(self, paused):
        self._paused = bool(paused)
        self.btn_pause.setText("已暂停" if self._paused else "暂停记录")
        self._sync_clip_icons()
        if callable(self.on_toggle_pause):
            self.on_toggle_pause(self._paused)
        self._feedback("已暂停剪贴板记录" if self._paused else "已恢复剪贴板记录")

    def _on_sensitive_clicked(self, enabled):
        if not self.on_toggle_sensitive(enabled):
            self.sensitive_check.setChecked(not enabled)
            self._feedback("设置保存失败，请重试")
            return
        self._feedback("敏感文字也可能以明文保存在本机" if enabled
                       else "已开启来源和内容过滤，仅对新复制的文字生效")

    def _clear_unpinned_text(self):
        if self.text_store is None:
            return
        self.text_store.clear_unpinned()
        self._rebuild_feed()
        self._feedback("已清空未置顶文本，已置顶常用片段安全保留")

    def refresh_text_entries(self):
        self._rebuild_feed()

    def prepend_entry(self, entry):
        self._rebuild_feed()

    def _collect_mixed_entries(self):
        """合并图片与文本历史：置顶优先，其余严格按时间戳倒序混排。"""
        q = self.search_edit.text().strip().lower()
        mode = self._mode
        merged = []

        if mode in ("all", "img"):
            for e in list(self.history):
                if e.get("t") != "img":
                    continue
                if q:
                    w, h = e.get("size", (0, 0))
                    at_s = time.strftime("%m-%d %H:%M", time.localtime(e.get("at", 0)))
                    hay = f"图片 image {w}x{h} {w}×{h} {at_s}".lower()
                    if q not in hay:
                        continue
                merged.append((0, float(e.get("at", 0.0)), "img", e))

        if self.text_store is not None and mode in ("all", "text", "pinned"):
            for item in self.text_store.list_items(q, limit=80):
                is_pin = bool(item.get("pinned"))
                if mode == "pinned" and not is_pin:
                    continue
                merged.append((1 if is_pin else 0, float(item.get("at", 0.0)), "text", item))

        merged.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return merged

    def _rebuild_feed(self):
        # 清空旧卡片（保留 self.empty）
        for card in self._all_cards:
            card.setParent(None)
            card.deleteLater()
        self._all_cards.clear()
        self.rows.clear()
        while self.body_lay.count():
            it = self.body_lay.takeAt(0)
            w = it.widget()
            if w is not None and w is not self.empty:
                w.setParent(None)
                w.deleteLater()

        entries = self._collect_mixed_entries()
        self.body_lay.addWidget(self.empty)
        if not entries:
            if self.search_edit.text().strip():
                self.empty.setText("未找到匹配的剪贴板记录")
            elif self._mode == "pinned":
                self.empty.setText("暂无置顶片段 · 悬停文字卡片点击图钉即可置顶常用内容")
            elif self._mode == "img":
                self.empty.setText("暂无图片记录 · 截图或复制图片会自动出现在这里")
            else:
                self.empty.setText("暂无剪贴板记录 · 截图或复制文字会自动混排显示在这里")
            self.empty.show()
        else:
            self.empty.hide()
            for _pin, _at, kind, payload in entries:
                if kind == "img":
                    card = _ClipCard(payload, self)
                    self.rows.append(card)
                else:
                    card = _ClipTextCard(payload, self)
                self._all_cards.append(card)
                self.body_lay.addWidget(card)
        self.body_lay.addStretch(1)
        self._recount()

    def apply_theme(self, theme="dark"):
        self._theme = "light" if theme == "light" else "dark"
        t = G.tokens(self._theme)
        is_dark = t["is_dark"]
        apply_plugin_shell_theme(self, self._theme)
        self.setStyleSheet(build_plugin_qss(self._theme) + build_clip_qss(self._theme))
        if is_dark:
            self._tab_track.setStyleSheet(
                "QFrame#clipTabTrack{background:rgba(255,255,255,10);border:1px solid rgba(255,255,255,16);border-radius:9px;}"
                "QPushButton#clipSegTab{background:transparent;color:#9aa5b8;border:1px solid transparent;"
                "border-radius:7px;padding:0 10px;font-size:12px;font-weight:500;font-family:'Segoe UI','Microsoft YaHei UI';}"
                "QPushButton#clipSegTab:hover{background:rgba(255,255,255,14);color:#e2e8f0;}"
                "QPushButton#clipSegTab:checked{background:rgba(59,130,246,56);color:#ffffff;"
                "border:1px solid rgba(96,165,250,130);font-weight:600;}"
            )
        else:
            self._tab_track.setStyleSheet(
                "QFrame#clipTabTrack{background:rgba(226,234,248,210);border:1px solid rgba(58,80,138,24);border-radius:9px;}"
                "QPushButton#clipSegTab{background:transparent;color:#475569;border:1px solid transparent;"
                "border-radius:7px;padding:0 10px;font-size:12px;font-weight:500;font-family:'Segoe UI','Microsoft YaHei UI';}"
                "QPushButton#clipSegTab:hover{background:rgba(255,255,255,155);color:#0b0f19;}"
                "QPushButton#clipSegTab:checked{background:#ffffff;color:#1d4ed8;"
                "border:1px solid rgba(37,99,235,76);font-weight:600;}"
            )
        util_bg = "#1c1e24" if is_dark else "#ffffff"
        util_hv = "#262934" if is_dark else "#f1f5fd"
        util_bd = "rgba(255,255,255,16)" if is_dark else "rgba(58,80,138,26)"
        self.btn_clear_text.setStyleSheet(
            f"QPushButton{{background:{util_bg};color:{t['tx2']};border:1px solid {util_bd};border-radius:8px;"
            f"padding:0 10px;font-size:12px;font-weight:500;font-family:'Segoe UI','Microsoft YaHei UI';}}"
            f"QPushButton:hover{{background:{util_hv};color:{t['tx']};}}"
        )
        pause_fg = "#fbbf24" if is_dark else "#b45309"
        pause_bg = "rgba(245,158,11,26)" if is_dark else "#fef3c7"
        pause_bd = "rgba(245,158,11,96)" if is_dark else "rgba(217,119,6,84)"
        self.btn_pause.setStyleSheet(
            f"QPushButton{{background:{util_bg};color:{t['tx2']};border:1px solid {util_bd};border-radius:8px;"
            f"padding:0 10px;font-size:12px;font-weight:500;font-family:'Segoe UI','Microsoft YaHei UI';}}"
            f"QPushButton:hover{{background:{util_hv};color:{t['tx']};}}"
            f"QPushButton:checked{{background:{pause_bg};color:{pause_fg};border:1px solid {pause_bd};font-weight:600;}}"
        )
        self.search_edit.setStyleSheet(
            f"QLineEdit{{background:{t['input_bg_css']};color:{t['tx']};border:1px solid {t['input_border_css']};"
            f"border-radius:8px;padding:0 9px;font-size:12px;font-family:'Segoe UI','Microsoft YaHei UI';}}"
            f"QLineEdit:focus{{border-color:{t['accent']};}}"
        )
        self.scroll.setStyleSheet(
            "QScrollArea,QScrollArea>QWidget>QWidget{background:transparent;border:none;}"
            "QScrollBar:vertical{background:transparent;width:5px;}"
            f"QScrollBar::handle:vertical{{background:{t['scroll_handle']};border-radius:2px;min-height:28px;}}"
            "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}"
            "QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical{background:none;}"
        )
        self._sync_clip_icons()
        self.sensitive_check.set_theme(self._theme)
        self.empty.setStyleSheet(f"color:{t['tx3']};font-size:12.5px;padding:44px 16px;background:transparent;")
        self.hint.setStyleSheet(f"color:{t['tx3']};font-size:11.5px;background:transparent;")
        for card in self._all_cards:
            if hasattr(card, "apply_theme"):
                card.apply_theme(self._theme)

    def _recount(self):
        img_n = sum(1 for e in self.history if e.get("t") == "img")
        txt_n = self.text_store.count_items("") if self.text_store is not None else 0
        total = img_n + txt_n
        self.cnt.setText(f"{len(self._all_cards)} / {total} 条" if self.search_edit.text().strip() or self._mode != "all" else f"{total} 条")

    def _feedback(self, text):
        self.hint.setText(text)
        self.hint.setStyleSheet("color:#22c55e;font-size:11.5px;background:transparent;")


class _ClipTextCard(QFrame):
    """图文混排中的文本卡片：左键直接点击复制（Shift+点击纯文本），悬停在右下浮显操作按钮。"""

    def __init__(self, item, win):
        super().__init__(win._feed_body)
        self.item = item
        self.win = win
        self.setObjectName("clipCard")
        self.setCursor(Qt.PointingHandCursor)

        cl = QVBoxLayout(self)
        cl.setContentsMargins(12, 10, 12, 9)
        cl.setSpacing(6)

        preview = " ".join((item.get("v") or "").splitlines())
        if len(preview) > 150:
            preview = preview[:150] + "…"
        self._txt_lbl = QLabel(preview, self)
        self._txt_lbl.setWordWrap(True)
        self._txt_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
        cl.addWidget(self._txt_lbl)

        foot = QHBoxLayout()
        foot.setContentsMargins(0, 0, 0, 0)
        foot.setSpacing(6)
        self._pin_pill = None
        if item.get("pinned"):
            self._pin_pill = QLabel("置顶", self)
            self._pin_pill.setAttribute(Qt.WA_TransparentForMouseEvents)
            foot.addWidget(self._pin_pill)
        at = time.strftime("%m-%d %H:%M", time.localtime(item.get("at", time.time())))
        src = f" · {item['source']}" if item.get("source") else ""
        self._meta_lbl = QLabel(f"文本 · {len(item.get('v') or '')} 字 · {at}{src}", self)
        self._meta_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
        foot.addWidget(self._meta_lbl, 1)
        cl.addLayout(foot)

        # 悬停浮显操作胶囊（右上绝对定位，平时隐藏，不占静态空间）
        self.btns = QWidget(self)
        self.btns.setObjectName("clipBtns")
        bl = QHBoxLayout(self.btns)
        bl.setContentsMargins(5, 3, 5, 3)
        bl.setSpacing(2)
        self.act_plain = self._mk_btn(bl, "copy", "纯文本复制（剥离网页/Word格式）", self._copy_plain)
        self.act_pin = self._mk_btn(bl, "pin", "取消置顶" if item.get("pinned") else "置顶常用片段", self._toggle_pin)
        self.act_del = self._mk_btn(bl, "x", "删除记录", self._del)
        sh = QGraphicsDropShadowEffect(self.btns)
        sh.setBlurRadius(12)
        sh.setOffset(0, 2)
        self.btns.setGraphicsEffect(sh)
        self.btns.adjustSize()
        self.btns.setVisible(False)
        self.btns.raise_()
        self.apply_theme(getattr(win, "_theme", "dark"))

    def _mk_btn(self, bl, name, tip, fn):
        b = QToolButton(self.btns)
        b.setIconSize(QSize(13, 13))
        b.setToolTip(tip)
        b.setFixedSize(25, 25)
        b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(fn)
        bl.addWidget(b)
        return b

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self.btns.adjustSize()
        self.btns.move(max(8, self.width() - self.btns.width() - 8), 8)

    def enterEvent(self, ev):
        self.btns.adjustSize()
        self.btns.move(max(8, self.width() - self.btns.width() - 8), 8)
        self.btns.setVisible(True)
        self.btns.raise_()
        super().enterEvent(ev)

    def leaveEvent(self, ev):
        self.btns.setVisible(False)
        super().leaveEvent(ev)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            if ev.modifiers() & Qt.ShiftModifier:
                self._copy_plain()
            else:
                QGuiApplication.clipboard().setText(self.item["v"])
                self.win._feedback("已复制文本 · Shift+点击可纯文本粘贴")
        super().mousePressEvent(ev)

    def _copy_plain(self):
        import clipboard_pro
        QGuiApplication.clipboard().setText(clipboard_pro.strip_plain_text(self.item["v"]))
        self.win._feedback("已纯文本复制（已剥离所有网页/Word 格式）")

    def _toggle_pin(self):
        if self.win.text_store is None:
            return
        new_pin = not bool(self.item.get("pinned"))
        self.win.text_store.set_pinned(self.item["id"], new_pin)
        self.win._rebuild_feed()
        self.win._feedback("已置顶常用片段" if new_pin else "已取消置顶")

    def _del(self):
        if self.win.text_store is None:
            return
        self.win.text_store.delete_item(self.item["id"])
        self.win._rebuild_feed()
        self.win._feedback("已删除文本记录")

    def apply_theme(self, theme="dark"):
        t = G.tokens(theme)
        is_dark = t["is_dark"]
        pinned = bool(self.item.get("pinned"))
        self._txt_lbl.setStyleSheet(f"color:{t['tx']};font-size:12.5px;line-height:1.45;background:transparent;border:none;")
        self._meta_lbl.setStyleSheet(f"color:{t['tx3']};font-size:11px;background:transparent;border:none;")
        if self._pin_pill is not None:
            p_fg = "#93c5fd" if is_dark else "#1d4ed8"
            p_bg = "rgba(59,130,246,32)" if is_dark else "#dbeafe"
            self._pin_pill.setStyleSheet(
                f"color:{p_fg};background:{p_bg};border:none;border-radius:5px;"
                f"padding:1px 6px;font-size:10.5px;font-weight:600;"
            )
        fg = "#d1d7e4" if is_dark else "#1e293b"
        danger = "#f87171" if is_dark else "#dc2626"
        self.act_plain.setIcon(icons.lucide_icon("copy", fg, 13))
        self.act_pin.setIcon(icons.lucide_icon("pin", t["accent"] if pinned else fg, 13))
        self.act_del.setIcon(icons.lucide_icon("x", danger, 13))
        eff = self.btns.graphicsEffect()
        if isinstance(eff, QGraphicsDropShadowEffect):
            eff.setColor(QColor(0, 0, 0, 120) if is_dark else QColor(15, 23, 42, 48))


class _ClipCard(QFrame):
    """图文混排中的图片宽卡：左缩略图 + 右规格时间；左键直接点击即复制图片，悬停浮显编辑/钉图/发手机/删除操作胶囊。"""

    def __init__(self, entry, win):
        super().__init__(win._feed_body)
        self.setObjectName("clipCard")
        self.entry = entry
        self.win = win
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(86)

        e = entry
        at = time.strftime("%m-%d %H:%M", time.localtime(e.get("at", time.time())))
        img = self._preview_image()
        self._preview_pixmap = QPixmap.fromImage(img.scaled(
            QSize(216, 136), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        width, height = e.get("size", (img.width(), img.height()))

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 8, 12, 8)
        lay.setSpacing(12)

        self.thumb = QLabel(self)
        self.thumb.setObjectName("clipThumb")
        self.thumb.setAlignment(Qt.AlignCenter)
        self.thumb.setFixedSize(108, 70)
        self.thumb.setAttribute(Qt.WA_TransparentForMouseEvents)
        if not self._preview_pixmap.isNull():
            self.thumb.setPixmap(self._preview_pixmap.scaled(
                QSize(102, 64), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        lay.addWidget(self.thumb)

        info_col = QVBoxLayout()
        info_col.setContentsMargins(0, 2, 0, 2)
        info_col.setSpacing(5)
        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(6)
        self._img_badge = QLabel("图片", self)
        self._img_badge.setAttribute(Qt.WA_TransparentForMouseEvents)
        top_row.addWidget(self._img_badge)
        self._size_lbl = QLabel(f"{width} × {height} px", self)
        self._size_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
        top_row.addWidget(self._size_lbl, 1)
        info_col.addLayout(top_row)

        self.meta = QLabel(f"{at} · 左键点击直接复制", self)
        self.meta.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.meta.setToolTip(f"{width} × {height} px · {at}")
        info_col.addWidget(self.meta)
        info_col.addStretch(1)
        lay.addLayout(info_col, 1)

        # 悬停浮显扩展操作胶囊（编辑 / 钉图 / 发手机 / 删除；左键点击卡片本体即复制）
        self.btns = QWidget(self)
        self.btns.setObjectName("clipBtns")
        bl = QHBoxLayout(self.btns)
        bl.setContentsMargins(6, 3, 6, 3)
        bl.setSpacing(3)
        self.act_edit = self._mk_btn(bl, "pencil", "#c7ccd8", "继续编辑标注", self._edit)
        self.act_pin = self._mk_btn(bl, "pin", "#c7ccd8", "钉住到桌面", self._pin)
        if self.win.on_send:
            self.act_send = self._mk_btn(bl, "smartphone", C.DARK["tx"], "发送到手机", self._send)
            self.act_send.setAccessibleName("发送到手机")
        self.act_del = self._mk_btn(bl, "x", "#f87171", "删除记录", self._del)
        _bs = QGraphicsDropShadowEffect(self.btns)
        _bs.setBlurRadius(12)
        _bs.setOffset(0, 2)
        _bs.setColor(QColor(0, 0, 0, 120))
        self.btns.setGraphicsEffect(_bs)
        self.btns.adjustSize()
        self.btns.setVisible(False)
        self.btns.raise_()
        self.apply_theme(getattr(win, "_theme", "dark"))

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self.btns.adjustSize()
        self.btns.move(max(8, self.width() - self.btns.width() - 10),
                       (self.height() - self.btns.height()) // 2)

    def apply_theme(self, theme="dark"):
        t = G.tokens(theme)
        is_dark = t["is_dark"]
        fg = "#d1d7e4" if is_dark else "#1e293b"
        danger = "#f87171" if is_dark else "#dc2626"
        b_fg = "#93c5fd" if is_dark else "#1d4ed8"
        b_bg = "rgba(59,130,246,30)" if is_dark else "#dbeafe"
        self._img_badge.setStyleSheet(
            f"color:{b_fg};background:{b_bg};border:none;border-radius:5px;"
            f"padding:1px 6px;font-size:10.5px;font-weight:600;"
        )
        self._size_lbl.setStyleSheet(f"color:{t['tx']};font-size:12.5px;font-weight:600;background:transparent;")
        self.meta.setStyleSheet(f"color:{t['tx3']};font-size:11px;background:transparent;")
        self.act_edit.setIcon(icons.lucide_icon("pencil", fg, 13))
        self.act_pin.setIcon(icons.lucide_icon("pin", fg, 13))
        if hasattr(self, "act_send"):
            self.act_send.setIcon(icons.lucide_icon("smartphone", fg, 13))
        self.act_del.setIcon(icons.lucide_icon("x", danger, 13))
        eff = self.btns.graphicsEffect()
        if isinstance(eff, QGraphicsDropShadowEffect):
            eff.setColor(QColor(0, 0, 0, 120) if is_dark else QColor(15, 23, 42, 48))

    def _mk_btn(self, bl, name, color, tip, fn):
        b = QToolButton(self.btns)
        b.setIcon(icons.lucide_icon(name, color, 13))
        b.setIconSize(QSize(13, 13))
        b.setToolTip(tip)
        b.setFixedSize(26, 26)
        b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(fn)
        bl.addWidget(b)
        return b

    def _send(self):
        ok, message = self.win.on_send(self.entry, self._preview_pixmap.toImage())
        self.win._feedback(message)

    def _image(self):
        value = self.entry["v"]
        self._image_error = ""
        if isinstance(value, str):
            if self.entry.get("phone_original"):
                from phone_receive import read_phone_image
                try:
                    return read_phone_image(value)
                except ValueError as error:
                    self._image_error = str(error)
                    return QImage()
            reader = QImageReader(value)
            reader.setAutoTransform(True)
            return reader.read()
        return QImage.fromData(value, "PNG") if isinstance(value, bytes) else value

    def _preview_image(self):
        value = self.entry["v"]
        preview_size = QSize(216, 136)
        if isinstance(value, str):
            if self.entry.get("phone_original"):
                from phone_receive import read_phone_image
                try:
                    return read_phone_image(value, preview_size)
                except ValueError:
                    return QImage()
            reader = QImageReader(value)
            reader.setAutoTransform(True)
            size = reader.size()
            if size.isValid():
                reader.setScaledSize(size.scaled(preview_size, Qt.KeepAspectRatio))
            preview = reader.read()
            return preview if not preview.isNull() else self._image()
        return self._image()

    def enterEvent(self, ev):
        self.btns.adjustSize()
        self.btns.move(max(8, self.width() - self.btns.width() - 10),
                       (self.height() - self.btns.height()) // 2)
        self.btns.setVisible(True)
        self.btns.raise_()
        super().enterEvent(ev)

    def leaveEvent(self, ev):
        self.btns.setVisible(False)
        super().leaveEvent(ev)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self._copy()
        super().mousePressEvent(ev)

    def _copy(self):
        image = self._image()
        if image.isNull():
            self.win._feedback(self._image_error or "图片无法读取，请重试")
            return
        if C.copy_image_to_clipboard(image):
            self.win._feedback("已复制图片 · 可直接粘贴")
        else:
            self.win._feedback("剪贴板暂被占用，请重试")

    def _pin(self):
        if self.win.on_pin:
            image = self._image()
            if image.isNull():
                self.win._feedback(self._image_error or "图片无法读取，请重试")
                return
            self.win.on_pin(QPixmap.fromImage(image))
            self.win._feedback("已钉在桌面 · 双击关闭")

    def _edit(self):
        if self.win.on_edit_img:
            image = self._image()
            if image.isNull():
                self.win._feedback(self._image_error or "图片无法读取，请重试")
                return
            self.win.on_edit_img(image)

    def _del(self):
        w = self.win
        if self.entry in w.history:
            w.history.remove(self.entry)
        if w.on_delete:
            w.on_delete(self.entry)
        w._rebuild_feed()
        w._feedback("已删除图片记录")


# ---------- 网速（psutil 实时字节差分 + 本次会话累计） ----------
def _fmt_speed(v):
    if v >= 1048576:
        return f"{v / 1048576:.2f} MB/s"
    if v >= 1024:
        return f"{v / 1024:.0f} KB/s"
    return f"{v:.0f} B/s"


def _fmt_bytes(v):
    for unit in ("B", "KB", "MB", "GB"):
        if v < 1024 or unit == "GB":
            return f"{v:.0f} {unit}" if unit == "B" else f"{v:.1f} {unit}"
        v /= 1024.0


# ---------- 测速（默认 Cloudflare speed 端点，无需鉴权；URL 可注入＝冒烟走回环真收发） ----------
# 速率统一字节/秒（B/s），展示走 _fmt_speed 自适应 KB/s·MB/s——与实时速率条同一单位语言


_WINHTTP = None
_WINHTTP_LOCK = threading.Lock()


def _winhttp_api():
    """复用 Windows 自带 WinHTTP，避免 Python SSL/OpenSSL 随单文件应用分发。"""
    global _WINHTTP
    if _WINHTTP is None:
        with _WINHTTP_LOCK:
            if _WINHTTP is None:
                api = ctypes.WinDLL("winhttp.dll", use_last_error=True)
                h = ctypes.c_void_p
                d = wintypes.DWORD
                api.WinHttpOpen.argtypes = [ctypes.c_wchar_p, d, ctypes.c_wchar_p,
                                            ctypes.c_wchar_p, d]
                api.WinHttpOpen.restype = h
                api.WinHttpConnect.argtypes = [h, ctypes.c_wchar_p, wintypes.WORD, d]
                api.WinHttpConnect.restype = h
                api.WinHttpOpenRequest.argtypes = [h, ctypes.c_wchar_p, ctypes.c_wchar_p,
                                                   ctypes.c_wchar_p, ctypes.c_wchar_p, h, d]
                api.WinHttpOpenRequest.restype = h
                api.WinHttpSetTimeouts.argtypes = [h, ctypes.c_int, ctypes.c_int,
                                                   ctypes.c_int, ctypes.c_int]
                api.WinHttpSetTimeouts.restype = wintypes.BOOL
                api.WinHttpSendRequest.argtypes = [h, ctypes.c_wchar_p, d, h, d, d,
                                                   ctypes.c_size_t]
                api.WinHttpSendRequest.restype = wintypes.BOOL
                api.WinHttpWriteData.argtypes = [h, h, d, ctypes.POINTER(d)]
                api.WinHttpWriteData.restype = wintypes.BOOL
                api.WinHttpReceiveResponse.argtypes = [h, h]
                api.WinHttpReceiveResponse.restype = wintypes.BOOL
                api.WinHttpQueryHeaders.argtypes = [h, d, ctypes.c_wchar_p, h,
                                                    ctypes.POINTER(d), ctypes.POINTER(d)]
                api.WinHttpQueryHeaders.restype = wintypes.BOOL
                api.WinHttpReadData.argtypes = [h, h, d, ctypes.POINTER(d)]
                api.WinHttpReadData.restype = wintypes.BOOL
                api.WinHttpCloseHandle.argtypes = [h]
                api.WinHttpCloseHandle.restype = wintypes.BOOL
                _WINHTTP = api
    return _WINHTTP


def _winhttp_error(operation):
    code = ctypes.get_last_error()
    detail = ctypes.FormatError(code).strip() if code else "未知 WinHTTP 错误"
    return OSError(code, "{}：{}".format(operation, detail))


class _WinHttpResponse:
    def __init__(self, api, request, status):
        self._api = api
        self._request = request
        self.status = status
        self._eof = False

    def getheader(self, name, default=None):
        """Read one response header, returning the default when it is absent."""
        size = wintypes.DWORD()
        query_custom = 65535  # WINHTTP_QUERY_CUSTOM
        if not self._api.WinHttpQueryHeaders(self._request, query_custom, name,
                                            None, ctypes.byref(size), None):
            error = ctypes.get_last_error()
            if error == 12150:  # ERROR_WINHTTP_HEADER_NOT_FOUND
                return default
            if error != 122:  # ERROR_INSUFFICIENT_BUFFER
                raise _winhttp_error("WinHttpQueryHeaders")
        if not size.value:
            return default
        buffer = ctypes.create_unicode_buffer((size.value + ctypes.sizeof(ctypes.c_wchar) - 1)
                                              // ctypes.sizeof(ctypes.c_wchar))
        if not self._api.WinHttpQueryHeaders(self._request, query_custom, name,
                                            buffer, ctypes.byref(size), None):
            raise _winhttp_error("WinHttpQueryHeaders")
        return buffer.value

    def _read_chunk(self, size):
        if self._eof or size <= 0:
            return b""
        buf = ctypes.create_string_buffer(size)
        received = wintypes.DWORD()
        if not self._api.WinHttpReadData(self._request, buf, size, ctypes.byref(received)):
            raise _winhttp_error("WinHttpReadData")
        if not received.value:
            self._eof = True
            return b""
        return buf.raw[:received.value]

    def read(self, size=-1):
        if size == 0 or self._eof:
            return b""
        if size is None or size < 0:
            chunks = []
            while True:
                chunk = self._read_chunk(65536)
                if not chunk:
                    return b"".join(chunks)
                chunks.append(chunk)
        return self._read_chunk(min(int(size), 1024 * 1024))


class _WinHttpConnection:
    """轻量 HTTP/HTTPS 请求壳；HTTPS 证书校验由 Windows 系统栈完成。"""
    _NO_PROXY = 1
    _FLAG_SECURE = 0x00800000
    _QUERY_STATUS_CODE = 19
    _QUERY_FLAG_NUMBER = 0x20000000

    def __init__(self, host, port, timeout, secure):
        self.host = host
        self.port = int(port)
        self.timeout = max(1, int(timeout * 1000))
        self.secure = secure
        self._api = None
        self._session = None
        self._connection = None
        self._request = None

    def connect(self):
        if self._session:
            return
        self._api = _winhttp_api()
        # User-Agent 由每个请求显式传入，避免 WinHttpOpen 默认头与请求头重复。
        self._session = self._api.WinHttpOpen(None, self._NO_PROXY, None, None, 0)
        if not self._session:
            raise _winhttp_error("WinHttpOpen")
        if not self._api.WinHttpSetTimeouts(self._session, self.timeout, self.timeout,
                                            self.timeout, self.timeout):
            err = _winhttp_error("WinHttpSetTimeouts")
            self.close()
            raise err
        self._connection = self._api.WinHttpConnect(self._session, self.host, self.port, 0)
        if not self._connection:
            err = _winhttp_error("WinHttpConnect")
            self.close()
            raise err

    def _close_request(self):
        if self._request:
            self._api.WinHttpCloseHandle(self._request)
            self._request = None

    def begin_request(self, method, path, headers=None, total_body=0):
        self.connect()
        self._close_request()
        flags = self._FLAG_SECURE if self.secure else 0
        self._request = self._api.WinHttpOpenRequest(
            self._connection, method, path, None, None, None, flags)
        if not self._request:
            raise _winhttp_error("WinHttpOpenRequest")
        header_text = "".join("{}: {}\r\n".format(k, v) for k, v in (headers or {}).items())
        header_length = 0 if not header_text else 0xFFFFFFFF  # WinHTTP: NUL 结尾的宽字符串
        if not self._api.WinHttpSendRequest(self._request, header_text or None, header_length,
                                            None, 0, int(total_body), 0):
            raise _winhttp_error("WinHttpSendRequest")

    def write_body(self, payload):
        view = memoryview(payload)
        offset = 0
        while offset < len(view):
            part = view[offset:offset + 1024 * 1024]
            buf = ctypes.create_string_buffer(part.tobytes(), len(part))
            written = wintypes.DWORD()
            if not self._api.WinHttpWriteData(self._request, buf, len(part), ctypes.byref(written)):
                raise _winhttp_error("WinHttpWriteData")
            if not written.value:
                raise RuntimeError("WinHTTP 未能发送请求数据")
            offset += written.value

    def request(self, method, path, body=None, headers=None):
        size = len(body) if body is not None else 0
        self.begin_request(method, path, headers, size)
        if body:
            self.write_body(body)

    def getresponse(self):
        if not self._request:
            raise RuntimeError("尚未发送 HTTP 请求")
        if not self._api.WinHttpReceiveResponse(self._request, None):
            raise _winhttp_error("WinHttpReceiveResponse")
        status = wintypes.DWORD()
        size = wintypes.DWORD(ctypes.sizeof(status))
        if not self._api.WinHttpQueryHeaders(
                self._request, self._QUERY_STATUS_CODE | self._QUERY_FLAG_NUMBER,
                None, ctypes.byref(status), ctypes.byref(size), None):
            raise _winhttp_error("WinHttpQueryHeaders")
        return _WinHttpResponse(self._api, self._request, int(status.value))

    def close(self):
        if self._api is None:
            return
        self._close_request()
        for name in ("_connection", "_session"):
            handle = getattr(self, name)
            if handle:
                self._api.WinHttpCloseHandle(handle)
                setattr(self, name, None)


class SpeedTest:
    """测速核心：单连接 keep-alive 真收发（连接建立/握手不计速，测纯吞吐）。
    ping＝预热后小包往返最小 RTT；下载＝单请求流式拉（限时截停按实收算）；
    上传＝多个 POST 顺序真发（逐请求重连，握手不计速）。速率一律返回字节/秒。
    URL 可注入，冒烟走 127.0.0.1 回环不打真网。"""

    DOWN_URL = "https://speed.cloudflare.com/__down?bytes={n}"
    UP_URL = "https://speed.cloudflare.com/__up"
    # 浏览器 UA：CF 边缘 WAF 对非浏览器 UA 间歇拦 403，伪装成浏览器流量后实测稳定 200
    UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
          " (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")

    def __init__(self, down_url=None, up_url=None, timeout=15):
        self.down_url = down_url or self.DOWN_URL
        self.up_url = up_url or self.UP_URL
        self.timeout = timeout

    def _conn(self, url):
        u = urlsplit(url)
        scheme = u.scheme.lower()
        if scheme not in ("http", "https") or not u.hostname:
            raise ValueError("不支持的测速 URL")
        port = u.port or (443 if scheme == "https" else 80)
        origin = "{}://{}".format(scheme, u.hostname) + \
            (":" + str(u.port) if u.port is not None else "")
        return _WinHttpConnection(u.hostname, port, self.timeout, scheme == "https"), \
            (u.path or "/") + ("?" + u.query if u.query else ""), origin

    @staticmethod
    def public_identity(timeout=8):
        """通过 HTTPS 获取出口公网 IP 与 IP 归属地；失败不影响实际测速。"""
        conn, path, _ = SpeedTest(timeout=timeout)._conn("https://ipapi.co/json/")
        try:
            conn.connect()
            conn.request("GET", path, headers={
                "User-Agent": SpeedTest.UA,
                "Accept": "application/json",
            })
            response = conn.getresponse()
            raw = response.read(65536)
            if response.status != 200:
                raise RuntimeError("IP 查询 HTTP {}".format(response.status))
            data = json.loads(raw.decode("utf-8", errors="replace"))
            ip = str(data.get("ip") or "").strip()
            if not ip:
                raise RuntimeError("IP 查询结果为空")
            fields = (data.get("city"), data.get("region"), data.get("country_name"))
            location = " · ".join(dict.fromkeys(str(v).strip() for v in fields if v))
            return ip, location or "归属地未知"
        finally:
            conn.close()

    def _send(self, conn, method, path, origin, payload=None):
        # 同源上下文：CF 边缘对无 Origin/Referer 的大额 __down 直接 403（小额也降速），必须带上
        h = {"User-Agent": self.UA, "Accept-Encoding": "identity",
             "Origin": origin, "Referer": origin + "/"}
        if payload is not None:
            h["Content-Type"] = "application/octet-stream"
        conn.request(method, path, body=payload, headers=h)
        r = conn.getresponse()
        if r.status != 200:
            r.read()
            raise RuntimeError("HTTP {}".format(r.status))
        return r

    def ping(self, times=3):
        """预热连接后小包往返取最小 RTT（ms）；全失败抛最后一个异常。"""
        conn, path, origin = self._conn(self.down_url.format(n=1))
        best, err = None, None
        try:
            conn.connect()
            # WinHTTP 在首个 SendRequest 时才完成 DNS/TCP/TLS；先发一次 1 字节预热，不计入 RTT。
            self._send(conn, "GET", path, origin).read()
            for _ in range(times):
                t0 = time.perf_counter()
                self._send(conn, "GET", path, origin).read()
                rt = (time.perf_counter() - t0) * 1000.0
                best = rt if best is None else min(best, rt)
        except Exception as e:
            err = e
        finally:
            try:
                conn.close()
            except Exception:
                pass
        if best is None:
            raise err or RuntimeError("ping 失败")
        return best

    def download(self, total, cap_seconds=8, progress=None):
        """单请求流式拉 total 字节（超 cap_seconds 截停按实收算速率），返回 (字节, 秒, B/s)。"""
        conn, path, origin = self._conn(self.down_url.format(n=total))
        got = 0
        try:
            conn.connect()
            # 与原 socket.connect 语义对齐：先完成首轮 DNS/TCP/TLS 握手，再开始统计吞吐。
            warm_u = urlsplit(self.down_url.format(n=1))
            warm_path = (warm_u.path or "/") + ("?" + warm_u.query if warm_u.query else "")
            self._send(conn, "GET", warm_path, origin).read()
            t0 = time.perf_counter()
            r = self._send(conn, "GET", path, origin)
            while got < total:
                chunk = r.read(65536)
                if not chunk:
                    break
                got += len(chunk)
                dt = time.perf_counter() - t0
                if progress:
                    progress(got, dt)
                if dt >= cap_seconds:
                    break
        finally:
            try:
                conn.close()
            except Exception:
                pass
        dt = max(time.perf_counter() - t0, 1e-6)
        return got, dt, got / dt

    def upload(self, total, chunk_max=1024 * 1024):
        """顺序 POST total 字节随机负载；逐请求重连但连接/握手不计速（不赌服务端 keep-alive），
        计时只含发送+响应。返回 (字节, 秒, B/s)。"""
        chunk = min(chunk_max, max(total, 1))
        n_req = max(1, round(total / chunk))
        payload = os.urandom(chunk)
        sent, tsum = 0, 0.0
        for _ in range(n_req):
            conn, path, origin = self._conn(self.up_url)
            try:
                conn.connect()
                h = {"User-Agent": self.UA, "Accept-Encoding": "identity",
                     "Origin": origin, "Referer": origin + "/",
                     "Content-Type": "application/octet-stream"}
                # SendRequest 先完成 DNS/TCP/TLS 并发送请求头；计时只覆盖请求体与响应。
                conn.begin_request("POST", path, h, len(payload))
                t0 = time.perf_counter()
                conn.write_body(payload)
                r = conn.getresponse()
                if r.status != 200:
                    r.read()
                    raise RuntimeError("HTTP {}".format(r.status))
                r.read()
                tsum += time.perf_counter() - t0
                sent += chunk
            finally:
                try:
                    conn.close()
                except Exception:
                    pass
        dt = max(tsum, 1e-6)
        return sent, dt, sent / dt


class NetSpeedWidget(QWidget):
    """悬浮网速条（R93 基准壳 + R332 双主题半透浮条同步）：实时上/下行 + 本次累计 + 一键测速；
    半透 QFrame 卡片+阴影（半透为用户明确要求保留项），整窗拖动，×/双击/Esc 关闭。"""

    def __init__(self, theme="dark"):
        super().__init__(None)
        self._theme = "light" if theme == "light" else "dark"
        self.setWindowTitle(f"{C.APP_NAME} · 网速")
        self.setWindowFlags(C.utility_window_flags(on_top=True))
        self.setAttribute(Qt.WA_TranslucentBackground, True)   # 半透保留项
        self._drag_at = None
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)     # 四边阴影留白（基准壳）
        root.setSpacing(0)
        self.body = QFrame(self)
        self.body.setObjectName("nsBody")
        _sh = QGraphicsDropShadowEffect(self)
        _sh.setBlurRadius(26)
        _sh.setOffset(0, 5)
        _sh.setColor(QColor(0, 0, 0, 130))
        self.body.setGraphicsEffect(_sh)
        root.addWidget(self.body)
        bl = QVBoxLayout(self.body)
        bl.setContentsMargins(12, 6, 8, 10)
        bl.setSpacing(4)
        head = QHBoxLayout()                        # 徽章标题栏（整窗可拖，不再单设 eventFilter）
        head.setSpacing(8)
        self._ns_badge = QLabel(self.body)
        self._ns_badge.setFixedSize(22, 22)
        self._ns_badge.setAlignment(Qt.AlignCenter)
        head.addWidget(self._ns_badge)
        t = QLabel("网速", self.body)
        t.setObjectName("ns_title")          # 选择器名沿用：冒烟固化条款
        head.addWidget(t)
        head.addStretch(1)
        self.test_btn = QPushButton("测速", self.body)
        self.test_btn.setObjectName("ns_test")
        self.test_btn.setToolTip("宽带测速：Ping / 下载 / 上传")
        self.test_btn.setCursor(Qt.PointingHandCursor)
        self.test_btn.clicked.connect(self._on_test)
        head.addWidget(self.test_btn)
        add_minimize_button(self, head, 22)
        self._close_btn = _HoverLucidePushButton("x", 16, self.body, theme=self._theme)
        self._close_btn.setObjectName("ns_close")
        self._close_btn.setFixedSize(22, 22)
        self._close_btn.setToolTip("关闭悬浮网速（Esc）")
        self._close_btn.clicked.connect(self.close)
        head.addWidget(self._close_btn)
        bl.addLayout(head)
        self.up = QLabel("↑ 0 B/s", self.body)
        self.dn = QLabel("↓ 0 B/s", self.body)
        rate = QHBoxLayout()              # 上/下行同行：浮条更矮更整齐
        rate.setSpacing(14)
        rate.addWidget(self.up)
        rate.addWidget(self.dn)
        rate.addStretch(1)
        bl.addLayout(rate)
        self.tot = QLabel("本次累计 ↑ 0 B · ↓ 0 B", self.body)
        bl.addWidget(self.tot)
        self.ip_info = QLabel("", self.body)
        self.ip_info.setObjectName("ns_ip_info")
        self.ip_info.setWordWrap(True)
        self.ip_info.setTextFormat(Qt.PlainText)
        self.ip_info.hide()
        bl.addWidget(self.ip_info)
        self.res1 = QLabel("", self.body)            # 测速行 1：进行中实时速率 / Ping+下载
        self.res2 = QLabel("", self.body)            # 测速行 2：上传速率（与下载同权亮色）/ 失败原因
        bl.addWidget(self.res1)
        bl.addWidget(self.res2)
        self.res1.hide()
        self.res2.hide()
        self.setFixedWidth(256)           # 卡片 232（分阶段失败原因不截断）+ 两侧阴影留白
        self._testing = False
        self._st = None
        self._poll = QTimer(self)         # 后台线程结果轮询回填（同 fsearch 的线程+QTimer 模式）
        self._poll.setInterval(150)
        self._poll.timeout.connect(self._poll_test)
        self._s0, self._r0 = self._counters()      # 会话起点，算累计
        self._prev = (self._s0, self._r0)
        self.apply_theme(self._theme)
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        self.refresh()

    def apply_theme(self, theme="dark"):
        self._theme = "light" if theme == "light" else "dark"
        t = G.tokens(self._theme)
        is_dark = t["is_dark"]
        bg = "rgba(20,22,28,216)" if is_dark else "rgba(255,255,255,222)"
        bd = "rgba(255,255,255,20)" if is_dark else "rgba(58,80,138,44)"
        hv = "rgba(255,255,255,26)" if is_dark else "rgba(15,23,42,16)"
        pr = "rgba(255,255,255,44)" if is_dark else "rgba(15,23,42,26)"
        test_bg = "rgba(59,130,246,24)" if is_dark else "rgba(37,99,235,20)"
        test_bd = "#60a5fa" if is_dark else "#2563eb"
        test_fg = "#93c5fd" if is_dark else "#1d4ed8"
        dis_bg = "rgba(255,255,255,10)" if is_dark else "rgba(15,23,42,10)"
        dis_bd = "rgba(255,255,255,26)" if is_dark else "rgba(15,23,42,20)"
        self._ns_badge.setStyleSheet(
            f"background:rgba(37,99,235,{46 if is_dark else 26}); border-radius:7px;"
        )
        self._ns_badge.setPixmap(icons.lucide("gauge", "#60a5fa" if is_dark else "#2563eb", 13, sw=2.0))
        self.setStyleSheet(
            f"QLabel{{color:{t['tx']};font-size:12px;background:transparent;"
            f"font-family:'Segoe UI','Microsoft YaHei UI';}}"
            f"QFrame#nsBody{{background:{bg};border-radius:10px;border:1px solid {bd};}}"
            f"QLabel#ns_title{{color:{t['tx']};font-size:13px;font-weight:700;}}"
            f"QPushButton{{background:transparent;border:none;border-radius:6px;"
            f"color:{t['tx2']};font-size:13px;padding:2px 6px;}}"
            f"QPushButton:hover{{color:{t['tx']};background:{hv};}}"
            f"QPushButton#ns_close{{background:transparent;border:none;border-radius:6px;padding:0;}}"
            f"QPushButton#ns_close:hover{{background:{hv};}}"
            f"QPushButton#ns_close:pressed{{background:{pr};}}"
            f"QPushButton#ns_test{{background:{test_bg};border:1px solid {test_bd};color:{test_fg};"
            f"font-size:11.5px;font-weight:600;padding:2px 12px;border-radius:8px;}}"
            f"QPushButton#ns_test:hover{{background:{t['btn_primary']};border-color:{t['btn_primary']};color:#ffffff;}}"
            f"QPushButton#ns_test:pressed{{background:{t['btn_primary_hover']};color:#ffffff;}}"
            f"QPushButton#ns_test:disabled{{background:{dis_bg};border-color:{dis_bd};color:{t['tx3']};}}"
            + G.tooltip_qss(t["name"])
        )
        self._close_btn.set_theme(self._theme)
        if hasattr(self, "btn_minimize") and self.btn_minimize is not None:
            self.btn_minimize.setStyleSheet(
                "QToolButton#windowMinimizeButton{background:transparent;border:none;padding:0;border-radius:6px;}"
                f"QToolButton#windowMinimizeButton:hover{{background:{hv};}}"
                f"QToolButton#windowMinimizeButton:pressed{{background:{pr};}}"
            )
            if hasattr(self.btn_minimize, "set_theme"):
                self.btn_minimize.set_theme(self._theme)
            else:
                self.btn_minimize.setIcon(icons.lucide_icon("minus", t["tx2"], 16))
        self.tot.setStyleSheet(f"color:{t['tx3']};font-size:11px;background:transparent;")
        self.ip_info.setStyleSheet(f"color:{t['tx2']};font-size:11px;background:transparent;")
        self.res1.setStyleSheet(f"color:{t['tx']};font-size:11.5px;background:transparent;")
        self.res2.setStyleSheet(f"color:{t['tx']};font-size:11.5px;background:transparent;")
        eff = self.body.graphicsEffect()
        if isinstance(eff, QGraphicsDropShadowEffect):
            eff.setColor(QColor(0, 0, 0, 130) if is_dark else QColor(36, 54, 108, 60))

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key_Escape:
            self.close()                            # 基准：Esc 即关
            return
        super().keyPressEvent(ev)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self._drag_at = ev.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, ev):
        if self._drag_at is not None and ev.buttons() & Qt.LeftButton:
            self.move(ev.globalPosition().toPoint() - self._drag_at)

    def mouseReleaseEvent(self, ev):
        self._drag_at = None

    def _counters(self):
        try:
            import psutil
            c = psutil.net_io_counters()
            return c.bytes_sent, c.bytes_recv
        except Exception:
            return 0, 0

    def refresh(self):
        now = self._counters()
        dt = max(self.timer.interval() / 1000.0, 1e-6)
        up = (now[0] - self._prev[0]) / dt
        dn = (now[1] - self._prev[1]) / dt
        self._prev = now
        self.up.setText(f"↑ {_fmt_speed(max(up, 0))}")
        self.dn.setText(f"↓ {_fmt_speed(max(dn, 0))}")
        self.tot.setText(f"本次累计 ↑ {_fmt_bytes(max(now[0] - self._s0, 0))} · "
                         f"↓ {_fmt_bytes(max(now[1] - self._r0, 0))}")

    def mouseDoubleClickEvent(self, ev):
        self.close()

    def closeEvent(self, ev):
        self.timer.stop()
        self._poll.stop()
        super().closeEvent(ev)

    # ---- 一键测速：后台线程真收发，150ms 轮询回填（QTimer 回 UI 线程，不在工作线程碰控件） ----
    def _on_test(self):
        self._start_test()

    def _start_test(self, down_url=None, up_url=None):
        if self._testing:
            return
        self._testing = True
        self._st = {"phase": "ping", "down_url": down_url or SpeedTest.DOWN_URL,
                    "up_url": up_url or SpeedTest.UP_URL,
                    "down_bytes": 15 * 1024 * 1024, "up_bytes": 6 * 1024 * 1024,
                    "identity_done": False}
        self.test_btn.setEnabled(False)
        self.test_btn.setText("…")
        self.ip_info.setText("公网 IP 与归属地查询中…")
        self.ip_info.setToolTip("")
        self.ip_info.show()
        self.res1.show()
        self.res2.show()
        self.res1.setText("测速中…")
        self.res2.setText("")
        threading.Thread(target=self._test_run, args=(self._st,), daemon=True).start()
        threading.Thread(target=self._query_public_identity, args=(self._st,), daemon=True).start()
        self._poll.start()

    def _query_public_identity(self, st):
        try:
            host = urlsplit(st["down_url"]).hostname
            if host in ("127.0.0.1", "localhost", "::1"):
                st["identity_text"] = "本地测速 · 未查询公网 IP"
            else:
                ip, location = SpeedTest.public_identity()
                st["identity_text"] = f"公网 IP：{ip} · {location}"
                st["identity_tip"] = f"公网 IP：{ip}\nIP 归属地：{location}"
        except Exception as e:
            st["identity_text"] = "公网 IP / 归属地暂不可用"
            st["identity_tip"] = f"查询失败：{type(e).__name__}: {e}"
        finally:
            st["identity_done"] = True

    def _test_run(self, st):
        label = "Ping"                       # 当前阶段中文名：失败时回显「XX失败 · 原因」

        def _retry(fn):
            try:
                return fn()
            except Exception:
                time.sleep(0.4)              # 瞬时 403/网络抖动自动补试一次，不再让用户手点
                return fn()

        try:
            t = SpeedTest(down_url=st["down_url"], up_url=st["up_url"])
            st["ping"] = _retry(lambda: t.ping())
            st["phase"], label = "down", "下载"
            got, dt, _ = _retry(lambda: t.download(
                st["down_bytes"],
                progress=lambda g, d: st.update(rate=g / max(d, 1e-6))))
            if got < 65536:
                raise RuntimeError("下载数据异常")
            st["down_rate"] = got / dt
            st["phase"], label = "up", "上传"
            _, _, st["up_rate"] = _retry(lambda: t.upload(st["up_bytes"]))
            st["phase"] = "done"
        except Exception as e:
            st["phase"] = "error"
            st["msg"] = f"{label}失败 · {type(e).__name__}: {e}"[:70]

    def _poll_test(self):
        st = self._st
        if st is None:
            return
        if st.get("identity_text"):
            self.ip_info.setText(st["identity_text"])
            self.ip_info.setToolTip(st.get("identity_tip", st["identity_text"]))
        ph = st.get("phase")
        if ph == "ping":
            self.res1.setText("测速中 · Ping…")
        elif ph == "down":
            self.res1.setText(f"测速中 · ↓ {_fmt_speed(st.get('rate', 0.0))}")
        elif ph == "up":
            self.res1.setText(f"Ping {st.get('ping', 0):.0f} ms · ↓ {_fmt_speed(st.get('down_rate', 0.0))}")
            self.res2.setText("测速中 · ↑ …")   # upload 无逐字节进度回调，只报阶段不报实时速率
        elif ph == "done":
            self.res1.setText(f"Ping {st.get('ping', 0):.0f} ms · ↓ {_fmt_speed(st.get('down_rate', 0.0))}")
            self.res2.setText(f"↑ {_fmt_speed(st.get('up_rate', 0.0))}")
            if st.get("identity_done", True):
                self._end_test()
        elif ph == "error":
            self.res1.setText("测速失败 · 检查网络")
            self.res2.setText(st.get("msg", ""))
            if st.get("identity_done", True):
                self._end_test()

    def _end_test(self):
        self._testing = False
        self._poll.stop()
        self.test_btn.setEnabled(True)
        self.test_btn.setText("测速")
