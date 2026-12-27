# Storage decisions

Context: about 30 sensors, event-based storage (see 20-collection.md), kept forever. Single Home Assistant add-on, replacing InfluxDB + Grafana.

## Database: SQLite
- Chosen for simplicity, crash safety (ACID) and low maintenance. Built into Python, no separate DB add-on, one file.
- Rejected:
  - InfluxDB: community add-on EOL and removed (Aug 2026).
  - VictoriaMetrics / TimescaleDB: separate add-on, more to maintain.
  - DuckDB: file format changes between versions.
  - Hand-packed compressed blobs: reinventing a TSDB, hard migrations.
- Location: `/data/wijv.db` (add-on private data folder).

## Schema
```sql
CREATE TABLE sensors (
  id   INTEGER PRIMARY KEY,
  key  TEXT NOT NULL UNIQUE      -- stable key from the JSON config, e.g. 'ijsvloer_midden'
);

CREATE TABLE samples (
  sensor_id INTEGER NOT NULL,    -- sensors.id
  ts        INTEGER NOT NULL,    -- unix seconds (UTC)
  value     INTEGER NOT NULL,    -- value × 10^decimals (e.g. -1.25 °C, 2 decimals -> -125)
  PRIMARY KEY (sensor_id, ts)
) WITHOUT ROWID;
```
- The DB holds only the key → id mapping; names, units, decimals and save settings live in the JSON config (40-config.md).
- Sensors removed from the config keep their data; re-adding the same key reconnects the history.
- **Key order changed to `(sensor_id, ts)`** (was `(ts, sensor_id)`). Reads are almost always "one sensor over a time range" (graphs, rollups, CSV, import). Now that storage is event-based instead of one row per sensor per minute, the old "all sensors of one minute on one page" benefit is small, and disk wear is not a concern on the mini-PC SSD.
- Timestamps are plain unix seconds. The frontend converts to local time. The server only uses the HA time zone to compute local-day boundaries for daily rollups.

## Precision
- Values are stored as integers with a number of decimals set per sensor (temperature 2, humidity 1, power 0).
- `decimals` is locked once a sensor has data (v1). Rescaling existing rows may come later.

## Size estimate
- A row costs roughly 15–25 bytes on disk (keys + value + B-tree overhead).
- Worst case, every sensor saving every 10 s all year: ~95M rows/year (~2 GB/year).
- Likely case: the −20 … 3 °C band (0.02 °C, 10 s) covers the whole skating season, so noisy sensors save up to every 10 s for several months. 30 sensors × 150 days × 8,640 → ~40M rows/year (~0.8 GB/year). Outside the season: 1–5 min.
- So expect roughly 0.5–1 GB per year, 3–5 GB after 5 years. That fits on the disk, but it **makes every HA backup grow by the same amount**. To recheck with real data after the first weeks and the import.

## Rollups
```sql
CREATE TABLE rollup_hour (
  sensor_id INTEGER NOT NULL,
  bucket    INTEGER NOT NULL,   -- unix seconds, start of the hour
  min       INTEGER NOT NULL,
  max       INTEGER NOT NULL,
  sum       INTEGER NOT NULL,   -- Σ value × seconds held (time-weighted)
  seconds   INTEGER NOT NULL,   -- seconds covered by data (gaps excluded)
  count     INTEGER NOT NULL,   -- number of samples
  PRIMARY KEY (sensor_id, bucket)
) WITHOUT ROWID;
-- rollup_day: same columns, bucket = unix seconds of local midnight (Europe/Amsterdam via HA config)
```
- **Time-weighted:** each sample holds its value until the next sample, at most `gap_after`. Mean = `sum / seconds`. This is correct for irregular intervals and when combining hours into days, weeks or months.
- Daily buckets follow local days (23 or 25 h on DST days).
- Hourly rollup is computed a few minutes after each hour; daily rollup after local midnight.
- Data arriving late (e.g. import) marks the affected buckets dirty, and they are recomputed.

## Writing
- `PRAGMA journal_mode=WAL`, `synchronous=NORMAL`.
- One transaction per minute with all buffered samples.
- Schema version in `PRAGMA user_version`; forward-only migrations run on add-on start, before collection starts (details in 60-architecture.md).

## Backup: hot, with writes paused
- `backup: hot`.
- `backup_pre`: calls the add-on locally to flush the buffer, run `PRAGMA wal_checkpoint(TRUNCATE)` and pause all writes. The command returns when that is done.
- HA copies `/data` normally while collection continues in memory.
- `backup_post`: resumes writing; the buffered values are committed.
- Safety: if `backup_post` never arrives, writing resumes automatically after 30 min.
- `backup_exclude`: `*.db-wal`, `*.db-shm` (empty after the checkpoint).
- No snapshot copy and no extra compression: the HA backup archive already compresses, and no extra disk space is needed.
- Restore: HA restores `/data` as a consistent DB. Data loss after restore = time since that backup.
- The JSON config (40-config.md) is part of the same add-on backup.
