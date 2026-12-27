"""Sensoren page backend: replace and retire close the period, stale base_hash conflicts.

Spec §3.6, §5.2, §6.4.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from aiohttp.test_utils import TestClient

from tests.backend.helpers import make_settings
from tests.backend.test_app import run
from wijv_frost.config_models import MeetpuntenFile
from wijv_frost.meetpunt_ops import health, replace_entity, retire
from wijv_frost.runtime import AddOn
from wijv_frost.timeutil import parse_iso

NOW = parse_iso("2026-12-20T10:00:00Z")


def _config(open_from: str = "2025-11-09T20:02:30Z") -> MeetpuntenFile:
    return MeetpuntenFile.model_validate(
        {
            "meetpunten": [
                {
                    "key": "noord_2",
                    "name": "Noord 2",
                    "entities": [
                        {
                            "entity_id": "sensor.old_import",
                            "from": "2021-09-08T13:04:42Z",
                            "to": "2025-05-26T13:36:03Z",
                            "source": "import",
                        },
                        {
                            "entity_id": "sensor.n_2",
                            "from": open_from,
                            "to": None,
                            "source": "live",
                        },
                    ],
                    "unit": "°C",
                    "decimals": 2,
                    "deadband": 0.1,
                    "min_interval": 60,
                    "max_interval": 300,
                }
            ]
        }
    )


def test_replace_closes_the_open_period_and_opens_a_new_one() -> None:
    raw = replace_entity(_config(), "noord_2", "sensor.shelly_2", NOW)
    periods = MeetpuntenFile.model_validate(raw).meetpunten[0].entities
    assert [(p.entity_id, p.to is None) for p in periods] == [
        ("sensor.old_import", False),
        ("sensor.n_2", False),
        ("sensor.shelly_2", True),
    ]
    assert raw["meetpunten"][0]["entities"][1]["to"] == "2026-12-20T10:00:00Z"
    assert raw["meetpunten"][0]["entities"][2]["from"] == "2026-12-20T10:00:00Z"
    # A link opened in the same second is dropped instead of becoming an empty period.
    raw = replace_entity(_config("2026-12-20T10:00:00Z"), "noord_2", "sensor.shelly_2", NOW)
    ids = [p["entity_id"] for p in raw["meetpunten"][0]["entities"]]
    assert ids == ["sensor.old_import", "sensor.shelly_2"]


def test_retire_closes_the_link_frees_the_entity_and_replace_reenables() -> None:
    raw = retire(_config(), "noord_2", NOW)
    retired = MeetpuntenFile.model_validate(raw)
    m = retired.meetpunten[0]
    assert m.current_entity is None and not m.enabled
    assert raw["meetpunten"][0]["entities"][1]["to"] == "2026-12-20T10:00:00Z"
    states = {"sensor.n_2": {"state": "1.0"}}
    assert health(retired, {}, states, True, NOW)["noord_2"]["state"] == "retired"
    # Not counted as unlinked; an enabled meetpunt without a link still is.
    unlinked = retired.model_copy(deep=True)
    unlinked.meetpunten[0].enabled = True
    assert health(unlinked, {}, states, True, NOW)["noord_2"]["state"] == "unlinked"
    # The freed entity can be linked again: "Weer in gebruik nemen" enables the meetpunt.
    back = MeetpuntenFile.model_validate(replace_entity(retired, "noord_2", "sensor.n_2", NOW + 60))
    assert back.meetpunten[0].enabled and back.meetpunten[0].current_entity == "sensor.n_2"
    # A replace on a disabled but still linked meetpunt keeps it disabled.
    paused = _config()
    paused.meetpunten[0].enabled = False
    raw = replace_entity(paused, "noord_2", "sensor.shelly_2", NOW)
    assert raw["meetpunten"][0]["enabled"] is False


def test_stale_base_hash_is_a_conflict_for_put_and_replace(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    path = settings.config_dir / "meetpunten.json"
    path.parent.mkdir(parents=True)
    path.write_text(_config().model_dump_json(by_alias=True), encoding="utf-8")

    async def test(client: TestClient[Any, Any], addon: AddOn) -> None:
        loaded = await (await client.get("/api/meetpunten")).json()
        assert loaded["health"]["noord_2"]["state"] == "ok"
        # Someone edits the file on disk after the page loaded it.
        edited = {**loaded["config"]}
        edited["meetpunten"][0]["name"] = "Noord 2 – ijsvloer"
        path.write_text(json.dumps(edited), encoding="utf-8")

        resp = await client.put(
            "/api/meetpunten", json={"base_hash": loaded["hash"], "config": loaded["config"]}
        )
        assert resp.status == 409 and (await resp.json())["error"] == "conflict"
        body = {"base_hash": loaded["hash"], "entity_id": "sensor.shelly_2"}
        resp = await client.post("/api/meetpunten/noord_2/replace", json=body)
        assert resp.status == 409

        fresh = await (await client.get("/api/meetpunten")).json()
        body = {"base_hash": fresh["hash"], "entity_id": "sensor.shelly_2"}
        resp = await client.post("/api/meetpunten/noord_2/replace", json=body)
        assert resp.status == 200
        assert addon.config.meetpunten.meetpunten[0].current_entity == "sensor.shelly_2"

        resp = await client.post("/api/meetpunten/noord_2/retire", json={"base_hash": "x"})
        assert resp.status == 409
        fresh = await (await client.get("/api/meetpunten")).json()
        body = {"base_hash": fresh["hash"]}
        resp = await client.post("/api/meetpunten/noord_2/retire", json=body)
        assert resp.status == 200
        after = await (await client.get("/api/meetpunten")).json()
        assert after["health"]["noord_2"]["state"] == "retired"
        assert addon.collector.sensors == {}

    run(settings, test)
