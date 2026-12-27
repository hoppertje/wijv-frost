"""Write buffer, retries, 24 h cap and backup pause/resume (spec §4.7, §7)."""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest

from wijv_frost import db
from wijv_frost.collector import Sample
from wijv_frost.writer import BackupError, Writer, to_row

T0 = 1_767_225_600


class FakeClock:
    def __init__(self) -> None:
        self.t = T0

    def __call__(self) -> int:
        return self.t


class FlakyDatabase(db.Database):
    """A real database that can be told to fail every call."""

    fail = False

    async def run[T](self, fn: Callable[[sqlite3.Connection], T]) -> T:
        if self.fail:
            raise sqlite3.OperationalError("disk I/O error")
        return await super().run(fn)


def rows(path: Path) -> list[tuple[str, int, int | None]]:
    conn = sqlite3.connect(path)
    try:
        return [
            (str(k), int(t), v)
            for k, t, v in conn.execute(
                "SELECT key, ts, value FROM samples JOIN sensors ON sensors.id = sensor_id "
                "ORDER BY ts, key"
            )
        ]
    finally:
        conn.close()


def run(
    tmp_path: Path, test: Callable[[Writer, FlakyDatabase, FakeClock], Awaitable[None]]
) -> None:
    async def main() -> None:
        clock = FakeClock()
        database = FlakyDatabase(tmp_path / "wijv.db")
        await database.run(db.migrate)
        writer = Writer(database, clock, auto_resume_after=0.05)
        try:
            await test(writer, database, clock)
        finally:
            await writer.close()
            await database.close()

    asyncio.run(main())


def sample(ts: int, value: float | None = 1.5, key: str = "a") -> Sample:
    return Sample(key, T0 + ts, value, 2)


@pytest.mark.parametrize(
    ("value", "decimals", "stored"),
    [(-1.15, 2, -115), (0.07, 2, 7), (12345.0, 0, 12345), (-0.1, 1, -1), (None, 2, None)],
)
def test_values_are_stored_as_scaled_integers(
    value: float | None, decimals: int, stored: int | None
) -> None:
    assert to_row(Sample("a", 1, value, decimals)) == ("a", 1, stored)


def test_commit_writes_buffer_in_one_go(tmp_path: Path) -> None:
    async def test(writer: Writer, database: FlakyDatabase, clock: FakeClock) -> None:
        writer.add(sample(0))
        writer.add(sample(10, None))
        assert writer.buffer_size == 2
        clock.t += 60
        assert await writer.commit()
        assert writer.buffer_size == 0
        assert writer.last_commit == T0 + 60
        assert writer.keys_with_data == {"a"}
        assert writer.stored_decimals == {"a": 2}
        assert rows(database.path) == [("a", T0, 150), ("a", T0 + 10, None)]

    run(tmp_path, test)


def test_decimals_in_use_include_buffered_samples(tmp_path: Path) -> None:
    async def test(writer: Writer, database: FlakyDatabase, clock: FakeClock) -> None:
        writer.add(sample(0))
        writer.add(Sample("b", T0, 1.0, 1))
        await writer.commit()
        writer.add(Sample("c", T0, 1.0, 0))
        assert writer.decimals_in_use() == {"a": 2, "b": 1, "c": 0}
        assert await database.run(db.stored_decimals) == {"a": 2, "b": 1}

    run(tmp_path, test)


def test_failed_commit_keeps_buffer_and_retries(tmp_path: Path) -> None:
    async def test(writer: Writer, database: FlakyDatabase, clock: FakeClock) -> None:
        writer.add(sample(0))
        database.fail = True
        assert not await writer.commit()
        assert writer.buffer_size == 1
        assert writer.failing_since == T0
        assert not writer.write_error
        clock.t += 600
        writer.add(sample(600))
        assert not await writer.commit()
        assert writer.write_error  # failing for 10 minutes
        database.fail = False
        assert await writer.commit()
        assert not writer.write_error and writer.failing_since is None
        assert rows(database.path) == [("a", T0, 150), ("a", T0 + 600, 150)]

    run(tmp_path, test)


def test_buffer_keeps_at_most_24_hours(tmp_path: Path) -> None:
    async def test(writer: Writer, database: FlakyDatabase, clock: FakeClock) -> None:
        database.fail = True
        for hour in range(26):
            clock.t = T0 + hour * 3600
            writer.add(sample(hour * 3600))
            await writer.commit()
        # entries older than 24 h (added at hours 0 and 1) were dropped
        assert writer.dropped == 1
        clock.t += 3600
        await writer.commit()
        assert writer.dropped == 2
        assert writer.buffer_size == 24
        database.fail = False
        assert await writer.commit()
        assert writer.dropped == 0
        assert len(rows(database.path)) == 24

    run(tmp_path, test)


def test_backup_pause_commits_checkpoints_and_holds_writes(tmp_path: Path) -> None:
    async def test(writer: Writer, database: FlakyDatabase, clock: FakeClock) -> None:
        writer.auto_resume_after = 60
        writer.add(sample(0))
        await writer.pause()
        assert writer.paused
        assert rows(database.path) == [("a", T0, 150)]
        wal = database.path.with_name("wijv.db-wal")
        assert not wal.exists() or wal.stat().st_size == 0
        writer.add(sample(10))
        assert not await writer.commit()
        assert writer.buffer_size == 1
        await writer.resume()
        assert not writer.paused
        assert writer.buffer_size == 0
        assert len(rows(database.path)) == 2

    run(tmp_path, test)


def test_backup_pause_fails_if_buffer_cannot_be_committed(tmp_path: Path) -> None:
    async def test(writer: Writer, database: FlakyDatabase, clock: FakeClock) -> None:
        writer.add(sample(0))
        database.fail = True
        with pytest.raises(BackupError):
            await writer.pause()
        assert not writer.paused
        database.fail = False

    run(tmp_path, test)


def test_backup_auto_resumes(tmp_path: Path) -> None:
    async def test(writer: Writer, database: FlakyDatabase, clock: FakeClock) -> None:
        await writer.pause()
        writer.add(sample(0))
        await asyncio.sleep(0.2)
        assert not writer.paused
        assert writer.backup_timed_out
        assert writer.buffer_size == 0
        # the next backup clears the timeout flag
        await writer.pause()
        assert not writer.backup_timed_out
        await writer.resume()

    run(tmp_path, test)


def test_close_commits_even_when_paused(tmp_path: Path) -> None:
    async def test(writer: Writer, database: FlakyDatabase, clock: FakeClock) -> None:
        writer.auto_resume_after = 60
        await writer.pause()
        writer.add(sample(0, None))
        await writer.close()
        assert rows(database.path) == [("a", T0, None)]

    run(tmp_path, test)


def test_run_commits_periodically(tmp_path: Path) -> None:
    async def test(writer: Writer, database: FlakyDatabase, clock: FakeClock) -> None:
        writer.interval = 0.01
        task = asyncio.create_task(writer.run())
        writer.add(sample(0))
        for _ in range(100):
            await asyncio.sleep(0.01)
            if writer.buffer_size == 0:
                break
        task.cancel()
        assert rows(database.path) == [("a", T0, 150)]

    run(tmp_path, test)
