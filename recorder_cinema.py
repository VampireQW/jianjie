# -*- coding: utf-8 -*-
"""简截 JianJie — 录屏 2.0 电影感引擎（Screen Studio 风格平替：自动跟随放大 + 渐变圆角壳 + 快捷键键帽）。

纯 Pillow + NumPy + Win32 + 现有 Media Foundation H.264（recorder_mf），零 cv2/FFmpeg 额外依赖。
"""
import ctypes
from ctypes import wintypes
import math
import os
import threading
import time
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from recorder_mf import MfFrameReader, MfH264Writer

# 常用按键虚拟键码映射（只记录有演示价值的组合键与核心控制键，避免隐私密码逐字泄露）
_SPECIAL_VK = {
    0x0D: "Enter",
    0x1B: "Esc",
    0x09: "Tab",
    0x20: "Space",
    0x08: "Backspace",
    0x2E: "Del",
    0x25: "←",
    0x26: "↑",
    0x27: "→",
    0x28: "↓",
    **{0x70 + i: f"F{i + 1}" for i in range(12)},
}

_ALPHA_NUM_VK = {
    **{ord(c): c for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"},
    **{ord(c): c for c in "0123456789"},
}


class _POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class CinemaEventTracker:
    """录屏期间后台轻量采样器：记录鼠标点击归一化坐标与组合快捷键事件（无全局钩子卡顿风险）。"""

    def __init__(self, get_region_phys: Callable[[], Tuple[int, int, int, int]]):
        self._get_region = get_region_phys
        self._stop = threading.Event()
        self._paused = False
        self._pause_total = 0.0
        self._pause_start = 0.0
        self._t0 = 0.0
        self._thread: Optional[threading.Thread] = None
        self.clicks: List[dict] = []
        self.keys: List[dict] = []
        self.cursor: List[Tuple[float, float, float]] = []
        self._lock = threading.Lock()

    def start(self):
        self._t0 = time.perf_counter()
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="jj-cinema-track", daemon=True)
        self._thread.start()

    def set_paused(self, paused: bool):
        now = time.perf_counter()
        if paused and not self._paused:
            self._paused = True
            self._pause_start = now
        elif not paused and self._paused:
            self._paused = False
            self._pause_total += max(0.0, now - self._pause_start)

    def _elapsed(self) -> float:
        now = time.perf_counter()
        extra = (now - self._pause_start) if self._paused else 0.0
        return max(0.0, now - self._t0 - self._pause_total - extra)

    def stop(self) -> dict:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        with self._lock:
            return {"clicks": list(self.clicks), "keys": list(self.keys), "cursor": list(self.cursor)}

    def _loop(self):
        user32 = ctypes.windll.user32
        get_key = user32.GetAsyncKeyState
        get_cur = user32.GetCursorPos
        pt = _POINT()
        # 先清空各键历史按压位（LSB），避免录制前按过的键在首轮误报
        for vk in list(_SPECIAL_VK) + list(_ALPHA_NUM_VK):
            get_key(vk)
        prev_l = bool(get_key(0x01) & 0x8000)
        prev_r = bool(get_key(0x02) & 0x8000)
        prev_vks: Dict[int, bool] = {}
        last_key_at = -10.0
        last_key_label = ""
        last_cur_at = -1.0

        while not self._stop.is_set():
            if self._paused:
                time.sleep(0.03)
                continue
            t = self._elapsed()
            # 1. 鼠标左右键按下边沿检测 + 轻量光标轨迹采样（25Hz，用于放大态平滑防出框）
            l_down = bool(get_key(0x01) & 0x8000)
            r_down = bool(get_key(0x02) & 0x8000)
            clicked_l = l_down and not prev_l
            clicked_r = r_down and not prev_r
            if clicked_l or clicked_r or (t - last_cur_at >= 0.04):
                if get_cur(ctypes.byref(pt)):
                    rx, ry, rw, rh = self._get_region()
                    if rw > 0 and rh > 0 and rx <= pt.x <= rx + rw and ry <= pt.y <= ry + rh:
                        nx = round(min(1.0, max(0.0, (pt.x - rx) / float(rw))), 4)
                        ny = round(min(1.0, max(0.0, (pt.y - ry) / float(rh))), 4)
                        if t - last_cur_at >= 0.04:
                            with self._lock:
                                self.cursor.append((round(t, 3), nx, ny))
                            last_cur_at = t
                        if clicked_l or clicked_r:
                            with self._lock:
                                self.clicks.append({
                                    "t": round(t, 3),
                                    "nx": nx,
                                    "ny": ny,
                                    "btn": "left" if clicked_l else "right",
                                })
            prev_l, prev_r = l_down, r_down

            # 2. 快捷键组合检测（支持 &0x0001 捕获极短点按，同时记录含修饰键组合或核心功能键）
            ctrl = bool(get_key(0x11) & 0x8000)
            alt = bool(get_key(0x12) & 0x8000)
            shift = bool(get_key(0x10) & 0x8000)
            win = bool((get_key(0x5B) & 0x8000) or (get_key(0x5C) & 0x8000))
            has_mod = ctrl or alt or win

            fired = None
            if not has_mod:
                for vk in _ALPHA_NUM_VK:
                    get_key(vk)  # 清空普通打字的 LSB，防按下修饰键时把此前普通字母误报为快捷键
                    prev_vks[vk] = False
            check_pool = list(_SPECIAL_VK.items()) + (list(_ALPHA_NUM_VK.items()) if has_mod else [])
            for vk, name in check_pool:
                st = get_key(vk)
                down = bool(st & 0x8000)
                tapped = bool(st & 0x0001)
                if (down or tapped) and not prev_vks.get(vk, False):
                    parts = []
                    if ctrl:
                        parts.append("Ctrl")
                    if alt:
                        parts.append("Alt")
                    if shift and (has_mod or vk in _SPECIAL_VK):
                        parts.append("Shift")
                    if win:
                        parts.append("Win")
                    parts.append(name)
                    fired = " + ".join(parts)
                prev_vks[vk] = down

            if fired and (fired != last_key_label or t - last_key_at > 0.35):
                with self._lock:
                    self.keys.append({"t": round(t, 3), "label": fired})
                last_key_at = t
                last_key_label = fired

            time.sleep(0.01)


def _ease_out_cubic(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return 1.0 - (1.0 - x) ** 3


def _ease_in_out_cubic(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return 4 * x * x * x if x < 0.5 else 1 - ((-2 * x + 2) ** 3) / 2


def plan_zoom_segments(clicks: List[dict], duration: float, zoom_scale: float = 1.55) -> List[dict]:
    """将离散鼠标点击合并为丝滑的镜头缩放段落（避免连续点击反复抽搐缩放）。"""
    if not clicks:
        return []
    segs = []
    for c in sorted(clicks, key=lambda x: x["t"]):
        t = float(c["t"])
        nx, ny = float(c["nx"]), float(c["ny"])
        if segs and t - segs[-1]["end"] <= 1.2:
            # 延续当前缩放段并平滑移向新焦点
            segs[-1]["end"] = min(duration, t + 1.65)
            segs[-1]["targets"].append((t, nx, ny))
        else:
            segs.append({
                "start": max(0.0, t - 0.12),
                "end": min(duration, t + 1.75),
                "zoom": zoom_scale,
                "targets": [(t, nx, ny)],
            })
    return segs


def eval_camera_state(t: float, segs: List[dict]) -> Tuple[float, float, float]:
    """计算 t 秒时的 (scale, focus_nx, focus_ny)。"""
    in_dur = 0.42
    out_dur = 0.52
    for seg in segs:
        s0, s1 = seg["start"], seg["end"]
        if s0 <= t <= s1 + out_dur:
            # 缩放强度
            if t < s0 + in_dur:
                k = _ease_out_cubic((t - s0) / in_dur)
            elif t <= s1:
                k = 1.0
            else:
                k = 1.0 - _ease_in_out_cubic((t - s1) / out_dur)
            scale = 1.0 + (seg["zoom"] - 1.0) * k
            # 焦点位置（多点击段内丝滑过渡）
            targets = seg["targets"]
            fx, fy = targets[0][1], targets[0][2]
            for (ta, xa, ya), (tb, xb, yb) in zip(targets[:-1], targets[1:]):
                if t >= tb:
                    fx, fy = xb, yb
                elif t >= ta:
                    span = max(0.28, min(0.55, tb - ta))
                    if t >= tb - span:
                        q = _ease_in_out_cubic((t - (tb - span)) / span)
                        fx = xa + (xb - xa) * q
                        fy = ya + (yb - ya) * q
                    else:
                        fx, fy = xa, ya
                    break
            return scale, fx, fy
    return 1.0, 0.5, 0.5


def _build_gradient_backdrop(w: int, h: int) -> Tuple[Image.Image, Image.Image, Tuple[int, int, int, int]]:
    """预烘焙蓝雾极光电影感渐变背景 + 圆角窗口阴影与贴图蒙版。"""
    # 水平+斜向高级渐变（呼应简截 R339 蓝雾冰晶 × 靛紫光学色调）
    xs = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :]
    ys = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    mix1 = np.clip(0.55 * xs + 0.45 * ys, 0.0, 1.0)
    # #c7ddff -> #d6d0ff -> #b8d8f8
    r = (198 * (1 - mix1) + 178 * mix1 + 26 * np.sin(xs * math.pi) * (1 - ys)).clip(0, 255)
    g = (218 * (1 - mix1) + 206 * mix1 + 18 * np.sin(ys * math.pi)).clip(0, 255)
    b = (252 * (1 - mix1) + 248 * mix1).clip(0, 255)
    bg = Image.fromarray(np.stack([r, g, b], axis=2).astype(np.uint8), mode="RGB").convert("RGBA")

    pad_x = max(28, int(round(w * 0.055)))
    pad_y = max(24, int(round(h * 0.055)))
    inner_w = max(64, (w - pad_x * 2) & ~1)
    inner_h = max(64, (h - pad_y * 2) & ~1)
    ox = (w - inner_w) // 2
    oy = (h - inner_h) // 2
    radius = max(14, min(26, int(min(inner_w, inner_h) * 0.028)))

    # 预烘焙柔影
    shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle((ox, oy + 12, ox + inner_w, oy + inner_h + 12), radius=radius + 2, fill=(18, 32, 72, 92))
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=18))
    bg = Image.alpha_composite(bg, shadow)

    # 内框圆角蒙版
    mask = Image.new("L", (inner_w, inner_h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, inner_w - 1, inner_h - 1), radius=radius, fill=255)
    return bg, mask, (ox, oy, inner_w, inner_h)


class _SpringCamera:
    """临界阻尼二阶弹簧相机（零过冲、速度连续）：Screen Studio 同款丝滑跟手推镜与切焦点。"""

    def __init__(self, clicks: List[dict], cursor: List[Tuple[float, float, float]], zoom_scale: float = 1.52):
        self.clicks = sorted(clicks or [], key=lambda x: float(x["t"]))
        self.cursor = sorted(cursor or [], key=lambda x: float(x[0]))
        self.zoom_scale = float(zoom_scale)
        # 状态变量：(位置, 速度)
        self.scale = 1.0
        self.v_scale = 0.0
        self.fx = 0.5
        self.v_fx = 0.0
        self.fy = 0.5
        self.v_fy = 0.0
        self._last_t: Optional[float] = None
        self._cur_idx = 0

    def _cursor_at(self, t: float) -> Optional[Tuple[float, float]]:
        if not self.cursor:
            return None
        while self._cur_idx + 1 < len(self.cursor) and self.cursor[self._cur_idx + 1][0] <= t:
            self._cur_idx += 1
        c = self.cursor[self._cur_idx]
        if abs(t - c[0]) <= 0.35:
            return c[1], c[2]
        return None

    def _desired(self, t: float) -> Tuple[float, float, float]:
        """根据点击时间轴（含 0.22s 点击前预判 + 连点无缝接力）计算当前期望 (scale, fx, fy)。"""
        if not self.clicks:
            return 1.0, 0.5, 0.5
        lead_in = 0.22      # 点击前 0.22s 开始推镜与移焦，让镜头在点击落下的瞬间精准到位不滞后
        hold_after = 1.55   # 点击后停留时长，期间有新点击无缝接力不退出放大
        bridge_gap = 2.05   # 两次点击间隔 ≤ 2.05s 保持放大态平滑切焦点

        # 找到当前时刻已激活的最近一次点击，以及即将到来的下一次点击
        active_click = None
        next_click = None
        for c in self.clicks:
            ct = float(c["t"])
            if ct - lead_in <= t:
                active_click = c
            else:
                next_click = c
                break

        if active_click is None:
            return 1.0, 0.5, 0.5

        t_act = float(active_click["t"])
        stay_until = t_act + hold_after
        if next_click is not None and float(next_click["t"]) - t_act <= bridge_gap:
            stay_until = max(stay_until, float(next_click["t"]) + 0.1)

        if t <= stay_until:
            tx, ty = float(active_click["nx"]), float(active_click["ny"])
            # 若距下一次点击已不足 0.22s，提前切目标让焦点顺滑起跑
            if next_click is not None and float(next_click["t"]) - t <= lead_in:
                tx, ty = float(next_click["nx"]), float(next_click["ny"])
            else:
                # 停留期间若鼠标移向视野边缘，轻度柔和跟随避免光标跑出放大框
                cur_pos = self._cursor_at(t)
                if cur_pos is not None and (t - t_act) >= 0.30:
                    cx, cy = cur_pos
                    dx, dy = cx - tx, cy - ty
                    if abs(dx) > 0.14 or abs(dy) > 0.14:
                        tx = tx + dx * 0.65
                        ty = ty + dy * 0.65
            # 预夹紧到合法视口中心区间，避免弹簧把无效势能顶在画布边缘造成回弹卡顿
            half = 0.5 / self.zoom_scale
            tx = max(half, min(1.0 - half, tx))
            ty = max(half, min(1.0 - half, ty))
            return self.zoom_scale, tx, ty

        return 1.0, 0.5, 0.5

    @staticmethod
    def _step_spring(x: float, v: float, target: float, omega: float, dt: float) -> Tuple[float, float]:
        # 解析临界阻尼弹簧步进（无条件稳定，任意 dt 均无数值震荡或过冲）
        exp = math.exp(-omega * dt)
        diff = x - target
        new_x = target + (diff + (v + omega * diff) * dt) * exp
        new_v = (v - omega * (v + omega * diff) * dt) * exp
        return new_x, new_v

    def step(self, t: float) -> Tuple[float, float, float]:
        if self._last_t is None:
            dt = 1.0 / 30.0
        else:
            dt = max(0.001, min(0.08, t - self._last_t))
        self._last_t = t

        tgt_s, tgt_x, tgt_y = self._desired(t)
        # 放大/切换焦点用偏敏捷阻尼（omega=9.2/10.5），退出还原用更舒缓阻尼（omega=5.8）
        omega_s = 8.4 if tgt_s > self.scale else 5.8
        omega_p = 10.5 if tgt_s > 1.05 else 6.5

        self.scale, self.v_scale = self._step_spring(self.scale, self.v_scale, tgt_s, omega_s, dt)
        self.fx, self.v_fx = self._step_spring(self.fx, self.v_fx, tgt_x, omega_p, dt)
        self.fy, self.v_fy = self._step_spring(self.fy, self.v_fy, tgt_y, omega_p, dt)

        s = max(1.0, min(self.zoom_scale + 0.05, self.scale))
        half = 0.5 / s
        fx = max(half, min(1.0 - half, self.fx))
        fy = max(half, min(1.0 - half, self.fy))
        return s, fx, fy


def _render_keycap_dock(label: str, height_ref: int) -> Image.Image:
    """4× 超采样（SS=4）预渲染 R339 曜石磨砂玻璃快捷键胶囊：矢量级丝滑圆角、细腻玻璃描边与立体键帽。"""
    SS = 4
    fs = max(15, min(23, int(round(height_ref * 0.023))))
    fs_plus = max(12, int(round(fs * 0.76)))
    fs_hi = fs * SS
    fs_plus_hi = fs_plus * SS
    try:
        fnt = ImageFont.truetype("C:/Windows/Fonts/seguisb.ttf", fs_hi)
        fnt_plus = ImageFont.truetype("C:/Windows/Fonts/seguisb.ttf", fs_plus_hi)
    except Exception:
        try:
            fnt = ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", fs_hi)
            fnt_plus = fnt
        except Exception:
            fnt = fnt_plus = ImageFont.load_default()

    parts = [p.strip() for p in label.split("+") if p.strip()]
    if not parts:
        return Image.new("RGBA", (2, 2), (0, 0, 0, 0))

    fnt_sym = fnt
    if any(ch in label for ch in "←↑→↓"):
        try:
            fnt_sym = ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", fs_hi)
        except Exception:
            fnt_sym = fnt

    dummy = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    cap_px = max(11, int(round(fs * 0.62))) * SS
    cap_h = max(30, int(round(fs * 1.66))) * SS
    plus_w = max(16, int(round(fs * 0.88))) * SS

    caps = []
    inner_w = 0
    for idx, p in enumerate(parts):
        use_f = fnt_sym if any(ch in p for ch in "←↑→↓") else fnt
        bb = dummy.textbbox((0, 0), p, font=use_f)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        kw = max(cap_h, tw + cap_px * 2)
        caps.append((p, use_f, kw, tw, th, bb[0], bb[1]))
        inner_w += kw
        if idx > 0:
            inner_w += plus_w

    dock_px = max(10, int(round(fs * 0.52))) * SS
    dock_py = max(7, int(round(fs * 0.34))) * SS
    dock_w = inner_w + dock_px * 2
    dock_h = cap_h + dock_py * 2
    dock_r = min(15 * SS, dock_h // 2)
    cap_r = max(7, int(round((cap_h / SS) * 0.25))) * SS

    margin = 20 * SS
    hi_w = dock_w + margin * 2
    hi_h = dock_h + margin * 2
    img = Image.new("RGBA", (hi_w, hi_h), (0, 0, 0, 0))

    # 1. 柔和环境投影（在超采样空间平滑模糊）
    sh = Image.new("RGBA", (hi_w, hi_h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh)
    sd.rounded_rectangle(
        (margin, margin + 5 * SS, margin + dock_w, margin + dock_h + 5 * SS),
        radius=dock_r,
        fill=(8, 12, 24, 118),
    )
    sh = sh.filter(ImageFilter.GaussianBlur(radius=9 * SS))
    img = Image.alpha_composite(img, sh)

    # 2. 外层曜石玻璃底座胶囊（4× 圆角 + 1px 折光玻璃边）
    d = ImageDraw.Draw(img)
    x0, y0 = margin, margin
    d.rounded_rectangle(
        (x0, y0, x0 + dock_w, y0 + dock_h),
        radius=dock_r,
        fill=(20, 22, 28, 226),
        outline=(255, 255, 255, 44),
        width=SS,
    )
    # 顶部柔光高光丝线
    d.line((x0 + dock_r, y0 + SS, x0 + dock_w - dock_r, y0 + SS), fill=(255, 255, 255, 48), width=SS)

    # 3. 逐个绘制 4× 抗锯齿立体微凸键帽（修饰键石墨灰 / 主键柔蓝高亮）
    cx = x0 + dock_px
    cy = y0 + dock_py
    n_caps = len(caps)
    for idx, (p, use_f, kw, tw, th, bx0, by0) in enumerate(caps):
        if idx > 0:
            pbb = dummy.textbbox((0, 0), "+", font=fnt_plus)
            pw, ph = pbb[2] - pbb[0], pbb[3] - pbb[1]
            px = cx + (plus_w - pw) // 2 - pbb[0]
            py = cy + (cap_h - ph) // 2 - pbb[1]
            d.text((px, py), "+", font=fnt_plus, fill=(148, 163, 184, 145))
            cx += plus_w

        is_primary = (idx == n_caps - 1)
        # 键帽底部实体厚度暗沿
        d.rounded_rectangle(
            (cx, cy + 2 * SS, cx + kw, cy + cap_h + SS),
            radius=cap_r,
            fill=(8, 10, 14, 210),
        )
        if is_primary:
            cap_fill = (37, 99, 235, 195)
            cap_outline = (147, 197, 253, 132)
            txt_fill = (255, 255, 255, 255)
        else:
            cap_fill = (44, 48, 60, 240)
            cap_outline = (255, 255, 255, 46)
            txt_fill = (226, 232, 240, 250)
        d.rounded_rectangle(
            (cx, cy, cx + kw, cy + cap_h - SS),
            radius=cap_r,
            fill=cap_fill,
            outline=cap_outline,
            width=SS,
        )
        tx = cx + (kw - tw) // 2 - bx0
        ty = cy + (cap_h - SS - th) // 2 - by0
        d.text((tx, ty), p, font=use_f, fill=txt_fill)
        cx += kw

    # 4× -> 1× Lanczos 抗锯齿下采样，消除全部圆角和边框锯齿
    return img.resize((max(2, hi_w // SS), max(2, hi_h // SS)), Image.Resampling.LANCZOS)


def _paste_keycap_overlay(
    canvas: Image.Image,
    label: str,
    alpha: float,
    slide_y: float,
    cache: Dict[str, Image.Image],
):
    """将预渲染的磨砂键帽胶囊按透明度和微上浮偏移贴到画面底部居中（极速局部合成）。"""
    if alpha <= 0.02 or not label:
        return
    w, h = canvas.size
    dock = cache.get(label)
    if dock is None:
        dock = _render_keycap_dock(label, h)
        cache[label] = dock
    dw, dh = dock.size
    if alpha < 0.99:
        r, g, b, a = dock.split()
        a = a.point(lambda v: int(v * alpha))
        dock_a = Image.merge("RGBA", (r, g, b, a))
    else:
        dock_a = dock
    px = (w - dw) // 2
    py = h - dh - max(18, int(h * 0.042)) + int(round(slide_y))
    canvas.paste(dock_a, (px, py), dock_a)


def render_cinema_mp4(
    src_mp4: str,
    dst_mp4: str,
    events: dict,
    fps: float = 30.0,
    zoom_scale: float = 1.52,
    show_keys: bool = True,
    progress: Optional[Callable[[int], None]] = None,
    total_frames: int = 0,
) -> bool:
    """将原始录屏 MP4 合成为带临界阻尼弹簧跟焦放大、渐变圆角外框与磨砂键帽的电影感 MP4。"""
    reader = MfFrameReader(src_mp4)
    try:
        src_w, src_h = reader.w, reader.h
        out_w, out_h = src_w & ~1, src_h & ~1
        if out_w < 64 or out_h < 64:
            return False

        clicks = (events or {}).get("clicks") or []
        keys = (events or {}).get("keys") or []
        cursor = (events or {}).get("cursor") or []
        cam = _SpringCamera(clicks, cursor, zoom_scale=zoom_scale)

        bg_base, inner_mask, (ox, oy, inner_w, inner_h) = _build_gradient_backdrop(out_w, out_h)
        bg_rgb = bg_base.convert("RGB")
        keycap_cache: Dict[str, Image.Image] = {}
        est_total = max(1, int(total_frames) if total_frames > 0 else int(round(max(1.0, fps * 4.0))))
        writer = MfH264Writer(dst_mp4, out_w, out_h, int(round(max(1.0, fps))))
        n = 0
        last_ts = -1
        try:
            for ts, bgra in reader.frames():
                t = float(ts) / 10_000_000.0 if ts >= 0 else n / max(1.0, fps)
                scale, fx, fy = cam.step(t)

                # BGRA -> RGB PIL
                rgb = bgra[:, :, [2, 1, 0]]
                frame_im = Image.fromarray(rgb, mode="RGB")

                # 亚像素浮点裁剪直出：杜绝整数坐标跳格抖动，60fps 推镜/切焦点如丝般顺滑
                if scale > 1.0015:
                    cw = max(32.0, src_w / scale)
                    ch = max(32.0, src_h / scale)
                    fx0 = max(0.0, min(src_w - cw, fx * src_w - cw * 0.5))
                    fy0 = max(0.0, min(src_h - ch, fy * src_h - ch * 0.5))
                    fitted = frame_im.resize(
                        (inner_w, inner_h),
                        Image.Resampling.BICUBIC,
                        box=(fx0, fy0, fx0 + cw, fy0 + ch),
                    )
                else:
                    fitted = frame_im.resize((inner_w, inner_h), Image.Resampling.BICUBIC)

                canvas_rgb = bg_rgb.copy()
                canvas_rgb.paste(fitted, (ox, oy), inner_mask)

                # 渲染最近 1.65s 内的活跃快捷键磨砂键帽（带优雅上浮淡入）
                if show_keys and keys:
                    for k in reversed(keys):
                        dt = t - float(k["t"])
                        if -0.08 <= dt <= 1.65:
                            dt_c = max(0.0, dt)
                            fade_in = _ease_out_cubic(min(1.0, dt_c / 0.14)) if dt_c > 0.0 else 0.75
                            fade_out = 1.0 - _ease_in_out_cubic(max(0.0, (dt_c - 1.32) / 0.33)) if dt_c > 1.32 else 1.0
                            slide_y = (1.0 - fade_in) * 10.0
                            _paste_keycap_overlay(canvas_rgb, k["label"], min(fade_in, fade_out), slide_y, keycap_cache)
                            break

                out_rgb = np.asarray(canvas_rgb, dtype=np.uint8)
                out_bgra = np.empty((out_h, out_w, 4), dtype=np.uint8)
                out_bgra[:, :, 0] = out_rgb[:, :, 2]
                out_bgra[:, :, 1] = out_rgb[:, :, 1]
                out_bgra[:, :, 2] = out_rgb[:, :, 0]
                out_bgra[:, :, 3] = 255
                out_ts = int(ts) if ts >= 0 else int(n * 10_000_000 // max(1, int(round(fps))))
                if out_ts <= last_ts:
                    out_ts = last_ts + 1
                writer.write_bgra(out_bgra, timestamp=out_ts)
                last_ts = out_ts
                n += 1
                if progress and n % 10 == 0:
                    progress(min(98, max(1, int(n * 98 / max(n + 1, est_total)))))
        finally:
            writer.close()
        if progress:
            progress(100)
        return n > 0 and os.path.isfile(dst_mp4) and os.path.getsize(dst_mp4) > 0
    finally:
        reader.close()
