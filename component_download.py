"""Verified, resumable downloads for optional Windows components."""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

from widgets import _WinHttpConnection


DOWNLOAD_BASE = "https://jianjie-4b7.pages.dev/dl/"
AIRPLAY_MIRROR_NAME = "JianJie-AirPlay-Runtime-2.0.0.1736.zip"
AIRPLAY_RUNTIME_SHA256 = "9d3a51c15fc9db857351195e7eb7bbb21700d9ae25d936a54bcf8536b62cca18"
OCR_MIRROR_NAME = "JianJie-OCR-Pack-v1.zip"
OCR_MIRROR_URL = DOWNLOAD_BASE + OCR_MIRROR_NAME
OCR_GITHUB_URL = "https://github.com/VampireQW/jianjie/releases/download/R341/" + OCR_MIRROR_NAME
OCR_RUNTIME_BYTES = 107651103
OCR_RUNTIME_SHA256 = "93a5921170b70a3f3eaadcf174f16eb5e6576f9d48a659eee274e4e6ef3a2409"


def airplay_urls(meta):
    # A mirror is tied to one immutable upstream artifact.
    if meta["runtimeSha256"] == AIRPLAY_RUNTIME_SHA256:
        return (DOWNLOAD_BASE + AIRPLAY_MIRROR_NAME, meta["runtimeUrl"])
    return (meta["runtimeUrl"],)


class ComponentDownloadError(RuntimeError):
    pass


class _TransferError(RuntimeError):
    pass


class ComponentConnection(_WinHttpConnection):
    _NO_PROXY = 4  # WINHTTP_ACCESS_TYPE_AUTOMATIC_PROXY


def _cancel_check(cancelled):
    if cancelled is not None and cancelled.is_set():
        raise InterruptedError("已取消下载，稍后可继续。")


def _verified(path, size, digest):
    if not path.is_file() or path.stat().st_size != size:
        return False
    with path.open("rb") as stream:
        hasher = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest() == digest


def _transfer(url, path, expected_size, cancelled, progress):
    _cancel_check(cancelled)
    target_url = urlsplit(url)
    if target_url.scheme.lower() not in ("http", "https") or not target_url.hostname:
        raise _TransferError("无效的下载地址")
    secure = target_url.scheme.lower() == "https"
    offset = path.stat().st_size if path.is_file() else 0
    headers = {"User-Agent": "JianJie-Component", "Accept-Encoding": "identity"}
    if offset:
        headers["Range"] = f"bytes={offset}-"
    request_path = target_url.path or "/"
    if target_url.query:
        request_path += "?" + target_url.query
    connection = ComponentConnection(target_url.hostname, target_url.port or (443 if secure else 80), 20, secure)
    try:
        connection.request("GET", request_path, headers=headers)
        response = connection.getresponse()
        if response.status == 206:
            match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", response.getheader("Content-Range", ""))
            if not match:
                raise _TransferError("服务器返回的续传范围无效")
            start, end, total = map(int, match.groups())
            if start != offset or total != expected_size or not start <= end < total:
                raise _TransferError("服务器返回的续传范围不匹配")
            file_mode = "ab"
        elif response.status == 200:
            # Servers may ignore Range. Start the file again in that case.
            offset, end, file_mode = 0, expected_size - 1, "wb"
        else:
            raise _TransferError(f"HTTP {response.status}")

        length = response.getheader("Content-Length")
        if length is not None and (not length.isdecimal() or int(length) != end + 1 - offset):
            raise _TransferError("组件大小不匹配")
        _cancel_check(cancelled)
        received = offset
        with path.open(file_mode) as stream:
            while True:
                _cancel_check(cancelled)
                chunk = response.read(256 * 1024)
                if not chunk:
                    break
                if received + len(chunk) > end + 1:
                    raise _TransferError("服务器返回的组件大小异常")
                stream.write(chunk)
                received += len(chunk)
                if progress:
                    progress(received, expected_size)
        if received != expected_size:
            raise _TransferError("下载中断，已保存接收的数据")
    finally:
        connection.close()


def _error_reason(error):
    if isinstance(error, _TransferError):
        return str(error)
    code = getattr(error, "winerror", None) or getattr(error, "errno", None)
    if code in (12002, 10060):
        return "下载连接超时"
    if code in (12007, 12029, 12030, 12031, 10061):
        return "无法连接下载服务器"
    if code in (12157, 12175):
        return "服务器安全连接失败"
    if code in (28, 112):
        return "存储空间不足"
    if isinstance(error, PermissionError):
        return "无法写入组件下载目录"
    if isinstance(error, ValueError):
        return "下载地址或响应格式无效"
    return f"下载连接或文件写入失败（{code or type(error).__name__}）"


def _download(path, urls, expected_size, expected_sha, cancelled, progress):
    if _verified(path, expected_size, expected_sha):
        return
    if path.is_file() and path.stat().st_size >= expected_size:
        path.unlink()
    sources = tuple(dict.fromkeys(url for url in urls if isinstance(url, str) and url))
    errors = {}
    for url in sources * 2:
        _cancel_check(cancelled)
        try:
            _transfer(url, path, expected_size, cancelled, progress)
        except InterruptedError:
            raise
        except (OSError, _TransferError, ValueError) as error:
            try:
                host = urlsplit(url).hostname or "下载源"
            except ValueError:
                host = "下载源"
            errors[host[:60]] = _error_reason(error)
        if _verified(path, expected_size, expected_sha):
            return
        if path.is_file() and path.stat().st_size >= expected_size:
            # A complete archive with an incorrect hash cannot be resumed.
            path.unlink()
            errors["组件校验"] = "SHA-256 不匹配"
    detail = "；".join(f"{host} {reason}" for host, reason in errors.items())
    raise ComponentDownloadError("组件下载失败。" + detail + "。可重试或导入本地组件包。")


@contextmanager
def component_archive(directory, urls, expected_size, expected_sha, cancelled=None, progress=None):
    """Keep partial and verified archives on disk until installation succeeds."""
    import msvcrt

    if not re.fullmatch("[0-9a-f]{64}", expected_sha) or expected_size <= 0:
        raise ComponentDownloadError("组件版本信息无效，请重新安装简截。")
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / ("component-" + expected_sha + ".part")
    lock_path = path.with_suffix(".lock")
    with lock_path.open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as error:
            raise ComponentDownloadError("组件正在下载或安装，请稍后重试。") from error
        try:
            _cancel_check(cancelled)
            _download(path, urls, expected_size, expected_sha, cancelled, progress)
            _cancel_check(cancelled)
            if progress:
                progress(expected_size, expected_size)
            yield path
            path.unlink(missing_ok=True)
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
