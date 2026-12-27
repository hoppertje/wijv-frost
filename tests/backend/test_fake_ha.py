"""Tests for the fake HA in tools/ (spec §8.2)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiohttp
import pytest
from aiohttp.test_utils import TestClient, TestServer

from tools.fake_ha import FakeHA
from tools.fake_ha.scenario import Step, apply_initial_states, load_scenario, run_steps

TOKEN = "secret"
FIXED_NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)

Scenario = Callable[[FakeHA, TestClient[Any, Any]], Awaitable[None]]


def run(scenario: Scenario) -> None:
    async def main() -> None:
        ha = FakeHA(token=TOKEN, now=lambda: FIXED_NOW)
        async with TestClient(TestServer(ha.app)) as client:
            await scenario(ha, client)
            await ha.disconnect_clients()

    asyncio.run(main())


async def connect(client: TestClient[Any, Any]) -> aiohttp.ClientWebSocketResponse:
    ws = await client.ws_connect("/websocket")
    assert (await ws.receive_json())["type"] == "auth_required"
    await ws.send_json({"type": "auth", "access_token": TOKEN})
    assert (await ws.receive_json())["type"] == "auth_ok"
    return ws


async def command(ws: aiohttp.ClientWebSocketResponse, msg: dict[str, Any]) -> dict[str, Any]:
    await ws.send_json(msg)
    reply: dict[str, Any] = await ws.receive_json(timeout=2)
    assert reply["id"] == msg["id"]
    return reply


def test_auth_invalid_closes_connection() -> None:
    async def scenario(ha: FakeHA, client: TestClient[Any, Any]) -> None:
        ws = await client.ws_connect("/api/websocket")
        await ws.receive_json()
        await ws.send_json({"type": "auth", "access_token": "wrong"})
        assert (await ws.receive_json())["type"] == "auth_invalid"
        msg = await ws.receive()
        assert msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED)
        assert ha.client_count == 0

    run(scenario)


def test_get_states_returns_current_states() -> None:
    async def scenario(ha: FakeHA, client: TestClient[Any, Any]) -> None:
        await ha.set_state("sensor.n_2", "-1.25", {"unit_of_measurement": "°C"})
        ws = await connect(client)
        reply = await command(ws, {"id": 1, "type": "get_states"})
        assert reply["success"] is True
        [state] = reply["result"]
        assert state["entity_id"] == "sensor.n_2"
        assert state["state"] == "-1.25"
        assert state["attributes"] == {"unit_of_measurement": "°C"}
        assert state["last_changed"] == FIXED_NOW.isoformat()

    run(scenario)


def test_subscribe_receives_state_changed_and_unsubscribe_stops_it() -> None:
    async def scenario(ha: FakeHA, client: TestClient[Any, Any]) -> None:
        await ha.set_state("sensor.n_2", "1.0")
        ws = await connect(client)
        reply = await command(
            ws, {"id": 5, "type": "subscribe_events", "event_type": "state_changed"}
        )
        assert reply["success"] is True

        await ha.set_state("sensor.n_2", "1.5")
        event = await ws.receive_json(timeout=2)
        assert event["id"] == 5
        assert event["type"] == "event"
        data = event["event"]["data"]
        assert event["event"]["event_type"] == "state_changed"
        assert data["entity_id"] == "sensor.n_2"
        assert data["old_state"]["state"] == "1.0"
        assert data["new_state"]["state"] == "1.5"

        await command(ws, {"id": 6, "type": "unsubscribe_events", "subscription": 5})
        await ha.set_state("sensor.n_2", "2.0")
        pong = await command(ws, {"id": 7, "type": "ping"})
        assert pong["type"] == "pong"  # no event arrived before the pong

    run(scenario)


def test_last_changed_kept_when_state_is_unchanged() -> None:
    times = iter([FIXED_NOW, datetime(2026, 1, 15, 12, 5, tzinfo=UTC)])

    async def main() -> None:
        ha = FakeHA(now=lambda: next(times))
        first = await ha.set_state("sensor.a", "1")
        second = await ha.set_state("sensor.a", "1", {"x": 1})
        assert second["last_changed"] == first["last_changed"]
        assert second["last_updated"] != first["last_updated"]

    asyncio.run(main())


def test_remove_state_fires_event_with_no_new_state() -> None:
    async def scenario(ha: FakeHA, client: TestClient[Any, Any]) -> None:
        await ha.set_state("sensor.n_2", "1.0")
        ws = await connect(client)
        await command(ws, {"id": 1, "type": "subscribe_events"})
        await ha.remove_state("sensor.n_2")
        event = await ws.receive_json(timeout=2)
        assert event["event"]["data"]["new_state"] is None
        assert "sensor.n_2" not in ha.states

    run(scenario)


def test_call_service_is_recorded_and_tracks_notifications() -> None:
    async def scenario(ha: FakeHA, client: TestClient[Any, Any]) -> None:
        ws = await connect(client)
        create = {
            "id": 1,
            "type": "call_service",
            "domain": "persistent_notification",
            "service": "create",
            "service_data": {
                "notification_id": "wijv_frost_write_error",
                "title": "WIJV",
                "message": "Schrijven mislukt",
            },
        }
        assert (await command(ws, create))["success"] is True
        assert ha.notifications == {
            "wijv_frost_write_error": {"title": "WIJV", "message": "Schrijven mislukt"}
        }
        dismiss = {
            "id": 2,
            "type": "call_service",
            "domain": "persistent_notification",
            "service": "dismiss",
            "service_data": {"notification_id": "wijv_frost_write_error"},
        }
        await command(ws, dismiss)
        assert ha.notifications == {}
        assert [(c.domain, c.service) for c in ha.service_calls] == [
            ("persistent_notification", "create"),
            ("persistent_notification", "dismiss"),
        ]

    run(scenario)


def test_unknown_command_returns_error() -> None:
    async def scenario(ha: FakeHA, client: TestClient[Any, Any]) -> None:
        ws = await connect(client)
        reply = await command(ws, {"id": 1, "type": "does_not_exist"})
        assert reply["success"] is False
        assert reply["error"]["code"] == "unknown_command"

    run(scenario)


def test_rest_post_state_requires_auth_and_fires_event() -> None:
    async def scenario(ha: FakeHA, client: TestClient[Any, Any]) -> None:
        ws = await connect(client)
        await command(ws, {"id": 1, "type": "subscribe_events"})

        unauthorized = await client.post(
            "/api/states/sensor.wijv_frost_status", json={"state": "ok"}
        )
        assert unauthorized.status == 401

        headers = {"Authorization": f"Bearer {TOKEN}"}
        body = {"state": "ok", "attributes": {"message": ""}}
        created = await client.post(
            "/api/states/sensor.wijv_frost_status", json=body, headers=headers
        )
        assert created.status == 201
        updated = await client.post(
            "/api/states/sensor.wijv_frost_status", json=body, headers=headers
        )
        assert updated.status == 200
        assert ha.posted_states == [("sensor.wijv_frost_status", body)] * 2

        event = await ws.receive_json(timeout=2)
        assert event["event"]["data"]["entity_id"] == "sensor.wijv_frost_status"

        got = await client.get("/api/states/sensor.wijv_frost_status", headers=headers)
        assert (await got.json())["state"] == "ok"
        missing = await client.post("/api/states/sensor.x", json={}, headers=headers)
        assert missing.status == 400

    run(scenario)


def test_disconnect_clients_closes_websockets() -> None:
    async def scenario(ha: FakeHA, client: TestClient[Any, Any]) -> None:
        ws = await connect(client)
        assert ha.client_count == 1
        await ha.disconnect_clients()
        msg = await ws.receive(timeout=2)
        assert msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED)
        assert ha.client_count == 0

    run(scenario)


def test_scenario_steps_are_applied_in_order(tmp_path: Path) -> None:
    path = tmp_path / "scenario.json"
    path.write_text(
        """{
          "states": [{"entity_id": "sensor.n_2", "state": "1.0",
                      "attributes": {"unit_of_measurement": "°C"}}],
          "steps": [
            {"after": 10, "entity_id": "sensor.n_2", "state": "1.5"},
            {"after": 5, "action": "unavailable", "entity_id": "sensor.n_2"},
            {"after": 1, "action": "remove", "entity_id": "sensor.n_2"}
          ]
        }""",
        encoding="utf-8",
    )
    slept: list[float] = []
    seen: list[str] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)
        state = ha.states.get("sensor.n_2")
        seen.append(state["state"] if state else "<none>")

    ha = FakeHA()

    async def main() -> None:
        scenario = load_scenario(path)
        await apply_initial_states(ha, scenario)
        await run_steps(ha, scenario.steps, sleep=fake_sleep)

    asyncio.run(main())
    assert slept == [10, 5, 1]
    assert seen == ["1.0", "1.5", "unavailable"]
    assert "sensor.n_2" not in ha.states


def test_scenario_step_without_entity_is_rejected() -> None:
    async def main() -> None:
        await run_steps(FakeHA(), [Step(state="1")])

    with pytest.raises(ValueError, match="entity_id"):
        asyncio.run(main())


def test_bundled_dev_scenario_is_valid() -> None:
    scenario = load_scenario(Path("tools/fake_ha/scenarios/dev.json"))
    assert scenario.states


def test_start_and_stop_on_free_port() -> None:
    async def main() -> None:
        ha = FakeHA(token=TOKEN)
        url = await ha.start("127.0.0.1", 0)
        try:
            async with (
                aiohttp.ClientSession() as session,
                session.get(
                    f"{url}/api/states", headers={"Authorization": f"Bearer {TOKEN}"}
                ) as resp,
            ):
                assert resp.status == 200
        finally:
            await ha.stop()

    asyncio.run(main())


# --------------------------------------------------------------------------- recorder

NOW_TS = FIXED_NOW.timestamp()
ATTRS = {"unit_of_measurement": "°C", "state_class": "measurement"}


def _iso_ts(ts: float) -> str:
    return datetime.fromtimestamp(ts, UTC).isoformat()


def _seed(ha: FakeHA) -> None:
    base = NOW_TS - 2 * 3600  # 10:00 UTC
    for offset, state in [(0, "1.0"), (900, "3.0"), (1800, "unavailable"), (2700, "2.0")]:
        ha.recorder.record("sensor.t", base + offset, state, ATTRS)
    ha.recorder.record("sensor.plain", base, "5", {"unit_of_measurement": "°C"})


def test_history_start_state_and_minimal_response() -> None:
    async def scenario(ha: FakeHA, client: TestClient[Any, Any]) -> None:
        _seed(ha)
        ws = await connect(client)
        base = NOW_TS - 2 * 3600
        reply = await command(
            ws,
            {
                "id": 1,
                "type": "history/history_during_period",
                "start_time": _iso_ts(base + 600),
                "end_time": _iso_ts(base + 2000),
                "entity_ids": ["sensor.t", "sensor.missing"],
                "minimal_response": True,
                "significant_changes_only": False,
            },
        )
        rows = reply["result"]["sensor.t"]
        assert rows == [
            {"s": "1.0", "a": ATTRS, "lu": base + 600},  # the state at start_time
            {"s": "3.0", "lu": base + 900},
            {"s": "unavailable", "lu": base + 1800},
        ]
        assert "sensor.missing" not in reply["result"]

    run(scenario)


def test_history_retention_hides_old_states() -> None:
    async def scenario(ha: FakeHA, client: TestClient[Any, Any]) -> None:
        ha.recorder.retention.states = 5000  # keeps only the 2.0 state (75 min ago)
        _seed(ha)
        ws = await connect(client)
        reply = await command(
            ws,
            {
                "id": 1,
                "type": "history/history_during_period",
                "start_time": _iso_ts(0),
                "entity_ids": ["sensor.t"],
                "no_attributes": True,
            },
        )
        # only the state from the last hour; the start state before the cutoff is purged
        assert reply["result"] == {"sensor.t": [{"s": "2.0", "lu": NOW_TS - 2 * 3600 + 2700}]}

    run(scenario)


def test_statistics_means_and_periods() -> None:
    async def scenario(ha: FakeHA, client: TestClient[Any, Any]) -> None:
        _seed(ha)
        ws = await connect(client)
        base = NOW_TS - 2 * 3600

        async def stats(period: str, msg_id: int) -> list[dict[str, Any]]:
            reply = await command(
                ws,
                {
                    "id": msg_id,
                    "type": "recorder/statistics_during_period",
                    "start_time": _iso_ts(base),
                    "statistic_ids": ["sensor.t", "sensor.plain"],
                    "period": period,
                    "types": ["mean"],
                },
            )
            assert "sensor.plain" not in reply["result"]  # no state_class: no statistics
            rows: list[dict[str, Any]] = reply["result"]["sensor.t"]
            return rows

        hour = await stats("hour", 1)
        # 10:00–11:00: 1.0 for 15 min, 3.0 for 15 min, unavailable 15 min, 2.0 for 15 min
        assert hour[0] == {"start": int(base * 1000), "end": int((base + 3600) * 1000), "mean": 2.0}
        assert hour[1]["mean"] == 2.0  # 11:00–12:00 holds 2.0
        assert len(hour) == 2  # 12:00–13:00 is not complete
        five = await stats("5minute", 2)
        assert [r["mean"] for r in five[:3]] == [1.0, 1.0, 1.0]
        assert len(five) == 24 - 3  # the unavailable quarter has no rows
        month = await stats("month", 3)
        assert len(month) == 1 and month[0]["mean"] == 2.0

    run(scenario)


def test_statistics_retention_per_period() -> None:
    async def scenario(ha: FakeHA, client: TestClient[Any, Any]) -> None:
        ha.recorder.retention.five_minute = 3600
        _seed(ha)
        ws = await connect(client)
        msg = {
            "type": "recorder/statistics_during_period",
            "start_time": _iso_ts(0),
            "statistic_ids": ["sensor.t"],
        }
        five = await command(ws, {**msg, "id": 1, "period": "5minute"})
        hour = await command(ws, {**msg, "id": 2, "period": "hour"})
        assert len(five["result"]["sensor.t"]) == 12
        assert len(hour["result"]["sensor.t"]) == 2

    run(scenario)


def test_list_statistic_ids() -> None:
    async def scenario(ha: FakeHA, client: TestClient[Any, Any]) -> None:
        _seed(ha)
        ws = await connect(client)
        reply = await command(ws, {"id": 1, "type": "recorder/list_statistic_ids"})
        assert [
            (r["statistic_id"], r["statistics_unit_of_measurement"]) for r in reply["result"]
        ] == [("sensor.t", "°C")]

    run(scenario)


def test_set_state_is_recorded_and_scenario_history_loaded(tmp_path: Path) -> None:
    async def scenario(ha: FakeHA, client: TestClient[Any, Any]) -> None:
        path = tmp_path / "s.json"
        path.write_text(
            '{"history": [{"entity_id": "sensor.h", "at": "2026-01-15T10:00:00Z", "state": "4"}]}',
            encoding="utf-8",
        )
        await apply_initial_states(ha, load_scenario(path))
        await ha.set_state("sensor.h", "5")
        ws = await connect(client)
        reply = await command(
            ws,
            {
                "id": 1,
                "type": "history/history_during_period",
                "start_time": "2026-01-15T09:00:00+00:00",
                "entity_ids": ["sensor.h"],
                "minimal_response": True,
            },
        )
        assert [(r["s"], r["lu"]) for r in reply["result"]["sensor.h"]] == [
            ("4", NOW_TS - 7200),
            ("5", NOW_TS),
        ]

    run(scenario)
