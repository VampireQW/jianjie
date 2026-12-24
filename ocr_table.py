# -*- coding: utf-8 -*-
"""简截 JianJie — 截图一键提取 Excel / Markdown 表格（纯 NumPy 行列结构还原 + R339 预览微调窗）。

- 零 OpenCV 依赖：基于 NumPy 灰度投影检测表格竖线 + X/Y 空间聚类，精准保留空单元格；
- 支持双击微调单元格、一键复制为 Excel（TSV，Ctrl+V 自动分格）、复制 Markdown、导出真 .xlsx 文件。
"""
import os
import re
import tempfile
import zipfile
from typing import Callable, List, Optional, Tuple


def _xml_escape(s: str) -> str:
    return (
        (s or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps


def _detect_grid_lines(pil_img: Image.Image, axis: int) -> List[float]:
    """用纯 NumPy 边缘投影检测清晰表格线坐标（axis=1 为竖线 X，axis=0 为横线 Y，同时适配浅色与深色表格）。"""
    gray = np.asarray(pil_img.convert("L"), dtype=np.int16)
    h, w = gray.shape
    if h < 40 or w < 60:
        return []
    diff = np.abs(np.diff(gray, axis=axis))
    ratio = (diff >= 14).astype(np.float32).mean(axis=1 - axis)
    limit = w if axis == 1 else h
    cand = np.where(ratio >= 0.42)[0]
    if len(cand) == 0:
        return []
    merge_gap = 6 if max(h, w) >= 1600 else 4
    lines = []
    group = [int(cand[0])]
    for pos in cand[1:]:
        if int(pos) - group[-1] <= merge_gap:
            group.append(int(pos))
        else:
            lines.append(float(sum(group)) / len(group))
            group = [int(pos)]
    lines.append(float(sum(group)) / len(group))
    margin = 6 if limit >= 120 else 4
    return [p for p in lines if margin < p < limit - margin]


def _detect_vertical_lines(pil_img: Image.Image) -> List[float]:
    """用纯 NumPy 垂直投影检测清晰表格竖线 X 坐标（抗噪且零三方库）。"""
    return _detect_grid_lines(pil_img, axis=1)


def _detect_horizontal_lines(pil_img: Image.Image) -> List[float]:
    """用纯 NumPy 水平投影检测清晰表格横线 Y 坐标（防止多行单元格被拆成多行）。"""
    return _detect_grid_lines(pil_img, axis=0)


def _normalize_cell_text(text: str) -> str:
    """轻度清洗明显 OCR 符号误差（如数字间的全角逗号/句号与全角百分号）。"""
    s = (text or "").strip()
    if not s:
        return ""
    s = s.replace("％", "%").replace("．", ".")
    # 若整体是带全角逗号的小数形式（如 95，4% 或 128，50），恢复半角小数点
    if re.fullmatch(r"[+\-]?\d+，\d{1,2}%?", s):
        s = s.replace("，", ".")
    return s


def _needs_space(left: str, right: str) -> bool:
    """中英文混排拼接策略：仅在两侧均为 ASCII 字符时补空格，避免中文之间插入多余空格。"""
    if not left or not right:
        return False
    return ord(left[-1]) <= 127 and ord(right[0]) <= 127


def _join_cell_items(items: List[dict]) -> str:
    """把同一单元格内的多个 OCR 文本框按阅读顺序合并（自动识别软换行与真实段落空行）。"""
    if not items:
        return ""
    ordered = sorted(items, key=lambda a: (a["y"], a["x"]))
    visual_lines = []
    for it in ordered:
        cy = it["y"] + it["h"] / 2.0
        tol = max(8.0, it["h"] * 0.65)
        if not visual_lines or abs(cy - visual_lines[-1]["cy"]) > tol:
            visual_lines.append({
                "cy": cy,
                "y0": it["y"],
                "y1": it["y"] + it["h"],
                "h": max(1.0, it["h"]),
                "items": [it],
            })
        else:
            vl = visual_lines[-1]
            vl["items"].append(it)
            vl["y0"] = min(vl["y0"], it["y"])
            vl["y1"] = max(vl["y1"], it["y"] + it["h"])
            vl["h"] = max(vl["h"], it["h"])
            vl["cy"] = sum(x["y"] + x["h"] / 2.0 for x in vl["items"]) / len(vl["items"])

    parts: List[str] = []
    for idx, vl in enumerate(visual_lines):
        vl["items"].sort(key=lambda a: a["x"])
        line_str = ""
        for it in vl["items"]:
            val = _normalize_cell_text(it.get("text", ""))
            if not val:
                continue
            if not line_str:
                line_str = val
            else:
                line_str += (" " if _needs_space(line_str, val) else "") + val
        if not line_str:
            continue
        if not parts:
            parts.append(line_str)
        else:
            prev_vl = visual_lines[idx - 1]
            gap = vl["y0"] - prev_vl["y1"]
            para_thr = max(12.0, min(vl["h"], prev_vl["h"]) * 0.85)
            if gap > para_thr:
                parts.append("\n" + line_str)
            else:
                prev_txt = parts[-1]
                parts.append((" " if _needs_space(prev_txt, line_str) else "") + line_str)
    return "".join(parts).strip()


def _recover_missed_cells(
    pil_img: Image.Image,
    row_bounds: List[Tuple[float, float]],
    col_bounds: List[Tuple[float, float]],
    grid_items: List[List[List[dict]]],
    ocr_fn: Callable[[str], dict],
) -> None:
    """对有框线表格中主识别遗漏但存在明显前景墨迹的单元格（如紧贴竖线的单字序号 1~9）做单次拼图补扫。"""
    rgb_img = pil_img.convert("RGB")
    gray = np.asarray(rgb_img.convert("L"), dtype=np.int16)
    nrows, ncols = len(row_bounds), len(col_bounds)
    row_has = [any(grid_items[r][c] for c in range(ncols)) for r in range(nrows)]
    col_has = [any(grid_items[r][c] for r in range(nrows)) for c in range(ncols)]

    missed = []
    for ri, (y0, y1) in enumerate(row_bounds):
        for ci, (x0, x1) in enumerate(col_bounds):
            if grid_items[ri][ci]:
                continue
            # 仅对所属行或所属列已有文本的单元格检测墨迹，避免表外留白杂点误触发
            if not (row_has[ri] or col_has[ci]):
                continue
            cw_cell, ch_cell = x1 - x0, y1 - y0
            mx = min(8, max(3, int(round(cw_cell * 0.04))))
            my = min(6, max(2, int(round(ch_cell * 0.06))))
            ix0, ix1 = int(round(x0)) + mx, int(round(x1)) - mx
            iy0, iy1 = int(round(y0)) + my, int(round(y1)) - my
            if ix1 - ix0 < 4 or iy1 - iy0 < 6:
                continue
            patch = gray[iy0:iy1, ix0:ix1]
            bg = float(np.median(patch))
            ink = np.abs(patch - bg) >= 42
            ink_cnt = int(ink.sum())
            if ink_cnt < 6 or ink_cnt > patch.size * 0.85:
                continue
            ys, xs = np.where(ink)
            if int(ys.max() - ys.min()) + 1 < 5:
                continue
            bx0 = max(ix0, ix0 + int(xs.min()) - 3)
            bx1 = min(ix1, ix0 + int(xs.max()) + 4)
            by0 = max(iy0, iy0 + int(ys.min()) - 2)
            by1 = min(iy1, iy0 + int(ys.max()) + 3)
            missed.append((ri, ci, (bx0, by0, bx1, by1), bg))
            if len(missed) >= 60:
                break
        if len(missed) >= 60:
            break

    if not missed:
        return

    target_h = 30
    pad_x, pad_y = 20, 14
    try:
        font = ImageFont.truetype(r"C:\Windows\Fonts\arial.ttf", 28)
    except Exception:
        font = ImageFont.load_default()
    dummy_draw = ImageDraw.Draw(Image.new("RGB", (10, 10)))

    strips = []
    max_w = 240
    total_h = pad_y
    for idx, (ri, ci, (bx0, by0, bx1, by1), bg) in enumerate(missed):
        crop = rgb_img.crop((bx0, by0, bx1, by1))
        if bg < 128.0:
            crop = ImageOps.invert(crop)
            bg_light = 255.0 - bg
        else:
            bg_light = bg
        # 将偏灰底色拉平至纯白，消除贴图边界阴影干扰检测器
        if 150.0 <= bg_light < 248.0:
            arr_c = np.asarray(crop, dtype=np.float32)
            arr_c = np.clip(arr_c * (255.0 / bg_light), 0.0, 255.0).astype(np.uint8)
            crop = Image.fromarray(arr_c)
        ch0, cw0 = max(1, by1 - by0), max(1, bx1 - bx0)
        sc = min(3.0, max(1.0, target_h / ch0))
        cw, ch = max(1, round(cw0 * sc)), max(1, round(ch0 * sc))
        crop = crop.resize((cw, ch), Image.Resampling.BICUBIC)
        ltag = f"A{idx:02d}["
        rtag = "]"
        lb = dummy_draw.textbbox((0, 0), ltag, font=font)
        rb = dummy_draw.textbbox((0, 0), rtag, font=font)
        lw = lb[2] - lb[0]
        rw = rb[2] - rb[0]
        row_h = max(ch + 4, lb[3] - lb[1] + 6, 36)
        strips.append((idx, ri, ci, crop, ltag, rtag, lw, lb[1], total_h, total_h + row_h))
        max_w = max(max_w, pad_x * 2 + lw + cw + rw + 12)
        total_h += row_h + pad_y

    sheet = Image.new("RGB", (max_w, total_h), (255, 255, 255))
    draw = ImageDraw.Draw(sheet)
    for idx, ri, ci, crop, ltag, rtag, lw, ltop, sy0, sy1 in strips:
        row_h = sy1 - sy0
        ty = sy0 + (row_h - 28) // 2 - ltop // 2
        draw.text((pad_x, ty), ltag, fill=(15, 15, 15), font=font)
        cx0 = pad_x + lw + 3
        sheet.paste(crop, (cx0, sy0 + (row_h - crop.height) // 2))
        draw.text((cx0 + crop.width + 3, ty), rtag, fill=(15, 15, 15), font=font)

    fd, tmp_s = tempfile.mkstemp(prefix="jj_tbl_rec_", suffix=".png")
    os.close(fd)
    try:
        sheet.save(tmp_s, "PNG")
        res2 = ocr_fn(tmp_s) or {}
    except Exception:
        return
    finally:
        try:
            os.remove(tmp_s)
        except OSError:
            pass

    if not res2.get("ok"):
        return
    for ln in res2.get("lines") or []:
        txt = (ln.get("text") or "").strip()
        if not txt:
            continue
        cy = float(ln["y"]) + float(ln["h"]) / 2.0
        m = re.search(r"A[0-9Oo]{2}\s*[\[\(【]?\s*(.*?)\s*[\]\)】]?$", txt)
        val = (m.group(1) if m else txt).strip()
        if not val:
            continue
        for idx, ri, ci, *_rest, sy0, sy1 in strips:
            if sy0 - pad_y <= cy <= sy1 + pad_y:
                grid_items[ri][ci].append({"text": val, "x": 0.0, "y": 0.0, "w": 10.0, "h": 10.0})
                break


def extract_table_grid(
    ocr_result: dict,
    pil_img: Optional[Image.Image] = None,
    ocr_fn: Optional[Callable[[str], dict]] = None,
) -> List[List[str]]:
    """把 OCR 词/行框还原为二维表格数组（结合横竖线保留多行单元格与空单元格，不错列不裂行）。"""
    vlines = _detect_vertical_lines(pil_img) if pil_img is not None else []
    hlines = _detect_horizontal_lines(pil_img) if pil_img is not None else []

    # 1. 收集所有最小语义块（优先使用词框再按同行近距合并；若跨竖线或大间距则拆分）
    tokens = []
    for ln in ocr_result.get("lines") or []:
        words = ln.get("words") or []
        if len(words) >= 2:
            ws = sorted(words, key=lambda a: a["x"])
            avg_h = sum(w["h"] for w in ws) / len(ws)
            gap_thr = max(16.0, avg_h * 1.15)
            cur = dict(ws[0])
            for w in ws[1:]:
                cur_x2 = cur["x"] + cur["w"]
                crosses_vline = any(cur_x2 - 2.0 <= vx <= w["x"] + 2.0 for vx in vlines)
                if crosses_vline or (w["x"] - cur_x2 > gap_thr):
                    tokens.append(cur)
                    cur = dict(w)
                else:
                    nx2 = max(cur_x2, w["x"] + w["w"])
                    ny1 = min(cur["y"], w["y"])
                    ny2 = max(cur["y"] + cur["h"], w["y"] + w["h"])
                    sep = " " if _needs_space(cur.get("text", ""), w.get("text", "")) else ""
                    cur = {
                        "text": cur["text"] + sep + w["text"],
                        "x": cur["x"],
                        "y": ny1,
                        "w": nx2 - cur["x"],
                        "h": ny2 - ny1,
                    }
            tokens.append(cur)
        else:
            txt = (ln.get("text") or "").strip()
            if txt:
                tokens.append({
                    "text": txt,
                    "x": float(ln["x"]),
                    "y": float(ln["y"]),
                    "w": float(ln["w"]),
                    "h": float(ln["h"]),
                })

    if not tokens:
        return []

    for t in tokens:
        t["cx"] = t["x"] + t["w"] / 2.0
        t["cy"] = t["y"] + t["h"] / 2.0
    tokens.sort(key=lambda a: (a["cy"], a["x"]))

    img_w = float(pil_img.width) if pil_img is not None else max(t["x"] + t["w"] for t in tokens) + 10.0
    img_h = float(pil_img.height) if pil_img is not None else max(t["y"] + t["h"] for t in tokens) + 10.0

    # 2. 确定列边界：优先清晰竖线，其次按水平 X 区间投影聚类
    col_bounds: List[Tuple[float, float]] = []
    use_vlines = False
    if len(vlines) >= 1:
        edges_x = [0.0] + vlines + [img_w]
        cand_cols = [(a, b) for a, b in zip(edges_x[:-1], edges_x[1:]) if b - a >= 16.0]
        hit_cols = [cb for cb in cand_cols if any(cb[0] - 4 <= t["cx"] <= cb[1] + 4 for t in tokens)]
        if len(hit_cols) >= 2:
            col_bounds = cand_cols
            use_vlines = True

    if not use_vlines:
        intervals = sorted((t["x"], t["x"] + t["w"]) for t in tokens)
        merged_iv = []
        for a, b in intervals:
            if not merged_iv or a > merged_iv[-1][1] + 6.0:
                merged_iv.append([a, b])
            else:
                merged_iv[-1][1] = max(merged_iv[-1][1], b)
        col_bounds = [(a, b) for a, b in merged_iv]

    # 3. 确定行边界：优先清晰横线（天然合并单元格内多行文本），其次按垂直中心点 cy 聚类
    row_bounds: List[Tuple[float, float]] = []
    use_hlines = False
    if len(hlines) >= 2:
        edges_y = [0.0] + hlines + [img_h]
        min_rh = 12.0 if img_h >= 400 else 10.0
        cand_rows = [(a, b) for a, b in zip(edges_y[:-1], edges_y[1:]) if b - a >= min_rh]
        hit_rows = [rb for rb in cand_rows if any(rb[0] - 2 <= t["cy"] <= rb[1] + 2 for t in tokens)]
        if len(hit_rows) >= 2:
            row_bounds = cand_rows
            use_hlines = True

    ncols = max(1, len(col_bounds))

    if use_hlines:
        nrows = len(row_bounds)
        grid_items: List[List[List[dict]]] = [[[] for _ in range(ncols)] for _ in range(nrows)]
        for t in tokens:
            ri = min(
                range(nrows),
                key=lambda i: 0.0
                if row_bounds[i][0] <= t["cy"] <= row_bounds[i][1]
                else min(abs(t["cy"] - row_bounds[i][0]), abs(t["cy"] - row_bounds[i][1])),
            )
            best_c = 0
            best_score = -1e9
            for ci, (a, b) in enumerate(col_bounds):
                overlap = min(t["x"] + t["w"], b) - max(t["x"], a)
                score = overlap if overlap > 0 else (-abs(t["cx"] - (a + b) / 2.0) - 1000.0)
                if score > best_score:
                    best_score = score
                    best_c = ci
            grid_items[ri][best_c].append(t)

        # 有明确横竖线网格时，对存在前景墨迹但主识别漏框的空单元格（如单字序号）做一次拼图补扫
        if pil_img is not None and use_vlines:
            rec_fn = ocr_fn
            if rec_fn is None:
                try:
                    import ocr_engine
                    rec_fn = lambda p: ocr_engine.recognize_boxes(p, prefer_pro=True)
                except Exception:
                    rec_fn = None
            if rec_fn is not None:
                _recover_missed_cells(pil_img, row_bounds, col_bounds, grid_items, rec_fn)

        grid: List[List[str]] = []
        for ri in range(nrows):
            cells = [_join_cell_items(grid_items[ri][ci]) for ci in range(ncols)]
            if any(cells):
                grid.append(cells)
    else:
        med_h = float(np.median([t["h"] for t in tokens])) if tokens else 18.0
        row_tol = max(10.0, med_h * 0.62)
        rows = []
        for t in tokens:
            if not rows or abs(t["cy"] - rows[-1]["cy"]) > row_tol:
                rows.append({"cy": t["cy"], "items": [t]})
            else:
                rows[-1]["items"].append(t)
                rows[-1]["cy"] = sum(i["cy"] for i in rows[-1]["items"]) / len(rows[-1]["items"])

        grid = []
        for r in rows:
            cell_buckets: List[List[dict]] = [[] for _ in range(ncols)]
            for t in sorted(r["items"], key=lambda a: a["x"]):
                best_c = 0
                best_score = -1e9
                for ci, (a, b) in enumerate(col_bounds):
                    overlap = min(t["x"] + t["w"], b) - max(t["x"], a)
                    score = overlap if overlap > 0 else (-abs(t["cx"] - (a + b) / 2.0) - 1000.0)
                    if score > best_score:
                        best_score = score
                        best_c = ci
                cell_buckets[best_c].append(t)
            cells = [_join_cell_items(bkt) for bkt in cell_buckets]
            if any(cells):
                grid.append(cells)

    # 剔除完全空白的列
    if grid:
        keep_cols = [c for c in range(ncols) if any(row[c] for row in grid)]
        if keep_cols:
            grid = [[row[c] for c in keep_cols] for row in grid]
    return grid


def _escape_tsv_cell(c: str) -> str:
    s = (c or "").replace("\r\n", "\n").replace("\r", "\n")
    if "\n" in s or "\t" in s or '"' in s:
        return '"' + s.replace('"', '""') + '"'
    return s


def grid_to_tsv(grid: List[List[str]]) -> str:
    return "\n".join("\t".join(_escape_tsv_cell(c) for c in row) for row in grid)


def grid_to_markdown(grid: List[List[str]]) -> str:
    if not grid:
        return ""
    ncols = max(len(r) for r in grid)
    norm = [r + [""] * (ncols - len(r)) for r in grid]
    esc = lambda s: s.replace("|", "\\|").replace("\n", " ")
    lines = [
        "| " + " | ".join(esc(c) for c in norm[0]) + " |",
        "| " + " | ".join("---" for _ in range(ncols)) + " |",
    ]
    for row in norm[1:]:
        lines.append("| " + " | ".join(esc(c) for c in row) + " |")
    return "\n".join(lines)


def _col_letter(idx: int) -> str:
    out = ""
    n = idx + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out = chr(65 + rem) + out
    return out


def save_grid_xlsx(grid: List[List[str]], path: str):
    """零第三方依赖写出标准 OOXML .xlsx 文件，Excel/WPS 直接打开。"""
    rows_xml = []
    for r_i, row in enumerate(grid, 1):
        cells_xml = []
        for c_i, raw in enumerate(row):
            ref = f"{_col_letter(c_i)}{r_i}"
            val = (raw or "").strip()
            if not val:
                continue
            # 纯数字写入数值类型，保留文本/百分比为 inlineStr
            num_clean = val.replace(",", "")
            if re.fullmatch(r"[+\-]?\d+(?:\.\d+)?", num_clean):
                cells_xml.append(f'<c r="{ref}"><v>{num_clean}</v></c>')
            else:
                sp = ' xml:space="preserve"' if ("\n" in val or val != val.strip()) else ""
                cells_xml.append(f'<c r="{ref}" t="inlineStr"><is><t{sp}>{_xml_escape(val)}</t></is></c>')
        rows_xml.append(f'<row r="{r_i}">{"".join(cells_xml)}</row>')

    ct = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '</Types>'
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>'
    )
    wb = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="简截提取" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '</Relationships>'
    )
    sheet = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(rows_xml)}</sheetData></worksheet>'
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", ct)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("xl/workbook.xml", wb)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/worksheets/sheet1.xml", sheet)


def show_table_recognition(image, parent=None, theme="light", on_toast=None, screen=None):
    """Show a responsive recognition window, then reuse it for the editable grid."""
    from queue import Empty, SimpleQueue
    from threading import Event, Thread
    from PIL import Image
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtGui import QCursor, QGuiApplication
    from PySide6.QtWidgets import QLabel, QProgressBar, QPushButton, QVBoxLayout, QWidget
    import common as C
    import glass_ui as G
    from widgets import CardDialog

    dlg = CardDialog("表", "提取表格", "本地离线识别", on_top=True, parent=parent, theme=theme)
    dlg.setAttribute(Qt.WA_DeleteOnClose)
    tokens = G.tokens(theme)
    state = QWidget(dlg.body)
    layout = QVBoxLayout(state)
    layout.setContentsMargins(12, 12, 12, 16)
    layout.setSpacing(10)
    layout.setAlignment(Qt.AlignCenter)
    title = QLabel("正在识别表格…", state)
    title.setObjectName("tableRecognitionState")
    title.setAlignment(Qt.AlignCenter)
    title.setStyleSheet(f"color:{tokens['tx']};font-size:17px;font-weight:600;")
    layout.addWidget(title)
    detail = QLabel("提取文字并还原行列结构", state)
    detail.setTextFormat(Qt.PlainText)
    detail.setWordWrap(True)
    detail.setAlignment(Qt.AlignCenter)
    detail.setStyleSheet(f"color:{tokens['tx2']};font-size:12px;")
    detail.setMinimumWidth(260)
    detail.setMaximumWidth(390)
    layout.addWidget(detail)
    progress = QProgressBar(state)
    progress.setAccessibleName("表格识别进度")
    progress.setRange(0, 0)
    progress.setTextVisible(False)
    progress.setFixedSize(180, 5)
    progress.setStyleSheet(
        f"QProgressBar{{background:{tokens['accent_soft_css']};border:none;border-radius:2px;}}"
        f"QProgressBar::chunk{{background:{tokens['accent']};border-radius:2px;}}"
    )
    layout.addWidget(progress, 0, Qt.AlignHCenter)
    close = QPushButton("关闭", state)
    close.clicked.connect(dlg.reject)
    close.hide()
    layout.addWidget(close, 0, Qt.AlignHCenter)
    dlg.content_lay.addWidget(state, 1)

    # Position once on the selection's monitor. The result keeps the same geometry.
    screen = screen or QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
    if screen is not None:
        area = screen.availableGeometry()
        dlg.resize(min(780, area.width()), min(510, area.height()))
        dlg.move(area.center() - dlg.rect().center())
    else:
        dlg.resize(780, 510)
    dlg.show()
    dlg.raise_()
    C.force_foreground(dlg)

    result = SimpleQueue()
    dismissed = Event()

    def recognize():
        try:
            import ocr_engine
            with tempfile.TemporaryDirectory(prefix="jianjie-table-") as directory:
                path = os.path.join(directory, "selection.png")
                if image.isNull() or not image.save(path, "PNG"):
                    result.put(([], "", "无法读取所选截图，请重新截图后再试。"))
                    return
                if dismissed.is_set():
                    return
                data = ocr_engine.recognize_boxes(path, prefer_pro=True)
                if dismissed.is_set():
                    return
                with Image.open(path) as pixels:
                    grid = extract_table_grid(data, pixels) if data.get("ok") else []
                result.put((grid, data.get("engine_label", ""), data.get("error") or ""))
        except Exception:
            result.put(([], "", "识别时出现问题，请重新截图后再试。"))

    timer = QTimer(dlg)
    timer.setInterval(60)

    def poll():
        try:
            grid, engine_label, error = result.get_nowait()
        except Empty:
            return
        timer.stop()
        if grid:
            dlg._sub_lbl.setText(engine_label or "本地离线识别")
            dlg.content_lay.removeWidget(state)
            state.hide()
            state.deleteLater()
            _populate_table_preview(dlg, grid, theme, on_toast)
            return
        progress.hide()
        title.setText("表格识别失败" if error else "没有识别到表格")
        detail.setText(error or "请框选包含完整行列的表格，再试一次。")
        close.show()

    def finish(_):
        dismissed.set()
        timer.stop()

    dlg.finished.connect(finish)
    timer.timeout.connect(poll)
    timer.start()
    try:
        Thread(target=recognize, name="jj-table-ocr", daemon=True).start()
    except RuntimeError:
        result.put(([], "", "暂时无法启动识别，请稍后重试。"))
    return dlg


def _populate_table_preview(dlg, grid: List[List[str]], theme="light", on_toast=None):
    """Fill an existing recognition window with the table and export actions."""
    from PySide6.QtCore import QSize, Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import (
        QAbstractItemView,
        QFileDialog,
        QFrame,
        QHBoxLayout,
        QHeaderView,
        QLabel,
        QPushButton,
        QTableWidget,
        QTableWidgetItem,
        QVBoxLayout,
    )
    import common as C
    import glass_ui as G
    import icons
    import ocr_engine

    cur_theme = "light" if theme == "light" else "dark"
    gt = G.tokens(cur_theme)
    is_dark = gt["is_dark"]

    top_row = QHBoxLayout()
    top_row.setSpacing(8)
    rows_n = len(grid)
    cols_n = max((len(r) for r in grid), default=0)
    dim_pill = QLabel(f"{rows_n} 行 × {cols_n} 列", dlg.body)
    pill_fg = "#93c5fd" if is_dark else "#1d4ed8"
    pill_bg = "rgba(59,130,246,32)" if is_dark else "#dbeafe"
    dim_pill.setStyleSheet(
        f"color:{pill_fg};background:{pill_bg};border:none;border-radius:7px;"
        f"padding:3px 9px;font-size:11.5px;font-weight:600;"
    )
    top_row.addWidget(dim_pill)
    stat = QLabel("双击任意单元格可微调，复制后直接粘贴进 Excel / WPS 自动分格", dlg.body)
    stat.setStyleSheet(f"color:{gt['tx2']};font-size:12px;background:transparent;")
    top_row.addWidget(stat, 1)
    if not ocr_engine.is_pro_installed():
        btn_up = QPushButton("安装高精度 OCR", dlg.body)
        btn_up.setFixedHeight(26)
        btn_up.setIcon(icons.lucide_icon("sparkles", gt["accent"], 13, sw=2.0))
        btn_up.setIconSize(QSize(13, 13))
        btn_up.setCursor(Qt.PointingHandCursor)
        btn_up.setStyleSheet(
            f"QPushButton{{background:{gt['accent_soft_css']};color:{gt['accent']};"
            f"border:none;border-radius:7px;padding:0 10px;font-size:11.5px;font-weight:600;}}"
            f"QPushButton:hover{{background:{'rgba(59,130,246,56)' if is_dark else 'rgba(37,99,235,0.20)'};}}"
        )
        btn_up.clicked.connect(lambda: ocr_engine.open_component_manager(dlg, theme=cur_theme))
        top_row.addWidget(btn_up)
    dlg.content_lay.addLayout(top_row)

    card_bg = "#1c1e24" if is_dark else "#ffffff"
    card_bd = "rgba(255,255,255,14)" if is_dark else "rgba(58,80,138,24)"
    table_card = QFrame(dlg.body)
    table_card.setObjectName("tablePreviewCard")
    table_card.setStyleSheet(
        f"QFrame#tablePreviewCard{{background:{card_bg};border:1px solid {card_bd};border-radius:12px;}}"
    )
    tcl = QVBoxLayout(table_card)
    tcl.setContentsMargins(6, 6, 6, 6)
    tcl.setSpacing(0)

    table = QTableWidget(rows_n, cols_n, table_card)
    table.setWordWrap(True)
    table.setAlternatingRowColors(True)
    table.setSelectionMode(QAbstractItemView.ContiguousSelection)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
    table.horizontalHeader().setStretchLastSection(True)
    table.verticalHeader().setDefaultSectionSize(32)
    table.verticalHeader().setMinimumWidth(30)
    table.setHorizontalHeaderLabels([_col_letter(c) for c in range(cols_n)])
    hdr_bg = "#23262f" if is_dark else "#eef3fc"
    alt_bg = "#20232b" if is_dark else "#f7faff"
    grid_col = "rgba(255,255,255,16)" if is_dark else "rgba(58,80,138,24)"
    table.setStyleSheet(
        f"QTableWidget{{background:{card_bg};alternate-background-color:{alt_bg};color:{gt['tx']};"
        f"gridline-color:{grid_col};border:none;border-radius:8px;font-size:12.5px;"
        f"font-family:'Segoe UI','Microsoft YaHei UI';outline:none;}}"
        f"QHeaderView{{background:{hdr_bg};border:none;}}"
        f"QHeaderView::section{{background:{hdr_bg};color:{gt['tx2']};border:none;"
        f"border-bottom:1px solid {grid_col};border-right:1px solid {grid_col};padding:5px 8px;font-weight:600;}}"
        f"QTableCornerButton::section{{background:{hdr_bg};border:none;"
        f"border-bottom:1px solid {grid_col};border-right:1px solid {grid_col};}}"
        f"QTableWidget::item{{padding:4px 6px;}}"
        f"QTableWidget::item:selected{{background:{gt['accent_soft_css']};color:{gt['tx']};}}"
        f"QTableWidget QLineEdit{{background:{gt['input_bg_css']};color:{gt['tx']};"
        f"border:1.5px solid {gt['accent']};border-radius:4px;padding:2px 5px;}}"
        f"QScrollBar:vertical{{background:transparent;width:5px;}}"
        f"QScrollBar::handle:vertical{{background:{gt['scroll_handle']};border-radius:2px;min-height:28px;}}"
        f"QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{{height:0;}}"
        f"QScrollBar:horizontal{{background:transparent;height:5px;}}"
        f"QScrollBar::handle:horizontal{{background:{gt['scroll_handle']};border-radius:2px;min-width:28px;}}"
        f"QScrollBar::add-line:horizontal,QScrollBar::sub-line:horizontal{{width:0;}}"
    )
    for r_i, row in enumerate(grid):
        for c_i in range(cols_n):
            val = row[c_i] if c_i < len(row) else ""
            table.setItem(r_i, c_i, QTableWidgetItem(val))
    table.resizeColumnsToContents()
    for c_i in range(cols_n):
        table.setColumnWidth(c_i, min(max(table.columnWidth(c_i), 54), 320))
    table.resizeRowsToContents()
    for r_i in range(rows_n):
        table.setRowHeight(r_i, min(max(table.rowHeight(r_i), 32), 140))
    tcl.addWidget(table)
    dlg.content_lay.addWidget(table_card, 1)

    def current_grid() -> List[List[str]]:
        out = []
        for r_i in range(table.rowCount()):
            row = []
            for c_i in range(table.columnCount()):
                it = table.item(r_i, c_i)
                row.append(it.text() if it else "")
            out.append(row)
        return out

    sec_bg = "#23262f" if is_dark else "#ffffff"
    sec_hv = "#2d313e" if is_dark else "#eef3fc"
    sec_bd = "rgba(255,255,255,16)" if is_dark else "rgba(58,80,138,28)"
    sec_qss = (
        f"QPushButton{{background:{sec_bg};color:{gt['tx']};border:1px solid {sec_bd};border-radius:8px;"
        f"padding:0 13px;font-size:12px;font-weight:500;font-family:'Segoe UI','Microsoft YaHei UI';}}"
        f"QPushButton:hover{{background:{sec_hv};}}"
    )
    pri_qss = (
        f"QPushButton{{background:{gt['btn_primary']};color:#ffffff;border:none;border-radius:8px;"
        f"padding:0 16px;font-size:12px;font-weight:600;font-family:'Segoe UI','Microsoft YaHei UI';}}"
        f"QPushButton:hover{{background:{gt['btn_primary_hover']};}}"
    )

    btn_row = QHBoxLayout()
    btn_row.setSpacing(8)
    b_xlsx = QPushButton("导出 .xlsx", dlg.body)
    b_xlsx.setFixedHeight(32)
    b_xlsx.setIcon(icons.lucide_icon("download", gt["tx2"], 14, sw=2.0))
    b_xlsx.setIconSize(QSize(14, 14))
    b_xlsx.setStyleSheet(sec_qss)
    b_xlsx.setCursor(Qt.PointingHandCursor)

    b_md = QPushButton("复制 Markdown", dlg.body)
    b_md.setFixedHeight(32)
    b_md.setIcon(icons.lucide_icon("file-text", gt["tx2"], 14, sw=2.0))
    b_md.setIconSize(QSize(14, 14))
    b_md.setStyleSheet(sec_qss)
    b_md.setCursor(Qt.PointingHandCursor)

    b_close = QPushButton("关闭", dlg.body)
    b_close.setFixedHeight(32)
    b_close.setStyleSheet(sec_qss)
    b_close.setCursor(Qt.PointingHandCursor)

    b_excel = QPushButton("复制为 Excel", dlg.body)
    b_excel.setObjectName("primary")
    b_excel.setFixedHeight(32)
    b_excel.setIcon(icons.lucide_icon("copy", "#ffffff", 14, sw=2.0))
    b_excel.setIconSize(QSize(14, 14))
    b_excel.setStyleSheet(pri_qss)
    b_excel.setToolTip("复制为 TSV 格式，打开 Excel / WPS 按 Ctrl+V 即可自动分格")
    b_excel.setCursor(Qt.PointingHandCursor)

    ok_fg = "#4ade80" if is_dark else "#15803d"

    def _copy_excel():
        QGuiApplication.clipboard().setText(grid_to_tsv(current_grid()))
        stat.setText("已复制为 Excel 格式，打开表格直接 Ctrl+V 自动分格")
        stat.setStyleSheet(f"color:{ok_fg};font-size:12px;font-weight:600;background:transparent;")
        if callable(on_toast):
            on_toast("已复制表格 · 打开 Excel 直接 Ctrl+V 分格")

    def _copy_md():
        QGuiApplication.clipboard().setText(grid_to_markdown(current_grid()))
        stat.setText("已复制为 Markdown 表格")
        stat.setStyleSheet(f"color:{ok_fg};font-size:12px;font-weight:600;background:transparent;")
        if callable(on_toast):
            on_toast("已复制 Markdown 表格")

    def _save_xlsx():
        fp, _ = QFileDialog.getSaveFileName(dlg, "导出 Excel 文件", os.path.join(str(C.documents_dir()), "简截提取表格.xlsx"), "Excel 工作簿 (*.xlsx)")
        if fp:
            save_grid_xlsx(current_grid(), fp)
            stat.setText(f"已导出：{os.path.basename(fp)}")
            stat.setStyleSheet(f"color:{ok_fg};font-size:12px;font-weight:600;background:transparent;")
            if callable(on_toast):
                on_toast(f"已保存表格 · {os.path.basename(fp)}")

    b_excel.clicked.connect(_copy_excel)
    b_md.clicked.connect(_copy_md)
    b_xlsx.clicked.connect(_save_xlsx)
    b_close.clicked.connect(dlg.accept)
    btn_row.addWidget(b_xlsx)
    btn_row.addWidget(b_md)
    btn_row.addStretch()
    btn_row.addWidget(b_close)
    btn_row.addWidget(b_excel)
    dlg.content_lay.addLayout(btn_row)
