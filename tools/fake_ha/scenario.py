"""Scenario files: initial states plus a timed list of steps for the fake HA.

Example:
{
  "states": [{"entity_id": "sensor.n_2", "state": "-1.25",
              "attributes": {"unit_of_measurement": "°C"}}],
  "history": [{"entity_id": "sensor.n_2", "at": "2026-01-14T12:00:00Z", "state": "-1.10",
               "attributes": {"unit_of_measurement": "°C", "state_class": "measurement"}}],
  "steps": [
    {"after": 10, "entity_id": "sensor.n_2", "state": "-1.30"},
    {"after": 5, "action": "unavailable", "entity_id": "sensor.n_2"},
    {"after": 5, "action": "disconnect"}
  ]
}
`after` is the delay in seconds since the previous step. `history` holds recorded states
from before the fake HA started (for the history and statistics commands).
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from tools.fake_ha.server import FakeHA


class InitialState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entity_id: str
    state: str
    attributes: dict[str, Any] = Field(default_factory=dict)


class HistoryState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entity_id: str
    at: datetime
    state: str
    attributes: dict[str, Any] = Field(default_factory=dict)


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid")

    after: float = Field(default=0, ge=0)
    action: Literal["set", "unavailable", "remove", "disconnect"] = "set"
    entity_id: str | None = None
    state: str | None = None
    attributes: dict[str, Any] | None = None


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid")

    states: list[InitialState] = Field(default_factory=list)
    history: list[HistoryState] = Field(default_factory=list)
    steps: list[Step] = Field(default_factory=list)


def load_scenario(path: Path) -> Scenario:
    return Scenario.model_validate_json(path.read_text(encoding="utf-8"))


async def apply_initial_states(ha: FakeHA, scenario: Scenario) -> None:
    for h in scenario.history:
        ha.recorder.record(h.entity_id, h.at.timestamp(), h.state, h.attributes)
    for s in scenario.states:
        await ha.set_state(s.entity_id, s.state, s.attributes)


async def run_steps(
    ha: FakeHA,
    steps: list[Step],
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    for step in steps:
        if step.after:
            await sleep(step.after)
        if step.action == "disconnect":
            await ha.disconnect_clients()
            continue
        if step.entity_id is None:
            raise ValueError(f"Step {step} needs an entity_id")
        if step.action == "remove":
            await ha.remove_state(step.entity_id)
            continue
        old = ha.states.get(step.entity_id)
        attributes = (
            step.attributes
            if step.attributes is not None
            else (dict(old["attributes"]) if old is not None else {})
        )
        state = "unavailable" if step.action == "unavailable" else step.state
        if state is None:
            raise ValueError(f"Step {step} needs a state")
        await ha.set_state(step.entity_id, state, attributes)
