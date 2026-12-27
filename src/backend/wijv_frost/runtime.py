"""The running add-on: wires the components together (spec §2.1, §2.5, §2.6).

Startup: `open()` runs steps 1-2 (database + migrations, config files); the caller then
starts the web server; `start()` runs steps 3-5 (writer, health, HA connection, startup
log line). Shutdown: `close()` writes end markers, commits the buffer and closes the DB.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Coroutine, Sequence
from typing import Any

import aiohttp

from wijv_frost import db, messages
from wijv_frost.collector import Collector
from wijv_frost.config_manager import ConfigManager, FileName
from wijv_frost.config_models import ConfigModel, MeetpuntenFile, SettingsFile
from wijv_frost.ha_client import HAClient, HAError, JsonDict
from wijv_frost.ha_history import HaHistory
from wijv_frost.health import Health, HealthReport, NotificationId
from wijv_frost.importer import Importer
from wijv_frost.meetpunt_ops import registry_created
from wijv_frost.migrations import MIGRATIONS, Migration
from wijv_frost.rollup import RollupJob
from wijv_frost.settings import Settings
from wijv_frost.timeutil import Clock, system_clock
from wijv_frost.version import __version__
from wijv_frost.writer import Writer

_LOGGER = logging.getLogger("wijv_frost")

TICK_INTERVAL = 1.0
REGISTRY_CACHE = 60
"""Seconds the entity registry (`created_at` per entity) is cached."""


class AddOn:
    def __init__(
        self,
        settings: Settings,
        *,
        clock: Clock = system_clock,
        migrations: Sequence[Migration] = MIGRATIONS,
    ) -> None:
        self.settings = settings
        self.clock = clock
        self._migrations = migrations
        self.database = db.Database(settings.data_dir / "wijv.db")
        self.reader = db.ReadPool(settings.data_dir / "wijv.db")
        self.writer = Writer(self.database, clock)
        self.rollup = RollupJob(
            self.database,
            self.writer.lock,
            lambda: self.writer.paused,
            lambda: self.writer.last_commit,
            lambda: self.time_zone,
            self.gaps,
            clock,
        )
        self.collector = Collector(self.writer.add)
        self.config = ConfigManager(settings.config_dir, self._decimals_in_use, [self._on_config])
        self.importer = Importer(
            settings.config_dir,
            self.database,
            self.reader,
            self.writer,
            self.config,
            clock,
            self._spawn,
        )
        self.ha_history = HaHistory(
            self.importer,
            self.database,
            self.reader,
            self.writer,
            self.config,
            clock,
            lambda: self.ha,
            self._spawn,
        )
        self.migration_error: str | None = None
        self.time_zone: str | None = None
        self.tick_interval = TICK_INTERVAL
        self._session: aiohttp.ClientSession | None = None
        self.ha: HAClient | None = None
        self.health: Health | None = None
        self._tasks: list[asyncio.Task[None]] = []
        self._registry: tuple[int, dict[str, int]] | None = None

    @property
    def collecting(self) -> bool:
        return self.migration_error is None

    # ------------------------------------------------------------------ startup

    async def open(self) -> None:
        """Steps 1-2: database and migrations, then the config files."""
        try:
            await self.database.run(lambda conn: db.migrate(conn, self._migrations))
            last = await self.database.run(db.last_samples)
            self.writer.stored_decimals = await self.database.run(db.stored_decimals)
        except (db.MigrationError, OSError) as err:
            self.migration_error = str(err)
            _LOGGER.error("Database migration failed, not collecting: %s", err)
        else:
            self.collector.last_ts = {key: s.ts for key, s in last.items()}
            self.writer.keys_with_data = set(last)
            await self.rollup.load()
            await self.importer.load()
        await self.config.load_all()
        self.collector.presets = self.config.settings.presets
        if self.collecting:
            self.collector.apply_config(self.config.meetpunten, self.clock())

    async def start(self) -> None:
        """Steps 3-5: writer, health, HA connection; then the startup log line."""
        self._session = aiohttp.ClientSession()
        self.ha = HAClient(self.settings.ha_url, self.settings.ha_token, self._session, self)
        self.health = Health(self.ha, self.report)
        if self.collecting:
            self._spawn(self.writer.run())
            self._spawn(self.rollup.run())
            self._spawn(self._tick_loop())
        self._spawn(self.config.watch())
        self._spawn(self.health.run())
        self._spawn(self.ha.run())
        size = await self.database.size()
        _LOGGER.info(
            "WIJV FROST %s started: %d meetpunten enabled, database %.1f MB",
            __version__,
            self.collector.enabled_count,
            size / 1_000_000,
        )

    def _spawn(self, coro: Coroutine[Any, Any, None]) -> None:
        self._tasks.append(asyncio.create_task(coro))

    async def _tick_loop(self) -> None:
        while True:
            await asyncio.sleep(self.tick_interval)
            self.collector.tick(self.clock())

    # ------------------------------------------------------------------ shutdown

    async def close(self) -> None:
        """End every active series, commit the buffer, close the DB (spec §2.6)."""
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._tasks.clear()
        if self.collecting:
            self.collector.stop(self.clock())
            await self.writer.close()
        if self.ha is not None:
            await self.ha.close()
        if self._session is not None:
            await self._session.close()
        await self.reader.close()
        await self.database.close()
        _LOGGER.info("WIJV FROST stopped")

    # ------------------------------------------------------------------ HA handler

    async def on_connected(self, client: HAClient) -> None:
        config = await client.get_config()
        tz = config.get("time_zone")
        self.time_zone = tz if isinstance(tz, str) else None
        if self.collecting:
            await client.subscribe("state_changed")
            states = await client.get_states()
            self.collector.on_connect(states, self.clock())
        if self.health is not None:
            await self.health.on_connected()

    def on_event(self, event: JsonDict) -> None:
        if not self.collecting or event.get("event_type") != "state_changed":
            return
        data = event.get("data") or {}
        entity_id = data.get("entity_id")
        if isinstance(entity_id, str):
            new_state = data.get("new_state")
            self.collector.on_state(
                entity_id, new_state if isinstance(new_state, dict) else None, self.clock()
            )

    def on_disconnected(self) -> None:
        if self.collecting:
            self.collector.on_disconnect(self.clock())

    async def entity_created(self) -> dict[str, int]:
        """Registry `created_at` per entity; empty when HA is not reachable (cached 60 s)."""
        now = self.clock()
        if self._registry is not None and now - self._registry[0] < REGISTRY_CACHE:
            return self._registry[1]
        if self.ha is None or not self.ha.connected:
            return {}
        try:
            created = registry_created(await self.ha.entity_registry())
        except HAError as err:
            _LOGGER.debug("Reading the entity registry failed: %s", err)
            return {}
        self._registry = (now, created)
        return created

    # ------------------------------------------------------------------ config

    def gaps(self) -> dict[str, int]:
        """gap_after per meetpunt key in the config."""
        return {m.key: m.gap_after for m in self.config.meetpunten.meetpunten}

    async def _decimals_in_use(self) -> dict[str, int]:
        return self.writer.decimals_in_use()

    async def _on_config(self, name: FileName, model: ConfigModel) -> None:
        if name == "meetpunten" and isinstance(model, MeetpuntenFile) and self.collecting:
            self.collector.apply_config(model, self.clock())
        elif name == "settings" and isinstance(model, SettingsFile):
            self.collector.apply_presets(model.presets)

    # ------------------------------------------------------------------ status

    async def report(self) -> HealthReport:
        notes: dict[NotificationId, str] = {}
        problems: list[str] = []
        if self.migration_error is not None:
            notes["wijv_frost_migration_failed"] = messages.NOTIFICATIONS[
                "wijv_frost_migration_failed"
            ].format(error=self.migration_error)
            problems.append(messages.STATUS_MIGRATION_FAILED.format(error=self.migration_error))
        if self.writer.failing_since is not None:
            problems.append(messages.STATUS_WRITE_FAILING)
        if self.writer.write_error:
            notes["wijv_frost_write_error"] = messages.NOTIFICATIONS["wijv_frost_write_error"]
        if self.writer.dropped:
            notes["wijv_frost_buffer_overflow"] = messages.NOTIFICATIONS[
                "wijv_frost_buffer_overflow"
            ]
        if self.writer.backup_timed_out:
            notes["wijv_frost_backup_timeout"] = messages.NOTIFICATIONS["wijv_frost_backup_timeout"]
        errors = self.config.errors
        if errors:
            files = ", ".join(f"{name}.json" for name in errors)
            notes["wijv_frost_config_invalid"] = messages.NOTIFICATIONS[
                "wijv_frost_config_invalid"
            ].format(files=files)
            problems.append(messages.STATUS_CONFIG_INVALID.format(files=files))
        return HealthReport(
            status="error" if problems else "ok",
            message="; ".join(problems) or messages.STATUS_OK,
            last_commit=self.writer.last_commit,
            db_size=await self.database.size(),
            notifications=notes,
        )

    async def status(self) -> dict[str, Any]:
        """Body of `GET /api/status`."""
        report = await self.report()
        return {
            "status": report.status,
            "message": report.message,
            "version": __version__,
            "ha_connected": self.ha is not None and self.ha.connected,
            "time_zone": self.time_zone,
            "collecting": self.collecting,
            "last_commit": self.writer.last_commit,
            "buffer_size": self.writer.buffer_size,
            "paused": self.writer.paused,
            "db_size": report.db_size,
            "ignored": dict(sorted(self.collector.ignored.items())),
            "config_errors": dict(self.config.errors),
            "rollup_lag": self.rollup.lag,
            "import": self.importer.status(),
        }
