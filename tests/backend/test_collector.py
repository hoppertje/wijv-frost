"""Collection rules (spec §4, tests of §8.3: save rules, validity, series end)."""

from __future__ import annotations

import itertools
import logging
from typing import Any

import pytest

from wijv_frost.collector import Collector, Sample
from wijv_frost.config_models import Meetpunt, MeetpuntenFile
from wijv_frost.timeutil import format_iso

T0 = 1_767_225_600  # 2026-01-01T00:00:00Z
ENTITY = "sensor.n_2"


def meetpunt(key: str = "noord_2", entity: str | None = ENTITY, **changes: Any) -> Meetpunt:
    data: dict[str, Any] = {
        "key": key,
        "name": key,
        "entities": (
            [{"entity_id": entity, "from": "2025-01-01T00:00:00Z", "source": "live"}]
            if entity
            else []
        ),
        "unit": "°C",
        "decimals": 2,
        "deadband": 0.1,
        "min_interval": 60,
        "max_interval": 300,
        "valid_min": -50,
        "valid_max": 80,
        "bands": [],
    }
    data.update(changes)
    return Meetpunt.model_validate(data)


class Rig:
    def __init__(self, *meetpunten: Meetpunt, last_ts: dict[str, int] | None = None) -> None:
        self.samples: list[Sample] = []
        self.c = Collector(self.samples.append, last_ts=dict(last_ts or {}))
        self.c.apply_config(MeetpuntenFile(meetpunten=list(meetpunten or [meetpunt()])), T0)

    def connect(self, t: int, **states: str | tuple[str, int]) -> None:
        payload = []
        for entity, value in states.items():
            state, changed = value if isinstance(value, tuple) else (value, t)
            payload.append(
                {
                    "entity_id": f"sensor.{entity}",
                    "state": state,
                    "last_changed": format_iso(T0 + changed),
                }
            )
        self.c.on_connect(payload, T0 + t)

    def state(self, t: int, state: str, entity: str = ENTITY) -> None:
        self.c.on_state(entity, {"entity_id": entity, "state": state}, T0 + t)

    def tick_until(self, t: int, start: int = 0) -> None:
        for second in range(start, t + 1):
            self.c.tick(T0 + second)

    @property
    def points(self) -> list[tuple[int, float | None]]:
        return [(s.ts - T0, s.value) for s in self.samples]


def started(*meetpunten: Meetpunt, value: str = "-1.00") -> Rig:
    rig = Rig(*meetpunten)
    rig.connect(0, n_2=value)
    return rig


# ----------------------------------------------------------------------------- save rule


def test_first_value_is_saved_immediately() -> None:
    rig = started()
    assert rig.points == [(0, -1.0)]
    assert rig.samples[0].decimals == 2


def test_change_below_deadband_is_held() -> None:
    rig = started()
    rig.state(100, "-1.05")
    rig.state(200, "-0.91")
    assert rig.points == [(0, -1.0)]


def test_change_of_exactly_deadband_after_min_interval_is_saved() -> None:
    rig = started()
    rig.state(60, "-0.90")
    assert rig.points == [(0, -1.0), (60, -0.9)]


def test_values_are_rounded_to_decimals() -> None:
    rig = started(value="-1.23456")
    assert rig.points == [(0, -1.23)]


def test_change_within_min_interval_is_pending_and_saved_at_due_time() -> None:
    rig = started()
    rig.state(10, "-0.50")
    rig.state(20, "-0.40")  # the latest value is the one saved
    rig.tick_until(59)
    assert rig.points == [(0, -1.0)]
    rig.tick_until(60, start=60)
    assert rig.points == [(0, -1.0), (60, -0.4)]


def test_pending_is_dropped_if_value_returned_within_deadband() -> None:
    rig = started()
    rig.state(10, "-0.50")
    rig.state(20, "-0.95")
    rig.tick_until(60)
    assert rig.points == [(0, -1.0)]
    rig.tick_until(299, start=61)
    assert rig.points == [(0, -1.0)]


def test_heartbeat_saves_latest_value_at_max_interval() -> None:
    rig = started()
    rig.state(100, "-1.05")
    rig.tick_until(299)
    assert rig.points == [(0, -1.0)]
    rig.tick_until(300, start=300)
    assert rig.points == [(0, -1.0), (300, -1.05)]
    rig.tick_until(600, start=301)
    assert rig.points == [(0, -1.0), (300, -1.05), (600, -1.05)]


BANDS = [
    {"from": -20, "to": 3, "deadband": 0.02, "min_interval": 10},
    {"from": 3, "to": 10, "deadband": 0.5, "min_interval": 60},
]


@pytest.mark.parametrize(
    ("start", "new", "saved"),
    [
        ("0.00", "0.02", True),  # inside -20..3: deadband 0.02, min_interval 10
        ("0.00", "0.01", False),
        ("2.98", "3.00", False),  # 3 is in the second band (from inclusive): deadband 0.5
        ("2.50", "2.98", True),  # 2.98 is below 3 (to exclusive): first band
        ("12.00", "12.05", False),  # outside all bands: the sensor's own 0.1
        ("12.00", "12.10", False),  # ... and min_interval 60 (only 10 s passed)
    ],
)
def test_band_selection(start: str, new: str, saved: bool) -> None:
    rig = started(meetpunt(bands=BANDS), value=start)
    rig.state(10, new)
    assert (len(rig.samples) == 2) == saved


def test_band_min_interval_controls_pending_due_time() -> None:
    rig = started(meetpunt(bands=BANDS), value="0.00")
    rig.state(5, "0.50")
    rig.tick_until(10)
    assert rig.points == [(0, 0.0), (10, 0.5)]


# ----------------------------------------------------------------------------- time


def test_first_value_after_connect_uses_last_changed() -> None:
    rig = Rig()
    rig.connect(1000, n_2=("-1.00", 400))
    assert rig.points == [(400, -1.0)]


def test_last_changed_before_last_saved_sample_uses_now() -> None:
    rig = Rig(last_ts={"noord_2": T0 + 500})
    rig.connect(1000, n_2=("-1.00", 400))
    assert rig.points == [(1000, -1.0)]


def test_reconnect_uses_last_changed_only_if_newer_than_end_marker() -> None:
    rig = started()
    rig.c.on_disconnect(T0 + 100)
    rig.connect(200, n_2=("-0.50", 150))
    rig.c.on_disconnect(T0 + 300)
    rig.connect(400, n_2=("-0.50", 150))
    assert rig.points == [(0, -1.0), (100, None), (150, -0.5), (300, None), (400, -0.5)]


def test_clock_jump_backwards_drops_samples_and_logs_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rig = started()
    rig.state(100, "-0.50")
    with caplog.at_level(logging.WARNING):
        rig.state(50, "0.00")  # clock jumped back 50 s: within min_interval, pending
        rig.c.tick(T0 + 160)  # pending saved at its due time 100 + 60
        rig.c.tick(T0 + 90)
        rig.c.on_disconnect(T0 + 95)  # end marker before the last sample: dropped
        rig.connect(96, n_2="0.50")  # dropped as well, without a second warning
    assert rig.points == [(0, -1.0), (100, -0.5), (160, 0.0)]
    assert len([r for r in caplog.records if "clock went backwards" in r.message]) == 1


# ----------------------------------------------------------------------------- validity


@pytest.mark.parametrize("bad", ["-127", "85", "-127.0"])
def test_out_of_range_values_are_ignored_and_counted(bad: str) -> None:
    rig = started()
    rig.state(100, bad)
    rig.state(110, bad)
    assert rig.c.ignored == {"noord_2": 2}
    rig.tick_until(300)
    # the held value continues: heartbeat with the last valid value, no end marker
    assert rig.points == [(0, -1.0), (300, -1.0)]


def test_valid_range_bounds_are_inclusive() -> None:
    rig = started(meetpunt(valid_min=-1, valid_max=1), value="-1")
    rig.state(100, "1")
    assert rig.points == [(0, -1.0), (100, 1.0)]
    assert rig.c.ignored == {}


@pytest.mark.parametrize("state", ["unavailable", "unknown", "abc", "nan", "inf", ""])
def test_non_numeric_is_unavailable(state: str) -> None:
    rig = started()
    rig.state(100, state)
    assert rig.points == [(0, -1.0), (100, None)]
    assert rig.c.sensors["noord_2"].status == "unavailable"


# ----------------------------------------------------------------------------- series end


def test_unavailable_ends_series_and_next_value_starts_new_one() -> None:
    rig = started()
    rig.state(100, "unavailable")
    rig.state(110, "unavailable")
    rig.tick_until(1000)
    rig.state(1001, "-1.00")
    assert rig.points == [(0, -1.0), (100, None), (1001, -1.0)]


def test_stale_timeout_ends_series() -> None:
    rig = started(meetpunt(stale_timeout=600))
    rig.state(200, "-1.02")  # an update within the deadband still counts as an update
    rig.tick_until(900)
    assert rig.points == [(0, -1.0), (300, -1.02), (600, -1.02), (800, None)]
    assert rig.c.sensors["noord_2"].status == "stale"
    rig.state(1000, "-1.02")
    assert rig.points[-1] == (1000, -1.02)


def test_disconnect_ends_series() -> None:
    rig = started()
    rig.c.on_disconnect(T0 + 42)
    rig.tick_until(1000, start=43)
    assert rig.points == [(0, -1.0), (42, None)]


def test_stop_ends_series() -> None:
    rig = started()
    rig.c.stop(T0 + 42)
    assert rig.points == [(0, -1.0), (42, None)]


def test_disable_and_remove_end_series() -> None:
    a, b = meetpunt("a", "sensor.a"), meetpunt("b", "sensor.b")
    rig = Rig(a, b)
    rig.connect(0, a="1.00", b="2.00")
    rig.c.apply_config(
        MeetpuntenFile(meetpunten=[a.model_copy(update={"enabled": False})]), T0 + 50
    )
    assert rig.points == [(0, 1.0), (0, 2.0), (50, None), (50, None)]
    assert rig.c.sensors == {}
    rig.state(60, "1.50", entity="sensor.a")
    assert len(rig.points) == 4


def test_relink_ends_series_and_new_entity_starts_new_one() -> None:
    rig = Rig()
    rig.connect(0, n_2="-1.00", new_n_2="-0.80")
    relinked = meetpunt(entity="sensor.new_n_2")
    rig.c.apply_config(MeetpuntenFile(meetpunten=[relinked]), T0 + 100)
    # the old series ends; the new entity's current value starts a new one
    assert rig.points == [(0, -1.0), (100, None), (101, -0.8)]
    rig.state(200, "-1.00")  # the old entity no longer counts
    rig.state(210, "-0.50", entity="sensor.new_n_2")
    assert rig.points[-1] == (210, -0.5)


def test_settings_change_keeps_series_running() -> None:
    rig = started()
    rig.c.apply_config(MeetpuntenFile(meetpunten=[meetpunt(deadband=1)]), T0 + 10)
    rig.state(100, "-0.50")
    assert rig.points == [(0, -1.0)]


def test_entity_missing_and_removed() -> None:
    rig = Rig()
    rig.connect(0)
    assert rig.c.sensors["noord_2"].status == "not_found"
    rig.state(10, "-1.00")
    rig.c.on_state(ENTITY, None, T0 + 20)
    assert rig.points == [(10, -1.0), (20, None)]
    assert rig.c.sensors["noord_2"].status == "not_found"


def test_unlinked_meetpunt_collects_nothing() -> None:
    rig = Rig(meetpunt(entity=None))
    rig.connect(0, n_2="-1.00")
    assert rig.points == []


def test_slow_sensor_has_no_gaps() -> None:
    """A sensor that HA reports only on a 0.2 change still gets heartbeats (spec §4.5)."""
    m = meetpunt()
    rig = Rig(m)
    rig.connect(0, n_2="5.00")
    rig.tick_until(4999)
    rig.state(5000, "5.20")
    rig.tick_until(7200, start=5000)
    times = [ts for ts, value in rig.points if value is not None]
    assert all(value is not None for _, value in rig.points)
    assert max(b - a for a, b in itertools.pairwise(times)) <= m.max_interval
    assert max(b - a for a, b in itertools.pairwise(times)) < m.gap_after


def test_next_deadline() -> None:
    rig = Rig(meetpunt(stale_timeout=400))
    assert rig.c.next_deadline() is None
    rig.connect(0, n_2="-1.00")
    assert rig.c.next_deadline() == T0 + 300
    rig.state(10, "0.00")
    assert rig.c.next_deadline() == T0 + 60


def test_end_marker_in_same_second_as_heartbeat_replaces_it() -> None:
    rig = started()
    rig.tick_until(300)
    rig.state(300, "unavailable")
    assert rig.points == [(0, -1.0), (300, -1.0), (300, None)]
    assert not rig.c.sensors["noord_2"].running


# ----------------------------------------------------------------------------- detail presets


def test_preset_rules_apply_and_follow_a_preset_change() -> None:
    """A `normal` meetpunt uses its unit's preset; a preset change applies at once (spec §4.2)."""
    preset = meetpunt(detail="normal", deadband=None, min_interval=None, bands=[])
    rig = started(preset)
    rig.state(20, "-0.97")  # normal °C band -20…3: deadband 0.02, min_interval 10
    assert rig.points == [(0, -1.0), (20, -0.97)]
    presets = [p.model_copy(deep=True) for p in rig.c.presets]
    celsius = next(p for p in presets if p.unit == "°C")
    celsius.normal.bands = []
    celsius.normal.deadband = 0.5
    rig.c.apply_presets(presets)
    rig.state(40, "-0.90")
    assert rig.points == [(0, -1.0), (20, -0.97)]
    rig.state(80, "-0.40")  # deadband 0.5, min_interval 60
    assert rig.points[-1] == (80, -0.4)
