"""/api/series (spec §5.3): resolution choice, alignment, sources and gaps."""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from wijv_frost import db
from wijv_frost.rollup import rollup_step
from wijv_frost.series import SeriesInfo, bucket_windows, choose_bucket, query_series

AMS = ZoneInfo("Europe/Amsterdam")
INFO = SeriesInfo("a", "A", "°C", 2, 450)
T0 = int(datetime(2025, 3, 24, tzinfo=AMS).timestamp())  # a Monday, local midnight


@pytest.mark.parametrize(
    ("span", "bucket"),
    [
        (2000 * 60, 60),
        (2000 * 60 + 1, 300),
        (86400 * 30, 1800),
        (86400 * 60, 3600),
        (86400 * 365, 21600),
        (86400 * 365 * 5, 86400),
        (86400 * 365 * 6, 604800),
    ],
)
def test_choose_bucket_takes_smallest_that_fits_budget(span: int, bucket: int) -> None:
    assert choose_bucket(0, span) == bucket


def test_day_and_week_buckets_start_at_local_midnight_over_dst() -> None:
    days = bucket_windows(T0 + 3600, T0 + 8 * 86400, 86400, AMS)
    starts = [datetime.fromtimestamp(a, AMS) for a, _ in days]
    assert all((d.hour, d.minute) == (0, 0) for d in starts)
    assert [b - a for a, b in days][5:8] == [86400, 23 * 3600, 86400]  # 30-03 is 23 h
    weeks = bucket_windows(T0 + 3 * 86400, T0 + 30 * 86400, 604800, AMS)
    assert all(datetime.fromtimestamp(a, AMS).weekday() == 0 for a, _ in weeks)
    assert weeks[0][0] == T0
    hours = bucket_windows(T0 + 100, T0 + 3 * 3600, 3600, AMS)
    assert all(a % 3600 == 0 for a, _ in hours)


def make_db(tmp_path: Path, rows: list[db.Row], target: int) -> sqlite3.Connection:
    conn = db.connect(tmp_path / "wijv.db")
    db.migrate(conn)
    db.commit_samples(conn, rows, {"a": 2})
    while rollup_step(conn, target, AMS, {"a": 450}).more:
        pass
    return conn


def series(conn: sqlite3.Connection, start: int, end: int, now: int, **kw: Any) -> Any:
    return query_series(conn, [INFO], start, end, now=now, tz=AMS, **kw)


def test_raw_points_mark_gaps_with_null(tmp_path: Path) -> None:
    rows: list[db.Row] = [
        ("a", T0, 125),
        ("a", T0 + 300, 130),  # held 450 s, then a gap until the next sample
        ("a", T0 + 1000, 140),
        ("a", T0 + 1100, None),  # end marker
        ("a", T0 + 2000, 150),  # last value, still held at "now"
    ]
    conn = make_db(tmp_path, rows, T0 + 2100)
    body = series(conn, T0, T0 + 3600, now=T0 + 2100)
    assert body["resolution"] == "raw" and body["bucket"] is None
    assert body["series"][0]["points"] == [
        [T0, 1.25],
        [T0 + 300, 1.3],
        [T0 + 750, None],
        [T0 + 1000, 1.4],
        [T0 + 1100, None],
        [T0 + 2000, 1.5],
    ]


def test_bucketed_from_rollups_and_samples_agrees(tmp_path: Path) -> None:
    # value 1.00 every 300 s for 3 days, with a 2-hour hole on day 2
    hole = range(T0 + 86400 + 7200, T0 + 86400 + 4 * 3600)
    rows: list[db.Row] = [("a", ts, 100) for ts in range(T0, T0 + 3 * 86400, 300) if ts not in hole]
    now = T0 + 3 * 86400
    conn = make_db(tmp_path, rows, now - 5000)  # last hours not rolled up yet
    body = series(conn, T0, now, now=now, budget=100)
    assert body["resolution"] == "bucket" and body["bucket"] == 3600
    points = body["series"][0]["points"]
    assert len(points) == 72
    assert all(p[1:] == [1.0, 1.0, 1.0] for i, p in enumerate(points) if i not in (26, 27))
    # an hour entirely in the gap still gets a row, with nulls
    assert points[27] == [T0 + 86400 + 3 * 3600, None, None, None]
    days = series(conn, T0, now, now=now, budget=3)["series"][0]["points"]
    assert [p[0] for p in days] == [T0, T0 + 86400, T0 + 2 * 86400]
    assert all(p[1] == 1.0 for p in days)
