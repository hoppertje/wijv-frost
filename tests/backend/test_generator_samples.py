"""Generator: simulated events through the real save rules into a database (spec §8.1)."""

from __future__ import annotations

import itertools
import sqlite3
from pathlib import Path

import pytest

from tools.generator import SIZES, SimulationOptions, default_profiles, simulate
from tools.generator.__main__ import main
from tools.generator.samples import meetpunten_for, write_samples
from wijv_frost import db
from wijv_frost.config_models import builtin_presets, save_rules

DAY = 86400


def series(path: Path) -> dict[str, list[tuple[int, int | None]]]:
    conn = sqlite3.connect(path)
    try:
        out: dict[str, list[tuple[int, int | None]]] = {}
        for key, ts, value in conn.execute(
            "SELECT key, ts, value FROM samples JOIN sensors ON sensors.id = sensor_id "
            "ORDER BY key, ts"
        ):
            out.setdefault(str(key), []).append((int(ts), value))
        return out
    finally:
        conn.close()


def test_meetpunten_use_unit_defaults() -> None:
    profiles = default_profiles()
    config = meetpunten_for(profiles, 0)
    by_key = {m.key: m for m in config.meetpunten}
    assert by_key["n_2"].current_entity == "sensor.n_2"
    assert by_key["n_2"].detail == "normal"
    assert len(save_rules(by_key["n_2"], builtin_presets()).bands) == 3
    assert by_key["vocht_1"].valid_max == 100
    assert by_key["koeling_1"].decimals == 0


def test_small_slice_produces_valid_samples(tmp_path: Path) -> None:
    profiles = default_profiles()
    start = int(SIZES["small"].start.timestamp())
    end = start + 2 * DAY
    options = SimulationOptions(outages_per_week=7, spike_rate=1 / 500)
    path = tmp_path / "small.db"
    stats = write_samples(profiles, simulate(profiles, start, end, options), start, end, path)
    assert stats.samples > 0 and stats.end_markers > len(profiles)
    assert sum(stats.ignored.values()) > 0  # -127 / 85 spikes were filtered

    conn = sqlite3.connect(path)
    assert db.integrity_ok(conn)
    conn.close()
    config = {m.key: m for m in meetpunten_for(profiles, start).meetpunten}
    data = series(path)
    assert set(data) == set(config)
    for key, points in data.items():
        m = config[key]
        scale = 10**m.decimals
        assert points[-1][1] is None  # every series ends (unavailable or clean stop)
        for ts, value in points:
            assert start <= ts <= end
            if value is not None:
                assert m.valid_min is None or value >= m.valid_min * scale
                assert m.valid_max is None or value <= m.valid_max * scale
        # while a series runs, samples are at most max_interval apart (no gaps)
        for (t1, v1), (t2, _) in itertools.pairwise(points):
            if v1 is not None:
                assert t2 - t1 <= m.max_interval, (key, t1, t2)


def test_cli_writes_database(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "out.db"
    assert main(["--size", "small", "--days", "1", "--sensors", "3", "--db", str(path)]) == 0
    assert "samples" in capsys.readouterr().err
    assert set(series(path)) == {"n_1", "n_2", "n_3"}
    with pytest.raises(SystemExit):
        main(["--size", "small", "--db", str(path)])  # refuses to overwrite
    with pytest.raises(SystemExit):
        main(["--size", "small"])  # needs --out or --db
