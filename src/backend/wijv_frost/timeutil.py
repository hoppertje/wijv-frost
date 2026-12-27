"""Time helpers. Everything internal is unix seconds (UTC) as int."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, tzinfo

Clock = Callable[[], int]
"""Returns the current time in whole unix seconds (UTC)."""


def system_clock() -> int:
    return int(time.time())


def parse_iso(value: str) -> int:
    """Parse an ISO 8601 timestamp (as HA sends it) to unix seconds, floored."""
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return int(dt.timestamp() // 1)


def format_iso(ts: int) -> str:
    """Unix seconds to `YYYY-MM-DDTHH:MM:SSZ`."""
    return datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def local_midnight(ts: int, tz: tzinfo) -> int:
    """Start of the local day that contains `ts` (unix seconds)."""
    d = datetime.fromtimestamp(ts, tz).date()
    return int(datetime(d.year, d.month, d.day, tzinfo=tz).timestamp())


def next_local_midnight(midnight: int, tz: tzinfo) -> int:
    """Start of the local day after the one starting at `midnight` (23/25 h on DST days)."""
    d = datetime.fromtimestamp(midnight, tz).date() + timedelta(days=1)
    return int(datetime(d.year, d.month, d.day, tzinfo=tz).timestamp())


def local_monday(ts: int, tz: tzinfo) -> int:
    """Start of the local week (Monday midnight) that contains `ts`."""
    d = datetime.fromtimestamp(ts, tz).date()
    d -= timedelta(days=d.weekday())
    return int(datetime(d.year, d.month, d.day, tzinfo=tz).timestamp())
