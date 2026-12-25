# -*- coding: utf-8 -*-
"""简截 JianJie — 剪贴板历史 2.0：文本/图片混合记录、常用片段置顶、无格式纯文本粘贴与隐私应用过滤。

- SQLite 持久化存储文本历史与置顶常用片段（如开票抬头、地址、代码模板），图片条目继续复用原有内存/缓存机制；
- 监听系统剪贴板前检测当前前台窗口进程与标题，自动跳过密码管理器（1Password/Bitwarden/KeePass 等）及隐私窗口；
- 支持关键词秒搜、Enter 正常复制、Shift+Enter 纯文本剥离格式复制、一键暂停监听与清空未置顶记录。
"""
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import hashlib
import os
import re
import sqlite3
import time
from pathlib import Path
from typing import List, Optional, Tuple

import psutil

import common as C

# 自动跳过记录的隐私进程名与窗口关键词（全小写匹配）
DEFAULT_PRIVACY_PROCS = (
    "keepass.exe",
    "keepassxc.exe",
    "1password.exe",
    "bitwarden.exe",
    "enpass.exe",
    "lastpass.exe",
    "roboform.exe",
    "dashlane.exe",
    "credentialuibroker.exe",
)

DEFAULT_PRIVACY_TITLES = (
    "1password",
    "bitwarden",
    "keepass",
    "密码管理器",
    "password manager",
    "无痕",
    "inprivate",
)


_LABELED_PASSWORD = re.compile(
    r"""(?i)(?:密码|口令|验证码|\b(?:password|passwd|pwd|passcode|otp|pin)\b)"""
    r"""[\t ]*["']?[\t ]*[:：=为是][\t ]*["']?[^\s"']{4,}"""
)
_ORDER_NUMBER = re.compile(r"(?i)(?:order|sku|inv|po|no|id)[-_]?\d{4,}(?:[-_]\d+)*")
_FILE_NAME = re.compile(r"(?i).*\.(?:docx?|xlsx?|pptx?|pdf|txt|csv|md|zip|png|jpe?g|mp4|py|js|json|exe)")
_SHORTCUT = re.compile(r"(?i)(?:(?:ctrl|alt|shift|win|cmd)\+)+(?:[a-z0-9]|f\d{1,2})")


def is_sensitive_text(text: str) -> bool:
    """Best-effort local filtering for credentials copied from ordinary applications."""
    from ocr_redact import contains_secret_text

    if _LABELED_PASSWORD.search(text) or contains_secret_text(text):
        return True
    value = text.strip()
    if not 6 <= len(value) <= 128 or not value.isascii() or not value.isprintable():
        return False
    if " " in value or "://" in value or _ORDER_NUMBER.fullmatch(value) or _FILE_NAME.fullmatch(value):
        return False
    if _SHORTCUT.fullmatch(value) or re.fullmatch(r"[^@]+@[^@]+\.[a-zA-Z]{2,}", value):
        return False
    if not any(c.isdigit() for c in value) or not any(c.isalpha() for c in value):
        return False
    # A standalone password-like value can be copied without its field label.
    mixed_case = any(c.isupper() for c in value) and any(c.islower() for c in value)
    return mixed_case or any(c in "!@#$%^&*+=?~" for c in value)


def foreground_app_info() -> Tuple[str, str]:
    """返回当前前台窗口的 (进程名小写, 窗口标题小写)；非 win32 或异常时返回 ('', '')。"""
    if os.name != "nt":
        return "", ""
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return "", ""
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        proc_name = ""
        if pid.value:
            try:
                proc_name = (psutil.Process(pid.value).name() or "").lower()
            except Exception:
                proc_name = ""
        buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, buf, 256)
        title = (buf.value or "").lower()
        return proc_name, title
    except Exception:
        return "", ""


def is_privacy_source(info=None) -> bool:
    """判断当前前台窗口是否为密码管理器或隐私窗口。"""
    proc, title = info if info is not None else foreground_app_info()
    if any(p in proc for p in DEFAULT_PRIVACY_PROCS):
        return True
    if any(k in title for k in DEFAULT_PRIVACY_TITLES):
        return True
    return False


class ClipboardTextStore:
    """剪贴板文本历史与置顶片段本地 SQLite 存储（单表、轻量、支持全文筛选与置顶排序）。"""

    MAX_UNPINNED = 80

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = Path(db_path) if db_path else (Path(C.data_dir()) / "clipboard_pro.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(str(self.db_path), timeout=5.0)
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_db(self):
        with self._conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS clip_text (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    digest TEXT UNIQUE NOT NULL,
                    text TEXT NOT NULL,
                    pinned INTEGER NOT NULL DEFAULT 0,
                    source TEXT NOT NULL DEFAULT '',
                    updated_at REAL NOT NULL
                )
                """
            )
            conn.commit()

    def add_text(self, text: str, source: str = "", pinned: bool = False) -> Optional[dict]:
        raw = text or ""
        if not raw.strip() or len(raw) > 200_000:
            return None
        dig = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        now = time.time()
        with self._conn() as conn:
            row = conn.execute("SELECT id, pinned FROM clip_text WHERE digest = ?", (dig,)).fetchone()
            if row:
                new_pin = 1 if (row[1] or pinned) else 0
                conn.execute(
                    "UPDATE clip_text SET updated_at = ?, pinned = ?, source = CASE WHEN ? != '' THEN ? ELSE source END WHERE id = ?",
                    (now, new_pin, source, source, row[0]),
                )
                item_id = row[0]
            else:
                cur = conn.execute(
                    "INSERT INTO clip_text (digest, text, pinned, source, updated_at) VALUES (?, ?, ?, ?, ?)",
                    (dig, raw, 1 if pinned else 0, source, now),
                )
                item_id = cur.lastrowid
                # 淘汰最旧的未置顶记录
                conn.execute(
                    """
                    DELETE FROM clip_text WHERE pinned = 0 AND id NOT IN (
                        SELECT id FROM clip_text WHERE pinned = 0 ORDER BY updated_at DESC LIMIT ?
                    )
                    """,
                    (self.MAX_UNPINNED,),
                )
            conn.commit()
        return {"t": "text", "id": item_id, "v": raw, "pinned": bool(pinned), "source": source, "at": now}

    def list_items(self, query: str = "", limit: int = 100) -> List[dict]:
        q = (query or "").strip()
        with self._conn() as conn:
            if q:
                like = f"%{q}%"
                rows = conn.execute(
                    "SELECT id, text, pinned, source, updated_at FROM clip_text "
                    "WHERE text LIKE ? ORDER BY pinned DESC, updated_at DESC LIMIT ?",
                    (like, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, text, pinned, source, updated_at FROM clip_text "
                    "ORDER BY pinned DESC, updated_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [
            {"t": "text", "id": r[0], "v": r[1], "pinned": bool(r[2]), "source": r[3] or "", "at": float(r[4])}
            for r in rows
        ]

    def count_items(self, query: str = "") -> int:
        q = (query or "").strip()
        with self._conn() as conn:
            if q:
                row = conn.execute("SELECT COUNT(*) FROM clip_text WHERE text LIKE ?", (f"%{q}%",)).fetchone()
            else:
                row = conn.execute("SELECT COUNT(*) FROM clip_text").fetchone()
        return int(row[0]) if row else 0

    def set_pinned(self, item_id: int, pinned: bool):
        with self._conn() as conn:
            conn.execute("UPDATE clip_text SET pinned = ? WHERE id = ?", (1 if pinned else 0, int(item_id)))
            conn.commit()

    def delete_item(self, item_id: int):
        with self._conn() as conn:
            conn.execute("DELETE FROM clip_text WHERE id = ?", (int(item_id),))
            conn.commit()

    def clear_unpinned(self):
        with self._conn() as conn:
            conn.execute("DELETE FROM clip_text WHERE pinned = 0")
            conn.commit()


def strip_plain_text(text: str) -> str:
    """将带多余不可见字符/制表杂质的剪贴板文本清洗为干净纯文本（剥离富文本 HTML/RTF 格式）。"""
    s = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    s = s.replace("\u200b", "").replace("\ufeff", "")
    return s
