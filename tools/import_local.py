"""Run the InfluxDB import locally against an export file (spec §8.4 manual test).

Uses the real importer (scan, mapping analysis, run) without HA or the HTTP API, into a
scratch data/config folder. The export file is read in place, never modified.

    python tools/import_local.py --file export/homeassistant.jsonl.gz --workdir .local/m6
"""

from __future__ import annotations

import argparse
import asyncio
import shutil
import time
from pathlib import Path

from wijv_frost import db
from wijv_frost.import_mapping import NewMeetpuntDef, StartRequest
from wijv_frost.importer import Importer
from wijv_frost.runtime import AddOn
from wijv_frost.settings import Options, Settings

HERE = Path(__file__).resolve().parent


async def _wait(importer: Importer) -> None:
    last = -1.0
    while importer.busy:
        await asyncio.sleep(1)
        p = importer.progress
        if p.bytes_total:
            frac = p.bytes_read / p.bytes_total
            if frac - last >= 0.1:
                print(f"  {importer.state} {frac:.0%}", flush=True)
                last = frac


async def main(args: argparse.Namespace, path: Path) -> None:
    work = Path(args.workdir)
    settings = Settings(
        options=Options(),
        port=0,
        data_dir=work / "data",
        config_dir=work / "config",
        frontend_dir=None,
        ha_url="http://127.0.0.1:1",
        ha_token=None,
    )

    addon = AddOn(settings)
    await addon.open()
    importer = addon.importer
    try:
        st = await asyncio.to_thread(path.stat)
        if importer.scan is None or not importer.scan.matches(
            path.name, st.st_size, st.st_mtime_ns
        ):
            t = time.monotonic()
            await importer.start_scan(path)
            await _wait(importer)
            took = time.monotonic() - t
            print(f"scan: {importer.state} in {took:.0f} s {importer.message or ''}")
        else:
            print("scan: cached")
        assert importer.scan is not None
        s = importer.scan
        print(
            f"  lines {s.lines}, sources {len(s.sources)}, unparseable {s.unparseable}, "
            f"non-numeric {s.non_numeric}"
        )
        preview = await importer.preview(None)
        print(f"  mapping file: {preview['mapping_file']}")
        print(f"  problems: {preview['problems']}")
        for o in preview["overlaps"]:
            print(f"  overlap {o['key']}: {o['earlier']} / {o['later']} {o['from']}..{o['to']}")
        mapped = sum(1 for v in preview["mapping"].values() if v)
        print(f"  mapped sources: {mapped}, targets: {len(preview['targets'])}")

        request = StartRequest(
            file=path.name,
            mapping=preview["mapping"],
            new_meetpunten=[NewMeetpuntDef.model_validate(d) for d in preview["new_meetpunten"]],
        )
        for run in range(1, args.runs + 1):
            t = time.monotonic()
            await importer.start_import(request, path=path)
            await _wait(importer)
            print(f"run {run}: {importer.state} in {time.monotonic() - t:.0f} s")
            if importer.message:
                print(f"  message: {importer.message}")
            r = importer.result
            assert r is not None
            print(f"  lines {r['lines']}, unparseable {r['unparseable']}, imported {r['imported']}")
            print(f"  skipped {r['skipped']}")
            print(f"  {'meetpunt':<20}{'imported':>10}{'rows':>10}{'range':>8}{'overlap':>9}")
            for key, m in r["meetpunten"].items():
                print(
                    f"  {key:<20}{m['imported']:>10}{m['rows']:>10}"
                    f"{m['out_of_range']:>8}{m['overlap']:>9}"
                )
            total = await addon.reader.run(
                lambda c: int(c.execute("SELECT COUNT(*) FROM samples").fetchone()[0])
            )
            print(f"  samples in DB {total}, config hash {addon.config.hash('meetpunten')}")
        await addon.database.run(db.checkpoint_truncate)
        print(f"db size {db.db_size(addon.database.path) / 1e6:.0f} MB")
    finally:
        await addon.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", required=True, help="export file (.jsonl or .jsonl.gz)")
    parser.add_argument("--workdir", default=".local/m6")
    parser.add_argument("--mapping", default=str(HERE / "import_mapping.json"))
    parser.add_argument("--runs", type=int, default=1)
    args = parser.parse_args()
    import_dir = Path(args.workdir) / "config" / "import"
    import_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(args.mapping, import_dir / "mapping.json")
    asyncio.run(main(args, Path(args.file).resolve()))
