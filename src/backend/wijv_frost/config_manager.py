"""Loads, validates, watches and atomically writes the config files (spec §3.6).

Per file the manager keeps the last valid version in memory and the SHA-256 of the file
as last read or written. An invalid file keeps the last valid version in use and records
an error; saves are refused until the file is fixed.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from wijv_frost.config_models import (
    ConfigModel,
    DashboardsFile,
    LinePanel,
    MeetpuntenFile,
    SettingsFile,
)

_LOGGER = logging.getLogger(__name__)

FileName = Literal["meetpunten", "dashboards", "settings"]
FILES: dict[FileName, type[ConfigModel]] = {
    "meetpunten": MeetpuntenFile,
    "dashboards": DashboardsFile,
    "settings": SettingsFile,
}
WATCH_INTERVAL = 10.0

DecimalsInUse = Callable[[], Awaitable[dict[str, int]]]
"""Decimals per meetpunt key that its data was written with."""
OnChange = Callable[[FileName, ConfigModel], Awaitable[None]]


class ConfigError(Exception):
    """Base class for refused saves."""


class ConfigConflictError(ConfigError):
    """The file on disk changed since the caller loaded it (HTTP 409)."""


class ConfigInvalidError(ConfigError):
    """The new content does not validate (HTTP 422)."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


class ConfigBrokenError(ConfigError):
    """The file on disk is invalid; saves are refused until it is fixed."""


def render(model: BaseModel) -> bytes:
    """Pretty-printed JSON, 2-space indent, key order of the model, trailing newline."""
    data = model.model_dump(mode="json", by_alias=True)
    return (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_atomic(path: Path, data: bytes) -> None:
    """Temp file in the same folder, fsync, rename over the target."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    with tmp.open("wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)


def _format_errors(err: ValidationError) -> list[str]:
    out = []
    for e in err.errors():
        loc = ".".join(str(p) for p in e["loc"])
        msg = str(e["msg"]).removeprefix("Value error, ")
        out.append(f"{loc}: {msg}" if loc else msg)
    return out


@dataclass
class _FileState:
    model: ConfigModel
    hash: str | None = None
    stat: tuple[int, int] | None = None
    error: list[str] | None = None


@dataclass
class _Snapshot:
    """File contents read in a worker thread."""

    data: bytes | None
    stat: tuple[int, int] | None


def _read(path: Path) -> _Snapshot:
    try:
        st = path.stat()
        return _Snapshot(path.read_bytes(), (st.st_mtime_ns, st.st_size))
    except FileNotFoundError:
        return _Snapshot(None, None)


def _stat(path: Path) -> tuple[int, int] | None:
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    return (st.st_mtime_ns, st.st_size)


@dataclass
class ConfigManager:
    config_dir: Path
    decimals_in_use: DecimalsInUse
    on_change: list[OnChange] = field(default_factory=list)
    _files: dict[FileName, _FileState] = field(default_factory=dict)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def path(self, name: FileName) -> Path:
        return self.config_dir / f"{name}.json"

    # ---------------------------------------------------------------- reading

    @property
    def meetpunten(self) -> MeetpuntenFile:
        model = self._files["meetpunten"].model
        assert isinstance(model, MeetpuntenFile)
        return model

    @property
    def dashboards(self) -> DashboardsFile:
        model = self._files["dashboards"].model
        assert isinstance(model, DashboardsFile)
        return model

    @property
    def settings(self) -> SettingsFile:
        model = self._files["settings"].model
        assert isinstance(model, SettingsFile)
        return model

    def hash(self, name: FileName) -> str | None:
        return self._files[name].hash

    @property
    def errors(self) -> dict[FileName, list[str]]:
        """Validation errors per invalid file."""
        return {n: s.error for n, s in self._files.items() if s.error}

    # ---------------------------------------------------------------- loading

    async def load_all(self) -> None:
        """Startup: create missing files with defaults, then load every file."""
        async with self._lock:
            for name, cls in FILES.items():
                path = self.path(name)
                if not await asyncio.to_thread(path.exists):
                    await asyncio.to_thread(write_atomic, path, render(cls()))
                    _LOGGER.info("Created %s with defaults", path.name)
                self._files.setdefault(name, _FileState(model=cls()))
                await self._load(name, notify=False)

    async def check_changes(self) -> bool:
        """Pick up external edits (mtime/size, then hash). Returns True if anything changed."""
        changed = False
        async with self._lock:
            for name in FILES:
                state = self._files[name]
                if await asyncio.to_thread(_stat, self.path(name)) != state.stat:
                    changed |= await self._load(name, notify=True)
        return changed

    async def watch(self, interval: float = WATCH_INTERVAL) -> None:
        while True:
            await asyncio.sleep(interval)
            try:
                await self.check_changes()
            except OSError as err:
                _LOGGER.warning("Checking config files failed: %s", err)

    async def _load(self, name: FileName, *, notify: bool) -> bool:
        state = self._files[name]
        snap = await asyncio.to_thread(_read, self.path(name))
        state.stat = snap.stat
        if snap.data is None:
            return self._set_error(name, ["file is missing"])
        digest = sha256(snap.data)
        if digest == state.hash and state.error is None:
            return False
        state.hash = digest
        try:
            raw: Any = json.loads(snap.data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as err:
            return self._set_error(name, [f"invalid JSON: {err}"])
        try:
            model = await self._validate(name, raw)
        except ConfigInvalidError as err:
            return self._set_error(name, err.errors)
        if state.error is not None:
            _LOGGER.info("%s.json is valid again", name)
        state.error = None
        state.model = model
        if notify:
            _LOGGER.info("Applied external change to %s.json", name)
            await self._notify(name, model)
        return True

    def _set_error(self, name: FileName, errors: list[str]) -> bool:
        state = self._files[name]
        if state.error != errors:
            _LOGGER.warning("%s.json is invalid, keeping the last valid version: %s", name, errors)
        state.error = errors
        return True

    async def _notify(self, name: FileName, model: ConfigModel) -> None:
        for callback in self.on_change:
            await callback(name, model)

    # ---------------------------------------------------------------- validation

    async def _validate(self, name: FileName, raw: Any) -> ConfigModel:
        try:
            model = FILES[name].model_validate(raw)
        except ValidationError as err:
            raise ConfigInvalidError(_format_errors(err)) from err
        if isinstance(model, MeetpuntenFile):
            await self._check_decimals_lock(model)
        elif isinstance(model, DashboardsFile):
            self._check_dashboard_units(model)
        return model

    async def _check_decimals_lock(self, new: MeetpuntenFile) -> None:
        """`decimals` cannot change once a meetpunt has data (checked against the DB)."""
        in_use = await self.decimals_in_use()
        locked = [m for m in new.meetpunten if m.key in in_use and in_use[m.key] != m.decimals]
        if locked:
            raise ConfigInvalidError(
                [
                    f"meetpunten.{m.key}.decimals: cannot change once the meetpunt has data "
                    f"(stored with {in_use[m.key]})"
                    for m in locked
                ]
            )

    def _check_dashboard_units(self, new: DashboardsFile) -> None:
        units = (
            {m.key: m.unit for m in self.meetpunten.meetpunten}
            if "meetpunten" in self._files
            else {}
        )
        errors = []
        for d in new.dashboards:
            for p in d.panels:
                if isinstance(p, LinePanel):
                    found = {units[s.key] for s in p.sensors if s.key in units}
                    if len(found) > 1:
                        errors.append(f"dashboards.{d.id}.{p.id}: sensors have different units")
        if errors:
            raise ConfigInvalidError(errors)

    # ---------------------------------------------------------------- writing

    async def save(self, name: FileName, raw: Any, base_hash: str | None) -> str:
        """Validate and write a file; returns the new hash.

        Raises ConfigConflictError if the file on disk is not the version the caller loaded,
        ConfigBrokenError if the file on disk is invalid, ConfigInvalidError for validation errors.
        """
        async with self._lock:
            snap = await asyncio.to_thread(_read, self.path(name))
            disk_hash = sha256(snap.data) if snap.data is not None else None
            state = self._files[name]
            if disk_hash != state.hash:
                # An external edit not seen yet: pick it up first.
                await self._load(name, notify=True)
            if state.error is not None:
                raise ConfigBrokenError(f"{name}.json is invalid on disk")
            if base_hash != state.hash:
                raise ConfigConflictError(f"{name}.json changed since it was loaded")
            model = await self._validate(name, raw)
            data = render(model)
            await asyncio.to_thread(write_atomic, self.path(name), data)
            state.model = model
            state.hash = sha256(data)
            state.stat = await asyncio.to_thread(_stat, self.path(name))
            await self._notify(name, model)
            return state.hash
