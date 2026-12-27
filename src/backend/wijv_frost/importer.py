"""InfluxDB import (spec §3.7): JSONL parser, scan and run as background jobs.

Reading and parsing the (gzip) file runs in a worker thread; samples are written in
batches through the database thread, each batch under the writer lock, so live commits
and rollup steps interleave with the import.
"""

from __future__ import annotations

import asyncio
import bisect
import contextlib
import gzip
import json
import logging
import math
import sqlite3
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Coroutine, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any, BinaryIO, Literal

from pydantic import ValidationError

from wijv_frost import db, messages
from wijv_frost.config_manager import (
    ConfigBrokenError,
    ConfigConflictError,
    ConfigInvalidError,
    ConfigManager,
)
from wijv_frost.config_models import EntityPeriod, MeetpuntenFile, normalize_unit
from wijv_frost.ha_history_plan import (
    FOREVER,
    FULL,
    Interval,
    covered,
    intersect,
    normalize,
    period_of,
    subtract,
    union,
)
from wijv_frost.import_mapping import (
    Analysis,
    MappingFile,
    ScanResult,
    SourceInfo,
    StartRequest,
    Target,
    analyze,
    suggestion,
    updated_config,
)
from wijv_frost.rollup import read_meta, write_meta
from wijv_frost.timeutil import Clock
from wijv_frost.writer import Writer

_LOGGER = logging.getLogger(__name__)

IMPORT_DIR = "import"
MAPPING_FILE = "mapping.json"
SCAN_META = "import_scan"
RESULT_META = "import_result"
BATCH_ROWS = 50_000
PROGRESS_EVERY = 100_000
CONFIG_RETRIES = 5

State = Literal["idle", "scanning", "checking", "importing", "done", "error"]
Job = Literal["scan", "import", "ha_check", "ha_import"]

# --------------------------------------------------------------------------- parser


@dataclass(frozen=True, slots=True)
class Point:
    source: str
    unit: str | None
    """`measurement`; `state` (no unit) becomes None."""
    ts: int
    value: float | None
    """None: the record has no numeric value (text state); it is skipped."""
    friendly_name: str | None


def parse_line(line: bytes | str) -> Point | None:
    """One JSON line of the export; None if the line cannot be parsed."""
    try:
        rec = json.loads(line)
        tags = rec["tags"]
        fields = rec["fields"]
        source = tags["domain"] + "." + tags["entity_id"]
        unit = rec["measurement"]
        time_ns = rec["time_ns"]
    except ValueError, KeyError, TypeError:
        return None
    if (
        not isinstance(source, str)
        or not isinstance(unit, str)
        or not isinstance(fields, dict)
        or not isinstance(time_ns, int)
        or isinstance(time_ns, bool)
    ):
        return None
    raw = fields.get("value")
    value: float | None = None
    if isinstance(raw, int | float) and not isinstance(raw, bool) and math.isfinite(raw):
        value = float(raw)
    name = fields.get("friendly_name_str")
    return Point(
        source,
        None if unit == "state" else unit,
        time_ns // 1_000_000_000,
        value,
        name if isinstance(name, str) else None,
    )


class LineReader:
    """Lines of a .jsonl or .jsonl.gz file; `position` = bytes of the file read so far."""

    def __init__(self, path: Path) -> None:
        self._raw: BinaryIO = path.open("rb")
        magic = self._raw.read(2)
        self._raw.seek(0)
        self._stream: BinaryIO | gzip.GzipFile = self._raw
        if magic == b"\x1f\x8b":
            self._stream = gzip.GzipFile(fileobj=self._raw)

    @property
    def position(self) -> int:
        return self._raw.tell()

    def __iter__(self) -> Iterator[bytes]:
        return iter(self._stream)

    def close(self) -> None:
        self._stream.close()
        self._raw.close()


@dataclass
class Progress:
    bytes_read: int = 0
    bytes_total: int = 0
    done: int = 0
    """HA history jobs: meetpunten processed of `total`."""
    total: int = 0
    current: str | None = None


# --------------------------------------------------------------------------- scan


@dataclass
class _Acc:
    unit_counts: Counter[str | None] = field(default_factory=Counter)
    count: int = 0
    first: int = 0
    last: int = 0
    name: str | None = None
    name_ts: int = -(2**62)
    non_numeric: int = 0


def scan_file(path: Path, progress: Progress, now: Callable[[], int]) -> ScanResult:
    """Read the file once and list every source series (blocking; run in a thread)."""
    started = time.monotonic()
    st = path.stat()
    progress.bytes_total = st.st_size
    accs: dict[str, _Acc] = defaultdict(_Acc)
    lines = bad = non_numeric = 0
    reader = LineReader(path)
    try:
        for line in reader:
            if not line.strip():
                continue
            lines += 1
            if lines % PROGRESS_EVERY == 0:
                progress.bytes_read = reader.position
            p = parse_line(line)
            if p is None:
                bad += 1
                continue
            a = accs[p.source]
            if p.value is None:
                non_numeric += 1
                a.non_numeric += 1
                continue
            if a.count == 0 or p.ts < a.first:
                a.first = p.ts
            if a.count == 0 or p.ts > a.last:
                a.last = p.ts
            a.count += 1
            a.unit_counts[p.unit] += 1
            if p.friendly_name is not None and p.ts >= a.name_ts:
                a.name, a.name_ts = p.friendly_name, p.ts
    finally:
        progress.bytes_read = reader.position
        reader.close()
    sources = [
        SourceInfo(
            source=s,
            friendly_name=a.name,
            unit=a.unit_counts.most_common(1)[0][0],
            count=a.count,
            first=a.first,
            last=a.last,
            non_numeric=a.non_numeric,
        )
        for s, a in sorted(accs.items())
        if a.count > 0
    ]
    return ScanResult(
        file=path.name,
        size=st.st_size,
        mtime_ns=st.st_mtime_ns,
        scanned_at=now(),
        duration=round(time.monotonic() - started, 1),
        lines=lines,
        unparseable=bad,
        non_numeric=non_numeric,
        sources=sources,
    )


# --------------------------------------------------------------------------- run


@dataclass
class KeyStats:
    imported: int = 0
    out_of_range: int = 0
    after_live: int = 0
    overlap: int = 0
    unit_mismatch: int = 0
    existing: int = 0
    replaced: int = 0
    """HA samples of a lower detail level deleted before writing."""


@dataclass
class KeyLevels:
    """Detail levels (§3.8) around the import of one existing meetpunt."""

    existing: list[Interval] = field(default_factory=list)
    """Time covered by data of `ha_states` periods: points there are skipped."""
    states: list[Interval] = field(default_factory=list)
    """`ha_states` periods: the import periods are cut around them."""
    dels: list[Interval] = field(default_factory=list)
    """Lower-level (`ha_5min`/`ha_hour`) time inside the import ranges: its samples are
    deleted before writing and its periods cut back."""


def import_ranges(analysis: Analysis, key: str) -> list[Interval]:
    """The time the import decides for `key`: its sources' owned intervals before the
    live cutoff."""
    t = analysis.targets[key]
    ranges = union(*(analysis.owned.get(s, []) for s in t.sources))
    return ranges if t.cutoff is None else intersect(ranges, [(-FOREVER, t.cutoff)])


def read_levels(
    conn: sqlite3.Connection, analysis: Analysis, config: MeetpuntenFile
) -> dict[str, KeyLevels]:
    """Per existing mapped meetpunt: the HA data the import must respect (read only)."""
    out: dict[str, KeyLevels] = {}
    for m in config.meetpunten:
        if m.key not in analysis.targets:
            continue
        periods = [period_of(p) for p in m.entities]
        states = normalize((p.start, p.stop) for p in periods if p.source == "ha_states")
        lower = normalize((p.start, p.stop) for p in periods if p.level > FULL)
        sid = db.sensor_id(conn, m.key)
        existing: list[Interval] = []
        if sid is not None:
            for a, b in states:
                points = [
                    (int(t), v)
                    for t, v in conn.execute(
                        "SELECT ts, value FROM samples WHERE sensor_id = ? AND ts >= ? "
                        "AND ts < ? ORDER BY ts",
                        (sid, a, b),
                    )
                ]
                existing.extend(intersect(covered(points, m.gap_after), [(a, b)]))
        dels = intersect(import_ranges(analysis, m.key), lower)
        out[m.key] = KeyLevels(normalize(existing), states, dels)
    return out


def cut_lower(config: MeetpuntenFile, cuts: Mapping[str, list[Interval]]) -> MeetpuntenFile:
    """The meetpunten file with the `ha_5min`/`ha_hour` periods cut back where the
    import replaced their samples (trimmed, split or dropped)."""
    if not any(cuts.values()):
        return config
    out = config.model_copy(deep=True)
    for m in out.meetpunten:
        ranges = cuts.get(m.key)
        if not ranges:
            continue
        kept: list[EntityPeriod] = []
        for e in m.entities:
            p = period_of(e)
            if p.level == FULL:
                kept.append(e)
                continue
            for a, b in subtract([(p.start, p.stop)], ranges):
                kept.append(
                    EntityPeriod.model_validate(
                        {
                            "entity_id": p.entity_id,
                            "from": _utc(a),
                            "to": None if p.end is None and b == FOREVER else _utc(b),
                            "source": p.source,
                        }
                    )
                )
        m.entities = sorted(kept, key=lambda e: e.from_)
    return MeetpuntenFile.model_validate(out.model_dump(by_alias=True))


def _utc(ts: int) -> datetime:
    return datetime.fromtimestamp(ts, UTC)


@dataclass
class _SourcePlan:
    target: Target
    unit: str | None
    factor: int
    starts: list[int]
    ends: list[int]
    stats: KeyStats
    existing_starts: list[int]
    existing_ends: list[int]
    piece_starts: list[int]
    piece_ends: list[int]
    spans: list[list[int] | None]
    """Per piece (owned interval outside `ha_states` periods): [first, last] imported
    ts, or None."""


def _inside(starts: list[int], ends: list[int], ts: int) -> int:
    """Index of the interval holding ts, or -1."""
    i = bisect.bisect_right(starts, ts) - 1
    return i if i >= 0 and ts < ends[i] else -1


class BatchReader:
    """Turns the file into batches of rows for the mapped sources (blocking; thread)."""

    def __init__(
        self,
        path: Path,
        analysis: Analysis,
        progress: Progress,
        levels: Mapping[str, KeyLevels] | None = None,
    ) -> None:
        self.stats: dict[str, KeyStats] = {k: KeyStats() for k in analysis.targets}
        self.plans: dict[str, _SourcePlan] = {}
        levels = levels or {}
        for key, t in analysis.targets.items():
            lv = levels.get(key, KeyLevels())
            for s in t.sources:
                owned = analysis.owned.get(s, [])
                pieces = subtract(owned, lv.states)
                self.plans[s] = _SourcePlan(
                    t,
                    t.unit,
                    10**t.decimals,
                    [a for a, _ in owned],
                    [b for _, b in owned],
                    self.stats[key],
                    [a for a, _ in lv.existing],
                    [b for _, b in lv.existing],
                    [a for a, _ in pieces],
                    [b for _, b in pieces],
                    [None] * len(pieces),
                )
        self.lines = self.unparseable = self.non_numeric = self.unmapped = 0
        self._progress = progress
        progress.bytes_total = path.stat().st_size
        self._reader = LineReader(path)
        self._lines = iter(self._reader)
        self.done = False

    def close(self) -> None:
        self._reader.close()

    def next_batch(self, size: int = BATCH_ROWS) -> list[db.Row]:
        rows: list[db.Row] = []
        plans = self.plans
        for line in self._lines:
            if not line.strip():
                continue
            self.lines += 1
            if self.lines % PROGRESS_EVERY == 0:
                self._progress.bytes_read = self._reader.position
            p = parse_line(line)
            if p is None:
                self.unparseable += 1
                continue
            if p.value is None:
                self.non_numeric += 1
                continue
            plan = plans.get(p.source)
            if plan is None:
                self.unmapped += 1
                continue
            st = plan.stats
            t = plan.target
            ts = p.ts
            if normalize_unit(p.unit) != plan.unit:
                st.unit_mismatch += 1
                continue
            if t.cutoff is not None and ts >= t.cutoff:
                st.after_live += 1
                continue
            if _inside(plan.starts, plan.ends, ts) < 0:
                st.overlap += 1
                continue
            if _inside(plan.existing_starts, plan.existing_ends, ts) >= 0:
                st.existing += 1
                continue
            v = p.value
            if (t.valid_min is not None and v < t.valid_min) or (
                t.valid_max is not None and v > t.valid_max
            ):
                st.out_of_range += 1
                continue
            rows.append((t.key, ts, round(v * plan.factor)))
            st.imported += 1
            i = _inside(plan.piece_starts, plan.piece_ends, ts)
            if i < 0:
                pass  # in an outage of an `ha_states` period: no import period there
            elif (span := plan.spans[i]) is None:
                plan.spans[i] = [ts, ts]
            elif ts < span[0]:
                span[0] = ts
            elif ts > span[1]:
                span[1] = ts
            if len(rows) >= size:
                return rows
        self.done = True
        self._progress.bytes_read = self._reader.position
        return rows

    def periods(self) -> dict[str, list[tuple[str, int, int]]]:
        """Per key: (source, first, last) of the imported points per piece."""
        out: dict[str, list[tuple[str, int, int]]] = defaultdict(list)
        for source, plan in self.plans.items():
            for span in plan.spans:
                if span is not None:
                    out[plan.target.key].append((source, span[0], span[1]))
        return {k: sorted(v, key=lambda x: x[1]) for k, v in out.items()}


def count_rows(conn: sqlite3.Connection, cutoffs: Mapping[str, int | None]) -> dict[str, int]:
    """Stored samples per key (before its live cutoff)."""
    out: dict[str, int] = {}
    for key, cutoff in cutoffs.items():
        row = conn.execute(
            "SELECT COUNT(*) FROM samples JOIN sensors ON sensors.id = samples.sensor_id "
            "WHERE sensors.key = ? AND samples.ts < ? AND samples.value IS NOT NULL",
            (key, cutoff if cutoff is not None else 2**62),
        ).fetchone()
        out[key] = int(row[0])
    return out


# --------------------------------------------------------------------------- job


class ImportRequestError(Exception):
    """A request the importer refuses: HTTP status, error code, Dutch message."""

    def __init__(self, status: int, code: str, message: str, **extra: Any) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.extra = extra


def valid_file_name(name: str) -> bool:
    return (
        bool(name)
        and "/" not in name
        and "\\" not in name
        and name not in (".", "..")
        and not name.startswith(".")
        and "\x00" not in name
    )


class Importer:
    """State of the scan and import jobs; one job at a time."""

    def __init__(
        self,
        config_dir: Path,
        database: db.Database,
        reader: db.ReadPool,
        writer: Writer,
        config: ConfigManager,
        clock: Clock,
        spawn: Callable[[Coroutine[Any, Any, None]], None],
    ) -> None:
        self.dir = config_dir / IMPORT_DIR
        self._db = database
        self._reader = reader
        self._writer = writer
        self._config = config
        self._clock = clock
        self._spawn = spawn
        self.state: State = "idle"
        self.job: Job | None = None
        self.file: str | None = None
        self.progress = Progress()
        self.started_at: int | None = None
        self.finished_at: int | None = None
        self.message: str | None = None
        self.scan: ScanResult | None = None
        self.result: dict[str, Any] | None = None

    @property
    def busy(self) -> bool:
        return self.state in ("scanning", "checking", "importing")

    # ------------------------------------------------------------------ persistence

    async def load(self) -> None:
        """Restore the cached scan and the last import result from `meta`."""

        def _read(conn: sqlite3.Connection) -> tuple[str | None, str | None]:
            return read_meta(conn, SCAN_META), read_meta(conn, RESULT_META)

        scan_raw, result_raw = await self._db.run(_read)
        if scan_raw is not None:
            with contextlib.suppress(ValidationError):
                self.scan = ScanResult.model_validate_json(scan_raw)
        if result_raw is not None:
            with contextlib.suppress(ValueError):
                saved = json.loads(result_raw)
                self.result = saved.get("result")
                self.file = saved.get("file")
                job = saved.get("job")
                self.job = job if job in ("import", "ha_check", "ha_import") else "import"
                self.started_at = saved.get("started_at")
                self.finished_at = saved.get("finished_at")
                self.message = saved.get("message")
                if saved.get("state") in ("importing", "checking"):
                    self.state = "error"
                    self.message = (
                        messages.IMPORT_INTERRUPTED
                        if self.job == "import"
                        else messages.HA_HISTORY_INTERRUPTED
                    )
                else:
                    self.state = "error" if saved.get("state") == "error" else "done"

    async def _save_meta(self, key: str, value: str) -> None:
        await self._db.run(lambda conn: write_meta(conn, key, value))

    async def _save_result(self) -> None:
        body = {
            "state": self.state,
            "job": self.job,
            "file": self.file,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "message": self.message,
            "result": self.result,
        }
        await self._save_meta(RESULT_META, json.dumps(body, ensure_ascii=False))

    # ------------------------------------------------------------------ files

    def _list_files(self) -> list[dict[str, Any]]:
        if not self.dir.is_dir():
            return []
        out = []
        for p in sorted(self.dir.iterdir()):
            if p.is_file() and p.name != MAPPING_FILE and valid_file_name(p.name):
                st = p.stat()
                scanned = self.scan is not None and self.scan.matches(
                    p.name, st.st_size, st.st_mtime_ns
                )
                out.append(
                    {
                        "name": p.name,
                        "size": st.st_size,
                        "mtime": int(st.st_mtime),
                        "scanned": scanned,
                    }
                )
        return out

    async def files(self) -> dict[str, Any]:
        files = await asyncio.to_thread(self._list_files)
        mapping = await asyncio.to_thread((self.dir / MAPPING_FILE).is_file)
        return {"dir": str(self.dir), "files": files, "mapping_file": mapping}

    async def resolve(self, name: object) -> Path:
        if not isinstance(name, str) or not valid_file_name(name):
            raise ImportRequestError(400, "bad_file", messages.ERROR_IMPORT_FILE)
        path = self.dir / name
        if not await asyncio.to_thread(path.is_file):
            raise ImportRequestError(404, "file_not_found", messages.ERROR_IMPORT_FILE)
        return path

    def begin_ha(self, job: Literal["ha_check", "ha_import"]) -> None:
        """Take the one job slot for an HA history job (spec §3.8)."""
        self._check_idle()
        self.state = "checking" if job == "ha_check" else "importing"
        self.job = job
        self.file = None
        self.progress = Progress()
        self.started_at = self._clock()
        self.finished_at = None
        self.message = None
        self.result = None

    async def finish_ha(
        self, state: Literal["done", "error"], message: str | None, result: dict[str, Any] | None
    ) -> None:
        self.state = state
        self.message = message
        self.result = result
        self.finished_at = self._clock()
        with contextlib.suppress(sqlite3.Error):
            await self._save_result()

    async def save_progress_state(self) -> None:
        """Persist the running state, so a stop shows "onderbroken" after a restart."""
        await self._save_result()

    def _check_idle(self) -> None:
        if self.busy:
            raise ImportRequestError(409, "busy", messages.ERROR_IMPORT_BUSY)

    def _begin(self, state: State, path: Path) -> None:
        if self.job in ("ha_check", "ha_import"):
            self.result = None  # the status shows one result: not an HA one after a scan
        self.state = state
        self.job = "scan" if state == "scanning" else "import"
        self.file = path.name
        self.progress = Progress()
        self.started_at = self._clock()
        self.finished_at = None
        self.message = None

    # ------------------------------------------------------------------ scan

    async def start_scan(self, path: Path) -> None:
        self._check_idle()
        self._begin("scanning", path)
        self._spawn(self._scan(path))

    async def _scan(self, path: Path) -> None:
        try:
            scan = await asyncio.to_thread(scan_file, path, self.progress, self._clock)
            await self._save_meta(SCAN_META, scan.model_dump_json())
        except (OSError, EOFError, sqlite3.Error) as err:
            _LOGGER.warning("Import scan of %s failed: %s", path.name, err)
            self.state = "error"
            self.message = messages.IMPORT_SCAN_FAILED.format(error=err)
        else:
            self.scan = scan
            self.state = "done"
            _LOGGER.info(
                "Import scan of %s: %d lines, %d series, %d unparseable in %.0f s",
                path.name,
                scan.lines,
                len(scan.sources),
                scan.unparseable,
                scan.duration,
            )
        finally:
            self.finished_at = self._clock()

    async def _current_scan(self, path: Path) -> ScanResult:
        st = await asyncio.to_thread(path.stat)
        if self.scan is None or not self.scan.matches(path.name, st.st_size, st.st_mtime_ns):
            raise ImportRequestError(409, "scan_required", messages.ERROR_IMPORT_NO_SCAN)
        return self.scan

    # ------------------------------------------------------------------ preview

    def _mapping_file(self) -> tuple[MappingFile | None, list[str]]:
        path = self.dir / MAPPING_FILE
        if not path.is_file():
            return None, []
        try:
            return MappingFile.model_validate_json(path.read_bytes()), []
        except ValidationError as err:
            return None, [
                f"{'.'.join(str(x) for x in e['loc'])}: {e['msg']}".lstrip(": ")
                for e in err.errors()
            ]
        except OSError as err:
            return None, [str(err)]

    async def preview(self, request: StartRequest | None) -> dict[str, Any]:
        """Source series with the pre-filled (or given) mapping, overlaps and problems."""
        if self.scan is None:
            raise ImportRequestError(409, "scan_required", messages.ERROR_IMPORT_NO_SCAN)
        scan = self.scan
        await self._config.check_changes()
        config = self._config.meetpunten
        existing = {m.key for m in config.meetpunten}
        mapping_file, file_errors = await asyncio.to_thread(self._mapping_file)
        unknown_sources: list[str] = []
        scanned = {s.source for s in scan.sources}
        if request is None:
            given = mapping_file.mapping if mapping_file is not None else {}
            defs = mapping_file.meetpunten if mapping_file is not None else []
            unknown_sources = sorted(s for s in given if s not in scanned)
            mapping = {s.source: given.get(s.source) for s in scan.sources}
        else:
            mapping, defs = dict(request.mapping), request.new_meetpunten
        new_defs = [d for d in defs if d.key not in existing]
        analysis = analyze(scan, mapping, new_defs, config, self._writer.decimals_in_use())
        taken = set(existing) | {d.key for d in new_defs}
        sources = []
        for s in scan.sources:
            item = s.model_dump()
            item["mapping"] = mapping.get(s.source)
            item["suggested"] = suggestion(s, taken)
            sources.append(item)
        return {
            "file": scan.file,
            "size": scan.size,
            "scanned_at": scan.scanned_at,
            "lines": scan.lines,
            "unparseable": scan.unparseable,
            "non_numeric": scan.non_numeric,
            "sources": sources,
            "mapping": mapping,
            "new_meetpunten": [d.model_dump() for d in new_defs],
            "targets": {
                k: {
                    "unit": t.unit,
                    "decimals": t.decimals,
                    "valid_min": t.valid_min,
                    "valid_max": t.valid_max,
                    "live_from": t.cutoff,
                    "new": t.new is not None,
                    "sources": t.sources,
                }
                for k, t in analysis.targets.items()
            },
            "overlaps": analysis.overlaps,
            "problems": analysis.problems,
            "mapping_file": {
                "present": mapping_file is not None or bool(file_errors),
                "errors": file_errors,
                "unknown_sources": unknown_sources,
            },
        }

    # ------------------------------------------------------------------ run

    async def start_import(self, request: StartRequest, path: Path | None = None) -> None:
        """Validate the mapping and start the import job (path: override for tools)."""
        self._check_idle()
        if path is None:
            path = await self.resolve(request.file)
        scan = await self._current_scan(path)
        await self._config.check_changes()
        config = self._config.meetpunten
        existing = {m.key for m in config.meetpunten}
        new_defs = [d for d in request.new_meetpunten if d.key not in existing]
        analysis = analyze(scan, request.mapping, new_defs, config, self._writer.decimals_in_use())
        if not analysis.ok:
            raise ImportRequestError(
                422, "invalid_mapping", messages.ERROR_IMPORT_INVALID, problems=analysis.problems
            )
        if not analysis.targets:
            raise ImportRequestError(422, "empty_mapping", messages.ERROR_IMPORT_EMPTY)
        self._check_idle()  # again: another request may have started a job meanwhile
        self._begin("importing", path)
        self.result = None
        await self._save_result()
        self._spawn(self._run(path, analysis))

    async def _locked[T](self, fn: Callable[[sqlite3.Connection], T]) -> T:
        """Run a write under the writer lock (waits while writes are paused)."""
        while True:
            async with self._writer.lock:
                if not self._writer.paused:
                    return await self._db.run(fn)
            await asyncio.sleep(1)

    async def _write(self, rows: list[db.Row], decimals: dict[str, int]) -> None:
        """Commit one batch under the writer lock."""
        await self._locked(lambda conn: db.commit_samples(conn, rows, decimals))

    async def _replace_lower(self, levels: Mapping[str, KeyLevels]) -> dict[str, int]:
        """Delete the lower-level HA samples inside the import ranges (§3.7, §3.8)."""
        replaced: dict[str, int] = {}
        for key, lv in levels.items():
            if lv.dels:
                replaced[key] = await self._locked(
                    partial(db.delete_ranges, key=key, ranges=lv.dels)
                )
        return replaced

    async def _run(self, path: Path, analysis: Analysis) -> None:
        started = time.monotonic()
        decimals = {k: t.decimals for k, t in analysis.targets.items()}
        reader: BatchReader | None = None
        try:
            config = self._config.meetpunten
            levels = await self._reader.run(lambda conn: read_levels(conn, analysis, config))
            replaced = await self._replace_lower(levels)
            reader = await asyncio.to_thread(BatchReader, path, analysis, self.progress, levels)
            for key, n in replaced.items():
                reader.stats[key].replaced = n
            batch = await asyncio.to_thread(reader.next_batch)
            while batch:
                nxt = (
                    None
                    if reader.done
                    else asyncio.create_task(asyncio.to_thread(reader.next_batch))
                )
                try:
                    await self._write(batch, decimals)
                except BaseException:
                    if nxt is not None:
                        nxt.cancel()
                    raise
                batch = await nxt if nxt is not None else []
            for key, d in decimals.items():
                self._writer.stored_decimals.setdefault(key, d)
            self._writer.keys_with_data.update(k for k, s in reader.stats.items() if s.imported > 0)
            cuts = {k: lv.dels for k, lv in levels.items()}
            config_error = await self._update_config(analysis, reader.periods(), cuts)
            cutoffs = {k: t.cutoff for k, t in analysis.targets.items()}
            rows = await self._reader.run(lambda conn: count_rows(conn, cutoffs))
            self.result = self._result(reader, analysis, rows, time.monotonic() - started)
            if config_error is not None:
                self.state = "error"
                self.message = messages.IMPORT_CONFIG_FAILED.format(error=config_error)
            else:
                self.state = "done"
            _LOGGER.info(
                "Import of %s: %d points into %d meetpunten in %.0f s",
                path.name,
                self.result["imported"],
                len(analysis.targets),
                self.result["duration"],
            )
        except (OSError, EOFError, sqlite3.Error) as err:
            _LOGGER.warning("Import of %s failed: %s", path.name, err)
            self.state = "error"
            self.message = messages.IMPORT_FAILED.format(error=err)
        finally:
            if reader is not None:
                await asyncio.to_thread(reader.close)
            self.finished_at = self._clock()
            if self.state != "importing":
                with contextlib.suppress(sqlite3.Error):
                    await self._save_result()

    async def _update_config(
        self,
        analysis: Analysis,
        periods: dict[str, list[tuple[str, int, int]]],
        cuts: Mapping[str, list[Interval]],
    ) -> str | None:
        """Create meetpunten, cut back the replaced lower-level periods and write the
        import entity periods; returns an error or None."""
        last = ""
        for _ in range(CONFIG_RETRIES):
            await self._config.check_changes()
            try:
                current = cut_lower(self._config.meetpunten, cuts)
                new = updated_config(current, analysis.targets, periods)
                await self._config.save(
                    "meetpunten",
                    new.model_dump(mode="json", by_alias=True),
                    self._config.hash("meetpunten"),
                )
            except ConfigConflictError as err:
                last = str(err)
                continue
            except (ConfigInvalidError, ConfigBrokenError, ValidationError) as err:
                return str(err)
            return None
        return last

    @staticmethod
    def _result(
        reader: BatchReader, analysis: Analysis, rows: Mapping[str, int], duration: float
    ) -> dict[str, Any]:
        per_key: dict[str, dict[str, Any]] = {}
        totals: Counter[str] = Counter()
        for key, st in sorted(reader.stats.items()):
            t = analysis.targets[key]
            counts = {
                "imported": st.imported,
                "out_of_range": st.out_of_range,
                "after_live": st.after_live,
                "overlap": st.overlap,
                "unit_mismatch": st.unit_mismatch,
                "existing": st.existing,
                "replaced": st.replaced,
            }
            totals.update(counts)
            per_key[key] = {
                **counts,
                "rows": rows.get(key, 0),
                "created": t.new is not None,
                "sources": t.sources,
            }
        return {
            "duration": round(duration, 1),
            "lines": reader.lines,
            "unparseable": reader.unparseable,
            "imported": totals["imported"],
            "replaced": totals["replaced"],
            "skipped": {
                "out_of_range": totals["out_of_range"],
                "after_live": totals["after_live"],
                "overlap": totals["overlap"],
                "unit_mismatch": totals["unit_mismatch"],
                "existing": totals["existing"],
                "non_numeric": reader.non_numeric,
                "unmapped": reader.unmapped,
            },
            "meetpunten": per_key,
        }

    # ------------------------------------------------------------------ status

    def status(self) -> dict[str, Any]:
        p = self.progress
        progress = None
        if self.busy and p.bytes_total:
            progress = round(min(1.0, p.bytes_read / p.bytes_total), 4)
        elif self.busy and p.total:
            progress = round(min(1.0, p.done / p.total), 4)
        elif self.state == "done":
            progress = 1.0
        scan = None
        if self.scan is not None:
            scan = {
                "file": self.scan.file,
                "size": self.scan.size,
                "scanned_at": self.scan.scanned_at,
                "duration": self.scan.duration,
                "lines": self.scan.lines,
                "sources": len(self.scan.sources),
                "unparseable": self.scan.unparseable,
                "non_numeric": self.scan.non_numeric,
            }
        return {
            "state": self.state,
            "job": self.job,
            "file": self.file,
            "progress": progress,
            "bytes_read": p.bytes_read,
            "bytes_total": p.bytes_total,
            "done": p.done,
            "total": p.total,
            "current": p.current,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "message": self.message,
            "scan": scan,
            "result": self.result,
        }
