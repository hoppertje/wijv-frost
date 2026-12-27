"""Deterministic simulation of HA state events for the rink's sensors.

Signals: seasonal pattern, daily cycle, AR(1) noise, ice floor near 0 °C during the
season (with daily resurfacing bumps), slow ground sensors that report only on a
0.2 °C change, unavailable periods, and -127 / 85 °C spikes (DS18B20 errors).
"""

from __future__ import annotations

import heapq
import math
import random
import zlib
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime

from tools.generator.profiles import SensorProfile

DAY = 86400
YEAR = 365.25 * DAY


@dataclass(frozen=True, order=True)
class Event:
    ts: int
    entity_id: str
    state: str


@dataclass(frozen=True)
class SimulationOptions:
    outages_per_week: float = 1.0
    """Expected number of unavailable periods per sensor per week."""
    outage_minutes: tuple[int, int] = (5, 180)
    spike_rate: float = 1 / 20000
    """Chance per temperature reading of a -127 or 85 spike."""
    seed: int = 1


def in_season(ts: int) -> bool:
    """Ice season: 1 November - 31 March."""
    month = datetime.fromtimestamp(ts, UTC).month
    return month >= 11 or month <= 3


def _seasonal(ts: int) -> float:
    """-1 in mid-January, +1 in mid-July."""
    doy = (ts % YEAR) / DAY
    return -math.cos(2 * math.pi * (doy - 15) / 365.25)


def _daily(ts: int) -> float:
    """+1 at 14:00 UTC, -1 at 02:00 UTC."""
    return math.cos(2 * math.pi * ((ts % DAY) / DAY - 14 / 24))


def base_value(kind: str, ts: int) -> float:
    """The noise-free signal for a sensor kind."""
    air = 10.0 + 8.0 * _seasonal(ts) + 4.0 * _daily(ts)
    if kind == "air":
        return air
    if kind == "ground":
        # Damped and lagging behind the air temperature.
        return 9.0 + 4.0 * _seasonal(ts - 45 * DAY)
    if kind == "humidity":
        return min(100.0, max(30.0, 82.0 - 12.0 * _daily(ts) - 5.0 * _seasonal(ts)))
    if kind == "ice":
        if not in_season(ts):
            return air - 2.0
        hour = (ts % DAY) / 3600
        # Resurfacing around 13:00 and 19:00 UTC pushes the floor towards 0 °C.
        bump = sum(2.4 * math.exp(-(((hour - h) / 0.5) ** 2)) for h in (13.0, 19.0))
        return -2.6 + 0.4 * _daily(ts) + bump
    if kind == "power":
        if not in_season(ts):
            return 0.0
        # Compressor cycling: 20 minutes on, 10 minutes off.
        return 15000.0 + 1500.0 * _daily(ts) if (ts % 1800) < 1200 else 300.0
    raise ValueError(f"unknown kind {kind!r}")


def _rng(profile: SensorProfile, seed: int) -> random.Random:
    return random.Random(zlib.crc32(profile.entity_id.encode()) ^ (seed * 0x9E3779B1))


def _noise_sigma(profile: SensorProfile) -> float:
    return {"ice": 0.03, "air": 0.08, "ground": 0.02, "humidity": 0.4, "power": 150.0}[profile.kind]


def simulate_sensor(
    profile: SensorProfile, start: int, end: int, options: SimulationOptions
) -> Iterator[Event]:
    """Events for one sensor in [start, end), in time order."""
    rng = _rng(profile, options.seed)
    interval = profile.report_interval
    outage_chance = options.outages_per_week * interval / (7 * DAY)
    sigma = _noise_sigma(profile)
    noise = 0.0
    last_reported: float | None = None
    outage_until = -1
    # Stagger sensors so they do not all report in the same second.
    ts = start + rng.randrange(interval)
    while ts < end:
        noise = 0.95 * noise + rng.gauss(0.0, sigma)
        if ts < outage_until:
            ts += interval
            continue
        if outage_chance and rng.random() < outage_chance:
            low, high = options.outage_minutes
            outage_until = ts + 60 * rng.randint(low, high)
            last_reported = None
            yield Event(ts, profile.entity_id, "unavailable")
            ts += interval
            continue
        if profile.is_temperature and options.spike_rate and rng.random() < options.spike_rate:
            yield Event(ts, profile.entity_id, rng.choice(("-127", "85")))
            ts += interval
            continue
        value = round(base_value(profile.kind, ts) + noise, profile.decimals)
        if profile.kind == "power":
            value = max(0.0, value)
        if (
            last_reported is None
            or profile.report_delta == 0
            or abs(value - last_reported) >= profile.report_delta - 1e-9
        ):
            last_reported = value
            yield Event(ts, profile.entity_id, f"{value:.{profile.decimals}f}")
        ts += interval


def simulate(
    profiles: Iterable[SensorProfile],
    start: int,
    end: int,
    options: SimulationOptions | None = None,
) -> Iterator[Event]:
    """Events for all sensors in [start, end), merged in time order (ties by entity_id)."""
    opts = options or SimulationOptions()
    return heapq.merge(*(simulate_sensor(p, start, end, opts) for p in profiles))
