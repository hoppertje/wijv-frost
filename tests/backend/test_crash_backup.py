"""Crash and backup tests (spec §8.3).

Crash: a child process commits batches through the real writer path and is killed
mid-commit; the database must pass `integrity_check` and hold every batch reported as
committed (so at most the last minute's buffer is lost).

Backup: pause → copy /data without -wal/-shm → resume; the copy passes
`integrity_check` and contains all committed data.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import sqlite3
import subprocess
import sys
import textwrap
import time
from pathlib import Path

from wijv_frost import db
from wijv_frost.collector import Sample
from wijv_frost.writer import Writer

ROOT = Path(__file__).resolve().parents[2]

CHILD = textwrap.dedent(
    """
    import sys
    from pathlib import Path
    from wijv_frost import db
    from wijv_frost.collector import Sample
    from wijv_frost.writer import to_row

    conn = db.connect(Path(sys.argv[1]))
    db.migrate(conn)
    batch_size = 20_000
    batch = 0
    while True:
        base = batch * batch_size
        rows = [to_row(Sample(f"s{i % 30}", base + i, i / 100, 2)) for i in range(batch_size)]
        db.commit_samples(conn, rows)
        print(batch, flush=True)
        batch += 1
    """
)


def test_kill_during_commit_keeps_database_intact(tmp_path: Path) -> None:
    path = tmp_path / "wijv.db"
    env = {"PYTHONPATH": str(ROOT / "src" / "backend")}
    for attempt in range(3):
        proc = subprocess.Popen(
            [sys.executable, "-c", CHILD, str(path)],
            stdout=subprocess.PIPE,
            text=True,
            env={**os.environ, **env},
        )
        assert proc.stdout is not None
        committed = -1
        deadline = time.monotonic() + 30
        # let a few batches commit, then kill somewhere inside the next one
        while committed < 2 + attempt and time.monotonic() < deadline:
            line = proc.stdout.readline()
            if not line:
                break
            committed = int(line)
        time.sleep(0.01 * attempt)
        proc.kill()
        proc.wait()
        assert committed >= 2 + attempt, "child did not commit"
        conn = sqlite3.connect(path)
        try:
            assert db.integrity_ok(conn)
            count = conn.execute("SELECT count(*) FROM samples").fetchone()[0]
            # every batch reported as committed is there; a killed batch is all or nothing
            assert count >= (committed + 1) * 20_000
            assert count % 20_000 == 0
        finally:
            conn.close()
        path.unlink()
        for extra in ("-wal", "-shm"):
            path.with_name(path.name + extra).unlink(missing_ok=True)


def test_backup_copy_is_consistent(tmp_path: Path) -> None:
    data = tmp_path / "data"
    copy = tmp_path / "copy"

    async def main() -> None:
        clock = [1_767_225_600]
        database = db.Database(data / "wijv.db")
        await database.run(db.migrate)
        writer = Writer(database, lambda: clock[0], auto_resume_after=60)
        for i in range(5000):
            writer.add(Sample(f"s{i % 10}", clock[0] + i, i / 10, 1))
        await writer.commit()
        for i in range(5000, 6000):
            writer.add(Sample(f"s{i % 10}", clock[0] + i, i / 10, 1))
        await writer.pause()  # commits the buffer, checkpoints the WAL
        writer.add(Sample("s0", clock[0] + 10_000, 1.0, 1))  # arrives during the backup
        shutil.copytree(data, copy, ignore=shutil.ignore_patterns("*.db-wal", "*.db-shm"))
        await writer.resume()
        await writer.close()
        await database.close()

    asyncio.run(main())
    conn = sqlite3.connect(copy / "wijv.db")
    try:
        assert db.integrity_ok(conn)
        assert conn.execute("SELECT count(*) FROM samples").fetchone()[0] == 6000
    finally:
        conn.close()
    conn = sqlite3.connect(data / "wijv.db")
    try:
        assert conn.execute("SELECT count(*) FROM samples").fetchone()[0] == 6001
    finally:
        conn.close()
