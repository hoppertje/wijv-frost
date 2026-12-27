"""Write buffer (spec §4.7) and backup pause/resume (spec §7).

Samples collect in memory; once per minute they are committed in one transaction. A
failed commit keeps the buffer and is retried a minute later. Entries older than 24 h
are dropped when the buffer cannot be committed. During a backup pause nothing is
written; the buffer grows and is committed on resume.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import sqlite3
from collections import deque
from dataclasses import dataclass

from wijv_frost import db
from wijv_frost.collector import Sample
from wijv_frost.logging_setup import RepeatedError
from wijv_frost.timeutil import Clock

_LOGGER = logging.getLogger(__name__)

COMMIT_INTERVAL = 60.0
MAX_BUFFER_AGE = 24 * 3600
WRITE_ERROR_AFTER = 10 * 60
BACKUP_AUTO_RESUME = 30 * 60.0


@dataclass(frozen=True)
class _Entry:
    sample: Sample
    added: int


def to_row(sample: Sample) -> db.Row:
    """Real value → stored integer (the database boundary)."""
    value = None if sample.value is None else round(sample.value * 10**sample.decimals)
    return (sample.key, sample.ts, value)


class BackupError(Exception):
    """Pausing for a backup failed (the buffer could not be committed)."""


class Writer:
    def __init__(
        self,
        database: db.Database,
        clock: Clock,
        *,
        interval: float = COMMIT_INTERVAL,
        auto_resume_after: float = BACKUP_AUTO_RESUME,
    ) -> None:
        self._db = database
        self._clock = clock
        self.interval = interval
        self.auto_resume_after = auto_resume_after
        self._buffer: deque[_Entry] = deque()
        self._lock = asyncio.Lock()
        self._errors = RepeatedError(_LOGGER, "Committing samples")
        self._auto_resume: asyncio.Task[None] | None = None
        self.paused = False
        self.last_commit: int | None = None
        self.failing_since: int | None = None
        self.dropped = 0
        """Samples dropped since the buffer overflowed (reset when commits work again)."""
        self.backup_timed_out = False
        self.keys_with_data: set[str] = set()
        self.stored_decimals: dict[str, int] = {}
        """Decimals per key as stored in the database (spec §3.6 decimals lock)."""

    # ------------------------------------------------------------------ buffer

    @property
    def lock(self) -> asyncio.Lock:
        """Held during a commit or pause; the rollup job takes it for each step."""
        return self._lock

    def add(self, sample: Sample) -> None:
        self._buffer.append(_Entry(sample, self._clock()))

    def decimals_in_use(self) -> dict[str, int]:
        """Decimals that a meetpunt's data was written with: stored or still buffered."""
        result = {e.sample.key: e.sample.decimals for e in self._buffer}
        result.update(self.stored_decimals)
        return result

    @property
    def buffer_size(self) -> int:
        return len(self._buffer)

    @property
    def write_error(self) -> bool:
        """Commits failing for 10 minutes (notification `wijv_frost_write_error`)."""
        return (
            self.failing_since is not None
            and self._clock() - self.failing_since >= WRITE_ERROR_AFTER
        )

    def _trim(self) -> None:
        limit = self._clock() - MAX_BUFFER_AGE
        dropped = 0
        while self._buffer and self._buffer[0].added < limit:
            self._buffer.popleft()
            dropped += 1
        if dropped:
            if not self.dropped:
                _LOGGER.error("Write buffer full: dropping samples older than 24 hours")
            self.dropped += dropped

    # ------------------------------------------------------------------ commits

    async def run(self) -> None:
        """Commit once per interval until cancelled."""
        while True:
            await asyncio.sleep(self.interval)
            await self.commit()

    async def commit(self, *, force: bool = False) -> bool:
        """Commit the buffer in one transaction. Returns False if it was not written."""
        async with self._lock:
            return await self._commit(force=force)

    async def _commit(self, *, force: bool = False) -> bool:
        if self.paused and not force:
            self._trim()
            return False
        if not self._buffer:
            self._mark_ok()
            return True
        batch = list(self._buffer)
        rows = [to_row(e.sample) for e in batch]
        decimals = {e.sample.key: e.sample.decimals for e in batch}
        try:
            await self._db.run(lambda conn: db.commit_samples(conn, rows, decimals))
        except sqlite3.Error as err:
            if self.failing_since is None:
                self.failing_since = self._clock()
            self._errors.failed(str(err))
            self._trim()
            return False
        for _ in batch:
            self._buffer.popleft()
        self.keys_with_data.update(key for key, _, value in rows if value is not None)
        for key, d in decimals.items():
            self.stored_decimals.setdefault(key, d)
        self._mark_ok()
        return True

    def _mark_ok(self) -> None:
        self.last_commit = self._clock()
        self.failing_since = None
        self.dropped = 0
        self._errors.recovered()

    # ------------------------------------------------------------------ backup

    async def pause(self) -> None:
        """Commit the buffer, checkpoint the WAL and stop writing (backup_pre)."""
        async with self._lock:
            if not await self._commit(force=True):
                raise BackupError("the write buffer could not be committed")
            await self._db.run(db.checkpoint_truncate)
            self.paused = True
            self.backup_timed_out = False
            self._cancel_auto_resume()
            self._auto_resume = asyncio.create_task(self._resume_later())
        _LOGGER.info("Backup started: writes paused")

    async def resume(self) -> None:
        """Resume writes and commit the buffer (backup_post)."""
        self._cancel_auto_resume()
        if self.paused:
            self.paused = False
            _LOGGER.info("Backup finished: writes resumed")
        await self.commit()

    async def _resume_later(self) -> None:
        await asyncio.sleep(self.auto_resume_after)
        _LOGGER.warning("Backup did not finish within 30 minutes: resuming writes")
        self.backup_timed_out = True
        self._auto_resume = None
        await self.resume()

    def _cancel_auto_resume(self) -> None:
        task, self._auto_resume = self._auto_resume, None
        if task is not None and task is not asyncio.current_task():
            task.cancel()

    async def close(self) -> None:
        """Shutdown: commit whatever is left, also during a pause."""
        self._cancel_auto_resume()
        with contextlib.suppress(asyncio.CancelledError):
            await self.commit(force=True)
