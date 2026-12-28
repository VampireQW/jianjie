# -*- coding: utf-8 -*-
"""简截 JianJie for Windows — 主面板：R319 液态玻璃（浅）× 烟熏曜石（暗）极简精工布局。

三段清爽秩序（19 项功能一屏容纳、零嵌套杂乱、100% ClearType 锐利字体）：
1. 捕获核心：1 大宝石蓝（区域截图）+ 2 横立体双联（长截图 / 录屏）
2. 统一内凹托盘：唯一一块物理凹槽，整齐收拢 3×4 共 12 项高频立体微凸按键 + 宝石缎面微立体图标
3. 轻盈单行系统条：4 枚等宽哑光系统键（网速 / 二维码 / 锁屏 / 回桌面）
"""
import ctypes
import os

from PySide6.QtCore import (QEasingCurve, QParallelAnimationGroup, QPoint, QPointF,
                            QPropertyAnimation, QRectF, QSize, Qt, QVariantAnimation, Signal)
from PySide6.QtGui import (QBrush, QColor, QCursor, QFont, QFontMetrics, QGuiApplication, QIcon, QPixmap,
                           QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient)
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

import common as C
import glass_ui as G
import icons
from jj_variant import LITE
from panel_lifecycle import PanelLaunchSession

G1 = "内置简截工具"
G3 = "系统"

# (group, name, glyph, bg, desc, hotkey, controller_method)
ACTIONS_FULL = [
    (G1, "截图", "截", "#2563eb", "框选 · 标注 · 美化导出", "A", "shot"),
    (G1, "长截图", "长", "#059669", "纵向长页与横向表格拼接", "S", "long"),
    (G1, "录屏", "录", "#0ea5e9", "选区 MP4 · 60 fps", "R", "rec"),
    (G1, "屏幕取色", "色", "#c026d3", "放大镜像素取色 · 色值入板", "C", "colorpick"),
    (G1, "提取文字", "文", "#d97706", "离线 OCR / 表格提取", "O", "ocr"),
    (G1, "剪贴板历史", "贴", "#6366f1", "图文混排 · 点击即复制", None, "clip"),
    (G1, "简捷互传", "传", C.UI_BADGE_TO, "手机与电脑 · 图片 / 文字 / 文件", None, "phone_receive"),
    (G1, "iPhone 投屏", "投", "#6366f1", "AirPlay · 手机画面与声音", None, "iphone_mirror"),
    (G1, "一键快剪", "剪", "#ea580c", "按秒截取视频片段", None, "trim"),
    (G1, "一键改图", "图", "#0d9488", "画图打开最近截图", None, "imgedit"),
    (G1, "二维码生成", "生", "#64748b", "文本生成二维码", None, "qr_gen"),
    (G1, "日历", "历", "#0891b2", "节假日与调休", "K", "calendar"),
    (G1, "网速", "速", "#0ea5e9", "悬浮网速 + 一键测速", "N", "netspeed"),
    (G1, "番茄钟", "钟", "#e11d48", "专注 25 分钟", "B", "pomodoro"),
    (G1, "文件搜索", "搜", "#16a34a", "Everything 式全盘秒搜", None, "fsearch"),
    (G1, "任务清单", "务", "#ca8a04", "随手记 · 勾选完成", None, "note"),
    (G3, "锁屏", "锁", "#6366f1", "立即锁定电脑", "L", "lock"),
    (G3, "快速回桌", "桌", "#8b5cf6", "模拟 Win+D", "W", "showdesk"),
]

_ACTIONS_LITE_KEEP = {"截图", "长截图"}
ACTIONS = ([a for a in ACTIONS_FULL if a[0] == G3 or a[1] in _ACTIONS_LITE_KEEP]
           if LITE else ACTIONS_FULL)

ACT_LUCIDE = {
    "shot": "scissors", "long": "scroll", "rec": "monitor-play", "colorpick": "pipette",
    "ocr": "scan-text", "clip": "clipboard-list", "trim": "film", "imgedit": "paintbrush",
    "screenshot_history": "history", "qr_gen": "qr-code", "phone_receive": "smartphone",
    "calendar": "calendar-days", "netspeed": "gauge", "pomodoro": "timer",
    "fsearch": "file-search", "note": "list-todo", "lock": "lock", "showdesk": "monitor",
    "iphone_mirror": "airplay",
}

_HERO_METHS = ("shot", "long", "rec")
_HERO_ICONS = {"shot": "capture-lens", "long": "scroll-tall", "rec": "cam-rec"}
# R335 方案 C：左右 Bento 物理分舱（左：图像与媒体 1 宽卡+2×2 | 右上：多端互联 2×1 | 右下：桌面效率 2×2）
_BENTO_MEDIA_METHS = (
    "clip",
    "colorpick", "ocr",
    "imgedit", "trim",
)
_BENTO_CONNECT_METHS = ("phone_receive", "iphone_mirror")
_BENTO_WORK_METHS = ("fsearch", "note", "pomodoro", "calendar")
_TRAY_METHS = _BENTO_MEDIA_METHS + _BENTO_CONNECT_METHS + _BENTO_WORK_METHS
_SYS_METHS = ("netspeed", "qr_gen", "lock", "showdesk")
_SYS_LABELS = {"二维码生成": "二维码", "快速回桌": "回桌面"}

# 宝石缎面微立体图标色系映射
_MEDALLION_MAP = {
    "long": "emerald", "rec": "sky",
    "screenshot_history": "indigo", "colorpick": "plum", "ocr": "amber",
    "clip": "slate", "phone_receive": "cobalt", "iphone_mirror": "indigo",
    "trim": "coral", "imgedit": "teal", "fsearch": "emerald",
    "note": "amber", "pomodoro": "rose", "calendar": "sky",
}


class _HoverAnim:
    """120ms OutCubic 悬停平滑插值器（仅在进出瞬间触发重绘，静态零占用）。"""

    def __init__(self, widget, duration=120):
        self._w = widget
        self.value = 0.0
        self._anim = QVariantAnimation(widget)
        self._anim.setDuration(duration)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._on_val)

    def _on_val(self, v):
        self.value = float(v)
        self._w.update()

    def to(self, target):
        target = 1.0 if target else 0.0
        if QGuiApplication.platformName() == "offscreen":
            self._anim.stop()
            self.value = target
            self._w.update()
            return
        if abs(self.value - target) < 1e-3 and self._anim.state() != QVariantAnimation.Running:
            return
        self._anim.stop()
        self._anim.setStartValue(self.value)
        self._anim.setEndValue(target)
        self._anim.start()


class _HoverIconBtn(QPushButton):
    """头部立体圆形按键：微凸曲面 + 120ms 平滑悬停过渡 + 实时 DPR 矢量图标。"""

    def __init__(self, name, size, sw, pal, parent=None, danger=False, alt_name=None):
        super().__init__(parent)
        self._ic_name, self._ic_alt = name, alt_name
        self._ic_size, self._ic_sw = size, sw
        self._danger = danger
        self._pal = pal
        self.setFixedSize(32, 32)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.NoFocus)
        self._ha = _HoverAnim(self, 120)
        self.retint(pal)

    def _active_name(self):
        if self._ic_alt and self._pal is C.DARK:
            return self._ic_alt
        return self._ic_name

    def retint(self, pal):
        self._pal = pal
        t = G.tokens("dark" if pal is C.DARK else "light")
        nm = self._active_name()
        self._ic_n = icons.lucide_icon(nm, t["tx2"], self._ic_size, sw=self._ic_sw)
        self._ic_h = icons.lucide_icon(
            nm, "#ef4444" if self._danger else t["tx"], self._ic_size, sw=self._ic_sw)
        self.update()

    def enterEvent(self, e):
        self._ha.to(True)
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._ha.to(False)
        super().leaveEvent(e)

    def paintEvent(self, ev):
        is_dark = (self._pal is C.DARK)
        t = G.tokens("dark" if is_dark else "light")
        ht = self._ha.value
        down = self.isDown()
        dpr = self.devicePixelRatioF()

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -2)
        if down:
            r = r.translated(0, 0.7)
        elif ht > 0.01:
            r = r.translated(0, -0.45 * ht)

        if self._danger and ht > 0.01:
            top_c = G.lerp_color(t["key_top"], QColor(239, 68, 68, 42 if is_dark else 30), ht)
            bot_c = G.lerp_color(t["key_bot"], QColor(220, 38, 38, 32 if is_dark else 20), ht)
            bd = G.lerp_color(t["key_border_outer"], QColor(239, 68, 68, 126), ht)
            ic_col = "#f87171" if (is_dark and ht > 0.45) else ("#dc2626" if ht > 0.45 else t["tx2"])
        elif down:
            top_c, bot_c, bd = t["key_press_top"], t["key_press_bot"], t["key_border_hover"]
            ic_col = t["tx"]
        else:
            top_c = G.lerp_color(t["key_top"], t["key_hover_top"], ht)
            bot_c = G.lerp_color(t["key_bot"], t["key_hover_bot"], ht)
            bd = G.lerp_color(t["key_border_outer"], t["key_border_hover"], ht)
            ic_col = t["tx"] if ht > 0.45 else t["tx2"]

        drop_c = G.lerp_color(t["key_drop_sh"], t["key_drop_sh_hover"], ht)
        G.paint_sculpted_key(
            p, r, r.width() / 2.0, top_c, bot_c, bd,
            top_hi=t["key_top_hi"], bot_sh=t["key_bot_sh"],
            drop_sh=drop_c, dpr=dpr, pressed=down, crystal_light=not is_dark,
        )
        pm = icons.lucide(self._active_name(), ic_col, self._ic_size, dpr=dpr, sw=self._ic_sw)
        p.drawPixmap(QPointF(round(r.center().x() - self._ic_size / 2.0),
                             round(r.center().y() - self._ic_size / 2.0)), pm)
        p.end()


class _HeroCaptureBig(QFrame):
    """第一层左：宝石蓝立体大快门卡（区域截图），12px 精工圆角 + 120ms 悬停过渡 + 键盘焦点支持。"""

    def __init__(self, panel, name, meth, color_hex, desc, shortcut_text):
        super().__init__()
        self._panel = panel
        self._name = name
        self._display = "区域截图" if meth == "shot" else name
        self._desc = desc
        self._meth = meth
        self._color = color_hex
        self._shortcut = shortcut_text
        self.setObjectName("actBlock")
        self.setFixedHeight(114)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        self.setToolTip(f"{self._display}（{desc}）" + (f" · {shortcut_text}" if shortcut_text else ""))
        self._down = False
        self._kbd_focused = False
        self._ha = _HoverAnim(self, 120)
        self._em = QLabel(self)
        self._em.setObjectName("emLbl")
        self._em.setProperty("lucide", "true")
        self._em.setPixmap(icons.lucide(ACT_LUCIDE.get(meth, "scissors"), color_hex, 22))
        self._em.hide()

    def set_shortcut(self, text):
        self._shortcut = text
        self.update()

    def set_kbd_focused(self, on):
        on = bool(on)
        if self._kbd_focused != on:
            self._kbd_focused = on
            self.update()

    def enterEvent(self, e):
        self._panel._clear_kbd_on_mouse()
        self._ha.to(True)
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._down = False
        self._ha.to(False)
        super().leaveEvent(e)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self._down = True
            self.update()
            self.fire()
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseReleaseEvent(self, ev):
        if self._down:
            self._down = False
            self.update()
        super().mouseReleaseEvent(ev)

    def paintEvent(self, ev):
        t = self._panel._gtok()
        is_dark = t["is_dark"]
        ht = max(self._ha.value, 0.7 if self._kbd_focused else 0.0)
        dpr = self.devicePixelRatioF()
        px = max(1, round(dpr)) / max(1.0, dpr)

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -3)
        if self._down:
            r = r.translated(0, 1.2)
        elif ht > 0.01:
            r = r.translated(0, -0.55 * ht)

        # 宝石蓝地面柔光反射影（12px 精工圆角）
        if not self._down:
            p.setPen(Qt.NoPen)
            sh_a0 = 46 if is_dark else 38
            sh_a1 = 68 if is_dark else 58
            p.setBrush(QColor(37, 99, 235, round(sh_a0 + (sh_a1 - sh_a0) * ht)))
            p.drawRoundedRect(r.translated(0, 2.8).adjusted(1, 0, -1, 1), 12, 12)

        # 155° 宝石蓝立体渐层（120ms 平滑插值）
        grad = QLinearGradient(r.topLeft(), r.bottomRight())
        a_hero = 255 if is_dark else round(224 + 16 * ht)
        c0 = G.lerp_color("#3b82f6", "#5292fa" if is_dark else "#4b8ff9", ht)
        c1 = G.lerp_color("#2563eb" if is_dark else "#3568f0", "#2f6ef2" if is_dark else "#3b6bf6", ht)
        c2 = G.lerp_color("#1e40af" if is_dark else "#284fd8", "#1e48c4" if is_dark else "#2b52e0", ht)
        for c in (c0, c1, c2):
            c.setAlpha(a_hero)
        grad.setColorAt(0.0, c0)
        grad.setColorAt(0.54, c1)
        grad.setColorAt(1.0, c2)

        p.setBrush(QBrush(grad))
        p.setPen(QPen(QColor(255, 255, 255, 62 if is_dark else 168), px * (1.0 if is_dark else 1.25)))
        p.drawRoundedRect(r, 12, 12)

        # 顶部柔光弧面高光
        clip = QPainterPath()
        clip.addRoundedRect(r, 12, 12)
        p.save()
        p.setClipPath(clip)
        arc = QRadialGradient(r.center().x(), r.top() - r.height() * 0.15, r.width() * 0.78)
        arc.setColorAt(0.0, QColor(255, 255, 255, round(72 + 18 * ht)))
        arc.setColorAt(0.7, QColor(255, 255, 255, 10))
        arc.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.fillRect(r, arc)
        p.setPen(QPen(QColor(255, 255, 255, 118), px * 1.15))
        p.drawLine(QPointF(r.left() + 10, r.top() + px * 0.7),
                   QPointF(r.right() - 10, r.top() + px * 0.7))
        p.restore()

        # 左上磨砂图标球（38×38，8px 克制圆角）
        orb = QRectF(round(r.left() + 16), round(r.top() + 14), 38, 38)
        p.setBrush(QColor(255, 255, 255, round(46 + 14 * ht)))
        p.setPen(QPen(QColor(255, 255, 255, 78), px))
        p.drawRoundedRect(orb, 8, 8)
        ic_name = _HERO_ICONS.get(self._meth, ACT_LUCIDE.get(self._meth, "scissors"))
        ic_pm = icons.lucide(ic_name, "#ffffff", 20, dpr=dpr, sw=2.0)
        p.drawPixmap(QPointF(round(orb.center().x() - 10), round(orb.center().y() - 10)), ic_pm)

        # 右上磨砂快捷键胶囊（5px 精工圆角）
        if self._shortcut:
            fk = G.crisp_font(11, QFont.DemiBold, latin=True)
            p.setFont(fk)
            tw = QFontMetrics(fk).horizontalAdvance(self._shortcut) + 14
            pill = QRectF(round(r.right() - 16 - tw), round(r.top() + 22), tw, 21)
            p.setBrush(QColor(255, 255, 255, 44))
            p.setPen(QPen(QColor(255, 255, 255, 66), px))
            p.drawRoundedRect(pill, 5, 5)
            p.setPen(QColor(255, 255, 255, 244))
            p.drawText(pill, Qt.AlignCenter, self._shortcut)

        # 左下标题与副文
        ft = G.crisp_font(16, QFont.Bold)
        p.setFont(ft)
        p.setPen(QColor("#ffffff"))
        p.drawText(QRectF(round(r.left() + 16), round(r.bottom() - 48), r.width() - 32, 22),
                   Qt.AlignLeft | Qt.AlignVCenter, self._display)

        fs = G.crisp_font(11, QFont.Normal)
        p.setFont(fs)
        p.setPen(QColor(255, 255, 255, 206))
        p.drawText(QRectF(round(r.left() + 16), round(r.bottom() - 25), r.width() - 32, 16),
                   Qt.AlignLeft | Qt.AlignVCenter, self._desc)

        if self._kbd_focused:
            # 深蓝主卡上用纯净亮白外框，确保焦点对比度极高
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(255, 255, 255, 235), px * 1.8))
            p.drawRoundedRect(r.adjusted(px * 0.5, px * 0.5, -px * 0.5, -px * 0.5), 11.5, 11.5)
        p.end()


class _HeroCaptureWide(QFrame):
    """第一层右：横排立体双联键（长截图 / 录屏），10px 圆角 + 120ms 悬停平滑过渡 + 键盘焦点。"""

    def __init__(self, panel, name, meth, color_hex, desc, shortcut_text):
        super().__init__()
        self._panel = panel
        self._name = name
        self._desc = desc
        self._meth = meth
        self._color = color_hex
        self._shortcut = shortcut_text
        self.setObjectName("actBlock")
        self.setFixedHeight(52)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        self.setToolTip(f"{name}（{desc}）" + (f" · {shortcut_text}" if shortcut_text else ""))
        self._down = False
        self._kbd_focused = False
        self._ha = _HoverAnim(self, 120)
        self._em = QLabel(self)
        self._em.setObjectName("emLbl")
        self._em.setProperty("lucide", "true")
        self._em.setPixmap(icons.lucide(ACT_LUCIDE.get(meth, "scissors"), color_hex, 18))
        self._em.hide()

    def set_shortcut(self, text):
        self._shortcut = text
        self.update()

    def set_kbd_focused(self, on):
        on = bool(on)
        if self._kbd_focused != on:
            self._kbd_focused = on
            self.update()

    def enterEvent(self, e):
        self._panel._clear_kbd_on_mouse()
        self._ha.to(True)
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._down = False
        self._ha.to(False)
        super().leaveEvent(e)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self._down = True
            self.update()
            self.fire()
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseReleaseEvent(self, ev):
        if self._down:
            self._down = False
            self.update()
        super().mouseReleaseEvent(ev)

    def paintEvent(self, ev):
        t = self._panel._gtok()
        ht = max(self._ha.value, 0.75 if self._kbd_focused else 0.0)
        dpr = self.devicePixelRatioF()
        px = max(1, round(dpr)) / max(1.0, dpr)

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -2)
        if self._down:
            r = r.translated(0, 0.9)
        elif ht > 0.01:
            r = r.translated(0, -0.45 * ht)

        if self._down:
            top_c, bot_c, bd = t["key_press_top"], t["key_press_bot"], t["key_border_hover"]
        else:
            top_c = G.lerp_color(t["key_top"], t["key_hover_top"], ht)
            bot_c = G.lerp_color(t["key_bot"], t["key_hover_bot"], ht)
            bd = G.lerp_color(t["key_border_outer"], t["key_border_hover"], ht)
        drop_c = G.lerp_color(t["key_drop_sh"], t["key_drop_sh_hover"], ht)
        G.paint_sculpted_key(
            p, r, 10, top_c, bot_c, bd,
            top_hi=t["key_top_hi"], bot_sh=t["key_bot_sh"],
            drop_sh=drop_c, dpr=dpr, pressed=self._down, crystal_light=not t["is_dark"],
        )

        # 34×34 图标方章（7px 统一精工圆角）
        med = QRectF(round(r.left() + 12), round(r.center().y() - 17), 34, 34)
        ic_name = _HERO_ICONS.get(self._meth, ACT_LUCIDE.get(self._meth, "scissors"))
        G.paint_medallion(p, med, 7, ic_name, _MEDALLION_MAP.get(self._meth, "cobalt"),
                          icon_size=17, dpr=dpr, hovered=ht > 0.35, crystal_light=not t["is_dark"])

        # 右侧快捷键胶囊宽度预留（5px 圆角）
        kbd_w = 0
        if self._shortcut:
            fk = G.crisp_font(11, QFont.Medium, latin=True)
            p.setFont(fk)
            tw = QFontMetrics(fk).horizontalAdvance(self._shortcut) + 14
            pill = QRectF(round(r.right() - 14 - tw), round(r.center().y() - 10), tw, 20)
            p.setBrush(t["kbd_bg"])
            p.setPen(QPen(t["kbd_border"], px))
            p.drawRoundedRect(pill, 5, 5)
            p.setPen(QColor(t["kbd_tx"]))
            p.drawText(pill, Qt.AlignCenter, self._shortcut)
            kbd_w = tw + 22

        tx_left = round(med.right() + 12)
        tx_w = max(40, r.right() - tx_left - kbd_w - 8)
        ft = G.crisp_font(14, QFont.DemiBold)
        p.setFont(ft)
        p.setPen(QColor(t["tx"]))
        p.drawText(QRectF(tx_left, round(r.top() + 8), tx_w, 19), Qt.AlignLeft | Qt.AlignVCenter, self._name)

        fs = G.crisp_font(11, QFont.Normal)
        p.setFont(fs)
        p.setPen(QColor(t["tx3"]))
        sub = QFontMetrics(fs).elidedText(self._desc, Qt.ElideRight, int(tx_w))
        p.drawText(QRectF(tx_left, round(r.top() + 27), tx_w, 16), Qt.AlignLeft | Qt.AlignVCenter, sub)

        if self._kbd_focused:
            G.paint_focus_ring(p, r, 10, is_dark=t["is_dark"], dpr=dpr)
        p.end()


class _RecessedTrayFrame(QWidget):
    """第二层：轻盈内凹 Bento 分舱托盘（12px 精工圆角），承托分类工具键。"""

    def __init__(self, panel):
        super().__init__()
        self._panel = panel

    def paintEvent(self, ev):
        p = QPainter(self)
        theme = "dark" if self._panel.pal is C.DARK else "light"
        G.paint_recessed_tray(p, self.rect(), 12, theme=theme, dpr=self.devicePixelRatioF())
        p.end()


class _BentoSectionHeader(QWidget):
    """R335 Bento 分舱微标头：柔和语义色点 + 11px 分类名 + 右侧弱化项数（FreeType 锐利自绘）。"""

    def __init__(self, panel, title, count_text, dot_hex="#2563eb", dark_dot_hex="#60a5fa"):
        super().__init__()
        self._panel = panel
        self._title = title
        self._count = count_text
        self._dot_light = dot_hex
        self._dot_dark = dark_dot_hex
        self.setFixedHeight(16)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)

    def paintEvent(self, ev):
        t = self._panel._gtok()
        is_dark = t["is_dark"]
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(self.rect())
        # 左侧 5px 语义微圆点
        dot_c = QColor(self._dot_dark if is_dark else self._dot_light)
        dot_c.setAlpha(185 if is_dark else 165)
        p.setPen(Qt.NoPen)
        p.setBrush(dot_c)
        cy = r.center().y()
        p.drawEllipse(QPointF(r.left() + 4.5, cy), 2.5, 2.5)
        # 分类标题
        ft = G.crisp_font(11, QFont.DemiBold)
        p.setFont(ft)
        p.setPen(QColor(t["tx2"] if not is_dark else t["tx3"]))
        p.drawText(QRectF(r.left() + 12, r.top(), r.width() - 56, r.height()),
                   Qt.AlignVCenter | Qt.AlignLeft, self._title)
        # 右侧数量微标
        fc = G.crisp_font(10, QFont.Normal)
        p.setFont(fc)
        cnt_c = QColor(t["tx3"])
        cnt_c.setAlpha(175 if is_dark else 165)
        p.setPen(cnt_c)
        p.drawText(QRectF(r.right() - 46, r.top(), 44, r.height()),
                   Qt.AlignVCenter | Qt.AlignRight, self._count)
        p.end()


class _SculptedToolTile(QFrame):
    """第二层内：Bento 分类按键（8.5px 圆角 + 7px 图标章 + 120ms 悬停平滑 + 键盘焦点）。"""

    def __init__(self, panel, name, meth, color_hex, desc, hk, height=46, wide_sub="", wide_shortcut=""):
        super().__init__()
        self._panel = panel
        self._name = name
        self._meth = meth
        self._color = color_hex
        self._wide_sub = wide_sub
        self._wide_shortcut = wide_shortcut
        self.setObjectName("actBlock")
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        tip_hk = wide_shortcut or (f"直达 {hk}" if hk else "")
        self.setToolTip(f"{name}（{desc}）" + (f" · {tip_hk}" if tip_hk else ""))
        self._down = False
        self._kbd_focused = False
        self._ha = _HoverAnim(self, 120)
        self._em = QLabel(self)
        self._em.setObjectName("emLbl")
        self._em.setProperty("lucide", "true")
        self._em.setPixmap(icons.lucide(ACT_LUCIDE.get(meth, "scissors"), color_hex, 16))
        self._em.hide()

    def set_shortcut(self, text):
        self._wide_shortcut = text or ""
        self.update()

    def set_kbd_focused(self, on):
        on = bool(on)
        if self._kbd_focused != on:
            self._kbd_focused = on
            self.update()

    def enterEvent(self, e):
        self._panel._clear_kbd_on_mouse()
        self._ha.to(True)
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._down = False
        self._ha.to(False)
        super().leaveEvent(e)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self._down = True
            self.update()
            self.fire()
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseReleaseEvent(self, ev):
        if self._down:
            self._down = False
            self.update()
        super().mouseReleaseEvent(ev)

    def paintEvent(self, ev):
        t = self._panel._gtok()
        ht = max(self._ha.value, 0.75 if self._kbd_focused else 0.0)
        dpr = self.devicePixelRatioF()

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -2)
        if self._down:
            r = r.translated(0, 0.8)
        elif ht > 0.01:
            r = r.translated(0, -0.45 * ht)

        if self._down:
            top_c, bot_c, bd = t["key_press_top"], t["key_press_bot"], t["key_border_hover"]
        else:
            top_c = G.lerp_color(t["key_top"], t["key_hover_top"], ht)
            bot_c = G.lerp_color(t["key_bot"], t["key_hover_bot"], ht)
            bd = G.lerp_color(t["key_border_outer"], t["key_border_hover"], ht)
        drop_c = G.lerp_color(t["key_drop_sh"], t["key_drop_sh_hover"], ht)
        G.paint_sculpted_key(
            p, r, 8.5, top_c, bot_c, bd,
            top_hi=t["key_top_hi"], bot_sh=t["key_bot_sh"],
            drop_sh=drop_c, dpr=dpr, pressed=self._down, crystal_light=not t["is_dark"],
        )

        med_s = 28
        med = QRectF(round(r.left() + 10), round(r.center().y() - med_s / 2), med_s, med_s)
        G.paint_medallion(p, med, 7, ACT_LUCIDE.get(self._meth, "scissors"),
                          _MEDALLION_MAP.get(self._meth, "slate"),
                          icon_size=14, dpr=dpr, hovered=ht > 0.35, crystal_light=not t["is_dark"])

        if self._wide_sub:
            pill_w = 0
            if self._wide_shortcut:
                fk = G.crisp_font(10.5, QFont.DemiBold, latin=True)
                p.setFont(fk)
                pill_w = QFontMetrics(fk).horizontalAdvance(self._wide_shortcut) + 12
                pill = QRectF(round(r.right() - 10 - pill_w), round(r.center().y() - 10), pill_w, 20)
                p.setBrush(QColor(255, 255, 255, 16) if t["is_dark"] else QColor(37, 99, 235, 16))
                p.setPen(QPen(QColor(255, 255, 255, 26) if t["is_dark"] else QColor(37, 99, 235, 36), 1.0))
                p.drawRoundedRect(pill, 5, 5)
                p.setPen(QColor(t["tx2"]) if t["is_dark"] else QColor(t["accent"]))
                p.drawText(pill, Qt.AlignCenter, self._wide_shortcut)
            text_w = max(40, r.right() - med.right() - 18 - (pill_w + 8 if pill_w else 0))
            ft = G.crisp_font(13, QFont.DemiBold)
            p.setFont(ft)
            p.setPen(QColor(t["tx"]))
            p.drawText(QRectF(round(med.right() + 10), round(r.center().y() - 17), text_w, 18),
                       Qt.AlignVCenter | Qt.AlignLeft, self._name)
            fs = G.crisp_font(10.5, QFont.Normal)
            p.setFont(fs)
            p.setPen(QColor(t["tx3"]))
            p.drawText(QRectF(round(med.right() + 10), round(r.center().y() + 1), text_w, 16),
                       Qt.AlignVCenter | Qt.AlignLeft, self._wide_sub)
        else:
            f = G.crisp_font(13, QFont.Normal)
            p.setFont(f)
            p.setPen(QColor(t["tx"]))
            p.drawText(QRectF(round(med.right() + 9), r.top(), r.right() - med.right() - 15, r.height()),
                       Qt.AlignVCenter | Qt.AlignLeft, self._name)

        if self._kbd_focused:
            G.paint_focus_ring(p, r, 8.5, is_dark=t["is_dark"], dpr=dpr)
        p.end()


class _SystemMatteKey(QFrame):
    """第三层：底部单行 4 枚等宽系统键（8px 圆角 + 120ms 悬停平滑 + 键盘焦点）。"""

    def __init__(self, panel, name, meth, color_hex, desc, hk):
        super().__init__()
        self._panel = panel
        self._name = name
        self._display = _SYS_LABELS.get(name, name)
        self._meth = meth
        self._color = color_hex
        self.setObjectName("tile")
        self.setFixedHeight(36)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        self.setToolTip(f"{name}（{desc}）" + (f" · 直达 {hk}" if hk else ""))
        self._down = False
        self._kbd_focused = False
        self._ha = _HoverAnim(self, 120)
        self._em = QLabel(self)
        self._em.setObjectName("emLbl")
        self._em.setProperty("lucide", "true")
        self._em.setPixmap(icons.lucide(ACT_LUCIDE.get(meth, "scissors"), color_hex, 13))
        self._em.hide()

    def set_kbd_focused(self, on):
        on = bool(on)
        if self._kbd_focused != on:
            self._kbd_focused = on
            self.update()

    def enterEvent(self, e):
        self._panel._clear_kbd_on_mouse()
        self._ha.to(True)
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._down = False
        self._ha.to(False)
        super().leaveEvent(e)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self._down = True
            self.update()
            self.fire()
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseReleaseEvent(self, ev):
        if self._down:
            self._down = False
            self.update()
        super().mouseReleaseEvent(ev)

    def paintEvent(self, ev):
        t = self._panel._gtok()
        ht = max(self._ha.value, 0.75 if self._kbd_focused else 0.0)
        dpr = self.devicePixelRatioF()

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -1.5)
        if self._down:
            r = r.translated(0, 0.6)
        elif ht > 0.01:
            r = r.translated(0, -0.35 * ht)

        if self._down:
            top_c, bot_c, bd = t["key_press_top"], t["key_press_bot"], t["key_border_hover"]
        else:
            top_c = G.lerp_color(t["sys_top"], t["sys_hover_top"], ht)
            bot_c = G.lerp_color(t["sys_bot"], t["sys_hover_bot"], ht)
            bd = G.lerp_color(t["key_border_outer"], t["key_border_hover"], ht)
        drop_c = QColor(t["key_drop_sh"].red(), t["key_drop_sh"].green(), t["key_drop_sh"].blue(),
                        round(t["key_drop_sh"].alpha() * ht)) if ht > 0.02 else None
        G.paint_sculpted_key(
            p, r, 8, top_c, bot_c, bd,
            top_hi=t["key_top_hi"],
            drop_sh=drop_c,
            dpr=dpr, pressed=self._down, crystal_light=not t["is_dark"],
        )

        f = G.crisp_font(12, QFont.Medium)
        p.setFont(f)
        tw = QFontMetrics(f).horizontalAdvance(self._display)
        ic_s = 14
        gap = 7
        total_w = ic_s + gap + tw
        sx = round(r.center().x() - total_w / 2.0)

        ic_col = t["tx"] if ht > 0.45 else t["tx2"]
        pm = icons.lucide(ACT_LUCIDE.get(self._meth, "monitor"), ic_col, ic_s, dpr=dpr, sw=1.9)
        p.drawPixmap(QPointF(sx, round(r.center().y() - ic_s / 2.0)), pm)
        p.setPen(QColor(ic_col))
        p.drawText(QRectF(sx + ic_s + gap, r.top(), tw + 4, r.height()),
                   Qt.AlignVCenter | Qt.AlignLeft, self._display)

        if self._kbd_focused:
            G.paint_focus_ring(p, r, 8, is_dark=t["is_dark"], dpr=dpr)
        p.end()


class Panel(QWidget):
    actionTriggered = Signal(str, str)   # (method, arg)
    COLS = 3

    def __init__(self, settings):
        super().__init__(None)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setWindowTitle("简截 Lite" if LITE else "简截")
        self._storage_paths = {}
        self._storage_text = ""
        self._storage_state = "unset"
        self.setWindowIcon(C.app_qicon())
        self.S = settings
        self.launch_session = PanelLaunchSession(self)
        self.pal = C.palette(settings.get("theme", "light"))
        self._use_win11_dwm = G.supports_win11_dwm()
        self._live_acrylic = False
        self._screen_hooked = False
        if self._use_win11_dwm:
            # Win11 使用原生 DWM 硬件圆角与系统阴影，保留实底以维持 ClearType 100% 字体锐度
            self.setAttribute(Qt.WA_NoSystemBackground, True)
        else:
            self.setAttribute(Qt.WA_TranslucentBackground, True)
        # R335：方案 C 左右 Bento 物理分舱黄金尺寸（696 × 558，50/50 对称分舱 + 零纵滚 + 精简版本底栏）
        self._base_height = 558 if not LITE else 366
        self.setFixedSize(696, self._base_height)
        self.setFocusPolicy(Qt.StrongFocus)
        self._edge_resizer = None
        self._hero_cards = {}
        self._card_by_meth = {}
        self._nav_order = []
        self._nav_cols = 4
        self._tray_grid_meths = []
        self._sys_row_meths = []
        self._kbd_meth = None
        self._popup_anim = None
        self._tray_frames = []
        self._bento_headers = []
        self.build_ui()
        self.setStyleSheet(self.qss())
        self._sync_glass_backdrop()

    def _gtok(self):
        return G.tokens("dark" if self.pal is C.DARK else "light")

    def _sync_glass_backdrop(self):
        want = bool(self.S.get("liquid_glass", C.DEFAULTS.get("liquid_glass", True)))
        is_dark = (self.pal is C.DARK)
        if self._use_win11_dwm and not self.testAttribute(Qt.WA_TranslucentBackground):
            self._live_acrylic = G.apply_win11_frame(self, dark=is_dark, enable_acrylic=want)
        else:
            self._live_acrylic = False
        self.update()

    def _refresh_dpr_assets(self, *_args):
        dpr = max(1.0, self.devicePixelRatioF())
        if hasattr(self, "_logo") and self._logo is not None:
            pm = C.app_icon(round(36 * dpr))
            pm.setDevicePixelRatio(dpr)
            self._logo.setPixmap(pm)
        if hasattr(self, "_storage_ic") and self._storage_ic is not None:
            t = self._gtok()
            self._storage_ic.setPixmap(icons.lucide("folder", t["tx3"], 14, dpr=dpr, sw=1.9))
        if hasattr(self, "support_btn"):
            bubble = QPixmap(round(16 * dpr), round(16 * dpr))
            bubble.setDevicePixelRatio(dpr)
            bubble.fill(Qt.transparent)
            p = QPainter(bubble)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QPen(QColor("#b9d7ff" if self._gtok()["is_dark"] else "#204fa5"),
                          1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            outline = QPainterPath(QPointF(4, 11))
            outline.lineTo(2.5, 13.5)
            outline.lineTo(7, 12)
            outline.cubicTo(12, 12.5, 14, 10, 14, 7)
            outline.cubicTo(14, 1, 2, 1, 2, 7)
            outline.cubicTo(2, 9, 3, 10, 4, 11)
            p.drawPath(outline)
            p.drawLine(QPointF(5.5, 7), QPointF(10.5, 7))
            p.end()
            self.support_btn.setIcon(QIcon(bubble))
        for btn in self.findChildren(_HoverIconBtn):
            btn.update()
        self.update()

    # ---------- QSS ----------
    def qss(self):
        t = self._gtok()
        return f"""
        QWidget {{ color:{t['tx']}; font-family:'Segoe UI','Microsoft YaHei UI'; }}
        #root {{ background:transparent; border:none; border-radius:10px; }}
        #iconBtn {{ background:transparent; border:none; padding:0px; }}
        QScrollArea {{ border:none; background:transparent; }}
        QScrollArea > QWidget {{ background:transparent; }}
        #body {{ background:transparent; border-radius:10px; }}
        #actBlock {{ background:transparent; border:none; border-radius:12px; }}
        #tile {{ background:transparent; border:none; border-radius:10px; }}
        QLabel {{ background:transparent; }}
        #descLbl {{ font-size:11px; color:{t['tx3']};
                    font-family:'Segoe UI','Microsoft YaHei UI'; }}
        #footLbl {{ color:{t['tx3']}; font-size:11px;
                    font-family:'Segoe UI','Microsoft YaHei UI'; }}
        #supportLink {{ background:{'#1c365b' if t['is_dark'] else '#e7efff'};
                        color:{'#b9d7ff' if t['is_dark'] else '#204fa5'};
                        border:1px solid transparent; border-radius:7px;
                        padding:5px 11px; font-size:13px; font-weight:600; }}
        #supportLink:hover {{ background:{'#274570' if t['is_dark'] else '#d8e7ff'}; }}
        #supportLink:focus {{ border-color:{t['accent']}; }}
        #storageCard {{ background:transparent; border:none; border-radius:{C.UI_RADIUS}px; }}
        #storagePath {{ font-size:12px; color:{t['tx2']};
                        font-family:'Segoe UI','Microsoft YaHei UI'; }}
        #storageSetup {{ background:transparent; color:{t['accent']}; border:none; border-radius:6px;
                           padding:2px 7px; font-size:12px; font-weight:600; }}
        #storageSetup:hover {{ background:{t['accent_soft_css']}; }}
        #storageOpen {{ background:transparent; color:{t['accent']}; border:none;
                          border-radius:6px; padding:2px 7px; font-size:12px; font-weight:600; }}
        #storageOpen:hover, #storageOpen:focus {{ background:{t['accent_soft_css']}; }}
        #storageError {{ color:#ef4444; font-size:11px; }}
        {G.tooltip_qss(t['name'])}
        """

    def build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        root = QWidget()
        root.setObjectName("root")
        outer.addWidget(root)
        lay = QVBoxLayout(root)
        lay.setContentsMargins(20, 16, 20, 14)
        lay.setSpacing(12)

        # 头部
        head = QHBoxLayout()
        head.setSpacing(10)
        self._logo = QLabel()
        self._logo.setFixedSize(36, 36)
        self._logo.setAlignment(Qt.AlignCenter)
        brand_col = QVBoxLayout()
        brand_col.setSpacing(0)
        title = QLabel("简截")
        title.setStyleSheet("font-size:16px;font-weight:700;")
        title.setAttribute(Qt.WA_TransparentForMouseEvents)
        ver = QLabel("JianJie for Windows")
        ver.setObjectName("descLbl")
        ver.setAttribute(Qt.WA_TransparentForMouseEvents)
        brand_col.addWidget(title)
        brand_col.addWidget(ver)
        head.addWidget(self._logo)
        head.addLayout(brand_col)
        head.addStretch()
        self.support_btn = QPushButton("反馈与支持")
        self.support_btn.setObjectName("supportLink")
        self.support_btn.setAutoDefault(False)
        self.support_btn.setMinimumHeight(32)
        self.support_btn.setIconSize(QSize(16, 16))
        self.support_btn.setFocusPolicy(Qt.StrongFocus)
        self.support_btn.setAccessibleName("反馈与支持")
        self.support_btn.setCursor(Qt.PointingHandCursor)
        self.support_btn.setToolTip("提问题、试新版，或支持简截")
        self.support_btn.clicked.connect(lambda: self.fire("about_support", ""))
        head.addWidget(self.support_btn)

        settings = _HoverIconBtn("settings", 16, sw=1.85, pal=self.pal)
        settings.setObjectName("iconBtn")
        settings.setToolTip("设置（快捷键、透明玻璃、提示位置、自启动与指针）")
        settings.setAccessibleName("设置")
        settings.clicked.connect(lambda: self.fire("settings", ""))
        head.addWidget(settings)

        gear = _HoverIconBtn("moon", 16, sw=1.85, pal=self.pal, alt_name="sun")
        gear.setObjectName("iconBtn")
        gear.setToolTip("切换液态玻璃（浅） / 烟熏曜石（暗）")
        gear.clicked.connect(self.toggle_theme_placeholder)
        head.addWidget(gear)

        closeb = _HoverIconBtn("x", 16, sw=1.9, pal=self.pal, danger=True)
        closeb.setObjectName("iconBtn")
        closeb.setToolTip("关闭面板（托盘图标仍在）")
        closeb.clicked.connect(self.hide)
        head.addWidget(closeb)
        lay.addLayout(head)
        self._title_row = head
        self._title_controls = (settings, gear, closeb)
        self._title_brand = brand_col
        self._title_second = QHBoxLayout()
        self._title_second.addStretch()
        lay.addLayout(self._title_second)
        self._support_wrapped = False

        # 主体区（极简三段整齐秩序）
        self.scroll = QScrollArea()
        self.scroll.setFocusPolicy(Qt.NoFocus)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("body")
        self.body_lay = QVBoxLayout(body)
        self.body_lay.setContentsMargins(0, 2, 0, 0)
        self.body_lay.setSpacing(12)
        self.scroll.setWidget(body)
        lay.addWidget(self.scroll, 1)

        # 极简底栏
        self._foot_div = QFrame()
        self._foot_div.setFixedHeight(1)
        lay.addWidget(self._foot_div)

        self.storage_card = QFrame()
        self.storage_card.setObjectName("storageCard")
        box = QVBoxLayout(self.storage_card)
        box.setContentsMargins(2, 0, 2, 0)
        box.setSpacing(3)
        row = QHBoxLayout()
        row.setSpacing(6)
        self._storage_ic = QLabel()
        self._storage_ic.setFixedSize(16, 16)
        self._storage_ic.setAlignment(Qt.AlignCenter)
        self._storage_ic.setToolTip("截图、录屏、任务、索引与互传文件的存储位置")
        row.addWidget(self._storage_ic)
        self.storage_title = QLabel("存放位置")
        self.storage_title.setObjectName("descLbl")
        self.storage_title.hide()
        row.addWidget(self.storage_title)
        self.storage_value = QLabel()
        self.storage_value.setObjectName("storagePath")
        self.storage_value.setTextFormat(Qt.PlainText)
        self.storage_value.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.storage_value.setAccessibleName("文件存放位置")
        row.addWidget(self.storage_value, 1)
        self.storage_open = QPushButton("打开")
        self.storage_open.setObjectName("storageOpen")
        self.storage_open.setFocusPolicy(Qt.NoFocus)
        self.storage_open.setCursor(Qt.PointingHandCursor)
        self.storage_open.setAccessibleName("打开存放目录")
        self.storage_open.clicked.connect(lambda: self.fire("open_save_dir", "root"))
        row.addWidget(self.storage_open)
        self.storage_setup = QPushButton("更改")
        self.storage_setup.setObjectName("storageSetup")
        self.storage_setup.setFocusPolicy(Qt.NoFocus)
        self.storage_setup.setCursor(Qt.PointingHandCursor)
        self.storage_setup.clicked.connect(lambda: self.fire("save_dir", ""))
        row.addWidget(self.storage_setup)
        box.addLayout(row)

        self.storage_error = QLabel()
        self.storage_error.setObjectName("storageError")
        self.storage_error.setTextFormat(Qt.PlainText)
        self.storage_error.setWordWrap(True)
        self.storage_error.hide()
        box.addWidget(self.storage_error)

        meta_row = QHBoxLayout()
        meta_row.setContentsMargins(0, 1, 0, 0)
        meta_row.setSpacing(8)
        self._ver_lbl = QLabel(f"v{C.APP_VERSION} · {C.APP_BUILD_ID}")
        self._ver_lbl.setObjectName("footLbl")
        self._ver_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
        meta_row.addWidget(self._ver_lbl)
        meta_row.addStretch(1)
        box.addLayout(meta_row)
        lay.addWidget(self.storage_card)

        self.rows = []
        self._tray_frame = None
        self._refresh_dpr_assets()
        self._sync_footer_chrome()
        self.refresh()

    def _sync_footer_chrome(self):
        t = self._gtok()
        self._foot_div.setStyleSheet(f"background:{t['div_css']};")
        dpr = max(1.0, self.devicePixelRatioF())
        self._storage_ic.setPixmap(icons.lucide("folder", t["tx3"], 14, dpr=dpr, sw=1.9))
        if getattr(self, "_tray_frame", None) is not None:
            self._tray_frame.update()
        for tf in getattr(self, "_tray_frames", ()):
            tf.update()
        for hdr in getattr(self, "_bento_headers", ()):
            hdr.update()

    def _hero_shortcut(self, meth):
        hk = self.S.get("hotkeys", {})
        if isinstance(hk, dict):
            hk_key = {"shot": "shot", "long": "longshot", "rec": "rec", "clip": "clip"}.get(meth)
            if hk_key and hk.get(hk_key):
                return hk[hk_key]
        key_map = {"shot": "hotkey_shot", "long": "hotkey_long", "rec": "hotkey_rec", "clip": "hotkey_clip"}
        k = key_map.get(meth)
        return self.S.get(k, C.DEFAULTS.get(k, "")) if k else ""

    def refresh_hotkeys(self):
        for meth, card in self._hero_cards.items():
            card.set_shortcut(self._hero_shortcut(meth))
        clip_card = self._card_by_meth.get("clip")
        if clip_card is not None and hasattr(clip_card, "set_shortcut"):
            clip_card.set_shortcut(self._hero_shortcut("clip"))

    def refresh(self):
        while self.body_lay.count():
            it = self.body_lay.takeAt(0)
            w = it.widget()
            if w:
                w.deleteLater()
        self.rows = []
        self._hero_cards = {}
        self._card_by_meth = {}
        self._nav_order = []
        self._tray_grid_meths = []
        self._sys_row_meths = []
        self._kbd_meth = None
        self._tray_frame = None
        self._tray_frames = []
        self._bento_headers = []
        self._nav_cols = 4
        by_meth = {a[6]: a for a in ACTIONS}

        # 第一层：1 大宝石蓝（区域截图）+ 2 横立体双联（长截图 / 录屏）
        hero_holder = QWidget()
        hero_row = QHBoxLayout(hero_holder)
        hero_row.setContentsMargins(0, 0, 0, 0)
        hero_row.setSpacing(10)

        shot_item = by_meth.get("shot")
        if shot_item:
            _g, name, _gl, bg, desc, _hk, m = shot_item
            big = _HeroCaptureBig(self, name, m, bg, desc, self._hero_shortcut(m))
            big.fire = lambda mm=m, aa=name: self.fire(mm, aa)
            hero_row.addWidget(big, 23)
            self._hero_cards[m] = big
            self._card_by_meth[m] = big
            self._nav_order.append(m)
            self.rows.append((big, name, desc))

        right_meths = [m for m in ("long", "rec") if m in by_meth]
        if right_meths:
            stack_holder = QWidget()
            stack = QVBoxLayout(stack_holder)
            stack.setContentsMargins(0, 0, 0, 0)
            stack.setSpacing(10)
            for m in right_meths:
                _g, name, _gl, bg, desc, _hk, mm = by_meth[m]
                card = _HeroCaptureWide(self, name, mm, bg, desc, self._hero_shortcut(mm))
                card.fire = lambda m0=mm, a0=name: self.fire(m0, a0)
                stack.addWidget(card)
                self._hero_cards[mm] = card
                self._card_by_meth[mm] = card
                self._nav_order.append(mm)
                self.rows.append((card, name, desc))
            if len(right_meths) == 1:
                stack.addStretch(1)
            hero_row.addWidget(stack_holder, 20)
        self.body_lay.addWidget(hero_holder)

        # 第二层：R335 方案 C 左右 Bento 物理分舱（左：图像与媒体 2×3 | 右上：多端互联 2×1 | 右下：桌面效率 2×2）
        media_items = [by_meth[m] for m in _BENTO_MEDIA_METHS if m in by_meth]
        connect_items = [by_meth[m] for m in _BENTO_CONNECT_METHS if m in by_meth]
        work_items = [by_meth[m] for m in _BENTO_WORK_METHS if m in by_meth]

        def _make_bento_box(title, items, cols, tile_h, vgap, dot_l, dot_d, first_span=False):
            box = _RecessedTrayFrame(self)
            self._tray_frames.append(box)
            bl = QVBoxLayout(box)
            bl.setContentsMargins(10, 8, 10, 9)
            bl.setSpacing(6)
            hdr = _BentoSectionHeader(self, title, f"{len(items)} 项", dot_hex=dot_l, dark_dot_hex=dot_d)
            self._bento_headers.append(hdr)
            bl.addWidget(hdr)
            grid = QGridLayout()
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setHorizontalSpacing(8)
            grid.setVerticalSpacing(vgap)
            for idx, (_g, name, _gl, bg, desc, hk, m) in enumerate(items):
                if first_span and idx == 0:
                    tile = _SculptedToolTile(
                        self, name, m, bg, desc, hk, height=tile_h,
                        wide_sub=desc, wide_shortcut=self._hero_shortcut(m),
                    )
                    tile.fire = lambda mm=m, aa=name: self.fire(mm, aa)
                    grid.addWidget(tile, 0, 0, 1, cols)
                else:
                    tile = _SculptedToolTile(self, name, m, bg, desc, hk, height=tile_h)
                    tile.fire = lambda mm=m, aa=name: self.fire(mm, aa)
                    pos = (idx - 1) if first_span else idx
                    r_idx = (pos // cols) + (1 if first_span else 0)
                    c_idx = pos % cols
                    grid.addWidget(tile, r_idx, c_idx)
                self._card_by_meth[m] = tile
                self.rows.append((tile, name, desc))
            bl.addLayout(grid)
            return box

        if media_items and (connect_items or work_items):
            bento_holder = QWidget()
            bento_row = QHBoxLayout(bento_holder)
            bento_row.setContentsMargins(0, 0, 0, 0)
            bento_row.setSpacing(10)

            # 左舱：图像与媒体（第 1 行剪贴板历史跨 2 列 + 下方 2×2，总高仍为 225px，与右舱严格上下齐平）
            left_box = _make_bento_box("图像与媒体", media_items, 2, tile_h=54, vgap=12,
                                       dot_l="#4f46e5", dot_d="#818cf8", first_span=True)
            self._tray_frame = left_box
            bento_row.addWidget(left_box, 1)

            # 右舱上下两块：多端互联（84px）+ 10px 缝 + 桌面效率（131px）= 225px
            right_holder = QWidget()
            right_col = QVBoxLayout(right_holder)
            right_col.setContentsMargins(0, 0, 0, 0)
            right_col.setSpacing(10)
            if connect_items:
                right_col.addWidget(_make_bento_box("多端互联", connect_items, 2, tile_h=45, vgap=8,
                                                    dot_l="#2563eb", dot_d="#60a5fa"))
            if work_items:
                right_col.addWidget(_make_bento_box("桌面效率", work_items, 2, tile_h=42, vgap=8,
                                                    dot_l="#059669", dot_d="#34d399"))
            bento_row.addWidget(right_holder, 1)
            self.body_lay.addWidget(bento_holder)

            # 按视觉空间矩阵写入键盘导航顺序
            self._nav_cols = 4
            row_matrix = (
                ("clip", "phone_receive", "iphone_mirror"),
                ("colorpick", "ocr", "fsearch", "note"),
                ("imgedit", "trim", "pomodoro", "calendar"),
            )
            for row_meths in row_matrix:
                for m in row_meths:
                    if m in self._card_by_meth:
                        self._tray_grid_meths.append(m)
                        self._nav_order.append(m)
        else:
            # Lite 精简模式回退：单托盘容纳剩余项
            tray_items = [by_meth[m] for m in _TRAY_METHS if m in by_meth]
            if tray_items:
                self._nav_cols = self.COLS
                tray = _RecessedTrayFrame(self)
                self._tray_frame = tray
                self._tray_frames.append(tray)
                grid = QGridLayout(tray)
                grid.setContentsMargins(10, 10, 10, 10)
                grid.setHorizontalSpacing(9)
                grid.setVerticalSpacing(9)
                for idx, (_g, name, _gl, bg, desc, hk, m) in enumerate(tray_items):
                    tile = _SculptedToolTile(self, name, m, bg, desc, hk, height=48)
                    tile.fire = lambda mm=m, aa=name: self.fire(mm, aa)
                    grid.addWidget(tile, idx // self.COLS, idx % self.COLS)
                    self._card_by_meth[m] = tile
                    self._tray_grid_meths.append(m)
                    self._nav_order.append(m)
                    self.rows.append((tile, name, desc))
                self.body_lay.addWidget(tray)

        # 第三层：轻盈单行 4 枚等宽哑光系统键
        used = set(_HERO_METHS) | set(_TRAY_METHS)
        sys_items = [by_meth[m] for m in _SYS_METHS if m in by_meth]
        for a in ACTIONS:
            if a[6] not in used and a[6] not in _SYS_METHS:
                sys_items.append(a)
        if sys_items:
            sys_holder = QWidget()
            srow = QHBoxLayout(sys_holder)
            srow.setContentsMargins(0, 0, 0, 0)
            srow.setSpacing(9)
            for _g, name, _gl, bg, desc, hk, m in sys_items:
                key = _SystemMatteKey(self, name, m, bg, desc, hk)
                key.fire = lambda mm=m, aa=name: self.fire(mm, aa)
                srow.addWidget(key, 1)
                self._card_by_meth[m] = key
                self._sys_row_meths.append(m)
                self._nav_order.append(m)
                self.rows.append((key, name, desc))
            self.body_lay.addWidget(sys_holder)

        self.body_lay.addStretch(1)
        self._sync_footer_chrome()

    def _soft_shadow(self, w):
        return

    def fire(self, meth, arg):
        self.actionTriggered.emit(meth, arg)

    def toggle_theme_placeholder(self):
        self.fire("theme", "")

    def refresh_storage(self):
        try:
            configured, ready, self._storage_paths = C.storage_locations()
            self.S["save_dir"] = configured
            if ready:
                self.storage_title.setText("存放位置")
                self.storage_title.hide()
                self.storage_setup.setText("更改")
                self._storage_text = configured
                self._storage_state = "ready"
            else:
                self.storage_title.setText("先设置存放位置")
                self.storage_title.show()
                self.storage_setup.setText("设置")
                self._storage_text = ("原位置不可用，请更改" if configured
                                      else self._storage_paths["pictures"])
                self._storage_state = "broken" if configured else "unset"
            self._render_storage_paths()
            self.storage_error.hide()
        except OSError as e:
            self.show_storage_error("无法读取保存目录：" + str(e))

    def _render_storage_paths(self):
        kinds = [("pictures", "截图 / 长截图 / GIF / 录屏"),
                 ("data", "任务 / 设置 / 文件索引"), ("receive", "收到的互传文件")]
        detail = "\n".join(f"{text}：{self._storage_paths.get(kind, '')}" for kind, text in kinds)
        v = self.storage_value
        v.setText(v.fontMetrics().elidedText(self._storage_text, Qt.ElideMiddle, max(80, v.width())))
        v.setToolTip(detail)
        v.setAccessibleDescription(detail)
        t = self._gtok()
        color = {"ready": t["tx2"], "unset": t["tx3"], "broken": "#ef4444"}[self._storage_state]
        v.setStyleSheet(f"QLabel#storagePath{{color:{color};font-size:12px;background:transparent;}}")

    def show_storage_error(self, message):
        self.storage_error.setText(message)
        self.storage_error.show()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._render_storage_paths()
        if hasattr(self, "_title_row"):
            self._place_support_entry()

    def _place_support_entry(self):
        head = self._title_row
        controls = sum(btn.sizeHint().width() for btn in self._title_controls)
        required = (self._logo.width() + self._title_brand.sizeHint().width()
                    + self.support_btn.sizeHint().width() + controls + 6 * head.spacing())
        wrap = required > self.width() - 40
        if wrap == self._support_wrapped:
            return
        self._support_wrapped = wrap
        if wrap:
            head.removeWidget(self.support_btn)
            self._title_second.addWidget(self.support_btn)
        else:
            self._title_second.removeWidget(self.support_btn)
            head.insertWidget(3, self.support_btn)
        extra = max(0, self._title_brand.sizeHint().height() - self._logo.height())
        if wrap:
            extra += self.support_btn.sizeHint().height() + 12
        self.setFixedHeight(min(self._base_height + extra, self.screen().availableGeometry().height() - 16))

    # ---------- R330 键盘空间导航（方向键 / Tab / Enter / Esc） ----------
    def _set_kbd_focus(self, meth):
        if meth is not None and meth not in self._card_by_meth:
            meth = None
        if self._kbd_meth == meth:
            return
        old = self._card_by_meth.get(self._kbd_meth)
        if old is not None and hasattr(old, "set_kbd_focused"):
            old.set_kbd_focused(False)
        self._kbd_meth = meth
        cur = self._card_by_meth.get(meth)
        if cur is not None and hasattr(cur, "set_kbd_focused"):
            cur.set_kbd_focused(True)

    def _clear_kbd_on_mouse(self):
        if self._kbd_meth is not None:
            self._set_kbd_focus(None)

    def _kbd_step(self, delta):
        if not self._nav_order:
            return
        if self._kbd_meth not in self._nav_order:
            self._set_kbd_focus(self._nav_order[0 if delta > 0 else -1])
            return
        idx = self._nav_order.index(self._kbd_meth)
        self._set_kbd_focus(self._nav_order[(idx + delta) % len(self._nav_order)])

    def _kbd_move(self, key):
        if not self._nav_order:
            return
        cur = self._kbd_meth
        if cur is None:
            self._set_kbd_focus(self._nav_order[0])
            return

        cols = getattr(self, "_nav_cols", self.COLS)
        tray = self._tray_grid_meths
        sysr = self._sys_row_meths
        tray_rows = (len(tray) + cols - 1) // cols if tray else 0

        # 1. 第一层：捕获核心（左 shot | 右上 long / 右下 rec）
        if cur == "shot":
            if key == Qt.Key_Right:
                nxt = "long" if "long" in self._card_by_meth else ("rec" if "rec" in self._card_by_meth else None)
                if nxt:
                    self._set_kbd_focus(nxt)
            elif key == Qt.Key_Down:
                if tray:
                    self._set_kbd_focus(tray[0])
                elif sysr:
                    self._set_kbd_focus(sysr[0])
            return
        if cur == "long":
            if key == Qt.Key_Left and "shot" in self._card_by_meth:
                self._set_kbd_focus("shot")
            elif key == Qt.Key_Down:
                if "rec" in self._card_by_meth:
                    self._set_kbd_focus("rec")
                elif tray:
                    self._set_kbd_focus(tray[min(cols - 1, len(tray) - 1)])
                elif sysr:
                    self._set_kbd_focus(sysr[-1])
            return
        if cur == "rec":
            if key == Qt.Key_Left and "shot" in self._card_by_meth:
                self._set_kbd_focus("shot")
            elif key == Qt.Key_Up and "long" in self._card_by_meth:
                self._set_kbd_focus("long")
            elif key == Qt.Key_Down:
                if tray:
                    self._set_kbd_focus(tray[min(2 if cols >= 4 else 1, len(tray) - 1)])
                elif sysr:
                    self._set_kbd_focus(sysr[min(2, len(sysr) - 1)])
            return

        # 2. 第二层：4×3 左右 Bento 分舱工具网格
        if cur in tray:
            idx = tray.index(cur)
            r, c = divmod(idx, cols)
            if key == Qt.Key_Left and c > 0:
                self._set_kbd_focus(tray[idx - 1])
            elif key == Qt.Key_Right and c + 1 < cols and idx + 1 < len(tray):
                self._set_kbd_focus(tray[idx + 1])
            elif key == Qt.Key_Up:
                if r > 0:
                    self._set_kbd_focus(tray[idx - cols])
                else:
                    left_half = (c < 2) if cols >= 4 else (c == 0)
                    if left_half and "shot" in self._card_by_meth:
                        self._set_kbd_focus("shot")
                    elif "rec" in self._card_by_meth:
                        self._set_kbd_focus("rec")
                    elif "long" in self._card_by_meth:
                        self._set_kbd_focus("long")
                    elif "shot" in self._card_by_meth:
                        self._set_kbd_focus("shot")
            elif key == Qt.Key_Down:
                if idx + cols < len(tray):
                    self._set_kbd_focus(tray[idx + cols])
                elif sysr:
                    sc = round(c * (len(sysr) - 1) / max(1, cols - 1))
                    self._set_kbd_focus(sysr[min(sc, len(sysr) - 1)])
            return

        # 3. 第三层：底部 4 枚系统条
        if cur in sysr:
            sc = sysr.index(cur)
            if key == Qt.Key_Left and sc > 0:
                self._set_kbd_focus(sysr[sc - 1])
            elif key == Qt.Key_Right and sc + 1 < len(sysr):
                self._set_kbd_focus(sysr[sc + 1])
            elif key == Qt.Key_Up:
                if tray:
                    last_row_start = (tray_rows - 1) * cols
                    tc = round(sc * (cols - 1) / max(1, len(sysr) - 1))
                    self._set_kbd_focus(tray[min(last_row_start + tc, len(tray) - 1)])
                elif sc == 0 and "shot" in self._card_by_meth:
                    self._set_kbd_focus("shot")
                elif "rec" in self._card_by_meth:
                    self._set_kbd_focus("rec")

    def _stop_popup_anim(self):
        if self._popup_anim is not None:
            try:
                self._popup_anim.stop()
            except Exception:
                pass
            self._popup_anim = None
        if self.windowOpacity() < 0.999:
            self.setWindowOpacity(1.0)

    def _play_popup_anim(self, target_pos):
        self._stop_popup_anim()
        if QGuiApplication.platformName() == "offscreen":
            self.move(target_pos)
            self.setWindowOpacity(1.0)
            return
        start_pos = QPoint(target_pos.x(), target_pos.y() + 6)
        self.move(start_pos)
        self.setWindowOpacity(0.0)
        grp = QParallelAnimationGroup(self)
        a_op = QPropertyAnimation(self, b"windowOpacity", grp)
        a_op.setDuration(140)
        a_op.setStartValue(0.0)
        a_op.setEndValue(1.0)
        a_op.setEasingCurve(QEasingCurve.OutCubic)
        a_pos = QPropertyAnimation(self, b"pos", grp)
        a_pos.setDuration(140)
        a_pos.setStartValue(start_pos)
        a_pos.setEndValue(target_pos)
        a_pos.setEasingCurve(QEasingCurve.OutCubic)
        grp.addAnimation(a_op)
        grp.addAnimation(a_pos)

        def _done():
            self._popup_anim = None
            self.setWindowOpacity(1.0)
            self._sync_glass_backdrop()

        grp.finished.connect(_done)
        self._popup_anim = grp
        grp.start()

    def focusNextPrevChild(self, nxt):
        if not self._nav_order:
            return super().focusNextPrevChild(nxt)
        edge = self._nav_order[-1 if nxt else 0]
        if self.support_btn.hasFocus():
            self.setFocus(Qt.TabFocusReason if nxt else Qt.BacktabFocusReason)
            self._set_kbd_focus(self._nav_order[0 if nxt else -1])
        elif self._kbd_meth is None or self._kbd_meth == edge:
            self._set_kbd_focus(None)
            self.support_btn.setFocus(Qt.TabFocusReason if nxt else Qt.BacktabFocusReason)
        else:
            self._kbd_step(1 if nxt else -1)
        return True

    # ---------- 定位与拖动 ----------
    def popup(self):
        was_hidden = not self.isVisible()
        self._stop_popup_anim()
        self._set_kbd_focus(None)
        self.setAttribute(Qt.WA_DontShowOnScreen, False)
        target_pos = self.pos()
        try:
            scr = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
            if scr is not None:
                g = scr.geometry()
                pos = self.S.get("panel_pos")
                if isinstance(pos, (list, tuple)) and len(pos) == 2:
                    x = max(g.left() + 8, min(int(pos[0]), g.right() - self.width() - 8))
                    y = max(g.top() + 8, min(int(pos[1]), g.bottom() - self.height() - 8))
                    target_pos = QPoint(x, y)
                else:
                    target_pos = QPoint(g.center().x() - self.width() // 2,
                                        g.center().y() - self.height() // 2)
                self.move(target_pos)
        except Exception:
            pass
        if was_hidden and QGuiApplication.platformName() != "offscreen":
            self.setWindowOpacity(0.0)
        self.showNormal()
        self._sync_glass_backdrop()
        self._refresh_dpr_assets()
        self.refresh_hotkeys()
        if was_hidden:
            self._play_popup_anim(target_pos)
        self.raise_()
        self.activateWindow()
        self.setFocus(Qt.ActiveWindowFocusReason)
        try:
            self.refresh_storage()
        except Exception:
            pass
        try:
            ctypes.windll.user32.SetForegroundWindow(ctypes.c_void_p(int(self.winId())))
        except Exception:
            pass

    def prewarm(self):
        if self.isVisible():
            return
        self.setAttribute(Qt.WA_DontShowOnScreen, True)
        self.show()
        self.winId()
        self.hide()
        self.setAttribute(Qt.WA_DontShowOnScreen, False)

    def hideEvent(self, ev):
        self._stop_popup_anim()
        self._set_kbd_focus(None)
        super().hideEvent(ev)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self._stop_popup_anim()
            self._drag_off = ev.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        off = getattr(self, "_drag_off", None)
        if off and (ev.buttons() & Qt.LeftButton):
            self.move(ev.globalPosition().toPoint() - off)
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):
        if getattr(self, "_drag_off", None):
            self._drag_off = None
            self.S["panel_pos"] = [self.x(), self.y()]
            C.save_settings(self.S)
        super().mouseReleaseEvent(ev)

    def keyPressEvent(self, ev):
        k = ev.key()
        if k == Qt.Key_Escape:
            self.hide()
            ev.accept()
            return
        if k in (Qt.Key_Up, Qt.Key_Down, Qt.Key_Left, Qt.Key_Right):
            self._kbd_move(k)
            ev.accept()
            return
        if k == Qt.Key_Tab:
            self.focusNextPrevChild(True)
            ev.accept()
            return
        if k == Qt.Key_Backtab:
            self.focusNextPrevChild(False)
            ev.accept()
            return
        if k in (Qt.Key_Return, Qt.Key_Enter) and self.support_btn.hasFocus():
            if not ev.isAutoRepeat():
                self.support_btn.click()
            ev.accept()
            return
        if k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            target = self._card_by_meth.get(self._kbd_meth)
            if target is not None and hasattr(target, "fire"):
                target.fire()
                ev.accept()
                return
        super().keyPressEvent(ev)

    def showEvent(self, ev):
        super().showEvent(ev)
        C.wire_screen_adaptive(self, 600, 512 if not LITE else 310)
        wh = self.windowHandle()
        if wh is not None and not self._screen_hooked:
            self._screen_hooked = True
            try:
                wh.screenChanged.connect(self._refresh_dpr_assets)
            except Exception:
                pass
        self._sync_glass_backdrop()
        self._refresh_dpr_assets()
        self._place_support_entry()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        theme = "dark" if self.pal is C.DARK else "light"
        G.paint_optical_shell(
            p, self.rect(), 12,
            theme=theme, live_acrylic=self._live_acrylic,
            dpr=self.devicePixelRatioF(),
            clip_round=self.testAttribute(Qt.WA_TranslucentBackground),
        )
        p.end()
