"""Streaming video & audio grabber engine (YouTube + 1,000+ sites) powered by yt-dlp + FFmpeg."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from adm.binaries import find_ffmpeg, find_quickjs, find_yt_dlp, subprocess_kwargs
from adm.config import MEDIA_QUALITY_PRESETS
from adm.storage import DownloadRecord
from adm.utils import sanitize_filename, to_canonical_media_url

_PROGRESS_RE = re.compile(
    r"\[download\]\s+"
    r"(?:(?P<pct>\d+(?:\.\d+)?)%\s+of\s+~?\s*(?P<tot1>[\d\.]+)\s*(?P<u1>[KMGTP]?i?B)"
    r"|(?P<done>[\d\.]+)\s*(?P<ud>[KMGTP]?i?B)\s+of\s+~?\s*(?P<tot2>[\d\.]+)\s*(?P<u2>[KMGTP]?i?B))"
    r"(?:\s+at\s+(?P<spd>[\d\.]+)\s*(?P<us>[KMGTP]?i?B)/s)?"
    r"(?:\s+ETA\s+(?P<eta>\S+))?",
    re.IGNORECASE,
)

_UNIT_MULT = {
    "b": 1,
    "kb": 1000, "kib": 1024,
    "mb": 1000**2, "mib": 1024**2,
    "gb": 1000**3, "gib": 1024**3,
    "tb": 1000**4, "tib": 1024**4,
}

# In-memory TTL cache + in-flight deduplication for ultra-fast YouTube/FB/Reels probing
_MEDIA_PROBE_CACHE: dict[str, tuple[float, "MediaProbeResult"]] = {}
_MEDIA_PROBE_INFLIGHT: dict[str, threading.Event] = {}
_MEDIA_PROBE_LOCK = threading.Lock()
_MEDIA_PROBE_TTL = 600.0  # 10 minutes


def _parse_opt_float(val: str) -> float | None:
    s = (val or "").strip()
    if not s or s.lower() in ("na", "none", "unknown"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _to_bytes(val_str: str | None, unit_str: str | None) -> int:
    if not val_str or not unit_str:
        return 0
    try:
        return int(float(val_str) * _UNIT_MULT.get(unit_str.lower(), 1))
    except ValueError:
        return 0


def _eta_to_seconds(eta_str: str | None) -> float | None:
    if not eta_str or "unknown" in eta_str.lower():
        return None
    parts = eta_str.split(":")
    try:
        nums = [int(p) for p in parts]
        if len(nums) == 2:
            return float(nums[0] * 60 + nums[1])
        if len(nums) == 3:
            return float(nums[0] * 3600 + nums[1] * 60 + nums[2])
    except ValueError:
        pass
    return None


@dataclass
class VideoOption:
    height: int
    label: str               # e.g. "2160p (4K)", "1080p Full HD", "720p HD"
    fps: int = 0
    vcodec: str = ""
    ext: str = "mp4"
    estimated_bytes: int = 0
    format_selector: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "height": self.height,
            "label": self.label,
            "fps": self.fps,
            "vcodec": self.vcodec,
            "ext": self.ext,
            "estimated_bytes": self.estimated_bytes,
            "format_selector": self.format_selector,
        }


@dataclass
class AudioOption:
    format_name: str         # "MP3" | "M4A" | "WebM" | "WAV"
    bitrate: str             # "320k" | "256k" | "192k" | "128k" | "Original"
    estimated_bytes: int = 0
    label: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "format_name": self.format_name,
            "bitrate": self.bitrate,
            "estimated_bytes": self.estimated_bytes,
            "label": self.label,
        }


@dataclass
class MediaProbeResult:
    url: str
    title: str
    uploader: str = ""
    duration_sec: int = 0
    max_height: int = 0
    filesize_approx: int = 0
    thumbnail_url: str = ""
    video_options: list[VideoOption] = field(default_factory=list)
    audio_options: list[AudioOption] = field(default_factory=list)
    ffmpeg_available: bool = True
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "title": self.title,
            "uploader": self.uploader,
            "duration_sec": self.duration_sec,
            "max_height": self.max_height,
            "filesize_approx": self.filesize_approx,
            "thumbnail_url": self.thumbnail_url,
            "video_options": [v.to_dict() for v in self.video_options],
            "audio_options": [a.to_dict() for a in self.audio_options],
            "ffmpeg_available": self.ffmpeg_available,
            "error": self.error,
        }


def _resolution_label(height: int, fps: int = 0) -> str:
    fps_tag = f" {fps}fps" if fps >= 50 else ""
    if height >= 2160:
        return f"2160p (4K{fps_tag})"
    if height >= 1440:
        return f"1440p (2K{fps_tag})"
    if height >= 1080:
        return f"1080p (Full HD{fps_tag})"
    if height >= 720:
        return f"720p (HD{fps_tag})"
    return f"{height}p{fps_tag}"


def _estimate_stream_bytes(fmt: dict[str, Any], duration_sec: int) -> int:
    size = fmt.get("filesize") or fmt.get("filesize_approx") or 0
    if size:
        return int(size)
    tbr = fmt.get("tbr") or fmt.get("vbr") or fmt.get("abr") or 0
    if tbr and duration_sec > 0:
        return int((float(tbr) * 1000 / 8.0) * duration_sec)
    return 0


def _base_yt_dlp_cmd() -> tuple[list[str], str | None]:
    yt = find_yt_dlp()
    if not yt:
        return [], "yt-dlp.exe was not found in the application directory."
    cmd = [
        str(yt),
        "--no-config",
        "--no-playlist",
        "--newline",
        "--encoding",
        "utf-8",
    ]
    ff = find_ffmpeg()
    if ff:
        cmd.extend(["--ffmpeg-location", str(ff.parent)])
    qjs = find_quickjs()
    if qjs:
        cmd.extend(["--js-runtimes", f"quickjs:{qjs}"])
    return cmd, None


def probe_media_url(url: str, force_refresh: bool = False) -> MediaProbeResult:
    """Extract real available resolutions, estimated sizes, thumbnail, channel & audio options (cached + deduplicated)."""
    clean = to_canonical_media_url(url)
    ff_ok = find_ffmpeg() is not None

    # 1. Check TTL cache or wait on an already in-flight background pre-probe for this exact URL!
    if not force_refresh:
        wait_ev: threading.Event | None = None
        with _MEDIA_PROBE_LOCK:
            cached = _MEDIA_PROBE_CACHE.get(clean)
            if cached and (time.monotonic() - cached[0]) <= _MEDIA_PROBE_TTL:
                return cached[1]
            wait_ev = _MEDIA_PROBE_INFLIGHT.get(clean)
            if wait_ev is None:
                wait_ev = threading.Event()
                _MEDIA_PROBE_INFLIGHT[clean] = wait_ev
                is_owner = True
            else:
                is_owner = False
        if not is_owner:
            wait_ev.wait(timeout=35)
            with _MEDIA_PROBE_LOCK:
                cached = _MEDIA_PROBE_CACHE.get(clean)
                if cached:
                    return cached[1]
            # Fallback if owner failed to cache
            with _MEDIA_PROBE_LOCK:
                wait_ev = threading.Event()
                _MEDIA_PROBE_INFLIGHT[clean] = wait_ev
    else:
        with _MEDIA_PROBE_LOCK:
            wait_ev = threading.Event()
            _MEDIA_PROBE_INFLIGHT[clean] = wait_ev

    base, err = _base_yt_dlp_cmd()
    if err:
        with _MEDIA_PROBE_LOCK:
            ev = _MEDIA_PROBE_INFLIGHT.pop(clean, None)
            if ev:
                ev.set()
        return MediaProbeResult(url=clean, title="video", ffmpeg_available=ff_ok, error=err)

    cmd = base + [
        "--dump-single-json",
        "--skip-download",
        "--no-warnings",
        "--no-check-certificates",
        "--socket-timeout", "10",
        "--extractor-args", "youtube:skip=translated_subs",
        clean,
    ]
    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=35,
            **subprocess_kwargs(),
        )
        if res.returncode != 0 or not res.stdout.strip():
            return MediaProbeResult(
                url=clean,
                title="video",
                ffmpeg_available=ff_ok,
                error=(res.stderr or res.stdout).strip()[:300],
            )
        data = json.loads(res.stdout)
        duration = int(data.get("duration") or 0)
        formats = data.get("formats") or []

        # Determine best audio size to include in merged video estimates
        audio_streams = [
            f for f in formats
            if f.get("acodec") and f.get("acodec") != "none" and (not f.get("vcodec") or f.get("vcodec") == "none")
        ]
        best_audio_bytes = 0
        best_m4a_bytes = 0
        best_webm_bytes = 0
        for af in audio_streams:
            est = _estimate_stream_bytes(af, duration)
            best_audio_bytes = max(best_audio_bytes, est)
            if (af.get("ext") or "").lower() == "m4a":
                best_m4a_bytes = max(best_m4a_bytes, est)
            elif (af.get("ext") or "").lower() in ("webm", "opus"):
                best_webm_bytes = max(best_webm_bytes, est)

        # Collect ONLY genuinely available resolutions (deduplicated by height, picking best stream per height)
        by_height: dict[int, dict[str, Any]] = {}
        fallback_video_fmts: list[dict[str, Any]] = []
        for f in formats:
            h = f.get("height")
            vcodec = f.get("vcodec") or ""
            acodec = f.get("acodec") or ""
            # Skip pure audio-only streams
            if vcodec == "none":
                continue
            has_audio = bool(acodec and acodec != "none")
            if not isinstance(h, int) or h < 144:
                # Facebook HD/SD formats sometimes omit numeric height; keep as fallback
                if f.get("url") and (f.get("format_id") or "").lower() in ("hd", "sd"):
                    fallback_video_fmts.append(f)
                continue
            # If FFmpeg is unavailable, only list muxed formats that already have audio
            if not ff_ok and not has_audio:
                continue

            cur = by_height.get(h)
            est_v = _estimate_stream_bytes(f, duration)
            score = (1 if vcodec.startswith("avc") else 0, int(f.get("fps") or 0), est_v)
            if cur is None or score > cur["_score"]:
                by_height[h] = {
                    "height": h,
                    "fps": int(f.get("fps") or 0),
                    "vcodec": (vcodec.split(".")[0] if vcodec else "MP4"),
                    "ext": f.get("ext") or "mp4",
                    "est_bytes": est_v + (0 if has_audio else best_audio_bytes),
                    "_score": score,
                }

        video_options: list[VideoOption] = []
        for h in sorted(by_height.keys(), reverse=True):
            item = by_height[h]
            if h <= 1080:
                selector = (
                    f"bestvideo[height<={h}][vcodec^=avc]+bestaudio[acodec^=mp4a]/"
                    f"bestvideo[height<={h}]+bestaudio/best[height<={h}]"
                )
            else:
                selector = f"bestvideo[height<={h}]+bestaudio/best[height<={h}]"
            video_options.append(
                VideoOption(
                    height=h,
                    label=_resolution_label(h, item["fps"]),
                    fps=item["fps"],
                    vcodec=item["vcodec"],
                    ext=item["ext"],
                    estimated_bytes=item["est_bytes"],
                    format_selector=selector,
                )
            )

        # Fallback for Facebook HD/SD formats that don't expose numeric height metadata
        if not video_options and fallback_video_fmts:
            for f in sorted(fallback_video_fmts, key=lambda x: 0 if (x.get("format_id") or "").lower() == "hd" else 1):
                fid = str(f.get("format_id") or "best")
                lbl = "HD Video" if fid.lower() == "hd" else "SD Video"
                video_options.append(
                    VideoOption(
                        height=720 if fid.lower() == "hd" else 480,
                        label=lbl,
                        fps=int(f.get("fps") or 0),
                        vcodec="MP4",
                        ext=f.get("ext") or "mp4",
                        estimated_bytes=_estimate_stream_bytes(f, duration),
                        format_selector=f"{fid}/best",
                    )
                )
        elif not video_options:
            video_options.append(
                VideoOption(
                    height=720,
                    label="Best Available",
                    fps=0,
                    vcodec="MP4",
                    ext="mp4",
                    estimated_bytes=int(data.get("filesize_approx") or data.get("filesize") or 0),
                    format_selector="bestvideo+bestaudio/best",
                )
            )

        # Build supported Audio options (only expose converted formats if FFmpeg is present)
        audio_options: list[AudioOption] = []
        if ff_ok:
            for br in ("320k", "192k", "128k"):
                kbps = int(br.rstrip("k"))
                est_mp3 = int((kbps * 1000 / 8.0) * duration) if duration > 0 else best_audio_bytes
                audio_options.append(AudioOption("MP3", br, est_mp3, f"MP3 Audio ({br})"))
            audio_options.append(AudioOption("M4A", "Original", best_m4a_bytes or best_audio_bytes, "M4A Audio (AAC Original)"))
            audio_options.append(AudioOption("WebM", "Original", best_webm_bytes or best_audio_bytes, "WebM Audio (Opus Original)"))
            est_wav = int(176400 * duration) if duration > 0 else best_audio_bytes * 6
            audio_options.append(AudioOption("WAV", "Lossless", est_wav, "WAV Audio (Uncompressed PCM)"))
        else:
            audio_options.append(AudioOption("M4A", "Original", best_m4a_bytes or best_audio_bytes, "M4A Audio (Original)"))

        max_h = video_options[0].height if video_options else 0
        approx = video_options[0].estimated_bytes if video_options else int(data.get("filesize_approx") or 0)
        result = MediaProbeResult(
            url=clean,
            title=sanitize_filename(data.get("title") or "video"),
            uploader=data.get("uploader") or data.get("channel") or "",
            duration_sec=duration,
            max_height=max_h,
            filesize_approx=approx,
            thumbnail_url=data.get("thumbnail") or "",
            video_options=video_options,
            audio_options=audio_options,
            ffmpeg_available=ff_ok,
        )
        with _MEDIA_PROBE_LOCK:
            _MEDIA_PROBE_CACHE[clean] = (time.monotonic(), result)
        return result
    except Exception as exc:
        return MediaProbeResult(url=clean, title="video", ffmpeg_available=ff_ok, error=str(exc))
    finally:
        with _MEDIA_PROBE_LOCK:
            ev = _MEDIA_PROBE_INFLIGHT.pop(clean, None)
            if ev:
                ev.set()


def _kill_tree(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                **subprocess_kwargs(),
            )
        else:
            proc.terminate()
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
    try:
        proc.wait(timeout=5)
    except Exception:
        pass


class MediaDownloadWorker:
    """Runs a streaming video/audio download with live progress, format conversion, and temp isolation."""

    def __init__(
        self,
        record: DownloadRecord,
        effective_speed_limit_kbps: int,
        temp_dir: Path | None,
        on_progress: Callable[[DownloadRecord, bool], None],
        on_finished: Callable[[DownloadRecord], None],
        on_paused: Callable[[DownloadRecord], None],
        on_error: Callable[[DownloadRecord, str], None],
    ) -> None:
        self.record = record
        self.speed_limit_kbps = effective_speed_limit_kbps
        self.temp_dir = temp_dir
        self.on_progress = on_progress
        self.on_finished = on_finished
        self.on_paused = on_paused
        self.on_error = on_error

        self._proc: subprocess.Popen | None = None
        self._stop_event = threading.Event()
        self._cancel_event = threading.Event()
        self._tracked_files: set[Path] = set()
        self._thread: threading.Thread | None = None

    def set_local_speed_limit(self, kbps: int) -> None:
        self.record.speed_limit_kbps = max(0, kbps)

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def pause(self) -> None:
        self._stop_event.set()
        threading.Thread(target=_kill_tree, args=(self._proc,), daemon=True).start()

    def cancel(self) -> None:
        self._cancel_event.set()
        self._stop_event.set()
        threading.Thread(target=_kill_tree, args=(self._proc,), daemon=True).start()

    def _run(self) -> None:
        rec = self.record
        base, err = _base_yt_dlp_cmd()
        if err:
            rec.status = "Error"
            rec.error_msg = err
            self.on_error(rec, err)
            return

        is_audio = rec.quality == "Audio Only" or rec.category == "Audio"
        audio_fmt = (rec.audio_format or "M4A").upper()
        needs_ffmpeg = (not is_audio) or (audio_fmt in ("MP3", "WAV"))
        if needs_ffmpeg and find_ffmpeg() is None:
            msg = "FFmpeg was not found! Merging video or converting audio requires ffmpeg.exe."
            rec.status = "Error"
            rec.error_msg = msg
            self.on_error(rec, msg)
            return

        final_dir = Path(rec.save_dir)
        final_dir.mkdir(parents=True, exist_ok=True)
        work_dir = self.temp_dir if self.temp_dir else final_dir
        work_dir.mkdir(parents=True, exist_ok=True)

        # Stage intermediate fragments inside Temporary/ so completed folders stay spotless
        stem = Path(rec.filename).stem
        out_template = str(work_dir / f"{rec.id}_{stem}.%(ext)s")

        # Immediately notify UI so the real-time IDM Progress Window comes alive right away
        rec.status = "Downloading"
        rec.segments_live = [{
            "id": 1,
            "start": 0,
            "end": max(1, rec.total_bytes - 1),
            "current": rec.downloaded_bytes,
            "status": "Connecting & fetching stream...",
            "speed_bps": 0.0,
        }]
        self.on_progress(rec, False)

        cmd = list(base) + [
            "--continue",
            "--progress",
            "--progress-delta", "0.2",
            "--progress-template",
            "download:ADM_PROG|%(progress.status)s|%(progress.downloaded_bytes)s|%(progress.total_bytes)s|%(progress.total_bytes_estimate)s|%(progress.speed)s|%(progress.eta)s|%(progress.fragment_index)s|%(progress.fragment_count)s",
            "--no-check-certificates",
            "--socket-timeout", "15",
            "--retries", "5",
            "--fragment-retries", "5",
            "--buffer-size", "64K",
            "--http-chunk-size", "10M",
            "--concurrent-fragments", str(max(8, min(16, rec.connections or 8))),
        ]
        if is_audio:
            if audio_fmt == "MP3":
                br = (rec.audio_bitrate or "192k").rstrip("k")
                cmd.extend([
                    "-f", "bestaudio/best",
                    "-x", "--audio-format", "mp3",
                    "--audio-quality", f"{br}K",
                ])
                desired_ext = ".mp3"
            elif audio_fmt == "WAV":
                cmd.extend(["-f", "bestaudio/best", "-x", "--audio-format", "wav"])
                desired_ext = ".wav"
            elif audio_fmt == "WEBM":
                cmd.extend(["-f", "bestaudio[ext=webm]/bestaudio"])
                desired_ext = ".webm"
            else:  # M4A
                cmd.extend(["-f", "bestaudio[ext=m4a]/bestaudio"])
                desired_ext = ".m4a"
        else:
            fmt_sel = rec.media_format_id or MEDIA_QUALITY_PRESETS.get(
                rec.quality, MEDIA_QUALITY_PRESETS["Best Available"]
            )
            cmd.extend(["-f", fmt_sel])
            container = (rec.video_container or "MP4").upper()
            if container == "MKV":
                cmd.extend(["--merge-output-format", "mkv"])
                desired_ext = ".mkv"
            elif container == "MP4":
                cmd.extend(["--merge-output-format", "mp4"])
                desired_ext = ".mp4"
            else:
                desired_ext = ""  # Keep original container

        limit_k = rec.speed_limit_kbps or self.speed_limit_kbps
        if limit_k > 0:
            cmd.extend(["--limit-rate", f"{limit_k}K"])

        # Print exact final filepath after postprocessing so we move it cleanly
        cmd.extend(["--print", "after_move:ADM_FINAL_FILE:%(filepath)s", "-o", out_template, to_canonical_media_url(rec.url)])

        output_lines: list[str] = []
        current_stream = "audio" if is_audio else "video"
        last_persist = time.monotonic()
        reported_final_file: Path | None = None

        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="ignore",
                bufsize=1,
                **subprocess_kwargs(),
            )
            self._proc = proc
            assert proc.stdout is not None

            for raw_line in proc.stdout:
                line = raw_line.strip()
                if not line:
                    continue
                output_lines.append(line)

                if line.startswith("ADM_PROG|"):
                    parts = line.split("|")
                    if len(parts) >= 9:
                        p_status = parts[1].strip().lower()
                        dl_b = _parse_opt_float(parts[2])
                        tot_b = _parse_opt_float(parts[3]) or _parse_opt_float(parts[4])
                        spd_b = _parse_opt_float(parts[5])
                        eta_s = _parse_opt_float(parts[6])
                        frag_i = _parse_opt_float(parts[7])
                        frag_n = _parse_opt_float(parts[8])

                        done = int(dl_b) if dl_b is not None else rec.downloaded_bytes
                        tot = int(tot_b) if (tot_b is not None and tot_b > 0) else rec.total_bytes
                        if tot < done:
                            tot = done

                        if tot > 0:
                            raw_pct = min(100.0, (done / tot) * 100.0)
                        elif frag_i and frag_n and frag_n > 0:
                            raw_pct = min(100.0, (frag_i / frag_n) * 100.0)
                        else:
                            raw_pct = rec.percent

                        # When downloading video + audio sequentially, map video to 0..92% and audio to 92..99%
                        if is_audio:
                            pct = raw_pct
                            phase = "Downloading audio"
                        elif current_stream == "audio":
                            pct = min(99.0, 92.0 + raw_pct * 0.07)
                            phase = "Downloading audio track"
                        else:
                            pct = min(92.0, raw_pct * 0.92) if p_status != "finished" else 92.0
                            phase = (
                                f"Downloading video (frag {int(frag_i)}/{int(frag_n)})"
                                if (frag_i and frag_n and frag_n > 1)
                                else "Downloading video"
                            )

                        rec.status = "Downloading"
                        if tot > 0 and (is_audio or current_stream == "video"):
                            rec.total_bytes = tot
                        if is_audio or current_stream == "video":
                            rec.downloaded_bytes = done
                        rec.percent = pct
                        rec.speed_bps = float(spd_b) if (spd_b is not None and spd_b >= 0) else rec.speed_bps
                        rec.eta_seconds = eta_s
                        rec.segments_live = [{
                            "id": 1,
                            "start": 0,
                            "end": max(1, (tot or rec.total_bytes) - 1),
                            "current": done,
                            "status": phase,
                            "speed_bps": rec.speed_bps,
                        }]
                        now = time.monotonic()
                        persist = (now - last_persist) >= 1.0
                        if persist:
                            last_persist = now
                        self.on_progress(rec, persist)
                    continue

                if line.startswith("ADM_FINAL_FILE:"):
                    reported_final_file = Path(line.split("ADM_FINAL_FILE:", 1)[1].strip())
                    continue

                if line.startswith("[download] Destination:"):
                    dest = Path(line.split("Destination:", 1)[1].strip())
                    self._tracked_files.add(dest)
                    low = dest.name.lower()
                    if is_audio:
                        current_stream = "audio"
                    elif low.endswith((".m4a", ".opus")) or any(
                        tag in low for tag in (".f140", ".f251", ".f250", ".f249", ".f139")
                    ):
                        current_stream = "audio"
                    else:
                        current_stream = "video"

                elif line.startswith(("[Merger]", "[ExtractAudio]")) or "Merging formats into" in line:
                    rec.status = "Merging"
                    rec.percent = 99.0
                    rec.speed_bps = 0.0
                    rec.eta_seconds = 1.0
                    rec.segments_live = [{
                        "id": 1,
                        "start": 0,
                        "end": max(1, rec.total_bytes - 1),
                        "current": rec.total_bytes,
                        "status": "Merging video & audio with FFmpeg...",
                        "speed_bps": 0.0,
                    }]
                    self.on_progress(rec, False)

                elif line.startswith("[download]"):
                    m = _PROGRESS_RE.search(line)
                    if m and (is_audio or current_stream == "video"):
                        pct = float(m.group("pct")) if m.group("pct") else rec.percent
                        tot = _to_bytes(m.group("tot1") or m.group("tot2"), m.group("u1") or m.group("u2"))
                        spd = float(_to_bytes(m.group("spd"), m.group("us")))
                        eta = _eta_to_seconds(m.group("eta"))
                        done = int(tot * (pct / 100.0)) if tot > 0 else rec.downloaded_bytes

                        rec.status = "Downloading"
                        if tot > 0:
                            rec.total_bytes = tot
                        rec.downloaded_bytes = done
                        rec.percent = pct
                        rec.speed_bps = spd
                        rec.eta_seconds = eta
                        rec.segments_live = [{
                            "id": 1,
                            "start": 0,
                            "end": max(1, rec.total_bytes - 1),
                            "current": done,
                            "status": "Receiving",
                            "speed_bps": spd,
                        }]
                        now = time.monotonic()
                        persist = (now - last_persist) >= 1.0
                        if persist:
                            last_persist = now
                        self.on_progress(rec, persist)

                if self._stop_event.is_set():
                    break

            proc.wait()
            self._proc = None

            if self._cancel_event.is_set():
                self._cleanup_partials(work_dir)
                return

            if self._stop_event.is_set():
                rec.status = "Paused"
                rec.speed_bps = 0.0
                rec.eta_seconds = None
                self.on_paused(rec)
                return

            if proc.returncode == 0:
                staged = reported_final_file
                if not staged or not staged.exists():
                    # Locate produced file inside work_dir
                    prefix = f"{rec.id}_{stem}"
                    for item in work_dir.iterdir():
                        if item.name.startswith(prefix) and not item.name.endswith((".part", ".ytdl")):
                            staged = item
                            break

                if staged and staged.exists():
                    final_ext = desired_ext or staged.suffix
                    final_name = f"{stem}{final_ext}"
                    target_path = final_dir / final_name
                    counter = 1
                    while target_path.exists() and target_path.resolve() != staged.resolve():
                        target_path = final_dir / f"{stem} ({counter}){final_ext}"
                        counter += 1
                    if staged.resolve() != target_path.resolve():
                        try:
                            os.replace(staged, target_path)
                        except OSError:
                            shutil.move(str(staged), str(target_path))
                    rec.filename = target_path.name
                    rec.total_bytes = target_path.stat().st_size
                    rec.downloaded_bytes = rec.total_bytes

                rec.percent = 100.0
                rec.speed_bps = 0.0
                rec.eta_seconds = 0.0
                rec.status = "Completed"
                rec.segments_live = []
                self.on_finished(rec)
            else:
                full = "\n".join(output_lines)
                err_m = re.search(r"ERROR:\s*(.*)", full, re.DOTALL)
                msg = err_m.group(1).strip().splitlines()[0] if err_m else "Media download failed."
                rec.status = "Error"
                rec.error_msg = msg
                rec.speed_bps = 0.0
                self.on_error(rec, msg)

        except Exception as exc:
            if self._cancel_event.is_set():
                self._cleanup_partials(work_dir)
                return
            rec.status = "Error"
            rec.error_msg = str(exc)
            rec.speed_bps = 0.0
            self.on_error(rec, str(exc))

    def _cleanup_partials(self, work_dir: Path) -> None:
        prefix = f"{self.record.id}_{Path(self.record.filename).stem}"
        candidates: set[Path] = set()
        for f in self._tracked_files:
            candidates.add(f)
            candidates.add(Path(str(f) + ".part"))
            candidates.add(Path(str(f) + ".ytdl"))
        if work_dir.exists():
            for item in work_dir.iterdir():
                if item.name.startswith(prefix):
                    candidates.add(item)
        for _ in range(5):
            left = []
            for p in candidates:
                if p.exists():
                    try:
                        p.unlink()
                    except Exception:
                        left.append(p)
            if not left:
                break
            candidates = set(left)
            time.sleep(0.2)
