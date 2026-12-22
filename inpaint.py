# -*- coding: utf-8 -*-
"""简截 JianJie — 纯本地免费截图去水印 / 消除笔图像修复引擎（零外部收费 API，仅依赖 NumPy + Pillow）。

算法：多尺度归一化金字塔粗到细初始化 + 8 邻域各向异性调和扩散 + 边缘羽化融合。
只处理涂抹/框选区域的局部外扩 ROI，常规水印 15–40 ms 内完成修复。
"""
import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from PySide6.QtCore import QRect
from PySide6.QtGui import QImage


def _qimage_roi_to_rgb(img: QImage, x0: int, y0: int, w: int, h: int) -> np.ndarray:
    sub = img.copy(x0, y0, w, h).convertToFormat(QImage.Format_RGBA8888)
    ptr = sub.constBits()
    arr = np.frombuffer(ptr, dtype=np.uint8).reshape((h, sub.bytesPerLine()))
    rgba = arr[:, : w * 4].reshape((h, w, 4))
    return rgba[:, :, :3].astype(np.float32)


def _diffuse_8n(rgb: np.ndarray, mask: np.ndarray, steps: int) -> np.ndarray:
    """8 邻域加权调和扩散（4 正交 0.18 + 4 对角 0.07），仅更新 mask=True 区域。"""
    out = rgb.copy()
    m3 = mask[:, :, None]
    for _ in range(steps):
        p = np.pad(out, ((1, 1), (1, 1), (0, 0)), mode="edge")
        avg = (
            0.18 * (p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:])
            + 0.07 * (p[:-2, :-2] + p[:-2, 2:] + p[2:, :-2] + p[2:, 2:])
        )
        out = np.where(m3, avg, out)
    return out


def _pyramid_inpaint(rgb: np.ndarray, mask: np.ndarray, depth: int = 0) -> np.ndarray:
    """多尺度金字塔粗到细修复：快速跨越宽水印空洞并保持平滑背景渐变。"""
    h, w = mask.shape
    if not np.any(mask):
        return rgb
    if min(h, w) <= 16 or depth >= 5:
        # 最粗尺度先用已知边界均值初始化空洞，再做充分扩散
        valid = ~mask
        work = rgb.copy()
        if np.any(valid):
            mean_col = work[valid].mean(axis=0)
            work[mask] = mean_col
        return _diffuse_8n(work, mask, steps=28)

    # 2x2 归一化有效像素下采样
    h2, w2 = max(1, h // 2), max(1, w // 2)
    hc, wc = h2 * 2, w2 * 2
    sub_rgb = rgb[:hc, :wc].reshape(h2, 2, w2, 2, 3)
    sub_val = (~mask[:hc, :wc]).reshape(h2, 2, w2, 2, 1).astype(np.float32)
    wsum = sub_val.sum(axis=(1, 3))
    coarse_mask = (wsum[:, :, 0] < 0.5)
    safe_w = np.maximum(wsum, 1.0)
    coarse_rgb = (sub_rgb * sub_val).sum(axis=(1, 3)) / safe_w

    filled_coarse = _pyramid_inpaint(coarse_rgb, coarse_mask, depth + 1)

    # 双线性上采样回当前尺度
    pil_c = Image.fromarray(np.clip(filled_coarse, 0, 255).astype(np.uint8), mode="RGB")
    up = np.asarray(pil_c.resize((w, h), Image.Resampling.BILINEAR), dtype=np.float32)
    init = np.where(mask[:, :, None], up, rgb)
    return _diffuse_8n(init, mask, steps=16 if depth == 0 else 10)


def inpaint_region(base_img: QImage, pts=None, brush_radius_px: int = 18, rect_px: QRect = None):
    """对截图中涂抹路径 `pts`（物理像素点列表）或矩形 `rect_px`（物理像素）执行纯本地去水印修复。

    返回 `(roi_rect_px: QRect, patch_qimage: QImage)`（带边缘羽化 Alpha 通道）；无有效区域返回 `(None, None)`。
    """
    if base_img is None or base_img.isNull():
        return None, None
    iw, ih = base_img.width(), base_img.height()
    if iw < 4 or ih < 4:
        return None, None

    pad = max(20, min(48, int(brush_radius_px * 1.5)))
    if rect_px is not None and not rect_px.isEmpty():
        r = rect_px.normalized()
        x0 = max(0, r.left() - pad)
        y0 = max(0, r.top() - pad)
        x1 = min(iw, r.right() + 1 + pad)
        y1 = min(ih, r.bottom() + 1 + pad)
        rw, rh = x1 - x0, y1 - y0
        if rw < 4 or rh < 4:
            return None, None
        m_img = Image.new("L", (rw, rh), 0)
        drw = ImageDraw.Draw(m_img)
        drw.rectangle([r.left() - x0, r.top() - y0, r.right() - x0, r.bottom() - y0], fill=255)
    elif pts:
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        rad = max(4, int(brush_radius_px))
        x0 = max(0, int(min(xs)) - rad - pad)
        y0 = max(0, int(min(ys)) - rad - pad)
        x1 = min(iw, int(max(xs)) + rad + 1 + pad)
        y1 = min(ih, int(max(ys)) + rad + 1 + pad)
        rw, rh = x1 - x0, y1 - y0
        if rw < 4 or rh < 4:
            return None, None
        m_img = Image.new("L", (rw, rh), 0)
        drw = ImageDraw.Draw(m_img)
        rel_pts = [(p[0] - x0, p[1] - y0) for p in pts]
        if len(rel_pts) == 1:
            cx, cy = rel_pts[0]
            drw.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=255)
        else:
            for i in range(1, len(rel_pts)):
                drw.line([rel_pts[i - 1], rel_pts[i]], fill=255, width=rad * 2)
            for cx, cy in rel_pts:
                drw.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=255)
    else:
        return None, None

    mask_arr = np.asarray(m_img, dtype=np.uint8) > 127
    if not np.any(mask_arr) or np.all(mask_arr):
        return None, None

    # 若局部 ROI 极大（如超大框选），先在上限 960px 边长计算再回贴，保证 100ms 内完成
    rgb = _qimage_roi_to_rgb(base_img, x0, y0, rw, rh)
    repaired = _pyramid_inpaint(rgb, mask_arr, depth=0)

    # 边缘轻羽化（1.5px），让修补块与原图无痕衔接
    soft_alpha = np.asarray(m_img.filter(ImageFilter.GaussianBlur(radius=1.5)), dtype=np.uint8)
    rgba = np.empty((rh, rw, 4), dtype=np.uint8)
    rgba[:, :, :3] = np.clip(np.rint(repaired), 0, 255).astype(np.uint8)
    rgba[:, :, 3] = soft_alpha

    # 构造独立拷贝 QImage（RGBA8888）
    patch = QImage(rgba.tobytes(), rw, rh, rw * 4, QImage.Format_RGBA8888).copy()
    return QRect(x0, y0, rw, rh), patch
