# -*- coding: utf-8 -*-
"""简截 JianJie — 独立离线高精度 OCR 工作进程（RapidOCR PP-OCRv4 ONNX）。

作为按需组件打包为 `ocr_worker.exe`，与主程序完全解耦，零增加主 EXE 体积。
支持：
- 单次模式：`ocr_worker.exe <image_path>` 输出一行 UTF-8 JSON；
- 常驻服务模式：`ocr_worker.exe --server`，启动后输出 `{"ready": true}`，逐行读取
  `{"path": "..."}` 并返回结构化行/框 JSON，空闲 180 秒自动退出释放内存。
"""
import io
import json
import os
import sys
import time
import threading

import numpy as np
from PIL import Image, ImageOps


def _init_engine():
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR(use_cls=False)


def _recognize(engine, img_path: str) -> dict:
    if not os.path.isfile(img_path):
        return {"ok": False, "error": f"图片不存在：{img_path}", "text": "", "lines": []}
    im = Image.open(img_path).convert("RGB")
    # 仅对偏小截图轻度放大，兼顾 12px 小字精度与识别速度
    scale = 1.0
    if max(im.width, im.height) < 620:
        scale = 1.4
        im = im.resize((round(im.width * scale), round(im.height * scale)), Image.Resampling.LANCZOS)
    arr = np.asarray(im, dtype=np.uint8)
    # RapidOCR expects BGR or RGB numpy array (it works cleanly on RGB/BGR; convert to BGR for OpenCV convention)
    bgr = arr[:, :, ::-1].copy()
    result, _ = engine(bgr)
    lines = []
    plain = []
    if result:
        for item in result:
            pts, text, score = item[0], str(item[1] or "").strip(), float(item[2] or 0.0)
            if not text:
                continue
            xs = [float(p[0]) / scale for p in pts]
            ys = [float(p[1]) / scale for p in pts]
            x1, y1, x2, y2 = min(xs), min(ys), max(xs), max(ys)
            plain.append(text)
            lines.append({
                "text": text,
                "x": round(x1, 1),
                "y": round(y1, 1),
                "w": round(max(1.0, x2 - x1), 1),
                "h": round(max(1.0, y2 - y1), 1),
                "score": round(score, 4),
                "words": [{
                    "text": text,
                    "x": round(x1, 1),
                    "y": round(y1, 1),
                    "w": round(max(1.0, x2 - x1), 1),
                    "h": round(max(1.0, y2 - y1), 1),
                }],
            })
    # 按阅读顺序排序（行中心 y 优先，同行按 x 排序）
    lines.sort(key=lambda a: (round(a["y"] / 12.0), a["x"]))
    return {
        "ok": True,
        "engine": "rapidocr-v4",
        "engine_label": "RapidOCR v4（本地离线高精度）",
        "text": "\n".join(l["text"] for l in lines),
        "lines": lines,
    }


def main():
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace", line_buffering=True)
    sys.stdin = io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8", errors="replace")

    if "--server" in sys.argv:
        try:
            engine = _init_engine()
        except Exception as e:
            print(json.dumps({"ready": False, "error": str(e)}, ensure_ascii=False), flush=True)
            return 1
        print(json.dumps({"ready": True, "engine": "rapidocr-v4"}, ensure_ascii=False), flush=True)
        last_active = [time.monotonic()]

        def watchdog():
            while True:
                time.sleep(15)
                if time.monotonic() - last_active[0] > 180.0:
                    os._exit(0)

        threading.Thread(target=watchdog, daemon=True).start()
        for raw in sys.stdin:
            last_active[0] = time.monotonic()
            raw = raw.strip()
            if not raw:
                continue
            try:
                req = json.loads(raw)
                res = _recognize(engine, req.get("path", ""))
            except Exception as e:
                res = {"ok": False, "error": str(e), "text": "", "lines": []}
            print(json.dumps(res, ensure_ascii=False), flush=True)
        return 0

    if len(sys.argv) < 2:
        print(json.dumps({"ok": False, "error": "usage: ocr_worker.exe <image_path> | --server"}, ensure_ascii=False))
        return 2
    engine = _init_engine()
    res = _recognize(engine, sys.argv[1])
    print(json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
