"""Planning logic of the Home Assistant history import (spec §3.8), without I/O.

Times are unix seconds; intervals are half-open `[start, end)`; values are the stored
integers (value * 10^decimals) or None for an end marker.

Detail levels: 0 = full (`live`, `import`, `ha_states`), 1 = 5 minutes (`ha_5min`),
2 = hour (`ha_hour`). A lower number is a better level.
"""

from __future__ import annotations

import bisect
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from .config_models import EntityPeriod
from .import_mapping import ownership

Interval = tuple[int, int]
Point = tuple[int, int | None]

HA_SOURCES: tuple[str, ...] = ("ha_states", "ha_5min", "ha_hour")
LEVEL: dict[str, int] = {"live": 0, "import": 0, "ha_states": 0, "ha_5min": 1, "ha_hour": 2}
FULL = 0
STAT_PERIOD: dict[str, int] = {"ha_5min": 300, "ha_hour": 3600}
FOREVER = 2**62


# --------------------------------------------------------------------------- intervals


def normalize(intervals: Iterable[Interval]) -> list[Interval]:
    """Sorted, merged (also when adjacent), without empty intervals."""
    out: list[Interval] = []
    for a, b in sorted(i for i in intervals if i[1] > i[0]):
        if out and a <= out[-1][1]:
            if b > out[-1][1]:
                out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out


def union(*lists: Iterable[Interval]) -> list[Interval]:
    return normalize(i for lst in lists for i in lst)


def subtract(base: Iterable[Interval], remove: Iterable[Interval]) -> list[Interval]:
    rem = normalize(remove)
    out: list[Interval] = []
    for a, b in normalize(base):
        start = a
        for c, d in rem:
            if d <= start:
                continue
            if c >= b:
                break
            if c > start:
                out.append((start, c))
            start = max(start, d)
            if start >= b:
                break
        if start < b:
            out.append((start, b))
    return out


def intersect(x: Iterable[Interval], y: Iterable[Interval]) -> list[Interval]:
    xs, ys = normalize(x), normalize(y)
    out: list[Interval] = []
    i = j = 0
    while i < len(xs) and j < len(ys):
        a = max(xs[i][0], ys[j][0])
        b = min(xs[i][1], ys[j][1])
        if a < b:
            out.append((a, b))
        if xs[i][1] < ys[j][1]:
            i += 1
        else:
            j += 1
    return out


def total(intervals: Iterable[Interval]) -> int:
    return sum(b - a for a, b in intervals)


# --------------------------------------------------------------------------- levels


@dataclass(frozen=True)
class Period:
    """An entity period in unix seconds (`to` None = open)."""

    entity_id: str
    start: int
    end: int | None
    source: str

    @property
    def stop(self) -> int:
        return FOREVER if self.end is None else self.end

    @property
    def level(self) -> int:
        return LEVEL[self.source]


def period_of(p: EntityPeriod) -> Period:
    return Period(
        p.entity_id,
        int(p.from_.timestamp()),
        None if p.to is None else int(p.to.timestamp()),
        p.source,
    )


class LevelMap:
    """The detail level at a time, from a meetpunt's entity periods. A time in no
    period counts as full."""

    def __init__(self, periods: Iterable[Period]) -> None:
        self._periods = sorted(periods, key=lambda p: p.start)
        self._starts = [p.start for p in self._periods]

    def level_at(self, ts: int) -> int:
        i = bisect.bisect_right(self._starts, ts) - 1
        if i >= 0 and ts < self._periods[i].stop:
            return self._periods[i].level
        return FULL

    def worse_than(self, level: int) -> list[Interval]:
        """The time of the periods with a lower detail level than `level`."""
        return normalize((p.start, p.stop) for p in self._periods if p.level > level)

    def ha_at_or_better(self, level: int) -> list[Interval]:
        """The time of `ha_*` periods with the same or a better detail level."""
        return normalize(
            (p.start, p.stop)
            for p in self._periods
            if p.source.startswith("ha_") and p.level <= level
        )

    def live(self) -> list[Interval]:
        return normalize((p.start, p.stop) for p in self._periods if p.source == "live")


def held_intervals(points: Iterable[Point], gap_after: int) -> list[tuple[int, int, int]]:
    """Held values (§3.3) of sorted points: (start, end, ts of the sample)."""
    out: list[tuple[int, int, int]] = []
    prev: Point | None = None
    for ts, value in points:
        if prev is not None and prev[1] is not None:
            end = min(ts, prev[0] + gap_after)
            if end > prev[0]:
                out.append((prev[0], end, prev[0]))
        prev = (ts, value)
    if prev is not None and prev[1] is not None:
        out.append((prev[0], prev[0] + gap_after, prev[0]))
    return out


def coverage_by_level(
    samples: Iterable[Point], gap_after: int, levels: LevelMap
) -> dict[int, list[Interval]]:
    """Time covered by held values of the stored samples, per detail level (streaming:
    `samples` may be a database cursor in ts order)."""
    out: dict[int, list[Interval]] = {}
    for start, end, ts in held_intervals(samples, gap_after):
        lst = out.setdefault(levels.level_at(ts), [])
        if lst and start <= lst[-1][1]:
            lst[-1] = (lst[-1][0], max(lst[-1][1], end))
        else:
            lst.append((start, end))
    return out


def covered(points: Sequence[Point], gap_after: int) -> list[Interval]:
    return normalize((a, b) for a, b, _ in held_intervals(points, gap_after))


def coverage_at_or_better(coverage: Mapping[int, list[Interval]], level: int) -> list[Interval]:
    return union(*(iv for lvl, iv in coverage.items() if lvl <= level))


# --------------------------------------------------------------------------- points


@dataclass(frozen=True)
class ValueRules:
    decimals: int
    valid_min: float | None
    valid_max: float | None
    max_interval: int

    def scaled(self, x: float) -> int | None:
        """The stored integer, or None when the value is out of the valid range."""
        if (self.valid_min is not None and x < self.valid_min) or (
            self.valid_max is not None and x > self.valid_max
        ):
            return None
        scale: int = 10**self.decimals
        return round(x * scale)


@dataclass
class Converted:
    points: list[Point] = field(default_factory=list)
    out_of_range: int = 0
    no_mean: int = 0


def _number(state: object) -> float | None:
    if isinstance(state, bool):
        return None
    if isinstance(state, int | float):
        x = float(state)
    elif isinstance(state, str):
        try:
            x = float(state)
        except ValueError:
            return None
    else:
        return None
    return x if math.isfinite(x) else None


def state_points(states: Iterable[tuple[int, object]], end: int, rules: ValueRules) -> Converted:
    """HA states → samples (§3.8): a numeric state in range is a sample, a non-numeric
    state an end marker, an out-of-range state is skipped. A held value is repeated
    every `max_interval` until the next state, or until `end`."""
    by_ts: dict[int, object] = {}
    for ts, state in states:
        by_ts[ts] = state  # several in one second: keep the last
    out = Converted()
    held: int | None = None
    last = 0

    def beat(until: int) -> None:
        nonlocal last
        if held is None:
            return
        t = last + rules.max_interval
        while t < until:
            out.points.append((t, held))
            last = t
            t += rules.max_interval

    for ts in sorted(by_ts):
        beat(ts)
        x = _number(by_ts[ts])
        if x is None:
            if held is not None:
                out.points.append((ts, None))
            held = None
            continue
        value = rules.scaled(x)
        if value is None:
            out.out_of_range += 1
            continue
        if value != held:
            out.points.append((ts, value))
            held = value
            last = ts
    beat(end)
    return out


def statistic_points(
    rows: Iterable[tuple[int, float | None]], period: int, rules: ValueRules
) -> Converted:
    """Statistics rows (start, mean) → held means (§3.8): the mean at the start and every
    `max_interval` within the period; an end marker at the period end when the next
    period has no (usable) row."""
    out = Converted()
    valid: dict[int, int] = {}
    for start, mean in rows:
        x = _number(mean) if mean is not None else None
        if x is None:
            out.no_mean += 1
            continue
        value = rules.scaled(x)
        if value is None:
            out.out_of_range += 1
            continue
        valid[start] = value
    for start in sorted(valid):
        end = start + period
        t = start
        while t < end:
            out.points.append((t, valid[start]))
            t += rules.max_interval
        if end not in valid:
            out.points.append((end, None))
    return out


def clip(points: Sequence[Point], target: Iterable[Interval], gap_after: int) -> list[Point]:
    """The points inside the target time. A value held into a target interval starts
    again at its start; end markers that end nothing written are dropped."""
    ts_list = [p[0] for p in points]
    out: list[Point] = []
    for a, b in normalize(target):
        lo = bisect.bisect_left(ts_list, a)
        hi = bisect.bisect_left(ts_list, b)
        piece: list[Point] = []
        if lo > 0 and (lo == len(points) or points[lo][0] > a):
            ts, value = points[lo - 1]
            if value is not None and a < ts + gap_after:
                piece.append((a, value))
        for p in points[lo:hi]:
            if p[1] is None and (not piece or piece[-1][1] is None):
                continue
            piece.append(p)
        out.extend(piece)
    return out


# --------------------------------------------------------------------------- plan


@dataclass
class EntityData:
    """One entity's data from HA for one source, converted to points (sorted).

    `span` is the time this data decides, gaps included (§3.8 "Span"); None: from the
    first point to the end of its held values or its last end marker + 1 s."""

    entity_id: str
    source: str
    points: list[Point]
    span: Interval | None = None

    def extent(self, gap_after: int) -> Interval | None:
        if self.span is not None:
            return self.span if self.span[1] > self.span[0] else None
        if not self.points:
            return None
        cov = covered(self.points, gap_after)
        end = max(cov[-1][1] if cov else 0, self.points[-1][0] + 1)
        return (self.points[0][0], end)


@dataclass
class Write:
    """What one entity contributes at one level: its points and the span they decide
    (within the target time)."""

    entity_id: str
    source: str
    points: list[Point]
    span: list[Interval]

    @property
    def values(self) -> int:
        return sum(1 for _, v in self.points if v is not None)

    @property
    def end_markers(self) -> int:
        return sum(1 for _, v in self.points if v is None)


def targets(
    request: Interval, levels: LevelMap, coverage: Mapping[int, list[Interval]]
) -> dict[str, list[Interval]]:
    """Target time per source before planning: the request minus live periods, minus
    time held at the same or a better level, minus `ha_*` periods of the same or a
    better level."""
    base = subtract([request], levels.live())
    return {
        s: subtract(
            base,
            union(coverage_at_or_better(coverage, LEVEL[s]), levels.ha_at_or_better(LEVEL[s])),
        )
        for s in HA_SOURCES
    }


def plan_level(data: Sequence[EntityData], target: list[Interval], gap_after: int) -> list[Write]:
    """Fill the target time with one level's data; where entities overlap, the entity
    whose data starts later wins (§3.7 overlap rule)."""
    extents = {
        e.entity_id: (x[0], x[1] - 1) for e in data if (x := e.extent(gap_after)) is not None
    }
    owned = ownership(extents)
    out: list[Write] = []
    for e in data:
        if e.entity_id not in owned:
            continue
        span = intersect(target, owned[e.entity_id])
        if span:
            out.append(Write(e.entity_id, e.source, clip(e.points, span, gap_after), span))
    return out


def plan_meetpunt(
    request: Interval,
    levels: LevelMap,
    coverage: Mapping[int, list[Interval]],
    data: Mapping[str, Sequence[EntityData]],
    gap_after: int,
) -> list[Write]:
    """Best level first: each level fills its target time minus the spans of better
    levels in this plan (§3.8 "Plan per meetpunt")."""
    planned: list[Interval] = []
    writes: list[Write] = []
    for source, target in targets(request, levels, coverage).items():
        level_writes = plan_level(data.get(source, []), subtract(target, planned), gap_after)
        writes.extend(level_writes)
        planned = union(planned, *(w.span for w in level_writes))
    return writes


# --------------------------------------------------------------------------- replacing


def deletions(writes: Iterable[Write], levels: LevelMap) -> list[Interval]:
    """Ranges whose stored (lower-level) samples are deleted before writing."""
    return union(*(intersect(w.span, levels.worse_than(LEVEL[w.source])) for w in writes))


def rewrite_times(dels: Iterable[Interval], writes: Iterable[Write]) -> list[int]:
    """Ends of deleted ranges outside the new spans: there the lower-level value that
    was still held is written again (if any), so it continues without a gap."""
    spans = union(*(w.span for w in writes))
    return [b for _, b in normalize(dels) if not intersect([(b, b + 1)], spans)]


# --------------------------------------------------------------------------- periods


def new_periods(writes: Iterable[Write]) -> list[Period]:
    """One period per entity, level and range of its span (also without samples)."""
    return [Period(w.entity_id, a, b, w.source) for w in writes for a, b in w.span]


def cut_periods(existing: Iterable[Period], new: Iterable[Period]) -> list[Period]:
    """Existing non-live periods minus the new ones (trimmed, split or dropped), plus
    the new ones; adjacent periods of the same entity and source are merged."""
    new_list = list(new)
    taken = normalize((p.start, p.stop) for p in new_list)
    out: list[Period] = []
    for p in existing:
        if p.source == "live":
            out.append(p)
            continue
        for a, b in subtract([(p.start, p.stop)], taken):
            end = None if p.end is None and b == FOREVER else b
            out.append(Period(p.entity_id, a, end, p.source))
    out.extend(new_list)
    out.sort(key=lambda p: (p.start, p.stop))
    merged: list[Period] = []
    for p in out:
        q = merged[-1] if merged else None
        if (
            q is not None
            and q.entity_id == p.entity_id
            and q.source == p.source
            and q.source != "live"
            and q.end is not None
            and q.end == p.start
        ):
            merged[-1] = Period(q.entity_id, q.start, p.end, q.source)
        else:
            merged.append(p)
    return merged
