"""`/api/export.csv` (spec §5.4): time-weighted means on a fixed grid as a Dutch CSV.

The grid uses the same alignment as `/api/series` buckets, and the means come from the
same sources (rollups where complete, otherwise `aggregate()` over samples). Everything
here is synchronous and takes a (read) connection.
"""

from __future__ import annotations

import csv
import io
import re
import sqlite3
from collections.abc import Sequence
from datetime import UTC, datetime, tzinfo

from wijv_frost.rollup import Agg
from wijv_frost.series import (
    LADDER,
    SeriesInfo,
    _bucket_aggs,
    _read_state,
    _scale,
    _stored,
    bucket_windows,
)

RAW_GRID = 60
"""`bucket=raw` exports on a one-minute grid."""
MAX_ROWS = 100_000
BOM = "﻿"
LINE_END = "\r\n"
"""CRLF: what Excel writes and expects; other tools read it too."""


class TooManyRowsError(Exception):
    pass


def parse_bucket(value: str | None) -> int | None:
    """`raw` → 60, a ladder bucket → itself, missing → None (choose like the series API).

    Raises ValueError for anything else.
    """
    if value is None or value == "":
        return None
    if value == "raw":
        return RAW_GRID
    bucket = int(value)
    if bucket not in LADDER:
        raise ValueError(value)
    return bucket


def row_estimate(start: int, end: int, bucket: int) -> int:
    """Upper bound of the number of grid steps (one extra for alignment)."""
    return (end - start) // bucket + 2


def format_value(value: float, decimals: int) -> str:
    text = f"{value:.{max(decimals, 0)}f}"
    if text.startswith("-") and text.strip("-0.") == "":
        text = text[1:]  # no "-0,00"
    return text.replace(".", ",")


def format_time(ts: int, tz: tzinfo) -> str:
    return datetime.fromtimestamp(ts, tz).strftime("%d-%m-%Y %H:%M")


def _column(info: SeriesInfo) -> str:
    return f"{info.name} ({info.unit})" if info.unit else info.name


def build_csv(
    conn: sqlite3.Connection,
    infos: Sequence[SeriesInfo],
    start: int,
    end: int,
    bucket: int,
    *,
    now: int,
    tz: tzinfo | None,
) -> str:
    """The CSV text (with BOM) for [start, end) on the grid of `bucket` seconds."""
    zone = tz if tz is not None else UTC
    if row_estimate(start, end, bucket) > MAX_ROWS + 2:
        raise TooManyRowsError
    windows = bucket_windows(start, end, bucket, zone)
    if len(windows) > MAX_ROWS:
        raise TooManyRowsError
    columns: list[list[str]] = []
    conn.execute("BEGIN")  # one snapshot for all reads
    try:
        state = _read_state(conn, tz)
        for info in infos:
            s = _stored(conn, info.key)
            if s is None:
                columns.append([""] * len(windows))
                continue
            aggs = _bucket_aggs(conn, s.sensor_id, info.gap_after, windows, state, now, zone)
            columns.append(_cells(aggs, _scale(s, info), info.decimals))
    finally:
        conn.execute("COMMIT")
    out = io.StringIO()
    out.write(BOM)
    writer = csv.writer(out, delimiter=";", lineterminator=LINE_END)
    writer.writerow(["Tijd", *(_column(i) for i in infos)])
    for n, (ws, _) in enumerate(windows):
        writer.writerow([format_time(ws, zone), *(col[n] for col in columns)])
    return out.getvalue()


def _cells(aggs: Sequence[Agg | None], scale: int, decimals: int) -> list[str]:
    return [
        "" if agg is None or agg[3] == 0 else format_value(agg[2] / agg[3] / scale, decimals)
        for agg in aggs
    ]


_UNSAFE = re.compile(r"[^A-Za-z0-9-]+")


def _slug(text: str) -> str:
    return _UNSAFE.sub("_", text).strip("_")


def filename(dashboard: str, panel: str, start: int, end: int, tz: tzinfo | None) -> str:
    """`wijv_<dashboard>_<panel>_<from>_<to>.csv`, times local as `yyyymmdd-HHMM`.

    Empty (or fully unsafe) dashboard/panel parts are left out.
    """
    zone = tz if tz is not None else UTC

    def stamp(ts: int) -> str:
        return datetime.fromtimestamp(ts, zone).strftime("%Y%m%d-%H%M")

    parts = ["wijv", _slug(dashboard), _slug(panel), stamp(start), stamp(end)]
    return "_".join(p for p in parts if p) + ".csv"
