"""Test-data generator (spec §8.1).

M0 part: a deterministic signal simulation that emits HA-like state events
(`ts`, `entity_id`, `state`). From M1 these events are fed through the real collector
save rules to produce samples.
"""

from tools.generator.profiles import SIZES, SensorProfile, Size, default_profiles
from tools.generator.simulate import Event, SimulationOptions, simulate

__all__ = [
    "SIZES",
    "Event",
    "SensorProfile",
    "SimulationOptions",
    "Size",
    "default_profiles",
    "simulate",
]
