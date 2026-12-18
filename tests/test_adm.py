"""Comprehensive automated tests for Azhar Download Manager (ADM)."""

from __future__ import annotations

import hashlib
import http.server
import io
import json
import os
import re
import socketserver
import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

from adm.browser_integration import (
    detect_installed_browsers,
    is_native_host_registered,
    register_native_hosts,
    unregister_native_hosts,
)
from adm.config import AppSettings
from adm.http_engine import SegmentedHttpWorker, TokenBucketLimiter, probe_http_url
from adm.media_engine import MediaDownloadWorker, probe_media_url
from adm.native_host import read_native_message, write_native_message
from adm.storage import DownloadRecord, DownloadStore
from adm.utils import (
    check_free_disk_space,
    detect_category,
    expand_batch_urls,
    extract_filename_from_cd,
    is_media_site_url,
    sanitize_filename,
)


def _start_range_server(
    payload_ref: list[bytes],
    filename: str,
    etag_ref: list[str] | None = None,
    force_status: int = 0,
) -> tuple[socketserver.TCPServer, int]:
    """Start a local HTTP server supporting HEAD, ETag, and RFC 7233 Range requests."""
    encoded_fn = quote(filename)
    etag_box = etag_ref if etag_ref is not None else ['"v1-etag"']

    class _RangeHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:
            return

        def do_HEAD(self) -> None:
            if force_status:
                self.send_response(force_status)
                self.end_headers()
                return
            data = payload_ref[0]
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("ETag", etag_box[0])
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{encoded_fn}")
            self.end_headers()

        def do_GET(self) -> None:
            if force_status:
                self.send_response(force_status)
                self.end_headers()
                return
            payload = payload_ref[0]
            rng = self.headers.get("Range")
            if rng:
                m = re.match(r"bytes=(\d+)-(\d*)", rng)
                if m:
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else len(payload) - 1
                    end = min(end, len(payload) - 1)
                    data = payload[start : end + 1]
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes {start}-{end}/{len(payload)}")
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("ETag", etag_box[0])
                    self.send_header("Content-Type", "application/zip")
                    self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{encoded_fn}")
                    self.end_headers()
                    self.wfile.write(data)
                    return

            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("ETag", etag_box[0])
            self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{encoded_fn}")
            self.end_headers()
            self.wfile.write(payload)

    class _ThreadedTCP(socketserver.ThreadingMixIn, socketserver.TCPServer):
        allow_reuse_address = True
        daemon_threads = True

    srv = _ThreadedTCP(("127.0.0.1", 0), _RangeHandler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, port


class TestCategorizationAndStorage(unittest.TestCase):
    def test_extension_and_mime_classification(self) -> None:
        self.assertEqual(detect_category("setup.exe"), "Programs")
        self.assertEqual(detect_category("archive.7z"), "Compressed")
        self.assertEqual(detect_category("report.pdf"), "Documents")
        self.assertEqual(detect_category("movie.mkv"), "Video")
        self.assertEqual(detect_category("song.mp3"), "Audio")
        self.assertEqual(detect_category("photo.webp"), "Images")
        # MIME fallback when extension is missing
        self.assertEqual(detect_category("download", content_type="image/png"), "Images")
        self.assertEqual(detect_category("download", content_type="application/pdf"), "Documents")
        self.assertEqual(detect_category("download", content_type="audio/mpeg"), "Audio")
        self.assertEqual(detect_category("download", content_type="video/mp4"), "Video")
        self.assertTrue(is_media_site_url("https://www.youtube.com/watch?v=jNQXAC9IVRw"))
        self.assertFalse(is_media_site_url("https://example.com/archive.zip"))

    def test_bangla_and_cd_parsing(self) -> None:
        bangla = "পাগল করা গজল.mp4"
        self.assertEqual(sanitize_filename(bangla), bangla)
        cd = f"attachment; filename*=UTF-8''{quote(bangla)}"
        self.assertEqual(extract_filename_from_cd(cd), bangla)

    def test_batch_wildcard_expansion(self) -> None:
        urls = expand_batch_urls("https://example.com/part[01-05].zip\nhttps://youtu.be/jNQXAC9IVRw")
        self.assertEqual(len(urls), 6)
        self.assertEqual(urls[0], "https://example.com/part01.zip")
        self.assertEqual(urls[4], "https://example.com/part05.zip")

    def test_sqlite_migration_and_crash_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "test.db"
            s1 = DownloadStore(db)
            rec = s1.add(DownloadRecord(
                url="https://example.com/a.mp3",
                filename="a.mp3",
                save_dir=td,
                category="Music",
                status="Downloading",
            ))
            s1.close()

            s2 = DownloadStore(db)
            recovered = s2.get(rec.id)
            self.assertIsNotNone(recovered)
            assert recovered is not None
            self.assertEqual(recovered.status, "Paused")
            self.assertEqual(recovered.category, "Audio")
            s2.close()

    def test_disk_space_helper(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ok, free = check_free_disk_space(Path(td), 1024)
            self.assertTrue(ok)
            self.assertGreater(free, 0)
            ok_huge, _ = check_free_disk_space(Path(td), 10**18)
            self.assertFalse(ok_huge)


class TestSegmentedHttpEngine(unittest.TestCase):
    def test_8_segment_incomplete_isolation_and_sha256(self) -> None:
        payload = os.urandom(5 * 1024 * 1024)
        expected_sha = hashlib.sha256(payload).hexdigest()
        bangla_name = "পরীক্ষা_archive.zip"

        srv, port = _start_range_server([payload], bangla_name)
        try:
            url = f"http://127.0.0.1:{port}/download"
            probe = probe_http_url(url)
            self.assertEqual(probe.total_bytes, len(payload))
            self.assertTrue(probe.resumable)
            self.assertEqual(probe.filename, bangla_name)
            self.assertEqual(probe.etag, '"v1-etag"')

            with tempfile.TemporaryDirectory() as td:
                final_dir = Path(td) / "Compressed"
                inc_dir = Path(td) / "Incomplete"
                rec = DownloadRecord(
                    id=1,
                    url=url,
                    final_url=url,
                    filename=probe.filename,
                    save_dir=str(final_dir),
                    incomplete_dir=str(inc_dir),
                    total_bytes=probe.total_bytes,
                    resumable=True,
                    etag=probe.etag,
                    connections=8,
                )
                done_evt = threading.Event()
                err_holder: list[str] = []

                worker = SegmentedHttpWorker(
                    record=rec,
                    global_limiter=TokenBucketLimiter(0),
                    max_retries=2,
                    on_progress=lambda _r, _p: None,
                    on_finished=lambda _r: done_evt.set(),
                    on_paused=lambda _r: None,
                    on_error=lambda _r, m: (err_holder.append(m), done_evt.set()),
                )
                worker.start()
                self.assertTrue(done_evt.wait(timeout=20))
                self.assertEqual(err_holder, [])
                self.assertTrue(rec.full_path.exists())
                # Partial file must not remain in Incomplete/ or Compressed/
                self.assertFalse(rec.part_path.exists())
                self.assertEqual(hashlib.sha256(rec.full_path.read_bytes()).hexdigest(), expected_sha)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_pause_resume_and_etag_change_recovery(self) -> None:
        payload_v1 = os.urandom(3 * 1024 * 1024)
        payload_v2 = os.urandom(3 * 1024 * 1024)
        payload_box = [payload_v1]
        etag_box = ['"etag-v1"']

        srv, port = _start_range_server(payload_box, "file.bin", etag_ref=etag_box)
        try:
            url = f"http://127.0.0.1:{port}/file"
            with tempfile.TemporaryDirectory() as td:
                inc_dir = Path(td) / "Incomplete"
                rec = DownloadRecord(
                    id=2,
                    url=url,
                    final_url=url,
                    filename="file.bin",
                    save_dir=td,
                    incomplete_dir=str(inc_dir),
                    total_bytes=len(payload_v1),
                    resumable=True,
                    etag='"etag-v1"',
                    connections=4,
                    speed_limit_kbps=512,
                )
                paused_evt = threading.Event()
                w1 = SegmentedHttpWorker(
                    record=rec,
                    global_limiter=TokenBucketLimiter(0),
                    max_retries=1,
                    on_progress=lambda _r, _p: None,
                    on_finished=lambda _r: paused_evt.set(),
                    on_paused=lambda _r: paused_evt.set(),
                    on_error=lambda _r, _m: paused_evt.set(),
                )
                w1.start()
                time.sleep(0.6)
                w1.pause()
                self.assertTrue(paused_evt.wait(timeout=10))
                self.assertEqual(rec.status, "Paused")
                self.assertTrue(rec.part_path.exists())
                # Confirm partial file was isolated in Incomplete/
                self.assertEqual(rec.part_path.parent, inc_dir)

                # Simulate remote file changing (new ETag + new content) -> engine must restart cleanly!
                payload_box[0] = payload_v2
                etag_box[0] = '"etag-v2"'
                rec.speed_limit_kbps = 0
                done_evt = threading.Event()
                errs: list[str] = []
                w2 = SegmentedHttpWorker(
                    record=rec,
                    global_limiter=TokenBucketLimiter(0),
                    max_retries=1,
                    on_progress=lambda _r, _p: None,
                    on_finished=lambda _r: done_evt.set(),
                    on_paused=lambda _r: None,
                    on_error=lambda _r, m: (errs.append(m), done_evt.set()),
                )
                w2.start()
                self.assertTrue(done_evt.wait(timeout=20))
                self.assertEqual(errs, [])
                self.assertEqual(
                    hashlib.sha256(rec.full_path.read_bytes()).hexdigest(),
                    hashlib.sha256(payload_v2).hexdigest(),
                )
        finally:
            srv.shutdown()
            srv.server_close()

    def test_expired_url_410_handling(self) -> None:
        srv, port = _start_range_server([b"x"], "expired.zip", force_status=410)
        try:
            url = f"http://127.0.0.1:{port}/expired.zip"
            with tempfile.TemporaryDirectory() as td:
                rec = DownloadRecord(id=3, url=url, final_url=url, filename="expired.zip", save_dir=td)
                err_evt = threading.Event()
                errs: list[str] = []
                w = SegmentedHttpWorker(
                    record=rec,
                    global_limiter=TokenBucketLimiter(0),
                    max_retries=0,
                    on_progress=lambda _r, _p: None,
                    on_finished=lambda _r: err_evt.set(),
                    on_paused=lambda _r: err_evt.set(),
                    on_error=lambda _r, m: (errs.append(m), err_evt.set()),
                )
                w.start()
                self.assertTrue(err_evt.wait(timeout=10))
                self.assertTrue(errs and "410" in errs[0])
        finally:
            srv.shutdown()
            srv.server_close()


class TestBrowserIntegrationAndNativeHost(unittest.TestCase):
    def test_native_messaging_framing(self) -> None:
        buf = io.BytesIO()
        payload = {"action": "ping", "browser": "firefox"}
        write_native_message(payload, stream=buf)
        buf.seek(0)
        decoded = read_native_message(stream=buf)
        self.assertEqual(decoded, payload)

    def test_browser_detection_and_registry_roundtrip(self) -> None:
        detected = detect_installed_browsers()
        self.assertIn("chrome", detected)
        self.assertIn("edge", detected)
        self.assertIn("firefox", detected)

        was_reg = {b: is_native_host_registered(b) for b in ("chrome", "edge", "firefox")}
        res = register_native_hosts(["chrome", "edge", "firefox"])
        self.assertTrue(all(res.values()))
        for b in ("chrome", "edge", "firefox"):
            self.assertTrue(is_native_host_registered(b))

        # Restore prior registration state cleanly
        to_unreg = [b for b, prev in was_reg.items() if not prev]
        if to_unreg:
            unregister_native_hosts(to_unreg)


class TestYouTubeAndMediaEngine(unittest.TestCase):
    def test_live_youtube_probe_and_mp3_extraction(self) -> None:
        url = "https://www.youtube.com/watch?v=jNQXAC9IVRw"
        probe = probe_media_url(url)
        self.assertEqual(probe.error, "")
        self.assertTrue(probe.video_options, "Expected real available video options")
        # "Me at the zoo" is max 240p — confirm unavailable 2160p/1080p are NOT falsely shown!
        heights = [v.height for v in probe.video_options]
        self.assertNotIn(2160, heights)
        self.assertNotIn(1080, heights)
        self.assertTrue(any(a.format_name == "MP3" for a in probe.audio_options))

        # Live MP3 audio extraction via bundled FFmpeg into Audio/ with Temporary/ staging
        with tempfile.TemporaryDirectory() as td:
            audio_dir = Path(td) / "Audio"
            temp_dir = Path(td) / "Temporary"
            rec = DownloadRecord(
                id=99,
                url=url,
                filename=f"{probe.title}.mp3",
                save_dir=str(audio_dir),
                category="Audio",
                kind="media",
                quality="Audio Only",
                audio_format="MP3",
                audio_bitrate="192k",
            )
            done = threading.Event()
            errs: list[str] = []
            w = MediaDownloadWorker(
                record=rec,
                effective_speed_limit_kbps=0,
                temp_dir=temp_dir,
                on_progress=lambda _r, _p: None,
                on_finished=lambda _r: done.set(),
                on_paused=lambda _r: done.set(),
                on_error=lambda _r, m: (errs.append(m), done.set()),
            )
            w.start()
            self.assertTrue(done.wait(timeout=60), "MP3 extraction timed out")
            self.assertEqual(errs, [])
            self.assertTrue(rec.full_path.exists())
            self.assertEqual(rec.full_path.suffix.lower(), ".mp3")
            self.assertGreater(rec.full_path.stat().st_size, 10_000)


class TestQtUIAndBridgeAPI(unittest.TestCase):
    def test_mainwindow_dialogs_and_bridge_endpoints(self) -> None:
        from PySide6.QtWidgets import QApplication
        from adm.dialogs import AddDownloadDialog, BatchDownloadDialog, SettingsDialog
        from adm.main_window import MainWindow

        from unittest.mock import patch

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as td:
            with patch.object(AppSettings, "settings_file", return_value=Path(td) / "settings.json"):
                settings = AppSettings(base_download_dir=td, minimize_to_tray=False, show_drop_target=False)
                store = DownloadStore(Path(td) / "ui_test.db")
                win = MainWindow(settings, store, bridge_port=0)
                try:
                    port = win.manager.bridge_port
                    self.assertGreater(port, 0)
                    win.show()
                    app.processEvents()

                    # Test Chrome/Edge/Firefox heartbeat + /ping + /history + /settings
                    for b in ("chrome", "edge", "firefox"):
                        with urlopen(f"http://127.0.0.1:{port}/ping?browser={b}", timeout=5) as resp:
                            data = json.loads(resp.read().decode("utf-8"))
                            self.assertTrue(data["ok"])
                            self.assertTrue(data["connectedBrowsers"][b])

                    with urlopen(f"http://127.0.0.1:{port}/history", timeout=5) as resp:
                        h = json.loads(resp.read().decode("utf-8"))
                        self.assertTrue(h["ok"])

                    req = Request(
                        f"http://127.0.0.1:{port}/settings",
                        data=json.dumps({"interceptCategories": {"Images": False}}).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urlopen(req, timeout=5) as resp:
                        sdata = json.loads(resp.read().decode("utf-8"))
                        self.assertTrue(sdata["ok"])
                        self.assertFalse(sdata["interceptCategories"]["Images"])

                    # Verify dialogs instantiate cleanly
                    sdlg = SettingsDialog(settings, manager=win.manager, parent=win)
                    self.assertEqual(sdlg.br_table.rowCount(), 5)
                    sdlg.close()

                    adlg = AddDownloadDialog(settings, parent=win)
                    adlg.close()

                    bdlg = BatchDownloadDialog(settings, parent=win)
                    bdlg.close()

                    # Verify single-instance mutex + /activate restoring a tray-hidden window!
                    from main import SingleInstanceGuard, notify_existing_instance

                    g1 = SingleInstanceGuard("Local\\AzharDM_UnitTest_SingleInstance_Mutex")
                    g2 = SingleInstanceGuard("Local\\AzharDM_UnitTest_SingleInstance_Mutex")
                    try:
                        self.assertTrue(g1.acquire())
                        self.assertFalse(g2.acquire())
                        self.assertTrue(g2.already_running)
                    finally:
                        g1.release()
                        g2.release()

                    win.hide()
                    app.processEvents()
                    self.assertFalse(win.isVisible())
                    self.assertTrue(notify_existing_instance(port=port, retries=2))
                    app.processEvents()
                    self.assertTrue(win.isVisible(), "Window did not restore when /activate was called!")

                    # Verify starting a download automatically opens the real-time IDM ProgressPopupDialog!
                    win.settings.show_progress_popup = True
                    rec = win.manager.add_download(
                        url="http://127.0.0.1:1/test.bin",
                        filename="popup_test.bin",
                        save_dir=td,
                        start_now=True,
                    )
                    app.processEvents()
                    self.assertIn(rec.id, win._progress_popups, "IDM real-time progress popup did not auto-open!")
                    popup = win._progress_popups[rec.id]
                    self.assertTrue(popup.isVisible())
                    self.assertIsNone(popup.parent(), "Progress popup must be an independent top-level window!")
                    from PySide6.QtCore import Qt
                    self.assertTrue(bool(popup.windowFlags() & Qt.WindowType.WindowMinimizeButtonHint))
                    self.assertIn("Minimize", popup.min_btn.text())
                    win.manager.pause_download(rec.id)
                    popup.close()
                finally:
                    win._really_quitting = True
                    win.close()
                app.processEvents()


class TestExtensionPackagesAndStoreCompliance(unittest.TestCase):
    def test_all_browser_extension_zips_are_store_ready(self) -> None:
        import zipfile
        from scripts.package_extensions import BROWSER_PACKAGES, PACKAGES_DIR, package_all

        package_all()
        for zip_name, _src_dir, _label in BROWSER_PACKAGES:
            zp = PACKAGES_DIR / zip_name
            self.assertTrue(zp.is_file(), f"Missing extension zip: {zp}")
            with zipfile.ZipFile(zp, "r") as zf:
                names = zf.namelist()
                self.assertIn("manifest.json", names, f"{zip_name}: manifest.json must be at archive root")
                self.assertFalse(any("\\" in n for n in names), f"{zip_name}: must use POSIX '/' paths")
                self.assertIsNone(zf.testzip())
                manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
                self.assertLessEqual(
                    len(manifest["description"]),
                    132,
                    f"{zip_name}: description exceeds Edge/Chrome 132-char store limit",
                )
                for icon_path in manifest["icons"].values():
                    self.assertIn(icon_path, names, f"{zip_name}: missing icon {icon_path}")

    def test_native_host_whitelists_both_online_store_and_offline_unpacked(self) -> None:
        from unittest.mock import patch
        import adm.browser_integration as bi

        self.assertEqual(bi.EDGE_STORE_EXT_ID, "plkfkbdjadacdeaknfcbocopkimcfhci")
        with tempfile.TemporaryDirectory() as td:
            with patch.object(bi, "get_native_host_dir", return_value=Path(td)):
                launcher = bi._create_native_host_launcher()
                manifests = bi._write_native_manifests(launcher)
                self.assertIn("brave", manifests)
                chromium_data = json.loads(manifests["chrome"].read_text(encoding="utf-8"))
                origins = chromium_data["allowed_origins"]
                # Both the official Microsoft Edge Store Extension ID AND the standard Offline Unpacked ID must be present
                self.assertIn(f"chrome-extension://{bi.EDGE_STORE_EXT_ID}/", origins)
                self.assertIn("chrome-extension://fplaogomcjnplfaophmbdpjjifbcpcoc/", origins)


if __name__ == "__main__":
    unittest.main()
