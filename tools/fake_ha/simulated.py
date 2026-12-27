"""Live simulation for the fake HA: the generator's 30 sensors, played in real time.

Continues the same signals as `tools.dev_seed`, so live data follows on from the
seeded history.
"""

from __future__ import annotations

import asyncio
import time

from tools.fake_ha.server import FakeHA
from tools.generator.profiles import default_profiles
from tools.generator.simulate import DAY, simulate

PROFILES = default_profiles()
ATTRIBUTES = {p.entity_id: p.attributes() for p in PROFILES}


def record_history(ha: FakeHA, start: int, end: int) -> int:
    """Record the sensors' events in [start, end) as HA history; returns the count."""
    count = 0
    for event in simulate(PROFILES, start, end):
        ha.recorder.record(event.entity_id, event.ts, event.state, ATTRIBUTES[event.entity_id])
        count += 1
    return count


async def set_initial_states(ha: FakeHA, now: int) -> None:
    """Every sensor's state at `now`: its last event in the hour before."""
    latest = {e.entity_id: e.state for e in simulate(PROFILES, now - 3600, now)}
    for p in PROFILES:
        await ha.set_state(
            p.entity_id, latest.get(p.entity_id, "unavailable"), ATTRIBUTES[p.entity_id]
        )


async def play(ha: FakeHA, now: int) -> None:
    """Play the events from `now` on, each when its time comes (runs for a year)."""
    for event in simulate(PROFILES, now, now + 365 * DAY):
        delay = event.ts - time.time()
        if delay > 0:
            await asyncio.sleep(delay)
        await ha.set_state(event.entity_id, event.state, ATTRIBUTES[event.entity_id])
