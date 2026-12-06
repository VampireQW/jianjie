# -*- coding: utf-8 -*-
"""简截 JianJie — R320 极光液态玻璃（Iridescent Liquid Glass）× 烟熏曜石（Smoked Obsidian）。

光学渲染策略（方案 A · 窗内自发光极光液态玻璃 + 100% ClearType 锐利字体）：
1. 浅色模式「极光液态玻璃」：在 100% 实底窗口底层烘焙高通透粉彩极光光场（薄荷绿 / 蓝紫核 / 暖桃橘 /
   海沫青 / 浅薰衣草），叠加珠光扩散层与 1.5px 纯白晶体折光外框；上层内托盘与按键均采用半透乳白磨砂玻璃
   + 纯白晶体高光边，让底层极光从卡片缝隙与玻璃面自然透出，同时保留 Windows ClearType 亚像素抗锯齿，
   在 125% / 200% 双屏下字体刀锋锐利。
2. 暗色模式「烟熏曜石」：深邃曜石金属渐层（#1b1e26 → #12141a）+ 雕刻暗槽 + 拉丝石墨立体按键。
"""
import ctypes
import math
import os
import sys
from ctypes import wintypes

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QGuiApplication, QLinearGradient,
                           QPainter, QPainterPath, QPen, QPixmap, QRadialGradient)


def asset_path(*parts):
    """定位打包内嵌或源码目录下的 assets/ui 资源文件。"""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "assets", "ui", *parts)


_PIXMAP_CACHE = {}
_PRISM_CACHE = {}


def load_asset_pixmap(filename):
    if filename in _PIXMAP_CACHE:
        return _PIXMAP_CACHE[filename]
    path = asset_path(filename)
    pm = QPixmap(path) if os.path.isfile(path) else QPixmap()
    _PIXMAP_CACHE[filename] = pm
    return pm


def _iridescent_prism_backdrop(w, h):
    """生成并缓存浅色「蓝雾冰晶（Glacier Prism）」非透明回退光场（与真 Acrylic 微透版保持 1:1 同源色相：
    清透蓝雾冰底 + 左上晴空冰蓝折射 + 右下柔和雾蓝紫折射，既有点缀色彩、绝不花哨，又能强烈托起纯白按键）。"""
    key = (int(w), int(h))
    cached = _PRISM_CACHE.get(key)
    if cached is not None:
        return cached
    if w <= 0 or h <= 0:
        return QPixmap()

    pm = QPixmap(w, h)
    pm.fill(QColor("#dfe9fb"))
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    r = QRectF(0, 0, w, h)

    # 1. 清透蓝雾冰晶基底（86%~90% 明度，让 96% 纯白按键一秒浮起形成高级对比）
    base = QLinearGradient(r.topLeft(), r.bottomRight())
    base.setColorAt(0.0, QColor("#dce9fd"))
    base.setColorAt(0.48, QColor("#e3e9fc"))
    base.setColorAt(1.0, QColor("#dbe3f8"))
    p.fillRect(r, base)

    # 2. 同色系相邻双光点玻璃折射（晴空冰蓝 ↔ 雾长春花紫，呼应图标与主快门色系，零杂色）
    blooms = (
        (0.16, 0.18, 0.56, QColor(124, 192, 255, 118), QColor(166, 214, 255, 44)),  # 左上晴空冰蓝折光
        (0.82, 0.72, 0.54, QColor(154, 142, 255, 102), QColor(192, 186, 255, 38)),  # 右下雾长春花紫折光
        (0.52, 0.94, 0.44, QColor(142, 208, 248, 72), QColor(186, 224, 252, 24)),   # 底部微弱冰青漫反射
    )
    dim = max(w, h)
    for fx, fy, fr, c0, c1 in blooms:
        rg = QRadialGradient(w * fx, h * fy, dim * fr)
        rg.setColorAt(0.0, c0)
        rg.setColorAt(0.52, c1)
        rg.setColorAt(1.0, QColor(c1.red(), c1.green(), c1.blue(), 0))
        p.fillRect(r, rg)

    # 3. 顶部斜向玻璃柔光高光带
    sheen = QLinearGradient(r.topLeft(), QPointF(w * 0.62, h * 0.54))
    sheen.setColorAt(0.0, QColor(255, 255, 255, 128))
    sheen.setColorAt(0.44, QColor(255, 255, 255, 34))
    sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
    p.fillRect(r, sheen)
    p.end()

    if len(_PRISM_CACHE) >= 6:
        _PRISM_CACHE.clear()
    _PRISM_CACHE[key] = pm
    return pm


def crisp_font(pixel_size, weight=QFont.Normal, latin=False):
    """R322 顺滑抗锯齿字体（FreeType + PreferNoHinting + 真实字重对齐，杜绝中英混排字重割裂与 GDI 锯齿）。"""
    f = QFont("Segoe UI")
    if hasattr(f, "setFamilies"):
        f.setFamilies(["Segoe UI", "Microsoft YaHei UI"])
    f.setPixelSize(int(round(pixel_size)))
    # Microsoft YaHei UI 仅含 Regular(400) 与 Bold(700)，混排标签仅使用中英共有真实字重，避免 iPhone 投屏 等混排粗细不一
    if not latin:
        weight = QFont.Bold if weight >= QFont.DemiBold else QFont.Normal
    f.setWeight(weight)
    f.setStyleStrategy(QFont.PreferAntialias | QFont.PreferQuality)
    f.setHintingPreference(QFont.PreferNoHinting)
    return f


# ---------- R320 双材质语义令牌（浅色：极光液态玻璃 | 暗色：烟熏曜石） ----------
GLASS_THEMES = {
    "light": {
        "name": "light",
        "is_dark": False,
        # 纯黑高对比墨色文字（压住浅色极光玻璃，绝不发灰发虚）
        "tx": "#0b0f19",
        "tx2": "#334155",
        "tx3": "#5b677c",
        "accent": "#2563eb",
        "accent_hover": "#1d4ed8",
        "btn_primary": "#2563eb",
        "btn_primary_hover": "#1d4ed8",
        "accent_soft_css": "rgba(37, 99, 235, 0.12)",
        "accent_soft_q": QColor(37, 99, 235, 28),
        # R329 浅色「清透蓝雾冰晶」微透基底（明快清透的浅冰蓝珠光底 + Win11 硬件微透 + 极柔和晴空蓝/雾紫点缀）
        "glass_veil": QColor(232, 240, 253, 192),
        "frost_top": "#e2ecfd",
        "frost_bot": "#e1e7f9",
        # 轻盈淡蓝雾微凹玻璃托盘（自然托起半透纯白玻璃卡）
        "tray_bg": QColor(178, 198, 236, 54),
        "tray_border": QColor(255, 255, 255, 218),
        "tray_top_inset": QColor(62, 84, 146, 18),
        "tray_bot_hi": QColor(255, 255, 255, 242),
        # R329 浅色微透白晶玻璃按键（去掉生硬双线灰框，用 45° 半透纯白 224→172 + 单层纯白晶体亮边 + 柔和冷蓝投影）
        "key_top": QColor(255, 255, 255, 224),
        "key_bot": QColor(250, 252, 255, 172),
        "key_hover_top": QColor(255, 255, 255, 248),
        "key_hover_bot": QColor(252, 254, 255, 216),
        "key_press_top": QColor(236, 243, 254, 228),
        "key_press_bot": QColor(244, 248, 255, 198),
        "key_border": QColor(255, 255, 255, 246),
        "key_border_outer": QColor(255, 255, 255, 242),
        "key_border_hover": QColor(59, 130, 246, 136),
        "key_top_hi": QColor(255, 255, 255, 255),
        "key_bot_sh": QColor(56, 78, 138, 20),
        "key_drop_sh": QColor(36, 58, 122, 30),
        "key_drop_sh_hover": QColor(36, 58, 122, 46),
        # 底部单行微透白晶系统键
        "sys_top": QColor(255, 255, 255, 198),
        "sys_bot": QColor(248, 251, 255, 148),
        "sys_hover_top": QColor(255, 255, 255, 242),
        "sys_hover_bot": QColor(251, 253, 255, 204),
        # 兼容旧引用
        "card_glass": QColor(255, 255, 255, 198),
        "card_glass_hover": QColor(255, 255, 255, 236),
        "card_glass_press": QColor(238, 243, 252, 230),
        "card_frost": QColor(255, 255, 255, 200),
        "card_frost_hover": QColor(255, 255, 255, 238),
        "card_frost_press": QColor(238, 243, 252, 232),
        "card_border_glass": QColor(255, 255, 255, 235),
        "card_border_frost": QColor(255, 255, 255, 232),
        "card_border_hover": QColor(37, 99, 235, 96),
        "card_shadow": QColor(68, 86, 152, 22),
        "card_shadow_hover": QColor(68, 86, 152, 36),
        "border_outer_glass": QColor(255, 255, 255, 238),
        "border_outer_frost": QColor(255, 255, 255, 240),
        "top_hi": QColor(255, 255, 255, 255),
        "div_q": QColor(15, 23, 42, 20),
        "div_css": "rgba(15, 23, 42, 0.085)",
        "kbd_bg": QColor(15, 23, 42, 16),
        "kbd_border": QColor(255, 255, 255, 190),
        "kbd_tx": "#1e293b",
        "badge_alpha": 30,
        "head_btn_bg": QColor(255, 255, 255, 196),
        "head_btn_hover": QColor(255, 255, 255, 244),
        "head_btn_border": QColor(255, 255, 255, 235),
        # 子窗口浅色同步令牌（对齐 R330 蓝雾冰晶）
        "window_css": "#edf2fb",
        "surface_css": "#ffffff",
        "surface_hover_css": "#f6f9ff",
        "group_bg_css": "#ffffff",
        "group_border_css": "rgba(58, 80, 138, 0.13)",
        "choice_bg_css": "#eef3fc",
        "choice_hover_css": "#e2ebfa",
        "choice_checked_css": "rgba(37, 99, 235, 0.12)",
        "input_bg_css": "#ffffff",
        "input_border_css": "rgba(58, 80, 138, 0.20)",
        "scroll_handle": "rgba(15, 23, 42, 48)",
    },
    "dark": {
        "name": "dark",
        "is_dark": True,
        "tx": "#f4f6fa",
        "tx2": "#bdc7d7",
        "tx3": "#8c97ab",
        "accent": "#60a5fa",
        "accent_hover": "#93c5fd",
        "btn_primary": "#2563eb",
        "btn_primary_hover": "#3b82f6",
        "accent_soft_css": "rgba(59, 130, 246, 0.22)",
        "accent_soft_q": QColor(59, 130, 246, 56),
        # R329 暗色「深炭黑曜石 × 钛灰精工」：高浓度深炭黑基底（alpha=232 防白背景洗成灰蓝汤），
        # 仅在左上/右下边缘点缀极克制冷光，保证整窗深邃通透而不泛灰
        "glass_veil": QColor(18, 19, 23, 232),
        "frost_top": "#17181d",
        "frost_bot": "#111216",
        # 轻盈微凹暗槽（仅 19% 柔和下沉 + 6% 极细冷白边，既不压重黑块，也不发白泛蓝）
        "tray_bg": QColor(0, 0, 0, 48),
        "tray_border": QColor(255, 255, 255, 16),
        "tray_top_inset": QColor(0, 0, 0, 74),
        "tray_bot_hi": QColor(255, 255, 255, 14),
        # 纯中性钛灰微立体按键（0% 蓝紫偏色！与深炭黑底形成清晰材质对比，单层极细顶高光线，高级克制）
        "key_top": QColor(41, 43, 49, 246),
        "key_bot": QColor(33, 35, 41, 240),
        "key_hover_top": QColor(52, 55, 63, 252),
        "key_hover_bot": QColor(42, 45, 53, 248),
        "key_press_top": QColor(26, 28, 33, 246),
        "key_press_bot": QColor(32, 34, 40, 242),
        "key_border": QColor(255, 255, 255, 20),
        "key_border_outer": QColor(255, 255, 255, 19),
        "key_border_hover": QColor(96, 165, 250, 118),
        "key_top_hi": QColor(255, 255, 255, 28),
        "key_bot_sh": QColor(0, 0, 0, 72),
        "key_drop_sh": QColor(0, 0, 0, 72),
        "key_drop_sh_hover": QColor(0, 0, 0, 102),
        # 底部单行哑光中性石墨系统键（比主卡低半档，主次分明）
        "sys_top": QColor(32, 34, 40, 214),
        "sys_bot": QColor(27, 29, 34, 202),
        "sys_hover_top": QColor(44, 47, 55, 238),
        "sys_hover_bot": QColor(36, 39, 46, 230),
        # 兼容旧引用
        "card_glass": QColor(35, 39, 50, 232),
        "card_glass_hover": QColor(46, 51, 65, 245),
        "card_glass_press": QColor(28, 31, 40, 250),
        "card_frost": QColor(34, 38, 48, 255),
        "card_frost_hover": QColor(44, 49, 62, 255),
        "card_frost_press": QColor(28, 31, 40, 255),
        "card_border_glass": QColor(255, 255, 255, 22),
        "card_border_frost": QColor(255, 255, 255, 20),
        "card_border_hover": QColor(96, 165, 250, 96),
        "card_shadow": QColor(0, 0, 0, 76),
        "card_shadow_hover": QColor(0, 0, 0, 108),
        "border_outer_glass": QColor(255, 255, 255, 32),
        "border_outer_frost": QColor(255, 255, 255, 26),
        "top_hi": QColor(255, 255, 255, 46),
        "div_q": QColor(255, 255, 255, 20),
        "div_css": "rgba(255, 255, 255, 0.08)",
        "kbd_bg": QColor(255, 255, 255, 20),
        "kbd_border": QColor(255, 255, 255, 28),
        "kbd_tx": "#cbd5e1",
        "badge_alpha": 46,
        "head_btn_bg": QColor(35, 39, 50, 255),
        "head_btn_hover": QColor(48, 53, 67, 255),
        "head_btn_border": QColor(255, 255, 255, 24),
        # 子窗口中性深炭黑曜石 × 钛灰同步令牌（对齐 R329/R330 主面板，告别旧藏青偏色）
        "window_css": "#14151a",
        "surface_css": "#1c1e24",
        "surface_hover_css": "#252830",
        "group_bg_css": "#1b1d23",
        "group_border_css": "rgba(255, 255, 255, 0.08)",
        "choice_bg_css": "#23252c",
        "choice_hover_css": "#2d303a",
        "choice_checked_css": "rgba(59, 130, 246, 0.22)",
        "input_bg_css": "#111216",
        "input_border_css": "rgba(255, 255, 255, 0.13)",
        "scroll_handle": "rgba(255, 255, 255, 50)",
    },
}


# ---------- 宝石缎面微立体图标色阶 ----------
MEDALLION_PALETTES = {
    "emerald": ("#10b981", "#059669", QColor(5, 150, 105, 72)),
    "sky":     ("#0ea5e9", "#0284c7", QColor(2, 132, 199, 72)),
    "cobalt":  ("#3b82f6", "#2563eb", QColor(37, 99, 235, 68)),
    "indigo":  ("#6366f1", "#4f46e5", QColor(79, 70, 229, 64)),
    "plum":    ("#a855f7", "#7e22ce", QColor(126, 34, 206, 62)),
    "amber":   ("#f59e0b", "#d97706", QColor(217, 119, 6, 64)),
    "coral":   ("#f97316", "#ea580c", QColor(234, 88, 12, 62)),
    "rose":    ("#f43f5e", "#e11d48", QColor(225, 29, 72, 62)),
    "teal":    ("#14b8a6", "#0d9488", QColor(13, 148, 136, 64)),
    "slate":   ("#64748b", "#475569", QColor(71, 85, 105, 58)),
}


def tokens(theme="light"):
    return GLASS_THEMES["dark"] if theme == "dark" else GLASS_THEMES["light"]


# ---------- Win11 原生圆角阴影 + 可选 Acrylic 模糊 ----------
class _MARGINS(ctypes.Structure):
    _fields_ = [
        ("cxLeftWidth", ctypes.c_int),
        ("cxRightWidth", ctypes.c_int),
        ("cyTopHeight", ctypes.c_int),
        ("cyBottomHeight", ctypes.c_int),
    ]


def supports_win11_dwm():
    if sys.platform != "win32":
        return False
    try:
        if QGuiApplication.platformName() != "windows":
            return False
        ver = sys.getwindowsversion()
        return ver.major >= 10 and ver.build >= 22000
    except Exception:
        return False


def supports_win11_acrylic():
    if not supports_win11_dwm():
        return False
    try:
        return sys.getwindowsversion().build >= 22621
    except Exception:
        return False


def apply_win11_frame(win, dark=False, enable_acrylic=False):
    """Win11 原生硬件圆角与系统投影；默认 0 margins 实底以 100% 保留 ClearType 锐度，
    仅在用户主动开启 enable_acrylic 时启用系统级 Acrylic 透视模糊。"""
    if not supports_win11_dwm():
        return False
    if win.testAttribute(Qt.WA_TranslucentBackground):
        return False
    try:
        hwnd = int(win.winId())
        dwm = ctypes.windll.dwmapi
        dwm.DwmSetWindowAttribute.argtypes = [
            wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD
        ]
        dwm.DwmSetWindowAttribute.restype = ctypes.c_long
        dwm.DwmExtendFrameIntoClientArea.argtypes = [wintypes.HWND, ctypes.POINTER(_MARGINS)]
        dwm.DwmExtendFrameIntoClientArea.restype = ctypes.c_long

        dark_val = ctypes.c_int(1 if dark else 0)
        dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark_val), ctypes.sizeof(dark_val))
        round_val = ctypes.c_int(2)  # DWMWCP_ROUND: 原生平滑圆角 + 硬件阴影
        dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(round_val), ctypes.sizeof(round_val))

        if enable_acrylic and supports_win11_acrylic():
            backdrop_val = ctypes.c_int(3)  # DWMSBT_TRANSIENTWINDOW (Acrylic)
            hr = dwm.DwmSetWindowAttribute(hwnd, 38, ctypes.byref(backdrop_val), ctypes.sizeof(backdrop_val))
            margins = _MARGINS(-1, -1, -1, -1)
            dwm.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(margins))
            return hr == 0
        else:
            if supports_win11_acrylic():
                none_val = ctypes.c_int(1)  # DWMSBT_NONE
                dwm.DwmSetWindowAttribute(hwnd, 38, ctypes.byref(none_val), ctypes.sizeof(none_val))
            margins = _MARGINS(0, 0, 0, 0)
            dwm.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(margins))
            return False
    except Exception:
        return False


def apply_win11_acrylic(win, dark=False, enabled=True):
    return apply_win11_frame(win, dark=dark, enable_acrylic=enabled)


def lerp_color(c0, c1, t):
    """线性插值两个 QColor/十六进制色值（供 120ms 悬停平滑过渡使用）。"""
    t = 0.0 if t <= 0.0 else (1.0 if t >= 1.0 else float(t))
    a = QColor(c0) if not isinstance(c0, QColor) else c0
    b = QColor(c1) if not isinstance(c1, QColor) else c1
    return QColor(
        round(a.red() + (b.red() - a.red()) * t),
        round(a.green() + (b.green() - a.green()) * t),
        round(a.blue() + (b.blue() - a.blue()) * t),
        round(a.alpha() + (b.alpha() - a.alpha()) * t),
    )


def paint_focus_ring(painter, rect, radius, is_dark=False, dpr=1.0):
    """绘制清晰克制的键盘焦点外光环（仅键盘导航激活时出现，不影响鼠标纯洁度）。"""
    px = max(1, math.floor(dpr + 0.5)) / max(1.0, dpr)
    r = QRectF(rect)
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setBrush(Qt.NoBrush)
    halo = QColor(96, 165, 250, 74) if is_dark else QColor(37, 99, 235, 58)
    ring = QColor("#60a5fa") if is_dark else QColor("#2563eb")
    painter.setPen(QPen(halo, px * 3.2))
    painter.drawRoundedRect(r.adjusted(-px * 0.4, -px * 0.4, px * 0.4, px * 0.4), radius + 0.6, radius + 0.6)
    painter.setPen(QPen(ring, px * 1.6))
    painter.drawRoundedRect(r.adjusted(px * 0.4, px * 0.4, -px * 0.4, -px * 0.4), radius, radius)
    painter.restore()


# ---------- 物理像素对齐绘制原语 ----------
def paint_crisp_rect(painter, rect, radius, fill=None, border=None, top_hi=None, dpr=1.0):
    px = max(1, math.floor(dpr + 0.5)) / max(1.0, dpr)
    half = px / 2.0
    r = QRectF(rect).adjusted(half, half, -half, -half)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setBrush(QBrush(QColor(fill) if isinstance(fill, str) else fill) if fill is not None else Qt.NoBrush)
    painter.setPen(QPen(QColor(border) if isinstance(border, str) else border, px) if border is not None else Qt.NoPen)
    painter.drawRoundedRect(r, radius, radius)
    if top_hi is not None:
        painter.save()
        clip = QPainterPath()
        clip.addRoundedRect(r, radius, radius)
        painter.setClipPath(clip)
        painter.setPen(QPen(QColor(top_hi) if isinstance(top_hi, str) else top_hi, px * 1.15))
        inset = max(4.0, radius * 0.62)
        painter.drawLine(QPointF(r.left() + inset, r.top() + px * 0.5),
                         QPointF(r.right() - inset, r.top() + px * 0.5))
        painter.restore()


def paint_recessed_tray(painter, rect, radius, theme="light", dpr=1.0):
    """绘制盒中轻盈微凹托盘（浅色：淡蓝雾玻璃框；暗色：轻柔中性微凹槽，不沉重也不发白泛蓝）。"""
    t = tokens(theme)
    px = max(1, math.floor(dpr + 0.5)) / max(1.0, dpr)
    half = px / 2.0
    r = QRectF(rect).adjusted(half, half, -half, -half)
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    clip = QPainterPath()
    clip.addRoundedRect(r, radius, radius)
    painter.fillPath(clip, t["tray_bg"])
    painter.setClipPath(clip)
    top_h = 5.0
    top_grad = QLinearGradient(r.left(), r.top(), r.left(), r.top() + top_h)
    top_grad.setColorAt(0.0, t["tray_top_inset"])
    top_grad.setColorAt(1.0, QColor(0, 0, 0, 0))
    painter.fillRect(QRectF(r.left(), r.top(), r.width(), top_h), top_grad)
    inset = max(6.0, radius * 0.65)
    painter.setPen(QPen(t["tray_bot_hi"], px))
    painter.drawLine(QPointF(r.left() + inset, r.bottom() - px * 0.5),
                     QPointF(r.right() - inset, r.bottom() - px * 0.5))
    painter.restore()

    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setBrush(Qt.NoBrush)
    stroke_w = px * (1.1 if not t["is_dark"] else 1.0)
    painter.setPen(QPen(t["tray_border"], stroke_w))
    painter.drawRoundedRect(r, radius, radius)
    painter.restore()


def paint_sculpted_key(painter, rect, radius, top_col, bot_col, border_col,
                       top_hi=None, bot_sh=None, drop_sh=None, dpr=1.0,
                       pressed=False, crystal_light=False):
    """R329 极简精工按键（彻底去掉生硬双线白框）：
    - 浅色液态晶玻（crystal_light=True）：45° 半透纯白玻璃面 + 左上柔光反光 + 单层纯白亮边 + 柔和冷蓝投影
    - 暗色钛灰精工（crystal_light=False）：垂直微凸中性钛灰渐层 + 极细 1px 外描边 + 顶部克制高光线 + 柔和贴地影
    """
    px = max(1, math.floor(dpr + 0.5)) / max(1.0, dpr)
    half = px / 2.0
    r = QRectF(rect).adjusted(half, half, -half, -half)
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)

    if drop_sh is not None and not pressed:
        painter.setPen(Qt.NoPen)
        c_tight = QColor(drop_sh)
        c_soft = QColor(drop_sh.red(), drop_sh.green(), drop_sh.blue(), max(6, drop_sh.alpha() // 2))
        painter.setBrush(c_soft)
        painter.drawRoundedRect(r.translated(0, 2.6).adjusted(-0.5, 0, 0.5, 0.6), radius + 0.5, radius + 0.5)
        painter.setBrush(c_tight)
        painter.drawRoundedRect(r.translated(0, 1.0), radius, radius)

    if crystal_light:
        grad = QLinearGradient(r.topLeft(), r.bottomRight())
    else:
        grad = QLinearGradient(r.topLeft(), r.bottomLeft())
    grad.setColorAt(0.0, top_col)
    grad.setColorAt(1.0, bot_col)
    painter.setBrush(QBrush(grad))
    stroke_w = px * (1.2 if crystal_light else 1.0)
    painter.setPen(QPen(border_col, stroke_w) if border_col is not None else Qt.NoPen)
    painter.drawRoundedRect(r, radius, radius)

    clip = QPainterPath()
    clip.addRoundedRect(r, radius, radius)
    painter.setClipPath(clip)

    if crystal_light and not pressed:
        # 浅色玻璃卡片左上柔光镜面折射（不加额外灰双框，干净晶透）
        glint = QRadialGradient(r.left() + r.width() * 0.16, r.top() + r.height() * 0.12,
                                max(r.width(), r.height()) * 0.66)
        glint.setColorAt(0.0, QColor(255, 255, 255, 108))
        glint.setColorAt(0.55, QColor(255, 255, 255, 24))
        glint.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.fillRect(r, glint)

    inset = max(4.0, radius * 0.62)
    if top_hi is not None and not pressed:
        painter.setPen(QPen(top_hi, px * (1.1 if crystal_light else 1.0)))
        painter.drawLine(QPointF(r.left() + inset, r.top() + px * 0.6),
                         QPointF(r.right() - inset, r.top() + px * 0.6))
    if bot_sh is not None and not pressed:
        painter.setPen(QPen(bot_sh, px))
        painter.drawLine(QPointF(r.left() + inset, r.bottom() - px * 0.5),
                         QPointF(r.right() - inset, r.bottom() - px * 0.5))
    painter.restore()


def paint_medallion(painter, rect, radius, icon_name, palette_key, icon_size=15,
                    dpr=1.0, hovered=False, crystal_light=False):
    """绘制图标方章：
    - 浅色极光液态玻璃（crystal_light=True）：纯白晶透方圆芯片 + 鲜明宝石色矢量图标（还原 Demo 轻盈空气感）
    - 暗色烟熏曜石（crystal_light=False）：微立体宝石缎面背光方章 + 纯白图标
    """
    import icons as _ic
    top_hex, bot_hex, glow = MEDALLION_PALETTES.get(palette_key, MEDALLION_PALETTES["cobalt"])
    px = max(1, math.floor(dpr + 0.5)) / max(1.0, dpr)
    r = QRectF(rect)

    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)

    if crystal_light:
        # 浅色高对比纯白卡内：采用柔彩琉璃浅晕方圆芯片 + 鲜明宝石矢量图标，既通透精致又不与白卡融成一片
        accent_c = QColor(bot_hex)
        tint_top = QColor(accent_c.red(), accent_c.green(), accent_c.blue(), 34 if hovered else 24)
        tint_bot = QColor(accent_c.red(), accent_c.green(), accent_c.blue(), 18 if hovered else 12)
        chip = QLinearGradient(r.topLeft(), r.bottomRight())
        chip.setColorAt(0.0, tint_top)
        chip.setColorAt(1.0, tint_bot)
        painter.setBrush(QBrush(chip))
        painter.setPen(QPen(QColor(accent_c.red(), accent_c.green(), accent_c.blue(), 66 if hovered else 46), px))
        painter.drawRoundedRect(r, radius, radius)
        painter.restore()

        pm = _ic.lucide(icon_name, bot_hex, icon_size, dpr=dpr, sw=2.1)
    else:
        g_col = QColor(glow.red(), glow.green(), glow.blue(), min(115, glow.alpha() + (22 if hovered else 0)))
        painter.setPen(Qt.NoPen)
        painter.setBrush(g_col)
        painter.drawRoundedRect(r.translated(0, 2.0).adjusted(1.0, 0, -1.0, 0.5), radius, radius)

        grad = QLinearGradient(r.topLeft(), r.bottomRight())
        grad.setColorAt(0.0, QColor(top_hex))
        grad.setColorAt(1.0, QColor(bot_hex))
        painter.setBrush(QBrush(grad))
        painter.drawRoundedRect(r, radius, radius)

        clip = QPainterPath()
        clip.addRoundedRect(r, radius, radius)
        painter.setClipPath(clip)
        painter.setPen(QPen(QColor(255, 255, 255, 128), px * 1.1))
        painter.drawLine(QPointF(r.left() + 3.5, r.top() + px * 0.6),
                         QPointF(r.right() - 3.5, r.top() + px * 0.6))
        painter.setPen(QPen(QColor(0, 0, 0, 40), px))
        painter.drawLine(QPointF(r.left() + 3.5, r.bottom() - px * 0.5),
                         QPointF(r.right() - 3.5, r.bottom() - px * 0.5))
        painter.restore()

        pm = _ic.lucide(icon_name, "#ffffff", icon_size, dpr=dpr, sw=2.05)

    ix = round(r.center().x() - icon_size / 2.0)
    iy = round(r.center().y() - icon_size / 2.0)
    painter.drawPixmap(QPointF(ix, iy), pm)


def paint_optical_shell(painter, rect, radius, theme="light", live_acrylic=False,
                        dpr=1.0, clip_round=False):
    """绘制 R320 双材质机身：
    - 浅色「极光液态玻璃」：窗内多点粉彩极光光场 + 扩散玻璃膜 + 1.5px 纯白晶体边（100% 实底保 ClearType）
    - 暗色「烟熏曜石」：深邃曜石金属渐层 + 顶部 1px 高光折射线
    """
    t = tokens(theme)
    r = QRectF(rect)
    painter.setRenderHint(QPainter.Antialiasing, True)

    if live_acrylic:
        painter.save()
        painter.setCompositionMode(QPainter.CompositionMode_Source)
        painter.fillRect(r, t["glass_veil"])
        painter.restore()
        dim = max(r.width(), r.height())
        if not t["is_dark"]:
            # 浅色「蓝雾冰晶」微透光学玻璃：左上晴空冰蓝 + 右下雾长春花紫 + 底部冰青微光 + 顶部斜向玻璃反光
            # 同源蓝紫邻近色系，既点缀出高级微透玻璃渐变、绝不单调/发灰，又能让纯白瓷晶按键立体浮起
            wash = QLinearGradient(r.topLeft(), r.bottomRight())
            wash.setColorAt(0.0, QColor(220, 236, 255, 76))
            wash.setColorAt(0.52, QColor(232, 238, 254, 42))
            wash.setColorAt(1.0, QColor(218, 224, 252, 74))
            painter.fillRect(r, wash)

            g1 = QRadialGradient(r.left() + r.width() * 0.16, r.top() + r.height() * 0.16, dim * 0.56)
            g1.setColorAt(0.0, QColor(118, 188, 255, 108))
            g1.setColorAt(0.50, QColor(168, 214, 255, 40))
            g1.setColorAt(1.0, QColor(168, 214, 255, 0))
            painter.fillRect(r, g1)

            g2 = QRadialGradient(r.left() + r.width() * 0.84, r.top() + r.height() * 0.76, dim * 0.54)
            g2.setColorAt(0.0, QColor(154, 140, 255, 96))
            g2.setColorAt(0.50, QColor(194, 186, 255, 34))
            g2.setColorAt(1.0, QColor(194, 186, 255, 0))
            painter.fillRect(r, g2)

            g3 = QRadialGradient(r.left() + r.width() * 0.46, r.top() + r.height() * 0.94, dim * 0.42)
            g3.setColorAt(0.0, QColor(142, 212, 248, 62))
            g3.setColorAt(1.0, QColor(142, 212, 248, 0))
            painter.fillRect(r, g3)

            sheen = QLinearGradient(r.topLeft(), QPointF(r.left() + r.width() * 0.62, r.top() + r.height() * 0.52))
            sheen.setColorAt(0.0, QColor(255, 255, 255, 114))
            sheen.setColorAt(0.45, QColor(255, 255, 255, 26))
            sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
            painter.fillRect(r, sheen)
        else:
            # R329 暗色「深炭黑曜石」：保持主体 85% 为纯正深炭黑（绝不泛蓝灰汤），
            # 仅在左上角与右下边缘点缀极克制的深空蓝与暮紫微光，与中性钛灰按键形成高级对比
            d1 = QRadialGradient(r.left() + r.width() * 0.14, r.top() + r.height() * 0.12, dim * 0.42)
            d1.setColorAt(0.0, QColor(59, 130, 246, 36))
            d1.setColorAt(0.50, QColor(59, 130, 246, 10))
            d1.setColorAt(1.0, QColor(59, 130, 246, 0))
            painter.fillRect(r, d1)

            d2 = QRadialGradient(r.left() + r.width() * 0.88, r.top() + r.height() * 0.86, dim * 0.38)
            d2.setColorAt(0.0, QColor(124, 92, 246, 28))
            d2.setColorAt(0.50, QColor(124, 92, 246, 8))
            d2.setColorAt(1.0, QColor(124, 92, 246, 0))
            painter.fillRect(r, d2)

            sheen = QLinearGradient(r.topLeft(), QPointF(r.left(), r.top() + 72))
            sheen.setColorAt(0.0, QColor(255, 255, 255, 14))
            sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
            painter.fillRect(QRectF(r.left(), r.top(), r.width(), 72), sheen)

        px = max(1, math.floor(dpr + 0.5)) / max(1.0, dpr)
        if clip_round:
            paint_crisp_rect(painter, r, radius, fill=None,
                             border=t["border_outer_glass"], top_hi=t["top_hi"], dpr=dpr)
        else:
            painter.save()
            painter.setRenderHint(QPainter.Antialiasing, True)
            painter.setBrush(Qt.NoBrush)
            rim_col = QColor(255, 255, 255, 26) if t["is_dark"] else QColor(255, 255, 255, 236)
            painter.setPen(QPen(rim_col, px * (1.0 if t["is_dark"] else 1.35)))
            painter.drawRoundedRect(r.adjusted(px * 0.7, px * 0.7, -px * 0.7, -px * 0.7), 8, 8)
            painter.restore()
        return

    painter.save()
    if clip_round:
        clip = QPainterPath()
        clip.addRoundedRect(r, radius, radius)
        painter.setClipPath(clip)

    if not t["is_dark"]:
        prism = _iridescent_prism_backdrop(int(r.width()), int(r.height()))
        if not prism.isNull():
            painter.drawPixmap(r.toRect(), prism)
        else:
            base = QLinearGradient(r.topLeft(), r.bottomRight())
            base.setColorAt(0.0, QColor(t["frost_top"]))
            base.setColorAt(1.0, QColor(t["frost_bot"]))
            painter.fillRect(r, base)
    else:
        base = QLinearGradient(r.topLeft(), r.bottomLeft())
        base.setColorAt(0.0, QColor(t["frost_top"]))
        base.setColorAt(1.0, QColor(t["frost_bot"]))
        painter.fillRect(r, base)
        dim = max(r.width(), r.height())
        glow1 = QRadialGradient(r.left() + r.width() * 0.14, r.top() + r.height() * 0.12, dim * 0.42)
        glow1.setColorAt(0.0, QColor(59, 130, 246, 34))
        glow1.setColorAt(0.50, QColor(59, 130, 246, 10))
        glow1.setColorAt(1.0, QColor(59, 130, 246, 0))
        painter.fillRect(r, glow1)
        glow2 = QRadialGradient(r.left() + r.width() * 0.88, r.top() + r.height() * 0.86, dim * 0.38)
        glow2.setColorAt(0.0, QColor(124, 92, 246, 26))
        glow2.setColorAt(0.50, QColor(124, 92, 246, 8))
        glow2.setColorAt(1.0, QColor(124, 92, 246, 0))
        painter.fillRect(r, glow2)
    painter.restore()

    px = max(1, math.floor(dpr + 0.5)) / max(1.0, dpr)
    if clip_round:
        paint_crisp_rect(painter, r, radius, fill=None,
                         border=t["border_outer_frost"], top_hi=t["top_hi"], dpr=dpr)
    else:
        # Win11 DWMWCP_ROUND 外框内嵌 1.5px 纯白晶体描边（浅色）或顶部 1px 高光（暗色）
        if not t["is_dark"]:
            painter.save()
            painter.setRenderHint(QPainter.Antialiasing, True)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(255, 255, 255, 225), px * 1.4))
            painter.drawRoundedRect(r.adjusted(px * 0.7, px * 0.7, -px * 0.7, -px * 0.7), 8, 8)
            painter.restore()
        else:
            painter.setPen(QPen(t["top_hi"], px))
            painter.drawLine(QPointF(r.left() + 12, r.top() + px * 0.5),
                             QPointF(r.right() - 12, r.top() + px * 0.5))


def tooltip_qss(theme="light"):
    """R336 全局高对比 QToolTip 样式（免疫 Windows 系统深色模式覆盖浅色窗导致黑底黑字）。"""
    t = tokens("light" if theme == "light" else "dark")
    is_dark = t["is_dark"]
    bg = "#1c1e24" if is_dark else "#ffffff"
    fg = "#f4f6fa" if is_dark else "#0b0f19"
    bd = "rgba(255,255,255,34)" if is_dark else "rgba(58,80,138,56)"
    return (
        f"QToolTip {{ background-color:{bg}; color:{fg}; border:1px solid {bd};"
        f" border-radius:2px; padding:6px 10px;"
        f" font-family:'Segoe UI','Microsoft YaHei UI'; font-size:12px; }}"
    )


def apply_app_tooltip_theme(theme="light"):
    """同时同步 QApplication 样式表与 QToolTip 调色板，覆盖全部原生与无边框窗口。"""
    from PySide6.QtGui import QPalette
    from PySide6.QtWidgets import QApplication, QToolTip
    t = tokens("light" if theme == "light" else "dark")
    is_dark = t["is_dark"]
    bg = QColor("#1c1e24" if is_dark else "#ffffff")
    fg = QColor("#f4f6fa" if is_dark else "#0b0f19")
    pal = QToolTip.palette()
    pal.setColor(QPalette.ToolTipBase, bg)
    pal.setColor(QPalette.ToolTipText, fg)
    pal.setColor(QPalette.Window, bg)
    pal.setColor(QPalette.WindowText, fg)
    QToolTip.setPalette(pal)
    QToolTip.setFont(crisp_font(12, QFont.Normal))
    app = QApplication.instance()
    if app is not None:
        app.setStyleSheet(tooltip_qss(t["name"]))
