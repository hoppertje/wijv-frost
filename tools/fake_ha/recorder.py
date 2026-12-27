"""Recorder history and statistics for the fake HA (spec §8.2).

Keeps every state set on the fake HA (as HA's recorder does) and answers
`history/history_during_period`, `recorder/statistics_during_period` and
`recorder/list_statistic_ids` in HA's formats:

- History: `{entity_id: [{"s": state, "a": attributes, "lu": float seconds}, …]}`
  (compressed format). The state at `start_time` comes first, with `lu` set to the start
  time. With `minimal_response` only the first entry has `a`; with `no_attributes` none.
- Statistics: `{statistic_id: [{"start": ms, "end": ms, "mean": …, "min": …, "max": …}]}`
  for entities with a `state_class`; `5minute` and `hour` rows are time-weighted means
  of the numeric states, computed on demand for complete periods only; `day`, `week`
  and `month` are reduced from the hourly rows in HA's time zone (mean of the means).

Retention is simulated per source: states and 5-minute statistics older than their
retention are not returned (HA's `purge_keep_days`); hourly statistics are kept.
"""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

JsonDict = dict[str, Any]

DAY = 86400
PERIODS = {"5minute": 300, "hour": 3600}
CALENDAR_PERIODS = ("day", "week", "month")


@dataclass
class Retention:
    """Seconds of data kept per source; None = forever."""

    states: int | None = 10 * DAY
    five_minute: int | None = 10 * DAY
    hour: int | None = None


@dataclass
class _Entity:
    ts: list[float] = field(default_factory=list)
    states: list[str] = field(default_factory=list)
    attributes: list[JsonDict] = field(default_factory=list)

    def add(self, ts: float, state: str, attributes: JsonDict) -> None:
        if self.ts and ts < self.ts[-1]:
            i = bisect.bisect_right(self.ts, ts)
            self.ts.insert(i, ts)
            self.states.insert(i, state)
            self.attributes.insert(i, attributes)
        else:
            self.ts.append(ts)
            self.states.append(state)
            self.attributes.append(attributes)

    @property
    def latest_attributes(self) -> JsonDict:
        return self.attributes[-1] if self.attributes else {}


def _number(state: str) -> float | None:
    try:
        x = float(state)
    except ValueError:
        return None
    return x if math.isfinite(x) else None


def parse_time(value: object) -> float:
    if not isinstance(value, str):
        raise ValueError("time must be an ISO string")
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("time needs a time zone")
    return dt.timestamp()


class Recorder:
    def __init__(self, retention: Retention | None = None) -> None:
        self.retention = retention or Retention()
        self._entities: dict[str, _Entity] = {}

    # ------------------------------------------------------------------ recording

    def record(self, entity_id: str, ts: float, state: str, attributes: JsonDict) -> None:
        self._entities.setdefault(entity_id, _Entity()).add(ts, state, dict(attributes))

    def _cutoff(self, keep: int | None, now: float) -> float:
        return -math.inf if keep is None else now - keep

    # ------------------------------------------------------------------ history

    def history(
        self,
        entity_ids: list[str],
        start: float,
        end: float,
        now: float,
        *,
        include_start_time_state: bool = True,
        minimal_response: bool = False,
        no_attributes: bool = False,
    ) -> JsonDict:
        cutoff = self._cutoff(self.retention.states, now)
        out: JsonDict = {}
        for entity_id in entity_ids:
            e = self._entities.get(entity_id)
            if e is None:
                continue
            first = bisect.bisect_left(e.ts, cutoff)
            lo = bisect.bisect_left(e.ts, start)
            hi = bisect.bisect_right(e.ts, end)
            rows: list[JsonDict] = []
            if include_start_time_state and lo > first and (lo == len(e.ts) or e.ts[lo] > start):
                rows.append(self._row(e, lo - 1, start))
            for i in range(max(lo, first), hi):
                rows.append(self._row(e, i, e.ts[i]))
            if not rows:
                continue
            for i, row in enumerate(rows):
                if no_attributes or (minimal_response and i > 0):
                    row.pop("a")
            out[entity_id] = rows
        return out

    @staticmethod
    def _row(e: _Entity, i: int, ts: float) -> JsonDict:
        return {"s": e.states[i], "a": dict(e.attributes[i]), "lu": ts}

    # ------------------------------------------------------------------ statistics

    def has_statistics(self, entity_id: str) -> bool:
        e = self._entities.get(entity_id)
        return e is not None and "state_class" in e.latest_attributes

    def list_statistic_ids(self, statistic_type: str | None) -> list[JsonDict]:
        if statistic_type not in (None, "mean"):
            return []
        out: list[JsonDict] = []
        for entity_id in sorted(self._entities):
            if not self.has_statistics(entity_id):
                continue
            attrs = self._entities[entity_id].latest_attributes
            unit = attrs.get("unit_of_measurement")
            out.append(
                {
                    "statistic_id": entity_id,
                    "display_unit_of_measurement": unit,
                    "has_mean": True,
                    "mean_type": 1,
                    "has_sum": False,
                    "name": None,
                    "source": "recorder",
                    "statistics_unit_of_measurement": unit,
                    "unit_class": None,
                }
            )
        return out

    def statistics(
        self,
        statistic_ids: list[str],
        start: float,
        end: float,
        now: float,
        period: str,
        types: set[str] | None,
        tz: ZoneInfo,
    ) -> JsonDict:
        wanted = types if types is not None else {"mean", "min", "max"}
        out: JsonDict = {}
        for sid in statistic_ids:
            if not self.has_statistics(sid):
                continue
            if period in PERIODS:
                keep = self.retention.five_minute if period == "5minute" else self.retention.hour
                lo = max(start, self._cutoff(keep, now))
                rows = self._periodic(sid, lo, end, now, PERIODS[period])
            else:
                rows = self._calendar(sid, start, end, now, period, tz)
            if rows:
                out[sid] = [
                    {"start": int(s * 1000), "end": int(e * 1000)}
                    | {k: v for k, v in (("mean", m), ("min", lo_), ("max", hi_)) if k in wanted}
                    for s, e, m, lo_, hi_ in rows
                ]
        return out

    def _periodic(
        self, sid: str, start: float, end: float, now: float, size: int
    ) -> list[tuple[float, float, float, float, float]]:
        e = self._entities[sid]
        if not e.ts:
            return []
        s = max(math.ceil(start / size) * size, math.floor(e.ts[0] / size) * size)
        rows: list[tuple[float, float, float, float, float]] = []
        while s < end and s + size <= now:
            row = self._mean(e, s, s + size)
            if row is not None:
                rows.append((s, s + size, *row))
            s += size
        return rows

    @staticmethod
    def _mean(e: _Entity, a: float, b: float) -> tuple[float, float, float] | None:
        """Time-weighted mean, min and max of the numeric states held in [a, b)."""
        i = max(bisect.bisect_right(e.ts, a) - 1, 0)
        total = weight = 0.0
        lo, hi = math.inf, -math.inf
        while i < len(e.ts) and e.ts[i] < b:
            x = _number(e.states[i])
            seg_a = max(a, e.ts[i])
            seg_b = min(b, e.ts[i + 1] if i + 1 < len(e.ts) else b)
            if x is not None and seg_b > seg_a:
                total += x * (seg_b - seg_a)
                weight += seg_b - seg_a
                lo, hi = min(lo, x), max(hi, x)
            i += 1
        if weight == 0:
            return None
        return (total / weight, lo, hi)

    def _calendar(
        self, sid: str, start: float, end: float, now: float, period: str, tz: ZoneInfo
    ) -> list[tuple[float, float, float, float, float]]:
        lo = max(start, self._cutoff(self.retention.hour, now))
        hours = self._periodic(sid, lo, end, now, 3600)
        groups: dict[float, list[tuple[float, float, float, float, float]]] = {}
        for row in hours:
            groups.setdefault(_bucket(row[0], period, tz), []).append(row)
        out: list[tuple[float, float, float, float, float]] = []
        for b, rows in sorted(groups.items()):
            mean = sum(r[2] for r in rows) / len(rows)
            out.append(
                (
                    b,
                    _next_bucket(b, period, tz),
                    mean,
                    min(r[3] for r in rows),
                    max(r[4] for r in rows),
                )
            )
        return out


def _bucket(ts: float, period: str, tz: ZoneInfo) -> float:
    d = datetime.fromtimestamp(ts, tz)
    day = d.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "week":
        day -= timedelta(days=day.weekday())
    elif period == "month":
        day = day.replace(day=1)
    return datetime(day.year, day.month, day.day, tzinfo=tz).timestamp()


def _next_bucket(b: float, period: str, tz: ZoneInfo) -> float:
    d = datetime.fromtimestamp(b, tz)
    if period == "day":
        n = d.date() + timedelta(days=1)
    elif period == "week":
        n = d.date() + timedelta(days=7)
    else:
        n = (d.replace(day=28) + timedelta(days=4)).replace(day=1).date()
    return datetime(n.year, n.month, n.day, tzinfo=tz).timestamp()
