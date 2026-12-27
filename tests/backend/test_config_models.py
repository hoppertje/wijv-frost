"""Config file rules, defaults by unit, detail presets and key generation (spec §3.6, §4.2)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from wijv_frost.config_manager import render
from wijv_frost.config_models import (
    DashboardsFile,
    Meetpunt,
    MeetpuntenFile,
    SettingsFile,
    UnitPresets,
    builtin_presets,
    builtin_rules,
    defaults_for_unit,
    make_key,
    new_meetpunt,
    save_rules,
)

ICE_BANDS = [
    {"from": -20, "to": 3, "deadband": 0.02, "min_interval": 10},
    {"from": 3, "to": 10, "deadband": 0.1, "min_interval": 60},
    {"from": 10, "to": 100, "deadband": 0.1, "min_interval": 300},
]

SPEC_EXAMPLE: dict[str, Any] = {
    "version": 1,
    "meetpunten": [
        {
            "key": "noord_2",
            "name": "Noord 2 – ijsvloer",
            "group": "IJsbaan noord",
            "entities": [
                {
                    "entity_id": "sensor.calibrated_north_2",
                    "from": "2021-09-08T13:04:42Z",
                    "to": "2025-05-26T13:36:03Z",
                    "source": "import",
                },
                {
                    "entity_id": "sensor.n_2",
                    "from": "2025-11-09T20:02:30Z",
                    "to": "2026-05-11T11:54:48Z",
                    "source": "import",
                },
                {
                    "entity_id": "sensor.shelly1g3_n_temperature_2",
                    "from": "2026-12-20T10:00:00Z",
                    "to": None,
                    "source": "live",
                },
            ],
            "unit": "°C",
            "decimals": 2,
            "enabled": True,
            "detail": "normal",
            "max_interval": 300,
            "stale_timeout": None,
            "valid_min": -50,
            "valid_max": 80,
        },
        {
            "key": "buiten_temp",
            "name": "Buitentemperatuur",
            "group": None,
            "entities": [
                {
                    "entity_id": "sensor.buiten_temp",
                    "from": "2025-11-09T20:02:30Z",
                    "to": None,
                    "source": "live",
                }
            ],
            "unit": "°C",
            "decimals": 2,
            "enabled": True,
            "detail": "custom",
            "deadband": 0.1,
            "min_interval": 60,
            "max_interval": 300,
            "stale_timeout": None,
            "valid_min": -50,
            "valid_max": 80,
            "bands": [{"from": -5, "to": 3, "deadband": 0.05, "min_interval": 30}],
        },
    ],
}


def meetpunt(**changes: Any) -> dict[str, Any]:
    """The first spec meetpunt with its own (custom) save rules."""
    m: dict[str, Any] = json.loads(json.dumps(SPEC_EXAMPLE["meetpunten"][0]))
    m.update(detail="custom", deadband=0.1, min_interval=60, bands=ICE_BANDS)
    m.update(changes)
    return m


def test_spec_example_round_trips_unchanged() -> None:
    model = MeetpuntenFile.model_validate(SPEC_EXAMPLE)
    assert json.loads(render(model)) == SPEC_EXAMPLE
    assert render(model).decode().startswith('{\n  "version": 1,\n  "meetpunten": [')
    m = model.meetpunten[0]
    assert m.current_entity == "sensor.shelly1g3_n_temperature_2"
    assert m.gap_after == 450


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"key": "Noord 2"}, "key"),
        ({"decimals": 5}, "decimals"),
        ({"min_interval": 0}, "min_interval"),
        ({"min_interval": 400}, "min_interval must be ≤ max_interval"),
        ({"stale_timeout": 300}, "stale_timeout must be greater"),
        ({"valid_min": 80}, "valid_min must be less"),
        (
            {
                "bands": [
                    {"from": 0, "to": 5, "deadband": 0.1, "min_interval": 10},
                    {"from": 4, "to": 9, "deadband": 0.1, "min_interval": 10},
                ]
            },
            "overlap",
        ),
        ({"bands": [{"from": 5, "to": 5, "deadband": 0.1, "min_interval": 10}]}, "greater"),
        (
            {
                "entities": [
                    {"entity_id": "sensor.a", "from": "2026-01-01T00:00:00Z", "source": "live"},
                    {"entity_id": "sensor.b", "from": "2026-02-01T00:00:00Z", "source": "live"},
                ]
            },
            "at most one",
        ),
        (
            {
                "entities": [
                    {
                        "entity_id": "sensor.a",
                        "from": "2026-01-01T00:00:00Z",
                        "to": "2026-03-01T00:00:00Z",
                        "source": "import",
                    },
                    {"entity_id": "sensor.b", "from": "2026-02-01T00:00:00Z", "source": "live"},
                ]
            },
            "overlap",
        ),
        (
            {
                "entities": [
                    {"entity_id": "sensor.a", "from": "2026-01-01T00:00:00", "source": "live"}
                ]
            },
            "time zone",
        ),
        ({"unknown_field": 1}, "Extra inputs"),
    ],
)
def test_meetpunt_rules(changes: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        MeetpuntenFile.model_validate({"version": 1, "meetpunten": [meetpunt(**changes)]})


def test_band_boundaries_may_touch() -> None:
    bands = [
        {"from": 0, "to": 5, "deadband": 0.1, "min_interval": 10},
        {"from": 5, "to": 9, "deadband": 0.1, "min_interval": 10},
    ]
    MeetpuntenFile.model_validate({"version": 1, "meetpunten": [meetpunt(bands=bands)]})


def test_unique_key_and_entity_linked_once() -> None:
    a = meetpunt()
    with pytest.raises(ValidationError, match="duplicate key"):
        MeetpuntenFile.model_validate({"version": 1, "meetpunten": [a, a]})
    with pytest.raises(ValidationError, match="current link of both"):
        MeetpuntenFile.model_validate({"version": 1, "meetpunten": [a, meetpunt(key="other")]})
    # a closed period may reuse an entity
    b = meetpunt(
        key="other",
        entities=[
            {
                "entity_id": "sensor.shelly1g3_n_temperature_2",
                "from": "2020-01-01T00:00:00Z",
                "to": "2021-01-01T00:00:00Z",
                "source": "import",
            }
        ],
    )
    MeetpuntenFile.model_validate({"version": 1, "meetpunten": [a, b]})


def test_wrong_version_is_invalid() -> None:
    with pytest.raises(ValidationError):
        MeetpuntenFile.model_validate({"version": 2, "meetpunten": []})


def test_dashboards_rules() -> None:
    ok = {
        "version": 1,
        "default": "ijsbaan",
        "dashboards": [
            {
                "id": "ijsbaan",
                "name": "IJsbaan",
                "panels": [
                    {
                        "id": "p1",
                        "type": "line",
                        "title": "IJsvloer",
                        "width": "full",
                        "sensors": [{"key": "noord_2", "color": None}],
                        "y_soft_min": -5,
                        "y_soft_max": 5,
                        "reference_lines": [{"value": 0, "label": "0 °C", "color": "#888888"}],
                        "show_band": True,
                    },
                    {
                        "id": "p2",
                        "type": "stat",
                        "title": "Nu",
                        "width": "third",
                        "sensor": "noord_2",
                        "show_range_min_max": True,
                    },
                ],
            }
        ],
    }
    assert json.loads(render(DashboardsFile.model_validate(ok))) == ok
    with pytest.raises(ValidationError, match="does not exist"):
        DashboardsFile.model_validate({**ok, "default": "nope"})
    bad_width = json.loads(json.dumps(ok))
    bad_width["dashboards"][0]["panels"][0]["width"] = "quarter"
    with pytest.raises(ValidationError):
        DashboardsFile.model_validate(bad_width)


def test_settings_rules() -> None:
    ok = {"version": 1, "seasons": [{"name": "S", "start": "2025-11-01", "end": "2026-03-31"}]}
    # A file without presets gets the built-in table.
    rendered = json.loads(render(SettingsFile.model_validate(ok)))
    assert rendered["seasons"] == ok["seasons"]
    assert rendered["presets"] == json.loads(render(SettingsFile()))["presets"]
    assert json.loads(render(SettingsFile.model_validate(rendered))) == rendered
    overlap = {
        "version": 1,
        "seasons": [
            {"name": "A", "start": "2025-11-01", "end": "2026-03-31"},
            {"name": "B", "start": "2026-03-31", "end": "2026-04-30"},
        ],
    }
    with pytest.raises(ValidationError, match="overlap"):
        SettingsFile.model_validate(overlap)
    with pytest.raises(ValidationError, match="before start"):
        SettingsFile.model_validate(
            {"version": 1, "seasons": [{"name": "A", "start": "2026-01-02", "end": "2026-01-01"}]}
        )


def _presets(*units: str | None) -> list[dict[str, Any]]:
    rules = {"deadband": 1, "min_interval": 60, "bands": []}
    return [{"unit": u, "high": rules, "normal": rules, "low": rules} for u in units]


@pytest.mark.parametrize(
    ("presets", "message"),
    [
        (_presets("°C", None, "°C"), "only once"),
        (_presets("W/m²", "W/m^2", None), "only once"),
        (_presets("°C"), "unit null"),
    ],
)
def test_preset_rules(presets: list[dict[str, Any]], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        SettingsFile.model_validate({"version": 1, "seasons": [], "presets": presets})
    overlap = _presets(None)
    overlap[0]["low"] = {"deadband": 1, "min_interval": 60, "bands": ICE_BANDS + ICE_BANDS[:1]}
    with pytest.raises(ValidationError, match="overlap"):
        SettingsFile.model_validate({"version": 1, "seasons": [], "presets": overlap})


@pytest.mark.parametrize(
    ("unit", "decimals", "deadband", "valid"),
    [
        ("°C", 2, 0.1, (-50, 80)),
        ("%", 1, 1, (0, 100)),
        ("hPa", 1, 0.5, (800, 1100)),
        ("km/h", 1, 1, (0, 250)),
        ("m/s", 1, 1, (0, 250)),
        ("°", 0, 10, (0, 360)),
        ("W/m²", 0, 5, (0, None)),
        ("W/m^2", 0, 5, (0, None)),
        ("W", 0, 5, (0, None)),
        ("lx", 0, 50, (0, None)),
        ("mm", 1, 0.1, (0, None)),
        ("mm/h", 1, 0.1, (0, None)),
        ("ppm", 2, 0.1, (None, None)),
        (None, 2, 0.1, (None, None)),
    ],
)
def test_defaults_by_unit(
    unit: str | None, decimals: int, deadband: float, valid: tuple[float | None, float | None]
) -> None:
    d = defaults_for_unit(unit)
    assert (d.decimals, d.max_interval) == (decimals, 300)
    assert (d.valid_min, d.valid_max) == valid
    # The built-in presets: normal = the old unit defaults, high = half/30 s, low = double/120 s.
    m = Meetpunt.model_validate(
        {"key": "x", "name": "X", "unit": unit, "decimals": decimals, "max_interval": 300}
    )
    presets = builtin_presets()
    rules = {}
    for level in ("high", "normal", "low"):
        rules[level] = save_rules(m.model_copy(update={"detail": level}), presets)
    assert (rules["normal"].deadband, rules["normal"].min_interval) == (deadband, 60)
    if unit != "°C":
        assert (rules["high"].deadband, rules["high"].min_interval) == (deadband / 2, 30)
        assert (rules["low"].deadband, rules["low"].min_interval) == (deadband * 2, 120)
    assert all(len(r.bands) == (3 if unit == "°C" else 0) for r in rules.values())


def test_celsius_bands() -> None:
    def rows(level: Any) -> list[tuple[float, float, float, int]]:
        r = builtin_rules("°C", level)
        return [(b.from_, b.to, b.deadband, b.min_interval) for b in r.bands]

    assert rows("normal") == [(-20, 3, 0.02, 10), (3, 10, 0.1, 60), (10, 100, 0.1, 300)]
    assert rows("high") == [(-20, 3, 0.01, 10), (3, 10, 0.05, 30), (10, 100, 0.05, 120)]
    assert rows("low") == [(-20, 3, 0.05, 30), (3, 10, 0.2, 120), (10, 100, 0.2, 300)]


def test_file_without_detail_loads_as_normal_or_custom() -> None:
    """Files written before presets existed (spec §3.6)."""
    old = meetpunt()
    del old["detail"]
    loaded = MeetpuntenFile.model_validate({"version": 1, "meetpunten": [old]})
    m = loaded.meetpunten[0]
    assert (m.detail, m.deadband, m.min_interval, m.bands) == ("normal", None, None, [])
    written = json.loads(render(loaded))["meetpunten"][0]
    assert written["detail"] == "normal" and "bands" not in written and "deadband" not in written
    changed = {**old, "bands": ICE_BANDS[:2]}
    m = MeetpuntenFile.model_validate({"version": 1, "meetpunten": [changed]}).meetpunten[0]
    assert m.detail == "custom" and len(m.bands) == 2
    # Only fields that are not save rules: normal.
    bare = {k: v for k, v in old.items() if k not in ("deadband", "min_interval", "bands")}
    assert Meetpunt.model_validate(bare).detail == "normal"


def test_preset_and_custom_fields() -> None:
    with pytest.raises(ValidationError, match="only allowed with detail 'custom'"):
        Meetpunt.model_validate(meetpunt(detail="low"))
    with pytest.raises(ValidationError, match="needs deadband and min_interval"):
        Meetpunt.model_validate(meetpunt(deadband=None))


def test_save_rules_resolution() -> None:
    presets = [UnitPresets.model_validate(p) for p in _presets("W/m^2", None)]
    presets[0].low.deadband = 7
    presets[1].low.deadband = 3
    base = {"key": "x", "name": "X", "decimals": 0, "max_interval": 300, "detail": "low"}
    # Unit spellings are normalised on both sides; other units use the null entry.
    assert save_rules(Meetpunt.model_validate({**base, "unit": "W/m²"}), presets).deadband == 7
    assert save_rules(Meetpunt.model_validate({**base, "unit": "ppm"}), presets).deadband == 3
    # Without a null entry (not a valid file, but be safe): the built-in "other" preset.
    assert save_rules(Meetpunt.model_validate({**base, "unit": "ppm"}), presets[:1]).deadband == 0.2
    # A preset interval above max_interval is lowered to it, also in bands.
    m = Meetpunt.model_validate({**base, "unit": "°C", "max_interval": 100})
    rules = save_rules(m, builtin_presets())
    assert rules.min_interval == 100 and [b.min_interval for b in rules.bands] == [30, 100, 100]
    # custom: the meetpunt's own values.
    custom = Meetpunt.model_validate(meetpunt(deadband=0.3, bands=[]))
    assert (save_rules(custom, presets).deadband, save_rules(custom, presets).bands) == (0.3, [])


def test_make_key() -> None:
    assert make_key("Noord 2 – ijsvloer", set()) == "noord_2_ijsvloer"
    assert make_key("Créme brûlée!", set()) == "creme_brulee"
    assert make_key("Lucht", {"lucht"}) == "lucht_2"
    assert make_key("Lucht", {"lucht", "lucht_2"}) == "lucht_3"
    assert make_key("–––", set()) == "meetpunt"


def test_new_meetpunt_is_valid_and_linked() -> None:
    now = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)
    m = new_meetpunt("Noord 2", "sensor.n_2", "°C", now, {"noord_2"})
    assert m.key == "noord_2_2"
    assert m.current_entity == "sensor.n_2"
    assert m.decimals == 2 and m.detail == "normal" and m.bands == []
    MeetpuntenFile(meetpunten=[m])
    assert json.loads(render(MeetpuntenFile(meetpunten=[m])))["meetpunten"][0]["entities"] == [
        {"entity_id": "sensor.n_2", "from": "2026-12-20T10:00:00Z", "to": None, "source": "live"}
    ]
