"""Home Assistant history import (spec §3.8): fetch from HA, plan, check and import.

The planning itself is in `ha_history_plan`. This module talks to HA (states and
statistics in chunks, finding where each source's data starts), reads the stored
coverage, and runs "Controleren" (dry run) and "Importeren" as background jobs that
share the importer's one-job slot and status (§5.2).
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import sqlite3
import time
from collections import Counter
from collections.abc import Callable, Coroutine, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from typing import Any, Literal

from pydantic import ValidationError

from wijv_frost import db, messages
from wijv_frost.config_manager import (
    ConfigBrokenError,
    ConfigConflictError,
    ConfigInvalidError,
    ConfigManager,
)
from wijv_frost.config_models import EntityPeriod, Meetpunt, MeetpuntenFile, normalize_unit
from wijv_frost.ha_client import HAClient, HAError
from wijv_frost.ha_history_plan import (
    HA_SOURCES,
    STAT_PERIOD,
    EntityData,
    Interval,
    LevelMap,
    Period,
    ValueRules,
    Write,
    coverage_by_level,
    cut_periods,
    deletions,
    intersect,
    new_periods,
    period_of,
    plan_meetpunt,
    rewrite_times,
    state_points,
    statistic_points,
    targets,
    total,
)
from wijv_frost.importer import CONFIG_RETRIES, Importer
from wijv_frost.rollup import read_meta, write_meta
from wijv_frost.timeutil import Clock, format_iso, parse_iso
from wijv_frost.writer import Writer

_LOGGER = logging.getLogger(__name__)

CHECK_META = "ha_history_check"
DAY = 86400
STATES_CHUNK = DAY
STATS_CHUNK = 30 * DAY
BATCH_ROWS = 50_000

JsonDict = dict[str, Any]


class HaHistoryRequestError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


# --------------------------------------------------------------------------- request


@dataclass(frozen=True)
class Request:
    start: int | None
    end: int | None
    keys: tuple[str, ...] | None

    @classmethod
    def parse(cls, body: object) -> Request:
        def ts(value: object) -> int | None:
            if value is None:
                return None
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise ValueError
            return int(value)

        if not isinstance(body, dict):
            raise ValueError
        start, end = ts(body.get("from")), ts(body.get("to"))
        if start is not None and end is not None and start >= end:
            raise ValueError
        keys = body.get("keys")
        if keys is not None and (
            not isinstance(keys, list) or not all(isinstance(k, str) for k in keys)
        ):
            raise ValueError
        return cls(start, end, None if keys is None else tuple(sorted(set(keys))))

    def to_json(self) -> JsonDict:
        return {
            "from": self.start,
            "to": self.end,
            "keys": None if self.keys is None else list(self.keys),
        }


# --------------------------------------------------------------------------- HA access


def _seconds(value: object) -> int:
    """HA time as float/int seconds or ISO → unix seconds (floor)."""
    if isinstance(value, str):
        return parse_iso(value)
    if isinstance(value, int | float) and not isinstance(value, bool):
        return math.floor(value)
    raise HAError(f"unexpected time {value!r}")


def _millis(value: object) -> int:
    """HA statistics time as milliseconds or ISO → unix seconds (floor)."""
    if isinstance(value, str):
        return parse_iso(value)
    if isinstance(value, int | float) and not isinstance(value, bool):
        return math.floor(value / 1000)
    raise HAError(f"unexpected time {value!r}")


class HaFetcher:
    """Queries HA in chunks (spec §3.8 "Sources")."""

    def __init__(self, ha: HAClient) -> None:
        self._ha = ha

    async def statistic_units(self) -> dict[str, str | None]:
        result = await self._ha.call({"type": "recorder/list_statistic_ids"})
        out: dict[str, str | None] = {}
        for item in result if isinstance(result, list) else []:
            if isinstance(item, dict) and isinstance(item.get("statistic_id"), str):
                if item.get("has_mean") is False and not item.get("mean_type"):
                    continue
                unit = item.get("statistics_unit_of_measurement")
                out[item["statistic_id"]] = unit if isinstance(unit, str) else None
        return out

    async def _history(
        self, entity_id: str, start: int, end: int, *, start_state: bool
    ) -> list[JsonDict]:
        result = await self._ha.call(
            {
                "type": "history/history_during_period",
                "start_time": format_iso(start),
                "end_time": format_iso(end),
                "entity_ids": [entity_id],
                "include_start_time_state": start_state,
                "significant_changes_only": False,
                "minimal_response": True,
            }
        )
        rows = result.get(entity_id) if isinstance(result, dict) else None
        return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []

    async def oldest_state(self, entity_id: str, lo: int, hi: int) -> int | None:
        """The oldest time HA still has a state for (binary search on 1-second windows
        with the start-time state): the smallest t in [lo, hi] with a state at or before t."""
        if not await self._history(entity_id, hi, hi + 1, start_state=True):
            return None
        while lo < hi:
            mid = (lo + hi) // 2
            if await self._history(entity_id, mid, mid + 1, start_state=True):
                hi = mid
            else:
                lo = mid + 1
        return lo

    async def states(
        self, entity_id: str, start: int, end: int
    ) -> list[tuple[int, object, str | None]]:
        """(ts, state, unit of the chunk's first state) in [start, end); the first chunk
        includes the state at `start`."""
        out: list[tuple[int, object, str | None]] = []
        a = start
        while a < end:
            b = min(end, a + STATES_CHUNK)
            rows = await self._history(entity_id, a, b, start_state=a == start)
            unit: str | None = None
            if rows:
                attrs = rows[0].get("a")
                if isinstance(attrs, dict) and isinstance(attrs.get("unit_of_measurement"), str):
                    unit = attrs["unit_of_measurement"]
            for r in rows:
                ts = max(a, _seconds(r.get("lu", r.get("lc"))))
                if ts < b:
                    out.append((ts, r.get("s"), unit))
            a = b
        return out

    async def _statistics(
        self, entity_id: str, period: str, start: int, end: int
    ) -> list[tuple[int, float | None]]:
        result = await self._ha.call(
            {
                "type": "recorder/statistics_during_period",
                "start_time": format_iso(start),
                "end_time": format_iso(end),
                "statistic_ids": [entity_id],
                "period": period,
                "types": ["mean"],
            }
        )
        rows = result.get(entity_id) if isinstance(result, dict) else None
        out: list[tuple[int, float | None]] = []
        for r in rows if isinstance(rows, list) else []:
            if not isinstance(r, dict) or "start" not in r:
                continue
            mean = r.get("mean")
            value = (
                float(mean)
                if isinstance(mean, int | float) and not isinstance(mean, bool)
                else None
            )
            out.append((_millis(r["start"]), value))
        return out

    async def five_minute(
        self, entity_id: str, start: int, end: int
    ) -> list[tuple[int, float | None]]:
        """Walk back from `end` in 30-day chunks until a chunk is empty (or `start`)."""
        rows: list[tuple[int, float | None]] = []
        b = end
        while b > start:
            a = max(start, b - STATS_CHUNK)
            chunk = await self._statistics(entity_id, "5minute", a, b)
            if not chunk:
                break
            rows.extend(chunk)
            b = a
        return sorted(r for r in rows if start <= r[0] < end)

    async def hourly(self, entity_id: str, start: int, end: int) -> list[tuple[int, float | None]]:
        """The first month with data (one `month` query), then 30-day chunks forward."""
        months = await self._statistics(entity_id, "month", 0, end)
        if not months:
            return []
        a = max(start, months[0][0])
        rows: list[tuple[int, float | None]] = []
        while a < end:
            b = min(end, a + STATS_CHUNK)
            rows.extend(await self._statistics(entity_id, "hour", a, b))
            a = b
        return sorted(r for r in rows if start <= r[0] < end)


# --------------------------------------------------------------------------- database


def read_coverage(
    conn: sqlite3.Connection, key: str, lo: int, hi: int, gap_after: int, levels: LevelMap
) -> dict[int, list[Interval]]:
    """Coverage per level of the stored samples around [lo, hi) (streamed)."""
    sid = db.sensor_id(conn, key)
    if sid is None:
        return {}
    cur = conn.execute(
        "SELECT ts, value FROM samples WHERE sensor_id = ? AND ts >= ? AND ts < ? ORDER BY ts",
        (sid, lo - gap_after, hi),
    )
    return coverage_by_level(((int(t), v) for t, v in cur), gap_after, levels)


def count_in(conn: sqlite3.Connection, key: str, ranges: Iterable[Interval]) -> int:
    sid = db.sensor_id(conn, key)
    if sid is None:
        return 0
    return sum(
        int(
            conn.execute(
                "SELECT COUNT(*) FROM samples WHERE sensor_id = ? AND ts >= ? AND ts < ?",
                (sid, a, b),
            ).fetchone()[0]
        )
        for a, b in ranges
    )


def held_at(conn: sqlite3.Connection, key: str, ts: int, gap_after: int) -> int | None:
    """The stored value still held at `ts` (§3.3), if no sample is stored at `ts`."""
    sid = db.sensor_id(conn, key)
    if sid is None:
        return None
    if conn.execute("SELECT 1 FROM samples WHERE sensor_id = ? AND ts = ?", (sid, ts)).fetchone():
        return None
    row = conn.execute(
        "SELECT ts, value FROM samples WHERE sensor_id = ? AND ts < ? ORDER BY ts DESC LIMIT 1",
        (sid, ts),
    ).fetchone()
    if row is None or row[1] is None or ts >= int(row[0]) + gap_after:
        return None
    return int(row[1])


# --------------------------------------------------------------------------- config


def _entity_period(p: Period) -> EntityPeriod:
    return EntityPeriod.model_validate(
        {
            "entity_id": p.entity_id,
            "from": datetime.fromtimestamp(p.start, UTC),
            "to": None if p.end is None else datetime.fromtimestamp(p.end, UTC),
            "source": p.source,
        }
    )


def with_periods(config: MeetpuntenFile, key: str, new: Sequence[Period]) -> MeetpuntenFile:
    """The meetpunten file with the new periods added to `key` and the other non-live
    periods cut back (§3.8 "Entity periods")."""
    out = config.model_copy(deep=True)
    for m in out.meetpunten:
        if m.key == key:
            cut = cut_periods([period_of(p) for p in m.entities], new)
            m.entities = [_entity_period(p) for p in cut]
    return MeetpuntenFile.model_validate(out.model_dump(by_alias=True))


# --------------------------------------------------------------------------- job


@dataclass
class _Fetched:
    data: dict[str, list[EntityData]] = field(default_factory=dict)
    skipped: Counter[str] = field(default_factory=Counter)
    problems: list[JsonDict] = field(default_factory=list)
    any_data: bool = False


@dataclass
class _Plan:
    writes: list[Write]
    dels: list[Interval]
    again: dict[int, int]
    """Rewrite times → the lower-level value written again there."""
    periods: list[Period]


class HaHistory:
    """The "Historie uit Home Assistant" jobs (spec §3.8)."""

    def __init__(
        self,
        importer: Importer,
        database: db.Database,
        reader: db.ReadPool,
        writer: Writer,
        config: ConfigManager,
        clock: Clock,
        ha: Callable[[], HAClient | None],
        spawn: Callable[[Coroutine[Any, Any, None]], None],
    ) -> None:
        self._importer = importer
        self._db = database
        self._reader = reader
        self._writer = writer
        self._config = config
        self._clock = clock
        self._ha = ha
        self._spawn = spawn

    # ------------------------------------------------------------------ API

    async def last_check(self) -> JsonDict | None:
        raw = await self._db.run(lambda conn: read_meta(conn, CHECK_META))
        if raw is None:
            return None
        try:
            value = json.loads(raw)
        except ValueError:
            return None
        return value if isinstance(value, dict) else None

    def _client(self) -> HAClient:
        ha = self._ha()
        if ha is None or not ha.connected:
            raise HaHistoryRequestError(409, "ha_not_connected", messages.ERROR_HA_NOT_CONNECTED)
        return ha

    def _keys(self, request: Request) -> list[str]:
        meetpunten = self._config.meetpunten.meetpunten
        known = {m.key for m in meetpunten}
        if request.keys is None:
            return [m.key for m in meetpunten if m.entities]
        unknown = sorted(set(request.keys) - known)
        if unknown:
            raise HaHistoryRequestError(
                422,
                "unknown_meetpunt",
                messages.ERROR_UNKNOWN_SENSOR.format(keys=", ".join(unknown)),
            )
        return list(request.keys)

    async def start_check(self, request: Request) -> None:
        await self._config.check_changes()
        keys = self._keys(request)
        ha = self._client()
        self._importer.begin_ha("ha_check")
        await self._importer.save_progress_state()
        self._spawn(self._run(request, keys, ha, write=False))

    async def start_import(self, request: Request) -> None:
        last = await self.last_check()
        if last is None or last.get("request") != request.to_json():
            raise HaHistoryRequestError(409, "check_required", messages.ERROR_HA_CHECK_REQUIRED)
        await self._config.check_changes()
        keys = self._keys(request)
        ha = self._client()
        self._importer.begin_ha("ha_import")
        await self._importer.save_progress_state()
        self._spawn(self._run(request, keys, ha, write=True))

    # ------------------------------------------------------------------ run

    async def _run(self, request: Request, keys: list[str], ha: HAClient, *, write: bool) -> None:
        started = time.monotonic()
        progress = self._importer.progress
        progress.total = len(keys)
        now = self._clock()
        lo = request.start if request.start is not None else 0
        hi = request.end if request.end is not None else now
        per_key: dict[str, JsonDict] = {}
        state: Literal["done", "error"] = "done"
        message: str | None = None
        fetcher = HaFetcher(ha)
        try:
            units = await fetcher.statistic_units()
            for key in keys:
                progress.current = key
                m = next((x for x in self._config.meetpunten.meetpunten if x.key == key), None)
                if m is not None:
                    per_key[key], error = await self._meetpunt(m, (lo, hi), fetcher, units, write)
                    if error is not None:
                        state, message = (
                            "error",
                            messages.HA_HISTORY_CONFIG_FAILED.format(error=error),
                        )
                        break
                progress.done += 1
        except (HAError, TimeoutError) as err:
            _LOGGER.warning("HA history %s failed: %s", "import" if write else "check", err)
            state, message = "error", messages.HA_HISTORY_FAILED.format(error=str(err) or "timeout")
        except (sqlite3.Error, ValidationError) as err:
            _LOGGER.warning("HA history %s failed: %s", "import" if write else "check", err)
            state, message = "error", messages.HA_HISTORY_FAILED.format(error=err)
        progress.current = None
        result = _result(request, per_key, time.monotonic() - started, self._clock())
        if not write and state == "done":
            body = json.dumps(result, ensure_ascii=False)
            await self._db.run(lambda conn: write_meta(conn, CHECK_META, body))
        if write:
            _LOGGER.info(
                "HA history import: %d points into %d meetpunten in %.0f s",
                result["totals"]["points"],
                len(per_key),
                result["duration"],
            )
        await self._importer.finish_ha(state, message, result)

    async def _meetpunt(
        self,
        m: Meetpunt,
        request: Interval,
        fetcher: HaFetcher,
        units: dict[str, str | None],
        write: bool,
    ) -> tuple[JsonDict, str | None]:
        lo, hi = request
        gap = m.gap_after
        levels = LevelMap([period_of(p) for p in m.entities])
        coverage = await self._reader.run(
            lambda conn: read_coverage(conn, m.key, lo, hi, gap, levels)
        )
        present = {
            name: total(intersect(coverage.get(level, []), [request]))
            for name, level in (("full", 0), ("5min", 1), ("hour", 2))
        }
        body: JsonDict = {"name": m.name, "present": present, "writes": [], "problems": []}
        entities = list(dict.fromkeys(p.entity_id for p in m.entities))
        if not entities:
            body["problems"].append({"code": "no_entities"})
            body["skipped"] = {"out_of_range": 0, "no_mean": 0, "unit_mismatch": 0}
            return body, None
        pre = targets(request, levels, coverage)
        fetched = await self._fetch(m, entities, pre, fetcher, units)
        body["problems"].extend(fetched.problems)
        body["skipped"] = {
            k: fetched.skipped[k] for k in ("out_of_range", "no_mean", "unit_mismatch")
        }
        if not fetched.any_data and any(pre.values()):
            body["problems"].append({"code": "no_data"})
        plan = await self._plan(m, request, levels, coverage, fetched)
        for w in plan.writes:
            replaced_ranges = intersect(w.span, plan.dels)
            replaced = await self._reader.run(partial(count_in, key=m.key, ranges=replaced_ranges))
            body["writes"].append(
                {
                    "source": w.source,
                    "entity_id": w.entity_id,
                    "points": w.values,
                    "end_markers": w.end_markers,
                    "from": w.span[0][0],
                    "to": w.span[-1][1],
                    "replaced": replaced,
                }
            )
        if write and plan.writes:
            error = await self._save_periods(m.key, plan.periods)
            if error is not None:
                return body, error
            await self._write(m, plan)
        return body, None

    async def _fetch(
        self,
        m: Meetpunt,
        entities: list[str],
        pre: dict[str, list[Interval]],
        fetcher: HaFetcher,
        units: dict[str, str | None],
    ) -> _Fetched:
        out = _Fetched()
        rules = ValueRules(
            decimals=m.decimals,
            valid_min=None if m.valid_min is None else float(m.valid_min),
            valid_max=None if m.valid_max is None else float(m.valid_max),
            max_interval=m.max_interval,
        )
        unit = normalize_unit(m.unit)
        for source in HA_SOURCES:
            target = pre[source]
            if not target:
                continue
            a, b = target[0][0], target[-1][1]
            for entity in entities:
                data: EntityData | None
                if source == "ha_states":
                    data = await self._fetch_states(fetcher, entity, a, b, unit, rules, out)
                else:
                    if entity not in units:
                        continue
                    if normalize_unit(units[entity]) != unit:
                        out.skipped["unit_mismatch"] += 1
                        out.problems.append(
                            {
                                "code": "unit_mismatch",
                                "entity_id": entity,
                                "source": source,
                                "unit": units[entity],
                            }
                        )
                        continue
                    if source == "ha_5min":
                        rows = await fetcher.five_minute(entity, a, b)
                    else:
                        rows = await fetcher.hourly(entity, a, b)
                    conv = statistic_points(rows, STAT_PERIOD[source], rules)
                    out.skipped["out_of_range"] += conv.out_of_range
                    out.skipped["no_mean"] += conv.no_mean
                    data = EntityData(entity, source, conv.points)
                if data is not None and data.extent(m.gap_after) is not None:
                    out.any_data = True
                    out.data.setdefault(source, []).append(data)
        return out

    async def _fetch_states(
        self,
        fetcher: HaFetcher,
        entity: str,
        a: int,
        b: int,
        unit: str | None,
        rules: ValueRules,
        out: _Fetched,
    ) -> EntityData | None:
        """The entity's states as points; their span runs from the first state to `b`
        (the last state, also `unavailable`, holds until the end of the query)."""
        oldest = await fetcher.oldest_state(entity, a, b)
        if oldest is None:
            return None
        states = await fetcher.states(entity, max(a, oldest), b)
        kept: list[tuple[int, object]] = []
        mismatch: set[str | None] = set()
        for ts, state, state_unit in states:
            if normalize_unit(state_unit) != unit:
                out.skipped["unit_mismatch"] += 1
                mismatch.add(state_unit)
            else:
                kept.append((ts, state))
        for wrong in sorted(mismatch, key=lambda u: u or ""):
            out.problems.append(
                {"code": "unit_mismatch", "entity_id": entity, "source": "ha_states", "unit": wrong}
            )
        if not kept:
            return None
        conv = state_points(kept, b, rules)
        out.skipped["out_of_range"] += conv.out_of_range
        return EntityData(entity, "ha_states", conv.points, span=(kept[0][0], b))

    async def _plan(
        self,
        m: Meetpunt,
        request: Interval,
        levels: LevelMap,
        coverage: dict[int, list[Interval]],
        fetched: _Fetched,
    ) -> _Plan:
        gap = m.gap_after
        writes = plan_meetpunt(request, levels, coverage, fetched.data, gap)
        dels = deletions(writes, levels)
        again: dict[int, int] = {}
        for ts in rewrite_times(dels, writes):
            value = await self._reader.run(partial(held_at, key=m.key, ts=ts, gap_after=gap))
            if value is not None:
                again[ts] = value
        return _Plan(writes, dels, again, new_periods(writes))

    async def _save_periods(self, key: str, periods: list[Period]) -> str | None:
        last = ""
        for _ in range(CONFIG_RETRIES):
            await self._config.check_changes()
            try:
                new = with_periods(self._config.meetpunten, key, periods)
                await self._config.save(
                    "meetpunten",
                    new.model_dump(mode="json", by_alias=True),
                    self._config.hash("meetpunten"),
                )
            except ConfigConflictError as err:
                last = str(err)
                continue
            except (ConfigInvalidError, ConfigBrokenError, ValidationError) as err:
                return str(err)
            return None
        return last

    async def _locked[T](self, fn: Callable[[sqlite3.Connection], T]) -> T:
        """Run a write under the writer lock (waits while writes are paused)."""
        while True:
            async with self._writer.lock:
                if not self._writer.paused:
                    return await self._db.run(fn)
            await asyncio.sleep(1)

    async def _write(self, m: Meetpunt, plan: _Plan) -> None:
        key = m.key
        await self._locked(lambda conn: db.delete_ranges(conn, key, plan.dels))
        # several writes may share a second (a rewrite replaces an end marker): keep the last
        by_ts: dict[int, db.Row] = {}
        for w in plan.writes:
            for ts, v in w.points:
                by_ts[ts] = (key, ts, v)
        for ts, v in plan.again.items():
            by_ts[ts] = (key, ts, v)
        rows = [by_ts[ts] for ts in sorted(by_ts)]
        decimals = {key: m.decimals}
        for i in range(0, len(rows), BATCH_ROWS):
            batch = rows[i : i + BATCH_ROWS]
            await self._locked(partial(db.commit_samples, rows=batch, decimals=decimals))
        if rows:
            self._writer.stored_decimals.setdefault(key, m.decimals)
            self._writer.keys_with_data.add(key)


def _result(
    request: Request, per_key: dict[str, JsonDict], duration: float, finished: int
) -> JsonDict:
    totals: Counter[str] = Counter()
    for item in per_key.values():
        for w in item["writes"]:
            totals["points"] += w["points"]
            totals["end_markers"] += w["end_markers"]
            totals["replaced"] += w["replaced"]
        for k, v in item.get("skipped", {}).items():
            totals[k] += v
    return {
        "request": request.to_json(),
        "finished_at": finished,
        "duration": round(duration, 1),
        "totals": {
            k: totals[k]
            for k in (
                "points",
                "end_markers",
                "replaced",
                "out_of_range",
                "no_mean",
                "unit_mismatch",
            )
        },
        "meetpunten": per_key,
    }
