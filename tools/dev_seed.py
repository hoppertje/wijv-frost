"""Development data: config files for the simulated sensors, and a seeded `.local/`.

Usage:
  python -m tools.dev_seed [--days N]     # seed .local/ (also: python -m tools.dev --seed)
  python -m tools.dev_seed --write-files  # regenerate tools/dev_data/*-dev.json

The files in `tools/dev_data/` describe the 30 sensors of `tools.generator`
(`meetpunten-dev.json`), dashboards that use them (`dashboards-dev.json`) and seasons
(`settings-dev.json`). Seeding moves any existing `.local/data` and `.local/config` to
`.local/previous/<time>/`, copies the dev files into `.local/config/` and writes N days of
history ending now into `.local/data/wijv.db`, through the real collector save rules.
`python -m tools.fake_ha --simulate` then continues the same signals live.
"""

from __future__ import annotations

import argparse
import shutil
import sys
import time
from datetime import UTC, date, datetime
from pathlib import Path

from tools.check_version import ROOT
from tools.generator.profiles import SensorProfile, default_profiles
from tools.generator.samples import write_samples
from tools.generator.simulate import DAY, simulate
from wijv_frost.config_manager import render, write_atomic
from wijv_frost.config_models import (
    Dashboard,
    DashboardsFile,
    LinePanel,
    MeetpuntenFile,
    PanelSensor,
    ReferenceLine,
    Season,
    SettingsFile,
    StatPanel,
    Width,
    new_meetpunt,
)

DATA_DIR = ROOT / "tools" / "dev_data"
LOCAL = ROOT / ".local"
FILES = {
    "meetpunten.json": "meetpunten-dev.json",
    "dashboards.json": "dashboards-dev.json",
    "settings.json": "settings-dev.json",
}
LINKED_FROM = datetime(2025, 1, 1, tzinfo=UTC)
"""Fixed start of every entity period, so the committed file does not change per run."""


def _key(p: SensorProfile) -> str:
    return p.entity_id.removeprefix("sensor.")


def _group(p: SensorProfile) -> str:
    if p.kind == "ice":
        return "Noord" if _key(p).startswith("n_") else "Zuid"
    return {"ground": "Grond", "air": "Lucht", "humidity": "Luchtvochtigheid"}.get(
        p.kind, "Koeling"
    )


def build_meetpunten() -> MeetpuntenFile:
    meetpunten = []
    for p in default_profiles():
        m = new_meetpunt(p.friendly_name, p.entity_id, p.unit, LINKED_FROM, set())
        meetpunten.append(m.model_copy(update={"key": _key(p), "group": _group(p)}))
    return MeetpuntenFile(meetpunten=meetpunten)


def _line(
    pid: str,
    title: str,
    keys: list[str],
    *,
    width: Width = "full",
    y_soft: tuple[float, float] | None = None,
    reference_lines: list[ReferenceLine] | None = None,
) -> LinePanel:
    return LinePanel(
        id=pid,
        type="line",
        title=title,
        width=width,
        sensors=[PanelSensor(key=k) for k in keys],
        y_soft_min=None if y_soft is None else y_soft[0],
        y_soft_max=None if y_soft is None else y_soft[1],
        reference_lines=reference_lines or [],
    )


def build_dashboards() -> DashboardsFile:
    keys = [_key(p) for p in default_profiles()]

    def by_prefix(prefix: str) -> list[str]:
        return [k for k in keys if k.startswith(prefix)]

    zero = [ReferenceLine(value=0, label="0 °C")]
    ijs = Dashboard(
        id="ijsvloer",
        name="IJsvloer",
        panels=[
            _line(
                "noord", "Noord – ijsvloer", by_prefix("n_"), y_soft=(-4, 2), reference_lines=zero
            ),
            _line("zuid", "Zuid – ijsvloer", by_prefix("z_"), y_soft=(-4, 2), reference_lines=zero),
            StatPanel(id="stat_n1", type="stat", title="Noord 1", sensor="n_1"),
            StatPanel(id="stat_z1", type="stat", title="Zuid 1", sensor="z_1"),
            StatPanel(
                id="stat_lucht",
                type="stat",
                title="Lucht 1",
                sensor="lucht_1",
                show_range_min_max=True,
            ),
        ],
    )
    klimaat = Dashboard(
        id="klimaat",
        name="Klimaat en koeling",
        panels=[
            _line("lucht", "Luchttemperatuur", by_prefix("lucht_"), width="half"),
            _line("grond", "Grondtemperatuur", by_prefix("grond_"), width="half"),
            _line("vocht", "Luchtvochtigheid", by_prefix("vocht_"), width="half"),
            _line("koeling", "Koeling", by_prefix("koeling_"), width="half"),
        ],
    )
    return DashboardsFile(default="ijsvloer", dashboards=[ijs, klimaat])


def build_settings() -> SettingsFile:
    seasons = [
        Season(
            name=f"Seizoen {y}/{(y + 1) % 100:02d}", start=date(y, 11, 1), end=date(y + 1, 3, 31)
        )
        for y in (2024, 2025, 2026)
    ]
    return SettingsFile(seasons=seasons)


def write_files() -> None:
    """Regenerate the committed dev files from the generator's profiles."""
    write_atomic(DATA_DIR / FILES["meetpunten.json"], render(build_meetpunten()))
    write_atomic(DATA_DIR / FILES["dashboards.json"], render(build_dashboards()))
    write_atomic(DATA_DIR / FILES["settings.json"], render(build_settings()))


def _move_aside(local: Path) -> Path | None:
    existing = [local / d for d in ("data", "config") if (local / d).exists()]
    if not existing:
        return None
    target = local / "previous" / time.strftime("%Y%m%d-%H%M%S")
    target.mkdir(parents=True)
    for path in existing:
        shutil.move(str(path), str(target / path.name))
    return target


def seed(days: int, local: Path = LOCAL, now: int | None = None) -> None:
    """Replace `local`'s data and config with the dev files and `days` of history."""
    end = int(time.time()) if now is None else now
    start = end - days * DAY
    meetpunten = MeetpuntenFile.model_validate_json(
        (DATA_DIR / FILES["meetpunten.json"]).read_bytes()
    )
    moved = _move_aside(local)
    if moved is not None:
        print(f"[seed] moved the previous data and config to {moved}", flush=True)
    for name, source in FILES.items():
        target = local / "config" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(DATA_DIR / source, target)
    db_path = local / "data" / "wijv.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    profiles = default_profiles()
    print(f"[seed] generating {days} days for {len(profiles)} sensors…", flush=True)
    stats = write_samples(profiles, simulate(profiles, start, end), start, end, db_path, meetpunten)
    print(f"[seed] wrote {stats.samples} samples to {db_path}", flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--days", type=int, default=30, help="days of history (default 30)")
    parser.add_argument("--write-files", action="store_true", help="regenerate tools/dev_data/")
    args = parser.parse_args(argv)
    if args.write_files:
        write_files()
        print(f"Wrote the dev files to {DATA_DIR}")
    else:
        seed(args.days)
    return 0


if __name__ == "__main__":
    sys.exit(main())
