"""Health in Home Assistant (spec §6.6): health sensors and persistent notifications.

The runtime describes its problems as a `HealthReport`; this module turns that into
HA states (once per minute and after every (re)connect) and creates or dismisses the
persistent notifications when they change.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Literal

from wijv_frost import messages
from wijv_frost.ha_client import HAClient, HAError
from wijv_frost.timeutil import format_iso

_LOGGER = logging.getLogger(__name__)

PUBLISH_INTERVAL = 60.0
CHECK_INTERVAL = 5.0

NotificationId = Literal[
    "wijv_frost_write_error",
    "wijv_frost_buffer_overflow",
    "wijv_frost_config_invalid",
    "wijv_frost_migration_failed",
    "wijv_frost_backup_timeout",
]
ALL_NOTIFICATIONS: tuple[NotificationId, ...] = (
    "wijv_frost_write_error",
    "wijv_frost_buffer_overflow",
    "wijv_frost_config_invalid",
    "wijv_frost_migration_failed",
    "wijv_frost_backup_timeout",
)


@dataclass(frozen=True)
class HealthReport:
    status: Literal["ok", "error"]
    message: str
    last_commit: int | None
    db_size: int
    notifications: dict[NotificationId, str] = field(default_factory=dict)
    """Active notifications with their (Dutch) message."""


ReportFn = Callable[[], Awaitable[HealthReport]]


def sensor_states(report: HealthReport) -> dict[str, tuple[str, dict[str, object]]]:
    """Entity id → (state, attributes) of the three health sensors."""
    names = messages.SENSOR_NAMES
    return {
        "sensor.wijv_frost_status": (
            report.status,
            {
                "friendly_name": names["sensor.wijv_frost_status"],
                "message": report.message,
                "icon": "mdi:chart-line",
            },
        ),
        "sensor.wijv_frost_last_write": (
            format_iso(report.last_commit) if report.last_commit is not None else "unknown",
            {
                "friendly_name": names["sensor.wijv_frost_last_write"],
                "device_class": "timestamp",
            },
        ),
        "sensor.wijv_frost_db_size": (
            f"{report.db_size / 1_000_000:.1f}",
            {
                "friendly_name": names["sensor.wijv_frost_db_size"],
                "unit_of_measurement": "MB",
                "device_class": "data_size",
                "state_class": "measurement",
            },
        ),
    }


class Health:
    def __init__(self, client: HAClient, report: ReportFn) -> None:
        self._client = client
        self._report = report
        self._shown: dict[NotificationId, str] | None = None
        """Notifications as last sent to HA; None = unknown (sync everything)."""
        self._publish_due = 0.0
        self._lock = asyncio.Lock()

    async def on_connected(self) -> None:
        """After every (re)connect: HA may have restarted, so send everything again."""
        self._shown = None
        self._publish_due = 0.0
        await self.update()

    async def run(self, interval: float = CHECK_INTERVAL) -> None:
        while True:
            await asyncio.sleep(interval)
            try:
                await self.update()
            except HAError as err:
                _LOGGER.debug("Health update failed: %s", err)

    async def update(self) -> None:
        if not self._client.connected:
            return
        async with self._lock:
            report = await self._report()
            await self._sync_notifications(report.notifications)
            loop = asyncio.get_running_loop()
            if loop.time() >= self._publish_due:
                for entity_id, (state, attributes) in sensor_states(report).items():
                    await self._client.post_state(entity_id, state, attributes)
                self._publish_due = loop.time() + PUBLISH_INTERVAL

    async def _sync_notifications(self, wanted: dict[NotificationId, str]) -> None:
        shown = self._shown
        for nid in ALL_NOTIFICATIONS:
            text = wanted.get(nid)
            before = shown.get(nid) if shown is not None else None
            if text is not None and text != before:
                await self._client.call_service(
                    "persistent_notification",
                    "create",
                    {"notification_id": nid, "title": messages.NOTIFICATION_TITLE, "message": text},
                )
            elif text is None and (shown is None or nid in shown):
                await self._client.call_service(
                    "persistent_notification", "dismiss", {"notification_id": nid}
                )
        self._shown = dict(wanted)
