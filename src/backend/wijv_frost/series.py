"""`/api/series` (spec §5.3): resolution choice and points from rollups and samples.

Everything here is synchronous and takes a (read) connection. Values leave this module
as real numbers (stored integer / 10^decimals).
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, tzinfo
from typing import Any

from wijv_frost import db
from wijv_frost.rollup import (
    DAY_TZ_KEY,
    DAY_WATERMARK_KEY,
    HOUR,
    Agg,
    Window,
    aggregate,
    combine,
    fetch_samples,
    floor_hour,
    read_int_meta,
    read_meta,
)
from wijv_frost.timeutil import local_midnight, local_monday, next_local_midnight

BUDGET = 2000
LADDER = (60, 300, 900, 1800, 3600, 10800, 21600, 43200, 86400, 604800)
DAY = 86400
WEEK = 604800


@dataclass(frozen=True)
class SeriesInfo:
    """What the API needs of a meetpunt from meetpunten.json."""

    key: str
    name: str
    unit: str | None
    decimals: int
    gap_after: int


@dataclass(frozen=True)
class _Stored:
    sensor_id: int
    decimals: int


@dataclass(frozen=True)
class _State:
    hour_wm: int | None
    day_wm: int | None
    """Only set when the stored day buckets match the requested time zone."""


def choose_bucket(start: int, end: int, budget: int = BUDGET) -> int:
    """Smallest ladder bucket with range / bucket ≤ budget (the largest if none fits)."""
    span = end - start
    for bucket in LADDER:
        if span / bucket <= budget:
            return bucket
    return LADDER[-1]


def bucket_windows(start: int, end: int, bucket: int, tz: tzinfo) -> list[Window]:
    """Aligned buckets covering [start, end): UTC multiples, local midnights for ≥ 1 day."""
    windows: list[Window] = []
    if bucket < DAY:
        t = start - start % bucket
        while t < end:
            windows.append((t, t + bucket))
            t += bucket
        return windows
    t = local_monday(start, tz) if bucket == WEEK else local_midnight(start, tz)
    days = 7 if bucket == WEEK else 1
    while t < end:
        nxt = t
        for _ in range(days):
            nxt = next_local_midnight(nxt, tz)
        windows.append((t, nxt))
        t = nxt
    return windows


def _stored(conn: sqlite3.Connection, key: str) -> _Stored | None:
    row = conn.execute("SELECT id, decimals FROM sensors WHERE key = ?", (key,)).fetchone()
    if row is None:
        return None
    return _Stored(int(row[0]), -1 if row[1] is None else int(row[1]))


def _count_upto(conn: sqlite3.Connection, sensor_id: int, start: int, end: int, cap: int) -> int:
    """Samples in [start, end), counted up to `cap` (exact when below it)."""
    row = conn.execute(
        "SELECT COUNT(*) FROM (SELECT 1 FROM samples WHERE sensor_id = ? AND ts >= ? AND ts < ? "
        "LIMIT ?)",
        (sensor_id, start, end, cap),
    ).fetchone()
    return int(row[0])


def query_series(
    conn: sqlite3.Connection,
    infos: Sequence[SeriesInfo],
    start: int,
    end: int,
    *,
    now: int,
    tz: tzinfo | None,
    budget: int = BUDGET,
) -> dict[str, Any]:
    """The `/api/series` response body for [start, end)."""
    zone = tz if tz is not None else UTC
    conn.execute("BEGIN")  # one snapshot for all reads
    try:
        stored = {i.key: _stored(conn, i.key) for i in infos}
        raw = all(
            s is None or _count_upto(conn, s.sensor_id, start, end, budget + 1) <= budget
            for s in stored.values()
        )
        state = _read_state(conn, tz)
        bucket = None if raw else choose_bucket(start, end, budget)
        windows = [] if bucket is None else bucket_windows(start, end, bucket, zone)
        series = []
        for info in infos:
            s = stored[info.key]
            if s is None:
                points: list[list[Any]] = []
            elif bucket is None:
                points = _raw_points(conn, s, info, start, end, now)
            else:
                aggs = _bucket_aggs(conn, s.sensor_id, info.gap_after, windows, state, now, zone)
                points = _bucket_points(windows, aggs, _scale(s, info))
            series.append(
                {
                    "key": info.key,
                    "name": info.name,
                    "unit": info.unit,
                    "decimals": info.decimals,
                    "points": points,
                }
            )
    finally:
        conn.execute("COMMIT")
    return {
        "resolution": "raw" if bucket is None else "bucket",
        "bucket": bucket,
        "series": series,
    }


def _scale(s: _Stored, info: SeriesInfo) -> int:
    decimals = s.decimals if s.decimals >= 0 else info.decimals
    return int(10**decimals)


def _read_state(conn: sqlite3.Connection, tz: tzinfo | None) -> _State:
    hour_wm = db.read_watermark(conn)
    day_tz = read_meta(conn, DAY_TZ_KEY)
    day_wm = read_int_meta(conn, DAY_WATERMARK_KEY)
    if tz is None or day_tz != getattr(tz, "key", None):
        day_wm = None
    return _State(hour_wm, day_wm)


def _raw_points(
    conn: sqlite3.Connection, s: _Stored, info: SeriesInfo, start: int, end: int, now: int
) -> list[list[Any]]:
    """`[ts, value]`; null at an end marker and where a held value runs out (spec §3.3).

    The sample before `start` is included when its value is still held at `start`, so
    the line starts at the left edge.
    """
    samples = fetch_samples(conn, s.sensor_id, start, end)
    scale = _scale(s, info)
    gap = info.gap_after
    points: list[list[Any]] = []
    for i, (ts, value) in enumerate(samples):
        nxt = samples[i + 1][0] if i + 1 < len(samples) else None
        if ts < start and (value is None or ts + gap <= start):
            continue
        if value is None:
            points.append([ts, None])
            continue
        points.append([ts, value / scale])
        runs_out = ts + gap
        if (nxt is None and runs_out <= now and runs_out < end) or (
            nxt is not None and runs_out < nxt
        ):
            points.append([runs_out, None])
    return points


def _bucket_points(
    windows: Sequence[Window], aggs: Sequence[Agg | None], scale: int
) -> list[list[Any]]:
    points: list[list[Any]] = []
    for (ws, _), agg in zip(windows, aggs, strict=True):
        if agg is None or agg[3] == 0:
            points.append([ws, None, None, None])
        else:
            lo, hi, total, seconds, _ = agg
            points.append([ws, round(total / seconds / scale, 6), lo / scale, hi / scale])
    return points


def _dirty_hours(conn: sqlite3.Connection, sensor_id: int, start: int, end: int) -> set[int]:
    rows = conn.execute(
        "SELECT hour FROM rollup_dirty WHERE sensor_id = ? AND hour >= ? AND hour < ?",
        (sensor_id, start, end),
    ).fetchall()
    return {int(r[0]) for r in rows}


def _bucket_aggs(
    conn: sqlite3.Connection,
    sensor_id: int,
    gap_after: int,
    windows: Sequence[Window],
    state: _State,
    now: int,
    tz: tzinfo,
) -> list[Agg | None]:
    """Aggregate per window from the cheapest complete source.

    Each window is split into pieces: whole local days from rollup_day (if rolled up and
    not dirty), whole UTC hours from rollup_hour (likewise), the rest from samples.
    """
    if not windows:
        return []
    lo, hi = windows[0][0], windows[-1][1]
    dirty = _dirty_hours(conn, sensor_id, floor_hour(lo), hi + HOUR)
    hour_wm = state.hour_wm if state.hour_wm is not None else lo
    day_wm = state.day_wm

    day_pieces: list[tuple[int, int]] = []  # (window index, day start)
    hour_pieces: list[tuple[int, int]] = []  # (window index, hour start)
    sample_pieces: list[tuple[int, Window]] = []  # (window index, fragment)

    def hours_ok(a: int, b: int) -> bool:
        if b > hour_wm:
            return False
        return not dirty or not any(h in dirty for h in range(a, b, HOUR))

    def split_hours(idx: int, a: int, b: int) -> None:
        t = a
        while t < b:
            h_end = floor_hour(t) + HOUR
            if t % HOUR == 0 and h_end <= b and hours_ok(t, h_end):
                hour_pieces.append((idx, t))
            else:
                sample_pieces.append((idx, (t, min(h_end, b))))
            t = min(h_end, b)

    for idx, (ws, we) in enumerate(windows):
        if we - ws >= DAY and day_wm is not None:
            t = ws
            while t < we:
                d_end = next_local_midnight(t, tz)
                if d_end <= day_wm and hours_ok(t - t % HOUR, d_end):
                    day_pieces.append((idx, t))
                else:
                    split_hours(idx, t, d_end)
                t = d_end
        elif we - ws >= HOUR:
            split_hours(idx, ws, we)
        else:
            sample_pieces.append((idx, (ws, we)))

    result: list[Agg | None] = [None] * len(windows)
    if day_pieces:
        rows = _rollup_rows(conn, "rollup_day", sensor_id, day_pieces[0][1], day_pieces[-1][1] + 1)
        for idx, t in day_pieces:
            result[idx] = combine(result[idx], rows.get(t))
    if hour_pieces:
        rows = _rollup_rows(
            conn, "rollup_hour", sensor_id, hour_pieces[0][1], hour_pieces[-1][1] + 1
        )
        for idx, t in hour_pieces:
            result[idx] = combine(result[idx], rows.get(t))
    for run in _contiguous(sample_pieces):
        a, b = run[0][1][0], run[-1][1][1]
        aggs = aggregate(
            fetch_samples(conn, sensor_id, a, b), [w for _, w in run], gap_after, until=now
        )
        for (idx, _), agg in zip(run, aggs, strict=True):
            result[idx] = combine(result[idx], agg)
    return result


def _contiguous(
    pieces: Sequence[tuple[int, Window]],
) -> list[list[tuple[int, Window]]]:
    """Group sample fragments into runs without holes (one query per run)."""
    runs: list[list[tuple[int, Window]]] = []
    for piece in pieces:
        if runs and runs[-1][-1][1][1] == piece[1][0]:
            runs[-1].append(piece)
        else:
            runs.append([piece])
    return runs


def _rollup_rows(
    conn: sqlite3.Connection, table: str, sensor_id: int, start: int, end: int
) -> dict[int, Agg]:
    rows = conn.execute(
        f"SELECT bucket, min, max, sum, seconds, count FROM {table} "
        "WHERE sensor_id = ? AND bucket >= ? AND bucket < ?",
        (sensor_id, start, end),
    ).fetchall()
    return {int(r[0]): (int(r[1]), int(r[2]), int(r[3]), int(r[4]), int(r[5])) for r in rows}
