"""Pydantic models of the config files (spec §3.6).

Field order in the models is the key order in the files. Rules that need more than one
file or the database (decimals lock, dashboard units) live in `config_manager`.
"""

from __future__ import annotations

import itertools
import re
import unicodedata
from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    SerializerFunctionWrapHandler,
    field_validator,
    model_serializer,
    model_validator,
)

KEY_PATTERN = r"^[a-z0-9_]+$"

Number = int | float
"""Kept as written (an int stays an int), so a saved file matches a hand-written one."""


def _to_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("timestamp needs a time zone (use Z for UTC)")
    return value.astimezone(UTC)


UtcTime = Annotated[
    datetime,
    PlainSerializer(lambda v: v.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), return_type=str),
]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


# --------------------------------------------------------------------------- meetpunten


class EntityPeriod(_Model):
    entity_id: str = Field(pattern=r"^[a-z_]+\.[a-z0-9_]+$")
    from_: UtcTime = Field(alias="from")
    to: UtcTime | None = None
    source: Literal["live", "import", "ha_states", "ha_5min", "ha_hour"]

    @field_validator("from_", "to")
    @classmethod
    def _utc(cls, value: datetime | None) -> datetime | None:
        return None if value is None else _to_utc(value)

    @model_validator(mode="after")
    def _from_before_to(self) -> EntityPeriod:
        if self.to is not None and self.to <= self.from_:
            raise ValueError(f"{self.entity_id}: 'to' must be after 'from'")
        return self


class Band(_Model):
    from_: Number = Field(alias="from")
    to: Number
    deadband: Number = Field(ge=0)
    min_interval: int = Field(ge=1)

    @model_validator(mode="after")
    def _from_below_to(self) -> Band:
        if self.to <= self.from_:
            raise ValueError("band 'to' must be greater than 'from'")
        return self


def _check_bands(bands: list[Band]) -> None:
    ordered = sorted(bands, key=lambda b: b.from_)
    for a, b in itertools.pairwise(ordered):
        if b.from_ < a.to:
            raise ValueError(f"bands {a.from_}…{a.to} and {b.from_}…{b.to} overlap")


class SaveRules(_Model):
    """Deadband, min interval and bands: one detail level of a preset, or a custom meetpunt."""

    deadband: Number = Field(ge=0)
    min_interval: int = Field(ge=1)
    bands: list[Band] = Field(default_factory=list)

    @model_validator(mode="after")
    def _no_overlap(self) -> SaveRules:
        _check_bands(self.bands)
        return self


DetailLevel = Literal["high", "normal", "low"]
Detail = Literal["high", "normal", "low", "custom"]
_RULE_FIELDS = ("deadband", "min_interval", "bands")


def _band_tuple(band: Any) -> tuple[float, float, float, int]:
    b = band if isinstance(band, Band) else Band.model_validate(band)
    return (float(b.from_), float(b.to), float(b.deadband), b.min_interval)


def _legacy_detail(data: dict[str, Any]) -> dict[str, Any]:
    """A meetpunt written before presets (no `detail`): `normal` if its rules equal the
    built-in normal preset of its unit, else `custom` (spec §3.6)."""
    if not any(f in data for f in _RULE_FIELDS):
        return data
    normal = builtin_rules(normalize_unit(data.get("unit")), "normal")
    try:
        same = (
            data.get("deadband") == normal.deadband
            and data.get("min_interval") == normal.min_interval
            and [_band_tuple(b) for b in data.get("bands") or []]
            == [_band_tuple(b) for b in normal.bands]
        )
    except ValueError:
        same = False  # an invalid band: let the normal validation report it
    if not same:
        return {**data, "detail": "custom"}
    return {k: v for k, v in data.items() if k not in _RULE_FIELDS} | {"detail": "normal"}


class Meetpunt(_Model):
    key: str = Field(pattern=KEY_PATTERN)
    name: str = Field(min_length=1)
    group: str | None = None
    entities: list[EntityPeriod] = Field(default_factory=list)
    unit: str | None = None
    decimals: int = Field(ge=0, le=4)
    enabled: bool = True
    detail: Detail = "normal"
    deadband: Number | None = Field(default=None, ge=0)
    """Only with `detail: custom`; otherwise the preset's value applies."""
    min_interval: int | None = Field(default=None, ge=1)
    max_interval: int = Field(ge=1)
    stale_timeout: int | None = None
    valid_min: Number | None = None
    valid_max: Number | None = None
    bands: list[Band] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _legacy(cls, data: Any) -> Any:
        if isinstance(data, dict) and "detail" not in data:
            return _legacy_detail(data)
        return data

    @model_serializer(mode="wrap")
    def _omit_preset_fields(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        if self.detail != "custom":
            for name in _RULE_FIELDS:
                data.pop(name, None)
        return data

    @model_validator(mode="after")
    def _rules(self) -> Meetpunt:
        if self.detail == "custom":
            if self.deadband is None or self.min_interval is None:
                raise ValueError("detail 'custom' needs deadband and min_interval")
            if self.min_interval > self.max_interval:
                raise ValueError("min_interval must be ≤ max_interval")
        elif self.deadband is not None or self.min_interval is not None or self.bands:
            raise ValueError(
                "deadband, min_interval and bands are only allowed with detail 'custom'"
            )
        if self.stale_timeout is not None and self.stale_timeout <= self.max_interval:
            raise ValueError("stale_timeout must be greater than max_interval")
        if (
            self.valid_min is not None
            and self.valid_max is not None
            and self.valid_min >= self.valid_max
        ):
            raise ValueError("valid_min must be less than valid_max")
        _check_bands(self.bands)
        periods = sorted(self.entities, key=lambda p: p.from_)
        if sum(1 for p in periods if p.to is None) > 1:
            raise ValueError("at most one entity link may be open (to: null)")
        for p, q in itertools.pairwise(periods):
            if p.to is None or q.from_ < p.to:
                raise ValueError(f"entity periods of {p.entity_id} and {q.entity_id} overlap")
        return self

    @property
    def current_entity(self) -> str | None:
        """The entity linked now (the open period), or None ("niet gekoppeld")."""
        for p in self.entities:
            if p.to is None:
                return p.entity_id
        return None

    @property
    def gap_after(self) -> int:
        """Seconds a value is held at most (spec §4.5)."""
        return int(1.5 * self.max_interval)


class MeetpuntenFile(_Model):
    version: Literal[1] = 1
    meetpunten: list[Meetpunt] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique(self) -> MeetpuntenFile:
        keys: set[str] = set()
        linked: dict[str, str] = {}
        for m in self.meetpunten:
            if m.key in keys:
                raise ValueError(f"duplicate key {m.key!r}")
            keys.add(m.key)
            entity = m.current_entity
            if entity is not None:
                if entity in linked:
                    raise ValueError(
                        f"{entity} is the current link of both {linked[entity]!r} and {m.key!r}"
                    )
                linked[entity] = m.key
        return self


# --------------------------------------------------------------------------- dashboards

Width = Literal["full", "half", "third"]
Color = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]


class PanelSensor(_Model):
    key: str = Field(pattern=KEY_PATTERN)
    color: Color | None = None


class ReferenceLine(_Model):
    value: Number
    label: str = ""
    color: Color | None = None


class LinePanel(_Model):
    id: str = Field(min_length=1)
    type: Literal["line"]
    title: str = ""
    width: Width = "full"
    sensors: list[PanelSensor] = Field(default_factory=list)
    y_soft_min: Number | None = None
    y_soft_max: Number | None = None
    reference_lines: list[ReferenceLine] = Field(default_factory=list)
    show_band: bool = True


class StatPanel(_Model):
    id: str = Field(min_length=1)
    type: Literal["stat"]
    title: str = ""
    width: Width = "third"
    sensor: str = Field(pattern=KEY_PATTERN)
    show_range_min_max: bool = False


Panel = Annotated[LinePanel | StatPanel, Field(discriminator="type")]


class Dashboard(_Model):
    id: str = Field(pattern=KEY_PATTERN)
    name: str = Field(min_length=1)
    panels: list[Panel] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_panels(self) -> Dashboard:
        ids = [p.id for p in self.panels]
        if len(ids) != len(set(ids)):
            raise ValueError(f"dashboard {self.id!r} has duplicate panel ids")
        return self


class DashboardsFile(_Model):
    version: Literal[1] = 1
    default: str | None = None
    dashboards: list[Dashboard] = Field(default_factory=list)

    @model_validator(mode="after")
    def _rules(self) -> DashboardsFile:
        ids = [d.id for d in self.dashboards]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate dashboard ids")
        if self.default is not None and self.default not in ids:
            raise ValueError(f"default dashboard {self.default!r} does not exist")
        return self


# --------------------------------------------------------------------------- settings


class Season(_Model):
    name: str = Field(min_length=1)
    start: date
    end: date

    @model_validator(mode="after")
    def _order(self) -> Season:
        if self.end < self.start:
            raise ValueError(f"season {self.name!r}: end is before start")
        return self


class UnitPresets(_Model):
    """The three detail levels for one unit; `unit: null` covers all other units."""

    unit: str | None
    high: SaveRules
    normal: SaveRules
    low: SaveRules

    @field_validator("unit")
    @classmethod
    def _normalized(cls, value: str | None) -> str | None:
        return normalize_unit(value)


class SettingsFile(_Model):
    version: Literal[1] = 1
    seasons: list[Season] = Field(default_factory=list)
    presets: list[UnitPresets] = Field(default_factory=lambda: builtin_presets())

    @model_validator(mode="after")
    def _no_overlap(self) -> SettingsFile:
        seasons = sorted(self.seasons, key=lambda s: s.start)
        for a, b in itertools.pairwise(seasons):
            if b.start <= a.end:
                raise ValueError(f"seasons {a.name!r} and {b.name!r} overlap")
        units = [p.unit for p in self.presets]
        if len(units) != len(set(units)):
            raise ValueError("presets: each unit may appear only once")
        if None not in units:
            raise ValueError("presets: the entry for other units (unit null) is missing")
        return self


ConfigModel = MeetpuntenFile | DashboardsFile | SettingsFile

# --------------------------------------------------------------------------- defaults


class UnitDefaults(_Model):
    decimals: int
    max_interval: int = 300
    valid_min: Number | None = None
    valid_max: Number | None = None


_DEFAULTS: dict[str, UnitDefaults] = {
    "°C": UnitDefaults(decimals=2, valid_min=-50, valid_max=80),
    "%": UnitDefaults(decimals=1, valid_min=0, valid_max=100),
    "hPa": UnitDefaults(decimals=1, valid_min=800, valid_max=1100),
    "km/h": UnitDefaults(decimals=1, valid_min=0, valid_max=250),
    "m/s": UnitDefaults(decimals=1, valid_min=0, valid_max=250),
    "°": UnitDefaults(decimals=0, valid_min=0, valid_max=360),
    "W/m²": UnitDefaults(decimals=0, valid_min=0),
    "W": UnitDefaults(decimals=0, valid_min=0),
    "lx": UnitDefaults(decimals=0, valid_min=0),
    "mm": UnitDefaults(decimals=1, valid_min=0),
    "mm/h": UnitDefaults(decimals=1, valid_min=0),
}
_OTHER = UnitDefaults(decimals=2)


def _bands(*rows: tuple[Number, Number, Number, int]) -> list[Band]:
    return [Band(from_=f, to=t, deadband=d, min_interval=i) for f, t, d, i in rows]


def _scaled(deadband: Number) -> dict[DetailLevel, SaveRules]:
    """High: half the deadband, every 30 s; low: double, every 120 s (spec §3.6)."""
    return {
        "high": SaveRules(deadband=deadband / 2, min_interval=30),
        "normal": SaveRules(deadband=deadband, min_interval=60),
        "low": SaveRules(deadband=deadband * 2, min_interval=120),
    }


_BUILTIN_PRESETS: dict[str | None, dict[DetailLevel, SaveRules]] = {
    "°C": {
        "high": SaveRules(
            deadband=0.05,
            min_interval=30,
            bands=_bands((-20, 3, 0.01, 10), (3, 10, 0.05, 30), (10, 100, 0.05, 120)),
        ),
        "normal": SaveRules(
            deadband=0.1,
            min_interval=60,
            bands=_bands((-20, 3, 0.02, 10), (3, 10, 0.1, 60), (10, 100, 0.1, 300)),
        ),
        "low": SaveRules(
            deadband=0.2,
            min_interval=120,
            bands=_bands((-20, 3, 0.05, 30), (3, 10, 0.2, 120), (10, 100, 0.2, 300)),
        ),
    },
    "%": _scaled(1),
    "hPa": _scaled(0.5),
    "km/h": _scaled(1),
    "m/s": _scaled(1),
    "°": _scaled(10),
    "W/m²": _scaled(5),
    "W": _scaled(5),
    "lx": _scaled(50),
    "mm": _scaled(0.1),
    "mm/h": _scaled(0.1),
    None: _scaled(0.1),
}


def builtin_rules(unit: str | None, level: DetailLevel) -> SaveRules:
    """The built-in preset of a unit (unknown units: the "other" entry)."""
    table = _BUILTIN_PRESETS.get(unit, _BUILTIN_PRESETS[None])
    return table[level].model_copy(deep=True)


def builtin_presets() -> list[UnitPresets]:
    """The default `presets` of settings.json: every built-in unit, then "other"."""
    return [
        UnitPresets(unit=unit, **{lvl: r.model_copy(deep=True) for lvl, r in table.items()})
        for unit, table in _BUILTIN_PRESETS.items()
    ]


def save_rules(m: Meetpunt, presets: list[UnitPresets]) -> SaveRules:
    """The rules the collector uses for a meetpunt (spec §4.2).

    `custom`: its own values. A preset: the entry of its unit, else the `null` entry; a
    `min_interval` above the meetpunt's `max_interval` is lowered to it.
    """
    if m.detail == "custom":
        assert m.deadband is not None and m.min_interval is not None
        return SaveRules(deadband=m.deadband, min_interval=m.min_interval, bands=m.bands)
    by_unit = {p.unit: p for p in presets}
    entry = by_unit.get(normalize_unit(m.unit)) or by_unit.get(None)
    rules = (
        getattr(entry, m.detail).model_copy(deep=True)
        if entry is not None
        else builtin_rules(None, m.detail)
    )
    cap = m.max_interval
    rules.min_interval = min(rules.min_interval, cap)
    rules.bands = [
        b.model_copy(update={"min_interval": min(b.min_interval, cap)}) for b in rules.bands
    ]
    return rules


UNIT_ALIASES = {"W/m^2": "W/m²", "W/m2": "W/m²"}


def normalize_unit(unit: str | None) -> str | None:
    return UNIT_ALIASES.get(unit, unit) if unit is not None else None


def defaults_for_unit(unit: str | None) -> UnitDefaults:
    """Technical settings for a new meetpunt with this unit (spec §3.6 table)."""
    found = _DEFAULTS.get(normalize_unit(unit) or "", _OTHER)
    return found.model_copy(deep=True)


def make_key(name: str, taken: set[str]) -> str:
    """Stable key from a name: lowercase, accents removed, other characters → `_`."""
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    base = re.sub(r"[^a-z0-9]+", "_", ascii_name.lower()).strip("_") or "meetpunt"
    key, n = base, 1
    while key in taken:
        n += 1
        key = f"{base}_{n}"
    return key


def new_meetpunt(
    name: str, entity_id: str, unit: str | None, now: datetime, taken: set[str]
) -> Meetpunt:
    """A meetpunt linked to `entity_id` from `now`, with the defaults of its unit."""
    d = defaults_for_unit(unit)
    return Meetpunt(
        key=make_key(name, taken),
        name=name,
        entities=[EntityPeriod(entity_id=entity_id, from_=now, source="live")],
        unit=normalize_unit(unit),
        **d.model_dump(),
    )
