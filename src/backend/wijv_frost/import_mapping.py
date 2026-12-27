"""InfluxDB import: scan result, mapping models and the mapping analysis (spec §3.7).

Pure logic, no I/O: which source series go to which meetpunt, unit checks, the overlap
rule (in an overlap the source that started later wins) and the live-data cutoff.
"""

from __future__ import annotations

import itertools
import re
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from wijv_frost.config_models import (
    KEY_PATTERN,
    EntityPeriod,
    Meetpunt,
    MeetpuntenFile,
    Number,
    defaults_for_unit,
    make_key,
    normalize_unit,
)

SOURCE_PATTERN = r"^[a-z_]+\.[a-z0-9_]+$"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------- scan


class SourceInfo(_Model):
    """One source series of the export, as found by the scan."""

    source: str
    friendly_name: str | None
    unit: str | None
    """Unit of most numeric points (`measurement`; `state` = None)."""
    count: int
    """Numeric points."""
    first: int
    last: int
    non_numeric: int = 0


class ScanResult(_Model):
    file: str
    size: int
    mtime_ns: int
    scanned_at: int
    duration: float
    lines: int
    unparseable: int
    non_numeric: int
    sources: list[SourceInfo]

    def matches(self, file: str, size: int, mtime_ns: int) -> bool:
        return (self.file, self.size, self.mtime_ns) == (file, size, mtime_ns)


# --------------------------------------------------------------------------- mapping


class NewMeetpuntDef(_Model):
    """A meetpunt to create (in mapping.json and in the start request)."""

    key: str = Field(pattern=KEY_PATTERN)
    name: str = Field(min_length=1)
    group: str | None = None
    unit: str | None = None
    """None: the unit of its earliest source."""
    decimals: int | None = Field(default=None, ge=0, le=4)
    """None: the default of the unit (or the decimals already stored for this key)."""
    valid_min: Number | None = None
    valid_max: Number | None = None
    """None: the default of the unit."""


def _check_mapping(value: dict[str, str | None]) -> dict[str, str | None]:
    for source, key in value.items():
        if not re.match(SOURCE_PATTERN, source):
            raise ValueError(f"invalid source series {source!r}")
        if key is not None and not re.match(KEY_PATTERN, key):
            raise ValueError(f"invalid meetpunt key {key!r} for {source}")
    return value


class MappingFile(_Model):
    """`/config/import/mapping.json`: pre-fills the mapping screen."""

    version: Literal[1] = 1
    mapping: dict[str, str | None] = Field(default_factory=dict)
    """Source series → meetpunt key (null = skip). Unmentioned series are skipped."""
    meetpunten: list[NewMeetpuntDef] = Field(default_factory=list)
    """Meetpunten to create (ignored for keys that already exist)."""

    _mapping = field_validator("mapping")(_check_mapping)


class StartRequest(_Model):
    """Body of `POST /api/import/start` (and `POST /api/import/preview`, without file)."""

    file: str = ""
    mapping: dict[str, str | None] = Field(default_factory=dict)
    new_meetpunten: list[NewMeetpuntDef] = Field(default_factory=list)

    _mapping = field_validator("mapping")(_check_mapping)


# --------------------------------------------------------------------------- analysis


Interval = tuple[int, int]
"""[start, end) in unix seconds."""


@dataclass
class Target:
    """A meetpunt that receives imported points."""

    key: str
    unit: str | None
    decimals: int
    valid_min: Number | None
    valid_max: Number | None
    cutoff: int | None
    """Points at or after this time are not imported (live data wins)."""
    new: NewMeetpuntDef | None
    """Set if the meetpunt must be created."""
    sources: list[str] = field(default_factory=list)


@dataclass
class Analysis:
    targets: dict[str, Target]
    owned: dict[str, list[Interval]]
    """Per mapped source: the intervals where it wins the overlap rule."""
    overlaps: list[dict[str, object]]
    problems: list[dict[str, object]]
    """Blocking problems (unknown source/meetpunt, unit mismatch, …)."""

    @property
    def ok(self) -> bool:
        return not self.problems


def ownership(extents: Mapping[str, Interval]) -> dict[str, list[Interval]]:
    """Split time between the sources of one meetpunt: where they overlap, the source
    that started later wins (ties: the later name). `extents` holds the first and last
    point (inclusive) per source; the result holds [start, end) intervals per source."""
    rank = {s: i for i, s in enumerate(sorted(extents, key=lambda s: (extents[s][0], s)))}
    bounds = sorted({f for f, _ in extents.values()} | {last + 1 for _, last in extents.values()})
    out: dict[str, list[Interval]] = {s: [] for s in extents}
    for a, b in itertools.pairwise(bounds):
        covering = [s for s, (f, last) in extents.items() if f <= a <= last]
        if not covering:
            continue
        winner = max(covering, key=lambda s: rank[s])
        segs = out[winner]
        if segs and segs[-1][1] == a:
            segs[-1] = (segs[-1][0], b)
        else:
            segs.append((a, b))
    return out


def overlap_warnings(key: str, extents: Mapping[str, Interval]) -> list[dict[str, object]]:
    """Pairs of sources of one meetpunt whose periods overlap (the later one wins)."""
    order = sorted(extents, key=lambda s: (extents[s][0], s))
    out: list[dict[str, object]] = []
    for i, a in enumerate(order):
        for b in order[i + 1 :]:
            start = max(extents[a][0], extents[b][0])
            end = min(extents[a][1], extents[b][1])
            if start <= end:
                out.append({"key": key, "earlier": a, "later": b, "from": start, "to": end})
    return out


def live_cutoff(m: Meetpunt) -> int | None:
    """Start of the meetpunt's first live entity period: live data begins there."""
    starts = [p.from_ for p in m.entities if p.source == "live"]
    return int(min(starts).timestamp()) if starts else None


def analyze(
    scan: ScanResult,
    mapping: Mapping[str, str | None],
    new_meetpunten: list[NewMeetpuntDef],
    config: MeetpuntenFile,
    decimals_in_use: Mapping[str, int],
) -> Analysis:
    sources = {s.source: s for s in scan.sources}
    existing = {m.key: m for m in config.meetpunten}
    defs = {d.key: d for d in new_meetpunten}
    problems: list[dict[str, object]] = []
    by_key: dict[str, list[str]] = defaultdict(list)
    for source, key in sorted(mapping.items()):
        if key is None:
            continue
        if source not in sources:
            problems.append({"code": "unknown_source", "source": source, "key": key})
        elif key not in existing and key not in defs:
            problems.append({"code": "unknown_meetpunt", "source": source, "key": key})
        else:
            by_key[key].append(source)

    targets: dict[str, Target] = {}
    owned: dict[str, list[Interval]] = {}
    overlaps: list[dict[str, object]] = []
    for key, srcs in sorted(by_key.items()):
        srcs.sort(key=lambda s: (sources[s].first, s))
        if key in existing:
            m = existing[key]
            target = Target(
                key, m.unit, m.decimals, m.valid_min, m.valid_max, live_cutoff(m), None, srcs
            )
        else:
            d = defs[key]
            unit = normalize_unit(d.unit) if d.unit is not None else sources[srcs[0]].unit
            dflt = defaults_for_unit(unit)
            decimals = d.decimals
            if decimals is None:
                decimals = decimals_in_use.get(key, dflt.decimals)
            elif key in decimals_in_use and decimals_in_use[key] != decimals:
                problems.append(
                    {
                        "code": "decimals_locked",
                        "key": key,
                        "decimals": decimals,
                        "stored": decimals_in_use[key],
                    }
                )
            target = Target(
                key,
                normalize_unit(unit),
                decimals,
                d.valid_min if d.valid_min is not None else dflt.valid_min,
                d.valid_max if d.valid_max is not None else dflt.valid_max,
                None,
                d,
                srcs,
            )
        for s in srcs:
            if normalize_unit(sources[s].unit) != target.unit:
                problems.append(
                    {
                        "code": "unit_mismatch",
                        "source": s,
                        "key": key,
                        "source_unit": sources[s].unit,
                        "meetpunt_unit": target.unit,
                    }
                )
        extents = {s: (sources[s].first, sources[s].last) for s in srcs}
        owned.update(ownership(extents))
        overlaps.extend(overlap_warnings(key, extents))
        targets[key] = target
    return Analysis(targets, owned, overlaps, problems)


def suggestion(info: SourceInfo, taken: set[str]) -> dict[str, str]:
    """Pre-filled name and key for a new meetpunt made from this source."""
    name = info.friendly_name or info.source.split(".", 1)[-1]
    return {"name": name, "key": make_key(name, taken)}


# --------------------------------------------------------------------------- config update


def _utc(ts: int) -> datetime:
    return datetime.fromtimestamp(ts, UTC)


def updated_config(
    config: MeetpuntenFile,
    targets: Mapping[str, Target],
    periods: Mapping[str, list[tuple[str, int, int]]],
) -> MeetpuntenFile:
    """The meetpunten file after an import.

    `periods` holds per key (source, first, last) of the imported points per owned
    interval. Earlier import periods of the mapped sources are replaced, so a rerun
    gives the same file. New meetpunten are appended.
    """
    out = config.model_copy(deep=True)
    by_key = {m.key: m for m in out.meetpunten}
    for key, target in targets.items():
        m = by_key.get(key)
        if m is None:
            assert target.new is not None
            d = target.new
            dflt = defaults_for_unit(target.unit)
            values = dflt.model_dump()
            values.update(
                decimals=target.decimals, valid_min=target.valid_min, valid_max=target.valid_max
            )
            m = Meetpunt(key=key, name=d.name, group=d.group, unit=target.unit, **values)
            out.meetpunten.append(m)
            by_key[key] = m
        mapped = set(target.sources)
        kept = [p for p in m.entities if not (p.source == "import" and p.entity_id in mapped)]
        new = [
            EntityPeriod(entity_id=s, from_=_utc(first), to=_utc(last + 1), source="import")
            for s, first, last in periods.get(key, [])
        ]
        m.entities = sorted(kept + new, key=lambda p: p.from_)
    return MeetpuntenFile.model_validate(out.model_dump(by_alias=True))
