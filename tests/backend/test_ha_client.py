"""HA client against the fake HA: auth, commands, events, REST, reconnect (spec §2.1)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

import aiohttp
import pytest

from tests.backend.helpers import until
from tools.fake_ha import FakeHA
from wijv_frost.ha_client import HAClient, HAError, JsonDict, websocket_url

TOKEN = "secret"


class Recorder:
    def __init__(self) -> None:
        self.config: JsonDict = {}
        self.states: list[JsonDict] = []
        self.events: list[JsonDict] = []
        self.connects = 0
        self.disconnects = 0
        self.ready = asyncio.Event()

    async def on_connected(self, client: HAClient) -> None:
        self.config = await client.get_config()
        await client.subscribe("state_changed")
        self.states = await client.get_states()
        self.connects += 1
        self.ready.set()

    def on_event(self, event: JsonDict) -> None:
        self.events.append(event)

    def on_disconnected(self) -> None:
        self.disconnects += 1
        self.ready.clear()


Test = Callable[[FakeHA, HAClient, Recorder], Awaitable[None]]


def run(test: Test, token: str = TOKEN) -> None:
    async def main() -> None:
        ha = FakeHA(token=TOKEN)
        await ha.set_state("sensor.n_2", "-1.25", {"unit_of_measurement": "°C"})
        url = await ha.start(port=0)
        recorder = Recorder()
        async with aiohttp.ClientSession() as session:
            client = HAClient(url, token, session, recorder, backoff_start=0.05, backoff_max=0.2)
            task = asyncio.create_task(client.run())
            try:
                await test(ha, client, recorder)
            finally:
                task.cancel()
                await client.close()
                await ha.stop()

    asyncio.run(main())


@pytest.mark.parametrize(
    ("base", "expected"),
    [
        ("http://supervisor/core", "ws://supervisor/core/websocket"),
        ("http://localhost:8123", "ws://localhost:8123/api/websocket"),
        ("https://ha.example:8123/", "wss://ha.example:8123/api/websocket"),
    ],
)
def test_websocket_url(base: str, expected: str) -> None:
    assert websocket_url(base) == expected


def test_connects_gets_config_states_and_events() -> None:
    async def test(ha: FakeHA, client: HAClient, rec: Recorder) -> None:
        await asyncio.wait_for(rec.ready.wait(), 5)
        assert client.connected
        assert rec.config["time_zone"] == "Europe/Amsterdam"
        assert [s["entity_id"] for s in rec.states] == ["sensor.n_2"]
        await ha.set_state("sensor.n_2", "-1.30")
        await until(lambda: len(rec.events) == 1)
        assert rec.events[0]["data"]["new_state"]["state"] == "-1.30"

    run(test)


def test_call_service_and_post_state() -> None:
    async def test(ha: FakeHA, client: HAClient, rec: Recorder) -> None:
        await asyncio.wait_for(rec.ready.wait(), 5)
        await client.call_service(
            "persistent_notification", "create", {"notification_id": "x", "message": "m"}
        )
        assert "x" in ha.notifications
        await client.post_state("sensor.wijv_frost_status", "ok", {"message": ""})
        assert ha.states["sensor.wijv_frost_status"]["state"] == "ok"
        with pytest.raises(HAError, match="unknown_command"):
            await client.call({"type": "no_such_command"})

    run(test)


def test_reconnects_after_connection_loss() -> None:
    async def test(ha: FakeHA, client: HAClient, rec: Recorder) -> None:
        await asyncio.wait_for(rec.ready.wait(), 5)
        await ha.disconnect_clients()
        await until(lambda: rec.disconnects == 1)
        assert not client.connected
        with pytest.raises(HAError):
            await client.get_states()
        await until(lambda: rec.connects == 2)
        assert client.connected
        await ha.set_state("sensor.n_2", "-2")
        await until(lambda: len(rec.events) == 1)

    run(test)


def test_bad_token_keeps_retrying_without_connecting() -> None:
    async def test(ha: FakeHA, client: HAClient, rec: Recorder) -> None:
        await asyncio.sleep(0.5)
        assert rec.connects == 0
        assert not client.connected

    run(test, token="wrong")


def test_post_state_without_server_raises() -> None:
    async def main() -> None:
        async with aiohttp.ClientSession() as session:
            client = HAClient("http://127.0.0.1:1", TOKEN, session, Recorder())
            with pytest.raises(HAError):
                await client.post_state("sensor.x", "1", {})

    asyncio.run(main())
