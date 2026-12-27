"""Rollups (spec §3.4): time-weighted math, watermark, dirty recompute, DST days."""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from wijv_frost import db
from wijv_frost.rollup import DAY_WATERMARK_KEY, aggregate, read_int_meta, rollup_step

H = 1_700_000_000 - 1_700_000_000 % 3600
AMS = ZoneInfo("Europe/Amsterdam")


def test_aggregate_holds_the_sample_before_the_hour() -> None:
    samples = [(H - 100, 10), (H + 200, 20), (H + 300, None)]
    assert aggregate(samples, [(H, H + 3600)], 450) == [(10, 20, 10 * 200 + 20 * 100, 300, 1)]


def test_aggregate_caps_hold_at_gap_after_and_end_markers_hold_nothing() -> None:
    samples = [(H, 5), (H + 1000, 7), (H + 1100, None), (H + 2000, 9)]
    # 5 held 450 s (cap), 7 held 100 s (end marker), 9 held 450 s, then nothing
    assert aggregate(samples, [(H, H + 3600)], 450) == [
        (5, 9, 5 * 450 + 7 * 100 + 9 * 450, 1000, 3)
    ]
    # the hold of the last value before a window can run out before it starts
    assert aggregate([(H - 500, 1)], [(H, H + 3600)], 450) == [None]


def test_aggregate_splits_over_windows_and_stops_at_until() -> None:
    samples = [(H + 50, 2)]
    windows = [(H, H + 60), (H + 60, H + 120), (H + 120, H + 180)]
    assert aggregate(samples, windows, 450, until=H + 100) == [
        (2, 2, 20, 10, 1),
        (2, 2, 80, 40, 0),
        None,
    ]


def run_all(conn: sqlite3.Connection, target: int, tz: ZoneInfo | None = None) -> None:
    while rollup_step(conn, target, tz, {}, max_hours=5).more:
        pass


def open_db(tmp_path: Path) -> sqlite3.Connection:
    conn = db.connect(tmp_path / "wijv.db")
    db.migrate(conn)
    return conn


def hour_rows(conn: sqlite3.Connection) -> list[tuple[int, ...]]:
    return [
        tuple(r)
        for r in conn.execute(
            "SELECT bucket, min, max, sum, seconds, count FROM rollup_hour ORDER BY bucket"
        )
    ]


def test_watermark_and_dirty_recompute(tmp_path: Path) -> None:
    conn = open_db(tmp_path)
    db.commit_samples(conn, [("a", H + 10, 100), ("a", H + 3700, 200)])
    run_all(conn, H + 3 * 3600 + 30)
    # only complete hours up to the last commit; hour 2 has no held data → no row
    assert db.read_watermark(conn) == H + 3 * 3600
    assert hour_rows(conn) == [
        (H, 100, 100, 100 * 450, 450, 1),
        (H + 3600, 200, 200, 200 * 450, 450, 1),
    ]
    # late sample in hour 0: hour 0 and hour 1 become dirty and are recomputed
    db.commit_samples(conn, [("a", H + 3590, 50)])
    assert conn.execute("SELECT COUNT(*) FROM rollup_dirty").fetchone()[0] == 2
    run_all(conn, H + 3 * 3600 + 30)
    assert conn.execute("SELECT COUNT(*) FROM rollup_dirty").fetchone()[0] == 0
    assert hour_rows(conn) == [
        (H, 50, 100, 100 * 450 + 50 * 10, 460, 2),
        (H + 3600, 50, 200, 50 * 100 + 200 * 450, 550, 1),
    ]
    # end markers that remove all data from an hour: its stale row is deleted
    db.commit_samples(conn, [("a", H + 3600, None), ("a", H + 3700, None)])
    run_all(conn, H + 3 * 3600 + 30)
    assert hour_rows(conn) == [(H, 50, 100, 100 * 450 + 50 * 10, 460, 2)]


@pytest.mark.parametrize(
    ("date", "hours"),
    [("2025-03-30", 23), ("2025-10-26", 25), ("2026-03-29", 23), ("2026-10-25", 25)],
)
def test_dst_days_have_23_or_25_hours(tmp_path: Path, date: str, hours: int) -> None:
    conn = open_db(tmp_path)
    day = int(datetime.fromisoformat(date).replace(tzinfo=AMS).timestamp())
    start, end = day - 86400, day + 2 * 86400
    db.commit_samples(conn, [("a", ts, 1) for ts in range(start, end, 300)])
    run_all(conn, end + 7200, AMS)
    rows = dict(
        (int(r[0]), int(r[1])) for r in conn.execute("SELECT bucket, seconds FROM rollup_day")
    )
    assert rows[day] == hours * 3600
    # buckets at local midnight; the following day is complete and rolled up as well
    assert rows[day - 86400] == 86400
    assert read_int_meta(conn, DAY_WATERMARK_KEY) is not None
    late = day + hours * 3600
    assert rows[late] == 86400 or late + 86400 > end
