"""The entry point's startup and shutdown (spec §2.5, §2.6) against the fake HA."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import socket
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import aiohttp

from tests.backend.helpers import make_settings, until
from tools.fake_ha import FakeHA
from wijv_frost.__main__ import serve

TOKEN = "main-token"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_serve_starts_collects_and_stops_cleanly(tmp_path: Path) -> None:
    async def main() -> None:
        ha = FakeHA(token=TOKEN)
        await ha.set_state(
            "sensor.n_2",
            "-1.25",
            {"unit_of_measurement": "°C"},
            last_changed=datetime.now(UTC) - timedelta(minutes=1),
        )
        url = await ha.start(port=0)
        port = free_port()
        settings = dataclasses.replace(
            make_settings(tmp_path, ha_url=url, ha_token=TOKEN), port=port
        )
        settings.config_dir.mkdir(parents=True)
        meetpunt = {
            "key": "noord_2",
            "name": "Noord 2",
            "entities": [
                {"entity_id": "sensor.n_2", "from": "2025-01-01T00:00:00Z", "source": "live"}
            ],
            "unit": "°C",
            "decimals": 2,
            "deadband": 0.1,
            "min_interval": 60,
            "max_interval": 300,
        }
        (settings.config_dir / "meetpunten.json").write_text(
            json.dumps({"version": 1, "meetpunten": [meetpunt]}), encoding="utf-8"
        )
        stop = asyncio.Event()
        task = asyncio.create_task(serve(settings, stop))
        try:
            async with aiohttp.ClientSession() as session:
                body: dict[str, object] = {}

                async def poll() -> None:
                    nonlocal body
                    try:
                        async with session.get(f"http://127.0.0.1:{port}/api/status") as resp:
                            body = await resp.json()
                    except aiohttp.ClientError:
                        body = {}

                for _ in range(200):
                    await poll()
                    if body.get("ha_connected"):
                        break
                    await asyncio.sleep(0.02)
                assert body["status"] == "ok"
                assert body["ha_connected"] is True
                assert body["buffer_size"] == 1
            await until(lambda: "sensor.wijv_frost_status" in ha.states)
        finally:
            stop.set()
            await asyncio.wait_for(task, 10)
            await ha.stop()

        conn = sqlite3.connect(settings.data_dir / "wijv.db")
        try:
            values = [v for (v,) in conn.execute("SELECT value FROM samples ORDER BY ts")]
        finally:
            conn.close()
        assert values == [-125, None]  # the first value, then the end marker of the shutdown

    asyncio.run(main())
