"""Tests for the generator's signal simulation (tools/generator)."""

from __future__ import annotations

import gzip
import itertools
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from tools.generator import SIZES, SimulationOptions, default_profiles, simulate
from tools.generator.__main__ import main
from tools.generator.simulate import base_value, in_season, simulate_sensor

JAN = int(datetime(2026, 1, 10, tzinfo=UTC).timestamp())
JUL = int(datetime(2026, 7, 10, tzinfo=UTC).timestamp())
DAY = 86400
QUIET = SimulationOptions(outages_per_week=0, spike_rate=0)


def test_sizes_match_spec() -> None:
    assert (SIZES["small"].sensors, SIZES["small"].days) == (30, 31)
    assert (SIZES["full"].sensors, SIZES["full"].days) == (30, 548)
    profiles = default_profiles()
    assert len(profiles) == 30
    assert len({p.entity_id for p in profiles}) == 30
    with pytest.raises(ValueError):
        default_profiles(31)


def test_deterministic_per_seed() -> None:
    profiles = default_profiles(5)
    a = list(simulate(profiles, JAN, JAN + DAY))
    b = list(simulate(profiles, JAN, JAN + DAY))
    c = list(simulate(profiles, JAN, JAN + DAY, SimulationOptions(seed=2)))
    assert a == b
    assert a != c


def test_events_sorted_and_within_range() -> None:
    events = list(simulate(default_profiles(), JAN, JAN + DAY))
    assert events == sorted(events)
    assert all(JAN <= e.ts < JAN + DAY for e in events)
    assert {e.entity_id for e in events} == {p.entity_id for p in default_profiles()}


def test_regular_sensor_reports_every_interval() -> None:
    [ice] = [p for p in default_profiles() if p.entity_id == "sensor.n_1"]
    events = list(simulate_sensor(ice, JAN, JAN + DAY, QUIET))
    gaps = {b.ts - a.ts for a, b in itertools.pairwise(events)}
    assert gaps == {ice.report_interval}


def test_ground_sensor_reports_only_on_change() -> None:
    [ground] = [p for p in default_profiles() if p.kind == "ground"][:1]
    events = list(simulate_sensor(ground, JAN, JAN + 30 * DAY, QUIET))
    values = [float(e.state) for e in events]
    assert len(events) < 30 * DAY / ground.report_interval / 10  # far fewer than readings
    assert all(abs(b - a) >= 0.2 - 1e-9 for a, b in itertools.pairwise(values))


def test_ice_floor_near_zero_in_season_and_warm_in_summer() -> None:
    [ice] = [p for p in default_profiles() if p.entity_id == "sensor.z_3"]
    winter = [float(e.state) for e in simulate_sensor(ice, JAN, JAN + 3 * DAY, QUIET)]
    assert min(winter) < -2.5
    assert any(-0.5 <= v <= 0.5 for v in winter)  # resurfacing brings it near 0 °C
    assert max(winter) < 1.5
    summer = [float(e.state) for e in simulate_sensor(ice, JUL, JUL + DAY, QUIET)]
    assert min(summer) > 5


def test_season_boundaries() -> None:
    assert in_season(int(datetime(2025, 11, 1, tzinfo=UTC).timestamp()))
    assert in_season(int(datetime(2026, 3, 31, 23, tzinfo=UTC).timestamp()))
    assert not in_season(int(datetime(2026, 4, 1, tzinfo=UTC).timestamp()))
    assert base_value("power", JUL) == 0.0


def test_outages_and_spikes_appear() -> None:
    options = SimulationOptions(outages_per_week=50, spike_rate=0.01)
    events = list(simulate(default_profiles(), JAN, JAN + 2 * DAY, options))
    states = {e.state for e in events}
    assert "unavailable" in states
    assert {"-127", "85"} <= states
    # -127 can only be a spike (85 W is a normal power reading), and only temperatures spike.
    temperature = {p.entity_id for p in default_profiles() if p.is_temperature}
    assert {e.entity_id for e in events if e.state == "-127"} <= temperature


def test_outage_silences_sensor_then_resumes() -> None:
    [air] = [p for p in default_profiles() if p.entity_id == "sensor.lucht_1"]
    options = SimulationOptions(outages_per_week=200, outage_minutes=(30, 30), spike_rate=0)
    events = list(simulate_sensor(air, JAN, JAN + DAY, options))
    for a, b in itertools.pairwise(events):
        if a.state == "unavailable":
            assert b.ts - a.ts >= 30 * 60
            assert b.state != "unavailable"


def test_cli_writes_gzip_jsonl(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "events.jsonl.gz"
    assert main(["--size", "small", "--days", "1", "--sensors", "3", "--out", str(out)]) == 0
    with gzip.open(out, "rt", encoding="utf-8") as f:
        header = json.loads(f.readline())
        rows = [json.loads(line) for line in f]
    assert [s["entity_id"] for s in header["sensors"]] == ["sensor.n_1", "sensor.n_2", "sensor.n_3"]
    assert header["sensors"][0]["unit_of_measurement"] == "°C"
    assert rows and set(rows[0]) == {"ts", "entity_id", "state"}
    assert "Wrote" in capsys.readouterr().err
