"""Health sensors and notifications (spec §6.6)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from tests.backend.helpers import make_settings
from wijv_frost.health import Health, HealthReport, NotificationId, sensor_states
from wijv_frost.runtime import AddOn

T0 = 1_767_225_600


class StubClient:
    connected = True

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.posted: list[str] = []

    async def call_service(self, domain: str, service: str, data: dict[str, Any]) -> None:
        self.calls.append((service, str(data["notification_id"])))

    async def post_state(self, entity_id: str, state: str, attributes: dict[str, Any]) -> None:
        self.posted.append(entity_id)


def test_sensor_states() -> None:
    states = sensor_states(HealthReport("ok", "Alles werkt", T0, 12_345_678))
    assert states["sensor.wijv_frost_status"][0] == "ok"
    assert states["sensor.wijv_frost_status"][1]["message"] == "Alles werkt"
    assert states["sensor.wijv_frost_last_write"][0] == "2026-01-01T00:00:00Z"
    assert states["sensor.wijv_frost_db_size"][0] == "12.3"


def test_notifications_only_sent_on_change() -> None:
    async def main() -> None:
        client = StubClient()
        wanted: dict[NotificationId, str] = {}

        async def report() -> HealthReport:
            return HealthReport("ok", "", None, 0, dict(wanted))

        health = Health(client, report)  # type: ignore[arg-type]  # duck-typed stub
        await health.on_connected()
        assert len(client.calls) == 5 and all(c[0] == "dismiss" for c in client.calls)
        assert len(client.posted) == 3
        client.calls.clear()
        await health.update()
        assert client.calls == []
        assert len(client.posted) == 3  # states only once per minute
        wanted["wijv_frost_write_error"] = "x"
        await health.update()
        await health.update()
        assert client.calls == [("create", "wijv_frost_write_error")]
        wanted["wijv_frost_write_error"] = "y"  # changed text: created again
        await health.update()
        del wanted["wijv_frost_write_error"]
        await health.update()
        assert client.calls[1:] == [
            ("create", "wijv_frost_write_error"),
            ("dismiss", "wijv_frost_write_error"),
        ]

    asyncio.run(main())


def test_report_maps_writer_state_to_notifications(tmp_path: Path) -> None:
    async def main() -> None:
        clock = [T0]
        addon = AddOn(make_settings(tmp_path), clock=lambda: clock[0])
        await addon.open()
        try:
            assert (await addon.report()).status == "ok"
            addon.writer.failing_since = T0
            report = await addon.report()
            assert report.status == "error" and report.notifications == {}
            clock[0] += 600
            addon.writer.dropped = 3
            addon.writer.backup_timed_out = True
            report = await addon.report()
            assert set(report.notifications) == {
                "wijv_frost_write_error",
                "wijv_frost_buffer_overflow",
                "wijv_frost_backup_timeout",
            }
        finally:
            await addon.close()

    asyncio.run(main())
