"""HA history import against the fake HA (spec §3.8): check, import, rerun, replace."""

from __future__ import annotations

import asyncio
import itertools
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

from tests.backend.test_integration import T0, Env, meetpunt, run
from wijv_frost import db

DAY = 86400
ATTRS = {"unit_of_measurement": "°C", "state_class": "measurement"}
IMPORT_FROM = T0 - 6 * DAY
IMPORT_LAST = T0 - 5 * DAY - 300


def _iso(ts: int) -> str:
    return datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


MEETPUNT = meetpunt(
    "noord_2",
    "sensor.n_2",
    entities=[
        {
            "entity_id": "sensor.n_2",
            "from": _iso(IMPORT_FROM),
            "to": _iso(IMPORT_LAST + 1),
            "source": "import",
        },
        {"entity_id": "sensor.n_2", "from": _iso(T0), "source": "live"},
    ],
)


async def _setup(env: Env) -> None:
    rec = env.ha.recorder
    rec.retention.states = 2 * DAY
    rec.retention.five_minute = 4 * DAY
    for i, ts in enumerate(range(T0 - 8 * DAY, T0, 600)):
        rec.record("sensor.n_2", ts, f"{i % 6}.00", ATTRS)
    await env.ha.set_state("sensor.n_2", "1.00", ATTRS)
    imported = [("noord_2", ts, 77700) for ts in range(IMPORT_FROM, IMPORT_LAST + 1, 300)]
    await env.addon.database.run(partial(db.commit_samples, rows=imported, decimals={"noord_2": 2}))
    await env.connected()


async def _wait(env: Env) -> dict[str, Any]:
    body: dict[str, Any] = {}
    for _ in range(1000):
        body = await (await env.client.get("/api/import/status")).json()
        if body["state"] in ("done", "error"):
            return body
        await asyncio.sleep(0.01)
    raise AssertionError(body)


def _periods(env: Env) -> list[tuple[str, int, int | None]]:
    m = env.addon.config.meetpunten.meetpunten[0]
    return [
        (
            p.source,
            int(p.from_.timestamp()) - T0,
            None if p.to is None else int(p.to.timestamp()) - T0,
        )
        for p in sorted(m.entities, key=lambda p: p.from_)
    ]


def _count(env: Env, lo: int, hi: int) -> int:
    return sum(1 for k, t, _ in env.rows() if k == "noord_2" and lo - T0 <= t < hi - T0)


def test_check_import_rerun_and_replace(tmp_path: Path) -> None:
    async def test(env: Env) -> None:
        await _setup(env)
        body = {"from": None, "to": None, "keys": None}
        assert (await env.client.post("/api/ha-history/start", json=body)).status == 409
        assert (await env.client.get("/api/ha-history/check")).status == 409

        # check: a dry run
        before = env.rows()
        assert (await env.client.post("/api/ha-history/check", json=body)).status == 202
        status = await _wait(env)
        assert status["state"] == "done" and status["job"] == "ha_check", status
        assert env.rows() == before
        check = await (await env.client.get("/api/ha-history/check")).json()
        item = check["meetpunten"]["noord_2"]
        assert item["problems"] == []
        assert {w["source"] for w in item["writes"]} == {"ha_states", "ha_5min", "ha_hour"}
        assert item["present"]["full"] > 0

        other = {"from": T0 - DAY, "to": None, "keys": None}
        assert (await env.client.post("/api/ha-history/start", json=other)).status == 409

        # import
        assert (await env.client.post("/api/ha-history/start", json=body)).status == 202
        status = await _wait(env)
        assert status["state"] == "done" and status["job"] == "ha_import", status["message"]
        assert status["result"]["totals"]["points"] == sum(w["points"] for w in item["writes"])
        periods = _periods(env)
        by_source: dict[str, list[tuple[int, int | None]]] = {}
        for source, a, b in periods:
            by_source.setdefault(source, []).append((a, b))
        assert by_source["ha_states"] == [(-2 * DAY, 0)]
        assert by_source["ha_5min"] == [(-4 * DAY, -2 * DAY)]
        assert by_source["ha_hour"][0] == (-8 * DAY, -6 * DAY)
        assert by_source["ha_hour"][1][1] == -4 * DAY
        assert by_source["import"] == [(IMPORT_FROM - T0, IMPORT_LAST + 1 - T0)]
        for (_, _, end), (_, start, _) in itertools.pairwise(periods):
            assert end is not None and end <= start
        # the imported day is untouched
        assert _count(env, IMPORT_FROM, IMPORT_LAST + 1) == (IMPORT_LAST - IMPORT_FROM) // 300 + 1
        states = [(t, v) for k, t, v in env.rows() if -2 * DAY <= t < -2 * DAY + 1200]
        assert states == [
            (-2 * DAY, 0),
            (-2 * DAY + 300, 0),
            (-2 * DAY + 600, 100),
            (-2 * DAY + 900, 100),
        ]

        # rerun: nothing new
        rows = env.rows()
        for path in ("/api/ha-history/check", "/api/ha-history/start"):
            assert (await env.client.post(path, json=body)).status == 202
            status = await _wait(env)
            assert status["state"] == "done"
        assert status["result"]["totals"]["points"] == 0
        assert env.rows() == rows

        # HA now keeps 3 days of states: they replace a day of 5-minute data
        env.ha.recorder.retention.states = 3 * DAY
        five_before = _count(env, T0 - 3 * DAY, T0 - 2 * DAY)
        for path in ("/api/ha-history/check", "/api/ha-history/start"):
            assert (await env.client.post(path, json=body)).status == 202
            status = await _wait(env)
            assert status["state"] == "done", status
        writes = status["result"]["meetpunten"]["noord_2"]["writes"]
        assert [(w["source"], w["replaced"]) for w in writes] == [("ha_states", five_before)]
        periods = _periods(env)
        assert ("ha_states", -3 * DAY, 0) in periods  # merged with the adjacent period
        assert ("ha_5min", -4 * DAY, -3 * DAY) in periods

    run(tmp_path, test, meetpunten=[MEETPUNT], initial={})


def test_unknown_meetpunt_and_bad_body(tmp_path: Path) -> None:
    async def test(env: Env) -> None:
        await _setup(env)
        resp = await env.client.post(
            "/api/ha-history/check", json={"from": None, "to": None, "keys": ["nope"]}
        )
        assert resp.status == 422
        resp = await env.client.post("/api/ha-history/check", json={"from": 10, "to": 5})
        assert resp.status == 400

    run(tmp_path, test, meetpunten=[MEETPUNT], initial={})
