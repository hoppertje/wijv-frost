"""A small stand-in for the Home Assistant WebSocket and REST API.

Implements what the add-on uses: WebSocket auth, `get_config`, `get_states`, `subscribe_events`,
`unsubscribe_events`, `call_service` (calls are recorded; persistent notifications are
tracked), `config/entity_registry/list` (`created_at` = first time the entity was set),
`ping`, `history/history_during_period`, `recorder/statistics_during_period` and
`recorder/list_statistic_ids` (from the recorder in `recorder.py`, which keeps every
state set here), and REST `GET/POST /api/states`. Tests and scenarios drive it with
`set_state`, `remove_state` and `disconnect_clients`.

The add-on reaches HA through the Supervisor proxy, where the WebSocket is at
`<base>/websocket` and REST at `<base>/api/...`; both `/websocket` and `/api/websocket`
are served here.
"""

from __future__ import annotations

import contextlib
import itertools
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from aiohttp import WSMsgType, web

from tools.fake_ha.recorder import CALENDAR_PERIODS, PERIODS, Recorder, Retention, parse_time

_LOGGER = logging.getLogger(__name__)

JsonDict = dict[str, Any]


def _iso(ts: datetime) -> str:
    return ts.astimezone(UTC).isoformat()


@dataclass(frozen=True)
class ServiceCall:
    domain: str
    service: str
    service_data: JsonDict


@dataclass(eq=False)
class _Connection:
    ws: web.WebSocketResponse
    subscriptions: dict[int, str | None] = field(default_factory=dict)


class FakeHA:
    """In-memory fake HA. Use `app` with an aiohttp server, or `start()`/`stop()`."""

    def __init__(
        self,
        token: str = "test-token",
        *,
        ha_version: str = "2026.12.0",
        time_zone: str = "Europe/Amsterdam",
        now: Callable[[], datetime] | None = None,
        retention: Retention | None = None,
    ) -> None:
        self.token = token
        self.ha_version = ha_version
        self.time_zone = time_zone
        self._now = now or (lambda: datetime.now(UTC))
        self.states: dict[str, JsonDict] = {}
        self.created_at: dict[str, float] = {}
        """Entity registry `created_at` (unix seconds) per entity id."""
        self.service_calls: list[ServiceCall] = []
        self.notifications: dict[str, JsonDict] = {}
        self.posted_states: list[tuple[str, JsonDict]] = []
        self.recorder = Recorder(retention)
        """Recorded history; seed older history with `recorder.record`."""
        self._connections: set[_Connection] = set()
        self._context_ids = itertools.count(1)
        self._runner: web.AppRunner | None = None
        self.app = web.Application()
        self.app.router.add_get("/websocket", self._handle_websocket)
        self.app.router.add_get("/api/websocket", self._handle_websocket)
        self.app.router.add_get("/api/states", self._handle_get_states)
        self.app.router.add_get("/api/states/{entity_id}", self._handle_get_state)
        self.app.router.add_post("/api/states/{entity_id}", self._handle_post_state)

    # ------------------------------------------------------------------ lifecycle

    async def start(self, host: str = "127.0.0.1", port: int = 8123) -> str:
        """Start serving; returns the base URL (port 0 picks a free port)."""
        self._runner = web.AppRunner(self.app, access_log=None)
        await self._runner.setup()
        site = web.TCPSite(self._runner, host, port)
        await site.start()
        bound_port = int(self._runner.addresses[0][1])
        return f"http://{host}:{bound_port}"

    async def stop(self) -> None:
        await self.disconnect_clients()
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None

    # ------------------------------------------------------------------ scripting

    @property
    def client_count(self) -> int:
        return len(self._connections)

    async def set_state(
        self,
        entity_id: str,
        state: str,
        attributes: JsonDict | None = None,
        *,
        last_changed: datetime | None = None,
    ) -> JsonDict:
        """Set an entity state and send `state_changed` to subscribers."""
        now = self._now()
        old = self.states.get(entity_id)
        changed = old is None or old["state"] != state
        if last_changed is not None:
            lc = _iso(last_changed)
        elif changed or old is None:
            lc = _iso(now)
        else:
            lc = str(old["last_changed"])
        new: JsonDict = {
            "entity_id": entity_id,
            "state": state,
            "attributes": dict(attributes or {}),
            "last_changed": lc,
            "last_updated": _iso(now),
            "context": self._context(),
        }
        self.states[entity_id] = new
        self.created_at.setdefault(entity_id, now.timestamp())
        self.recorder.record(entity_id, now.timestamp(), state, new["attributes"])
        await self._fire_state_changed(entity_id, old, new, now)
        return new

    async def remove_state(self, entity_id: str) -> None:
        """Remove an entity (as when it is deleted in HA)."""
        old = self.states.pop(entity_id, None)
        if old is not None:
            await self._fire_state_changed(entity_id, old, None, self._now())

    async def disconnect_clients(self) -> None:
        """Close every WebSocket connection (simulates an HA restart / connection loss)."""
        for conn in list(self._connections):
            await conn.ws.close()
        self._connections.clear()

    # ------------------------------------------------------------------ internals

    def _context(self) -> JsonDict:
        return {"id": f"fake{next(self._context_ids):08d}", "parent_id": None, "user_id": None}

    async def _fire_state_changed(
        self, entity_id: str, old: JsonDict | None, new: JsonDict | None, fired: datetime
    ) -> None:
        event: JsonDict = {
            "event_type": "state_changed",
            "data": {"entity_id": entity_id, "old_state": old, "new_state": new},
            "origin": "LOCAL",
            "time_fired": _iso(fired),
            "context": self._context(),
        }
        for conn in list(self._connections):
            for sub_id, event_type in conn.subscriptions.items():
                if event_type in (None, "state_changed"):
                    with contextlib.suppress(ConnectionError, RuntimeError):
                        await conn.ws.send_json({"id": sub_id, "type": "event", "event": event})

    def _authorized(self, request: web.Request) -> bool:
        return request.headers.get("Authorization") == f"Bearer {self.token}"

    async def _handle_get_states(self, request: web.Request) -> web.Response:
        if not self._authorized(request):
            raise web.HTTPUnauthorized()
        return web.json_response(list(self.states.values()))

    async def _handle_get_state(self, request: web.Request) -> web.Response:
        if not self._authorized(request):
            raise web.HTTPUnauthorized()
        state = self.states.get(request.match_info["entity_id"])
        if state is None:
            raise web.HTTPNotFound()
        return web.json_response(state)

    async def _handle_post_state(self, request: web.Request) -> web.Response:
        if not self._authorized(request):
            raise web.HTTPUnauthorized()
        entity_id = request.match_info["entity_id"]
        try:
            body = await request.json()
        except json.JSONDecodeError as err:
            raise web.HTTPBadRequest(text="Invalid JSON") from err
        if not isinstance(body, dict) or "state" not in body:
            raise web.HTTPBadRequest(text="No state specified")
        attributes = body.get("attributes") or {}
        if not isinstance(attributes, dict):
            raise web.HTTPBadRequest(text="Invalid attributes")
        existed = entity_id in self.states
        self.posted_states.append((entity_id, body))
        new = await self.set_state(entity_id, str(body["state"]), attributes)
        return web.json_response(new, status=200 if existed else 201)

    async def _handle_websocket(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.send_json({"type": "auth_required", "ha_version": self.ha_version})
        try:
            auth = await ws.receive_json(timeout=10)
        except TimeoutError, TypeError, ValueError:
            await ws.close()
            return ws
        if (
            not isinstance(auth, dict)
            or auth.get("type") != "auth"
            or auth.get("access_token") != self.token
        ):
            await ws.send_json({"type": "auth_invalid", "message": "Invalid access token"})
            await ws.close()
            return ws
        await ws.send_json({"type": "auth_ok", "ha_version": self.ha_version})
        conn = _Connection(ws)
        self._connections.add(conn)
        try:
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                try:
                    data = json.loads(msg.data)
                except json.JSONDecodeError:
                    continue
                if isinstance(data, dict):
                    await self._handle_command(conn, data)
        finally:
            self._connections.discard(conn)
        return ws

    async def _handle_command(self, conn: _Connection, msg: JsonDict) -> None:
        msg_id = msg.get("id")
        if not isinstance(msg_id, int):
            return
        kind = msg.get("type")
        if kind == "ping":
            await conn.ws.send_json({"id": msg_id, "type": "pong"})
        elif kind == "get_config":
            config = {"time_zone": self.time_zone, "version": self.ha_version}
            await self._result(conn, msg_id, config)
        elif kind == "get_states":
            await self._result(conn, msg_id, list(self.states.values()))
        elif kind == "config/entity_registry/list":
            entries = [
                {"entity_id": e, "created_at": ts, "platform": "fake"}
                for e, ts in self.created_at.items()
            ]
            await self._result(conn, msg_id, entries)
        elif kind == "subscribe_events":
            event_type = msg.get("event_type")
            conn.subscriptions[msg_id] = event_type if isinstance(event_type, str) else None
            await self._result(conn, msg_id, None)
        elif kind == "unsubscribe_events":
            sub = msg.get("subscription")
            if isinstance(sub, int) and sub in conn.subscriptions:
                del conn.subscriptions[sub]
                await self._result(conn, msg_id, None)
            else:
                await self._error(conn, msg_id, "not_found", "Subscription not found.")
        elif kind == "call_service":
            await self._call_service(conn, msg_id, msg)
        elif kind in (
            "history/history_during_period",
            "recorder/statistics_during_period",
            "recorder/list_statistic_ids",
        ):
            await self._recorder_command(conn, msg_id, kind, msg)
        else:
            await self._error(conn, msg_id, "unknown_command", f"Unknown command: {kind}")

    async def _recorder_command(
        self, conn: _Connection, msg_id: int, kind: str, msg: JsonDict
    ) -> None:
        now = self._now().timestamp()
        if kind == "recorder/list_statistic_ids":
            kind_filter = msg.get("statistic_type")
            result: Any = self.recorder.list_statistic_ids(
                kind_filter if isinstance(kind_filter, str) else None
            )
            await self._result(conn, msg_id, result)
            return
        try:
            start = parse_time(msg.get("start_time"))
            end = parse_time(msg["end_time"]) if msg.get("end_time") is not None else now
        except ValueError as err:
            await self._error(conn, msg_id, "invalid_format", str(err))
            return
        if kind == "history/history_during_period":
            entity_ids = msg.get("entity_ids")
            if not isinstance(entity_ids, list) or not entity_ids:
                await self._error(conn, msg_id, "invalid_format", "entity_ids required")
                return
            result = self.recorder.history(
                [str(e) for e in entity_ids],
                start,
                end,
                now,
                include_start_time_state=bool(msg.get("include_start_time_state", True)),
                minimal_response=bool(msg.get("minimal_response", False)),
                no_attributes=bool(msg.get("no_attributes", False)),
            )
        else:
            ids = msg.get("statistic_ids")
            period = msg.get("period")
            types = msg.get("types")
            if not isinstance(ids, list) or period not in (*PERIODS, *CALENDAR_PERIODS):
                await self._error(conn, msg_id, "invalid_format", "Invalid statistics query.")
                return
            result = self.recorder.statistics(
                [str(i) for i in ids],
                start,
                end,
                now,
                str(period),
                {str(t) for t in types} if isinstance(types, list) else None,
                ZoneInfo(self.time_zone),
            )
        await self._result(conn, msg_id, result)

    async def _call_service(self, conn: _Connection, msg_id: int, msg: JsonDict) -> None:
        domain, service = msg.get("domain"), msg.get("service")
        data = msg.get("service_data") or {}
        if (
            not isinstance(domain, str)
            or not isinstance(service, str)
            or not isinstance(data, dict)
        ):
            await self._error(conn, msg_id, "invalid_format", "Invalid service call.")
            return
        self.service_calls.append(ServiceCall(domain, service, dict(data)))
        if domain == "persistent_notification":
            notification_id = str(data.get("notification_id", f"fake_{msg_id}"))
            if service == "create":
                self.notifications[notification_id] = {
                    "title": data.get("title"),
                    "message": data.get("message"),
                }
            elif service == "dismiss":
                self.notifications.pop(notification_id, None)
        await self._result(conn, msg_id, {"context": self._context()})

    @staticmethod
    async def _result(conn: _Connection, msg_id: int, result: Any) -> None:
        await conn.ws.send_json({"id": msg_id, "type": "result", "success": True, "result": result})

    @staticmethod
    async def _error(conn: _Connection, msg_id: int, code: str, message: str) -> None:
        await conn.ws.send_json(
            {
                "id": msg_id,
                "type": "result",
                "success": False,
                "error": {"code": code, "message": message},
            }
        )
