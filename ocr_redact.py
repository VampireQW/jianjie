# -*- coding: utf-8 -*-
"""简截 JianJie — 截图一键自动脱敏打码引擎（基于 OCR 词框 + 宽容模式匹配 + 智能底色采样）。

返回结构化敏感区域列表，由截图标注层直接转换为可单点选中、拖动、删除、撤销的矢量标注对象。
"""
import math
import re
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

CATEGORY_META = [
    ("phone", "手机号", True),
    ("email", "邮箱", True),
    ("money", "金额", True),
    ("ip", "IP / 地址", True),
    ("idcard", "身份证 / 卡号", True),
    ("secret", "密钥 / Token", True),
]

# 宽容正则（兼容 OCR 可能残留的空格、横杠与全角符号）
_PATTERNS: Dict[str, List[re.Pattern]] = {
    "phone": [
        re.compile(r"(?<!\d)1[3-9]\d[\s\-·一]?\d{4}[\s\-·一]?\d{4}(?!\d)"),
    ],
    "email": [
        re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"),
    ],
    "idcard": [
        re.compile(r"(?<!\d)[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx×](?!\d)"),
        re.compile(r"(?<!\d)\d{4}[\s\-]?\d{4}[\s\-]?\d{4}[\s\-]?\d{4,7}(?!\d)"),
    ],
    "ip": [
        re.compile(r"(?<!\d)(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?::\d{1,5})?(?!\d)"),
    ],
    "money": [
        re.compile(r"[¥￥$€£]\s*\d[\d,，.．]*\d(?:[.．]\d{1,2})?|[¥￥$€£]\s*\d+"),
        re.compile(r"(?<!\d)\d[\d,，]*(?:[.．]\d{1,2})\s*(?:元|万元|RMB|CNY|USD)"),
    ],
    "secret": [
        # 常见云服务 / AI 平台密钥与 JWT / Bearer Token
        re.compile(
            r"(?:"
            r"AQ\.[A-Za-z0-9_\-\.~+/=]{16,}"
            r"|AIza[0-9A-Za-z\-_]{20,}"
            r"|sk-(?:proj-|ant-|live-|test-|or-v1-)?[A-Za-z0-9_\-\.]{10,}"
            r"|(?:pk|rk)_(?:live|test)_[A-Za-z0-9]{16,}"
            r"|gh[pousr]_[A-Za-z0-9]{16,}"
            r"|github_pat_[A-Za-z0-9_]{20,}"
            r"|glpat-[A-Za-z0-9_\-]{16,}"
            r"|A(?:KIA|SIA)[0-9A-Z]{16}"
            r"|LTAI[A-Za-z0-9]{14,}"
            r"|AKID[A-Za-z0-9]{20,}"
            r"|xox[baprs]-[A-Za-z0-9\-]{10,}"
            r"|(?:hf|r8|gsk|csk|sbp|npm|pypi|vercel|cli|sec|nvapi|pplx)[_\-][A-Za-z0-9_\-\.]{14,}"
            r"|eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}(?:\.[A-Za-z0-9_\-]{6,})?"
            r")"
        ),
        re.compile(r"(?i)\bBearer\s+[A-Za-z0-9_\-\.=]{16,}"),
        re.compile(
            r"(?i)(?:ap[il1]\s*[_\-]?\s*key|access\s*[_\-]?\s*key(?:\s*id)?|"
            r"(?:app|client|api|private)?\s*[_\-]?\s*secret(?:\s*key)?|"
            r"(?:auth|access|refresh|api)?\s*[_\-]?\s*token|"
            r"password|passwd|pwd|密钥|秘钥|私钥|密码|口令|令牌|授权码)"
            r"\s*[:=：]\s*[A-Za-z0-9_\-\.\+/=]{6,}"
        ),
    ],
}

_SECRET_LABEL_RE = re.compile(
    r"(?i)(?:ap[il1]\s*[_\-]?\s*key|access\s*[_\-]?\s*key(?:\s*id)?|"
    r"(?:app|client|api|access|private|signing)?\s*[_\-]?\s*secret(?:\s*key)?|"
    r"(?:auth|access|refresh|api|bot|webhook|bearer)?\s*[_\-]?\s*token|"
    r"password|passwd|pwd|private\s*[_\-]?\s*key|"
    r"密钥|秘钥|私钥|密码|口令|令牌|授权码)"
)
_HIGH_ENTROPY_CAND_RE = re.compile(r"(?<![A-Za-z0-9_/\-\\])[A-Za-z0-9][A-Za-z0-9_\-\.]{19,}(?![A-Za-z0-9_/\-\\])")
_HEX_SECRET_RE = re.compile(r"(?<![A-Za-z0-9])[0-9a-fA-F]{32,64}(?![A-Za-z0-9])")
_FILE_EXT_RE = re.compile(r"(?i)\.(?:exe|msi|zip|rar|7z|tar|gz|png|jpe?g|gif|webp|svg|bmp|ico|pdf|docx?|xlsx?|pptx?|txt|md|json|ya?ml|xml|html?|css|jsx?|tsx?|pyw?|java|cpp|hpp|dll|so|dylib|mp4|mov|mkv|mp3|wav|log|db|sqlite)$")
_NON_SECRET_WORDS = {
    "true", "false", "none", "null", "auto", "default", "localhost",
    "enabled", "disabled", "optional", "required", "public", "private",
    "billing", "usage", "spend", "copied", "hidden", "visible",
}


def _shannon_entropy(s: str) -> float:
    if not s:
        return 0.0
    freq: Dict[str, int] = {}
    for ch in s:
        freq[ch] = freq.get(ch, 0) + 1
    n = float(len(s))
    return -sum((c / n) * math.log2(c / n) for c in freq.values())


def _is_high_entropy_secret(token: str) -> bool:
    """识别无固定前缀的高熵随机密钥/Token（排除普通驼峰标识符、版本号与常见文件名）。"""
    if len(token) < 20 or _FILE_EXT_RE.search(token):
        return False
    # 排除纯日期/版本号形态
    if re.fullmatch(r"v?\d+(?:[\.\-_]\d+)+(?:-[A-Za-z0-9\.]+)?", token, re.I):
        return False
    has_up = any("A" <= c <= "Z" for c in token)
    has_lo = any("a" <= c <= "z" for c in token)
    has_dg = any("0" <= c <= "9" for c in token)
    if (int(has_up) + int(has_lo) + int(has_dg)) < 3:
        return False
    return _shannon_entropy(token) >= 3.5


def contains_secret_text(text: str) -> bool:
    """Reuse the screenshot engine's credential patterns without OCR or image processing."""
    return any(pattern.search(text) for pattern in _PATTERNS["secret"]) or any(
        _is_high_entropy_secret(match.group()) for match in _HIGH_ENTROPY_CAND_RE.finditer(text)
    )


def _looks_like_form_secret_value(text: str) -> bool:
    """判断位于密钥标签右侧同一行独立输入框内的文本是否像密钥/口令值。"""
    s = (text or "").strip()
    if len(s) < 6:
        return False
    # 含中文字符的大多是界面提示或按钮（如“显示”“留空=跟随系统代理”）
    if re.search(r"[\u4e00-\u9fff]", s):
        return False
    if " " in s:
        return False
    if s.lower().strip("()[]") in _NON_SECRET_WORDS:
        return False
    if _FILE_EXT_RE.search(s):
        return False
    # 排除纯短数字/小数（如余额 7.91、汇率 7.25）
    if re.fullmatch(r"[+\-]?\d+(?:\.\d+)?%?", s) and len(s) < 10:
        return False
    return bool(re.search(r"[A-Za-z0-9]", s))

_CAT_LABELS = {k: name for k, name, _ in CATEGORY_META}


def _char_weight(ch: str) -> float:
    """估算单字符在行内的相对视觉宽度（中文约 1.85，窄符号约 0.55，英文数字约 1.0）。"""
    o = ord(ch)
    if 0x4E00 <= o <= 0x9FFF or 0x3000 <= o <= 0x303F or 0xFF00 <= o <= 0xFFEF:
        return 1.85
    if ch in "ilI1.,:;'|!()[] ":
        return 0.58
    if ch in "mwMW@#%":
        return 1.25
    return 1.0


def _subbox_for_span(line: dict, start: int, end: int) -> Tuple[float, float, float, float]:
    """根据字符起止偏移精确映射到像素矩形：优先聚合命中的 word 框，单长串按视觉宽度切分。"""
    text = line.get("text", "")
    words = line.get("words") or []
    lx, ly, lw, lh = float(line["x"]), float(line["y"]), float(line["w"]), float(line["h"])
    if not text or lw <= 0:
        return lx, ly, lw, lh

    # 若 words 恰好可逐词对齐文本，则取精确命中词的并集框
    if len(words) >= 2:
        cursor = 0
        hit_words = []
        matched_all = True
        for w in words:
            wt = w.get("text", "")
            pos = text.find(wt, cursor)
            if pos < 0:
                matched_all = False
                break
            w_end = pos + len(wt)
            cursor = w_end
            if w_end > start and pos < end:
                # 若命中只是词内一小段，按词内宽度切分
                if start > pos or end < w_end:
                    s_in = max(0, start - pos)
                    e_in = min(len(wt), end - pos)
                    weights = [_char_weight(c) for c in wt]
                    tot = sum(weights) or 1.0
                    rx1 = w["x"] + w["w"] * (sum(weights[:s_in]) / tot)
                    rx2 = w["x"] + w["w"] * (sum(weights[:e_in]) / tot)
                    hit_words.append((rx1, w["y"], rx2, w["y"] + w["h"]))
                else:
                    hit_words.append((w["x"], w["y"], w["x"] + w["w"], w["y"] + w["h"]))
        if matched_all and hit_words:
            x1 = min(b[0] for b in hit_words)
            y1 = min(b[1] for b in hit_words)
            x2 = max(b[2] for b in hit_words)
            y2 = max(b[3] for b in hit_words)
            return x1, y1, max(4.0, x2 - x1), max(4.0, y2 - y1)

    weights = [_char_weight(c) for c in text]
    tot = sum(weights) or 1.0
    x1 = lx + lw * (sum(weights[:start]) / tot)
    x2 = lx + lw * (sum(weights[:end]) / tot)
    return x1, ly, max(6.0, x2 - x1), lh


def sample_surrounding_color(pil_img: Image.Image, box: Tuple[int, int, int, int]) -> str:
    """采样矩形外圈 2~4px 像素的中位数 RGB，实现“智能周边底色无缝抹除”。"""
    arr = np.asarray(pil_img.convert("RGB"), dtype=np.uint8)
    ih, iw = arr.shape[:2]
    x, y, w, h = box
    x1 = max(0, min(iw - 1, int(x)))
    y1 = max(0, min(ih - 1, int(y)))
    x2 = max(x1 + 1, min(iw, int(x + w)))
    y2 = max(y1 + 1, min(ih, int(y + h)))
    samples = []
    # Top strip
    if y1 >= 2:
        samples.append(arr[max(0, y1 - 4):y1 - 1, x1:x2].reshape(-1, 3))
    # Bottom strip
    if y2 + 2 <= ih:
        samples.append(arr[y2 + 1:min(ih, y2 + 4), x1:x2].reshape(-1, 3))
    # Left & right strips
    if x1 >= 2:
        samples.append(arr[y1:y2, max(0, x1 - 4):x1 - 1].reshape(-1, 3))
    if x2 + 2 <= iw:
        samples.append(arr[y1:y2, x2 + 1:min(iw, x2 + 4)].reshape(-1, 3))
    if not samples:
        med = np.median(arr[y1:y2, x1:x2].reshape(-1, 3), axis=0)
    else:
        ring = np.concatenate([s for s in samples if len(s)], axis=0)
        med = np.median(ring, axis=0) if len(ring) else np.array([255, 255, 255])
    r, g, b = int(round(med[0])), int(round(med[1])), int(round(med[2]))
    return f"#{r:02x}{g:02x}{b:02x}"


def _expand_secret_box_along_ink(
    pil_img: Image.Image,
    rect: Tuple[int, int, int, int],
) -> Tuple[int, int, int, int]:
    """对命中的密钥框沿左右连续文字墨迹自动续扩（修复超长 API Key 被 OCR 截断尾段或半切字符的问题）。

    仅在无空格连续字符间距内延伸，遇到空白间隙或输入框竖边框线立即停止，避免误扩到右侧按钮/标签。
    """
    gray = np.asarray(pil_img.convert("L"), dtype=np.int16)
    ih, iw = gray.shape
    x, y, w, h = rect
    x1 = max(0, min(iw - 1, int(x)))
    y1 = max(0, min(ih - 1, int(y)))
    x2 = max(x1 + 1, min(iw, int(x + w)))
    y2 = max(y1 + 1, min(ih, int(y + h)))
    if x2 - x1 < 8 or y2 - y1 < 6:
        return rect

    # 文本区域内 70%+ 为背景像素，用中位数直接拿到输入框真实底色（不受外圈灰框干扰）
    inner_y1 = min(y2 - 1, y1 + max(1, int(round((y2 - y1) * 0.14))))
    inner_y2 = max(inner_y1 + 1, y2 - max(1, int(round((y2 - y1) * 0.14))))
    bg = float(np.median(gray[inner_y1:inner_y2, x1:x2]))

    band_h = inner_y2 - inner_y1
    ext_y1 = max(0, y1 - 3)
    ext_y2 = min(ih, y2 + 3)
    ext_h = max(1, ext_y2 - ext_y1)

    # 判断某一像素列是否属于连续字符墨迹（排除贯通上下的输入框/表格竖边框线）
    ink_thr = 34.0
    max_gap = max(7, int(round((y2 - y1) * 0.45)))

    def col_state(col_x: int) -> str:
        col_in = np.abs(gray[inner_y1:inner_y2, col_x] - bg) >= ink_thr
        cnt_in = int(col_in.sum())
        if cnt_in == 0:
            return "empty"
        col_ext = np.abs(gray[ext_y1:ext_y2, col_x] - bg) >= ink_thr
        # 若整列从框上外沿贯通到框下外沿几乎全暗/全亮，则是输入框或表格的竖边框线，必须立即停扩
        if int(col_ext.sum()) >= ext_h * 0.80 and ext_h >= band_h + 4:
            return "border"
        return "ink"

    # 向右续扩（处理超长密钥尾段漏检/半切）
    max_right = min(iw - 1, x2 + max(160, int(w * 0.9)))
    new_x2 = x2
    gap = 0
    for cx in range(x2, max_right):
        st = col_state(cx)
        if st == "border":
            break
        if st == "ink":
            new_x2 = cx + 1
            gap = 0
        else:
            gap += 1
            if gap > max_gap:
                break

    # 向左轻度续扩（修复首字符贴边半切）
    max_left = max(0, x1 - max(48, int(w * 0.3)))
    new_x1 = x1
    gap = 0
    for cx in range(x1 - 1, max_left - 1, -1):
        st = col_state(cx)
        if st == "border":
            break
        if st == "ink":
            new_x1 = cx
            gap = 0
        else:
            gap += 1
            if gap > max_gap:
                break

    # 若发生续扩，在扩展端补 2px 安全余量（且不压到边框线）
    if new_x2 > x2 and new_x2 + 2 <= iw and col_state(min(iw - 1, new_x2)) != "border":
        new_x2 = min(iw, new_x2 + 2)
    if new_x1 < x1 and new_x1 >= 2 and col_state(max(0, new_x1 - 1)) != "border":
        new_x1 = max(0, new_x1 - 2)
    return (new_x1, y1, max(4, new_x2 - new_x1), max(4, y2 - y1))


def _boxes_overlap(a, b, tol=2.0) -> bool:
    ax1, ay1, aw, ah = a
    bx1, by1, bw, bh = b
    return ax1 < bx1 + bw + tol and bx1 < ax1 + aw + tol and ay1 < by1 + bh + tol and by1 < ay1 + ah + tol


def detect_sensitive_regions(
    ocr_result: dict,
    pil_img: Optional[Image.Image] = None,
    categories: Optional[List[str]] = None,
    custom_words: Optional[List[str]] = None,
    pad: int = 3,
) -> List[dict]:
    """从 OCR 识别结果中检测所有敏感区域，返回像素级脱敏框列表。"""
    active = set(categories if categories is not None else [k for k, _, d in CATEGORY_META if d])
    img_w = pil_img.width if pil_img is not None else 10000
    img_h = pil_img.height if pil_img is not None else 10000
    raw_hits = []

    lines = ocr_result.get("lines") or []
    for line in lines:
        text = line.get("text", "")
        if not text:
            continue
        for cat in active:
            for pat in _PATTERNS.get(cat, []):
                for m in pat.finditer(text):
                    s, e = m.start(), m.end()
                    # 对 secret 类 key=value / Bearer token 仅遮挡值段
                    if cat == "secret":
                        g0 = m.group(0)
                        if any(ch in g0 for ch in (":", "=", "：")):
                            sep = re.search(r"[:=：]\s*", g0)
                            if sep:
                                s = m.start() + sep.end()
                        elif g0.lower().startswith("bearer "):
                            sep = re.search(r"(?i)^bearer\s+", g0)
                            if sep:
                                s = m.start() + sep.end()
                        # 若整行本身就是一条无空格的长密钥串，直接整行覆盖，避免按估算宽度切半尾字符
                        stripped = text.strip()
                        if " " not in stripped and (e - s) >= len(stripped) * 0.6:
                            s, e = 0, len(text)
                    bx, by, bw, bh = _subbox_for_span(line, s, e)
                    raw_hits.append({
                        "category": cat,
                        "label": _CAT_LABELS.get(cat, cat),
                        "text": text[s:e],
                        "box": (bx, by, bw, bh),
                    })
        # 通用高熵密钥与 32~64 位十六进制密钥兜底（覆盖无固定前缀的 API Key / Token）
        if "secret" in active:
            for m in _HIGH_ENTROPY_CAND_RE.finditer(text):
                if _is_high_entropy_secret(m.group(0)):
                    bx, by, bw, bh = _subbox_for_span(line, m.start(), m.end())
                    raw_hits.append({
                        "category": "secret",
                        "label": _CAT_LABELS["secret"],
                        "text": m.group(0),
                        "box": (bx, by, bw, bh),
                    })
            for m in _HEX_SECRET_RE.finditer(text):
                tok = m.group(0)
                if any(c.isdigit() for c in tok) and any(c.isalpha() for c in tok) and _shannon_entropy(tok) >= 3.0:
                    bx, by, bw, bh = _subbox_for_span(line, m.start(), m.end())
                    raw_hits.append({
                        "category": "secret",
                        "label": _CAT_LABELS["secret"],
                        "text": tok,
                        "box": (bx, by, bw, bh),
                    })
        for cw in (custom_words or []):
            term = cw.strip()
            if not term:
                continue
            for m in re.finditer(re.escape(term), text, re.I):
                bx, by, bw, bh = _subbox_for_span(line, m.start(), m.end())
                raw_hits.append({
                    "category": "custom",
                    "label": "自定义词",
                    "text": m.group(0),
                    "box": (bx, by, bw, bh),
                })

    # 表单同行跨框配对：左侧为“API Key / Secret / Token / 密码”标签、右侧独立输入框为值时自动脱敏右侧值
    if "secret" in active and len(lines) >= 2:
        for lbl in lines:
            ltxt = (lbl.get("text") or "").strip()
            if not ltxt or not _SECRET_LABEL_RE.search(ltxt):
                continue
            lx, ly, lw, lh = float(lbl["x"]), float(lbl["y"]), float(lbl["w"]), float(lbl["h"])
            lcy = ly + lh / 2.0
            lx2 = lx + lw
            right_cands = []
            for cand in lines:
                if cand is lbl:
                    continue
                ctxt = (cand.get("text") or "").strip()
                cx, cy, cw, ch = float(cand["x"]), float(cand["y"]), float(cand["w"]), float(cand["h"])
                ccy = cy + ch / 2.0
                if cx < lx2 - 6.0:
                    continue
                if abs(ccy - lcy) > max(lh, ch) * 1.15:
                    continue
                if _looks_like_form_secret_value(ctxt):
                    right_cands.append((cx, cand))
            if right_cands:
                right_cands.sort(key=lambda pair: pair[0])
                # 合并同一输入框内可能被 OCR 拆成多段的相邻 ASCII 密钥片段
                chosen = [right_cands[0][1]]
                last_x2 = float(chosen[0]["x"]) + float(chosen[0]["w"])
                for cx, cand in right_cands[1:]:
                    if cx - last_x2 <= max(24.0, lh * 1.4):
                        chosen.append(cand)
                        last_x2 = max(last_x2, cx + float(cand["w"]))
                    else:
                        break
                x1_u = min(float(c["x"]) for c in chosen)
                y1_u = min(float(c["y"]) for c in chosen)
                x2_u = max(float(c["x"]) + float(c["w"]) for c in chosen)
                y2_u = max(float(c["y"]) + float(c["h"]) for c in chosen)
                raw_hits.append({
                    "category": "secret",
                    "label": _CAT_LABELS["secret"],
                    "text": "".join((c.get("text") or "").strip() for c in chosen),
                    "box": (x1_u, y1_u, max(4.0, x2_u - x1_u), max(4.0, y2_u - y1_u)),
                })

    # 合并高度重叠的重复命中（例如手机号被当成长数字重复命中）
    merged: List[dict] = []
    for h in sorted(raw_hits, key=lambda x: (x["box"][1], x["box"][0], -x["box"][2])):
        bx, by, bw, bh = h["box"]
        x1 = max(0, int(round(bx - pad)))
        y1 = max(0, int(round(by - pad)))
        x2 = min(img_w, int(round(bx + bw + pad)))
        y2 = min(img_h, int(round(by + bh + pad)))
        rect = (x1, y1, max(4, x2 - x1), max(4, y2 - y1))
        if pil_img is not None and h["category"] == "secret":
            rect = _expand_secret_box_along_ink(pil_img, rect)
        dup = False
        for ex in merged:
            if _boxes_overlap(rect, ex["rect"], tol=-2):
                # Merge to wider bounding box
                ex1, ey1, ew, eh = ex["rect"]
                nx1, ny1 = min(ex1, rect[0]), min(ey1, rect[1])
                nx2, ny2 = max(ex1 + ew, rect[0] + rect[2]), max(ey1 + eh, rect[1] + rect[3])
                ex["rect"] = (nx1, ny1, nx2 - nx1, ny2 - ny1)
                dup = True
                break
        if not dup:
            bg = sample_surrounding_color(pil_img, rect) if pil_img is not None else "#ffffff"
            merged.append({
                "category": h["category"],
                "label": h["label"],
                "text": h["text"],
                "rect": rect,
                "bg": bg,
            })
    return merged
