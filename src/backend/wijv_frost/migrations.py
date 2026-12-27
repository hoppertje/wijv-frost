"""Numbered, forward-only schema migrations (spec §3.5).

`MIGRATIONS[n - 1]` brings the database from `user_version` n - 1 to n.
Never edit a migration that has been committed; add a new one instead.
"""

from __future__ import annotations

Migration = tuple[str, ...]

_V1: Migration = (
    # sensors.decimals: decimals of the stored values, set with the first sample of a
    # meetpunt, so the decimals lock (spec §3.6) also holds for files edited while the
    # add-on was stopped.
    """
    CREATE TABLE sensors (
      id       INTEGER PRIMARY KEY,
      key      TEXT NOT NULL UNIQUE,
      decimals INTEGER
    )
    """,
    """
    CREATE TABLE samples (
      sensor_id INTEGER NOT NULL REFERENCES sensors(id),
      ts        INTEGER NOT NULL,
      value     INTEGER,
      PRIMARY KEY (sensor_id, ts)
    ) WITHOUT ROWID
    """,
    """
    CREATE TABLE rollup_hour (
      sensor_id INTEGER NOT NULL,
      bucket    INTEGER NOT NULL,
      min       INTEGER NOT NULL,
      max       INTEGER NOT NULL,
      sum       INTEGER NOT NULL,
      seconds   INTEGER NOT NULL,
      count     INTEGER NOT NULL,
      PRIMARY KEY (sensor_id, bucket)
    ) WITHOUT ROWID
    """,
    """
    CREATE TABLE rollup_day (
      sensor_id INTEGER NOT NULL,
      bucket    INTEGER NOT NULL,
      min       INTEGER NOT NULL,
      max       INTEGER NOT NULL,
      sum       INTEGER NOT NULL,
      seconds   INTEGER NOT NULL,
      count     INTEGER NOT NULL,
      PRIMARY KEY (sensor_id, bucket)
    ) WITHOUT ROWID
    """,
    """
    CREATE TABLE rollup_dirty (
      sensor_id INTEGER NOT NULL,
      hour      INTEGER NOT NULL,
      PRIMARY KEY (sensor_id, hour)
    ) WITHOUT ROWID
    """,
    "CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT)",
)

MIGRATIONS: tuple[Migration, ...] = (_V1,)
