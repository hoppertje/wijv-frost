# Architecture decisions

## Overview
One add-on container running one Python process (asyncio, aiohttp):
1. **Collector:** WebSocket client to Home Assistant, applies the save rules (20-collection.md).
2. **Writer:** commits buffered samples to SQLite once per minute; pauses during backups.
3. **Rollup job:** hourly and daily rollups, plus recomputing dirty buckets.
4. **Config manager:** loads, validates and writes the JSON config files (40-config.md).
5. **Health publisher:** publishes the add-on's own status as HA sensors.
6. **Web server:** REST API + static frontend, shown in the HA sidebar via Ingress.

## Technology
**Backend**
- Python (version of the HA base image), aiohttp (HTTP server **and** WebSocket client to HA in one library).
- pydantic v2: validation of the JSON config files and API input.
- stdlib `sqlite3`, `zoneinfo` + tzdata.
- FastAPI was considered: fine for the HTTP side, but it would need uvicorn plus a separate WebSocket client. With ~12 endpoints, aiohttp keeps the dependencies smaller.

**Frontend**
- TypeScript + Vite + Preact (small React-like library) + ECharts (pinned).
- Built to static files during the add-on image build; no Node.js at runtime.

## Add-on config
- `slug: wijv_frost`, `ingress: true`, `panel_icon: mdi:chart-line`, `panel_title: Grafieken`, `panel_admin: false`.
- `homeassistant_api: true` → `SUPERVISOR_TOKEN` for the HA WebSocket and REST API.
- `map: addon_config:rw` → JSON config in `/config`.
- `backup: hot`, `backup_pre` / `backup_post` (pause/resume writes), `backup_exclude: ["*.db-wal", "*.db-shm"]`.
- `arch: [amd64]`.
- **Options tab:** only `log_level` (`debug` / `info` / `warning` / `error`, default `info`). Everything else is set in the UI / JSON files.

## Health in Home Assistant
The add-on publishes its status via the HA REST API (`POST /api/states/...`):

| Entity | Value |
|---|---|
| `sensor.wijv_frost_status` | `ok` / `error` (attribute: error text) |
| `sensor.wijv_frost_last_write` | timestamp of the last successful commit |
| `sensor.wijv_frost_db_size` | database size in MB |

- Updated once per minute and again after an HA restart (these entities are not stored by HA across restarts).
- In addition, the add-on creates/dismisses HA persistent notifications for its own problems (see 90-deploy.md). No sensor alerting in the add-on.

## Error handling
- **Database write fails** (disk full, locked, I/O error): keep samples in memory, retry every minute, set status `error`, log once per error type (not every retry). Buffer holds up to 24 h; after that, the oldest samples are dropped (logged).
- **HA connection lost:** reconnect with backoff (1 s → max 60 s); time without a connection becomes a gap.
- **Invalid JSON config:** keep the last valid version, show the error in the UI and the status sensor.
- **Unexpected exception in a task:** log it, restart that task; the process keeps running.

## Schema migrations
- Forward-only numbered migrations, version in `PRAGMA user_version`, run automatically at startup before collection starts.
- No own copy of the DB before migrating (too slow and too big at 3–5 GB). The docs tell users to enable HA's **"Back up before update"** for this add-on.
- A failed migration rolls back its transaction, sets status `error` and the add-on does not start collecting.

## Logging
- Output to stdout (HA add-on log). Kept very small.
- `info` (default): startup line (version, number of sensors, DB size), HA connection lost / restored, backup pause / resume, warnings and errors.
- No logging per value, per minute or per rollup at `info`; that detail is only at `debug`.
- Repeated identical errors are logged once, then a summary when they stop.

## API (v1)
| Method | Path | Purpose |
|---|---|---|
| GET | `/api/entities` | HA entities available to log (picker, numeric only) |
| GET/PUT | `/api/sensors` | Read/save `sensors.json` (conflict if changed on disk) |
| GET/PUT | `/api/dashboards` | Read/save `dashboards.json` (same rule) |
| GET/PUT | `/api/settings` | Read/save `settings.json` (same rule) |
| GET | `/api/series?sensors=&from=&to=` | Raw or bucketed points per sensor (see 50-graphs.md); gaps as nulls |
| GET | `/api/current?sensors=` | Latest value + timestamp (stat panel) |
| GET | `/api/export.csv?sensors=&from=&to=` | Same buckets as the chart, time-weighted means |
| POST | `/api/import` | Start the InfluxDB import (format to be decided) |
| GET | `/api/status` | Health: HA connection, last write, buffer size, DB size, config errors |
| POST | `/internal/backup/pause`, `/internal/backup/resume` | Called by `backup_pre`/`backup_post`; accepted only from inside the container |

- Ingress requests are accepted only from the Supervisor's Ingress proxy address.

## UI screens (v1)
1. **Sensors:** pick HA entities, set key, name, unit, decimals, save settings and bands.
2. **Dashboard view:** dashboard dropdown, page-wide time picker (see 50-graphs.md), refresh, theme toggle; all time-series panels share the timeline.
3. **Dashboard edit mode:** add panel → type → sensors → options; reorder with up/down; width full/half/third.
4. **Settings:** seasons (name, start, end).
5. **Status / import:** health info and the one-time InfluxDB import.
6. **Uitleg:** static Dutch help page (contents in 90-deploy.md).
