import hashlib
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import component_download as download
import ocr_engine


DATA = b"verified optional component"
DIGEST = hashlib.sha256(DATA).hexdigest()
SOURCES = ("https://official.example/component.zip", "https://backup.example/component.zip")


class Response:
    def __init__(self, status, chunks, **headers):
        self.status = status
        self.chunks = iter(chunks)
        self.headers = headers

    def getheader(self, name, default=None):
        return self.headers.get(name, default)

    def read(self, size):
        chunk = next(self.chunks, b"")
        if isinstance(chunk, Exception):
            raise chunk
        return chunk


def remaining(offset):
    return Response(206, [DATA[offset:]], **{
        "Content-Range": f"bytes {offset}-{len(DATA)-1}/{len(DATA)}",
        "Content-Length": str(len(DATA)-offset),
    })


class DownloadTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1] / "build")
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / ("component-" + DIGEST + ".part")

    def run_with(self, responses):
        calls = []
        queue = iter(responses)

        class Connection:
            def __init__(self, host, port, timeout, secure):
                self.host = host
                self.response = next(queue)

            def request(self, method, path, headers):
                calls.append((self.host, headers.get("Range")))

            def getresponse(self):
                return self.response

            def close(self):
                pass

        return patch.object(download, "ComponentConnection", Connection), calls

    def open_archive(self, cancelled=None):
        return download.component_archive(self.directory.name, SOURCES, len(DATA), DIGEST, cancelled)

    def test_fallback_resumes_after_interrupted_primary(self):
        first = Response(200, [DATA[:8], OSError(12002, "timed out")], **{"Content-Length": str(len(DATA))})
        fake, calls = self.run_with([first, remaining(8)])
        with fake, self.open_archive() as archive:
            self.assertEqual(archive.read_bytes(), DATA)
        self.assertEqual(calls, [("official.example", None), ("backup.example", "bytes=8-")])
        self.assertFalse(self.path.exists())

    def test_resumed_server_may_return_full_body(self):
        self.path.write_bytes(DATA[:8])
        fake, calls = self.run_with([Response(200, [DATA])])
        with fake, self.open_archive() as archive:
            self.assertEqual(DATA, archive.read_bytes())
        self.assertEqual(calls[0][1], "bytes=8-")

    def test_incorrect_range_is_not_appended(self):
        self.path.write_bytes(DATA[:7])
        fake, calls = self.run_with([remaining(2), remaining(7)])
        with fake, self.open_archive() as archive:
            self.assertEqual(DATA, archive.read_bytes())
        self.assertEqual(calls, [("official.example", "bytes=7-"), ("backup.example", "bytes=7-")])

    def test_hash_mismatch_restarts_at_backup(self):
        fake, calls = self.run_with([Response(200, [b"x" * len(DATA)]), Response(200, [DATA])])
        with fake, self.open_archive() as archive:
            self.assertEqual(DATA, archive.read_bytes())
        self.assertEqual(calls, [("official.example", None), ("backup.example", None)])

    def test_cancel_retains_partial_for_next_open(self):
        cancelled = threading.Event()

        class CancellingResponse(Response):
            def read(self, size):
                cancelled.set()
                return DATA[:5]

        fake, _ = self.run_with([CancellingResponse(200, [])])
        with fake, self.assertRaises(InterruptedError), self.open_archive(cancelled):
            pass
        self.assertEqual(self.path.read_bytes(), DATA[:5])
        cancelled.clear()
        fake, calls = self.run_with([remaining(5)])
        with fake, self.open_archive(cancelled) as archive:
            self.assertEqual(DATA, archive.read_bytes())
        self.assertEqual(calls[0][1], "bytes=5-")

    def test_retries_and_final_error_preserve_partial_file(self):
        self.path.write_bytes(DATA[:3])
        fake, calls = self.run_with([Response(503, []) for _ in range(4)])
        with fake, self.assertRaisesRegex(download.ComponentDownloadError, "HTTP 503"), self.open_archive():
            pass
        self.assertEqual(self.path.read_bytes(), DATA[:3])
        self.assertEqual([host for host, _ in calls], ["official.example", "backup.example"] * 2)

    def test_failed_install_reuses_verified_download(self):
        fake, calls = self.run_with([Response(200, [DATA])])
        with fake, self.assertRaises(PermissionError), self.open_archive():
            raise PermissionError("locked installer")
        self.assertEqual(self.path.read_bytes(), DATA)
        fake, second = self.run_with([])
        with fake, self.open_archive() as archive:
            self.assertEqual(archive.read_bytes(), DATA)
        self.assertEqual(len(calls), 1)
        self.assertEqual(second, [])
        self.assertFalse(self.path.exists())

    def test_overlapping_install_cannot_modify_archive(self):
        self.path.write_bytes(DATA)
        with self.open_archive():
            with self.assertRaisesRegex(download.ComponentDownloadError, "正在下载或安装"), self.open_archive():
                pass
            self.assertEqual(self.path.read_bytes(), DATA)


class OCRInstallTests(unittest.TestCase):
    def test_interrupted_replacement_restores_existing_component(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1] / "build") as temp:
            parent = Path(temp)
            root = parent / "ocr"
            root.mkdir()
            (root / "old.txt").write_text("existing component")
            archive = parent / "validated.zip"
            with zipfile.ZipFile(archive, "w") as pack:
                pack.writestr("ocr_worker.exe", b"x" * 110000)
            sha = hashlib.sha256(archive.read_bytes()).hexdigest()
            original_replace = os.replace

            def reject_new(source, destination):
                if Path(source).name == "new":
                    raise PermissionError("busy installation")
                original_replace(source, destination)

            with patch.object(ocr_engine, "component_dir", return_value=root), \
                    patch.object(ocr_engine, "OCR_RUNTIME_BYTES", archive.stat().st_size), \
                    patch.object(ocr_engine, "OCR_RUNTIME_SHA256", sha), \
                    patch.object(ocr_engine.os, "replace", side_effect=reject_new):
                with self.assertRaises(PermissionError):
                    ocr_engine.install_component_archive(archive)
            self.assertEqual((root / "old.txt").read_text(), "existing component")


if __name__ == "__main__":
    unittest.main()
