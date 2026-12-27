"""Collection rules (spec §4): validity, bands, save rule, heartbeat, end markers.

The collector is plain synchronous logic driven by the caller: HA states and events go
in through `on_connect`/`on_state`, the caller runs `tick` every second, and samples come
out through the sink. Time always comes from the caller, so tests and the generator can
run it on a simulated clock.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from wijv_frost.config_models import (
    Meetpunt,
    MeetpuntenFile,
    SaveRules,
    UnitPresets,
    builtin_presets,
    save_rules,
)
from wijv_frost.timeutil import parse_iso

_LOGGER = logging.getLogger(__name__)

EPSILON = 1e-9
"""Float tolerance for deadband and band comparisons of values rounded to decimals."""

HaState = Mapping[str, Any]
SensorStatus = Literal["waiting", "ok", "unavailable", "stale", "not_found"]


@dataclass(frozen=True)
class Sample:
    key: str
    ts: int
    value: float | None
    """Real value rounded to `decimals`; None = end of series."""
    decimals: int


Sink = Callable[[Sample], None]


def parse_value(state: str) -> float | None:
    """A finite number, or None for `unavailable`, `unknown` and other text."""
    try:
        value = float(state)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


@dataclass
class SensorState:
    meetpunt: Meetpunt
    entity_id: str
    rules: SaveRules
    """Deadband, min interval and bands: the meetpunt's own or its preset's (spec §4.2)."""
    running: bool = False
    last_saved_value: float | None = None
    last_saved_ts: int | None = None
    """Newest sample written for this meetpunt, end markers included."""
    latest_value: float | None = None
    last_update_ts: int | None = None
    """Last state update of any kind from HA (for stale_timeout)."""
    pending: bool = False
    status: SensorStatus = "waiting"
    since: int | None = None
    clock_warned: bool = False

    def band(self, value: float) -> tuple[float, int]:
        """(deadband, min_interval) for a value (spec §4.2)."""
        r = self.rules
        for b in r.bands:
            if b.from_ - EPSILON <= value < b.to - EPSILON:
                return float(b.deadband), b.min_interval
        return float(r.deadband), r.min_interval

    def set_status(self, status: SensorStatus, now: int) -> None:
        if status != self.status:
            self.status, self.since = status, now


@dataclass
class Collector:
    sink: Sink
    last_ts: dict[str, int] = field(default_factory=dict)
    """Newest sample time per key in the database (clock-jump rule after a restart)."""
    sensors: dict[str, SensorState] = field(default_factory=dict)
    ignored: dict[str, int] = field(default_factory=dict)
    """Out-of-range values per meetpunt since start."""
    ha_states: dict[str, HaState] = field(default_factory=dict)
    """Latest HA state per entity while connected."""
    connected: bool = False
    presets: list[UnitPresets] = field(default_factory=builtin_presets)
    """Detail presets from settings.json."""
    _by_entity: dict[str, str] = field(default_factory=dict)

    # ------------------------------------------------------------------ config

    def apply_config(self, config: MeetpuntenFile, now: int) -> None:
        """Follow the enabled, linked meetpunten. Removed, disabled and relinked ones end."""
        active = {m.key: m for m in config.meetpunten if m.enabled and m.current_entity is not None}
        for key, s in list(self.sensors.items()):
            new = active.get(key)
            if new is None or new.current_entity != s.entity_id:
                self._end(s, now)
                del self.sensors[key]
        for key, m in active.items():
            entity = m.current_entity
            assert entity is not None
            existing = self.sensors.get(key)
            if existing is not None:
                existing.meetpunt = m
                existing.rules = save_rules(m, self.presets)
                continue
            s = SensorState(
                meetpunt=m,
                entity_id=entity,
                rules=save_rules(m, self.presets),
                last_saved_ts=self.last_ts.get(key),
            )
            self.sensors[key] = s
            if self.connected:
                state = self.ha_states.get(entity)
                if state is None:
                    s.set_status("not_found", now)
                else:
                    self._update(s, state, now, first=False)
        self._by_entity = {s.entity_id: k for k, s in self.sensors.items()}

    def apply_presets(self, presets: list[UnitPresets]) -> None:
        """New detail presets: take effect at once for the meetpunten that use them."""
        self.presets = presets
        for s in self.sensors.values():
            s.rules = save_rules(s.meetpunt, presets)

    @property
    def enabled_count(self) -> int:
        return len(self.sensors)

    # ------------------------------------------------------------------ HA input

    def on_connect(self, states: Iterable[HaState], now: int) -> None:
        """After (re)connect: `get_states`. The first value uses HA's `last_changed`."""
        self.connected = True
        self.ha_states = {str(s["entity_id"]): s for s in states if "entity_id" in s}
        for s in self.sensors.values():
            state = self.ha_states.get(s.entity_id)
            if state is None:
                s.set_status("not_found", now)
            else:
                self._update(s, state, now, first=True)

    def on_state(self, entity_id: str, new_state: HaState | None, now: int) -> None:
        """A `state_changed` event (new_state None = entity removed)."""
        if new_state is None:
            self.ha_states.pop(entity_id, None)
        else:
            self.ha_states[entity_id] = new_state
        key = self._by_entity.get(entity_id)
        if key is None:
            return
        s = self.sensors[key]
        if new_state is None:
            s.last_update_ts = now
            self._end(s, now)
            s.set_status("not_found", now)
            return
        self._update(s, new_state, now, first=False)

    def on_disconnect(self, now: int) -> None:
        """HA connection lost: end every running series at the moment of loss."""
        self.connected = False
        self.ha_states = {}
        for s in self.sensors.values():
            self._end(s, now)

    def stop(self, now: int) -> None:
        """Clean shutdown: end every running series."""
        for s in self.sensors.values():
            self._end(s, now)

    # ------------------------------------------------------------------ rules

    def _update(self, s: SensorState, state: HaState, now: int, *, first: bool) -> None:
        m = s.meetpunt
        raw = parse_value(str(state.get("state")))
        if raw is None:
            s.last_update_ts = now
            self._end(s, now)
            s.set_status("unavailable", now)
            return
        if (m.valid_min is not None and raw < m.valid_min) or (
            m.valid_max is not None and raw > m.valid_max
        ):
            self.ignored[m.key] = self.ignored.get(m.key, 0) + 1
            _LOGGER.debug("%s: ignored out-of-range value %s", m.key, raw)
            return
        s.last_update_ts = now
        s.set_status("ok", now)
        value = round(raw, m.decimals)
        s.latest_value = value
        if not s.running:
            ts = now
            if first and isinstance(state.get("last_changed"), str):
                changed = min(parse_iso(str(state["last_changed"])), now)
                if s.last_saved_ts is None or changed > s.last_saved_ts:
                    ts = changed
            if s.last_saved_ts is not None and ts == s.last_saved_ts:
                # The previous series ended in this same second (e.g. "Sensor vervangen").
                ts += 1
            self._save(s, value, ts)
            return
        assert s.last_saved_value is not None and s.last_saved_ts is not None
        deadband, min_interval = s.band(value)
        if abs(value - s.last_saved_value) >= deadband - EPSILON:
            if now - s.last_saved_ts >= min_interval:
                self._save(s, value, now)
            else:
                s.pending = True

    def tick(self, now: int) -> None:
        """Timer, every second: stale timeout, pending values, heartbeat."""
        for s in self.sensors.values():
            if not s.running:
                continue
            assert s.last_saved_ts is not None and s.latest_value is not None
            m = s.meetpunt
            if (
                m.stale_timeout is not None
                and s.last_update_ts is not None
                and now - s.last_update_ts >= m.stale_timeout
            ):
                self._end(s, now)
                s.set_status("stale", now)
                continue
            if s.pending:
                deadband, min_interval = s.band(s.latest_value)
                due = s.last_saved_ts + min_interval
                if now >= due:
                    assert s.last_saved_value is not None
                    if abs(s.latest_value - s.last_saved_value) >= deadband - EPSILON:
                        self._save(s, s.latest_value, due)
                    s.pending = False
            if now - s.last_saved_ts >= m.max_interval:
                self._save(s, s.latest_value, now)

    def next_deadline(self) -> int | None:
        """The earliest time at which `tick` has work (used by the generator)."""
        times: list[int] = []
        for s in self.sensors.values():
            if not s.running:
                continue
            assert s.last_saved_ts is not None and s.latest_value is not None
            m = s.meetpunt
            times.append(s.last_saved_ts + m.max_interval)
            if s.pending:
                times.append(s.last_saved_ts + s.band(s.latest_value)[1])
            if m.stale_timeout is not None and s.last_update_ts is not None:
                times.append(s.last_update_ts + m.stale_timeout)
        return min(times) if times else None

    def _end(self, s: SensorState, ts: int) -> None:
        if s.running:
            self._save(s, None, ts)
        s.running = False
        s.pending = False

    def _save(self, s: SensorState, value: float | None, ts: int) -> None:
        if s.last_saved_ts is not None and ts < s.last_saved_ts:
            # Clock went backwards (spec §4.6). A sample in the same second as the last
            # one is kept: it replaces that one in the database (spec §3.2).
            if not s.clock_warned:
                _LOGGER.warning(
                    "%s: clock went backwards, dropping samples until it passes %d",
                    s.meetpunt.key,
                    s.last_saved_ts,
                )
                s.clock_warned = True
            return
        s.clock_warned = False
        self.sink(Sample(s.meetpunt.key, ts, value, s.meetpunt.decimals))
        s.last_saved_ts = ts
        self.last_ts[s.meetpunt.key] = ts
        s.last_saved_value = value
        s.running = value is not None
        s.pending = False
