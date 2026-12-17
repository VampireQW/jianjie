# -*- coding: utf-8 -*-
"""简截 JianJie — 统一本地离线 OCR 引擎与按需高精度组件包管理（路线 A）。

- 主 EXE 不打包 onnxruntime / 模型，维持轻量；
- 优先调用本地应用数据目录下的按需组件 `ocr/rapidocr-1/ocr_worker.exe`（PP-OCRv4 ONNX，常驻池秒响应）；
- 未安装高精度组件时，自动回退 Windows 系统离线 OCR（升级输出词级 BoundingRect JSON）；
- 组件支持在线一键下载（走系统 WinHTTP）与本地 ZIP 包导入，均做路径安全检查与原子安装。
"""
import atexit
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from typing import Tuple

from PIL import Image, ImageEnhance, ImageOps
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

import common as C
import glass_ui as G

COMPONENT_SUBDIR = ("ocr", "rapidocr-1")
WORKER_NAME = "ocr_worker.exe"
DEFAULT_DOWNLOAD_URL = "https://github.com/VampireQW/jianjie/releases/latest/download/JianJie-OCR-Pack-v1.zip"

_OCR_BOXES_PS = r'''
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime | Out-Null
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType = WindowsRuntime]
$Global:asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($WinRtTask, $ResultType) {
    $asTask = $Global:asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}
$img = $env:JG_IMG
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($img)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (-not $engine) {
    try { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage((New-Object Windows.Globalization.Language('zh-Hans-CN'))) } catch {}
}
if (-not $engine) { Write-Output '__NO_OCR_ENGINE__'; exit 0 }
$result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
$lines = @()
foreach ($ln in $result.Lines) {
    $words = @()
    foreach ($w in $ln.Words) {
        $r = $w.BoundingRect
        $words += [ordered]@{
            text = $w.Text
            x = [math]::Round($r.X, 1)
            y = [math]::Round($r.Y, 1)
            w = [math]::Round($r.Width, 1)
            h = [math]::Round($r.Height, 1)
        }
    }
    $lines += [ordered]@{ text = $ln.Text; words = $words }
}
[ordered]@{ text = $result.Text; lines = $lines } | ConvertTo-Json -Depth 5 -Compress
'''


def component_dir() -> Path:
    return Path(C.data_dir()).joinpath(*COMPONENT_SUBDIR)


def worker_path() -> Path:
    return component_dir() / WORKER_NAME


def is_pro_installed() -> bool:
    wp = worker_path()
    return wp.is_file() and wp.stat().st_size > 1024 * 100


def pro_status() -> dict:
    root = component_dir()
    wp = worker_path()
    ready = is_pro_installed()
    version = ""
    meta_path = root / "manifest.json"
    if ready and meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            version = str(meta.get("version", ""))
        except Exception:
            pass
    return {
        "installed": ready,
        "engine_name": "RapidOCR v4（本地离线高精度）" if ready else "Windows 系统离线 OCR（基础）",
        "dir": str(root),
        "worker": str(wp),
        "version": version,
    }


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


class _WorkerPool:
    """常驻 RapidOCR 子进程管理：避免重复加载 ONNX 模型，带超时保护且不阻塞 stderr 管道。"""

    def __init__(self):
        self._lock = threading.Lock()
        self._proc = None
        self._stderr_path = None
        self._last_used = 0.0

    def stop(self):
        with self._lock:
            self._kill_locked()

    def _read_stderr_tail(self) -> str:
        p = self._stderr_path
        if not p:
            return ""
        try:
            data = Path(p).read_bytes()
            return data[-4096:].decode("utf-8", errors="replace").strip()
        except Exception:
            return ""

    def _kill_locked(self):
        proc = self._proc
        self._proc = None
        if proc is not None:
            try:
                if proc.stdin:
                    proc.stdin.close()
            except Exception:
                pass
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    @staticmethod
    def _readline_with_timeout(stream, timeout: float) -> Tuple[bool, str]:
        """带硬超时的行读取：避免子进程异常卡死拖挂调用线程。"""
        box = {"line": "", "err": None}

        def _reader():
            try:
                box["line"] = stream.readline()
            except Exception as exc:
                box["err"] = exc

        t = threading.Thread(target=_reader, daemon=True)
        t.start()
        t.join(timeout=timeout)
        if t.is_alive():
            return False, ""
        if box["err"] is not None:
            raise box["err"]
        return True, box["line"]

    def _ensure_locked(self, startup_timeout: float = 18.0):
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        self._kill_locked()
        wp = worker_path()
        if not wp.is_file():
            raise FileNotFoundError("高精度 OCR 组件未安装")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        err_log = Path(tempfile.gettempdir()) / f"jj_ocr_worker_{os.getpid()}.err.log"
        self._stderr_path = str(err_log)
        err_fh = None
        try:
            err_fh = open(err_log, "wb")
            self._proc = subprocess.Popen(
                [str(wp), "--server"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=err_fh,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=str(wp.parent),
                creationflags=flags,
            )
        finally:
            if err_fh is not None:
                try:
                    err_fh.close()
                except OSError:
                    pass
        # Wait for ready banner with timeout
        ok, raw_banner = self._readline_with_timeout(self._proc.stdout, startup_timeout)
        if not ok:
            self._kill_locked()
            raise TimeoutError("高精度 OCR 启动超时")
        banner = (raw_banner or "").strip()
        if not banner:
            err = self._read_stderr_tail()
            self._kill_locked()
            raise RuntimeError(f"高精度 OCR 启动失败：{err[:200]}")
        info = json.loads(banner)
        if not info.get("ready"):
            self._kill_locked()
            raise RuntimeError(info.get("error") or "高精度 OCR 未就绪")
        self._last_used = time.monotonic()
        return self._proc

    def recognize(self, img_path: str, timeout: float = 30.0) -> dict:
        with self._lock:
            proc = self._ensure_locked()
            req = json.dumps({"path": os.path.abspath(img_path)}, ensure_ascii=False) + "\n"
            try:
                proc.stdin.write(req)
                proc.stdin.flush()
            except Exception as e:
                self._kill_locked()
                raise RuntimeError(f"OCR 通道写入失败：{e}")
            ok, line = self._readline_with_timeout(proc.stdout, timeout)
            self._last_used = time.monotonic()
            if not ok:
                self._kill_locked()
                raise TimeoutError(f"高精度 OCR 识别超时（>{int(timeout)}s）")
            if not line:
                err = self._read_stderr_tail()
                self._kill_locked()
                raise RuntimeError(f"高精度 OCR 进程异常退出：{err[:200]}")
            return json.loads(line)


_POOL = _WorkerPool()
atexit.register(_POOL.stop)


def shutdown_ocr_worker():
    _POOL.stop()


def install_component_archive(archive_path, progress=None, cancelled=None):
    """安全校验并原子安装本地 RapidOCR 组件 ZIP 到应用数据目录。"""
    archive = Path(archive_path)
    if not archive.is_file():
        raise FileNotFoundError("找不到所选的组件压缩包。")
    _POOL.stop()
    root = component_dir()
    root.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".ocr-", dir=root.parent) as tmp:
        staging = Path(tmp)
        with zipfile.ZipFile(archive, "r") as zf:
            members = [m for m in zf.infolist() if not m.is_dir()]
            if not members:
                raise ValueError("组件包为空。")
            # Detect optional single top-level directory inside zip
            norm_names = [m.filename.replace("\\", "/").lstrip("/") for m in members]
            for nm in norm_names:
                rel = Path(nm)
                if rel.is_absolute() or ".." in rel.parts or ":" in nm:
                    raise ValueError("组件包包含非法路径。")
            first_parts = {nm.split("/")[0] for nm in norm_names if "/" in nm}
            strip_prefix = ""
            if len(first_parts) == 1 and all(nm.startswith(next(iter(first_parts)) + "/") for nm in norm_names):
                strip_prefix = next(iter(first_parts)) + "/"
            rel_targets = []
            for m, nm in zip(members, norm_names):
                short = nm[len(strip_prefix):] if strip_prefix else nm
                if short:
                    rel_targets.append((m, Path(short)))
            if not any(r.name.lower() == WORKER_NAME for _, r in rel_targets):
                raise ValueError(f"组件包缺少核心文件 {WORKER_NAME}，请确认是否为简截 OCR 组件包。")
            total = len(rel_targets)
            for idx, (m, rel) in enumerate(rel_targets):
                if cancelled and cancelled.is_set():
                    raise InterruptedError("已取消安装")
                dst = staging / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(m) as src, dst.open("wb") as out:
                    shutil.copyfileobj(src, out, 1024 * 1024)
                if progress:
                    progress(int((idx + 1) * 95 / max(1, total)))
        if root.exists():
            shutil.rmtree(root, ignore_errors=True)
        root.mkdir(parents=True, exist_ok=True)
        for item in staging.iterdir():
            dst = root / item.name
            if item.is_dir():
                shutil.copytree(item, dst, dirs_exist_ok=True)
            else:
                shutil.copy2(item, dst)
        if progress:
            progress(100)
    if not is_pro_installed():
        raise RuntimeError("组件解压完成，但未能找到可用的 OCR 引擎。")
    return pro_status()


def download_and_install(url=None, progress=None, cancelled=None):
    """通过系统 WinHTTP 下载高精度 OCR 组件包并原子安装。"""
    from urllib.parse import urlsplit
    from widgets import _WinHttpConnection

    target_url = url or C.load_settings().get("ocr_component_url") or DEFAULT_DOWNLOAD_URL
    root = component_dir()
    root.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".ocr-dl-", dir=root.parent) as tmp:
        archive = Path(tmp) / "JianJie-OCR-Pack-v1.zip"
        current = target_url
        for _ in range(6):
            sp = urlsplit(current)
            if sp.scheme.lower() not in ("http", "https"):
                raise ValueError("仅支持 HTTP/HTTPS 下载地址。")
            conn = _WinHttpConnection(sp.hostname, sp.port or (443 if sp.scheme == "https" else 80),
                                      https=(sp.scheme.lower() == "https"), timeout=30)
            try:
                path_q = (sp.path or "/") + (f"?{sp.query}" if sp.query else "")
                conn.request("GET", path_q, headers={"User-Agent": f"JianJie/{C.APP_BUILD_ID}"})
                resp = conn.getresponse()
                if resp.status in (301, 302, 303, 307, 308):
                    loc = resp.getheader("Location")
                    if not loc:
                        raise RuntimeError("下载重定向缺少目标地址。")
                    current = loc
                    continue
                if resp.status != 200:
                    raise RuntimeError(f"下载失败（HTTP {resp.status}），可改用“导入本地组件包”。")
                total = int(resp.getheader("Content-Length") or 0)
                done = 0
                with archive.open("wb") as f:
                    while True:
                        if cancelled and cancelled.is_set():
                            raise InterruptedError("已取消下载")
                        chunk = resp.read(256 * 1024)
                        if not chunk:
                            break
                        f.write(chunk)
                        done += len(chunk)
                        if progress and total > 0:
                            progress(min(85, int(done * 85 / total)))
                break
            finally:
                conn.close()
        else:
            raise RuntimeError("下载重定向次数过多。")
        return install_component_archive(
            archive,
            progress=(lambda p: progress(85 + int(p * 0.15))) if progress else None,
            cancelled=cancelled,
        )


def _clean_cjk_spaces(text: str) -> str:
    return re.sub(
        r"(?<=[\u4e00-\u9fff\u3000-\u303f，。：；！？]) +(?=[\u4e00-\u9fff\u3000-\u303f，。：；！？])",
        "",
        text or "",
    )


def _recognize_windows_boxes(img_path: str) -> dict:
    """Windows 原生 WinRT OCR 回退通道（返回统一行/词坐标格式）。"""
    im = Image.open(img_path).convert("RGB")
    scale = 1.0
    tmp_path = None
    try:
        # 对小图适度放大以提升 Windows OCR 召回，避免超大内存
        if max(im.width, im.height) < 1200:
            scale = 2.0
            gray = im.convert("L")
            arr = list(gray.getdata())
            mean_luma = sum(arr) / max(1, len(arr))
            work_im = ImageOps.invert(im) if mean_luma < 110 else im
            work_im = work_im.resize((round(im.width * scale), round(im.height * scale)), Image.Resampling.LANCZOS)
            work_im = ImageEnhance.Contrast(work_im).enhance(1.12)
            fd, tmp_path = tempfile.mkstemp(prefix="jj_wocr_", suffix=".png")
            os.close(fd)
            work_im.save(tmp_path)
            target = tmp_path
        else:
            target = img_path
        env = {**os.environ, "JG_IMG": target}
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        r = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", _OCR_BOXES_PS],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            env=env, timeout=45, creationflags=flags,
        )
        out = (r.stdout or "").strip()
        if not out:
            return {"ok": False, "engine": "windows-ocr", "error": (r.stderr or "OCR 无输出").strip()[:260], "text": "", "lines": []}
        if out == "__NO_OCR_ENGINE__":
            return {"ok": False, "engine": "windows-ocr", "error": "系统缺少 OCR 语言包：请在 设置>时间和语言>语言 添加中文包，或安装简截高精度 OCR 组件", "text": "", "lines": []}
        raw = json.loads(out)
        lines = []
        plain_lines = []
        for ln in raw.get("lines") or []:
            words = []
            for w in ln.get("words") or []:
                words.append({
                    "text": w["text"],
                    "x": round(w["x"] / scale, 1),
                    "y": round(w["y"] / scale, 1),
                    "w": round(w["w"] / scale, 1),
                    "h": round(w["h"] / scale, 1),
                })
            if not words:
                continue
            x1 = min(w["x"] for w in words)
            y1 = min(w["y"] for w in words)
            x2 = max(w["x"] + w["w"] for w in words)
            y2 = max(w["y"] + w["h"] for w in words)
            clean_txt = _clean_cjk_spaces(ln.get("text", ""))
            plain_lines.append(clean_txt)
            lines.append({
                "text": clean_txt,
                "x": round(x1, 1),
                "y": round(y1, 1),
                "w": round(x2 - x1, 1),
                "h": round(y2 - y1, 1),
                "score": 0.75,
                "words": words,
            })
        return {
            "ok": True,
            "engine": "windows-ocr",
            "engine_label": "Windows 离线 OCR（基础）",
            "text": "\n".join(plain_lines).strip(),
            "lines": lines,
        }
    except Exception as e:
        return {"ok": False, "engine": "windows-ocr", "error": str(e), "text": "", "lines": []}
    finally:
        if tmp_path and os.path.isfile(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def recognize_boxes(img_path: str, prefer_pro: bool = True) -> dict:
    """统一离线 OCR 入口：优先高精度 RapidOCR 组件，不可用时无缝回退 Windows OCR。"""
    if prefer_pro and is_pro_installed():
        try:
            res = _POOL.recognize(img_path)
            if res.get("ok"):
                res.setdefault("engine", "rapidocr-v4")
                res.setdefault("engine_label", "RapidOCR v4（本地高精度）")
                return res
        except Exception:
            pass
    return _recognize_windows_boxes(img_path)


def recognize_text(img_path: str, prefer_pro: bool = True):
    """兼容原有 executors.ocr_image 接口：返回 (ok, text_or_error)。"""
    res = recognize_boxes(img_path, prefer_pro=prefer_pro)
    if res.get("ok"):
        return True, res.get("text", "")
    return False, res.get("error", "OCR 识别失败")


def open_component_manager(parent=None, theme="light", on_changed=None):
    """R339 双光学主题的高精度 OCR 按需组件管理弹窗（下载 / 导入本地包 / 打开目录）。"""
    from PySide6.QtCore import QSize
    import icons
    from widgets import CardDialog

    cur_theme = "light" if theme == "light" else "dark"
    gt = G.tokens(cur_theme)
    is_dark = gt["is_dark"]
    dlg = CardDialog("文", "高精度离线 OCR 组件", "PP-OCRv4 · 本地运行不联网", on_top=True, parent=parent, theme=cur_theme)
    dlg.resize(520, 326)

    card_bg = "#1c1e24" if is_dark else "#ffffff"
    card_bd = "rgba(255,255,255,14)" if is_dark else "rgba(58,80,138,24)"
    info_box = QFrame(dlg.body)
    info_box.setObjectName("ocrInfoCard")
    info_box.setStyleSheet(
        f"QFrame#ocrInfoCard{{background:{card_bg};border:1px solid {card_bd};border-radius:12px;}}"
    )
    il = QVBoxLayout(info_box)
    il.setContentsMargins(16, 14, 16, 14)
    il.setSpacing(10)

    hdr_row = QHBoxLayout()
    hdr_row.setContentsMargins(0, 0, 0, 0)
    hdr_row.setSpacing(8)
    lbl_title = QLabel("本地离线引擎状态", info_box)
    lbl_title.setStyleSheet(f"color:{gt['tx']};font-size:13.5px;font-weight:700;background:transparent;border:none;")
    lbl_state_pill = QLabel(info_box)
    hdr_row.addWidget(lbl_title)
    hdr_row.addStretch(1)
    hdr_row.addWidget(lbl_state_pill)
    il.addLayout(hdr_row)

    lbl_desc = QLabel(
        "安装本地高精度 OCR 组件后，「提取文字」「马赛克自动脱敏」「提取 Excel 表格」"
        "将自动切换为 PP-OCRv4 离线模型，小字、标点、小数点与暗色截图识别精度显著提升。"
        "未安装时自动回退系统自带 OCR，主程序保持轻量。",
        info_box,
    )
    lbl_desc.setWordWrap(True)
    lbl_desc.setStyleSheet(f"color:{gt['tx2']};font-size:12px;line-height:1.5;background:transparent;border:none;")
    il.addWidget(lbl_desc)

    sep = QFrame(info_box)
    sep.setFixedHeight(1)
    sep.setStyleSheet(f"background:{gt['div_css']};border:none;")
    il.addWidget(sep)

    path_row = QHBoxLayout()
    path_row.setContentsMargins(0, 0, 0, 0)
    path_row.setSpacing(8)
    lbl_path = QLabel(info_box)
    lbl_path.setWordWrap(True)
    lbl_path.setStyleSheet(f"color:{gt['tx3']};font-size:11.5px;background:transparent;border:none;")
    btn_dir = QPushButton("打开目录", info_box)
    btn_dir.setFixedHeight(24)
    btn_dir.setIcon(icons.lucide_icon("folder", gt["accent"], 13, sw=2.0))
    btn_dir.setIconSize(QSize(13, 13))
    btn_dir.setCursor(Qt.PointingHandCursor)
    btn_dir.setStyleSheet(
        f"QPushButton{{background:transparent;color:{gt['accent']};border:none;border-radius:6px;"
        f"padding:0 6px;font-size:11.5px;font-weight:600;}}"
        f"QPushButton:hover{{background:{gt['accent_soft_css']};}}"
    )
    path_row.addWidget(lbl_path, 1)
    path_row.addWidget(btn_dir, 0, Qt.AlignVCenter)
    il.addLayout(path_row)
    dlg.content_lay.addWidget(info_box)

    prog = QProgressBar(dlg.body)
    prog.setRange(0, 100)
    prog.setValue(0)
    prog.setFixedHeight(6)
    prog.setTextVisible(False)
    bar_bg = "#23252c" if is_dark else "#dbe3f0"
    prog.setStyleSheet(
        f"QProgressBar{{background:{bar_bg};border:none;border-radius:3px;}}"
        f"QProgressBar::chunk{{background:{gt['btn_primary']};border-radius:3px;}}"
    )
    prog.hide()
    dlg.content_lay.addWidget(prog)

    lbl_msg = QLabel("", dlg.body)
    lbl_msg.setWordWrap(True)
    lbl_msg.setStyleSheet(f"color:{gt['tx2']};font-size:12px;background:transparent;")
    dlg.content_lay.addWidget(lbl_msg)
    dlg.content_lay.addStretch(1)

    sec_bg = "#23262f" if is_dark else "#ffffff"
    sec_hv = "#2d313e" if is_dark else "#eef3fc"
    sec_bd = "rgba(255,255,255,16)" if is_dark else "rgba(58,80,138,28)"
    sec_qss = (
        f"QPushButton{{background:{sec_bg};color:{gt['tx']};border:1px solid {sec_bd};border-radius:8px;"
        f"padding:0 13px;font-size:12px;font-weight:500;font-family:'Segoe UI','Microsoft YaHei UI';}}"
        f"QPushButton:hover{{background:{sec_hv};}}"
        f"QPushButton:disabled{{opacity:0.5;}}"
    )
    pri_qss = (
        f"QPushButton{{background:{gt['btn_primary']};color:#ffffff;border:none;border-radius:8px;"
        f"padding:0 15px;font-size:12px;font-weight:600;font-family:'Segoe UI','Microsoft YaHei UI';}}"
        f"QPushButton:hover{{background:{gt['btn_primary_hover']};}}"
        f"QPushButton:disabled{{opacity:0.55;}}"
    )

    row = QHBoxLayout()
    row.setSpacing(8)
    btn_imp = QPushButton("导入本地包 (.zip)", dlg.body)
    btn_imp.setFixedHeight(32)
    btn_imp.setIcon(icons.lucide_icon("upload", gt["tx2"], 14, sw=2.0))
    btn_imp.setIconSize(QSize(14, 14))
    btn_imp.setStyleSheet(sec_qss)
    btn_imp.setCursor(Qt.PointingHandCursor)

    btn_close = QPushButton("关闭", dlg.body)
    btn_close.setFixedHeight(32)
    btn_close.setStyleSheet(sec_qss)
    btn_close.setCursor(Qt.PointingHandCursor)

    btn_dl = QPushButton("在线下载组件", dlg.body)
    btn_dl.setObjectName("primary")
    btn_dl.setFixedHeight(32)
    btn_dl.setIcon(icons.lucide_icon("download", "#ffffff", 14, sw=2.0))
    btn_dl.setIconSize(QSize(14, 14))
    btn_dl.setStyleSheet(pri_qss)
    btn_dl.setCursor(Qt.PointingHandCursor)

    row.addWidget(btn_imp)
    row.addStretch()
    row.addWidget(btn_close)
    row.addWidget(btn_dl)
    dlg.content_lay.addLayout(row)

    cancel_ev = threading.Event()
    state = {"busy": False, "pct": 0, "done": False, "ok": False, "msg": ""}

    ok_fg = "#86efac" if is_dark else "#15803d"
    ok_bg = "rgba(34,197,94,28)" if is_dark else "#dcfce7"
    muted_fg = "#9aa3b2" if is_dark else "#64748b"
    muted_bg = "rgba(255,255,255,10)" if is_dark else "#eef2f8"
    err_fg = "#f87171" if is_dark else "#dc2626"

    def refresh():
        st = pro_status()
        if st["installed"]:
            ver = f" · {st['version']}" if st["version"] else ""
            lbl_state_pill.setText(f"已启用{ver}")
            lbl_state_pill.setStyleSheet(
                f"color:{ok_fg};background:{ok_bg};border:none;border-radius:7px;"
                f"padding:3px 10px;font-size:11px;font-weight:600;"
            )
            btn_dl.setText("重新下载组件")
        else:
            lbl_state_pill.setText("未安装 · 回退系统 OCR")
            lbl_state_pill.setStyleSheet(
                f"color:{muted_fg};background:{muted_bg};border:none;border-radius:7px;"
                f"padding:3px 10px;font-size:11px;font-weight:600;"
            )
            btn_dl.setText("在线下载组件")
        lbl_path.setText(f"组件位置：{st['dir']}")

    refresh()

    poll = QTimer(dlg)
    poll.setInterval(80)

    def on_poll():
        prog.setValue(state["pct"])
        if not state["done"]:
            return
        poll.stop()
        state["busy"] = False
        btn_dl.setEnabled(True)
        btn_imp.setEnabled(True)
        prog.hide()
        lbl_msg.setText(state["msg"])
        lbl_msg.setStyleSheet(f"color:{ok_fg if state['ok'] else err_fg};font-size:12px;background:transparent;")
        refresh()
        if state["ok"] and callable(on_changed):
            try:
                on_changed()
            except Exception:
                pass

    poll.timeout.connect(on_poll)

    def run_task(fn, start_msg):
        if state["busy"]:
            return
        cancel_ev.clear()
        state.update(busy=True, pct=5, done=False, ok=False, msg="")
        btn_dl.setEnabled(False)
        btn_imp.setEnabled(False)
        prog.setValue(5)
        prog.show()
        lbl_msg.setText(start_msg)
        lbl_msg.setStyleSheet(f"color:{gt['tx2']};font-size:12px;background:transparent;")
        poll.start()

        def worker():
            try:
                fn(lambda p: state.__setitem__("pct", p), cancel_ev)
                state.update(ok=True, pct=100, msg="高精度离线 OCR 组件安装成功，已立即生效。")
            except Exception as e:
                state.update(ok=False, msg=f"安装未完成：{e}")
            finally:
                state["done"] = True

        threading.Thread(target=worker, daemon=True).start()

    btn_dl.clicked.connect(lambda: run_task(lambda p, c: download_and_install(progress=p, cancelled=c), "正在从发布源下载高精度 OCR 组件包…"))

    def do_import():
        fp, _ = QFileDialog.getOpenFileName(dlg, "选择简截高精度 OCR 组件包", "", "ZIP 压缩包 (*.zip)")
        if fp:
            run_task(lambda p, c: install_component_archive(fp, progress=p, cancelled=c), "正在校验并导入本地 OCR 组件包…")

    btn_imp.clicked.connect(do_import)

    def open_dir():
        d = component_dir()
        d.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(d))
        except OSError:
            pass

    btn_dir.clicked.connect(open_dir)
    btn_close.clicked.connect(lambda: (cancel_ev.set(), dlg.accept()))
    dlg.finished.connect(lambda _: cancel_ev.set())
    dlg.exec()
    return is_pro_installed()
