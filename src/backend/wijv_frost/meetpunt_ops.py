"""Meetpunt operations behind the Sensoren page (spec §5.2, §6.4).

Pure functions: HA entity list for the pickers, health per meetpunt, and the config changes
for "Sensor vervangen", "Buiten gebruik zetten" and "Meetpunt toevoegen". The web handlers
save the results through `ConfigManager.save`, so the usual conflict and validation rules
apply.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, Literal

from wijv_frost.collector import HaState, SensorState, parse_value
from wijv_frost.config_models import MeetpuntenFile, new_meetpunt, normalize_unit
from wijv_frost.timeutil import parse_iso

HealthState = Literal["ok", "not_found", "unavailable", "stale", "unlinked", "disabled", "retired"]
UNAVAILABLE_AFTER = 3600
"""Seconds a sensor must be unavailable before it counts as a problem (spec §6.4)."""

OWN_SENSOR_PREFIX = "sensor.wijv_frost_"
"""The add-on's own health sensors are never offered as a source."""


def _created_at(entry: Any) -> int | None:
    """Registry `created_at`: a unix float in current HA versions, ISO text in some others."""
    value = entry.get("created_at") if isinstance(entry, dict) else None
    if isinstance(value, int | float) and not isinstance(value, bool):
        return int(value) if value > 0 else None
    if isinstance(value, str):
        try:
            return parse_iso(value)
        except ValueError:
            return None
    return None


def registry_created(entries: Any) -> dict[str, int]:
    """`created_at` per entity id from the result of `config/entity_registry/list`."""
    out: dict[str, int] = {}
    if isinstance(entries, list):
        for entry in entries:
            ts = _created_at(entry)
            entity_id = entry.get("entity_id") if isinstance(entry, dict) else None
            if ts is not None and isinstance(entity_id, str):
                out[entity_id] = ts
    return out


def list_entities(
    states: Mapping[str, HaState],
    config: MeetpuntenFile,
    created: Mapping[str, int],
    unit: str | None = None,
) -> list[dict[str, Any]]:
    """Numeric `sensor.*` entities: a numeric state now, or a unit of measurement.

    `created_at` comes from the entity registry; it is null when the registry has no entry
    or could not be read (`last_changed` is not used: it says nothing about the entity's age).
    """
    linked = {m.current_entity: m.key for m in config.meetpunten if m.current_entity}
    wanted = normalize_unit(unit) if unit else None
    out: list[dict[str, Any]] = []
    for entity_id, state in states.items():
        if not entity_id.startswith("sensor.") or entity_id.startswith(OWN_SENSOR_PREFIX):
            continue
        attrs = state.get("attributes")
        attrs = attrs if isinstance(attrs, dict) else {}
        raw_unit = attrs.get("unit_of_measurement")
        entity_unit = normalize_unit(raw_unit) if isinstance(raw_unit, str) else None
        raw_state = str(state.get("state"))
        if entity_unit is None and parse_value(raw_state) is None:
            continue
        if wanted is not None and entity_unit != wanted:
            continue
        name = attrs.get("friendly_name")
        device_class = attrs.get("device_class")
        out.append(
            {
                "entity_id": entity_id,
                "name": name if isinstance(name, str) and name else entity_id,
                "unit": entity_unit,
                "device_class": device_class if isinstance(device_class, str) else None,
                "state": raw_state,
                "created_at": created.get(entity_id),
                "linked_to": linked.get(entity_id),
            }
        )
    out.sort(key=lambda e: (str(e["name"]).lower(), e["entity_id"]))
    return out


def health(
    config: MeetpuntenFile,
    sensors: Mapping[str, SensorState],
    states: Mapping[str, HaState],
    connected: bool,
    now: int,
) -> dict[str, dict[str, Any]]:
    """`{key: {state, since}}` per meetpunt (spec §6.4).

    `unavailable` only after more than an hour; shorter outages count as `ok`. A disabled
    meetpunt is `disabled` (not a problem); disabled without a link is `retired` ("Buiten
    gebruik", not a problem either). While HA is not connected, entities are not reported
    missing.
    """
    out: dict[str, dict[str, Any]] = {}
    for m in config.meetpunten:
        state: HealthState = "ok"
        since: int | None = None
        entity = m.current_entity
        s = sensors.get(m.key)
        if entity is None:
            state = "unlinked" if m.enabled else "retired"
            ended = [p.to for p in m.entities if p.to is not None]
            since = int(max(ended).timestamp()) if ended else None
        elif not m.enabled:
            state = "disabled"
        elif s is not None and s.status == "not_found":
            state, since = "not_found", s.since
        elif connected and entity not in states:
            state, since = "not_found", s.since if s is not None else None
        elif s is not None and s.status == "unavailable":
            if s.since is not None and now - s.since > UNAVAILABLE_AFTER:
                state, since = "unavailable", s.since
        elif s is not None and s.status == "stale":
            state, since = "stale", s.since
        out[m.key] = {"state": state, "since": since}
    return out


def _utc(ts: int) -> datetime:
    return datetime.fromtimestamp(ts, UTC)


def _close_link(found: dict[str, Any], now: int) -> list[dict[str, Any]]:
    """The entity periods with the open one closed at `now` (dropped if it started now)."""
    stamp = _utc(now).strftime("%Y-%m-%dT%H:%M:%SZ")
    periods: list[dict[str, Any]] = []
    for p in found["entities"]:
        if p["to"] is None:
            if parse_iso(p["from"]) >= now:
                continue
            p = {**p, "to": stamp}
        periods.append(p)
    return periods


def _find(raw: dict[str, Any], key: str) -> dict[str, Any]:
    meetpunten: list[dict[str, Any]] = raw["meetpunten"]
    found = next((m for m in meetpunten if m["key"] == key), None)
    if found is None:
        raise KeyError(key)
    return found


def replace_entity(config: MeetpuntenFile, key: str, entity_id: str, now: int) -> dict[str, Any]:
    """Raw config with the current link of `key` closed at `now` and `entity_id` linked from now.

    A link opened in this same second is dropped instead of closed (it would be empty). A
    meetpunt that is "Buiten gebruik" (disabled, no link) is enabled again.
    Raises KeyError for an unknown key. Validation (entity linked twice, …) is left to save.
    """
    raw = config.model_dump(mode="json", by_alias=True)
    found = _find(raw, key)
    start = _utc(now)
    retired = not found["enabled"] and all(p["to"] is not None for p in found["entities"])
    periods = _close_link(found, now)
    periods.append(
        {
            "entity_id": entity_id,
            "from": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "to": None,
            "source": "live",
        }
    )
    found["entities"] = periods
    if retired:
        found["enabled"] = True
    return raw


def retire(config: MeetpuntenFile, key: str, now: int) -> dict[str, Any]:
    """Raw config with `key` put "Buiten gebruik": link closed at `now`, disabled.

    The HA entity is free to be linked elsewhere. Raises KeyError for an unknown key.
    """
    raw = config.model_dump(mode="json", by_alias=True)
    found = _find(raw, key)
    found["entities"] = _close_link(found, now)
    found["enabled"] = False
    return raw


def add_meetpunt(
    config: MeetpuntenFile,
    name: str,
    group: str | None,
    entity_id: str,
    unit: str | None,
    now: int,
) -> tuple[dict[str, Any], str]:
    """Raw config with a new meetpunt (key from the name, defaults from the unit) appended."""
    taken = {m.key for m in config.meetpunten}
    m = new_meetpunt(name, entity_id, unit, _utc(now), taken)
    m.group = group or None
    raw = config.model_dump(mode="json", by_alias=True)
    raw["meetpunten"].append(m.model_dump(mode="json", by_alias=True))
    return raw, m.key
