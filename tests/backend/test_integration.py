"""Integration with the fake HA (spec §8.3): events → DB → API, reconnect, unavailable,
backup pause/resume with buffer, notifications, health states, shutdown."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from aiohttp.test_utils import TestClient, TestServer

from tests.backend.helpers import make_settings, until
from tools.fake_ha import FakeHA
from wijv_frost.app import create_app
from wijv_frost.migrations import MIGRATIONS
from wijv_frost.runtime import AddOn

TOKEN = "integration-token"
T0 = 1_767_225_600  # 2026-01-01T00:00:00Z


class FakeClock:
    def __init__(self) -> None:
        self.t = T0

    def __call__(self) -> int:
        return self.t

    def dt(self) -> datetime:
        return datetime.fromtimestamp(self.t, UTC)


def meetpunt(key: str, entity: str, **changes: Any) -> dict[str, Any]:
    m: dict[str, Any] = {
        "key": key,
        "name": key,
        "group": None,
        "entities": [{"entity_id": entity, "from": "2025-01-01T00:00:00Z", "source": "live"}],
        "unit": "°C",
        "decimals": 2,
        "enabled": True,
        "deadband": 0.1,
        "min_interval": 60,
        "max_interval": 300,
        "stale_timeout": None,
        "valid_min": -50,
        "valid_max": 80,
        "bands": [],
    }
    m.update(changes)
    return m


class Env:
    def __init__(self, ha: FakeHA, addon: AddOn, client: TestClient[Any, Any], clock: FakeClock):
        self.ha, self.addon, self.client, self.clock = ha, addon, client, clock

    @property
    def db_path(self) -> Path:
        return self.addon.database.path

    def rows(self) -> list[tuple[str, int, int | None]]:
        conn = sqlite3.connect(self.db_path)
        try:
            return [
                (str(k), int(t) - T0, v)
                for k, t, v in conn.execute(
                    "SELECT key, ts, value FROM samples JOIN sensors ON sensors.id = sensor_id "
                    "ORDER BY ts, key"
                )
            ]
        finally:
            conn.close()

    async def status(self) -> dict[str, Any]:
        resp = await self.client.get("/api/status")
        body: dict[str, Any] = await resp.json()
        return body

    async def connected(self) -> None:
        ha_client = self.addon.ha
        assert ha_client is not None
        await until(lambda: ha_client.connected and self.ha.client_count == 1)
        await until(lambda: self.addon.time_zone is not None)
        if self.addon.collecting:
            await until(lambda: self.addon.collector.connected)

    async def set(self, entity: str, state: str, after: int = 0) -> None:
        self.clock.t += after
        await self.ha.set_state(entity, state, {"unit_of_measurement": "°C"})


Test = Callable[[Env], Awaitable[None]]


def run(
    tmp_path: Path,
    test: Test,
    *,
    meetpunten: list[dict[str, Any]] | None = None,
    initial: dict[str, str] | None = None,
    migrations: tuple[tuple[str, ...], ...] = MIGRATIONS,
) -> None:
    async def main() -> None:
        clock = FakeClock()
        ha = FakeHA(token=TOKEN, now=clock.dt)
        for entity, state in (initial if initial is not None else {"sensor.n_2": "-1.00"}).items():
            await ha.set_state(entity, state, {"unit_of_measurement": "°C"})
        url = await ha.start(port=0)
        settings = make_settings(tmp_path, ha_url=url, ha_token=TOKEN)
        settings.config_dir.mkdir(parents=True, exist_ok=True)
        mp = meetpunten if meetpunten is not None else [meetpunt("noord_2", "sensor.n_2")]
        (settings.config_dir / "meetpunten.json").write_text(
            json.dumps({"version": 1, "meetpunten": mp}), encoding="utf-8"
        )
        addon = AddOn(settings, clock=clock, migrations=migrations)
        addon.writer.interval = 3600  # tests commit explicitly
        await addon.open()
        try:
            async with TestClient(TestServer(create_app(addon))) as client:
                await addon.start()
                await test(Env(ha, addon, client, clock))
        finally:
            await addon.close()
            await ha.stop()

    asyncio.run(main())


def test_events_flow_to_database_and_status(tmp_path: Path) -> None:
    async def test(env: Env) -> None:
        await env.connected()
        await env.set("sensor.n_2", "-0.50", after=100)
        await until(lambda: env.addon.writer.buffer_size == 2)
        await env.set("sensor.n_2", "-127", after=10)  # out of range
        await until(lambda: env.addon.collector.ignored.get("noord_2") == 1)
        assert await env.addon.writer.commit()
        assert env.rows() == [("noord_2", 0, -100), ("noord_2", 100, -50)]
        status = await env.status()
        assert status["status"] == "ok"
        assert status["ha_connected"] is True
        assert status["time_zone"] == "Europe/Amsterdam"
        assert status["last_commit"] == T0 + 110
        assert status["ignored"] == {"noord_2": 1}

    run(tmp_path, test)


def test_heartbeat_through_tick_loop(tmp_path: Path) -> None:
    async def test(env: Env) -> None:
        env.addon.tick_interval = 0.01
        await env.connected()
        env.clock.t += 300
        await until(lambda: env.addon.writer.buffer_size == 2)
        await env.addon.writer.commit()
        assert env.rows() == [("noord_2", 0, -100), ("noord_2", 300, -100)]

    run(tmp_path, test)


def test_unavailable_and_reconnect(tmp_path: Path) -> None:
    async def test(env: Env) -> None:
        await env.connected()
        await env.set("sensor.n_2", "unavailable", after=50)
        await until(lambda: env.addon.writer.buffer_size == 2)
        await env.set("sensor.n_2", "-0.80", after=50)
        await until(lambda: env.addon.writer.buffer_size == 3)
        env.clock.t += 50
        await env.ha.disconnect_clients()
        await until(lambda: env.addon.writer.buffer_size == 4)
        env.clock.t += 50
        await env.connected()
        await until(lambda: env.addon.writer.buffer_size == 5)
        await env.addon.writer.commit()
        assert env.rows() == [
            ("noord_2", 0, -100),
            ("noord_2", 50, None),
            ("noord_2", 100, -80),
            ("noord_2", 150, None),  # connection lost
            ("noord_2", 200, -80),  # unchanged since before the loss: starts at reconnect
        ]

    run(tmp_path, test)


def test_backup_pause_resume_with_buffer(tmp_path: Path) -> None:
    async def test(env: Env) -> None:
        await env.connected()
        assert (await env.client.post("/internal/backup/pause")).status == 200
        assert env.rows() == [("noord_2", 0, -100)]
        await env.set("sensor.n_2", "0.50", after=100)
        await until(lambda: env.addon.writer.buffer_size == 1)
        assert not await env.addon.writer.commit()
        assert (await env.status())["paused"] is True
        assert len(env.rows()) == 1
        assert (await env.client.post("/internal/backup/resume")).status == 200
        assert env.rows() == [("noord_2", 0, -100), ("noord_2", 100, 50)]

    run(tmp_path, test)


def test_health_states_published(tmp_path: Path) -> None:
    async def test(env: Env) -> None:
        await env.connected()
        await until(lambda: "sensor.wijv_frost_db_size" in env.ha.states)
        assert env.ha.states["sensor.wijv_frost_status"]["state"] == "ok"
        assert env.ha.states["sensor.wijv_frost_last_write"]["state"] == "unknown"
        size = env.ha.states["sensor.wijv_frost_db_size"]
        assert size["attributes"]["unit_of_measurement"] == "MB"
        # all notification types are dismissed on connect (none active)
        dismissed = {c.service_data["notification_id"] for c in env.ha.service_calls}
        assert len(dismissed) == 5

    run(tmp_path, test)


def test_config_invalid_notification_created_and_dismissed(tmp_path: Path) -> None:
    async def test(env: Env) -> None:
        await env.connected()
        health = env.addon.health
        assert health is not None
        path = env.addon.settings.config_dir / "meetpunten.json"
        good = path.read_text("utf-8")
        path.write_text("{ broken", encoding="utf-8")
        await env.addon.config.check_changes()
        await health.update()
        assert "wijv_frost_config_invalid" in env.ha.notifications
        assert "meetpunten.json" in env.ha.notifications["wijv_frost_config_invalid"]["message"]
        status = await env.status()
        assert status["status"] == "error"
        assert "meetpunten" in status["config_errors"]
        path.write_text(good + " ", encoding="utf-8")
        await env.addon.config.check_changes()
        await health.update()
        assert "wijv_frost_config_invalid" not in env.ha.notifications
        assert (await env.status())["status"] == "ok"

    run(tmp_path, test)


def test_external_config_change_starts_and_ends_series(tmp_path: Path) -> None:
    async def test(env: Env) -> None:
        await env.connected()
        path = env.addon.settings.config_dir / "meetpunten.json"
        new = [meetpunt("noord_2", "sensor.n_2", enabled=False), meetpunt("zuid_2", "sensor.z_2")]
        env.clock.t += 30
        path.write_text(json.dumps({"version": 1, "meetpunten": new}), encoding="utf-8")
        assert await env.addon.config.check_changes()
        await env.addon.writer.commit()
        assert env.rows() == [("noord_2", 0, -100), ("noord_2", 30, None), ("zuid_2", 30, 50)]

    run(tmp_path, test, initial={"sensor.n_2": "-1.00", "sensor.z_2": "0.50"})


def test_shutdown_writes_end_markers(tmp_path: Path) -> None:
    async def test(env: Env) -> None:
        await env.connected()
        env.clock.t += 42
        await env.addon.close()
        assert env.rows() == [("noord_2", 0, -100), ("noord_2", 42, None)]

    run(tmp_path, test)


def test_migration_failure_stops_collecting_but_serves_status(tmp_path: Path) -> None:
    broken = (*MIGRATIONS, ("NOT SQL",))

    async def test(env: Env) -> None:
        await env.connected()
        await until(lambda: "wijv_frost_migration_failed" in env.ha.notifications)
        status = await env.status()
        assert status["status"] == "error"
        assert status["collecting"] is False
        assert "Migration" in status["message"]
        await env.set("sensor.n_2", "5.00", after=100)
        await asyncio.sleep(0.05)
        assert env.addon.writer.buffer_size == 0
        assert env.ha.states["sensor.wijv_frost_status"]["state"] == "error"

    run(tmp_path, test, migrations=broken)


def test_decimals_changed_while_stopped_makes_file_invalid(tmp_path: Path) -> None:
    async def first(env: Env) -> None:
        await env.connected()
        await env.addon.writer.commit()

    async def second(env: Env) -> None:
        await env.connected()
        status = await env.status()
        assert status["status"] == "error"
        assert "decimals" in status["config_errors"]["meetpunten"][0]
        assert env.addon.collector.enabled_count == 0
        await until(lambda: "wijv_frost_config_invalid" in env.ha.notifications)

    run(tmp_path, first)
    # the file is edited while the add-on is stopped; the database still says 2 decimals
    run(tmp_path, second, meetpunten=[meetpunt("noord_2", "sensor.n_2", decimals=1)])
