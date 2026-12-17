"""IDM-style multi-connection dynamic segmented HTTP/HTTPS download engine."""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import requests
from requests.adapters import HTTPAdapter

from adm.storage import DownloadRecord
from adm.utils import check_free_disk_space, extract_filename_from_cd, format_bytes, guess_filename_from_url

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

MIN_SPLIT_BYTES = 512 * 1024  # 512 KB minimum remaining to split dynamically
CHUNK_SIZE = 256 * 1024       # 256 KB high-throughput socket read buffer

_HTTP_PROBE_CACHE: dict[str, tuple[float, "HttpProbeResult"]] = {}
_HTTP_PROBE_CACHE_LOCK = threading.Lock()
_HTTP_PROBE_TTL = 120.0


class TokenBucketLimiter:
    """Thread-safe dynamic token-bucket speed limiter (bytes/sec)."""

    def __init__(self, rate_bps: int = 0) -> None:
        self._lock = threading.Lock()
        self._rate = max(0, int(rate_bps))
        self._tokens = float(self._rate)
        self._last = time.monotonic()

    def set_rate(self, rate_bps: int) -> None:
        with self._lock:
            self._rate = max(0, int(rate_bps))
            self._tokens = min(self._tokens, float(self._rate))
            self._last = time.monotonic()

    @property
    def rate(self) -> int:
        with self._lock:
            return self._rate

    def acquire(self, num_bytes: int, stop_event: threading.Event) -> None:
        while not stop_event.is_set():
            with self._lock:
                rate = self._rate
                if rate <= 0:
                    return
                now = time.monotonic()
                elapsed = now - self._last
                self._last = now
                self._tokens = min(float(rate), self._tokens + elapsed * rate)
                if self._tokens >= num_bytes:
                    self._tokens -= num_bytes
                    return
                needed = (num_bytes - self._tokens) / rate
            time.sleep(min(0.15, max(0.01, needed)))


@dataclass
class HttpProbeResult:
    url: str
    final_url: str
    filename: str
    total_bytes: int
    resumable: bool
    content_type: str = ""
    etag: str = ""
    last_modified: str = ""
    status_code: int = 0
    error: str = ""


def _build_request_headers(
    extra_headers: dict[str, str] | None = None,
    cookies_str: str = "",
) -> dict[str, str]:
    headers: dict[str, str] = {
        "User-Agent": DEFAULT_USER_AGENT,
        "Accept": "*/*",
        "Accept-Encoding": "identity",
    }
    if extra_headers:
        for k, v in extra_headers.items():
            if k and v:
                headers[k] = v
    if cookies_str and "Cookie" not in headers and "cookie" not in headers:
        headers["Cookie"] = cookies_str
    return headers


def probe_http_url(
    url: str,
    headers: dict[str, str] | None = None,
    cookies_str: str = "",
    timeout: int = 8,
    use_cache: bool = True,
) -> HttpProbeResult:
    """Fast 1-round-trip HTTP(S) probe (Range 0-0 GET -> HEAD fallback) with short TTL cache."""
    if use_cache:
        with _HTTP_PROBE_CACHE_LOCK:
            cached = _HTTP_PROBE_CACHE.get(url)
            if cached and (time.monotonic() - cached[0]) <= _HTTP_PROBE_TTL:
                return cached[1]

    req_headers = _build_request_headers(headers, cookies_str)
    session = requests.Session()
    session.headers.update(req_headers)

    final_url = url
    total_bytes = 0
    resumable = False
    content_type = ""
    etag = ""
    last_modified = ""
    status_code = 0
    cd_header = None
    last_exc: Exception | None = None

    # 1. Single fast Range: bytes=0-0 GET gives final URL, filename, exact size, AND Range support in 1 round-trip!
    try:
        range_headers = dict(req_headers)
        range_headers["Range"] = "bytes=0-0"
        with session.get(url, headers=range_headers, stream=True, allow_redirects=True, timeout=timeout) as r:
            status_code = r.status_code
            if r.status_code < 400:
                final_url = r.url or url
                cd_header = r.headers.get("Content-Disposition")
                content_type = r.headers.get("Content-Type", "")
                etag = r.headers.get("ETag", "")
                last_modified = r.headers.get("Last-Modified", "")
                if r.status_code == 206:
                    resumable = True
                    cr = r.headers.get("Content-Range", "")
                    m = re.search(r"/(\d+)", cr)
                    if m:
                        total_bytes = int(m.group(1))
                else:
                    cl = r.headers.get("Content-Length")
                    if cl and cl.isdigit():
                        total_bytes = int(cl)
                    if "bytes" in (r.headers.get("Accept-Ranges") or "").lower():
                        resumable = True
    except Exception as exc:
        last_exc = exc

    # 2. Fallback to lightweight HEAD only if Range GET returned 405/416 or failed to get size
    if (status_code in (0, 405, 416) or (total_bytes <= 0 and not cd_header and status_code < 400)):
        try:
            resp = session.head(final_url, allow_redirects=True, timeout=timeout)
            if resp.status_code < 400:
                status_code = resp.status_code
                final_url = resp.url or final_url
                cd_header = cd_header or resp.headers.get("Content-Disposition")
                content_type = content_type or resp.headers.get("Content-Type", "")
                etag = etag or resp.headers.get("ETag", "")
                last_modified = last_modified or resp.headers.get("Last-Modified", "")
                cl = resp.headers.get("Content-Length")
                if cl and cl.isdigit():
                    total_bytes = int(cl)
                if "bytes" in (resp.headers.get("Accept-Ranges") or "").lower():
                    resumable = True
        except Exception as exc:
            last_exc = last_exc or exc
    session.close()

    if total_bytes <= 0 and not cd_header and status_code == 0 and last_exc is not None:
        return HttpProbeResult(
            url=url,
            final_url=url,
            filename=guess_filename_from_url(url),
            total_bytes=0,
            resumable=False,
            status_code=status_code,
            error=str(last_exc),
        )

    filename = extract_filename_from_cd(cd_header) or guess_filename_from_url(final_url)
    result = HttpProbeResult(
        url=url,
        final_url=final_url,
        filename=filename,
        total_bytes=total_bytes,
        resumable=resumable,
        content_type=content_type,
        etag=etag,
        last_modified=last_modified,
        status_code=status_code,
    )
    if status_code < 400 and not result.error:
        with _HTTP_PROBE_CACHE_LOCK:
            _HTTP_PROBE_CACHE[url] = (time.monotonic(), result)
    return result


@dataclass
class SegmentState:
    id: int
    start: int
    end: int
    current: int
    status: str = "Waiting"  # "Waiting"|"Connecting"|"Receiving"|"Completed"|"Paused"|"Error"
    speed_bps: float = 0.0

    @property
    def remaining(self) -> int:
        return max(0, (self.end - self.current) + 1)

    @property
    def downloaded(self) -> int:
        return max(0, self.current - self.start)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "start": self.start,
            "end": self.end,
            "current": self.current,
            "status": self.status,
            "speed_bps": self.speed_bps,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "SegmentState":
        return cls(
            id=int(d["id"]),
            start=int(d["start"]),
            end=int(d["end"]),
            current=int(d["current"]),
            status=str(d.get("status", "Waiting")),
            speed_bps=0.0,
        )


class SegmentedHttpWorker:
    """Executes one HTTP download using parallel byte-range connections with dynamic work-stealing."""

    def __init__(
        self,
        record: DownloadRecord,
        global_limiter: TokenBucketLimiter,
        max_retries: int,
        on_progress: Callable[[DownloadRecord, bool], None],
        on_finished: Callable[[DownloadRecord], None],
        on_paused: Callable[[DownloadRecord], None],
        on_error: Callable[[DownloadRecord, str], None],
    ) -> None:
        self.record = record
        self.global_limiter = global_limiter
        self.local_limiter = TokenBucketLimiter(record.speed_limit_kbps * 1024)
        self.max_retries = max_retries
        self.on_progress = on_progress
        self.on_finished = on_finished
        self.on_paused = on_paused
        self.on_error = on_error

        self._stop_event = threading.Event()
        self._cancel_event = threading.Event()
        self._seg_lock = threading.Lock()
        self._segments: list[SegmentState] = []
        self._next_seg_id = 1
        self._worker_error: str | None = None
        self._thread: threading.Thread | None = None

    def set_local_speed_limit(self, kbps: int) -> None:
        self.record.speed_limit_kbps = max(0, kbps)
        self.local_limiter.set_rate(self.record.speed_limit_kbps * 1024)

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def pause(self) -> None:
        self._stop_event.set()

    def cancel(self) -> None:
        self._cancel_event.set()
        self._stop_event.set()

    def _run(self) -> None:
        rec = self.record
        try:
            # Ensure target folder exists
            save_path = Path(rec.save_dir)
            save_path.mkdir(parents=True, exist_ok=True)
            target_url = rec.final_url or rec.url
            part_path = rec.part_path
            is_resuming = part_path.exists() and (rec.downloaded_bytes > 0 or bool(rec.get_segments()))

            # Probe fresh metadata (bypass cache when resuming so remote identity consistency is strictly verified!)
            if rec.total_bytes <= 0 or is_resuming:
                probe = probe_http_url(target_url, rec.get_headers(), rec.cookies_str, use_cache=not is_resuming)
                if probe.status_code in (403, 410):
                    raise RuntimeError(
                        f"Download link expired or access denied (HTTP {probe.status_code}). "
                        "Right-click → Properties → Refresh URL with a fresh link."
                    )
                if probe.error and rec.total_bytes <= 0:
                    raise RuntimeError(probe.error)

                if is_resuming:
                    # Verify remote file identity hasn't changed before trusting partial bytes
                    size_mismatch = probe.total_bytes > 0 and rec.total_bytes > 0 and probe.total_bytes != rec.total_bytes
                    etag_mismatch = bool(rec.etag and probe.etag and rec.etag != probe.etag)
                    lm_mismatch = bool(
                        not rec.etag and rec.last_modified and probe.last_modified and rec.last_modified != probe.last_modified
                    )
                    if size_mismatch or etag_mismatch or lm_mismatch or not probe.resumable:
                        # Remote file changed or server dropped range support -> restart safely from 0
                        rec.segments_json = "[]"
                        rec.downloaded_bytes = 0
                        self._cleanup_part()

                if probe.final_url:
                    rec.final_url = probe.final_url
                if probe.total_bytes > 0:
                    rec.total_bytes = probe.total_bytes
                rec.resumable = probe.resumable
                if probe.etag:
                    rec.etag = probe.etag
                if probe.last_modified:
                    rec.last_modified = probe.last_modified
                if probe.content_type:
                    rec.content_type = probe.content_type
                target_url = rec.final_url or rec.url

            # Disk-space pre-check before allocating/downloading
            remaining_needed = max(0, rec.total_bytes - rec.downloaded_bytes)
            ok_space, free_bytes = check_free_disk_space(save_path, remaining_needed)
            if not ok_space:
                raise RuntimeError(
                    f"Insufficient disk space in {save_path}. "
                    f"Need {format_bytes(remaining_needed)}, only {format_bytes(free_bytes)} free."
                )

            use_segmented = (
                rec.resumable
                and rec.total_bytes >= 128 * 1024
                and rec.connections > 1
            )

            if use_segmented:
                self._run_segmented(target_url, part_path)
            else:
                self._run_single_stream(target_url, part_path)

        except Exception as exc:
            if self._cancel_event.is_set():
                self._cleanup_part()
                return
            if self._stop_event.is_set():
                self._save_paused_state()
                return
            rec.status = "Error"
            rec.error_msg = str(exc)
            rec.speed_bps = 0.0
            self.on_error(rec, str(exc))

    def _init_or_restore_segments(self, part_path: Path) -> None:
        rec = self.record
        saved = rec.get_segments()
        if saved and part_path.exists() and part_path.stat().st_size == rec.total_bytes:
            self._segments = [SegmentState.from_dict(s) for s in saved]
            for seg in self._segments:
                if seg.current <= seg.end:
                    seg.status = "Waiting"
                else:
                    seg.status = "Completed"
            self._next_seg_id = max((s.id for s in self._segments), default=0) + 1
            return

        # Fresh pre-allocated .adm.part file
        with open(part_path, "wb") as f:
            if rec.total_bytes > 0:
                f.seek(rec.total_bytes - 1)
                f.write(b"\x00")

        n = max(1, min(32, rec.connections))
        # Avoid tiny segments on small files
        while n > 1 and (rec.total_bytes // n) < 128 * 1024:
            n -= 1

        chunk = rec.total_bytes // n
        self._segments = []
        for i in range(n):
            start = i * chunk
            end = (rec.total_bytes - 1) if i == n - 1 else (start + chunk - 1)
            self._segments.append(SegmentState(id=i + 1, start=start, end=end, current=start))
        self._next_seg_id = n + 1

    def _steal_work(self) -> SegmentState | None:
        """IDM dynamic work-stealing: split the largest active segment in half."""
        with self._seg_lock:
            # First check if any waiting segment exists
            for seg in self._segments:
                if seg.status == "Waiting" and seg.remaining > 0:
                    seg.status = "Connecting"
                    return seg

            # Otherwise find the active segment with the most remaining bytes
            best: SegmentState | None = None
            for seg in self._segments:
                if seg.status in ("Receiving", "Connecting") and seg.remaining >= MIN_SPLIT_BYTES * 2:
                    if best is None or seg.remaining > best.remaining:
                        best = seg
            if best is None:
                return None

            mid = best.current + (best.remaining // 2)
            new_seg = SegmentState(
                id=self._next_seg_id,
                start=mid + 1,
                end=best.end,
                current=mid + 1,
                status="Connecting",
            )
            self._next_seg_id += 1
            best.end = mid
            self._segments.append(new_seg)
            return new_seg

    def _run_segmented(self, url: str, part_path: Path) -> None:
        rec = self.record
        self._init_or_restore_segments(part_path)
        headers = _build_request_headers(rec.get_headers(), rec.cookies_str)

        num_workers = max(1, min(32, rec.connections))
        workers: list[threading.Thread] = []

        def _worker_loop() -> None:
            session = requests.Session()
            adapter = HTTPAdapter(pool_connections=16, pool_maxsize=16)
            session.mount("http://", adapter)
            session.mount("https://", adapter)
            session.headers.update(headers)
            try:
                while not self._stop_event.is_set() and self._worker_error is None:
                    seg = self._steal_work()
                    if seg is None:
                        break
                    self._download_segment(session, url, part_path, seg)
            finally:
                session.close()

        for _ in range(num_workers):
            t = threading.Thread(target=_worker_loop, daemon=True)
            t.start()
            workers.append(t)

        # Monitor loop pushing smooth telemetry and periodic SQLite checkpoints
        prev_bytes = sum(s.downloaded for s in self._segments)
        prev_time = time.monotonic()
        last_persist = prev_time
        smooth_speed = 0.0

        while any(t.is_alive() for t in workers):
            time.sleep(0.2)
            now = time.monotonic()
            with self._seg_lock:
                total_done = sum(s.downloaded for s in self._segments)
                seg_snap = [s.to_dict() for s in self._segments]

            dt = max(0.05, now - prev_time)
            inst_speed = max(0.0, (total_done - prev_bytes) / dt)
            smooth_speed = inst_speed if smooth_speed <= 0 else (smooth_speed * 0.65 + inst_speed * 0.35)
            prev_bytes = total_done
            prev_time = now

            rec.downloaded_bytes = min(rec.total_bytes, total_done)
            rec.speed_bps = smooth_speed
            rec.percent = (rec.downloaded_bytes / rec.total_bytes * 100.0) if rec.total_bytes > 0 else 0.0
            rem = max(0, rec.total_bytes - rec.downloaded_bytes)
            rec.eta_seconds = (rem / smooth_speed) if smooth_speed > 1 else None
            rec.segments_live = seg_snap

            persist = (now - last_persist) >= 1.0
            if persist:
                rec.segments_json = json.dumps(seg_snap)
                last_persist = now
            self.on_progress(rec, persist)

        for t in workers:
            t.join(timeout=2)

        if self._cancel_event.is_set():
            self._cleanup_part()
            return

        if self._stop_event.is_set():
            self._save_paused_state()
            return

        if self._worker_error:
            raise RuntimeError(self._worker_error)

        # Verify all segments finished
        with self._seg_lock:
            total_done = sum(s.downloaded for s in self._segments)
            incomplete = [s for s in self._segments if s.remaining > 0]

        if incomplete:
            raise RuntimeError("Download ended before all segments completed. Click Resume to continue.")

        # Finalize file (supports cross-drive move if Incomplete/ is on another volume)
        final_path = rec.full_path
        final_path.parent.mkdir(parents=True, exist_ok=True)
        if final_path.exists():
            try:
                final_path.unlink()
            except Exception:
                pass
        try:
            os.replace(part_path, final_path)
        except OSError:
            shutil.move(str(part_path), str(final_path))

        rec.downloaded_bytes = rec.total_bytes
        rec.percent = 100.0
        rec.speed_bps = 0.0
        rec.eta_seconds = 0.0
        rec.status = "Completed"
        rec.segments_json = "[]"
        rec.segments_live = []
        self.on_finished(rec)

    def _download_segment(
        self,
        session: requests.Session,
        url: str,
        part_path: Path,
        seg: SegmentState,
    ) -> None:
        retries = 0
        while not self._stop_event.is_set() and self._worker_error is None:
            with self._seg_lock:
                if seg.current > seg.end:
                    seg.status = "Completed"
                    seg.speed_bps = 0.0
                    return
                req_start = seg.current
                req_end = seg.end
                seg.status = "Connecting"

            try:
                with session.get(
                    url,
                    headers={"Range": f"bytes={req_start}-{req_end}"},
                    stream=True,
                    timeout=(15, 30),
                ) as resp:
                    if resp.status_code in (403, 410):
                        raise RuntimeError(
                            f"Download link expired (HTTP {resp.status_code}). Refresh URL in Properties."
                        )
                    if resp.status_code not in (200, 206):
                        raise RuntimeError(f"HTTP {resp.status_code}")

                    with self._seg_lock:
                        seg.status = "Receiving"

                    t_last = time.monotonic()
                    bytes_since = 0

                    with open(part_path, "r+b") as fh:
                        fh.seek(req_start)
                        for chunk in resp.iter_content(chunk_size=CHUNK_SIZE):
                            if self._stop_event.is_set():
                                with self._seg_lock:
                                    seg.status = "Paused"
                                    seg.speed_bps = 0.0
                                return
                            if not chunk:
                                continue

                            # Respect dynamic end boundary in case work-stealing shrank seg.end
                            with self._seg_lock:
                                allowed = (seg.end - seg.current) + 1
                            if allowed <= 0:
                                break
                            if len(chunk) > allowed:
                                chunk = chunk[:allowed]

                            self.local_limiter.acquire(len(chunk), self._stop_event)
                            self.global_limiter.acquire(len(chunk), self._stop_event)
                            if self._stop_event.is_set():
                                with self._seg_lock:
                                    seg.status = "Paused"
                                    seg.speed_bps = 0.0
                                return

                            fh.write(chunk)
                            written = len(chunk)
                            bytes_since += written
                            now = time.monotonic()
                            dt = now - t_last

                            with self._seg_lock:
                                seg.current += written
                                if dt >= 0.35:
                                    seg.speed_bps = bytes_since / dt
                                    bytes_since = 0
                                    t_last = now
                                done_now = seg.current > seg.end
                            if done_now:
                                break

                with self._seg_lock:
                    if seg.current > seg.end:
                        seg.status = "Completed"
                        seg.speed_bps = 0.0
                        return
            except Exception as exc:
                if self._stop_event.is_set():
                    with self._seg_lock:
                        seg.status = "Paused"
                        seg.speed_bps = 0.0
                    return
                retries += 1
                if retries > self.max_retries:
                    with self._seg_lock:
                        seg.status = "Error"
                        seg.speed_bps = 0.0
                    self._worker_error = f"Connection error (segment #{seg.id}): {exc}"
                    return
                time.sleep(min(4.0, 0.5 * retries))

    def _run_single_stream(self, url: str, part_path: Path) -> None:
        rec = self.record
        headers = _build_request_headers(rec.get_headers(), rec.cookies_str)
        existing = part_path.stat().st_size if (part_path.exists() and rec.resumable) else 0
        if existing > 0 and rec.resumable:
            headers["Range"] = f"bytes={existing}-"

        session = requests.Session()
        try:
            with session.get(url, headers=headers, stream=True, timeout=(15, 30)) as resp:
                if resp.status_code >= 400:
                    raise RuntimeError(f"HTTP {resp.status_code}")

                mode = "ab" if (existing > 0 and resp.status_code == 206) else "wb"
                if mode == "wb":
                    existing = 0

                cl = resp.headers.get("Content-Length")
                if cl and cl.isdigit() and rec.total_bytes <= 0:
                    rec.total_bytes = existing + int(cl)

                done = existing
                t_prev = time.monotonic()
                bytes_prev = done
                last_emit = t_prev
                last_persist = t_prev
                smooth_speed = 0.0

                with open(part_path, mode) as fh:
                    for chunk in resp.iter_content(chunk_size=CHUNK_SIZE):
                        if self._stop_event.is_set():
                            break
                        if not chunk:
                            continue
                        self.local_limiter.acquire(len(chunk), self._stop_event)
                        self.global_limiter.acquire(len(chunk), self._stop_event)
                        if self._stop_event.is_set():
                            break
                        fh.write(chunk)
                        done += len(chunk)

                        now = time.monotonic()
                        if now - last_emit >= 0.2:
                            dt = max(0.05, now - t_prev)
                            inst = (done - bytes_prev) / dt
                            smooth_speed = inst if smooth_speed <= 0 else (smooth_speed * 0.65 + inst * 0.35)
                            t_prev = now
                            bytes_prev = done
                            last_emit = now

                            rec.downloaded_bytes = done
                            rec.speed_bps = smooth_speed
                            rec.percent = (done / rec.total_bytes * 100.0) if rec.total_bytes > 0 else 0.0
                            rem = max(0, rec.total_bytes - done) if rec.total_bytes > 0 else 0
                            rec.eta_seconds = (rem / smooth_speed) if (smooth_speed > 1 and rec.total_bytes > 0) else None
                            rec.segments_live = [{
                                "id": 1,
                                "start": 0,
                                "end": max(done, rec.total_bytes - 1),
                                "current": done,
                                "status": "Receiving",
                                "speed_bps": smooth_speed,
                            }]
                            persist = (now - last_persist) >= 1.0
                            if persist:
                                last_persist = now
                            self.on_progress(rec, persist)

            if self._cancel_event.is_set():
                self._cleanup_part()
                return
            if self._stop_event.is_set():
                rec.downloaded_bytes = done
                self._save_paused_state()
                return

            final_path = rec.full_path
            final_path.parent.mkdir(parents=True, exist_ok=True)
            if final_path.exists():
                try:
                    final_path.unlink()
                except Exception:
                    pass
            try:
                os.replace(part_path, final_path)
            except OSError:
                shutil.move(str(part_path), str(final_path))
            rec.total_bytes = max(rec.total_bytes, done)
            rec.downloaded_bytes = rec.total_bytes
            rec.percent = 100.0
            rec.speed_bps = 0.0
            rec.eta_seconds = 0.0
            rec.status = "Completed"
            rec.segments_live = []
            self.on_finished(rec)
        finally:
            session.close()

    def _save_paused_state(self) -> None:
        rec = self.record
        with self._seg_lock:
            for seg in self._segments:
                if seg.status not in ("Completed",):
                    seg.status = "Paused"
                    seg.speed_bps = 0.0
            if self._segments:
                rec.downloaded_bytes = sum(s.downloaded for s in self._segments)
                rec.segments_live = [s.to_dict() for s in self._segments]
                rec.segments_json = json.dumps(rec.segments_live)
        rec.status = "Paused"
        rec.speed_bps = 0.0
        rec.eta_seconds = None
        self.on_paused(rec)

    def _cleanup_part(self) -> None:
        for _ in range(5):
            if self.record.part_path.exists():
                try:
                    self.record.part_path.unlink()
                    break
                except Exception:
                    time.sleep(0.15)
            else:
                break
