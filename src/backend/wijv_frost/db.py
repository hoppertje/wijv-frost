"""SQLite access (spec §3). All calls run in one dedicated worker thread.

The synchronous functions take a connection and are used by the writer thread, the
generator and tests. `Database` wraps one connection and runs those functions in its
own single-thread executor, so the event loop never blocks on SQLite.
"""

from __future__ import annotations

import asyncio
import contextlib
import sqlite3
import threading
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from wijv_frost.migrations import MIGRATIONS, Migration

WATERMARK_KEY = "rollup_watermark"
HOUR = 3600

Row = tuple[str, int, int | None]
"""One sample as stored: (meetpunt key, ts, value * 10^decimals or None = end marker)."""


class MigrationError(Exception):
    """A migration failed (rolled back) or the database is newer than this add-on."""


def connect(path: Path) -> sqlite3.Connection:
    """Open the database with the settings of spec §3.1 (autocommit; explicit BEGIN)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def user_version(conn: sqlite3.Connection) -> int:
    return int(conn.execute("PRAGMA user_version").fetchone()[0])


def migrate(conn: sqlite3.Connection, migrations: Sequence[Migration] = MIGRATIONS) -> int:
    """Run every pending migration, each in its own transaction. Returns the new version."""
    current = user_version(conn)
    if current > len(migrations):
        raise MigrationError(
            f"Database version {current} is newer than this add-on supports ({len(migrations)})"
        )
    for version in range(current + 1, len(migrations) + 1):
        try:
            conn.execute("BEGIN IMMEDIATE")
            for statement in migrations[version - 1]:
                conn.execute(statement)
            conn.execute(f"PRAGMA user_version = {version}")
            conn.execute("COMMIT")
        except sqlite3.Error as err:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise MigrationError(f"Migration {version} failed: {err}") from err
    return len(migrations)


def _sensor_ids(
    conn: sqlite3.Connection, keys: Iterable[str], decimals: Mapping[str, int]
) -> dict[str, int]:
    ids: dict[str, int] = {}
    for key in set(keys):
        conn.execute("INSERT OR IGNORE INTO sensors (key) VALUES (?)", (key,))
        if key in decimals:
            conn.execute(
                "UPDATE sensors SET decimals = ? WHERE key = ? AND decimals IS NULL",
                (decimals[key], key),
            )
        ids[key] = int(conn.execute("SELECT id FROM sensors WHERE key = ?", (key,)).fetchone()[0])
    return ids


def read_watermark(conn: sqlite3.Connection) -> int | None:
    row = conn.execute("SELECT v FROM meta WHERE k = ?", (WATERMARK_KEY,)).fetchone()
    return int(row[0]) if row is not None else None


def write_meta_watermark(conn: sqlite3.Connection, watermark: int) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO meta (k, v) VALUES (?, ?)", (WATERMARK_KEY, str(watermark))
    )


def commit_samples(
    conn: sqlite3.Connection, rows: Sequence[Row], decimals: Mapping[str, int] | None = None
) -> None:
    """Write samples in one transaction (newer value replaces one in the same second).

    `decimals` (per key) is recorded for meetpunten that have none stored yet.

    Samples older than the rollup watermark are late data: their hour and the next one
    are marked dirty for the rollup job (spec §3.4).
    """
    if not rows:
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        ids = _sensor_ids(conn, (key for key, _, _ in rows), decimals or {})
        conn.executemany(
            "INSERT OR REPLACE INTO samples (sensor_id, ts, value) VALUES (?, ?, ?)",
            ((ids[key], ts, value) for key, ts, value in rows),
        )
        watermark = read_watermark(conn)
        if watermark is not None:
            dirty = {
                (ids[key], hour)
                for key, ts, _ in rows
                if ts < watermark
                for hour in (ts - ts % HOUR, ts - ts % HOUR + HOUR)
            }
            conn.executemany(
                "INSERT OR IGNORE INTO rollup_dirty (sensor_id, hour) VALUES (?, ?)", dirty
            )
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def sensor_id(conn: sqlite3.Connection, key: str) -> int | None:
    row = conn.execute("SELECT id FROM sensors WHERE key = ?", (key,)).fetchone()
    return None if row is None else int(row[0])


def delete_ranges(conn: sqlite3.Connection, key: str, ranges: Sequence[tuple[int, int]]) -> int:
    """Delete the samples in the ranges in one transaction; mark their hours (and the
    next ones) dirty when they are before the rollup watermark."""
    sid = sensor_id(conn, key)
    if sid is None or not ranges:
        return 0
    deleted = 0
    conn.execute("BEGIN IMMEDIATE")
    try:
        watermark = read_watermark(conn)
        for a, b in ranges:
            if watermark is not None:
                for offset in (0, HOUR):
                    conn.execute(
                        "INSERT OR IGNORE INTO rollup_dirty (sensor_id, hour) "
                        "SELECT DISTINCT sensor_id, ts - ts % 3600 + ? FROM samples "
                        "WHERE sensor_id = ? AND ts >= ? AND ts < ? AND ts < ?",
                        (offset, sid, a, b, watermark),
                    )
            deleted += conn.execute(
                "DELETE FROM samples WHERE sensor_id = ? AND ts >= ? AND ts < ?", (sid, a, b)
            ).rowcount
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    return deleted


@dataclass(frozen=True)
class LastSample:
    ts: int
    value: int | None


def last_samples(conn: sqlite3.Connection) -> dict[str, LastSample]:
    """The newest sample per meetpunt key (for the clock-jump rule after a restart)."""
    result: dict[str, LastSample] = {}
    for sensor_id, key in conn.execute("SELECT id, key FROM sensors").fetchall():
        row = conn.execute(
            "SELECT ts, value FROM samples WHERE sensor_id = ? ORDER BY ts DESC LIMIT 1",
            (sensor_id,),
        ).fetchone()
        if row is not None:
            result[str(key)] = LastSample(int(row[0]), None if row[1] is None else int(row[1]))
    return result


def stored_decimals(conn: sqlite3.Connection) -> dict[str, int]:
    """Decimals of the stored values per meetpunt key (only keys that have them)."""
    rows = conn.execute("SELECT key, decimals FROM sensors WHERE decimals IS NOT NULL")
    return {str(key): int(d) for key, d in rows.fetchall()}


def checkpoint_truncate(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")


def integrity_ok(conn: sqlite3.Connection) -> bool:
    return bool(conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok")


def db_size(path: Path) -> int:
    """Bytes used by the database file plus its WAL."""
    total = 0
    for p in (path, path.with_name(path.name + "-wal")):
        with contextlib.suppress(FileNotFoundError):
            total += p.stat().st_size
    return total


class Database:
    """One connection, used only from its own worker thread."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="wijv-db")
        self._conn: sqlite3.Connection | None = None

    async def run[T](self, fn: Callable[[sqlite3.Connection], T]) -> T:
        """Run `fn(conn)` in the database thread."""
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._executor, partial(self._call, fn))

    def _call[T](self, fn: Callable[[sqlite3.Connection], T]) -> T:
        if self._conn is None:
            self._conn = connect(self.path)
        return fn(self._conn)

    async def size(self) -> int:
        return await asyncio.to_thread(db_size, self.path)

    async def close(self) -> None:
        def _close(_: sqlite3.Connection) -> None:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

        if self._conn is not None:
            await self.run(_close)
        self._executor.shutdown(wait=True)


class ReadPool:
    """A few read-only connections in their own threads (API reads, spec §3.1).

    Reads never queue behind the writer or the rollup job: with WAL, readers and the
    writer run concurrently.
    """

    def __init__(self, path: Path, workers: int = 3) -> None:
        self.path = path
        self._executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="wijv-read")
        self._local = threading.local()
        self._conns: list[sqlite3.Connection] = []
        self._conns_lock = threading.Lock()

    async def run[T](self, fn: Callable[[sqlite3.Connection], T]) -> T:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._executor, partial(self._call, fn))

    def _call[T](self, fn: Callable[[sqlite3.Connection], T]) -> T:
        conn: sqlite3.Connection | None = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False)
            conn.execute("PRAGMA query_only=ON")
            self._local.conn = conn
            with self._conns_lock:
                self._conns.append(conn)
        return fn(conn)

    async def close(self) -> None:
        await asyncio.to_thread(self._executor.shutdown, wait=True)
        with self._conns_lock:
            for conn in self._conns:
                conn.close()
            self._conns.clear()
