"""InfluxDB import (spec §3.7): parser, overlap rule, and one end-to-end run."""

from __future__ import annotations

import asyncio
import gzip
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from aiohttp.test_utils import TestClient, TestServer

from tests.backend.helpers import make_settings
from wijv_frost import db
from wijv_frost.app import create_app
from wijv_frost.import_mapping import overlap_warnings, ownership
from wijv_frost.importer import Point, Progress, parse_line, scan_file
from wijv_frost.runtime import AddOn

T0 = 1_704_674_077  # 2024-01-08T00:34:37Z


def rec(entity: str, ts_ns: int, value: Any, unit: str = "°C", name: str | None = None) -> str:
    """One export line; value `...` leaves the value field out."""
    fields: dict[str, Any] = {"value": value} if value is not ... else {"state_str": "on"}
    if name is not None:
        fields["friendly_name_str"] = name
    return json.dumps(
        {
            "measurement": unit,
            "tags": {"domain": "sensor", "entity_id": entity},
            "fields": fields,
            "time": "ignored",
            "time_ns": ts_ns,
        },
        ensure_ascii=False,
    )


def write_gz(path: Path, lines: list[str]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return path


# --------------------------------------------------------------------------- parser


def test_parse_floors_nanoseconds_and_reads_fields() -> None:
    p = parse_line(rec("n_2", T0 * 10**9 + 999_999_999, -1.25, name="N 2"))
    assert p == Point("sensor.n_2", "°C", T0, -1.25, "N 2")
    assert parse_line(rec("n_2", T0 * 10**9, 3).encode()) == Point(
        "sensor.n_2", "°C", T0, 3.0, None
    )
    # measurement "state" means no unit
    p = parse_line(rec("count", T0 * 10**9, 7, unit="state"))
    assert p is not None and p.unit is None


def test_parse_non_numeric_and_bad_lines() -> None:
    for value in ("on", True, None, ...):
        p = parse_line(rec("x", T0 * 10**9, value))
        assert p is not None and p.value is None, value
    assert parse_line('{"measurement": "°C", "tags": {}}') is None
    assert parse_line("not json") is None
    assert (
        parse_line(
            '{"measurement":"°C","tags":{"domain":"sensor","entity_id":"x"},'
            '"fields":{"value":1},"time_ns":"12"}'
        )
        is None
    )
    assert parse_line("[1, 2]") is None


def test_scan_lists_sources(tmp_path: Path) -> None:
    path = write_gz(
        tmp_path / "x.jsonl.gz",
        [
            rec("a", (T0 + 10) * 10**9, 1.0, name="Oud"),
            rec("a", T0 * 10**9, 2.0, name="Ouder"),
            rec("a", (T0 + 20) * 10**9, "unavailable"),
            "garbage {",
            "",
            rec("b", T0 * 10**9 + 5, 4, unit="W/m^2"),
            rec("text_only", T0 * 10**9, "on"),
        ],
    )
    scan = scan_file(path, Progress(), lambda: 99)
    assert (scan.lines, scan.unparseable, scan.non_numeric) == (6, 1, 2)
    by = {s.source: s for s in scan.sources}
    assert set(by) == {"sensor.a", "sensor.b"}
    a = by["sensor.a"]
    assert (a.count, a.first, a.last, a.friendly_name, a.non_numeric) == (2, T0, T0 + 10, "Oud", 1)
    assert by["sensor.b"].unit == "W/m^2"


# --------------------------------------------------------------------------- overlap rule


def test_later_source_wins_in_overlap() -> None:
    owned = ownership({"sensor.a": (0, 100), "sensor.b": (50, 60), "sensor.c": (200, 300)})
    assert owned == {
        "sensor.a": [(0, 50), (61, 101)],
        "sensor.b": [(50, 61)],
        "sensor.c": [(200, 301)],
    }
    # partial overlap: the later source takes over from its first point
    assert ownership({"sensor.a": (0, 100), "sensor.b": (80, 150)}) == {
        "sensor.a": [(0, 80)],
        "sensor.b": [(80, 151)],
    }
    warnings = overlap_warnings("k", {"sensor.a": (0, 100), "sensor.b": (80, 150)})
    assert warnings == [
        {"key": "k", "earlier": "sensor.a", "later": "sensor.b", "from": 80, "to": 100}
    ]


# --------------------------------------------------------------------------- end to end


def test_import_end_to_end(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    live_from = T0 + 1000
    config = {
        "version": 1,
        "meetpunten": [
            {
                "key": "noord_2",
                "name": "Noord 2",
                "entities": [
                    {
                        "entity_id": "sensor.live",
                        "from": "2024-01-08T00:51:17Z",
                        "to": None,
                        "source": "live",
                    }
                ],
                "unit": "°C",
                "decimals": 2,
                "deadband": 0.1,
                "min_interval": 60,
                "max_interval": 300,
                "valid_min": -50,
                "valid_max": 80,
            }
        ],
    }
    settings.config_dir.mkdir(parents=True)
    (settings.config_dir / "meetpunten.json").write_text(json.dumps(config), encoding="utf-8")
    ns = 10**9
    write_gz(
        settings.config_dir / "import" / "ha.jsonl.gz",
        [
            # old source: T0 .. T0+200; the new one starts at T0+100 and wins from there
            rec("old", T0 * ns, 1.234),
            rec("old", (T0 + 50) * ns, 85.0),  # out of range
            rec("old", (T0 + 150) * ns, 2.0),  # overlap
            rec("old", (T0 + 200) * ns, 2.5),  # overlap
            rec("new", (T0 + 100) * ns, 3.0),
            rec("new", (T0 + 100) * ns + 5, 3.1),  # same second: the last one is kept
            rec("new", (T0 + 900) * ns, 4.0),
            rec("new", (T0 + 1000) * ns, 5.0),  # live data from here
            rec("wind", T0 * ns, 12.0, unit="W/m^2", name="Zon"),
            rec("wind", (T0 + 60) * ns, 13.0, unit="W/m^2", name="Zon"),
            rec("skipme", T0 * ns, 1.0),
            "broken",
        ],
    )
    (settings.config_dir / "import" / "mapping.json").write_text(
        json.dumps(
            {
                "version": 1,
                "mapping": {
                    "sensor.old": "noord_2",
                    "sensor.new": "noord_2",
                    "sensor.wind": "zon",
                    "sensor.gone": "zon",
                },
                "meetpunten": [{"key": "zon", "name": "Zonnestraling", "unit": "W/m²"}],
            }
        ),
        encoding="utf-8",
    )

    async def wait_idle(client: TestClient[Any, Any]) -> dict[str, Any]:
        body: dict[str, Any] = {}

        async def check() -> bool:
            nonlocal body
            body = await (await client.get("/api/import/status")).json()
            return body["state"] in ("done", "error")

        for _ in range(500):
            if await check():
                return body
            await asyncio.sleep(0.01)
        raise AssertionError(body)

    async def main() -> None:
        addon = AddOn(settings)
        await addon.open()
        try:
            async with TestClient(TestServer(create_app(addon))) as client:
                files = await (await client.get("/api/import/files")).json()
                assert [f["name"] for f in files["files"]] == ["ha.jsonl.gz"]
                assert files["mapping_file"] is True
                bad = await client.post("/api/import/scan", json={"file": "../meetpunten.json"})
                assert bad.status == 400
                assert (await client.get("/api/import/preview")).status == 409
                resp = await client.post("/api/import/scan", json={"file": "ha.jsonl.gz"})
                assert resp.status == 202
                status = await wait_idle(client)
                assert status["state"] == "done" and status["scan"]["unparseable"] == 1

                preview = await (await client.get("/api/import/preview")).json()
                assert preview["mapping"]["sensor.skipme"] is None
                assert preview["mapping"]["sensor.old"] == "noord_2"
                assert preview["mapping_file"]["unknown_sources"] == ["sensor.gone"]
                assert preview["problems"] == []
                assert [o["later"] for o in preview["overlaps"]] == ["sensor.new"]
                assert preview["targets"]["noord_2"]["live_from"] == live_from

                # unit mismatch is refused
                wrong = await client.post(
                    "/api/import/start",
                    json={"file": "ha.jsonl.gz", "mapping": {"sensor.wind": "noord_2"}},
                )
                assert wrong.status == 422
                assert (await wrong.json())["problems"][0]["code"] == "unit_mismatch"

                body = {
                    "file": "ha.jsonl.gz",
                    "mapping": {k: v for k, v in preview["mapping"].items()},
                    "new_meetpunten": preview["new_meetpunten"],
                }
                results = []
                for _ in range(2):  # idempotent
                    assert (await client.post("/api/import/start", json=body)).status == 202
                    status = await wait_idle(client)
                    assert status["state"] == "done", status
                    rows = await addon.reader.run(
                        lambda c: c.execute(
                            "SELECT key, ts, value FROM samples JOIN sensors ON id = sensor_id "
                            "ORDER BY key, ts"
                        ).fetchall()
                    )
                    counts = {
                        k: {c: v for c, v in item.items() if c != "created"}
                        for k, item in status["result"]["meetpunten"].items()
                    }
                    results.append((counts, rows, addon.config.hash("meetpunten")))
                assert results[0] == results[1]
                per_key, rows, _ = results[0]
                assert rows == [
                    ("noord_2", T0, 123),
                    ("noord_2", T0 + 100, 310),
                    ("noord_2", T0 + 900, 400),
                    ("zon", T0, 12),
                    ("zon", T0 + 60, 13),
                ]
                n = per_key["noord_2"]
                assert (n["imported"], n["out_of_range"], n["overlap"], n["after_live"]) == (
                    4,
                    1,
                    2,
                    1,
                )
                assert n["rows"] == 3 and per_key["zon"]["imported"] == 2

                mp = {m.key: m for m in addon.config.meetpunten.meetpunten}
                periods = [
                    (p.entity_id, int(p.from_.timestamp()), p.to and int(p.to.timestamp()))
                    for p in mp["noord_2"].entities
                ]
                assert periods == [
                    ("sensor.old", T0, T0 + 1),
                    ("sensor.new", T0 + 100, T0 + 901),
                    ("sensor.live", live_from, None),
                ]
                assert mp["zon"].unit == "W/m²" and mp["zon"].decimals == 0
                assert mp["zon"].current_entity is None

                status = await (await client.get("/api/status")).json()
                assert status["import"]["result"]["imported"] == 6
        finally:
            await addon.close()

        # the result survives a restart
        again = AddOn(settings)
        await again.open()
        try:
            assert again.importer.state == "done"
            assert again.importer.result is not None
            assert again.importer.scan is not None
        finally:
            await again.close()
        conn = db.connect(settings.data_dir / "wijv.db")
        try:
            assert db.integrity_ok(conn)
        finally:
            conn.close()

    asyncio.run(main())


async def _wait_idle(client: TestClient[Any, Any]) -> dict[str, Any]:
    body: dict[str, Any] = {}
    for _ in range(500):
        body = await (await client.get("/api/import/status")).json()
        if body["state"] in ("done", "error"):
            return body
        await asyncio.sleep(0.01)
    raise AssertionError(body)


def _iso(ts: int) -> str:
    return datetime.fromtimestamp(ts, UTC).isoformat().replace("+00:00", "Z")


def test_import_respects_detail_levels(tmp_path: Path) -> None:
    """§3.7 step 3: ha_states data is kept; ha_5min/ha_hour data in the import range is
    replaced and those periods are cut back; import periods avoid ha_states periods."""
    settings = make_settings(tmp_path)

    def period(source: str, a: int, b: int) -> dict[str, Any]:
        return {"entity_id": "sensor.k", "from": _iso(a), "to": _iso(b), "source": source}

    config = {
        "version": 1,
        "meetpunten": [
            {
                "key": "k",
                "name": "K",
                "entities": [
                    period("ha_5min", T0, T0 + 300),
                    period("ha_states", T0 + 1000, T0 + 1600),
                    period("ha_hour", T0 + 2000, T0 + 5600),
                ],
                "unit": "°C",
                "decimals": 1,
                "deadband": 0.1,
                "min_interval": 10,
                "max_interval": 100,  # gap_after 150
                "valid_min": -50,
                "valid_max": 80,
            }
        ],
    }
    settings.config_dir.mkdir(parents=True)
    (settings.config_dir / "meetpunten.json").write_text(json.dumps(config), encoding="utf-8")
    seeded: list[db.Row] = [
        ("k", T0, 10),
        ("k", T0 + 100, 10),
        ("k", T0 + 200, 10),
        # states: a value, an outage (end marker), a value held until T0+1550
        ("k", T0 + 1000, 50),
        ("k", T0 + 1100, None),
        ("k", T0 + 1400, 60),
        *(("k", T0 + t, 70) for t in (2000, 2100, 2200, 2300, 2400, 2600)),
    ]
    ns = 10**9
    write_gz(
        settings.config_dir / "import" / "x.jsonl.gz",
        [
            rec("old", (T0 + 50) * ns, 2.0),  # replaces the 5-minute data
            rec("old", (T0 + 1050) * ns, 9.0),  # existing (held state)
            rec("old", (T0 + 1200) * ns, 3.0),  # in the states outage: imported
            rec("old", (T0 + 1500) * ns, 9.0),  # existing
            rec("old", (T0 + 1580) * ns, 4.0),  # after the held state: imported
            rec("old", (T0 + 2500) * ns, 5.0),  # replaces the hourly data
        ],
    )

    async def main() -> None:
        addon = AddOn(settings)
        await addon.open()
        try:
            await addon.database.run(lambda c: db.commit_samples(c, seeded, {"k": 1}))
            async with TestClient(TestServer(create_app(addon))) as client:
                await client.post("/api/import/scan", json={"file": "x.jsonl.gz"})
                assert (await _wait_idle(client))["state"] == "done"
                body = {"file": "x.jsonl.gz", "mapping": {"sensor.old": "k"}}
                runs = []
                for _ in range(2):  # idempotent
                    assert (await client.post("/api/import/start", json=body)).status == 202
                    status = await _wait_idle(client)
                    assert status["state"] == "done", status
                    rows = await addon.reader.run(
                        lambda c: c.execute(
                            "SELECT ts - ?, value FROM samples ORDER BY ts", (T0,)
                        ).fetchall()
                    )
                    runs.append((status["result"], rows, addon.config.hash("meetpunten")))
                first, second = runs
                assert first[1:] == second[1:]
                k = first[0]["meetpunten"]["k"]
                assert (k["imported"], k["existing"], k["replaced"]) == (4, 2, 7)
                assert second[0]["meetpunten"]["k"]["replaced"] == 0
                assert first[0]["skipped"]["existing"] == 2 and first[0]["replaced"] == 7
                assert first[1] == [
                    (0, 10),
                    (50, 20),
                    (1000, 50),
                    (1100, None),
                    (1200, 30),
                    (1400, 60),
                    (1580, 40),
                    (2500, 50),
                    (2600, 70),
                ]
                (m,) = addon.config.meetpunten.meetpunten
                periods = [
                    (p.source, int(p.from_.timestamp()) - T0, int(p.to.timestamp()) - T0)
                    for p in m.entities
                    if p.to is not None
                ]
                assert periods == [
                    ("ha_5min", 0, 50),
                    ("import", 50, 51),
                    ("ha_states", 1000, 1600),
                    ("import", 2500, 2501),
                    ("ha_hour", 2501, 5600),
                ]
        finally:
            await addon.close()

    asyncio.run(main())
