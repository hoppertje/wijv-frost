"""Database settings, migrations and sample writes (spec §3.1-3.5)."""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

import pytest

from wijv_frost import db
from wijv_frost.migrations import MIGRATIONS

TABLES = {"sensors", "samples", "rollup_hour", "rollup_day", "rollup_dirty", "meta"}


def tables(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {str(r[0]) for r in rows}


def test_connection_settings(tmp_path: Path) -> None:
    conn = db.connect(tmp_path / "wijv.db")
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert conn.execute("PRAGMA synchronous").fetchone()[0] == 1  # NORMAL
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1


@pytest.mark.parametrize("start", range(len(MIGRATIONS) + 1))
def test_migrates_from_every_earlier_version(tmp_path: Path, start: int) -> None:
    conn = db.connect(tmp_path / "wijv.db")
    db.migrate(conn, MIGRATIONS[:start])
    assert db.user_version(conn) == start
    assert db.migrate(conn) == len(MIGRATIONS)
    assert db.user_version(conn) == len(MIGRATIONS)
    assert tables(conn) == TABLES
    assert db.integrity_ok(conn)


def test_migrate_is_idempotent(tmp_path: Path) -> None:
    conn = db.connect(tmp_path / "wijv.db")
    db.migrate(conn)
    db.migrate(conn)
    assert db.user_version(conn) == len(MIGRATIONS)


def test_failed_migration_rolls_back(tmp_path: Path) -> None:
    conn = db.connect(tmp_path / "wijv.db")
    broken = (*MIGRATIONS, ("CREATE TABLE extra (x INTEGER)", "THIS IS NOT SQL"))
    with pytest.raises(db.MigrationError, match=f"Migration {len(broken)} failed"):
        db.migrate(conn, broken)
    assert db.user_version(conn) == len(MIGRATIONS)
    assert "extra" not in tables(conn)


def test_newer_database_is_refused(tmp_path: Path) -> None:
    conn = db.connect(tmp_path / "wijv.db")
    conn.execute(f"PRAGMA user_version = {len(MIGRATIONS) + 1}")
    with pytest.raises(db.MigrationError, match="newer"):
        db.migrate(conn)


def migrated(tmp_path: Path) -> sqlite3.Connection:
    conn = db.connect(tmp_path / "wijv.db")
    db.migrate(conn)
    return conn


def test_commit_samples_creates_sensors_and_replaces_same_second(tmp_path: Path) -> None:
    conn = migrated(tmp_path)
    db.commit_samples(conn, [("noord_2", 100, -125), ("noord_2", 110, None), ("zuid_2", 100, 5)])
    db.commit_samples(conn, [("noord_2", 110, -130)])
    rows = conn.execute(
        "SELECT key, ts, value FROM samples JOIN sensors ON sensors.id = sensor_id ORDER BY key, ts"
    ).fetchall()
    assert rows == [("noord_2", 100, -125), ("noord_2", 110, -130), ("zuid_2", 100, 5)]
    assert db.last_samples(conn) == {
        "noord_2": db.LastSample(110, -130),
        "zuid_2": db.LastSample(100, 5),
    }


def test_decimals_recorded_with_first_sample_and_kept(tmp_path: Path) -> None:
    conn = migrated(tmp_path)
    db.commit_samples(conn, [("a", 1, 1)])  # no decimals given: unknown
    assert db.stored_decimals(conn) == {}
    db.commit_samples(conn, [("a", 2, 1), ("b", 2, 5)], {"a": 2, "b": 0})
    db.commit_samples(conn, [("a", 3, 1)], {"a": 3})  # never overwritten
    assert db.stored_decimals(conn) == {"a": 2, "b": 0}


def test_late_samples_mark_hours_dirty(tmp_path: Path) -> None:
    conn = migrated(tmp_path)
    conn.execute("INSERT INTO meta (k, v) VALUES (?, ?)", (db.WATERMARK_KEY, "7200"))
    db.commit_samples(conn, [("a", 3700, 1), ("a", 7300, 2)])
    dirty = conn.execute("SELECT hour FROM rollup_dirty ORDER BY hour").fetchall()
    assert dirty == [(3600,), (7200,)]


def test_failed_commit_writes_nothing(tmp_path: Path) -> None:
    conn = migrated(tmp_path)
    with pytest.raises(sqlite3.Error):
        db.commit_samples(conn, [("a", 1, 1), ("a", 2, [1])])  # type: ignore[list-item]
    # the rollback leaves neither the sensor row nor the first sample
    assert conn.execute("SELECT count(*) FROM samples").fetchone()[0] == 0
    assert not conn.in_transaction


def test_database_runs_in_worker_thread(tmp_path: Path) -> None:
    async def scenario() -> None:
        database = db.Database(tmp_path / "wijv.db")
        version = await database.run(db.migrate)
        assert version == len(MIGRATIONS)
        await database.run(lambda c: db.commit_samples(c, [("a", 1, 1)]))
        assert await database.size() > 0
        await database.close()

    asyncio.run(scenario())
