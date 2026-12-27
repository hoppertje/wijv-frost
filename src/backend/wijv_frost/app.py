"""aiohttp web application: REST API, internal backup hooks and the static frontend."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Awaitable, Callable
from functools import partial
from pathlib import Path
from typing import Any

from aiohttp import web
from pydantic import ValidationError

from wijv_frost import export, meetpunt_ops, messages
from wijv_frost.config_manager import (
    ConfigBrokenError,
    ConfigConflictError,
    ConfigInvalidError,
    FileName,
)
from wijv_frost.config_models import builtin_presets
from wijv_frost.ha_history import HaHistoryRequestError
from wijv_frost.ha_history import Request as HaHistoryRequest
from wijv_frost.import_mapping import StartRequest
from wijv_frost.importer import ImportRequestError
from wijv_frost.rollup import parse_tz
from wijv_frost.runtime import AddOn
from wijv_frost.series import SeriesInfo, choose_bucket, query_series
from wijv_frost.writer import BackupError

ADDON_KEY = web.AppKey("addon", AddOn)

INGRESS_PROXY = "172.30.32.2"
LOCALHOST = frozenset({"127.0.0.1", "::1"})

Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]


def client_allowed(path: str, remote: str | None, allow_any_client: bool) -> bool:
    """Spec §5.1: only the Ingress proxy; `/internal/*` only from localhost."""
    if path.startswith("/internal/"):
        return remote in LOCALHOST
    return allow_any_client or remote == INGRESS_PROXY


def error_response(status: int, code: str, message: str) -> web.Response:
    return web.json_response({"error": code, "message": message}, status=status)


@web.middleware
async def access_control(request: web.Request, handler: Handler) -> web.StreamResponse:
    addon = request.app[ADDON_KEY]
    if not client_allowed(request.path, request.remote, addon.settings.allow_any_client):
        return error_response(403, "forbidden", messages.ERROR_FORBIDDEN)
    return await handler(request)


async def get_status(request: web.Request) -> web.Response:
    return web.json_response(await request.app[ADDON_KEY].status())


async def backup_pause(request: web.Request) -> web.Response:
    try:
        await request.app[ADDON_KEY].writer.pause()
    except BackupError:
        return error_response(500, "backup_pause_failed", messages.ERROR_BACKUP_PAUSE)
    return web.json_response({"paused": True})


async def backup_resume(request: web.Request) -> web.Response:
    await request.app[ADDON_KEY].writer.resume()
    return web.json_response({"paused": False})


MAX_SENSORS = 50


def _sensor_keys(request: web.Request) -> list[str] | None:
    keys = [k for k in request.query.get("sensors", "").split(",") if k]
    if not keys or len(keys) > MAX_SENSORS:
        return None
    return list(dict.fromkeys(keys))


async def get_series(request: web.Request) -> web.Response:
    addon = request.app[ADDON_KEY]
    keys = _sensor_keys(request)
    try:
        start, end = int(request.query["from"]), int(request.query["to"])
    except KeyError, ValueError:
        start = end = 0
    if keys is None or start >= end:
        return error_response(400, "bad_request", messages.ERROR_BAD_SERIES)
    await addon.config.check_changes()
    infos = _infos(addon, keys)
    if isinstance(infos, web.Response):
        return infos
    query = partial(
        query_series,
        infos=infos,
        start=start,
        end=end,
        now=addon.clock(),
        tz=parse_tz(addon.time_zone),
    )
    try:
        body = await addon.reader.run(query)
    except sqlite3.Error:
        return error_response(500, "database_error", messages.ERROR_DATABASE)
    return web.json_response(body)


def _infos(addon: AddOn, keys: list[str]) -> list[SeriesInfo] | web.Response:
    meetpunten = {m.key: m for m in addon.config.meetpunten.meetpunten}
    unknown = [k for k in keys if k not in meetpunten]
    if unknown:
        return error_response(
            400, "unknown_sensor", messages.ERROR_UNKNOWN_SENSOR.format(keys=", ".join(unknown))
        )
    return [
        SeriesInfo(m.key, m.name, m.unit, m.decimals, m.gap_after)
        for m in (meetpunten[k] for k in keys)
    ]


async def get_export_csv(request: web.Request) -> web.Response:
    """Spec §5.4. Without `bucket` the grid is chosen like the series API's buckets."""
    addon = request.app[ADDON_KEY]
    keys = _sensor_keys(request)
    try:
        start, end = int(request.query["from"]), int(request.query["to"])
        bucket = export.parse_bucket(request.query.get("bucket"))
    except KeyError, ValueError:
        start = end = 0
        bucket = None
    if keys is None or start >= end:
        return error_response(400, "bad_request", messages.ERROR_BAD_EXPORT)
    step = bucket if bucket is not None else choose_bucket(start, end)
    too_large = error_response(
        400,
        "too_large",
        messages.ERROR_EXPORT_TOO_LARGE.format(rows=f"{export.MAX_ROWS:_}".replace("_", ".")),
    )
    if export.row_estimate(start, end, step) > export.MAX_ROWS + 2:
        return too_large
    await addon.config.check_changes()
    infos = _infos(addon, keys)
    if isinstance(infos, web.Response):
        return infos
    tz = parse_tz(addon.time_zone)
    build = partial(
        export.build_csv, infos=infos, start=start, end=end, bucket=step, now=addon.clock(), tz=tz
    )
    try:
        text = await addon.reader.run(build)
    except export.TooManyRowsError:
        return too_large
    except sqlite3.Error:
        return error_response(500, "database_error", messages.ERROR_DATABASE)
    name = export.filename(
        request.query.get("dashboard", ""), request.query.get("panel", ""), start, end, tz
    )
    return web.Response(
        body=text.encode("utf-8"),
        content_type="text/csv",
        charset="utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


async def get_current(request: web.Request) -> web.Response:
    addon = request.app[ADDON_KEY]
    keys = _sensor_keys(request)
    if keys is None:
        return error_response(400, "bad_request", messages.ERROR_BAD_SENSORS)
    out: list[dict[str, Any]] = []
    for key in keys:
        s = addon.collector.sensors.get(key)
        if s is not None and s.status in ("ok", "stale") and s.latest_value is not None:
            out.append(
                {"key": key, "value": s.latest_value, "ts": s.last_update_ts, "state": s.status}
            )
        else:
            since = s.since if s is not None else None
            out.append({"key": key, "value": None, "ts": since, "state": "unavailable"})
    return web.json_response(out)


def _config_body(addon: AddOn, name: FileName) -> dict[str, Any]:
    model = {
        "meetpunten": addon.config.meetpunten,
        "dashboards": addon.config.dashboards,
        "settings": addon.config.settings,
    }[name]
    return {
        "hash": addon.config.hash(name),
        "config": model.model_dump(mode="json", by_alias=True),
        "errors": addon.config.errors.get(name, []),
    }


def _config_handlers(name: FileName) -> tuple[Handler, Handler]:
    async def get(request: web.Request) -> web.Response:
        addon = request.app[ADDON_KEY]
        await addon.config.check_changes()
        body = _config_body(addon, name)
        if name == "meetpunten":
            with_data = addon.writer.keys_with_data | set(addon.writer.decimals_in_use())
            body["has_data"] = {
                m.key: m.key in with_data for m in addon.config.meetpunten.meetpunten
            }
            c = addon.collector
            body["health"] = meetpunt_ops.health(
                addon.config.meetpunten, c.sensors, c.ha_states, c.connected, addon.clock()
            )
        elif name == "settings":
            body["default_presets"] = [
                p.model_dump(mode="json", by_alias=True) for p in builtin_presets()
            ]
        return web.json_response(body)

    async def put(request: web.Request) -> web.Response:
        data = await _json_body(request)
        if data is None or "config" not in data:
            return error_response(400, "bad_request", messages.ERROR_BAD_BODY)
        return await _save(request.app[ADDON_KEY], name, data["config"], data.get("base_hash"))

    return get, put


def _import_error(err: ImportRequestError) -> web.Response:
    body = {"error": err.code, "message": err.message, **err.extra}
    return web.json_response(body, status=err.status)


async def _start_request(request: web.Request, *, need_file: bool) -> StartRequest | None:
    try:
        data = await request.json()
        req = StartRequest.model_validate(data)
    except json.JSONDecodeError, UnicodeDecodeError, ValidationError:
        return None
    if need_file and not req.file:
        return None
    return req


async def import_files(request: web.Request) -> web.Response:
    return web.json_response(await request.app[ADDON_KEY].importer.files())


async def import_scan(request: web.Request) -> web.Response:
    importer = request.app[ADDON_KEY].importer
    try:
        data = await request.json()
    except json.JSONDecodeError, UnicodeDecodeError:
        data = None
    try:
        path = await importer.resolve(data.get("file") if isinstance(data, dict) else None)
        await importer.start_scan(path)
    except ImportRequestError as err:
        return _import_error(err)
    return web.json_response(importer.status(), status=202)


async def import_preview(request: web.Request) -> web.Response:
    importer = request.app[ADDON_KEY].importer
    req = None
    if request.method == "POST":
        req = await _start_request(request, need_file=False)
        if req is None:
            return error_response(400, "bad_request", messages.ERROR_IMPORT_BODY)
    try:
        return web.json_response(await importer.preview(req))
    except ImportRequestError as err:
        return _import_error(err)


async def import_start(request: web.Request) -> web.Response:
    importer = request.app[ADDON_KEY].importer
    req = await _start_request(request, need_file=True)
    if req is None:
        return error_response(400, "bad_request", messages.ERROR_IMPORT_BODY)
    try:
        await importer.start_import(req)
    except ImportRequestError as err:
        return _import_error(err)
    return web.json_response(importer.status(), status=202)


async def import_status(request: web.Request) -> web.Response:
    return web.json_response(request.app[ADDON_KEY].importer.status())


async def _ha_history_request(request: web.Request) -> HaHistoryRequest | None:
    try:
        return HaHistoryRequest.parse(await request.json())
    except json.JSONDecodeError, UnicodeDecodeError, ValueError:
        return None


async def ha_history_check(request: web.Request) -> web.Response:
    addon = request.app[ADDON_KEY]
    if request.method == "GET":
        last = await addon.ha_history.last_check()
        if last is None:
            return error_response(409, "check_required", messages.ERROR_HA_CHECK_REQUIRED)
        return web.json_response(last)
    return await _ha_history_start(request, check=True)


async def ha_history_start(request: web.Request) -> web.Response:
    return await _ha_history_start(request, check=False)


async def _ha_history_start(request: web.Request, *, check: bool) -> web.Response:
    addon = request.app[ADDON_KEY]
    req = await _ha_history_request(request)
    if req is None:
        return error_response(400, "bad_request", messages.ERROR_HA_HISTORY_BODY)
    try:
        if check:
            await addon.ha_history.start_check(req)
        else:
            await addon.ha_history.start_import(req)
    except HaHistoryRequestError as err:
        return error_response(err.status, err.code, err.message)
    except ImportRequestError as err:
        return _import_error(err)
    return web.json_response(addon.importer.status(), status=202)


async def _json_body(request: web.Request) -> dict[str, Any] | None:
    try:
        data = await request.json()
    except json.JSONDecodeError, UnicodeDecodeError:
        return None
    return data if isinstance(data, dict) else None


async def _save(
    addon: AddOn, name: FileName, raw: Any, base_hash: Any, extra: dict[str, Any] | None = None
) -> web.Response:
    """Save through the config manager: 200 `{hash, ...extra}` / 409 conflict / 422 invalid."""
    try:
        new_hash = await addon.config.save(
            name, raw, base_hash if isinstance(base_hash, str) else None
        )
    except (ConfigConflictError, ConfigBrokenError) as err:
        text = (
            messages.ERROR_CONFIG_BROKEN
            if isinstance(err, ConfigBrokenError)
            else messages.ERROR_CONFIG_CONFLICT
        )
        return error_response(409, "conflict", text)
    except ConfigInvalidError as err:
        return web.json_response(
            {"error": "invalid", "message": messages.ERROR_CONFIG_INVALID, "errors": err.errors},
            status=422,
        )
    return web.json_response({"hash": new_hash, **(extra or {})})


async def get_entities(request: web.Request) -> web.Response:
    addon = request.app[ADDON_KEY]
    await addon.config.check_changes()
    body = meetpunt_ops.list_entities(
        addon.collector.ha_states,
        addon.config.meetpunten,
        await addon.entity_created(),
        request.query.get("unit") or None,
    )
    return web.json_response(body)


async def _stale_base(addon: AddOn, base_hash: Any) -> web.Response | None:
    """409 before building a change on a version the caller did not load."""
    await addon.config.check_changes()
    if "meetpunten" in addon.config.errors:
        return error_response(409, "conflict", messages.ERROR_CONFIG_BROKEN)
    if base_hash != addon.config.hash("meetpunten"):
        return error_response(409, "conflict", messages.ERROR_CONFIG_CONFLICT)
    return None


async def replace_sensor(request: web.Request) -> web.Response:
    addon = request.app[ADDON_KEY]
    data = await _json_body(request)
    entity_id = data.get("entity_id") if data is not None else None
    if data is None or not isinstance(entity_id, str):
        return error_response(400, "bad_request", messages.ERROR_BAD_REPLACE)
    if (refused := await _stale_base(addon, data.get("base_hash"))) is not None:
        return refused
    try:
        raw = meetpunt_ops.replace_entity(
            addon.config.meetpunten, request.match_info["key"], entity_id, addon.clock()
        )
    except KeyError:
        return error_response(404, "not_found", messages.ERROR_UNKNOWN_MEETPUNT)
    return await _save(addon, "meetpunten", raw, data.get("base_hash"))


async def retire_meetpunt(request: web.Request) -> web.Response:
    """Put a meetpunt "Buiten gebruik" (spec §6.4)."""
    addon = request.app[ADDON_KEY]
    data = await _json_body(request)
    if data is None:
        return error_response(400, "bad_request", messages.ERROR_BAD_RETIRE)
    if (refused := await _stale_base(addon, data.get("base_hash"))) is not None:
        return refused
    try:
        raw = meetpunt_ops.retire(addon.config.meetpunten, request.match_info["key"], addon.clock())
    except KeyError:
        return error_response(404, "not_found", messages.ERROR_UNKNOWN_MEETPUNT)
    return await _save(addon, "meetpunten", raw, data.get("base_hash"))


async def add_meetpunt(request: web.Request) -> web.Response:
    addon = request.app[ADDON_KEY]
    data = await _json_body(request)
    if data is None:
        return error_response(400, "bad_request", messages.ERROR_BAD_ADD)
    entity_id, name, group = data.get("entity_id"), data.get("name"), data.get("group")
    if (
        not isinstance(entity_id, str)
        or not isinstance(name, str)
        or not name.strip()
        or not (group is None or isinstance(group, str))
    ):
        return error_response(400, "bad_request", messages.ERROR_BAD_ADD)
    if (refused := await _stale_base(addon, data.get("base_hash"))) is not None:
        return refused
    state = addon.collector.ha_states.get(entity_id)
    if state is None:
        return error_response(422, "unknown_entity", messages.ERROR_UNKNOWN_ENTITY)
    attrs = state.get("attributes")
    unit = attrs.get("unit_of_measurement") if isinstance(attrs, dict) else None
    raw, key = meetpunt_ops.add_meetpunt(
        addon.config.meetpunten,
        name.strip(),
        group.strip() if isinstance(group, str) else None,
        entity_id,
        unit if isinstance(unit, str) else None,
        addon.clock(),
    )
    return await _save(addon, "meetpunten", raw, data.get("base_hash"), {"key": key})


def _add_frontend(app: web.Application, frontend_dir: Path) -> None:
    index = frontend_dir / "index.html"

    async def get_index(request: web.Request) -> web.FileResponse:
        return web.FileResponse(index)

    app.router.add_get("/", get_index)
    assets = frontend_dir / "assets"
    if assets.is_dir():
        app.router.add_static("/assets", assets)


def create_app(addon: AddOn) -> web.Application:
    app = web.Application(middlewares=[access_control])
    app[ADDON_KEY] = addon
    app.router.add_get("/api/status", get_status)
    app.router.add_get("/api/series", get_series)
    app.router.add_get("/api/current", get_current)
    app.router.add_get("/api/entities", get_entities)
    app.router.add_post("/api/meetpunten/add", add_meetpunt)
    app.router.add_post("/api/meetpunten/{key}/replace", replace_sensor)
    app.router.add_post("/api/meetpunten/{key}/retire", retire_meetpunt)
    app.router.add_get("/api/export.csv", get_export_csv)
    names: tuple[FileName, ...] = ("meetpunten", "dashboards", "settings")
    for name in names:
        get, put = _config_handlers(name)
        app.router.add_get(f"/api/{name}", get)
        app.router.add_put(f"/api/{name}", put)
    app.router.add_get("/api/import/files", import_files)
    app.router.add_post("/api/import/scan", import_scan)
    app.router.add_get("/api/import/preview", import_preview)
    app.router.add_post("/api/import/preview", import_preview)
    app.router.add_post("/api/import/start", import_start)
    app.router.add_get("/api/import/status", import_status)
    app.router.add_get("/api/ha-history/check", ha_history_check)
    app.router.add_post("/api/ha-history/check", ha_history_check)
    app.router.add_post("/api/ha-history/start", ha_history_start)
    app.router.add_post("/internal/backup/pause", backup_pause)
    app.router.add_post("/internal/backup/resume", backup_resume)
    frontend_dir = addon.settings.frontend_dir
    if frontend_dir is not None and (frontend_dir / "index.html").is_file():
        _add_frontend(app, frontend_dir)
    return app
