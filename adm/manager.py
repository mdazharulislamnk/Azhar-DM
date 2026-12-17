"""Central DownloadManager coordinating queues, scheduler, speed limiter, and browser bridge API."""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from PySide6.QtCore import QObject, QTimer, Signal

from adm.config import AppSettings, BRIDGE_HOST, BRIDGE_PORT
from adm.http_engine import SegmentedHttpWorker, TokenBucketLimiter
from adm.media_engine import MediaDownloadWorker, probe_media_url
from adm.storage import DownloadRecord, DownloadStore
from adm.utils import build_unique_path, detect_category, is_media_site_url, run_completion_power_action


class DownloadManager(QObject):
    """Qt-integrated orchestrator for all active/queued/completed downloads and browser bridge."""

    record_added = Signal(int)
    record_started = Signal(int)
    record_updated = Signal(int)
    record_completed = Signal(int)
    record_error = Signal(int, str)
    record_removed = Signal(int)
    browser_url_received = Signal(dict)  # From Chrome/Edge/Firefox extension bridge
    activate_requested = Signal()        # Single-instance second-launch wakeup
    queue_finished_action = Signal(str)

    def __init__(self, settings: AppSettings, store: DownloadStore, bridge_port: int = BRIDGE_PORT) -> None:
        super().__init__()
        self.settings = settings
        self.store = store
        self.bridge_port = bridge_port
        self._lock = threading.RLock()

        # Ensure all category + Incomplete/ + Temporary/ directories exist
        self.settings.ensure_workspace_dirs()

        self._records: dict[int, DownloadRecord] = {}
        self._workers: dict[int, SegmentedHttpWorker | MediaDownloadWorker] = {}
        self._browser_heartbeats: dict[str, float] = {}  # {"chrome": monotonic_ts, ...}
        self._global_limiter = TokenBucketLimiter(
            settings.global_speed_limit_kbps * 1024 if settings.speed_limiter_enabled else 0
        )

        # Load persisted downloads from SQLite (never removes existing records)
        for rec in self.store.list_all():
            self._records[rec.id] = rec

        # Local HTTP bridge server for Chrome, Edge, and Firefox extensions
        self._bridge_server: ThreadingHTTPServer | None = None
        self._start_bridge_server()

        # Scheduler check timer (every 15 seconds)
        self._sched_timer = QTimer(self)
        self._sched_timer.setInterval(15_000)
        self._sched_timer.timeout.connect(self._check_scheduler)
        self._sched_timer.start()
        self._last_sched_minute = ""

    # ---------------------- Browser Connection Tracking ---------------------- #
    def record_browser_heartbeat(self, browser: str) -> None:
        key = (browser or "").strip().lower()
        if key in ("chrome", "edge", "firefox", "brave", "opera"):
            with self._lock:
                self._browser_heartbeats[key] = time.monotonic()

    def is_browser_connected(self, browser: str, ttl_seconds: float = 90.0) -> bool:
        key = (browser or "").strip().lower()
        with self._lock:
            ts = self._browser_heartbeats.get(key)
        return ts is not None and (time.monotonic() - ts) <= ttl_seconds

    def get_connected_browsers(self) -> dict[str, bool]:
        return {b: self.is_browser_connected(b) for b in ("chrome", "edge", "firefox", "brave", "opera")}

    # ---------------------- Settings & Speed Limiter ---------------------- #
    def apply_settings(self) -> None:
        self.settings.ensure_workspace_dirs()
        rate = (
            self.settings.global_speed_limit_kbps * 1024
            if self.settings.speed_limiter_enabled and self.settings.global_speed_limit_kbps > 0
            else 0
        )
        self._global_limiter.set_rate(rate)
        self._pump_queue()

    def set_global_speed_limiter(self, enabled: bool, kbps: int) -> None:
        self.settings.speed_limiter_enabled = enabled
        self.settings.global_speed_limit_kbps = max(0, kbps)
        self.settings.save()
        self.apply_settings()

    def set_download_speed_limit(self, download_id: int, kbps: int) -> None:
        with self._lock:
            rec = self._records.get(download_id)
            worker = self._workers.get(download_id)
            if rec:
                rec.speed_limit_kbps = max(0, kbps)
                self.store.update(rec)
            if worker:
                worker.set_local_speed_limit(kbps)

    # ---------------------- Record Access ---------------------- #
    def get_record(self, download_id: int) -> DownloadRecord | None:
        with self._lock:
            return self._records.get(download_id)

    def all_records(self) -> list[DownloadRecord]:
        with self._lock:
            return sorted(self._records.values(), key=lambda r: r.id, reverse=True)

    def total_active_speed(self) -> float:
        with self._lock:
            return sum(
                r.speed_bps for r in self._records.values() if r.status == "Downloading"
            )

    def active_count(self) -> int:
        with self._lock:
            return len(self._workers)

    # ---------------------- Create / Control Downloads ---------------------- #
    def add_download(
        self,
        url: str,
        filename: str,
        save_dir: str | Path = "",
        category: str = "",
        kind: str = "",
        quality: str = "Best Available",
        total_bytes: int = 0,
        resumable: bool = True,
        final_url: str = "",
        headers: dict[str, str] | None = None,
        cookies_str: str = "",
        queue_name: str = "Main Queue",
        description: str = "",
        etag: str = "",
        last_modified: str = "",
        content_type: str = "",
        source_browser: str = "",
        media_format_id: str = "",
        audio_format: str = "M4A",
        audio_bitrate: str = "192k",
        video_container: str = "MP4",
        connections: int = 0,
        speed_limit_kbps: int = 0,
        start_now: bool = True,
    ) -> DownloadRecord:
        detected_kind = kind or ("media" if is_media_site_url(url) else "http")
        is_audio_media = detected_kind == "media" and (quality == "Audio Only" or category == "Audio")
        is_video_media = detected_kind == "media" and not is_audio_media
        cat = category or detect_category(
            filename,
            is_audio_media=is_audio_media,
            is_video_media=is_video_media,
            content_type=content_type,
        )
        if cat == "Music":
            cat = "Audio"

        target_dir = Path(save_dir) if save_dir else self.settings.get_category_dir(cat)
        unique_path = build_unique_path(target_dir, filename)

        rec = DownloadRecord(
            url=url,
            final_url=final_url or url,
            filename=unique_path.name,
            save_dir=str(unique_path.parent),
            category=cat,
            kind=detected_kind,
            quality=quality,
            status="Queued" if start_now else "Paused",
            total_bytes=total_bytes,
            downloaded_bytes=0,
            resumable=resumable,
            headers_json=json.dumps(headers or {}),
            cookies_str=cookies_str or "",
            queue_name=queue_name,
            speed_limit_kbps=max(0, speed_limit_kbps),
            connections=connections if connections > 0 else self.settings.max_connections,
            description=description,
            etag=etag,
            last_modified=last_modified,
            content_type=content_type,
            source_browser=source_browser,
            incomplete_dir=str(self.settings.get_incomplete_dir()),
            media_format_id=media_format_id,
            audio_format=audio_format,
            audio_bitrate=audio_bitrate,
            video_container=video_container,
        )
        self.store.add(rec)
        with self._lock:
            self._records[rec.id] = rec

        self.record_added.emit(rec.id)
        if start_now:
            self.start_download(rec.id)
        return rec

    def start_download(self, download_id: int, force: bool = False) -> bool:
        with self._lock:
            rec = self._records.get(download_id)
            if not rec or rec.status == "Completed":
                return False
            if download_id in self._workers:
                return False

            if not force and len(self._workers) >= self.settings.max_concurrent:
                rec.status = "Queued"
                self.store.update(rec)
                self.record_updated.emit(download_id)
                return False

            if not rec.incomplete_dir:
                rec.incomplete_dir = str(self.settings.get_incomplete_dir())

            rec.status = "Downloading"
            rec.error_msg = ""
            self.store.update(rec)

            if rec.kind == "media":
                eff_limit = (
                    self.settings.global_speed_limit_kbps
                    if self.settings.speed_limiter_enabled
                    else 0
                )
                worker: SegmentedHttpWorker | MediaDownloadWorker = MediaDownloadWorker(
                    record=rec,
                    effective_speed_limit_kbps=eff_limit,
                    temp_dir=self.settings.get_temporary_dir(),
                    on_progress=self._on_worker_progress,
                    on_finished=self._on_worker_finished,
                    on_paused=self._on_worker_paused,
                    on_error=self._on_worker_error,
                )
            else:
                worker = SegmentedHttpWorker(
                    record=rec,
                    global_limiter=self._global_limiter,
                    max_retries=self.settings.auto_retry_count,
                    on_progress=self._on_worker_progress,
                    on_finished=self._on_worker_finished,
                    on_paused=self._on_worker_paused,
                    on_error=self._on_worker_error,
                )

            self._workers[download_id] = worker
            worker.start()

        self.record_started.emit(download_id)
        self.record_updated.emit(download_id)
        return True

    def restart_download(self, download_id: int) -> bool:
        """Reset progress, remove partial file, and start fresh from byte 0."""
        self.pause_download(download_id)
        with self._lock:
            rec = self._records.get(download_id)
            if not rec:
                return False
            # Clean any existing partial or completed file for clean restart
            if rec.part_path.exists():
                try:
                    rec.part_path.unlink()
                except Exception:
                    pass
            rec.downloaded_bytes = 0
            rec.percent = 0.0
            rec.segments_json = "[]"
            rec.segments_live = []
            rec.error_msg = ""
            rec.completed_at = ""
            rec.status = "Paused"
            self.store.update(rec)
        return self.start_download(download_id, force=True)

    def pause_download(self, download_id: int) -> None:
        with self._lock:
            worker = self._workers.get(download_id)
            rec = self._records.get(download_id)
            if worker:
                worker.pause()
            elif rec and rec.status == "Queued":
                rec.status = "Paused"
                self.store.update(rec)
                self.record_updated.emit(download_id)

    def pause_all(self) -> None:
        with self._lock:
            ids = list(self._workers.keys()) + [
                r.id for r in self._records.values() if r.status == "Queued"
            ]
        for did in set(ids):
            self.pause_download(did)

    def start_queue(self, queue_name: str = "Main Queue") -> None:
        with self._lock:
            candidates = [
                r.id for r in sorted(self._records.values(), key=lambda x: x.id)
                if r.queue_name == queue_name and r.status in ("Paused", "Queued", "Error")
            ]
            for did in candidates:
                self._records[did].status = "Queued"
                self.store.update(self._records[did])
                self.record_updated.emit(did)
        self._pump_queue()

    def delete_download(self, download_id: int, delete_from_disk: bool = False) -> None:
        with self._lock:
            worker = self._workers.pop(download_id, None)
            rec = self._records.pop(download_id, None)
        if worker:
            worker.cancel()
        if rec:
            if rec.part_path.exists():
                try:
                    rec.part_path.unlink()
                except Exception:
                    pass
            if delete_from_disk and rec.full_path.exists():
                try:
                    rec.full_path.unlink()
                except Exception:
                    pass
            self.store.delete(download_id)
            self.record_removed.emit(download_id)
        self._pump_queue()

    def _pump_queue(self) -> None:
        with self._lock:
            slots = self.settings.max_concurrent - len(self._workers)
            if slots <= 0:
                return
            queued = [
                r.id for r in sorted(self._records.values(), key=lambda x: x.id)
                if r.status == "Queued" and r.id not in self._workers
            ]
        for did in queued[:slots]:
            self.start_download(did)

    # ---------------------- Worker Callbacks ---------------------- #
    def _on_worker_progress(self, rec: DownloadRecord, persist: bool) -> None:
        if persist:
            self.store.update(rec)
        self.record_updated.emit(rec.id)

    def _on_worker_finished(self, rec: DownloadRecord) -> None:
        rec.completed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._lock:
            self._workers.pop(rec.id, None)
        self.store.update(rec)
        self.record_updated.emit(rec.id)
        self.record_completed.emit(rec.id)
        self._pump_queue()
        self._check_queue_all_done()

    def _on_worker_paused(self, rec: DownloadRecord) -> None:
        with self._lock:
            self._workers.pop(rec.id, None)
        self.store.update(rec)
        self.record_updated.emit(rec.id)
        self._pump_queue()

    def _on_worker_error(self, rec: DownloadRecord, message: str) -> None:
        with self._lock:
            self._workers.pop(rec.id, None)
        self.store.update(rec)
        self.record_updated.emit(rec.id)
        self.record_error.emit(rec.id, message)
        self._pump_queue()

    # ---------------------- Scheduler ---------------------- #
    def _check_scheduler(self) -> None:
        sched = self.settings.scheduler
        if not sched.get("enabled"):
            return
        now_hm = datetime.now().strftime("%H:%M")
        if now_hm == self._last_sched_minute:
            return
        self._last_sched_minute = now_hm

        if now_hm == sched.get("start_time"):
            self.start_queue(sched.get("queue_name", "Main Queue"))
        if sched.get("stop_enabled") and now_hm == sched.get("stop_time"):
            self.pause_all()

    def _check_queue_all_done(self) -> None:
        with self._lock:
            remaining = [
                r for r in self._records.values()
                if r.status in ("Downloading", "Merging", "Queued")
            ]
        if not remaining:
            sched = self.settings.scheduler
            action = sched.get("on_complete_action", "None") if sched.get("enabled") else "NotifyOnly"
            self.queue_finished_action.emit(action)
            if sched.get("enabled") and action in ("Sleep PC", "Shutdown PC"):
                run_completion_power_action(action)

    # ---------------------- Browser Extension Local Bridge API ---------------------- #
    def _start_bridge_server(self) -> None:
        manager = self

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def _send_json(self, code: int, body: dict[str, Any]) -> None:
                raw = json.dumps(body).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Headers", "Content-Type, X-ADM-Token")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_OPTIONS(self) -> None:
                self._send_json(200, {"ok": True})

            def do_GET(self) -> None:
                parsed = urlparse(self.path)
                path = parsed.path
                qs = parse_qs(parsed.query)
                if "browser" in qs and qs["browser"]:
                    manager.record_browser_heartbeat(qs["browser"][0])
                if "extId" in qs and qs["extId"] and len(qs["extId"][0]) == 32:
                    # Auto-whitelist the user's loaded Chromium extension ID in Native Messaging Host manifest!
                    try:
                        from adm.browser_integration import register_native_hosts
                        ext_id = qs["extId"][0]
                        if ext_id not in getattr(manager, "_registered_ext_ids", set()):
                            if not hasattr(manager, "_registered_ext_ids"):
                                manager._registered_ext_ids = set()
                            manager._registered_ext_ids.add(ext_id)
                            register_native_hosts(
                                ["chrome", "edge", "brave"],
                                chrome_extension_ids=sorted(manager._registered_ext_ids),
                            )
                    except Exception:
                        pass

                if path == "/ping":
                    self._send_json(200, {
                        "ok": True,
                        "app": "Azhar Download Manager",
                        "version": "1.0.0",
                        "activeCount": manager.active_count(),
                        "totalSpeedBps": manager.total_active_speed(),
                        "interceptionEnabled": manager.settings.browser_interception_enabled,
                        "interceptCategories": manager.settings.intercept_categories,
                        "connectedBrowsers": manager.get_connected_browsers(),
                    })
                elif path == "/history":
                    items = [
                        {
                            "id": r.id,
                            "filename": r.filename,
                            "url": r.url,
                            "category": r.category,
                            "status": r.status,
                            "totalBytes": r.total_bytes,
                            "percent": round(r.percent, 1),
                            "createdAt": r.created_at,
                        }
                        for r in manager.all_records()[:25]
                    ]
                    self._send_json(200, {"ok": True, "items": items})
                elif path == "/settings":
                    self._send_json(200, {
                        "ok": True,
                        "interceptionEnabled": manager.settings.browser_interception_enabled,
                        "interceptCategories": manager.settings.intercept_categories,
                        "autoStartIntercepted": manager.settings.auto_start_intercepted,
                    })
                elif path == "/activate":
                    manager.activate_requested.emit()
                    self._send_json(200, {"ok": True, "activated": True})
                else:
                    self._send_json(404, {"ok": False})

            def do_POST(self) -> None:
                parsed = urlparse(self.path)
                path = parsed.path
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    raw = self.rfile.read(min(length, 2_097_152))
                    payload = json.loads(raw.decode("utf-8")) if raw else {}
                except Exception as exc:
                    self._send_json(400, {"ok": False, "error": f"Invalid JSON: {exc}"})
                    return

                if isinstance(payload, dict) and payload.get("sourceBrowser"):
                    manager.record_browser_heartbeat(str(payload["sourceBrowser"]))

                if path == "/add":
                    if not isinstance(payload, dict) or not payload.get("url"):
                        self._send_json(400, {"ok": False, "error": "Missing url"})
                        return
                    manager.browser_url_received.emit(payload)
                    self._send_json(200, {"ok": True})
                elif path == "/probe-media":
                    url = str(payload.get("url") or "").strip()
                    if not url:
                        self._send_json(400, {"ok": False, "error": "Missing url"})
                        return
                    res = probe_media_url(url)
                    self._send_json(200, {"ok": not bool(res.error), **res.to_dict()})
                elif path == "/settings":
                    if "interceptionEnabled" in payload:
                        manager.settings.browser_interception_enabled = bool(payload["interceptionEnabled"])
                    if isinstance(payload.get("interceptCategories"), dict):
                        for k, v in payload["interceptCategories"].items():
                            if k in manager.settings.intercept_categories:
                                manager.settings.intercept_categories[k] = bool(v)
                    manager.settings.save()
                    self._send_json(200, {
                        "ok": True,
                        "interceptionEnabled": manager.settings.browser_interception_enabled,
                        "interceptCategories": manager.settings.intercept_categories,
                    })
                elif path == "/activate":
                    manager.activate_requested.emit()
                    self._send_json(200, {"ok": True, "activated": True})
                else:
                    self._send_json(404, {"ok": False})

        try:
            class _BridgeServer(ThreadingHTTPServer):
                allow_reuse_address = True
                daemon_threads = True

            self._bridge_server = _BridgeServer((BRIDGE_HOST, self.bridge_port), _Handler)
            self.bridge_port = int(self._bridge_server.server_address[1])
            threading.Thread(target=self._bridge_server.serve_forever, daemon=True).start()
        except Exception:
            self._bridge_server = None

    def shutdown(self) -> None:
        self._sched_timer.stop()
        self.pause_all()
        if self._bridge_server:
            try:
                self._bridge_server.shutdown()
            except Exception:
                pass
        self.store.close()
