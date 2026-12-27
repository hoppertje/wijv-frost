"""Write simulated HA state events as JSON lines and/or samples into a database.

Usage:
  python -m tools.generator --size small --out generated/small-events.jsonl.gz
  python -m tools.generator --size small --db generated/small.db

With --db the events run through the real collector save rules (spec §8.1).
"""

from __future__ import annotations

import argparse
import gzip
import json
import sys
from datetime import timedelta
from pathlib import Path
from typing import TextIO

from tools.generator.profiles import SIZES, SensorProfile, default_profiles
from tools.generator.samples import write_samples
from tools.generator.simulate import SimulationOptions, simulate


def _open(path: Path) -> TextIO:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".gz":
        return gzip.open(path, "wt", encoding="utf-8", newline="\n")
    return path.open("w", encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size", choices=sorted(SIZES), default="small")
    parser.add_argument("--days", type=int, help="override the number of days")
    parser.add_argument("--sensors", type=int, help="override the number of sensors")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--out", type=Path, help="events as .jsonl or .jsonl.gz")
    parser.add_argument("--db", type=Path, help="samples database (must not exist yet)")
    args = parser.parse_args(argv)
    if args.out is None and args.db is None:
        parser.error("give --out, --db or both")
    if args.db is not None and args.db.exists():
        parser.error(f"{args.db} already exists")

    size = SIZES[args.size]
    profiles = default_profiles(args.sensors or size.sensors)
    start = int(size.start.timestamp())
    end = int((size.start + timedelta(days=args.days or size.days)).timestamp())
    options = SimulationOptions(seed=args.seed)
    if args.out is not None:
        _write_events(args.out, profiles, start, end, options)
    if args.db is not None:
        args.db.parent.mkdir(parents=True, exist_ok=True)
        stats = write_samples(
            profiles, simulate(profiles, start, end, options), start, end, args.db
        )
        print(
            f"Wrote {stats.samples} samples ({stats.end_markers} end markers) from "
            f"{stats.events} events for {len(profiles)} sensors to {args.db}; "
            f"ignored {sum(stats.ignored.values())} out-of-range values",
            file=sys.stderr,
        )
    return 0


def _write_events(
    path: Path, profiles: list[SensorProfile], start: int, end: int, options: SimulationOptions
) -> None:
    count = 0
    with _open(path) as out:
        out.write(
            json.dumps(
                {"sensors": [{"entity_id": p.entity_id, **p.attributes()} for p in profiles]},
                ensure_ascii=False,
            )
            + "\n"
        )
        for event in simulate(profiles, start, end, options):
            out.write(
                json.dumps({"ts": event.ts, "entity_id": event.entity_id, "state": event.state})
                + "\n"
            )
            count += 1
    print(f"Wrote {count} events for {len(profiles)} sensors to {path}", file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
