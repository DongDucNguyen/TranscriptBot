"""Cache SQLite theo (video_id, ngôn ngữ yêu cầu) và kho trạng thái job."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path


class _SqliteStore:
    def __init__(self, path: Path | str):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False, timeout=30)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            if self.path != ":memory:":
                self._conn.execute("PRAGMA journal_mode=WAL")
            self._init_schema()
            self._conn.commit()

    def _init_schema(self):  # pragma: no cover - overridden
        raise NotImplementedError

    def close(self):
        with self._lock:
            self._conn.close()


class TranscriptCache(_SqliteStore):
    def __init__(self, path, ttl_days: float = 30.0):
        self.ttl_seconds = ttl_days * 86400 if ttl_days and ttl_days > 0 else None
        super().__init__(path)

    def _init_schema(self):
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS transcripts (
                video_id TEXT NOT NULL,
                lang_key TEXT NOT NULL,
                data TEXT NOT NULL,
                created_at REAL NOT NULL,
                PRIMARY KEY (video_id, lang_key)
            )"""
        )

    @staticmethod
    def key(lang: str | None) -> str:
        return (lang or "auto").strip().lower() or "auto"

    def get(self, video_id: str, lang: str | None):
        with self._lock:
            row = self._conn.execute(
                "SELECT data, created_at FROM transcripts WHERE video_id=? AND lang_key=?",
                (video_id, self.key(lang)),
            ).fetchone()
        if row is None:
            return None
        if self.ttl_seconds is not None and time.time() - row["created_at"] > self.ttl_seconds:
            self.delete(video_id, lang)
            return None
        try:
            return json.loads(row["data"])
        except json.JSONDecodeError:
            self.delete(video_id, lang)
            return None

    def set(self, video_id: str, lang: str | None, data: dict):
        payload = json.dumps(data, ensure_ascii=False)
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO transcripts (video_id, lang_key, data, created_at) VALUES (?,?,?,?)",
                (video_id, self.key(lang), payload, time.time()),
            )
            self._conn.commit()

    def delete(self, video_id: str, lang: str | None = None):
        with self._lock:
            if lang is None:
                self._conn.execute("DELETE FROM transcripts WHERE video_id=?", (video_id,))
            else:
                self._conn.execute(
                    "DELETE FROM transcripts WHERE video_id=? AND lang_key=?", (video_id, self.key(lang))
                )
            self._conn.commit()

    def clear(self):
        with self._lock:
            self._conn.execute("DELETE FROM transcripts")
            self._conn.commit()


class JobStore(_SqliteStore):
    ACTIVE = ("queued", "running")

    def _init_schema(self):
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                video_id TEXT NOT NULL,
                language TEXT,
                allow_audio INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL,
                error TEXT,
                result TEXT,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            )"""
        )

    def create(self, job_id, video_id, language, allow_audio=False):
        now = time.time()
        with self._lock:
            self._conn.execute(
                "INSERT INTO jobs (id, video_id, language, allow_audio, status, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?)",
                (job_id, video_id, language, int(bool(allow_audio)), "queued", now, now),
            )
            self._conn.commit()

    def update(self, job_id, status, error=None, result=None):
        with self._lock:
            self._conn.execute(
                "UPDATE jobs SET status=?, error=?, result=?, updated_at=? WHERE id=?",
                (
                    status,
                    json.dumps(error, ensure_ascii=False) if error is not None else None,
                    json.dumps(result, ensure_ascii=False) if result is not None else None,
                    time.time(),
                    job_id,
                ),
            )
            self._conn.commit()

    def get(self, job_id):
        with self._lock:
            row = self._conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return self._row(row) if row else None

    def find_active(self, video_id, language, allow_audio=False):
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM jobs WHERE video_id=? AND IFNULL(language,'')=? AND allow_audio=?"
                " AND status IN ('queued','running') ORDER BY created_at DESC LIMIT 1",
                (video_id, language or "", int(bool(allow_audio))),
            ).fetchone()
        return self._row(row) if row else None

    def fail_interrupted(self):
        """Job đang dở khi tiến trình dừng -> đánh dấu thất bại."""
        err = json.dumps({"code": "internal", "message": "Job interrupted by server restart"})
        with self._lock:
            cur = self._conn.execute(
                "UPDATE jobs SET status='failed', error=?, updated_at=? WHERE status IN ('queued','running')",
                (err, time.time()),
            )
            self._conn.commit()
            return cur.rowcount

    @staticmethod
    def _row(row) -> dict:
        data = dict(row)
        data["allow_audio"] = bool(data["allow_audio"])
        for key in ("error", "result"):
            if data.get(key):
                data[key] = json.loads(data[key])
        return data
