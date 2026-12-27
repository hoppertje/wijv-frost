"""Performance check for N2: rollup catch-up and `/api/series` timings on a big database.

Usage:
  python -m tools.bench_series .local/full.db [--work .local/bench.db] [--tz Europe/Amsterdam]

Copies the database (the source is never modified), runs the migrations and the rollup
catch-up (timed), then times series queries for several ranges through a read-only
connection, the way the API does.
"""

from __future__ import annotations

import argparse
import sqlite3
import statistics
import time
from pathlib import Path
from zoneinfo import ZoneInfo

from wijv_frost import db
from wijv_frost.rollup import DEFAULT_GAP_AFTER, rollup_step
from wijv_frost.series import SeriesInfo, query_series

DAY = 86400


def _copy(src: Path, dst: Path) -> None:
    for suffix in ("", "-wal", "-shm"):
        target = dst.with_name(dst.name + suffix)
        target.unlink(missing_ok=True)
    source = sqlite3.connect(src)
    dest = sqlite3.connect(dst)
    source.backup(dest)
    dest.close()
    source.close()


def _time(fn: object, repeat: int = 5) -> tuple[float, float]:
    assert callable(fn)
    times = []
    for _ in range(repeat):
        t = time.perf_counter()
        fn()
        times.append((time.perf_counter() - t) * 1000)
    return statistics.median(times), max(times)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("db", type=Path)
    parser.add_argument("--work", type=Path, default=Path(".local/bench.db"))
    parser.add_argument("--tz", default="Europe/Amsterdam")
    parser.add_argument("--keep", action="store_true", help="reuse an existing work copy")
    args = parser.parse_args(argv)
    tz = ZoneInfo(args.tz)

    if not (args.keep and args.work.exists()):
        _copy(args.db, args.work)
    conn = db.connect(args.work)
    db.migrate(conn)
    last = int(conn.execute("SELECT MAX(ts) FROM samples").fetchone()[0])
    first = int(conn.execute("SELECT MIN(ts) FROM samples").fetchone()[0])
    total = int(conn.execute("SELECT COUNT(*) FROM samples").fetchone()[0])
    print(f"{total} samples, {(last - first) / DAY:.0f} days")

    t = time.perf_counter()
    steps = 0
    longest = 0.0
    while True:
        s = time.perf_counter()
        result = rollup_step(conn, last + 1, tz, {})
        longest = max(longest, time.perf_counter() - s)
        steps += 1
        if not result.more:
            break
    print(
        f"rollup catch-up: {time.perf_counter() - t:.1f} s in {steps} steps "
        f"(longest step {longest * 1000:.0f} ms)"
    )
    conn.close()

    reader = sqlite3.connect(args.work, isolation_level=None)
    reader.execute("PRAGMA query_only=ON")
    keys = [str(r[0]) for r in reader.execute("SELECT key FROM sensors ORDER BY id")]
    infos = [SeriesInfo(k, k, None, 2, DEFAULT_GAP_AFTER) for k in keys]
    now = last + 60
    for label, span in (("24 h", DAY), ("7 d", 7 * DAY), ("30 d", 30 * DAY), ("5 y", 1826 * DAY)):
        for n in (1, 6):
            chosen = infos[:n]

            def call(chosen: list[SeriesInfo] = chosen, span: int = span) -> None:
                query_series(reader, chosen, now - span, now, now=now, tz=tz)

            body = query_series(reader, chosen, now - span, now, now=now, tz=tz)
            med, worst = _time(call)
            points = sum(len(s["points"]) for s in body["series"])
            print(
                f"{label:>5} x{n}: {body['resolution']:>6} {body['bucket'] or '':>6} "
                f"{points:>6} points  median {med:7.1f} ms  max {worst:7.1f} ms"
            )
    reader.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
