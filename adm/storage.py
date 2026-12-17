"""Thread-safe SQLite persistence for downloads, chunk maps, queues, and crash recovery."""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from adm.config import get_app_data_dir


@dataclass
class DownloadRecord:
    id: int = 0
    url: str = ""
    final_url: str = ""
    filename: str = ""
    save_dir: str = ""
    category: str = "General"
    kind: str = "http"                # "http" | "media"
    quality: str = "Best Available"
    status: str = "Queued"            # "Queued"|"Downloading"|"Merging"|"Paused"|"Completed"|"Error"
    total_bytes: int = 0
    downloaded_bytes: int = 0
    resumable: bool = True
    segments_json: str = "[]"
    headers_json: str = "{}"
    cookies_str: str = ""
    queue_name: str = "Main Queue"
    speed_limit_kbps: int = 0         # Per-download limit (0 = use global/unlimited)
    connections: int = 8
    on_complete: str = "None"         # "None" | "Open File" | "Open Folder"
    description: str = ""
    created_at: str = field(default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    completed_at: str = ""
    error_msg: str = ""
    # Extended metadata (backward-compatible schema migration)
    etag: str = ""
    last_modified: str = ""
    content_type: str = ""
    source_browser: str = ""          # "chrome" | "edge" | "firefox" | ""
    incomplete_dir: str = ""          # Dedicated Incomplete/ dir for partial files
    media_format_id: str = ""         # Specific yt-dlp format selector if user chose exact resolution/audio
    audio_format: str = "M4A"         # "MP3" | "M4A" | "WebM" | "WAV"
    audio_bitrate: str = "192k"       # "320k" | "256k" | "192k" | "128k"
    video_container: str = "MP4"      # "MP4" | "MKV" | "Original"

    # Runtime-only volatile telemetry (not stored in DB)
    speed_bps: float = 0.0
    eta_seconds: float | None = None
    percent: float = 0.0
    segments_live: list[dict[str, Any]] = field(default_factory=list)

    @property
    def full_path(self) -> Path:
        return Path(self.save_dir) / self.filename

    @property
    def part_path(self) -> Path:
        """Keep incomplete .adm.part files isolated in Incomplete/ instead of completed folder."""
        if self.incomplete_dir:
            inc = Path(self.incomplete_dir)
            inc.mkdir(parents=True, exist_ok=True)
            tag = f"{self.id}_" if self.id else ""
            return inc / f"{tag}{self.filename}.adm.part"
        return Path(str(self.full_path) + ".adm.part")

    def get_headers(self) -> dict[str, str]:
        try:
            d = json.loads(self.headers_json or "{}")
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}

    def get_segments(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.segments_json or "[]")
            return data if isinstance(data, list) else []
        except Exception:
            return []


class DownloadStore:
    """Thread-safe SQLite store backing all downloads across restarts."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or (get_app_data_dir() / "downloads.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS downloads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    url TEXT NOT NULL,
                    final_url TEXT DEFAULT '',
                    filename TEXT NOT NULL,
                    save_dir TEXT NOT NULL,
                    category TEXT DEFAULT 'General',
                    kind TEXT DEFAULT 'http',
                    quality TEXT DEFAULT 'Best Available',
                    status TEXT DEFAULT 'Queued',
                    total_bytes INTEGER DEFAULT 0,
                    downloaded_bytes INTEGER DEFAULT 0,
                    resumable INTEGER DEFAULT 1,
                    segments_json TEXT DEFAULT '[]',
                    headers_json TEXT DEFAULT '{}',
                    cookies_str TEXT DEFAULT '',
                    queue_name TEXT DEFAULT 'Main Queue',
                    speed_limit_kbps INTEGER DEFAULT 0,
                    connections INTEGER DEFAULT 8,
                    on_complete TEXT DEFAULT 'None',
                    description TEXT DEFAULT '',
                    created_at TEXT DEFAULT '',
                    completed_at TEXT DEFAULT '',
                    error_msg TEXT DEFAULT ''
                )
                """
            )
            # Non-destructive schema migration for new columns (preserves all existing records!)
            existing_cols = {
                r["name"] for r in self._conn.execute("PRAGMA table_info(downloads)").fetchall()
            }
            new_cols = [
                ("etag", "TEXT DEFAULT ''"),
                ("last_modified", "TEXT DEFAULT ''"),
                ("content_type", "TEXT DEFAULT ''"),
                ("source_browser", "TEXT DEFAULT ''"),
                ("incomplete_dir", "TEXT DEFAULT ''"),
                ("media_format_id", "TEXT DEFAULT ''"),
                ("audio_format", "TEXT DEFAULT 'M4A'"),
                ("audio_bitrate", "TEXT DEFAULT '192k'"),
                ("video_container", "TEXT DEFAULT 'MP4'"),
            ]
            for col_name, col_def in new_cols:
                if col_name not in existing_cols:
                    self._conn.execute(f"ALTER TABLE downloads ADD COLUMN {col_name} {col_def}")

            # Normalize legacy "Music" category label to "Audio" without deleting any records
            self._conn.execute("UPDATE downloads SET category = 'Audio' WHERE category = 'Music'")

            # Recover any downloads that were mid-flight when the app last closed
            self._conn.execute(
                "UPDATE downloads SET status = 'Paused' WHERE status IN ('Downloading', 'Merging')"
            )
            self._conn.commit()

    def _row_to_record(self, row: sqlite3.Row) -> DownloadRecord:
        total = int(row["total_bytes"] or 0)
        done = int(row["downloaded_bytes"] or 0)
        pct = 100.0 if row["status"] == "Completed" else ((done / total * 100.0) if total > 0 else 0.0)
        keys = set(row.keys())
        rec = DownloadRecord(
            id=int(row["id"]),
            url=row["url"],
            final_url=row["final_url"] or "",
            filename=row["filename"],
            save_dir=row["save_dir"],
            category="Audio" if (row["category"] == "Music") else (row["category"] or "General"),
            kind=row["kind"] or "http",
            quality=row["quality"] or "Best Available",
            status=row["status"] or "Queued",
            total_bytes=total,
            downloaded_bytes=done,
            resumable=bool(row["resumable"]),
            segments_json=row["segments_json"] or "[]",
            headers_json=row["headers_json"] or "{}",
            cookies_str=row["cookies_str"] or "",
            queue_name=row["queue_name"] or "Main Queue",
            speed_limit_kbps=int(row["speed_limit_kbps"] or 0),
            connections=int(row["connections"] or 8),
            on_complete=row["on_complete"] or "None",
            description=row["description"] or "",
            created_at=row["created_at"] or "",
            completed_at=row["completed_at"] or "",
            error_msg=row["error_msg"] or "",
            etag=(row["etag"] or "") if "etag" in keys else "",
            last_modified=(row["last_modified"] or "") if "last_modified" in keys else "",
            content_type=(row["content_type"] or "") if "content_type" in keys else "",
            source_browser=(row["source_browser"] or "") if "source_browser" in keys else "",
            incomplete_dir=(row["incomplete_dir"] or "") if "incomplete_dir" in keys else "",
            media_format_id=(row["media_format_id"] or "") if "media_format_id" in keys else "",
            audio_format=(row["audio_format"] or "M4A") if "audio_format" in keys else "M4A",
            audio_bitrate=(row["audio_bitrate"] or "192k") if "audio_bitrate" in keys else "192k",
            video_container=(row["video_container"] or "MP4") if "video_container" in keys else "MP4",
            percent=pct,
        )
        rec.segments_live = rec.get_segments()
        return rec

    def add(self, rec: DownloadRecord) -> DownloadRecord:
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO downloads (
                    url, final_url, filename, save_dir, category, kind, quality,
                    status, total_bytes, downloaded_bytes, resumable, segments_json,
                    headers_json, cookies_str, queue_name, speed_limit_kbps, connections,
                    on_complete, description, created_at, completed_at, error_msg,
                    etag, last_modified, content_type, source_browser, incomplete_dir,
                    media_format_id, audio_format, audio_bitrate, video_container
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec.url, rec.final_url, rec.filename, rec.save_dir, rec.category,
                    rec.kind, rec.quality, rec.status, rec.total_bytes, rec.downloaded_bytes,
                    1 if rec.resumable else 0, rec.segments_json, rec.headers_json,
                    rec.cookies_str, rec.queue_name, rec.speed_limit_kbps, rec.connections,
                    rec.on_complete, rec.description, rec.created_at, rec.completed_at,
                    rec.error_msg, rec.etag, rec.last_modified, rec.content_type,
                    rec.source_browser, rec.incomplete_dir, rec.media_format_id,
                    rec.audio_format, rec.audio_bitrate, rec.video_container,
                ),
            )
            self._conn.commit()
            rec.id = int(cur.lastrowid)
            return rec

    def update(self, rec: DownloadRecord) -> None:
        with self._lock:
            self._conn.execute(
                """
                UPDATE downloads SET
                    url=?, final_url=?, filename=?, save_dir=?, category=?, kind=?, quality=?,
                    status=?, total_bytes=?, downloaded_bytes=?, resumable=?, segments_json=?,
                    headers_json=?, cookies_str=?, queue_name=?, speed_limit_kbps=?, connections=?,
                    on_complete=?, description=?, completed_at=?, error_msg=?,
                    etag=?, last_modified=?, content_type=?, source_browser=?, incomplete_dir=?,
                    media_format_id=?, audio_format=?, audio_bitrate=?, video_container=?
                WHERE id=?
                """,
                (
                    rec.url, rec.final_url, rec.filename, rec.save_dir, rec.category,
                    rec.kind, rec.quality, rec.status, rec.total_bytes, rec.downloaded_bytes,
                    1 if rec.resumable else 0, rec.segments_json, rec.headers_json,
                    rec.cookies_str, rec.queue_name, rec.speed_limit_kbps, rec.connections,
                    rec.on_complete, rec.description, rec.completed_at, rec.error_msg,
                    rec.etag, rec.last_modified, rec.content_type, rec.source_browser,
                    rec.incomplete_dir, rec.media_format_id, rec.audio_format,
                    rec.audio_bitrate, rec.video_container, rec.id,
                ),
            )
            self._conn.commit()

    def delete(self, download_id: int) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM downloads WHERE id=?", (download_id,))
            self._conn.commit()

    def get(self, download_id: int) -> DownloadRecord | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM downloads WHERE id=?", (download_id,)).fetchone()
            return self._row_to_record(row) if row else None

    def list_all(self) -> list[DownloadRecord]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM downloads ORDER BY id DESC").fetchall()
            return [self._row_to_record(r) for r in rows]

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except Exception:
                pass
