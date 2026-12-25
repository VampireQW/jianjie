# -*- coding: utf-8 -*-
"""简截 JianJie for Windows — 长截图：浮动工具条 + 手动滚动拼接 + 编辑器 + numpy 列压缩 NCC 像素级无缝拼接。

R107：模板匹配由 cv2 换成纯 numpy 实现——轻量包（截图+长截图）因此可整体裁掉 cv2（41.5MB）。
匹配仅垂直滑动（search/tpl 同宽切片），水平方向列均值压缩不损失垂直定位精度，
实测与 cv2.TM_CCOEFF_NORMED 定位坐标全场景一致，且耗时更低（列压缩少 16 倍乘加）。

R117/R119：双栏长截图——选区分左右两栏各跑一套独立拼接状态机（左栏滚时只有左半帧变，
滚动归属天然按帧内容区分，不猜光标）；合成时两栏顶对齐，短栏底部自动延续背景，可手动取色。
R119 收编进长截图本体：拼接条上切换钮即时切单/双栏（保留已拼内容），独立入口全撤。
R307：可选横向单区域拼接，连续视图的完整重叠验证防重复网格误匹配。"""
from collections import Counter

import numpy as np
from PySide6.QtCore import QEvent, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import (QColor, QCursor, QGuiApplication, QIcon, QImage, QPainter,
                           QPainterPath, QPixmap, QPen)
from PySide6.QtWidgets import (QAbstractSpinBox, QColorDialog, QDialogButtonBox, QFrame, QHBoxLayout,
                               QLabel, QPushButton, QWidget)

import common as C
import icons
from common import pictures_dir, timestamp
from longshot_fill import ColumnFill, FillStyle, compose_columns, fill_padding, infer_background
from longshot_fill_ui import FillButton, FillColorPopup
from longshot_link import WheelLink, physical_geometry


_MIN_COLUMN_FRACTION = 0.1
_VERTICAL_INTERVAL_MS = 240


def _flush_compositor():
    """Wait two DWM VSync frames on live Windows so ShotOverlay hide & WDA exclusion settle before Frame 0."""
    if QGuiApplication.platformName() != "windows":
        return
    try:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        if app is not None:
            app.processEvents()
        import ctypes
        dwmapi = getattr(ctypes.windll, "dwmapi", None)
        if dwmapi is not None:
            dwmapi.DwmFlush()
            if app is not None:
                app.processEvents()
            dwmapi.DwmFlush()
    except Exception:
        pass


def grab_array(scr=None, region=None):
    """目标屏抓帧 → numpy RGB 数组（物理分辨率）。region 为逻辑 QRect 时裁剪到该范围。"""
    scr = scr or QGuiApplication.primaryScreen()
    if region is not None and region.width() > 4 and region.height() > 4:
        d = scr.devicePixelRatio() or 1.0
        bounds = QRect(0,0,scr.geometry().width(),scr.geometry().height())
        region = region.intersected(bounds)
        if region.isEmpty():
            return np.empty((0,0,3),dtype=np.uint8)
        x0, y0 = int(region.x() * d), int(region.y() * d)
        x1, y1 = int((region.x() + region.width()) * d), int((region.y() + region.height()) * d)
        # Capture the selected region instead of reading back the whole screen.
        # Align the request to four logical pixels, then crop in physical pixels;
        # this retains the existing exact origin at 125/150/175% scaling.
        rx,ry = region.x()//4*4,region.y()//4*4
        ex = min(bounds.width(),(region.x()+region.width()+3)//4*4)
        ey = min(bounds.height(),(region.y()+region.height()+3)//4*4)
        pm = scr.grabWindow(0,rx,ry,ex-rx,ey-ry)
        crop = QRect(x0-round(rx*d),y0-round(ry*d),x1-x0,y1-y0).intersected(pm.rect())
        if crop.isEmpty():
            return np.empty((0, 0, 3), dtype=np.uint8)
        # 物理像素先裁剪，避免整屏 RGB 转换、整屏数组及第二次选区复制。
        pm = pm.copy(crop)
    else:
        pm = scr.grabWindow(0)
    if pm.isNull():
        return np.empty((0, 0, 3), dtype=np.uint8)
    img = pm.toImage().convertToFormat(QImage.Format_RGB888)
    w, h = img.width(), img.height()
    bpl = img.bytesPerLine()
    ptr = img.constBits()
    buf = np.frombuffer(ptr, dtype=np.uint8)
    arr = buf.reshape(h, bpl)[:, :w * 3].reshape(h, w, 3).copy()
    return arr


def _static_rows(a, b, from_top=True, tol=2.0):
    """两帧间完全相同的顶部/底部行数（粘性标题栏/底栏高度）。"""
    if a is None or b is None or a.shape != b.shape:
        return 0
    h = a.shape[0]
    n = 0
    rows = range(h) if from_top else range(a.shape[0] - 1, a.shape[0] - 1 - h, -1)
    for r in rows:
        if float(np.mean(np.abs(a[r].astype(np.int16) - b[r].astype(np.int16)))) < tol:
            n += 1
        else:
            break
    return n


def _gray_f(arr):
    """RGB uint8 → 灰度 float32（BT.601 权重，与 cv2.COLOR_RGB2GRAY 同式）。"""
    return (arr[..., 0].astype(np.float32) * 0.299
            + arr[..., 1].astype(np.float32) * 0.587
            + arr[..., 2].astype(np.float32) * 0.114)


def _col_compress(g, k):
    """(h,w) 灰度 → (h, w//k) 列均值：水平不滑动故可压缩（垂直定位精度无损），乘加量缩 k 倍。"""
    h, w = g.shape
    w2 = w // k * k
    return g[:, :w2].reshape(h, w2 // k, k).mean(axis=2)


def _ncc_locate(search, tpl):
    """numpy 版 matchTemplate(TM_CCOEFF_NORMED)+minMaxLoc（仅垂直滑动）：返回 (score, y)。
    探针 probe_ncc 实测：六场景定位坐标与 cv2 完全一致，1920 宽压测 23ms（cv2 31ms）。"""
    k = max(4, tpl.shape[1] // 128)
    t = _col_compress(tpl, k)
    s = _col_compress(search, k)
    th, tw = t.shape
    sh = s.shape[0]
    if sh < th:
        return -1.0, 0
    t_c = t - t.mean()
    t_dn = float(np.sqrt((t_c * t_c).sum()))
    if t_dn < 1e-6:
        return -1.0, 0
    n = sh - th + 1
    cs = np.vstack([np.zeros((1, tw), np.float32), s.cumsum(axis=0, dtype=np.float64)])
    cq = np.vstack([np.zeros((1, tw), np.float32), (s * s).cumsum(axis=0, dtype=np.float64)])
    wsum = (cs[th:th + n] - cs[:n]).sum(axis=1)          # 窗口像素和（垂直 cumsum O(1)）
    wsq = (cq[th:th + n] - cq[:n]).sum(axis=1)
    npix = th * tw
    wden = np.sqrt(np.maximum(wsq - wsum * wsum / npix, 0.0))
    best_s, best_y = -2.0, 0
    for y in range(n):                                   # Σt_c=0 ⇒ NCC 分子退化为点积
        d = float(wden[y])
        if d < 1e-6:                                     # 纯色窗：NCC 未定义（cv2 记 0）——
            continue                                     # 不跳过则分母≈0 score 爆表错选（锁场景实锤）
        sc = float((t_c * s[y:y + th]).sum()) / (t_dn * d)
        if sc > best_s:
            best_s, best_y = sc, y
    return best_s, best_y


def stitch_pair(long_arr, frame, prev=None, strip_footer=False, band_ratio=0.3,
                min_score=0.55, foot_guard=0.12):
    """模板匹配定位长图尾部内容在新帧中的行位置（像素级，numpy 列压缩 NCC）。
    返回 (start, end, score, bot_h)：start>0 → 追加 frame[start:end]；start=0 → 无新内容（未滚动/到底）；
    start=-1 → 重叠不足（滚过快或画面不连续）。bot_h 为实测粘性底栏高度。
    strip_footer=True 表示长图底部还烙着首帧的粘性底栏（调用方会同步剔除），匹配起点按 bot_h 回退；
    底栏剔除后必须传 False，否则每条接缝都会重复 bot_h 行。
    尾部模板纯色（页面底部空白/懒加载占位）时自动上移取样带，匹配失败再减半重试。prev 为上一帧。"""
    fh, fw = frame.shape[:2]
    lh, lw = long_arr.shape[:2]
    if lw != fw or lh < 40 or fh < 60:
        return -1, -1, 0.0, 0
    if prev is not None and prev.shape == frame.shape:
        diff = np.abs(prev.astype(np.int16) - frame.astype(np.int16))
        if float(diff.mean()) < 0.5:
            return 0, 0, 1.0, 0                    # 画面完全未变：未滚动/已到底
    x0 = int(fw * 0.05)
    x1 = fw - max(20, int(fw * 0.02))              # 右缘排除滚动条
    top_h = _static_rows(prev, frame, True)
    bot_h = _static_rows(prev, frame, False)       # 实测粘性底栏高度
    content_h = fh - top_h - bot_h
    if content_h < 32:
        return 0, 0, 1.0, bot_h                 # 变化区太小，不能从固定面板里取模板
    band_h = max(24, min(int(content_h * band_ratio), lh - 8, 500))
    gray_l = _gray_f(long_arr)
    gray_f = _gray_f(frame)
    guard = int(content_h * foot_guard)
    if strip_footer:
        guard = max(guard, bot_h)               # 首帧仍含底栏时避开；内容图已去底栏则无需再次回退
    bh_try = band_h
    while bh_try >= 24:
        for shift in (0, bh_try // 2, bh_try):     # 尾部纯色→取样带上移
            tpl_top = lh - guard - bh_try - shift
            if tpl_top < 8:
                break
            tpl = gray_l[tpl_top: tpl_top + bh_try, x0:x1]
            if float(tpl.std()) < 2.0:
                continue                           # 纯色带换一段取样
            y_from = min(top_h, fh - bh_try - 4)
            y_to = max(y_from + 8, fh - bot_h)
            search = gray_f[y_from: max(y_to, y_from + bh_try + 8), x0:x1]
            if search.shape[0] <= bh_try:
                continue
            score, ly = _ncc_locate(search, tpl)
            if float(score) < min_score:
                continue
            y = ly + y_from
            # 模板底以下还有 guard+shift 行；底栏仍在长图里时按 bot_h 回退，
            # 已剔除后长图底部是纯内容，再回退就会在接缝处重复 bot_h 行
            start = y + bh_try + (guard + shift) - (bot_h if strip_footer else 0)
            end = fh - bot_h                       # 粘性底栏不追加
            if start >= end - 4:
                return 0, 0, float(score), bot_h   # 无新内容
            return start, end, float(score), bot_h
        bh_try //= 2                               # 匹配失败→减半模板再试（抗动图/轮播干扰）
    return -1, -1, 0.0, bot_h


def tail_dup(long_arr, frame, s, e, tol=1.0, shift=3):
    """假新内容判定：frame[s:e] 与长图尾部在 ±shift 行对齐内几乎逐像素一致。
    到底后画面静止、匹配位置抖 1~3px 时 stitch_pair 仍会返回 s>0——不拦截
    就会每拍重复追加一小条，长图无限变长。真滚动的新内容不可能与长图尾部
    对齐重合。"""
    h = e - s
    if h <= 0 or long_arr.ndim != 3 or long_arr.shape[0] < h + 2 * shift \
            or long_arr.shape[1:] != frame.shape[1:]:
        return False
    blk = frame[s:e].astype(np.int16)
    tail = long_arr[-(h + 2 * shift):].astype(np.int16)
    for k in range(2 * shift + 1):
        if float(np.mean(np.abs(blk - tail[k:k + h]))) < tol:
            return True
    return False


def _row_offsets(previous, current):
    """Vote with distinctive rows, rather than letting blank rows and rules dominate."""
    positions = {}
    for y, row in enumerate(previous):
        if int(row.max()) - int(row.min()) >= 20:
            positions.setdefault(row.tobytes(), []).append(y)
    votes = Counter()
    for y, row in enumerate(current):
        matches = positions.get(row.tobytes(), ())
        if 0 < len(matches) <= 4:
            votes.update(old_y - y for old_y in matches)
    return votes


def _rgb_difference(first, second):
    """Max channel distance, without a per-pixel reduction over a three-item axis."""
    delta = np.abs(first - second)
    return np.maximum(np.maximum(delta[..., 0], delta[..., 1]), delta[..., 2])


def _overlap_score(previous, current, previous_ink, current_ink, shift):
    """Compare the entire overlap where either viewport contains visible detail."""
    length = len(previous) - abs(shift)
    if length < max(24, len(previous) // 8):
        return 0.0
    old = slice(max(shift, 0), max(shift, 0) + length)
    new = slice(max(-shift, 0), max(-shift, 0) + length)
    ink = previous_ink[old] | current_ink[new]
    if np.count_nonzero(ink) < 48 or np.count_nonzero(ink.any(axis=1)) < 5:
        return 0.0
    difference = _rgb_difference(previous[old], current[new])
    return float(np.mean(difference[ink] <= 12))


def _vertical_candidates(previous, current):
    """Propose shifts after antialiasing or repaint changes row signatures."""
    a, b = _gray_f(previous), _gray_f(current)
    band = max(24, min(len(b) // 3, 200))
    for start in (0, (len(b) - band) // 2, len(b) - band):
        score, at = _ncc_locate(b, a[start:start + band])
        if score >= .55:
            yield start - at
        score, at = _ncc_locate(a, b[start:start + band])
        if score >= .55:
            yield at - start


def _vertical_sample_columns(width):
    margin = width // 12
    return np.linspace(margin, width - margin - 1, min(224, width - 2 * margin), dtype=int)


def _match_vertical_rows(prev, frame):
    """Find vertical displacement with corroboration across the scrolling content."""
    top = _static_rows(prev, frame, True, tol=.1)
    bottom = _static_rows(prev, frame, False, tol=.1)
    viewport = slice(top, len(frame) - bottom)
    prev = prev[viewport]
    frame = frame[viewport]
    if len(frame) < 32:
        return 0, 1.0, top, bottom

    votes = _row_offsets(prev, frame)
    candidates = {0}
    candidates.update(shift for shift, count in votes.most_common(8) if count >= 4)
    a, b = prev.astype(np.int16), frame.astype(np.int16)
    a_ink = _rgb_difference(a, np.median(a, axis=1, keepdims=True)) >= 16
    b_ink = _rgb_difference(b, np.median(b, axis=1, keepdims=True)) >= 16

    def verify(shifts):
        return [(_overlap_score(a, b, a_ink, b_ink, shift), shift) for shift in shifts]

    ranks = verify(candidates)
    if max(ranks)[0] < .85:
        candidates.update(_vertical_candidates(prev, frame))
        ranks = verify(candidates)
    if max(ranks)[0] < .85:
        # A changing banner at the bottom can dominate the pixel count. For
        # offsets already supported by exact rows, also check the overlap above it.
        limit = len(a) - len(a) // 6
        scores = {shift: score for score, shift in ranks}
        for shift, count in votes.most_common(8):
            if count >= 8:
                clean_score = _overlap_score(a[:limit], b[:limit], a_ink[:limit], b_ink[:limit], shift)
                scores[shift] = max(scores.get(shift, 0.), clean_score)
        ranks = [(score, shift) for shift, score in scores.items()]
    ranks.sort(reverse=True)
    score, shift = ranks[0]
    if score < .85:
        return None, score, top, bottom
    if shift <= 0:
        return 0, score, top, bottom
    if len(ranks) > 1 and ranks[1][0] >= score - .025:
        # A recurring grid or row cannot safely decide a seam on its own.
        return (0 if any(s <= 0 and q >= score - .025 for q, s in ranks) else None), score, top, bottom
    return shift, score, top, bottom


def _snap_pane_margin(previous, left, right, y_lo, y_hi):
    """Snap moving-pane edges outward across blank margin pixels belonging to the scrolling pane."""
    height, width = previous.shape[:2]
    if left <= 0 and right >= width:
        return left, right
    y0 = max(0, min(height - 1, int(y_lo)))
    y1 = max(y0 + 1, min(height, int(y_hi)))
    ys = np.linspace(y0, y1 - 1, min(y1 - y0, 48), dtype=int)
    pane_bg = np.median(previous[ys, left:right:max(1, (right - left) // 32)], axis=(0, 1)).astype(np.int16)
    if left > 0:
        side_bg = np.median(previous[ys, :left:max(1, left // 24)], axis=(0, 1)).astype(np.int16)
        if np.max(np.abs(pane_bg - side_bg)) > 16:
            while left > 0:
                col = previous[ys, left - 1].astype(np.int16)
                if np.count_nonzero(np.abs(col - pane_bg).max(axis=1) > 14) > len(ys) // 10:
                    break
                col_med = np.median(col, axis=0)
                if np.max(np.abs(col_med - pane_bg)) <= 14 and np.max(np.abs(col_med - side_bg)) > 14:
                    left -= 1
                else:
                    break
    if right < width:
        side_bg = np.median(previous[ys, right::max(1, (width - right) // 24)], axis=(0, 1)).astype(np.int16)
        if np.max(np.abs(pane_bg - side_bg)) > 16:
            while right < width:
                col = previous[ys, right].astype(np.int16)
                if np.count_nonzero(np.abs(col - pane_bg).max(axis=1) > 14) > len(ys) // 10:
                    break
                col_med = np.median(col, axis=0)
                if np.max(np.abs(col_med - pane_bg)) <= 14 and np.max(np.abs(col_med - side_bg)) > 14:
                    right += 1
                else:
                    break
    return left, right


def _active_scroll_columns(diff_mask, height):
    """Return boolean mask of columns with real vertical scrolling (ignoring hover + isolated jitter)."""
    counts = np.count_nonzero(diff_mask, axis=0)
    min_count = max(6, height // 60)
    min_span = max(48, height // 5)
    cand = counts >= min_count
    if not np.any(cand):
        return cand
    # Use 10th-to-90th percentile vertical span per candidate column so a hover
    # highlight combined with 1-2 isolated jitter pixels cannot mimic scrolling.
    active = np.zeros(diff_mask.shape[1], dtype=bool)
    for col in np.flatnonzero(cand):
        rows = np.flatnonzero(diff_mask[:, col])
        n = len(rows)
        lo = rows[n // 10]
        hi = rows[n - 1 - n // 10]
        if int(hi) - int(lo) >= min_span:
            active[col] = True
    return active


def _vertical_scroll_pane(previous, frame, columns, prev_sample, frame_sample, *, force_subpane=False):
    """Find a moving pane bordered by a substantial, stationary side panel."""
    height, width = frame.shape[:2]
    changed_s = _rgb_difference(prev_sample.astype(np.int16), frame_sample) >= 10
    col_active_s = _active_scroll_columns(changed_s, height)
    active = np.flatnonzero(col_active_s)
    if len(active) < 4:
        return slice(0, width)
    if not force_subpane and active[0] < len(columns) // 8 and len(columns) - 1 - active[-1] < len(columns) // 8:
        return slice(0, width)

    # Refine at full resolution using trimmed vertical-span filtering so jitter
    # or sidebar hover highlights never drag the pane boundary into the sidebar.
    diff_full = _rgb_difference(previous.astype(np.int16), frame) >= 10
    moving = np.flatnonzero(_active_scroll_columns(diff_full, height))
    if not len(moving):
        return slice(0, width)
    left, right = int(moving[0]), int(moving[-1]) + 1
    active_rows = np.flatnonzero(diff_full[:, left:right].any(axis=1))
    y_lo = int(active_rows[0]) if len(active_rows) else height // 10
    y_hi = int(active_rows[-1]) + 1 if len(active_rows) else height * 9 // 10
    left, right = _snap_pane_margin(previous, left, right, y_lo, y_hi)
    if right - left < 40:
        return slice(0, width)
    # Only use an edge as a fixed panel when it contains stationary details;
    # an ordinary blank margin is part of the page.
    for side in (slice(0, left), slice(right, width)):
        if side.stop - side.start >= max(32, width // 8):
            samples = columns[(columns >= side.start) & (columns < side.stop)]
            if len(samples):
                # A horizontal rule repeated across an otherwise blank margin
                # is part of the page, even if it repeats at the scroll step.
                profile = np.ptp(previous[:, samples], axis=1).max(axis=1)
                if np.count_nonzero(profile >= 16) >= 8:
                    return slice(left, right)
    return slice(0, width)


def _vertical_registration(previous, frame, locked_pane=None):
    width = frame.shape[1]
    columns = _vertical_sample_columns(width)
    prev_sample, frame_sample = previous[:, columns], frame[:, columns]
    if np.array_equal(prev_sample, frame_sample) and np.array_equal(previous, frame):
        return (0, 1.0, 0, 0), (locked_pane if locked_pane is not None else slice(0, width))

    def match_in(pane):
        if pane.start or pane.stop < width:
            pane_columns = np.linspace(pane.start, pane.stop - 1, min(224, pane.stop - pane.start), dtype=int)
            return _match_vertical_rows(previous[:, pane_columns], frame[:, pane_columns])
        return _match_vertical_rows(prev_sample, frame_sample)

    pane = locked_pane or _vertical_scroll_pane(previous, frame, columns, prev_sample, frame_sample)
    result = match_in(pane)
    if result[0] and (pane.start or pane.stop < width):
        # Only pad an edge if its details are demonstrably fixed. Compare
        # both alignments so repeated table rows cannot erase the page margin.
        shift, _, top, bottom = result
        end = len(frame) - bottom
        bounds = [pane.start, pane.stop]
        for index, side in enumerate((slice(0, pane.start), slice(pane.stop, width))):
            if side.start == side.stop:
                continue
            xs = np.linspace(side.start, side.stop - 1, min(80, side.stop - side.start), dtype=int)
            old = previous[top:end-shift, xs].astype(np.int16)
            new = frame[top:end-shift, xs].astype(np.int16)
            stationary = _rgb_difference(old, new) <= 8
            displaced = _rgb_difference(previous[top+shift:end, xs], new) > 12
            if np.count_nonzero(stationary & displaced) < 24:
                bounds[index] = (0, width)[index]
        pane = slice(*bounds)
    if locked_pane is not None and result[0] is None:
        # A sidebar can collapse or a new section can start scrolling.
        alternate = _vertical_scroll_pane(previous, frame, columns, prev_sample, frame_sample)
        if alternate != pane:
            candidate = match_in(alternate)
            if candidate[0] and candidate[1] >= .88:
                return candidate, alternate
    if result[0] is None and pane.start == 0 and pane.stop == width:
        # Fallback: when full-width matching fails because a stationary sidebar
        # drags the overlap score down, isolate the dominant scrolling sub-pane.
        alt_pane = _vertical_scroll_pane(previous, frame, columns, prev_sample, frame_sample, force_subpane=True)
        if alt_pane.start > 0 or alt_pane.stop < width:
            alt_res = match_in(alt_pane)
            if alt_res[0] and alt_res[0] > 0 and alt_res[1] >= .88:
                return alt_res, alt_pane
    return result, pane


def _refresh_floating_controls(result, previous, frame, shift, top, previous_end, pane):
    """Refresh a confirmed stationary edge control from the latest aligned view."""
    height, width = frame.shape[:2]
    edge = min(256, width // 6)
    if edge < 12:
        return
    origin = len(result) - height
    for x in (slice(pane.start, min(pane.stop, edge)), slice(max(pane.start, width - edge), pane.stop)):
        if x.stop - x.start < 6:
            continue
        old = previous[:, x].astype(np.int16)
        new = frame[:, x].astype(np.int16)
        lower = max(height // 2, top)
        stable = _rgb_difference(old[lower:previous_end], new[lower:previous_end]) <= 8
        displaced = np.zeros_like(stable)
        # Check both alignments so that the leading and trailing edges of a
        # button are detected even when the step is smaller than the button.
        start = max(lower, top + shift)
        if start < previous_end:
            displaced[start-lower:] = _rgb_difference(old[start:previous_end], new[start-shift:previous_end-shift]) > 12
        end = previous_end - shift
        if end > lower:
            displaced[:end-lower] |= _rgb_difference(new[lower:end], old[lower+shift:previous_end]) > 12
        rows, columns = np.where(stable & displaced)
        if len(rows) < 24 or np.ptp(rows) < 5 or np.ptp(columns) < 5:
            continue
        left = x.start + max(0, int(columns.min()) - 2)
        right = x.start + min(x.stop - x.start, int(columns.max()) + 3)
        start = max(lower, lower + int(rows.min()) - 2)
        end = min(previous_end, lower + int(rows.max()) + 3)
        for start_y, end_y in ((max(top, start - shift), end - shift), (start, end)):
            if end_y > start_y:
                result[origin + start_y:origin + end_y, left:right] = frame[start_y:end_y, left:right]


def _startup_reference(previous, candidate, frame):
    """Before the first stitch, accept a settled repaint after the selector hides."""
    if frame.shape != previous.shape:
        return None, False
    if candidate is not None and candidate.shape == frame.shape:
        if float(np.abs(candidate.astype(np.int16) - frame.astype(np.int16)).mean()) < 1.0:
            return None, True
    return frame.copy(), False


def _append_vertical(long_arr, previous, frame, footer_h, locked_pane=None, side_fills=None):
    """Append only the displacement measured from the last accepted viewport."""
    if frame.shape != previous.shape or frame.shape[1:] != long_arr.shape[1:] or len(frame) < 60:
        return -1, 0.0, long_arr, footer_h, locked_pane
    (shift, score, top, bottom), pane = _vertical_registration(previous, frame, locked_pane=locked_pane)
    if not shift:
        return (-1 if shift is None else 0), score, long_arr, footer_h, locked_pane
    # A newly identified fixed bottom belongs to the latest viewport. Preserve
    # the actual scroll distance even when its detected height varies slightly.
    height = len(frame)
    previous_end = height - max(footer_h, bottom)
    cut = previous_end - shift
    if cut < top or previous_end < 1:
        return -1, score, long_arr, footer_h, locked_pane
    remove = height - previous_end
    body = long_arr[:-remove] if remove else long_arr
    # In particular, independently scrolled columns may have been composed
    # with padding. Do not append from a viewport no longer anchored to the tail.
    anchor = min(24, previous_end - top)
    margin = (pane.stop - pane.start) // 6
    middle = slice(pane.start + margin, pane.stop - margin)
    if anchor < 1 or len(body) < anchor:
        return -1, score, long_arr, footer_h, locked_pane
    tail_diff = np.abs(
        body[-anchor:, middle].astype(np.int16)
        - previous[previous_end - anchor:previous_end, middle].astype(np.int16)
    )
    if float(tail_diff.mean()) > 1.5 or float((tail_diff.max(axis=2) <= 12).mean()) < .98:
        return -1, score, long_arr, footer_h, locked_pane
    result = np.vstack((body, frame[cut:]))
    _refresh_floating_controls(result, previous, frame, shift, top, previous_end, pane)
    # Preserve one viewport of the fixed side area, then fill below it with the
    # inferred nearby background color (never column-wise median smear).
    seam = len(body)
    for side_key, fixed in (("left", slice(0, pane.start)), ("right", slice(pane.stop, frame.shape[1]))):
        if fixed.stop > fixed.start:
            if seam < height:
                result[seam:height, fixed] = frame[seam:height, fixed]
            pad_start = max(seam, height)
            if pad_start < len(result):
                if side_fills is not None:
                    filler = side_fills.setdefault(side_key, ColumnFill())
                    style = filler.resolve(result[:height, fixed], 0)
                else:
                    style = infer_background(result[:height, fixed], 0)
                if style.edge is not None:
                    fill_padding(result[height:, fixed], style)
                else:
                    fill_padding(result[pad_start:, fixed], style)
    next_locked = pane if pane.start or pane.stop < frame.shape[1] else None
    return shift, score, result, bottom, next_locked


_HALO_GREEN = "#22c55e"            # 同 capture.RegionFrame 选区绿


class RegionHalo(QWidget):
    """长截图选区高亮框：与录屏 RegionFrame 同款绿框（画在选区外沿，不进拼接画面）。

    与录屏的区别：不可拖动/缩放——拼接期间区域必须静止，模板匹配才不炸；
    整窗点击穿透（WindowTransparentForInput），不挡页面滚轮与鼠标。"""

    def __init__(self, screen, region):
        super().__init__(None)
        self._scr = QRect(screen.geometry())
        self._region = QRect(region).normalized()
        self.divider_x = None
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                            | Qt.Tool | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setGeometry(self._scr)
        C.prepare_capture_window(self)
        self.show()
        self.raise_()
        C.exclude_from_capture(self)       # 框不烙进长图（真平台生效；离屏降级无害）

    def paintEvent(self, ev):
        r = self._region
        if r.width() < 4 or r.height() < 4:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(_HALO_GREEN), 2))
        p.drawRect(r.adjusted(-2, -2, 2, 2))   # 高亮线画在选区外沿，与录屏一致
        if self.divider_x is not None:
            p.drawLine(self.divider_x, r.top(), self.divider_x, r.bottom())
        p.end()


def horizontal_preview_geometry(selection, bounds, toolbar=None):
    """Prefer above the selection; reserve the toolbar and screen work area."""
    area = bounds.adjusted(6,6,-6,-6)
    if not area.isValid():
        return QRect()
    width = max(1,min(max(320,round(selection.width()*.92)),round(bounds.width()*.8),area.width()))
    height = min(140,max(60,bounds.height()//4),area.height())
    x = max(area.left(),min(selection.center().x()-width//2,area.right()-width+1))
    bands = [(area.top(),area.bottom()+1)]
    if toolbar is not None and toolbar.isValid():
        blocked = toolbar.adjusted(-10,-10,10,10).intersected(area)
        if not blocked.isEmpty() and blocked.left()<x+width and blocked.right()>=x:
            bands = [(area.top(),blocked.top()),(blocked.bottom()+1,area.bottom()+1)]
    bands = [(top,bottom) for top,bottom in bands if bottom>top]
    if not bands:
        return QRect()
    minimum_height = min(60,max(bottom-top for top,bottom in bands))
    candidates = []
    for top,bottom in bands:
        if bottom-top<minimum_height:
            continue
        h = min(height,bottom-top)
        preferred = selection.top()-h-12
        y = max(top,min(preferred,bottom-h))
        rect = QRect(x,y,width,h)
        above = rect.bottom()<selection.top()-8
        outside = above or rect.top()>selection.bottom()+8
        candidates.append(((not above,h<height,not outside,abs(y-preferred)),rect))
    return min(candidates,key=lambda item:item[0])[1]


class LongPreview(QWidget):
    """长截图右侧实时预览（微信式）：整图缩略悬浮窗，拼接出新一屏就整图刷新。

    点击穿透（不挡页面滚动），且从屏幕捕获中排除——预览若烙进帧里，
    长图会拍到自己的缩略图，模板匹配立刻自反馈炸掉。"""
    PW = 170                                # 面板固定宽（逻辑 px）

    def __init__(self, screen, region):
        super().__init__(None)
        self._scr = QRect(screen.geometry())
        self._work_area = QRect(screen.availableGeometry())
        if not self._work_area.isValid():
            self._work_area = QRect(self._scr)
        sel = self._scr if region is None else QRect(region).normalized().translated(self._scr.topLeft())
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                            | Qt.Tool | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        ph = int(min(self._scr.height() * 0.82, max(300, sel.height() * 0.92)))
        self.resize(self.PW, ph)
        self._selection = QRect(sel)
        self._pm = None
        x = sel.right() + 14
        if x + self.PW > self._scr.right() - 4:
            left = sel.left() - 14 - self.PW
            if left >= self._scr.left() + 4:
                x = left   # 右侧贴屏幕边：翻到选区左侧，不叠高亮区
            else:
                x = self._scr.right() - self.PW - 8   # 两侧都放不下：叠在选区右缘上（同微信浮在页面上）
        y = max(self._scr.top() + 8, min(sel.center().y() - ph // 2, self._scr.bottom() - ph - 8))
        self.move(x, y)
        self._vertical_geometry = QRect(self.geometry())
        C.prepare_capture_window(self)
        self.show()
        self.raise_()
        C.exclude_from_capture(self)

    def set_horizontal(self, enabled, toolbar=None):
        if not enabled:
            changed = self.geometry()!=self._vertical_geometry
            self.setGeometry(self._vertical_geometry)
            if not self.isVisible():
                self.show()
            return changed
        # A wide strip keeps horizontal progress readable instead of shrinking
        # a wide table into the top few pixels of the tall vertical preview.
        rect = horizontal_preview_geometry(self._selection,self._work_area,toolbar)
        if rect.isEmpty():
            self.hide()
            return False
        changed = self.geometry()!=rect
        self.setGeometry(rect)
        if not self.isVisible():
            self.show()
        return changed

    def set_arr(self, arr):
        """拼接出一版新长图就整图缩略一帧（QImage 只借用缓冲，arr 由长图管线持有）。"""
        h, w = arr.shape[:2]
        img = QImage(arr.data, w, h, 3 * w, QImage.Format_RGB888)
        self._pm = QPixmap.fromImage(img.scaled(
            self.width() - 12, self.height() - 12,
            Qt.KeepAspectRatio, Qt.SmoothTransformation))
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)
        p.setPen(QPen(QColor(255, 255, 255, 30), 1))
        p.setBrush(QColor(16, 18, 28, 235))
        p.drawPath(path)
        if self._pm is not None:
            p.drawPixmap((self.width() - self._pm.width()) // 2,
                         (self.height() - self._pm.height()) // 2, self._pm)
        else:
            p.setPen(QPen(QColor(139, 147, 167), 1))
            p.drawText(self.rect(), Qt.AlignCenter, "开始滚动\n实时预览")
        p.end()


class LongShotBar(QWidget):
    """顶部悬浮控制条：弹出即手动滚动拼接（无「开始」钮）/ 编辑标注 / ⬇下载保存 / ✓复制剪贴板（最右）/ 取消。"""
    MISS_LIMIT = 25                    # 连续失联容忍度（25×400ms≈10s）：手动模式唯一自动收尾，防挂着不关

    def __init__(self, on_finish, on_cancel, region=None, screen=None, on_edit=None):
        super().__init__(None)
        C.snapshot_input_locale()   # R83：抢前台前记下用户正在用的输入法语言
        self.region = region          # 逻辑 QRect；None=整屏
        self._screen = screen
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setWindowIcon(QIcon(C.app_icon()))
        self.setStyleSheet(
            "QWidget{background:rgba(20,22,28,238);border:none;border-radius:10px;"
            "font-family:'Segoe UI','Microsoft YaHei UI';}"
            "QLabel{color:#f4f6fa;font-size:12.5px;background:transparent;border:none;}"
            "QLabel#dim{color:#9ca3af;font-size:12px;background:transparent;border:none;}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 8, 14, 8)
        lay.setSpacing(8)

        def sep():
            f = QFrame()
            f.setFixedSize(1, 18)
            f.setStyleSheet("background:rgba(255,255,255,28);border:none;")
            lay.addWidget(f)

        _scr = self._screen or (QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen())
        dpr = (_scr.devicePixelRatio() or 1.0) if _scr else None
        self.dot = icons.PulseDot()
        self.msg = QLabel("请向下慢滚，简截自动拼接")
        self.stat = QLabel("0 屏")
        self.stat.setObjectName("dim")
        bedit = icons.tool_button("pen", "编辑：停止拼接，进编辑器标注长图", self.edit,
                                  color="#f59e0b", dpr=dpr)
        bcols = icons.tool_button("cols", "双栏模式：左右两栏独立滚动，短栏自动补齐底色",
                                  self.toggle_dual, color="#38bdf8", checkable=True, dpr=dpr)   # R119
        bsave = icons.tool_button("save", "完成并保存到本地目录（不复制）",
                                  lambda: self.finish(copy=False), color="#60a5fa", dpr=dpr)
        b2 = icons.tool_button("close", "取消 (Esc)", self.cancel, color="#f4645f", dpr=dpr)
        b3 = icons.tool_button("confirm", "复制长图到剪贴板 (Enter)",
                               lambda: self.finish(copy=True), color="#2ecc71", dpr=dpr)
        bsave.setEnabled(False)                  # 无图可存：开始拼接后解禁（同 GIF 就绪语义）
        b3.setEnabled(False)
        self.bedit, self.b_cancel, self.b_fin, self.b_save = bedit, b2, b3, bsave
        self.bcols = bcols
        self.baxis = QPushButton("纵向")
        self.baxis.setObjectName("longshotAxis")
        self.baxis.setAccessibleName("长截图拼接方向")
        self.baxis.setCheckable(True)
        self.baxis.setFixedSize(62, 30)
        self.baxis.setCursor(Qt.PointingHandCursor)
        self.baxis.setStyleSheet(
            "QPushButton#longshotAxis{background:rgba(255,255,255,10);color:#dfe4ef;"
            "border:1px solid transparent;border-radius:6px;font-size:12.5px;padding:0 8px;}"
            "QPushButton#longshotAxis:hover{background:rgba(255,255,255,24);}"
            "QPushButton#longshotAxis:checked{background:rgba(56,189,248,32);color:#7dd3fc;}"
            "QPushButton#longshotAxis:focus{border-color:#60a5fa;}"
            "QPushButton#longshotAxis:disabled{color:#8b93a7;}")
        self.baxis.clicked.connect(self.set_horizontal)
        self.blink = icons.tool_button("cols", "联动滚动：在任意一栏使用触摸板双指上下滑动或鼠标滚轮，另一栏跟随；关闭后可单独校正。\n适用于两个独立滚动区域；段落长度不同仍可能错位。Ctrl/Shift+滚动不联动。",
                                        self.toggle_link, color="#7dd3fc", checkable=True, dpr=dpr, lucide="link-2")
        self.blink.setObjectName("linkedScroll")
        self.blink.setAccessibleName("联动滚动")
        self.blink.hide()
        self._scroll_link = WheelLink(self)
        self._scroll_link.failed.connect(self._link_failed)
        self._padding = (ColumnFill(), ColumnFill())
        self._fill_popup = None
        self._fill_color_dialog = None
        self._fill_picking = False
        self._fill_closing = False
        self._fill_timer_was_active = False
        self.bfill = FillButton(self)
        self.bfill.hide()
        lay.addWidget(self.dot)
        lay.addWidget(self.msg)
        lay.addWidget(self.stat)
        sep()
        lay.addWidget(self.baxis)
        lay.addWidget(bcols)                           # R119 单/双栏切换（checked=双栏态）
        lay.addWidget(self.blink)
        lay.addWidget(self.bfill)
        lay.addWidget(bedit)
        lay.addWidget(bsave)                           # ⬇ 直接存本地目录
        lay.addWidget(b2)                              # × 在前，对号收尾最右
        lay.addWidget(b3)                              # ✓ 复制到剪贴板，最右（同 GIF 条）
        self.timer = QTimer(self)
        self.timer.setInterval(_VERTICAL_INTERVAL_MS)  # 缩短触摸板连续滚动时两帧之间的位移
        self.timer.timeout.connect(self.grab)
        self._right_cancel = C.CaptureRightCancel(self, self.cancel, live=True)
        self.running = False
        self.long_arr = None
        self._prev = None
        self.frames = 0
        self._miss = 0                     # 只用于提示，不自动结束
        self._foot_stripped = False        # 首帧烙进的粘性底栏是否已剔除
        self._footer_h = 0                 # 输出中保留的固定底部高度
        self._locked_pane = None           # 锁定单栏内识别到的滚动区边界，防侧边栏抖动花屏
        self._side_fills = {}              # 固定侧边栏自动补色缓存
        self._startup_ticks = 0            # 启动初期节拍计数（用于识别并自愈冷启动首帧污染）
        self._pending_reanchor = None      # 启动初期稳定新帧候选（未拼接前自动重锚）
        self._appended = False             # 是否已成功追加过内容（长图底部还是首帧原样）
        self._dual = False                 # R119 双栏模式：条上切换钮即时切，默认单栏
        self._horizontal = False
        self._horizontal_state = None
        self._div = 0.5                    # 分栏位置（逻辑宽占比），双栏未拼内容时可拖
        self._colL = None                  # 双栏态左/右栏状态机（_ColumnState）
        self._colR = None
        self._divider = None               # 双栏态分栏拖柄窗（_DividerHandle）
        self._prev_full = None             # 双栏态最近整帧（切回单栏恢复 prev 用）
        self._saved_pos = None
        self._completed = False
        self._on_finish = on_finish
        self._on_cancel = on_cancel
        self._on_edit = on_edit
        # 贴选区定位（优先传入屏，否则鼠标所在屏）；屏幕边缘自动翻到上方并钳制
        scr = self._screen or (QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen())
        self._toolbar_screen = scr
        self.adjustSize()
        self._place_toolbar()
        C.prepare_capture_window(self)
        self.show()
        self.raise_()
        self.activateWindow()
        C.force_foreground(self)       # R121：框选条闭合后前台已让出，抢回焦点 Esc 才能取消
        C.exclude_from_capture(self)       # 控制条不烙进长图首帧（呼吸点/文字每拍都算新内容）
        # 选区高亮框：与录屏一致，框选完成后立即出现；拼按结束随条一起关闭
        self._halo = RegionHalo(scr, self.region) if self.region else None
        # 微信式右侧实时预览：整图缩略随拼接更新，随条一起关闭
        self._preview = LongPreview(scr, self.region)
        self.start()                         # 进条即手动滚动态：无「开始」钮，首帧/光标定位/计时器一步到位

    def _place_toolbar(self):
        if getattr(self, "_fill_closing", False):
            return
        scr = self._screen or getattr(self, "_toolbar_screen", None)
        if scr is None:
            return
        try:
            if not C.place_toolbar_near_region(self, self.region, scr, gap=10, edge=6):
                g = scr.geometry()                   # 整屏模式保留原来的屏顶居中位置
                self.move(g.center().x() - self.width() // 2, g.top() + 16)
        except RuntimeError:
            return
        self._place_horizontal_preview()

    def _place_horizontal_preview(self):
        preview = getattr(self,"_preview",None)
        if preview is not None and getattr(self,"_horizontal",False):
            if preview.set_horizontal(True,self.geometry()) and self.long_arr is not None:
                preview.set_arr(self.long_arr)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._place_toolbar()                # 状态文案变宽时仍限制在目标屏内

    def _close_halo(self):
        if getattr(self, "_halo", None):
            self._halo.close()
            self._halo = None

    def closeEvent(self, ev):
        self._fill_closing = True
        self.timer.stop()
        self.running = False
        self._scroll_link.close()
        if self._fill_popup is not None:
            self._fill_popup.hide()
        if self._fill_color_dialog is not None:
            self._fill_color_dialog.reject()
        self._close_halo()
        self._close_divider()                    # R119 分栏拖柄随条关闭
        if getattr(self, "_preview", None):
            self._preview.close()
            self._preview = None
        # Native close/Alt+F4 also releases the extra matching references.
        # Keep long_arr until edit()/finish() hands the rendered image off.
        self._horizontal_state = None
        super().closeEvent(ev)

    def hideEvent(self, ev):
        if hasattr(self, "_scroll_link"):
            self._scroll_link.configure(None)
        super().hideEvent(ev)

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key_Escape:
            self.cancel()
            return
        if ev.key() in (Qt.Key_Return, Qt.Key_Enter):
            if not ev.isAutoRepeat():
                self.finish(copy=True)
            return
        super().keyPressEvent(ev)

    def _restore_cursor(self):
        if self._saved_pos is not None:
            QCursor.setPos(self._saved_pos)
            self._saved_pos = None

    def start(self):
        self._saved_pos = QCursor.pos()
        scr = self._toolbar_screen
        g = scr.geometry()
        reg = self.region
        if reg is not None and reg.width() > 4:
            cx = g.left() + reg.x() + reg.width() // 2
            cy = g.top() + reg.y() + reg.height() // 2
        else:
            cx, cy = g.center().x(), g.center().y()
        QCursor.setPos(cx, cy)             # 光标先落进区域，再等合成器落定后抓首帧
        _flush_compositor()
        self.long_arr = grab_array(scr, self.region)
        if not self.long_arr.size:
            self.msg.setText("等待页面显示…")
            self.running = True
            self.timer.start()
            return
        self._prev = self.long_arr.copy()
        self._preview.set_arr(self.long_arr)     # 预览先亮出首帧
        self.frames = 1
        self._miss = 0
        self._foot_stripped = False        # 重新开始：剔除/追加状态一并复位
        self._footer_h = 0                 # 固定底部保留在输出中，匹配时单独跳过
        self._locked_pane = None
        self._side_fills = {}
        self._startup_ticks = 0
        self._pending_reanchor = None
        self._appended = False
        self._horizontal = False
        self._horizontal_state = None
        self.baxis.setChecked(False)
        self.baxis.setText("纵向")
        self.baxis.setEnabled(True)
        self.baxis.setToolTip("拼接方向：点击切换横向；开始拼接后锁定方向")
        self.bcols.show()
        self._preview.set_horizontal(False)
        self.running = True
        self.dot.set_active(True)
        self.b_save.setEnabled(True)       # 有图可存：⬇下载/✓对号解禁（进条即滚动态，构造即解禁）
        self.b_fin.setEnabled(True)
        self._dual = False                 # 每次进条默认单栏，双栏由切换钮即时开（R119）
        self.blink.setChecked(False)
        self.blink.hide()
        self._scroll_link.configure(None)
        self._padding = (ColumnFill(), ColumnFill())
        self.bfill.hide()
        self.bcols.setChecked(False)
        self._colL = None
        self._colR = None
        self._prev_full = None
        self._close_divider()
        self.timer.start()
        self.msg.setText("请向下慢滚，简截自动拼接")
        self.update_stat()

    def grab(self):
        if (not self.running or self._fill_picking
                or (self._fill_popup is not None and self._fill_popup.isVisible())
                or (self._divider is not None and self._divider._dragging)):
            return
        try:
            frame = grab_array(self._toolbar_screen, self.region)
        except Exception:
            frame = None
        if frame is None or not frame.size:
            self._miss = min(self.MISS_LIMIT, self._miss + 1)
            self.msg.setText("暂时无法捕获页面，请继续慢滑或手动完成" if self._horizontal
                             else "暂时无法捕获页面，请继续慢滚或点 ✓ 完成")
            return
        if not self.long_arr.size:
            self.long_arr = frame
            self._prev = frame.copy()
            self.frames = 1
            self.b_save.setEnabled(True)
            self.b_fin.setEnabled(True)
            self.dot.set_active(True)
            self._preview.set_arr(frame)
            self.update_stat()
            self.msg.setText("请向下慢滚，简截自动拼接")
            return
        if self._horizontal:
            self._grab_horizontal(frame)
            return
        if self._dual:
            self._grab_dual(frame)                 # R119 双栏态走分栏拼接
            return
        if not self._appended:
            self._startup_ticks += 1
        added, score, result, bh, next_pane = _append_vertical(
            self.long_arr, self._prev, frame, self._footer_h,
            locked_pane=self._locked_pane, side_fills=self._side_fills,
        )
        if added > 0:
            self.long_arr = result
            self._footer_h = bh
            self._foot_stripped = bh > 0
            self._locked_pane = next_pane
            self._appended = True
            self._pending_reanchor = None
            self.frames += 1
            self._miss = 0
            self._prev = frame.copy()
            self._preview.set_arr(self.long_arr)  # 新内容落进右侧预览
            self.msg.setText(f"拼接中 · 重叠匹配 {score:.2f}")
        elif added == 0:
            self._miss = 0
            self._pending_reanchor = None
            self.msg.setText("等待滚动…")
        else:
            # Cold-start self-healing: if Frame 0 caught a fading ShotOverlay or
            # Mica focus repaint and the next two startup frames settle cleanly,
            # re-anchor Frame 0 so the user's first scroll stitches normally.
            if not self._appended and self._startup_ticks <= 3:
                self._pending_reanchor, settled = _startup_reference(self._prev, self._pending_reanchor, frame)
                if settled:
                    self.long_arr = frame.copy()
                    self._prev = frame.copy()
                    self._preview.set_arr(self.long_arr)
                    self._miss = 0
                    self._pending_reanchor = None
                    self.msg.setText("请向下慢滚，简截自动拼接")
                    self.update_stat()
                    return
            else:
                self._pending_reanchor = None
            self._miss = min(self.MISS_LIMIT, self._miss + 1)
            self.msg.setText("暂未接上，请稍向上退回上一段再向下慢滚；已完成可点 ✓"
                             if self._miss >= 5 else "暂未接上，请稍向上退回上一段，再向下慢滚")
        self.update_stat()
        if self._appended:
            self._lock_direction()

    def _should_autofinish(self):
        """手动滚动模式不因匹配失联自动强行结束，由用户显式确认完成/编辑/取消。"""
        return False

    # ---- R119 双栏模式（条上切换钮即时切，保留已拼内容）----
    def _lock_direction(self):
        self.baxis.setEnabled(False)
        self.baxis.setToolTip("已开始拼接；重新框选后可更换方向")

    def set_horizontal(self, enabled):
        enabled = bool(enabled)
        if enabled == self._horizontal:
            return True
        appended = self._appended or (self._colL is not None and
                                     (self._colL.appended or self._colR.appended))
        if appended or not self.running or self._prev is None:
            self.baxis.setChecked(self._horizontal)
            return False
        if self._dual:
            self.bcols.setChecked(False)
            self.toggle_dual()
        self._horizontal = enabled
        self.timer.setInterval(150 if enabled else _VERTICAL_INTERVAL_MS)
        self.baxis.setChecked(enabled)
        self.baxis.setText("横向" if enabled else "纵向")
        self.baxis.setToolTip("横向拼接：先到页面最左侧，再向右慢滑；支持触摸板双指或页面横向滚动条" if enabled
                              else "纵向拼接：向下慢滚；点击切换横向")
        self.bcols.setVisible(not enabled)
        self._horizontal_state = _HorizontalState(self.long_arr.copy()) if enabled else None
        self._preview.set_horizontal(enabled,self.geometry())
        self._preview.set_arr(self.long_arr)
        self.msg.setText("横向模式 · 请向右慢滑" if enabled else "请向下慢滚，简截自动拼接")
        self.update_stat()
        self.adjustSize()
        self._place_horizontal_preview()
        return True

    def _grab_horizontal(self, frame):
        added, score = self._horizontal_state.feed(frame)
        if added > 0:
            self.long_arr = self._horizontal_state.long
            self.frames = self._horizontal_state.frames
            self._appended = True
            self._miss = 0
            self._lock_direction()
            self._preview.set_arr(self.long_arr)
            self.msg.setText(f"横向拼接 · +{added} px")
        elif added == 0:
            if self._horizontal_state.revised:
                self.long_arr = self._horizontal_state.long
                self._preview.set_arr(self.long_arr)
            self._miss = 0
            self.msg.setText("横向模式 · 等待向右滚动…")
        else:
            self._miss = min(self.MISS_LIMIT, self._miss + 1)
            self.msg.setText("暂未接上，请稍向左退回上一段，再向右慢滑")
        self.update_stat()
        # Uncertain alignment is not completion. Keep the partial image until
        # an explicit copy/save/edit/cancel action, without changing the clipboard.

    def toggle_dual(self):
        """单/双栏切换：单→双按分栏线纵切长图与最近帧重建两套状态机（拼接进度语义继承）；
        双→单两栏顶对齐合成回整图，补齐背景随图带走，分栏拖柄随模式出现/关闭。"""
        if self._horizontal:
            self.bcols.setChecked(False)
            return
        if self.long_arr is None or self._prev is None:
            self.bcols.setChecked(False)
            return
        if self.bcols.isChecked():
            self._dual = True
            self.bfill.show()
            self.blink.show()
            for model in self._padding:
                model.reset()
            dx = self._dx()
            self._colL = _ColumnState(self.long_arr[:, :dx].copy())
            self._colR = _ColumnState(self.long_arr[:, dx:].copy())
            for col in (self._colL, self._colR):           # 继承单栏拼接进度语义
                col.frames = self.frames
                col.appended = self._appended
                col.foot_stripped = self._foot_stripped
                col.footer_h = self._footer_h
            self._colL.prev = self._prev[:, :dx].copy()
            self._colR.prev = self._prev[:, dx:].copy()
            self._prev_full = self._prev
            scr = self._toolbar_screen
            if scr is not None:
                region = self.region
                if region is None:
                    g = scr.geometry()
                    region = QRect(0, 0, g.width(), g.height())
                    self._halo = RegionHalo(scr, region)
                self._divider = _DividerHandle(scr, region, self._div, self)
            self.msg.setText("双栏模式 · 左右栏各自向下慢滚，分栏线可拖")
        else:
            self._dual = False
            self.blink.setChecked(False)
            self.blink.hide()
            self._scroll_link.configure(None)
            self.bfill.hide()
            if self._fill_popup is not None:
                self._fill_popup.hide()
            if self._colL is not None:
                self._appended = self._colL.appended or self._colR.appended  # 合成图已是拼接态
                self._footer_h = (self._colL.footer_h
                                  if self._colL.footer_h == self._colR.footer_h
                                  and self._colL.long.shape[0] == self._colR.long.shape[0]
                                  else 0)
                self.long_arr = self._compose()
                self.frames = self._colL.frames + self._colR.frames - 1
                self._colL = None
                self._colR = None
                self._locked_pane = None
                self._side_fills = {}
            if self._prev_full is not None:
                self._prev = self._prev_full
                self._prev_full = None
            self._close_divider()
            self._preview.set_arr(self.long_arr)
            self.msg.setText("单栏模式 · 请向下慢滚，简截自动拼接")
        self.update_stat()
        self.adjustSize()

    def toggle_link(self):
        if not self._dual:
            self.blink.setChecked(False)
        self.msg.setText("联动滚动 · 两栏同向滚动" if self.blink.isChecked()
                         else "独立滚动 · 可分别校正位置")
        self._sync_scroll_link()
        self.adjustSize()

    def _link_failed(self, message):
        if not self.running or not self.blink.isChecked():
            return
        self.blink.setChecked(False)
        self._scroll_link.configure(None)
        self.msg.setText(message)
        self.adjustSize()

    def _sync_scroll_link(self):
        active = (self.running and self._dual and self.blink.isChecked()
                  and self.isVisible() and self.timer.isActive() and not self._fill_picking
                  and not self._fill_closing
                  and not (self._fill_popup is not None and self._fill_popup.isVisible()))
        if not active:
            self._scroll_link.configure(None)
            return
        try:
            geometry = physical_geometry(self._toolbar_screen, self.region, self._div)
            self._scroll_link.configure(geometry)
        except (OSError, ValueError) as error:
            self._link_failed(str(error))

    def _grab_dual(self, frame):
        """双栏态抓帧：左右栏各喂半帧——哪半变了哪半推进，静止半栏 prev 未变早退，不猜光标。"""
        dx = self._dx()
        old_left, old_right = self._colL.long, self._colR.long
        la, _ls = self._colL.feed(frame[:, :dx])
        ra, _rs = self._colR.feed(frame[:, dx:])
        if old_left is not self._colL.long or old_right is not self._colR.long:
            self.long_arr = self._compose()
            self._preview.set_arr(self.long_arr)
        if la > 0 or ra > 0:
            self._lock_direction()
            self._miss = 0
            side = "双栏" if la > 0 and ra > 0 else ("左栏" if la > 0 else "右栏")
            self.msg.setText(f"拼接中 · {side} +{max(la, ra)} 行")
        elif la == 0 and ra == 0:
            self._miss = 0
            self.msg.setText("等待滚动…")
        else:
            self._miss = min(self.MISS_LIMIT, self._miss + 1)
            self.msg.setText("重叠匹配暂失败，请微调滚动位置；已完成可点 ✓"
                             if self._miss >= 5 else "重叠匹配暂失败，继续尝试…（底部动图/轮播不影响拼接）")
        self._prev_full = np.hstack((self._colL.prev, self._colR.prev))  # 仅记录两栏各自已接入的画面
        self.frames = self._colL.frames + self._colR.frames - 1
        self.update_stat()
        if self._divider is not None:
            self._divider.refresh_locked()

    def _dx(self):
        """分栏物理像素 x：帧为物理分辨率，_div 是逻辑占比——同 DPR 下比例一致直接乘。"""
        w = self.long_arr.shape[1]
        return min(w - 8, max(8, round(w * self._div)))

    def _compose(self):
        fills = [None, None]
        if self._colL.long.shape[0] < self._colR.long.shape[0]:
            fills[0] = self.padding_style(0)
        elif self._colR.long.shape[0] < self._colL.long.shape[0]:
            fills[1] = self.padding_style(1)
        result = compose_columns(self._colL.long, self._colR.long, fills)
        self.bfill.update()
        return result

    def padding_style(self, index):
        column = (self._colL, self._colR)[index]
        model = self._padding[index]
        if column is None:
            return FillStyle(model.manual) if model.manual is not None else model.style or FillStyle((230, 236, 245))
        return model.resolve(column.long, column.footer_h)

    def open_fill_colors(self):
        if not self._dual or self._colL is None:
            return
        if self._fill_popup is not None and self._fill_popup.isVisible():
            self._fill_popup.hide()
            return
        self._fill_timer_was_active = self.timer.isActive()
        self.timer.stop()
        self._sync_scroll_link()
        self._right_cancel.set_suspended(True)
        if self._fill_popup is None:
            self._fill_popup = FillColorPopup(self)
        self._fill_popup.show_at_button()
        self.bfill.update()

    def fill_editor_closed(self):
        if self._fill_picking or self._fill_closing:
            return
        self._right_cancel.set_suspended(False)
        if self._fill_timer_was_active and self.running and self.isVisible():
            self.timer.start()
        self._sync_scroll_link()
        self._fill_timer_was_active = False

    def set_fill_color(self, index, color):
        if not self._dual or self._colL is None:
            return False
        self._padding[index].manual = tuple(map(int, color)) if color is not None else None
        self._padding[index].reset()
        self.long_arr = self._compose()
        self._preview.set_arr(self.long_arr)
        if self._fill_popup is not None:
            self._fill_popup.refresh()
        return True

    def choose_fill_color(self, index):
        if not self._dual or self._colL is None:
            return
        self._fill_picking = True
        self._sync_scroll_link()
        self._fill_timer_was_active |= self.timer.isActive()
        self.timer.stop()
        self._right_cancel.set_suspended(True)
        if self._fill_popup is not None:
            self._fill_popup.hide()
        name = '左栏' if index == 0 else '右栏'
        dialog = QColorDialog(QColor(*map(int, self.padding_style(index).color)), self)
        self._fill_color_dialog = dialog
        dialog.setWindowTitle(name+'补齐底色')
        dialog.setWindowIcon(C.app_qicon())
        dialog.setOption(QColorDialog.DontUseNativeDialog, True)
        dialog.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        dialog.setWindowFlag(Qt.WindowMinimizeButtonHint, True)
        dialog.setStyleSheet("QColorDialog,QColorDialog QWidget{background:#14151a;color:#f4f6fa;border-radius:0;font-family:'Segoe UI','Microsoft YaHei UI';}"
                            "QColorDialog QLabel{background:transparent;font-size:12px;}"
                            "QColorDialog QLineEdit,QColorDialog QAbstractSpinBox{background:#111216;"
                            "border:1px solid rgba(255,255,255,30);border-radius:7px;padding:4px;color:#f4f6fa;}"
                            "QColorDialog QPushButton{background:#23252c;color:#f4f6fa;border:1px solid rgba(255,255,255,20);"
                            "border-radius:8px;padding:7px 12px;}"
                            "QColorDialog QPushButton:hover{background:#2d303a;}")
        translations = {'Pick Screen Color': '屏幕取色', 'Basic colors': '基本颜色', 'Custom colors': '自定义颜色',
                        'Add to Custom Colors': '添加到自定义颜色', 'Hue:': '色相：', 'Sat:': '饱和度：',
                        'Val:': '明度：', 'Red:': '红：', 'Green:': '绿：', 'Blue:': '蓝：', 'HTML:': '色值：'}
        for widget in dialog.findChildren(QWidget):
            if isinstance(widget, (QPushButton, QLabel)):
                key = widget.text().replace('&', '').strip().rstrip(':')
                for original, translated in translations.items():
                    if key == original.rstrip(':'):
                        widget.setText(translated)
                        break
        for box in dialog.findChildren(QDialogButtonBox):
            for standard, text in ((QDialogButtonBox.Ok, '确定'), (QDialogButtonBox.Cancel, '取消')):
                button = box.button(standard)
                if button is not None:
                    button.setText(text)
        for spin in dialog.findChildren(QAbstractSpinBox):
            spin.setButtonSymbols(QAbstractSpinBox.NoButtons)
        try:
            if dialog.exec() == QColorDialog.Accepted:
                color = dialog.selectedColor()
                if color.isValid():
                    self.set_fill_color(index, (color.red(), color.green(), color.blue()))
        finally:
            self._fill_color_dialog = None
            self._fill_picking = False
            dialog.deleteLater()
            self.fill_editor_closed()

    def divider_locked(self):
        return bool(self._colL is not None
                    and (self._colL.appended or self._colR.appended))

    def commit_divider(self, frac):
        """拖柄松手提交：未拼内容才允许重切——当前长图按新分栏重建两套状态机。"""
        if self.divider_locked():
            self.msg.setText("已有拼接内容，分栏线不可再调")
            return False
        self._div = min(1 - _MIN_COLUMN_FRACTION, max(_MIN_COLUMN_FRACTION, frac))
        for model in self._padding:
            model.reset()
        dx = self._dx()
        prev = self._prev_full if self._prev_full is not None else self._prev
        self._colL = _ColumnState(self.long_arr[:, :dx].copy())
        self._colR = _ColumnState(self.long_arr[:, dx:].copy())
        self._colL.prev = prev[:, :dx].copy()
        self._colR.prev = prev[:, dx:].copy()
        self.frames = 1
        self._miss = 0
        self.update_stat()
        self.msg.setText("分栏位置已调整 · 左右栏各自向下慢滚")
        self._sync_scroll_link()
        return True

    def _close_divider(self):
        if self._divider is not None:
            self._divider.close()
            self._divider = None
            if self._halo is not None:
                self._halo.divider_x = None
                self._halo.update()

    def update_stat(self):
        if self._dual and self._colL is not None:            # R119 双栏态分栏计数
            lh = self._colL.long.shape[0]
            rh = self._colR.long.shape[0]
            self.stat.setText(f"左 {self._colL.frames} 屏 · 右 {self._colR.frames} 屏 · "
                              f"{self.long_arr.shape[1]}×{max(lh, rh)}px")
            return
        self.stat.setText(f"{self.frames} 屏 · {self.long_arr.shape[1]}×{self.long_arr.shape[0]}px")

    def _require_arr(self):
        """编辑/完成都要求已捕获内容；没开始就点＝条上提示，不打断。"""
        if self.long_arr is None or not self.long_arr.size:
            self.msg.setText("尚未拼到内容，请向下慢滚")
            return False
        return True

    def _release_images(self):
        self._horizontal_state = None
        self.long_arr = None
        self._prev = None
        self._prev_full = None
        self._colL = None
        self._colR = None
        self._footer_h = 0
        self._locked_pane = None
        self._side_fills = {}
        self._pending_reanchor = None
        for model in self._padding:
            model.reset()
        if self._preview is not None:
            self._preview._pm = None

    def finish(self, copy=True):
        """对号只复制图片，下载才写入所选目录。"""
        if self._dual and self._colL is not None:
            self.long_arr = self._compose()                  # R119 双栏态交付前以两栏终态合成
        if self._completed or not self._require_arr():
            return
        self.timer.stop()
        self.running = False
        self._sync_scroll_link()
        self.dot.set_active(False)
        self.baxis.setEnabled(False)
        self._restore_cursor()
        h, w = self.long_arr.shape[:2]
        img = QImage(self.long_arr.data, w, h, self.long_arr.strides[0], QImage.Format_RGB888).copy()
        path = None
        if not copy:
            try:
                path = f"{pictures_dir()}\\长截图_{timestamp()}.png"
                C.save_image(img, path)
            except OSError:
                self.msg.setText("保存失败，请检查存放位置后重试")
                self.adjustSize()
                return
        if self._on_finish(path, self.frames, copy, image=img) is False:
            self.msg.setText("复制失败，请再点对号重试；图片已保留")
            self.adjustSize()
            return
        self._completed = True
        self.close()
        self._release_images()

    def edit(self):
        """编辑：停止拼接，把当前长图交给编辑器标注（微信式）。"""
        if self._dual and self._colL is not None:
            self.long_arr = self._compose()                  # R119 双栏态先合成再进编辑器
        if not self._require_arr():
            return
        self.timer.stop()
        self.running = False
        self._sync_scroll_link()
        self._restore_cursor()
        self.close()
        image = self.long_arr
        try:
            self._on_edit(image, self.frames)
        finally:
            self._release_images()

    def cancel(self):
        self.timer.stop()
        self.running = False
        self._sync_scroll_link()
        self._restore_cursor()
        self.close()
        self._release_images()
        self._on_cancel()


class _ColumnState:
    """单栏拼接状态机：匹配跳过固定底部，输出保留一次；每栏独立更新与去重。"""

    __slots__ = ("long", "prev", "frames", "foot_stripped", "appended", "footer_h",
                 "locked_pane", "side_fills", "startup_ticks", "pending_reanchor")

    def __init__(self, first_frame):
        self.long = first_frame
        self.prev = first_frame.copy()
        self.frames = 1
        self.foot_stripped = False
        self.appended = False
        self.footer_h = 0
        self.locked_pane = None
        self.side_fills = {}
        self.startup_ticks = 0
        self.pending_reanchor = None

    def feed(self, frame):
        """喂一帧 → (追加行数, score)；0=无新内容；-1=重叠识别失败。"""
        added, score, result, bh, next_pane = _append_vertical(
            self.long, self.prev, frame, self.footer_h,
            locked_pane=self.locked_pane, side_fills=self.side_fills,
        )
        if not self.appended:
            self.startup_ticks += 1
            if added < 0 and self.startup_ticks <= 3:
                self.pending_reanchor, settled = _startup_reference(self.prev, self.pending_reanchor, frame)
                if settled:
                    self.long = frame.copy()
                    self.prev = self.long.copy()
                    return 0, 1.0
            else:
                self.pending_reanchor = None
        if added > 0:
            self.long = result
            self.footer_h = bh
            self.foot_stripped = bh > 0
            self.locked_pane = next_pane
            self.appended = True
            self.frames += 1
            self.prev = frame.copy()
        return added, score


class _HorizontalState:
    """Register consecutive viewports, then append only verified new columns.

    Repeated grid lines can give a perfect local NCC score at a wrong column.
    Full-overlap pixel verification, including text, decides the displacement.
    """
    def __init__(self, first_frame):
        self.long = first_frame.copy()
        self.prev = first_frame.copy()
        self.frames = 1
        self._references = []
        self._content_left = None
        self._match_coverage = 0.
        self.revised = False

    def feed(self, frame):
        self.revised = False
        if frame.ndim != 3 or frame.shape != self.prev.shape:
            return -1, 0.
        if float(np.abs(self.prev.astype(np.int16)-frame.astype(np.int16)).mean()) < .05:
            return 0,1.
        previous = self.prev
        position = self.long.shape[1]-frame.shape[1]
        def locate(reference):
            self.prev = reference
            self._match_coverage = 0.
            result = self._match_table(frame)
            if result is None:
                result = self._match_pixels(frame)
            return result,self._match_coverage
        candidates = []
        try:
            current,coverage = locate(previous)
            if current is not None and current[2]>=0 and current[3]>0:
                candidates.append((coverage,current[3],position+current[2],current,False))
            # A table header can update a frame later than its body. Keep two
            # bounded earlier views, with absolute offsets, so a mixed latest
            # view cannot permanently poison the only matching reference.
            retry = (current is None or current[2]<=0 or current[3]<=0 or coverage<.5)
            if retry:
                for reference,offset in reversed(self._references):
                    match,support = locate(reference)
                    if match is not None and match[2]>=0 and match[3]>0:
                        candidates.append((support,match[3],offset+match[2],match,True))
        finally:
            self.prev = previous
        if not candidates:
            if current is not None and current[2]==0:
                return 0,current[3]
            return -1,0.
        support,score,new_position,match,historical = max(
            candidates,key=lambda item:(round(item[0],2),round(item[1],3),not item[4]))
        left,right = match[:2]
        shift = new_position-position
        if shift<0 or (shift==0 and not historical):
            return 0,score
        fixed_right = frame.shape[1]-right
        body = self.long[:,:-fixed_right] if fixed_right else self.long
        result = np.hstack((body,frame[:,right-shift:])) if shift else self.long.copy()
        top = _static_rows(self.prev,frame,True,tol=.1)
        bottom = _static_rows(self.prev,frame,False,tol=.1)
        # A few stationary border/padding pixels are part of the table, not a
        # separate heading; they must also receive the shadow cleanup.
        if top<max(32,frame.shape[0]//10): top = 0
        if bottom<max(32,frame.shape[0]//10): bottom = 0
        # The old viewport's right shadow is not document content. Refresh the
        # overlap from the unobscured middle of the new viewport, instead of
        # baking one shadow stripe into every seam.
        if self._content_left is None:
            self._content_left = left
        content_left = self._content_left
        guard = min(32,(right-content_left)//8)
        # The current right edge is also the output's right edge. Refresh it
        # completely, including the fixed panel, so a small step cannot leave
        # the previous edge's shadow stranded inside the image.
        start,end = content_left+guard,frame.shape[1]
        origin = self.long.shape[1]-frame.shape[1]+shift
        if end>start:
            end_row = frame.shape[0]-bottom
            if not shift:
                end_row = min(end_row,max(64,frame.shape[0]//4))
            if end_row>top:
                result[top:end_row,origin+start:origin+end] = frame[top:end_row,start:end]
        # A stationary page heading/footer belongs in the output once. Extend
        # its paper background rather than stamping its controls at each seam.
        for rows in (slice(0,top),slice(frame.shape[0]-bottom,frame.shape[0])):
            if result[rows].shape[0]:
                result[rows,:self.long.shape[1]] = self.long[rows]
                background = np.median(self.prev[rows],axis=1).astype(np.uint8)
                result[rows,self.long.shape[1]:] = background[:,None,:]
        self.long = result
        if shift:
            self._references.append((previous,position))
            del self._references[:-2]
        self.prev = frame.copy()
        self.frames += bool(shift)
        self.revised = shift==0
        return shift,score

    def _match_pixels(self, frame):
        left = _static_rows(self.prev.transpose(1,0,2),frame.transpose(1,0,2),True,tol=.1)
        fixed_right = _static_rows(self.prev.transpose(1,0,2),frame.transpose(1,0,2),False,tol=.1)
        right = frame.shape[1]-fixed_right
        width = right-left
        if width < 80:
            return None
        band = max(32,width//3)
        begin = right-band
        previous = _gray_f(self.prev).T
        current = _gray_f(frame).T
        k = max(1,frame.shape[0]//128)
        template = _col_compress(previous[begin:right],k)
        search = _col_compress(current[left:right],k)
        centered = template-template.mean()
        norm = float(np.sqrt((centered*centered).sum()))
        if norm < 1e-5:
            return None
        scores = []
        for y in range(begin-left+1):
            block = search[y:y+band]
            centered_block = block-block.mean()
            denominator = norm*float(np.sqrt((centered_block*centered_block).sum()))
            score = float((centered*centered_block).sum())/denominator if denominator>1e-6 else -1.
            scores.append(score)
        candidates = []
        # Keep separate peaks: adjacent pixels on the same character are one match.
        for y in sorted(range(len(scores)),key=lambda y:scores[y],reverse=True):
            if scores[y]<.5 or len(candidates)>=20:
                break
            if any(abs(y-other)<4 for other in candidates):
                continue
            candidates.append(y)
        verified = []
        stride = max(1,frame.shape[0]//256)
        for y in candidates:
            shift = begin-(left+y)
            if width-shift < max(48,width//4):
                continue
            a = self.prev[::stride,left+shift:right].astype(np.int16)
            b = frame[::stride,left:right-shift].astype(np.int16)
            error = float(np.abs(a-b).mean())
            verified.append((error,shift,scores[y]))
        verified.sort()
        if not verified or verified[0][0]>2.0:
            return None
        if len(verified)>1 and verified[1][0]-verified[0][0]<.03:
            return None  # indistinguishable repeated columns: never invent a distance
        error,shift,score = verified[0]
        changed = np.flatnonzero(np.abs(self.prev.astype(np.int16)-frame.astype(np.int16)).mean(axis=(1,2))>.5)
        if len(changed):
            self._match_coverage = (int(changed[-1])-int(changed[0])+1)/frame.shape[0]
        return left,right,shift,score

    def _match_table(self, frame):
        """None means insufficient structure; -1 vetoes an unverified match."""
        # Horizontal edges preserve the text and column structure while ignoring
        # a row's uniform hover tint. Static controls above a table contribute no
        # moving edges and must not vote for a zero displacement.
        def edges(image):
            gray = _gray_f(image)
            # CSS hover usually replaces the paper background while leaving
            # text and borders unchanged. Normalize ink contrast first so that
            # a tinted frozen row cannot masquerade as moving columns.
            background = np.median(gray,axis=1,keepdims=True)
            gray = np.clip(np.abs(gray-background)-32,0,48)
            pad = np.pad(gray,((0,0),(2,2)),mode='edge')
            smooth = (pad[:,:-4]+4*pad[:,1:-3]+6*pad[:,2:-2]+4*pad[:,3:-1]+pad[:,4:])/16
            return np.clip(np.diff(smooth,axis=1,append=smooth[:,-1:]),-24,24)
        sampling = max(1,(frame.shape[0]+255)//256)
        a,b = edges(self.prev[::sampling]),edges(frame[::sampling])
        difference = np.abs(a-b)
        rows = np.flatnonzero(difference.mean(axis=1)>.6)
        if len(rows)<8:
            return None
        active = difference[rows].mean(axis=0)>.8
        columns = np.flatnonzero(active)
        if len(columns)<24:
            return None
        left,right = int(columns[0]),int(columns[-1])+1
        guard = min(24,(right-left)//12)
        lo,hi = left+guard,right-guard
        width = hi-lo
        if width<80:
            return None
        rows = rows[::max(1,(len(rows)+95)//96)]
        previous,current = a[rows,lo:hi],b[rows,lo:hi]
        first,last = int(rows[0]*sampling),min(frame.shape[0],int((rows[-1]+1)*sampling))
        self._match_coverage = (last-first)/frame.shape[0]
        # Preserve every pixel row of the column headings during verification.
        # Sparse candidate-search rows can otherwise miss the one stroke that
        # distinguishes two neighboring subject names or numbers.
        source_rows = np.unique(np.r_[np.arange(first,min(first+64,last)),
                                     np.arange(first,last,max(1,(last-first)//128))])
        # Check both directions and zero. A suffix-only template can mistake a
        # backward move by one column for a forward move by the grid period.
        # Compress only the non-moving axis for the candidate search. Keep the
        # existing small numpy package; no FFT/OpenCV runtime is required.
        compression = max(1,len(rows)//16)
        old_coarse = _col_compress(previous.T,compression).T
        new_coarse = _col_compress(current.T,compression).T
        old_energy = np.r_[0.,np.cumsum((old_coarse*old_coarse).sum(axis=0),dtype=np.float64)]
        new_energy = np.r_[0.,np.cumsum((new_coarse*new_coarse).sum(axis=0),dtype=np.float64)]
        maximum = width-max(64,width//3)
        shifts = list(range(-maximum,maximum+1))
        scores = []
        for shift in shifts:
            if shift>=0:
                energy = (old_energy[-1]-old_energy[shift])*new_energy[width-shift]
                product = (old_coarse[:,shift:]*new_coarse[:,:width-shift]).sum()
            else:
                energy = old_energy[width+shift]*(new_energy[-1]-new_energy[-shift])
                product = (old_coarse[:,:width+shift]*new_coarse[:,-shift:]).sum()
            denominator = float(np.sqrt(max(0.,energy)))
            scores.append(float(product)/denominator if denominator>1e-6 else -1.)
        peaks = []
        for index in sorted(range(len(scores)),key=lambda index:scores[index],reverse=True):
            if scores[index]<.65 or len(peaks)>=20:
                break
            if not any(abs(index-other)<4 for other in peaks):
                peaks.append(index)
        verified = []
        for index in peaks:
            shift = shifts[index]
            similarity = scores[index]
            if similarity<.9:
                continue
            old_start,new_start = lo+max(shift,0),lo+max(-shift,0)
            overlap = width-abs(shift)
            old = self.prev[source_rows,old_start:old_start+overlap].astype(np.float32)
            new = frame[source_rows,new_start:new_start+overlap].astype(np.float32)
            # An alpha-blended hover changes both background and text contrast.
            # Fit only a small, uniform per-row color transform; distinct text
            # still has to agree over the complete overlap.
            old -= old.mean(axis=1,keepdims=True)
            new -= new.mean(axis=1,keepdims=True)
            energy = (old*old).sum(axis=1,keepdims=True)
            gain = np.divide((old*new).sum(axis=1,keepdims=True),energy,
                             out=np.ones_like(energy),where=energy>1)
            gain = np.clip(gain,.75,1.3334)
            delta = new-old*gain
            verified.append((float(np.abs(delta).mean()),shift,similarity))
        verified.sort()
        if not verified or verified[0][0]>4.:
            # An analyzed but incompatible table must not fall through to the
            # suffix matcher: repeated grid lines can look locally convincing.
            return left,right,-1,0.
        if len(verified)>1 and verified[1][0]-verified[0][0]<max(.1,verified[0][0]*.15):
            return left,right,0,0.  # repeating cells supply no trustworthy distance
        error,shift,score = verified[0]
        return left,right,max(0,shift),score


class _DividerHandle(QWidget):
    """分隔线由穿透鼠标的选区框绘制，只有中央握柄接收拖动。"""

    W = 20
    H = 36

    def __init__(self, screen, region, frac, owner):
        super().__init__(None)
        self._owner = owner
        self._scr = QRect(screen.geometry())
        self._region = QRect(region).normalized()
        self._frac = frac
        self._dragging = False
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                            | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.refresh_locked()
        self._place(frac)
        C.prepare_capture_window(self)
        self.show()
        self.raise_()
        C.exclude_from_capture(self)       # 分栏线不烙进长图

    def _place(self, frac):
        self._frac = frac
        x = self._region.x() + round(self._region.width() * frac)
        height = min(self.H, self._region.height())
        y = self._region.y() + (self._region.height() - height) // 2
        self.setGeometry(self._scr.left() + x - self.W // 2, self._scr.top() + y, self.W, height)
        halo = self._owner._halo
        if halo is not None:
            halo.divider_x = x
            halo.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        cx = self.width() // 2
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(_HALO_GREEN))
        p.drawRoundedRect(QRectF(self.rect()), 7, 7)
        p.setPen(QPen(QColor("#103d2b"), 1.5))
        for offset in (-3, 0, 3):
            p.drawLine(cx + offset, self.height() // 2 - 6, cx + offset, self.height() // 2 + 6)
        p.end()

    def refresh_locked(self):
        locked = self._owner.divider_locked()
        self.setCursor(Qt.ForbiddenCursor if locked else Qt.SizeHorCursor)
        self.setToolTip("已有拼接内容，分栏位置已固定" if locked else "左右拖动调整分栏位置")

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            if self._owner.divider_locked():
                self._owner.msg.setText("已有拼接内容，分栏线不可再调")
            else:
                self._dragging = True
                self.grabMouse()
            ev.accept()

    def mouseMoveEvent(self, ev):
        if self._dragging:
            gx = ev.globalPosition().toPoint().x()
            frac = (gx - self._scr.left() - self._region.x()) / max(1, self._region.width())
            self._place(min(1 - _MIN_COLUMN_FRACTION, max(_MIN_COLUMN_FRACTION, frac)))
            # 只动视觉，松手才提交；与实际分栏使用相同的 10% 最小宽度。
            ev.accept()

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.LeftButton and self._dragging:
            self.mouseMoveEvent(ev)
            try:
                if not self._owner.commit_divider(self._frac):
                    self._place(self._owner._div)
            finally:
                self._dragging = False
                self.releaseMouse()
                self.refresh_locked()
            ev.accept()

    def event(self, ev):
        if ev.type() == QEvent.UngrabMouse and getattr(self, "_dragging", False):
            self._dragging = False
            self._place(self._owner._div)
        return super().event(ev)

    def closeEvent(self, ev):
        self._dragging = False
        if QWidget.mouseGrabber() is self:
            self.releaseMouse()
        super().closeEvent(ev)
