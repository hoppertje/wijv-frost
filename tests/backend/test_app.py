"""Web app: access rules (spec §5.1), /api/status, backup hooks, static frontend."""

from __future__ import annotations

import asyncio
import tomllib
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
from aiohttp.test_utils import TestClient, TestServer

from tests.backend.helpers import make_settings
from tools.check_version import ROOT
from wijv_frost.app import client_allowed, create_app
from wijv_frost.runtime import AddOn
from wijv_frost.settings import Settings
from wijv_frost.version import __version__

Test = Callable[[TestClient[Any, Any], AddOn], Awaitable[None]]


def run(settings: Settings, test: Test) -> None:
    async def main() -> None:
        addon = AddOn(settings)
        await addon.open()
        try:
            async with TestClient(TestServer(create_app(addon))) as client:
                await test(client, addon)
        finally:
            await addon.close()

    asyncio.run(main())


@pytest.mark.parametrize(
    ("path", "remote", "allow_any", "allowed"),
    [
        ("/api/status", "172.30.32.2", False, True),
        ("/", "172.30.32.2", False, True),
        ("/api/status", "172.30.32.3", False, False),
        ("/api/status", "127.0.0.1", False, False),
        ("/api/status", "192.168.1.5", True, True),
        ("/internal/backup/pause", "127.0.0.1", False, True),
        ("/internal/backup/pause", "::1", False, True),
        ("/internal/backup/pause", "172.30.32.2", False, False),
        ("/internal/backup/pause", "192.168.1.5", True, False),
        ("/api/status", None, False, False),
    ],
)
def test_client_allowed(path: str, remote: str | None, allow_any: bool, allowed: bool) -> None:
    assert client_allowed(path, remote, allow_any) is allowed


def test_status_reports_fields(tmp_path: Path) -> None:
    async def test(client: TestClient[Any, Any], addon: AddOn) -> None:
        resp = await client.get("/api/status")
        assert resp.status == 200
        body = await resp.json()
        assert body["status"] == "ok"
        assert body["version"] == __version__
        assert body["ha_connected"] is False
        assert body["collecting"] is True
        assert body["buffer_size"] == 0
        assert body["paused"] is False
        assert body["db_size"] > 0
        assert body["ignored"] == {} and body["config_errors"] == {}
        assert set(body) >= {"time_zone", "last_commit", "message"}

    run(make_settings(tmp_path), test)


def test_api_refused_outside_ingress(tmp_path: Path) -> None:
    async def test(client: TestClient[Any, Any], addon: AddOn) -> None:
        resp = await client.get("/api/status")
        assert resp.status == 403
        assert (await resp.json())["error"] == "forbidden"
        # the backup hooks come from localhost, as the test client does
        assert (await client.post("/internal/backup/pause")).status == 200
        assert (await client.post("/internal/backup/resume")).status == 200

    run(make_settings(tmp_path, allow_any_client=False), test)


def test_backup_hooks_pause_and_resume(tmp_path: Path) -> None:
    async def test(client: TestClient[Any, Any], addon: AddOn) -> None:
        resp = await client.post("/internal/backup/pause")
        assert await resp.json() == {"paused": True}
        assert (await (await client.get("/api/status")).json())["paused"] is True
        resp = await client.post("/internal/backup/resume")
        assert await resp.json() == {"paused": False}
        assert addon.writer.paused is False

    run(make_settings(tmp_path), test)


def test_version_matches_pyproject() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert __version__ == pyproject["project"]["version"]


def test_serves_built_frontend(tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>wijv</html>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")

    async def test(client: TestClient[Any, Any], addon: AddOn) -> None:
        index = await client.get("/")
        assert index.status == 200
        assert "wijv" in await index.text()
        asset = await client.get("/assets/app.js")
        assert asset.status == 200

    run(make_settings(tmp_path, frontend_dir=dist), test)


def test_series_and_config_endpoints_smoke(tmp_path: Path) -> None:
    async def test(client: TestClient[Any, Any], addon: AddOn) -> None:
        resp = await client.get("/api/series?sensors=x&from=10&to=5")
        assert resp.status == 400 and (await resp.json())["error"] == "bad_request"
        resp = await client.get("/api/series?sensors=x&from=0&to=10")
        assert resp.status == 400 and (await resp.json())["error"] == "unknown_sensor"
        for query, code in [
            ("sensors=x&from=0&to=10&bucket=7", "bad_request"),
            ("sensors=x&from=0&to=100000000&bucket=raw", "too_large"),
            ("sensors=x&from=0&to=10&bucket=raw", "unknown_sensor"),
        ]:
            resp = await client.get(f"/api/export.csv?{query}")
            assert resp.status == 400 and (await resp.json())["error"] == code
        body = await (await client.get("/api/meetpunten")).json()
        assert body["config"]["meetpunten"] == [] and body["has_data"] == {}
        resp = await client.put("/api/settings", json={"base_hash": "old", "config": {}})
        assert resp.status == 409
        current = await (await client.get("/api/settings")).json()
        new = {"version": 1, "seasons": [{"name": "S", "start": "2025-11-01", "end": "2025-10-01"}]}
        resp = await client.put("/api/settings", json={"base_hash": current["hash"], "config": new})
        assert resp.status == 422 and (await resp.json())["errors"]

    run(make_settings(tmp_path), test)
