"""Simulated sensors and dataset sizes."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

Kind = Literal["ice", "air", "ground", "humidity", "power"]


@dataclass(frozen=True)
class SensorProfile:
    entity_id: str
    friendly_name: str
    kind: Kind
    unit: str
    decimals: int
    report_interval: int
    """Seconds between readings of the simulated device."""
    report_delta: float = 0.0
    """Only report a reading that differs at least this much from the last report (0 = all)."""

    @property
    def is_temperature(self) -> bool:
        return self.unit == "°C"

    @property
    def device_class(self) -> str | None:
        return {"°C": "temperature", "%": "humidity", "W": "power"}.get(self.unit)

    def attributes(self) -> dict[str, str]:
        attrs = {
            "unit_of_measurement": self.unit,
            "friendly_name": self.friendly_name,
            "state_class": "measurement",
        }
        if self.device_class:
            attrs["device_class"] = self.device_class
        return attrs


@dataclass(frozen=True)
class Size:
    name: str
    sensors: int
    start: datetime
    days: int


SIZES: dict[str, Size] = {
    "small": Size("small", 30, datetime(2026, 1, 1, tzinfo=UTC), 31),
    "full": Size("full", 30, datetime(2025, 1, 1, tzinfo=UTC), 548),
}


def default_profiles(count: int = 30) -> list[SensorProfile]:
    """The rink's mix of sensors; the first `count` of a fixed list of 30."""
    profiles: list[SensorProfile] = []
    for side, label in (("n", "Noord"), ("z", "Zuid")):
        for i in range(1, 7):
            profiles.append(
                SensorProfile(f"sensor.{side}_{i}", f"{label} {i} – ijsvloer", "ice", "°C", 2, 30)
            )
    for i in range(1, 5):
        profiles.append(
            SensorProfile(f"sensor.grond_{i}", f"Grond {i}", "ground", "°C", 2, 60, 0.2)
        )
    for i in range(1, 9):
        profiles.append(SensorProfile(f"sensor.lucht_{i}", f"Lucht {i}", "air", "°C", 2, 60))
    for i in range(1, 5):
        profiles.append(
            SensorProfile(f"sensor.vocht_{i}", f"Luchtvochtigheid {i}", "humidity", "%", 1, 60, 1)
        )
    for i in range(1, 3):
        profiles.append(SensorProfile(f"sensor.koeling_{i}", f"Koeling {i}", "power", "W", 0, 30))
    if not 1 <= count <= len(profiles):
        raise ValueError(f"count must be 1..{len(profiles)}")
    return profiles[:count]
