"""Config manager: defaults, atomic write, hashes, conflicts, external changes (spec §3.6)."""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest

from tests.backend.test_config_models import SPEC_EXAMPLE
from wijv_frost.config_manager import (
    ConfigBrokenError,
    ConfigConflictError,
    ConfigInvalidError,
    ConfigManager,
    FileName,
    sha256,
)
from wijv_frost.config_models import ConfigModel, MeetpuntenFile


class Harness:
    def __init__(self, tmp_path: Path) -> None:
        self.dir = tmp_path / "config"
        self.in_use: dict[str, int] = {}
        self.changes: list[tuple[FileName, ConfigModel]] = []

        async def decimals_in_use() -> dict[str, int]:
            return self.in_use

        async def on_change(name: FileName, model: ConfigModel) -> None:
            self.changes.append((name, model))

        self.manager = ConfigManager(self.dir, decimals_in_use, [on_change])

    def write(self, name: str, data: Any) -> None:
        path = self.dir / f"{name}.json"
        text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
        path.write_text(text, encoding="utf-8")
        # make sure the watcher sees a new mtime even on coarse file systems
        st = path.stat()
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))


def run(test: Callable[[Harness], Awaitable[None]], tmp_path: Path) -> None:
    asyncio.run(test(Harness(tmp_path)))


def test_creates_missing_files_with_defaults(tmp_path: Path) -> None:
    async def test(h: Harness) -> None:
        await h.manager.load_all()
        assert json.loads((h.dir / "meetpunten.json").read_text("utf-8")) == {
            "version": 1,
            "meetpunten": [],
        }
        assert json.loads((h.dir / "dashboards.json").read_text("utf-8")) == {
            "version": 1,
            "default": None,
            "dashboards": [],
        }
        settings = json.loads((h.dir / "settings.json").read_text("utf-8"))
        assert list(settings) == ["version", "seasons", "presets"]
        assert settings["seasons"] == []
        units = [p["unit"] for p in settings["presets"]]
        assert units[0] == "°C" and units[-1] is None and len(units) == 12
        assert h.manager.errors == {}
        data = (h.dir / "settings.json").read_bytes()
        assert h.manager.hash("settings") == sha256(data)
        assert b"\r\n" not in data and data.endswith(b"\n")

    run(test, tmp_path)


def test_existing_file_is_loaded(tmp_path: Path) -> None:
    async def test(h: Harness) -> None:
        h.dir.mkdir()
        h.write("meetpunten", SPEC_EXAMPLE)
        await h.manager.load_all()
        assert h.manager.meetpunten.meetpunten[0].key == "noord_2"
        assert h.changes == []  # startup load does not notify

    run(test, tmp_path)


def test_save_writes_atomically_and_checks_base_hash(tmp_path: Path) -> None:
    async def test(h: Harness) -> None:
        await h.manager.load_all()
        base = h.manager.hash("meetpunten")
        new_hash = await h.manager.save("meetpunten", SPEC_EXAMPLE, base)
        disk = (h.dir / "meetpunten.json").read_bytes()
        assert sha256(disk) == new_hash
        assert json.loads(disk) == SPEC_EXAMPLE
        assert not list(h.dir.glob(".*.tmp"))
        assert h.changes[-1][0] == "meetpunten"
        with pytest.raises(ConfigConflictError):
            await h.manager.save("meetpunten", SPEC_EXAMPLE, base)

    run(test, tmp_path)


def test_save_after_external_edit_is_a_conflict(tmp_path: Path) -> None:
    async def test(h: Harness) -> None:
        await h.manager.load_all()
        base = h.manager.hash("meetpunten")
        h.write("meetpunten", SPEC_EXAMPLE)
        with pytest.raises(ConfigConflictError):
            await h.manager.save("meetpunten", {"version": 1, "meetpunten": []}, base)
        # the external edit was picked up on the way
        assert h.manager.meetpunten.meetpunten[0].key == "noord_2"

    run(test, tmp_path)


def test_save_with_validation_errors_is_refused(tmp_path: Path) -> None:
    async def test(h: Harness) -> None:
        await h.manager.load_all()
        base = h.manager.hash("settings")
        bad = {"version": 1, "seasons": [{"name": "", "start": "2026-01-01", "end": "x"}]}
        with pytest.raises(ConfigInvalidError) as err:
            await h.manager.save("settings", bad, base)
        assert any(e.startswith("seasons.0.name") for e in err.value.errors)
        assert h.manager.hash("settings") == base

    run(test, tmp_path)


def test_external_change_is_picked_up(tmp_path: Path) -> None:
    async def test(h: Harness) -> None:
        await h.manager.load_all()
        assert await h.manager.check_changes() is False
        h.write("meetpunten", SPEC_EXAMPLE)
        assert await h.manager.check_changes() is True
        assert h.manager.meetpunten.meetpunten[0].key == "noord_2"
        assert h.changes and isinstance(h.changes[-1][1], MeetpuntenFile)

    run(test, tmp_path)


def test_invalid_file_keeps_last_valid_and_refuses_saves(tmp_path: Path) -> None:
    async def test(h: Harness) -> None:
        h.dir.mkdir()
        h.write("meetpunten", SPEC_EXAMPLE)
        await h.manager.load_all()
        h.write("meetpunten", "{ not json")
        await h.manager.check_changes()
        assert "meetpunten" in h.manager.errors
        assert h.manager.meetpunten.meetpunten[0].key == "noord_2"
        with pytest.raises(ConfigBrokenError):
            await h.manager.save("meetpunten", SPEC_EXAMPLE, h.manager.hash("meetpunten"))
        # fixing the file clears the error
        h.write("meetpunten", {"version": 1, "meetpunten": []})
        await h.manager.check_changes()
        assert h.manager.errors == {}
        assert h.manager.meetpunten.meetpunten == []

    run(test, tmp_path)


def test_invalid_file_at_startup_uses_empty_config(tmp_path: Path) -> None:
    async def test(h: Harness) -> None:
        h.dir.mkdir()
        h.write("meetpunten", {"version": 1, "meetpunten": [{"key": "X"}]})
        await h.manager.load_all()
        assert h.manager.meetpunten.meetpunten == []
        assert h.manager.errors["meetpunten"]
        # the invalid file is left as it is
        assert '"X"' in (h.dir / "meetpunten.json").read_text("utf-8")

    run(test, tmp_path)


def test_decimals_locked_once_data_exists(tmp_path: Path) -> None:
    async def test(h: Harness) -> None:
        h.dir.mkdir()
        h.write("meetpunten", SPEC_EXAMPLE)
        await h.manager.load_all()
        changed = json.loads(json.dumps(SPEC_EXAMPLE))
        changed["meetpunten"][0]["decimals"] = 1
        h.in_use = {"noord_2": 2}
        with pytest.raises(ConfigInvalidError, match="decimals"):
            await h.manager.save("meetpunten", changed, h.manager.hash("meetpunten"))
        # a hand edit makes the file invalid
        h.write("meetpunten", changed)
        await h.manager.check_changes()
        assert "decimals" in h.manager.errors["meetpunten"][0]
        assert h.manager.meetpunten.meetpunten[0].decimals == 2
        # without data the change is allowed
        h.in_use = {}
        await h.manager.check_changes()  # unchanged file: still invalid until edited again
        h.write("meetpunten", changed)
        await h.manager.check_changes()
        assert h.manager.meetpunten.meetpunten[0].decimals == 1

    run(test, tmp_path)


def test_line_panel_sensors_need_same_unit(tmp_path: Path) -> None:
    async def test(h: Harness) -> None:
        h.dir.mkdir()
        humid = json.loads(json.dumps(SPEC_EXAMPLE["meetpunten"][0]))
        humid.update(key="vocht", unit="%", entities=[], bands=[])
        h.write("meetpunten", {"version": 1, "meetpunten": [SPEC_EXAMPLE["meetpunten"][0], humid]})
        await h.manager.load_all()
        panel = {
            "id": "p1",
            "type": "line",
            "sensors": [{"key": "noord_2"}, {"key": "vocht"}, {"key": "removed_one"}],
        }
        dash = {"version": 1, "dashboards": [{"id": "d", "name": "D", "panels": [panel]}]}
        with pytest.raises(ConfigInvalidError, match="different units"):
            await h.manager.save("dashboards", dash, h.manager.hash("dashboards"))
        panel["sensors"] = [{"key": "noord_2"}, {"key": "removed_one"}]
        await h.manager.save("dashboards", dash, h.manager.hash("dashboards"))

    run(test, tmp_path)


def test_decimals_lock_checked_against_stored_decimals_at_startup(tmp_path: Path) -> None:
    async def test(h: Harness) -> None:
        h.dir.mkdir()
        h.write("meetpunten", SPEC_EXAMPLE)  # decimals 2
        h.in_use = {"noord_2": 1}  # the data was stored with 1 decimal
        await h.manager.load_all()
        assert "stored with 1" in h.manager.errors["meetpunten"][0]
        assert h.manager.meetpunten.meetpunten == []

    run(test, tmp_path)
