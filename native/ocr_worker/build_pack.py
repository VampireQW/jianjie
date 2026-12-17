# -*- coding: utf-8 -*-
"""Build standalone offline RapidOCR component pack: JianJie-OCR-Pack-v1.zip."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
JIANJIE_ROOT = HERE.parents[1]
VENV_PY = JIANJIE_ROOT / "build" / "ocr-venv" / "Scripts" / "python.exe"
BUILD_DIR = JIANJIE_ROOT / "build" / "ocr_pack_build"
DIST_DIR = BUILD_DIR / "dist"
PACK_OUT_DIR = JIANJIE_ROOT.parent / "组件包"
PACK_OUT_DIR.mkdir(parents=True, exist_ok=True)
PACK_ZIP = PACK_OUT_DIR / "JianJie-OCR-Pack-v1.zip"


def main():
    if BUILD_DIR.exists():
        shutil.rmtree(BUILD_DIR, ignore_errors=True)
    BUILD_DIR.mkdir(parents=True, exist_ok=True)

    # Locate rapidocr_onnxruntime package data (ONNX models + yaml config)
    pkg_dir = Path(subprocess.check_output(
        [str(VENV_PY), "-c", "import rapidocr_onnxruntime, pathlib; print(pathlib.Path(rapidocr_onnxruntime.__file__).parent)"],
        text=True,
    ).strip())

    cmd = [
        str(VENV_PY), "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onedir", "--console",
        "--name", "ocr_worker",
        "--distpath", str(DIST_DIR),
        "--workpath", str(BUILD_DIR / "work"),
        "--specpath", str(BUILD_DIR),
        "--add-data", f"{pkg_dir};rapidocr_onnxruntime",
        "--collect-submodules", "rapidocr_onnxruntime",
        "--hidden-import", "onnxruntime",
        "--hidden-import", "rapidocr_onnxruntime",
        "--hidden-import", "pyclipper",
        "--hidden-import", "shapely",
        "--hidden-import", "shapely.geometry",
        "--hidden-import", "cv2",
        "--hidden-import", "yaml",
        "--hidden-import", "six",
        "--exclude-module", "tkinter",
        "--exclude-module", "matplotlib",
        "--exclude-module", "PySide6",
        str(HERE / "ocr_worker.py"),
    ]
    r = subprocess.run(cmd)
    if r.returncode != 0:
        raise RuntimeError(f"PyInstaller failed rc={r.returncode}")

    worker_dir = DIST_DIR / "ocr_worker"
    manifest = {
        "name": "JianJie Offline RapidOCR Pack",
        "version": "v1.0.0",
        "engine": "rapidocr-v4",
        "worker": "ocr_worker.exe",
    }
    (worker_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    # Smoke-test built exe before zipping when a sample image path is provided
    smoke_env = os.environ.get("JJ_OCR_SMOKE_IMG", "").strip()
    test_img = Path(smoke_env) if smoke_env else None
    if test_img is not None and test_img.is_file():
        out = subprocess.check_output([str(worker_dir / "ocr_worker.exe"), str(test_img)], text=True, encoding="utf-8")
        res = json.loads(out.strip())
        assert res.get("ok") and len(res.get("lines", [])) >= 15, f"Worker smoke failed: {out[:200]}"

    if PACK_ZIP.exists():
        PACK_ZIP.unlink()
    with zipfile.ZipFile(PACK_ZIP, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in sorted(worker_dir.rglob("*")):
            if p.is_file():
                zf.write(p, p.relative_to(worker_dir).as_posix())

    sha = hashlib.sha256(PACK_ZIP.read_bytes()).hexdigest()
    info = {
        "zip": str(PACK_ZIP),
        "mb": round(PACK_ZIP.stat().st_size / 1048576, 2),
        "sha256": sha,
    }
    (PACK_OUT_DIR / "JianJie-OCR-Pack-v1.sha256.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(info, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
