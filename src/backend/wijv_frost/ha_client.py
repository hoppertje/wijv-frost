"""Home Assistant client: WebSocket API plus REST for health states (spec §2.1).

`run()` keeps a connection open: authenticate, call `handler.on_connected` (which sends
its own commands: get_config, subscribe, get_states), dispatch events, and reconnect
with a backoff of 1 s doubling to 60 s.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import logging
from typing import Any, Protocol

import aiohttp

from wijv_frost.logging_setup import RepeatedError

_LOGGER = logging.getLogger(__name__)

JsonDict = dict[str, Any]
BACKOFF_START = 1.0
BACKOFF_MAX = 60.0
COMMAND_TIMEOUT = 30.0


class HAError(Exception):
    """A command failed or the connection is not available."""


class AuthError(HAError):
    """HA refused the token."""


class Handler(Protocol):
    async def on_connected(self, client: HAClient) -> None: ...

    def on_event(self, event: JsonDict) -> None: ...

    def on_disconnected(self) -> None: ...


def websocket_url(base: str) -> str:
    """The Supervisor proxy serves `<base>/websocket`; HA itself `<base>/api/websocket`."""
    http = base.rstrip("/")
    path = "/websocket" if http.endswith("/core") else "/api/websocket"
    return http.replace("http://", "ws://", 1).replace("https://", "wss://", 1) + path


class HAClient:
    def __init__(
        self,
        base_url: str,
        token: str | None,
        session: aiohttp.ClientSession,
        handler: Handler,
        *,
        backoff_start: float = BACKOFF_START,
        backoff_max: float = BACKOFF_MAX,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._token = token or ""
        self._session = session
        self._handler = handler
        self._backoff_start = backoff_start
        self._backoff_max = backoff_max
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._ids = itertools.count(1)
        self._pending: dict[int, asyncio.Future[Any]] = {}
        self._errors = RepeatedError(_LOGGER, "Connecting to Home Assistant")
        self.connected = False
        self.ha_version: str | None = None

    # ------------------------------------------------------------------ connection

    async def run(self) -> None:
        """Stay connected until cancelled."""
        delay = self._backoff_start
        was_connected = False
        while True:
            try:
                await self._session_once()
            except AuthError as err:
                self._errors.failed(str(err))
            except (aiohttp.ClientError, OSError, TimeoutError, HAError) as err:
                if not was_connected:
                    self._errors.failed(str(err) or type(err).__name__)
            if self.connected:
                self.connected = False
                was_connected = True
                delay = self._backoff_start
                _LOGGER.info("Connection to Home Assistant lost")
                self._fail_pending()
                self._handler.on_disconnected()
            await asyncio.sleep(delay)
            delay = min(delay * 2, self._backoff_max)

    async def _session_once(self) -> None:
        async with self._session.ws_connect(
            websocket_url(self.base_url), heartbeat=30, max_msg_size=0
        ) as ws:
            self._ws = ws
            try:
                await self._authenticate(ws)
                self.connected = True
                self._errors.recovered()
                _LOGGER.info("Connected to Home Assistant %s", self.ha_version or "")
                reader = asyncio.create_task(self._read(ws))
                try:
                    await self._handler.on_connected(self)
                except HAError as err:
                    _LOGGER.warning("Setting up the Home Assistant connection failed: %s", err)
                    await ws.close()
                except Exception:
                    _LOGGER.exception("Setting up the Home Assistant connection failed")
                    await ws.close()
                await reader
            finally:
                self._ws = None

    async def _authenticate(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        hello = await ws.receive_json(timeout=COMMAND_TIMEOUT)
        if hello.get("type") != "auth_required":
            raise HAError(f"unexpected first message {hello.get('type')!r}")
        await ws.send_json({"type": "auth", "access_token": self._token})
        reply = await ws.receive_json(timeout=COMMAND_TIMEOUT)
        if reply.get("type") != "auth_ok":
            raise AuthError(str(reply.get("message", "authentication failed")))
        self.ha_version = reply.get("ha_version")

    async def _read(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        async for msg in ws:
            if msg.type != aiohttp.WSMsgType.TEXT:
                continue
            data = msg.json()
            for item in data if isinstance(data, list) else [data]:
                self._dispatch(item)

    def _dispatch(self, msg: JsonDict) -> None:
        kind = msg.get("type")
        if kind == "event":
            event = msg.get("event")
            if isinstance(event, dict):
                try:
                    self._handler.on_event(event)
                except Exception:
                    _LOGGER.exception("Handling a Home Assistant event failed")
            return
        future = self._pending.pop(msg.get("id", -1), None)
        if future is None or future.done():
            return
        if kind == "pong":
            future.set_result(None)
        elif msg.get("success"):
            future.set_result(msg.get("result"))
        else:
            error = msg.get("error") or {}
            future.set_exception(HAError(f"{error.get('code')}: {error.get('message')}"))

    def _fail_pending(self) -> None:
        for future in self._pending.values():
            if not future.done():
                future.set_exception(HAError("connection lost"))
        self._pending.clear()

    # ------------------------------------------------------------------ commands

    async def call(self, msg: JsonDict) -> Any:
        ws = self._ws
        if ws is None or ws.closed:
            raise HAError("not connected")
        msg_id = next(self._ids)
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._pending[msg_id] = future
        try:
            await ws.send_json({**msg, "id": msg_id})
            async with asyncio.timeout(COMMAND_TIMEOUT):
                return await future
        except (ConnectionError, RuntimeError) as err:
            raise HAError(str(err)) from err
        finally:
            self._pending.pop(msg_id, None)

    async def get_config(self) -> JsonDict:
        result = await self.call({"type": "get_config"})
        return result if isinstance(result, dict) else {}

    async def get_states(self) -> list[JsonDict]:
        result = await self.call({"type": "get_states"})
        return [s for s in result if isinstance(s, dict)] if isinstance(result, list) else []

    async def entity_registry(self) -> list[JsonDict]:
        result = await self.call({"type": "config/entity_registry/list"})
        return [e for e in result if isinstance(e, dict)] if isinstance(result, list) else []

    async def subscribe(self, event_type: str) -> None:
        await self.call({"type": "subscribe_events", "event_type": event_type})

    async def call_service(self, domain: str, service: str, data: JsonDict) -> None:
        await self.call(
            {"type": "call_service", "domain": domain, "service": service, "service_data": data}
        )

    async def post_state(self, entity_id: str, state: str, attributes: JsonDict) -> None:
        """REST `POST /api/states/<entity_id>` (health sensors)."""
        try:
            async with self._session.post(
                f"{self.base_url}/api/states/{entity_id}",
                json={"state": state, "attributes": attributes},
                headers={"Authorization": f"Bearer {self._token}"},
                timeout=aiohttp.ClientTimeout(total=COMMAND_TIMEOUT),
            ) as resp:
                if resp.status >= 400:
                    raise HAError(f"POST /api/states/{entity_id}: HTTP {resp.status}")
        except (aiohttp.ClientError, TimeoutError) as err:
            raise HAError(str(err) or type(err).__name__) from err

    async def close(self) -> None:
        ws = self._ws
        if ws is not None:
            with contextlib.suppress(Exception):
                await ws.close()
