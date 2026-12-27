"""Rollups (spec §3.4): the time-weighted aggregation and the background rollup job.

`aggregate` is the single place where held intervals (spec §3.3) are turned into
min/max/sum/seconds/count per time window. The rollup job, the series API (small and
edge buckets) and the CSV export all use it.

The synchronous `rollup_step` does a bounded amount of work per call (at most one day of
hours, a batch of dirty hours, a month of days), so commits of the writer, which share
the database thread, interleave with a long catch-up.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from zoneinfo import ZoneInfo

from wijv_frost import db
from wijv_frost.timeutil import Clock, local_midnight, next_local_midnight

_LOGGER = logging.getLogger(__name__)

HOUR = db.HOUR
DEFAULT_GAP_AFTER = 450
"""gap_after for keys that are not (or no longer) in meetpunten.json (spec §4.5)."""

DAY_WATERMARK_KEY = "rollup_day_watermark"
DAY_TZ_KEY = "rollup_day_tz"
ROLLUP_INTERVAL = 300.0
MAX_HOURS_PER_STEP = 24
MAX_DAYS_PER_STEP = 31
MAX_DIRTY_PER_STEP = 500

Sample = tuple[int, int | None]
"""(ts, stored value or None = end marker)."""
Agg = tuple[int, int, int, int, int]
"""(min, max, sum, seconds, count) as in the rollup tables."""
Window = tuple[int, int]
"""[start, end) in unix seconds."""


# ---------------------------------------------------------------------- pure math


def aggregate(
    samples: Sequence[Sample],
    windows: Sequence[Window],
    gap_after: int,
    until: int | None = None,
) -> list[Agg | None]:
    """Time-weighted aggregates of the held values per window.

    `samples` are sorted by ts and must include the last sample before the first window
    (its held interval may reach into it). `windows` are sorted and do not overlap.
    A value is held from its ts until the next sample's ts, at most `gap_after` seconds
    and never past `until` (now, for incomplete buckets). End markers hold nothing.
    `count` is the number of values whose ts lies in the window. Windows without any
    held time get None.
    """
    n = len(windows)
    mins: list[int | None] = [None] * n
    maxs: list[int | None] = [None] * n
    sums = [0] * n
    secs = [0] * n
    counts = [0] * n
    j = 0
    last = len(samples) - 1
    for i, (ts, value) in enumerate(samples):
        if value is None:
            continue
        end = ts + gap_after
        if i < last and samples[i + 1][0] < end:
            end = samples[i + 1][0]
        if until is not None and until < end:
            end = until
        while j < n and windows[j][1] <= ts:
            j += 1
        if j == n:
            break
        if windows[j][0] <= ts:
            counts[j] += 1
        k = j
        while k < n and windows[k][0] < end:
            ws, we = windows[k]
            overlap = min(end, we) - max(ts, ws)
            if overlap > 0:
                secs[k] += overlap
                sums[k] += value * overlap
                lo, hi = mins[k], maxs[k]
                if lo is None or value < lo:
                    mins[k] = value
                if hi is None or value > hi:
                    maxs[k] = value
            k += 1
    result: list[Agg | None] = []
    for k in range(n):
        lo, hi = mins[k], maxs[k]
        if secs[k] == 0 or lo is None or hi is None:
            result.append(None)
        else:
            result.append((lo, hi, sums[k], secs[k], counts[k]))
    return result


def combine(a: Agg | None, b: Agg | None) -> Agg | None:
    if a is None:
        return b
    if b is None:
        return a
    return (min(a[0], b[0]), max(a[1], b[1]), a[2] + b[2], a[3] + b[3], a[4] + b[4])


def floor_hour(ts: int) -> int:
    return ts - ts % HOUR


# ---------------------------------------------------------------------- sync DB helpers


def fetch_samples(conn: sqlite3.Connection, sensor_id: int, start: int, end: int) -> list[Sample]:
    """Samples in [start, end) preceded by the last sample before `start` (if any)."""
    prev = conn.execute(
        "SELECT ts, value FROM samples WHERE sensor_id = ? AND ts < ? ORDER BY ts DESC LIMIT 1",
        (sensor_id, start),
    ).fetchone()
    rows = conn.execute(
        "SELECT ts, value FROM samples WHERE sensor_id = ? AND ts >= ? AND ts < ? ORDER BY ts",
        (sensor_id, start, end),
    ).fetchall()
    out: list[Sample] = [(int(prev[0]), prev[1])] if prev is not None else []
    out.extend((int(ts), value) for ts, value in rows)
    return out


def read_meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT v FROM meta WHERE k = ?", (key,)).fetchone()
    return None if row is None else str(row[0])


def write_meta(conn: sqlite3.Connection, key: str, value: str | int | None) -> None:
    if value is None:
        conn.execute("DELETE FROM meta WHERE k = ?", (key,))
    else:
        conn.execute("INSERT OR REPLACE INTO meta (k, v) VALUES (?, ?)", (key, str(value)))


def read_int_meta(conn: sqlite3.Connection, key: str) -> int | None:
    v = read_meta(conn, key)
    return None if v is None else int(v)


def sensor_gaps(conn: sqlite3.Connection, gaps: Mapping[str, int]) -> dict[int, int]:
    """gap_after per sensor id (DEFAULT_GAP_AFTER for keys not in the config)."""
    return {
        int(sid): gaps.get(str(key), DEFAULT_GAP_AFTER)
        for sid, key in conn.execute("SELECT id, key FROM sensors").fetchall()
    }


def _first_sample_ts(conn: sqlite3.Connection, sensor_ids: Sequence[int]) -> int | None:
    first: int | None = None
    for sid in sensor_ids:
        row = conn.execute("SELECT MIN(ts) FROM samples WHERE sensor_id = ?", (sid,)).fetchone()
        if row[0] is not None and (first is None or row[0] < first):
            first = int(row[0])
    return first


def _write_hours(
    conn: sqlite3.Connection, sensor_id: int, gap_after: int, start: int, end: int
) -> None:
    """Recompute rollup_hour rows for [start, end) of one sensor (hour aligned)."""
    windows = [(h, h + HOUR) for h in range(start, end, HOUR)]
    aggs = aggregate(fetch_samples(conn, sensor_id, start, end), windows, gap_after)
    conn.execute(
        "DELETE FROM rollup_hour WHERE sensor_id = ? AND bucket >= ? AND bucket < ?",
        (sensor_id, start, end),
    )
    conn.executemany(
        "INSERT INTO rollup_hour (sensor_id, bucket, min, max, sum, seconds, count) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(sensor_id, w[0], *a) for w, a in zip(windows, aggs, strict=True) if a is not None],
    )


def _write_day(
    conn: sqlite3.Connection, sensor_id: int, gap_after: int, start: int, end: int
) -> None:
    """Recompute the rollup_day row of one sensor for the local day [start, end)."""
    conn.execute("DELETE FROM rollup_day WHERE sensor_id = ? AND bucket = ?", (sensor_id, start))
    if start % HOUR == 0 and end % HOUR == 0:
        row = conn.execute(
            "SELECT MIN(min), MAX(max), SUM(sum), SUM(seconds), SUM(count) FROM rollup_hour "
            "WHERE sensor_id = ? AND bucket >= ? AND bucket < ?",
            (sensor_id, start, end),
        ).fetchone()
        agg: Agg | None = None
        if row[0] is not None:
            agg = (int(row[0]), int(row[1]), int(row[2]), int(row[3]), int(row[4]))
    else:
        agg = aggregate(fetch_samples(conn, sensor_id, start, end), [(start, end)], gap_after)[0]
    if agg is not None:
        conn.execute(
            "INSERT INTO rollup_day (sensor_id, bucket, min, max, sum, seconds, count) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (sensor_id, start, *agg),
        )


@dataclass(frozen=True)
class StepResult:
    hour_watermark: int | None
    more: bool
    """True if there is more work right now (call again)."""


def rollup_step(
    conn: sqlite3.Connection,
    target: int,
    tz: ZoneInfo | None,
    gaps: Mapping[str, int],
    *,
    max_hours: int = MAX_HOURS_PER_STEP,
) -> StepResult:
    """One bounded piece of rollup work, in one transaction.

    Rolls up complete hours (and local days, once `tz` is known) that end at or before
    `target` (the time of the last commit: every sample before it is in the database).
    Dirty hours go first.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        result = _step(conn, target, tz, gaps, max_hours)
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    return result


def _step(
    conn: sqlite3.Connection,
    target: int,
    tz: ZoneInfo | None,
    gaps: Mapping[str, int],
    max_hours: int,
) -> StepResult:
    gap = sensor_gaps(conn, gaps)
    hour_wm = db.read_watermark(conn)
    day_wm = read_int_meta(conn, DAY_WATERMARK_KEY)

    # Time zone changed: day buckets are no longer at local midnight; start them over.
    if tz is not None and read_meta(conn, DAY_TZ_KEY) != tz.key:
        conn.execute("DELETE FROM rollup_day")
        write_meta(conn, DAY_TZ_KEY, tz.key)
        write_meta(conn, DAY_WATERMARK_KEY, None)
        day_wm = None

    # 1. Dirty hours (late data).
    dirty = conn.execute(
        "SELECT sensor_id, hour FROM rollup_dirty ORDER BY sensor_id, hour LIMIT ?",
        (MAX_DIRTY_PER_STEP,),
    ).fetchall()
    if dirty:
        days: set[tuple[int, int]] = set()
        for sid, hour in dirty:
            if hour_wm is not None and hour < hour_wm and sid in gap:
                _write_hours(conn, sid, gap[sid], hour, hour + HOUR)
                if tz is not None and day_wm is not None:
                    midnight = local_midnight(hour, tz)
                    if midnight < day_wm:
                        days.add((sid, midnight))
        for sid, midnight in sorted(days):
            assert tz is not None
            _write_day(conn, sid, gap[sid], midnight, next_local_midnight(midnight, tz))
        conn.executemany(
            "DELETE FROM rollup_dirty WHERE sensor_id = ? AND hour = ?",
            [(int(s), int(h)) for s, h in dirty],
        )
        return StepResult(hour_wm, True)

    # 2. New complete hours.
    goal = floor_hour(target)
    if hour_wm is None:
        first = _first_sample_ts(conn, list(gap))
        if first is None:
            return StepResult(None, False)
        hour_wm = floor_hour(first)
    more = False
    if hour_wm < goal:
        end = min(goal, hour_wm + max_hours * HOUR)
        for sid, g in gap.items():
            _write_hours(conn, sid, g, hour_wm, end)
        hour_wm = end
        more = end < goal
    db.write_meta_watermark(conn, hour_wm)

    # 3. New complete local days (once the time zone is known).
    if tz is not None:
        if day_wm is None:
            first = _first_sample_ts(conn, list(gap))
            day_wm = local_midnight(first if first is not None else hour_wm, tz)
        for _ in range(MAX_DAYS_PER_STEP):
            day_end = next_local_midnight(day_wm, tz)
            if day_end > hour_wm:
                break
            for sid, g in gap.items():
                _write_day(conn, sid, g, day_wm, day_end)
            day_wm = day_end
        else:
            more = more or next_local_midnight(day_wm, tz) <= hour_wm
        write_meta(conn, DAY_WATERMARK_KEY, day_wm)
    return StepResult(hour_wm, more)


# ---------------------------------------------------------------------- async job


def parse_tz(name: str | None) -> ZoneInfo | None:
    if not name:
        return None
    try:
        return ZoneInfo(name)
    except ValueError, KeyError, OSError:
        return None


class RollupJob:
    """Runs `rollup_step` every 5 minutes in the database thread until caught up."""

    def __init__(
        self,
        database: db.Database,
        writer_lock: asyncio.Lock,
        is_paused: Callable[[], bool],
        last_commit: Callable[[], int | None],
        time_zone: Callable[[], str | None],
        gaps: Callable[[], Mapping[str, int]],
        clock: Clock,
        *,
        interval: float = ROLLUP_INTERVAL,
    ) -> None:
        self._db = database
        self._lock = writer_lock
        self._is_paused = is_paused
        self._last_commit = last_commit
        self._time_zone = time_zone
        self._gaps = gaps
        self._clock = clock
        self.interval = interval
        self.hour_watermark: int | None = None

    @property
    def lag(self) -> int | None:
        """Seconds between now and the hour watermark (None before the first rollup)."""
        if self.hour_watermark is None:
            return None
        return max(0, self._clock() - self.hour_watermark)

    async def load(self) -> None:
        self.hour_watermark = await self._db.run(db.read_watermark)

    async def run(self) -> None:
        while True:
            try:
                await self.catch_up()
            except sqlite3.Error as err:
                _LOGGER.warning("Rollup failed, retrying in 5 minutes: %s", err)
            await asyncio.sleep(self.interval)

    async def catch_up(self) -> None:
        """Step until there is no more work (or writes are paused)."""
        while True:
            async with self._lock:
                target = self._last_commit()
                if self._is_paused() or target is None:
                    return
                step = partial(
                    rollup_step,
                    target=target,
                    tz=parse_tz(self._time_zone()),
                    gaps=dict(self._gaps()),
                )
                result = await self._db.run(step)
            self.hour_watermark = result.hour_watermark
            if not result.more:
                return
