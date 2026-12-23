"""SQLite persistence — makes Wraith a real monitor, not a live-only toy.

Stores a downsampled motion track, every state transition / anomaly event, and
supports an occupancy heatmap query (activity per hour-of-day). stdlib sqlite3.

The connection runs in WAL mode with a busy timeout so the HTTP threads can
read while the sensing thread writes, and the heatmap aggregation happens in
SQL instead of pulling a week of rows into Python.
"""

from __future__ import annotations

import os
import sqlite3
import threading
import time
from typing import List, Optional, Tuple

_SCHEMA = """
CREATE TABLE IF NOT EXISTS samples (
    ts REAL PRIMARY KEY,
    energy REAL NOT NULL,
    state TEXT NOT NULL,
    n_links INTEGER NOT NULL,
    z REAL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    kind TEXT NOT NULL,
    detail TEXT
);
CREATE TABLE IF NOT EXISTS hourly (
    hour_ts INTEGER PRIMARY KEY,
    energy_sum REAL NOT NULL,
    n INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_samples_ts ON samples(ts);
CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);
"""


class Store:
    def __init__(self, path: str = "wraith.db", retention_days: float = 30.0):
        self.path = path
        self.retention_days = retention_days
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(path, check_same_thread=False, timeout=10.0)
        try:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.execute("PRAGMA busy_timeout=5000")
        except sqlite3.Error:
            pass
        self._conn.executescript(_SCHEMA)
        self._conn.commit()
        self._backfill_hourly()
        self._last_sample_mono = 0.0
        self._last_prune_mono = 0.0
        self.prune()

    def _backfill_hourly(self) -> None:
        """One-time migration: derive the hourly rollup from existing samples."""
        try:
            if self._conn.execute("SELECT 1 FROM hourly LIMIT 1").fetchone():
                return
            if not self._conn.execute("SELECT 1 FROM samples LIMIT 1").fetchone():
                return
            self._conn.execute(
                "INSERT OR REPLACE INTO hourly(hour_ts, energy_sum, n) "
                "SELECT CAST(ts / 3600 AS INTEGER) * 3600, SUM(energy), COUNT(*) "
                "FROM samples GROUP BY 1")
            self._conn.commit()
        except sqlite3.Error:
            pass

    def prune(self, now: Optional[float] = None) -> None:
        """Delete samples and events older than `retention_days`."""
        if self.retention_days <= 0:
            return
        now = time.time() if now is None else now
        cutoff = now - self.retention_days * 86400.0
        self._last_prune_mono = time.monotonic()
        with self._lock:
            try:
                self._conn.execute("DELETE FROM samples WHERE ts < ?", (cutoff,))
                self._conn.execute("DELETE FROM events WHERE ts < ?", (cutoff,))
                self._conn.execute("DELETE FROM hourly WHERE hour_ts < ?", (cutoff,))
                self._conn.commit()
            except sqlite3.Error:
                pass

    def log_sample(self, ts: float, energy: float, state: str, n_links: int,
                   z: float = 0.0, min_interval: float = 1.0) -> None:
        # Downsample writes to ~1 Hz to keep the db small over long runs.
        # Throttle on the monotonic clock: a wall-clock step must not stall
        # logging, and a historical/replayed ts must not bypass the limit.
        mono = time.monotonic()
        if mono - self._last_sample_mono < min_interval:
            return
        if self.retention_days > 0 and mono - self._last_prune_mono >= 3600.0:
            self.prune()
        with self._lock:
            try:
                self._conn.execute(
                    "INSERT OR REPLACE INTO samples VALUES (?,?,?,?,?)",
                    (ts, energy, state, n_links, z))
                # Keep the hourly rollup in step with the sample log so the
                # occupancy heatmap never has to scan the raw table.
                hour = int(ts // 3600) * 3600
                cur = self._conn.execute(
                    "UPDATE hourly SET energy_sum = energy_sum + ?, n = n + 1 "
                    "WHERE hour_ts = ?", (energy, hour))
                if cur.rowcount == 0:
                    self._conn.execute(
                        "INSERT INTO hourly(hour_ts, energy_sum, n) "
                        "VALUES (?,?,1)", (hour, energy))
                self._conn.commit()
                self._last_sample_mono = mono
            except sqlite3.Error:
                pass

    def log_event(self, ts: float, kind: str, detail: str = "") -> None:
        with self._lock:
            try:
                self._conn.execute(
                    "INSERT INTO events (ts, kind, detail) VALUES (?,?,?)",
                    (ts, kind, detail))
                self._conn.commit()
            except sqlite3.Error:
                pass

    def recent_samples(self, seconds: float = 600) -> List[Tuple]:
        cutoff = time.time() - seconds
        with self._lock:
            cur = self._conn.execute(
                "SELECT ts, energy, state, z FROM samples WHERE ts >= ? "
                "ORDER BY ts ASC", (cutoff,))
            return cur.fetchall()

    def recent_events(self, limit: int = 50) -> List[Tuple]:
        with self._lock:
            cur = self._conn.execute(
                "SELECT ts, kind, detail FROM events ORDER BY ts DESC LIMIT ?",
                (limit,))
            return cur.fetchall()

    def occupancy_by_hour(self, days: float = 7) -> List[float]:
        """Average motion energy per hour-of-day over the last `days` days.

        Reads the hourly rollup (at most days*24 rows), never the raw sample
        table, so it stays O(1)-ish as the log grows.
        """
        cutoff = time.time() - days * 86400
        sums = [0.0] * 24
        counts = [0] * 24
        with self._lock:
            cur = self._conn.execute(
                "SELECT hour_ts, energy_sum, n FROM hourly WHERE hour_ts >= ?",
                (cutoff,))
            for hour_ts, energy_sum, n in cur.fetchall():
                h = time.localtime(hour_ts).tm_hour
                sums[h] += float(energy_sum)
                counts[h] += int(n)
        return [sums[i] / counts[i] if counts[i] else 0.0 for i in range(24)]

    def export_samples(self, seconds: Optional[float] = None) -> List[Tuple]:
        """Every sample (or the last `seconds`), oldest first."""
        with self._lock:
            if seconds:
                cur = self._conn.execute(
                    "SELECT ts, energy, state, n_links, z FROM samples "
                    "WHERE ts >= ? ORDER BY ts ASC", (time.time() - seconds,))
            else:
                cur = self._conn.execute(
                    "SELECT ts, energy, state, n_links, z FROM samples "
                    "ORDER BY ts ASC")
            return cur.fetchall()

    def export_events(self, limit: Optional[int] = None) -> List[Tuple]:
        """Every event as (id, ts, kind, detail), oldest first."""
        with self._lock:
            sql = "SELECT id, ts, kind, detail FROM events ORDER BY ts ASC"
            if limit:
                sql += " LIMIT ?"
                cur = self._conn.execute(sql, (int(limit),))
            else:
                cur = self._conn.execute(sql)
            return cur.fetchall()

    def stats(self) -> dict:
        """Row counts, time span, and on-disk size (including the WAL)."""
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*), MIN(ts), MAX(ts) FROM samples").fetchone()
            events = self._conn.execute(
                "SELECT COUNT(*) FROM events").fetchone()[0]
        size = 0
        for suffix in ("", "-wal", "-shm"):
            try:
                size += os.path.getsize(self.path + suffix)
            except OSError:
                pass
        return {"samples": row[0] or 0, "events": events or 0,
                "first_ts": row[1], "last_ts": row[2], "db_bytes": size}

    def close(self) -> None:
        with self._lock:
            self._conn.close()
