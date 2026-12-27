"""/api/export.csv (spec §5.4): grid, time-weighted means, gaps and the Dutch CSV format."""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from wijv_frost import db
from wijv_frost.export import (
    MAX_ROWS,
    TooManyRowsError,
    build_csv,
    filename,
    parse_bucket,
)
from wijv_frost.rollup import rollup_step
from wijv_frost.series import SeriesInfo

AMS = ZoneInfo("Europe/Amsterdam")
A = SeriesInfo("a", "Noord 2 – ijsvloer", "°C", 2, 450)
B = SeriesInfo("b", "Stroom", None, 1, 450)
T0 = int(datetime(2025, 1, 6, 12, 0, tzinfo=AMS).timestamp())  # 11:00 UTC


def make_db(tmp_path: Path, rows: list[db.Row], target: int) -> sqlite3.Connection:
    conn = db.connect(tmp_path / "wijv.db")
    db.migrate(conn)
    db.commit_samples(conn, rows, {"a": 2, "b": 1})
    while rollup_step(conn, target, AMS, {"a": 450, "b": 450}).more:
        pass
    return conn


def lines(text: str) -> list[str]:
    assert text.startswith("﻿")
    assert text.endswith("\r\n")
    return text[1:].split("\r\n")[:-1]


def test_raw_grid_means_gaps_and_format(tmp_path: Path) -> None:
    rows: list[db.Row] = [
        ("a", T0, -125),  # -1.25 for 30 s
        ("a", T0 + 30, -175),  # -1.75 for 30 s → minute mean -1.50
        ("a", T0 + 60, -100),  # held 450 s: until T0 + 510
        ("b", T0 + 120, 123),  # 12.3
        ("b", T0 + 150, None),  # end marker: b holds only 30 s
    ]
    conn = make_db(tmp_path, rows, T0)
    text = build_csv(conn, [A, B], T0, T0 + 600, 60, now=T0 + 3600, tz=AMS)
    out = lines(text)
    assert out[0] == "Tijd;Noord 2 – ijsvloer (°C);Stroom"
    assert out[1:] == [
        "06-01-2025 12:00;-1,50;",
        "06-01-2025 12:01;-1,00;",
        "06-01-2025 12:02;-1,00;12,3",  # b held half the minute: mean over held time
        "06-01-2025 12:03;-1,00;",
        "06-01-2025 12:04;-1,00;",
        "06-01-2025 12:05;-1,00;",
        "06-01-2025 12:06;-1,00;",
        "06-01-2025 12:07;-1,00;",
        "06-01-2025 12:08;-1,00;",  # held until 12:08:30
        "06-01-2025 12:09;;",  # entirely gap
    ]


def test_grid_is_aligned_like_series_buckets(tmp_path: Path) -> None:
    rows: list[db.Row] = [("a", T0 + i * 60, 100 + i) for i in range(60)]
    conn = make_db(tmp_path, rows, T0 + 7200)
    out = lines(build_csv(conn, [A], T0 + 400, T0 + 3600, 900, now=T0 + 7200, tz=AMS))
    assert [r.split(";")[0] for r in out[1:]] == [
        "06-01-2025 12:00",
        "06-01-2025 12:15",
        "06-01-2025 12:30",
        "06-01-2025 12:45",
    ]
    # 12:00–12:15 holds 100..114 for 60 s each → mean 107.
    assert out[1] == "06-01-2025 12:00;1,07"


def test_day_rows_on_dst_day_use_local_midnight_and_rollups(tmp_path: Path) -> None:
    start = int(datetime(2025, 3, 29, tzinfo=AMS).timestamp())
    end = int(datetime(2025, 4, 1, tzinfo=AMS).timestamp())
    rows: list[db.Row] = []
    t = start
    while t < end:
        # 2.00 before the DST switch (30-03 03:00 local), 4.00 after.
        rows.append(("a", t, 200 if t < start + 86400 + 2 * 3600 else 400))
        t += 300
    conn = make_db(tmp_path, rows, end + 3600)
    out = lines(build_csv(conn, [A], start, end, 86400, now=end + 3600, tz=AMS))
    # 30-03 is 23 h: 2 h at 2.00 (00:00–02:00 local) + 21 h at 4.00.
    dst_mean = (2 * 2 + 21 * 4) / 23
    assert out[1:] == [
        "29-03-2025 00:00;2,00",
        f"30-03-2025 00:00;{dst_mean:.2f}".replace(".", ","),
        "31-03-2025 00:00;4,00",
    ]


def test_hourly_rows_over_dst_switch_show_local_times(tmp_path: Path) -> None:
    start = int(datetime(2025, 3, 30, 1, tzinfo=AMS).timestamp())
    conn = make_db(tmp_path, [("a", start, 0)], start)
    out = lines(build_csv(conn, [A], start, start + 3 * 3600, 3600, now=start, tz=AMS))
    assert [r.split(";")[0] for r in out[1:]] == [
        "30-03-2025 01:00",
        "30-03-2025 03:00",  # 02:00 local does not exist
        "30-03-2025 04:00",
    ]
    assert out[2:] == ["30-03-2025 03:00;", "30-03-2025 04:00;"]  # after `now`: empty


def test_negative_zero_and_quoting(tmp_path: Path) -> None:
    info = SeriesInfo("a", 'Hal "A"; boven', "kW", 1, 450)
    conn = make_db(tmp_path, [("a", T0, -2)], T0)  # -0.02 → "0,0"
    out = lines(build_csv(conn, [info], T0, T0 + 60, 60, now=T0 + 60, tz=AMS))
    assert out == ['Tijd;"Hal ""A""; boven (kW)"', "06-01-2025 12:00;0,0"]


def test_row_cap_and_bucket_parsing(tmp_path: Path) -> None:
    conn = make_db(tmp_path, [], T0)
    with pytest.raises(TooManyRowsError):
        build_csv(conn, [A], T0, T0 + (MAX_ROWS + 10) * 60, 60, now=T0, tz=AMS)
    assert parse_bucket("raw") == 60
    assert parse_bucket("900") == 900
    assert parse_bucket(None) is None
    for bad in ("7", "abc", "-60"):
        with pytest.raises(ValueError):
            parse_bucket(bad)


def test_filename_uses_local_times() -> None:
    end = T0 + 86400
    assert filename("koeling", "Vloer 1", T0, end, AMS) == (
        "wijv_koeling_Vloer_1_20250106-1200_20250107-1200.csv"
    )
    assert filename("", "", T0, end, None) == "wijv_20250106-1100_20250107-1100.csv"
