# WIJV FROST – Specification v1

**FROST: Frozen Rink Observation & Sensor Timeline.** Home Assistant add-on that stores long-term sensor data of the Winterswijk ice rink and shows it in linked graphs. Replaces InfluxDB + Grafana.

This spec consolidates the decisions in `docs/decisions/`. Where they differ, this spec wins. No code is part of this document; examples of JSON and file formats are normative.

---

## 1. Requirements

### 1.1 Goals
- G1. Store numeric sensor data from Home Assistant indefinitely (5+ years) with high detail around 0 °C.
- G2. Show the data in dashboards with several graphs that share one timeline (zoom/pan together).
- G3. Configure sensors and dashboards in the UI; configuration is plain JSON that can be kept in git.
- G4. Import the historic InfluxDB v1 data once, and fill the remaining history from Home Assistant's recorder.
- G5. Low maintenance: one add-on, one process, survives restarts, backups and updates without data loss.

### 1.2 Users and access
- Admin (you) plus a few rink staff with their own non-admin HA accounts.
- Access only through the HA sidebar (Ingress), also via Nabu Casa / Companion app. No access without an HA login.
- Everyone who can open the panel can view and edit.
- Viewing on phone and desktop; editing is designed for desktop.

### 1.3 Functional requirements (v1)
| ID | Requirement |
|---|---|
| F1 | Log any numeric HA sensor (temperature, humidity, power, …) as a **meetpunt**, selected in the UI. |
| F1a | A meetpunt is what users see (a place or quantity, e.g. "Noord 2 – ijsvloer"); the linked HA sensor is a technical detail. Each meetpunt keeps a history of which HA entity was linked in which period. |
| F1b | "Sensor vervangen": link a meetpunt to another HA entity without breaking its history; the add-on detects missing sensors and suggests replacements. |
| F2 | Save values on change with deadband, min/max interval and value bands (§4). Deadband, min interval and bands come from a detail preset ("Hoog detail", "Normaal", "Laag detail") per unit, editable in the UI; a meetpunt can override them ("Aangepast"). |
| F2a | A meetpunt whose sensor is gone can be put "Buiten gebruik": collection stops, its data stays and can still be shown in graphs. |
| F3 | Ignore values outside a valid range per sensor (DS18B20 −127 / 85 °C). |
| F4 | Show gaps when the add-on cannot vouch for a value (§4.5). |
| F5 | Stable meetpunt key, generated automatically and hidden from normal users; technical settings are filled in from the unit and hidden under "Geavanceerd". |
| F6 | Several dashboards; line and stat panels; ordered layout with full/half/third widths. |
| F7 | Page-wide time picker with presets and seasons; all line panels share zoom/pan/crosshair. |
| F8 | Server-side reduction to ~2,000 points per series: raw step line or bucketed mean + min/max band. |
| F9 | Export per panel: CSV (same buckets as the chart) and PNG. |
| F10 | One-time import of the InfluxDB v1 export (JSONL), with several old series per meetpunt. |
| F10a | Manual import of Home Assistant history (states, 5-minute and hourly statistics) into time that has no data yet; better data replaces lower-detail data, never the reverse (§3.8). |
| F11 | Health sensors and persistent notifications in HA for the add-on's own problems. |
| F12 | In-app Dutch help page "Uitleg". |
| F13 | Consistent HA backups (hot, with writes paused). |

### 1.4 Non-functional requirements
| ID | Requirement |
|---|---|
| N1 | Dashboard with 6 panels, any range: < 2 s on desktop at home, < 4 s on a phone via Nabu Casa. |
| N2 | `/api/series` for a 5-year range: < 500 ms server-side. |
| N3 | Add-on RAM < 150 MB. |
| N4 | Power loss loses at most 1 minute of data; the DB is never corrupted. |
| N5 | UI in Dutch: 24-hour clock, `dd-mm-yyyy`, decimal comma, local time zone (from HA). |
| N6 | Light/dark theme following the device, with a manual toggle. |
| N7 | Platform: amd64, HA OS in VirtualBox on a mini-PC (≥ 2 GB RAM, 2 cores). |
| N8 | Logging at `info` is minimal (§6.7). |

### 1.5 Out of scope (v1)
- Calendar heatmap, compare-dates overlay, threshold statistics, gauge, second y-axis, on/off sensors (later versions).
- Alerts on sensor values; automatic data deletion; git operations by the add-on; public/kiosk access; multi-site.

---

## 2. Architecture

### 2.1 Overview
One container, one Python process (asyncio). Components:

| Component | Responsibility |
|---|---|
| HA client | WebSocket connection to HA: auth, `get_states`, subscribe `state_changed`, call services, history and statistics queries (§3.8); REST calls for health states. Reconnect with backoff 1 s → 60 s. |
| Collector | Holds the latest valid value per sensor, applies the save rules (§4), produces samples and end markers into the write buffer. Runs the heartbeat timer. |
| Writer | Commits the buffer to SQLite once per minute in one transaction. Pause/resume for backups. Retries on errors. |
| Rollup job | Builds hourly and daily rollups, processes dirty buckets (§3.4). |
| Config manager | Loads, validates, watches and atomically writes the JSON files (§3.6). |
| Health | Publishes health sensors, creates/dismisses persistent notifications (§6.5). |
| Web server | Ingress HTTP server: REST API (§5) and static frontend. |
| Importer | Background jobs for the InfluxDB import (§3.7) and the HA history import (§3.8); one job at a time. |

### 2.2 Technology
- Backend: Python (version from the HA base image), aiohttp (HTTP server and WebSocket client), pydantic v2, stdlib `sqlite3`, `zoneinfo` + tzdata.
- Frontend: TypeScript, Vite, Preact, Apache ECharts (pinned version, bundled). Built at image build time; no Node.js at runtime.

### 2.3 Add-on configuration (`addon/wijv-frost/config.yaml`)
| Key | Value |
|---|---|
| `name` | WIJV FROST |
| `slug` | `wijv_frost` |
| `description`, `url` | Short description; repository URL |
| `arch` | `[amd64]` |
| `image` | `ghcr.io/<user>/wijv-frost` |
| `init` | `false` (the base image runs s6-overlay as PID 1) |
| `ingress` | `true`; `ingress_port: 8099`; `panel_title: Grafieken`; `panel_icon: mdi:chart-line`; `panel_admin: false` |
| `homeassistant_api` | `true` |
| `map` | `- type: app_config`, `read_only: false` (mounted at `/config`; HA renamed add-ons to "apps", the old name `addon_config` is deprecated) |
| `backup` | `hot` |
| `backup_pre` | command that calls `/internal/backup/pause` and waits for it |
| `backup_post` | command that calls `/internal/backup/resume` |
| `backup_exclude` | `*.db-wal`, `*.db-shm` |
| `options` / `schema` | `log_level`: `debug` \| `info` \| `warning` \| `error` (default `info`) |

### 2.4 Files at runtime
| Path | Contents |
|---|---|
| `/data/wijv.db` | SQLite database (+ `-wal`, `-shm`) |
| `/config/meetpunten.json` | Meetpunt configuration (incl. linked HA entities per period) |
| `/config/dashboards.json` | Dashboards |
| `/config/settings.json` | Seasons |
| `/config/import/` | Place for the InfluxDB export (`homeassistant.jsonl.gz`) and an optional `mapping.json` |

`/config` is `addon_configs/<repo-hash>_wijv_frost/` on the host (Samba / Studio Code Server).

### 2.5 Startup sequence
1. Read `log_level`, open the DB, run migrations (§3.5). If a migration fails: status `error`, notification, no collection; web server still runs (status page).
2. Load config files; create missing files with defaults.
3. Start web server, writer, rollup job, health.
4. Connect to HA; `get_states`; subscribe `state_changed`; start collecting.
5. One `info` log line: version, number of enabled sensors, DB size.

### 2.6 Shutdown
On SIGTERM: write an end marker for every active series, commit the buffer, close the DB. Must finish within HA's stop timeout.

---

## 3. Data model

### 3.1 Database settings
- `journal_mode=WAL`, `synchronous=NORMAL`, `foreign_keys=ON`.
- Readers (API, export, rollup) and the writer do not block each other (WAL).
- Version in `PRAGMA user_version`.

### 3.2 Tables
```sql
CREATE TABLE sensors (
  id       INTEGER PRIMARY KEY,
  key      TEXT NOT NULL UNIQUE       -- stable meetpunt key from meetpunten.json
  decimals INTEGER                    -- decimals of the stored values; set with the first sample, never changed
);

CREATE TABLE samples (
  sensor_id INTEGER NOT NULL REFERENCES sensors(id),
  ts        INTEGER NOT NULL,         -- unix seconds, UTC
  value     INTEGER,                  -- round(value × 10^decimals); NULL = end of series
  PRIMARY KEY (sensor_id, ts)
) WITHOUT ROWID;

CREATE TABLE rollup_hour (
  sensor_id INTEGER NOT NULL,
  bucket    INTEGER NOT NULL,         -- unix seconds, start of the UTC hour
  min       INTEGER NOT NULL,
  max       INTEGER NOT NULL,
  sum       INTEGER NOT NULL,         -- Σ value × seconds held
  seconds   INTEGER NOT NULL,         -- seconds covered by data
  count     INTEGER NOT NULL,         -- number of samples (non-NULL) starting in the bucket
  PRIMARY KEY (sensor_id, bucket)
) WITHOUT ROWID;

CREATE TABLE rollup_day ( ...same columns... );  -- bucket = unix seconds of local midnight

CREATE TABLE rollup_dirty (
  sensor_id INTEGER NOT NULL,
  hour      INTEGER NOT NULL,         -- start of an hour that must be recomputed
  PRIMARY KEY (sensor_id, hour)
) WITHOUT ROWID;

CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT);   -- e.g. rollup watermark, import state
```
- Buckets with no data have no row.
- Meetpunten removed from the config keep their rows; re-adding the same key reconnects the history.
- Samples belong to a meetpunt, not to an HA entity. Which entity delivered a value at time t follows from the entity periods in `meetpunten.json`.
- If a sample arrives for a second that already has one, the newer value replaces it (`INSERT OR REPLACE`).

### 3.3 Sample semantics
- A sample with a value holds that value from `ts` until the next sample's `ts`, but at most `gap_after` seconds.
- A sample with `value = NULL` ends the series at `ts` (sensor unavailable/stale, add-on stopped cleanly).
- Gap = any time not covered by a held value.

### 3.4 Rollups
- Hourly bucket for sensor S and hour H: walk the held intervals (§3.3) that overlap H, including the interval of the last sample before H. For each overlap: `seconds += overlap`, `sum += value × overlap`, update `min`/`max`. Mean = `sum / seconds`.
- Daily bucket: same calculation over the local day (23/25 h on DST days), computed from hourly rows where the day boundary falls on an hour boundary (always the case for Europe/Amsterdam), otherwise from samples.
- Schedule: the rollup job runs every 5 minutes and rolls up every complete hour up to the last committed minute (watermark in `meta`). Complete local days are rolled up the same way. While writes are paused, the job waits.
- Late data (buffer after a backup pause, import) inserts `(sensor, hour)` into `rollup_dirty` for the affected hours and the next hour; the job recomputes those hours and their days.
- The current (incomplete) hour/day is never stored; the series API computes it on the fly from samples.
- The job works in bounded steps (dirty hours first, then at most 24 h of hours, then at most 31 days per step) and holds the writer lock only per step, so commits are never delayed long.
- Watermarks in `meta`: `rollup_watermark` (hours), `rollup_day_watermark` (days) and `rollup_day_tz` (the time zone the day rows were built with; a change of HA time zone rebuilds `rollup_day`). While HA's time zone is not known yet, only hours are rolled up.

### 3.5 Migrations
- Numbered, forward-only, each in its own transaction, run at startup before collecting.
- On failure: rollback, status `error`, persistent notification, no collection.
- No own DB copy before migrating; docs require "Back up before update".

### 3.6 Configuration files
All files: UTF-8, 2-space indent, stable key order, `"version": 1`. Validated with pydantic on load.

**meetpunten.json**
```json
{
  "version": 1,
  "meetpunten": [
    {
      "key": "noord_2",
      "name": "Noord 2 – ijsvloer",
      "group": "IJsbaan noord",
      "entities": [
        { "entity_id": "sensor.calibrated_north_2", "from": "2021-09-08T13:04:42Z", "to": "2025-05-26T13:36:03Z", "source": "import" },
        { "entity_id": "sensor.n_2",                "from": "2025-11-09T20:02:30Z", "to": "2026-05-11T11:54:48Z", "source": "import" },
        { "entity_id": "sensor.shelly1g3_n_temperature_2", "from": "2026-12-20T10:00:00Z", "to": null, "source": "live" }
      ],
      "unit": "°C",
      "decimals": 2,
      "enabled": true,
      "detail": "normal",
      "max_interval": 300,
      "stale_timeout": null,
      "valid_min": -50,
      "valid_max": 80
    },
    {
      "key": "buiten_temp",
      "name": "Buitentemperatuur",
      "group": null,
      "entities": [ { "entity_id": "sensor.buiten_temp", "from": "2025-11-09T20:02:30Z", "to": null, "source": "live" } ],
      "unit": "°C",
      "decimals": 2,
      "enabled": true,
      "detail": "custom",
      "deadband": 0.1,
      "min_interval": 60,
      "max_interval": 300,
      "stale_timeout": null,
      "valid_min": -50,
      "valid_max": 80,
      "bands": [
        { "from": -5, "to": 3, "deadband": 0.05, "min_interval": 30 }
      ]
    }
  ]
}
```
Rules:
- `key`: `[a-z0-9_]+`, unique, immutable. Generated from the name when the meetpunt is created (lowercase, accents removed, non-alphanumerics → `_`, suffix `_2`, `_3` if taken). Renaming the meetpunt does not change the key. Shown only under "Technische details".
- `group`: optional free text, used to group meetpunten in pickers and on the Sensoren page.
- `entities`: the linked HA entities over time.
  - At most one entry with `to: null` (the current link); a meetpunt without one is "niet gekoppeld" and collects nothing.
  - Periods do not overlap. `from` inclusive, `to` exclusive, UTC ISO timestamps.
  - `source`: `live` (linked in the UI), `import` (period of an imported InfluxDB series), or `ha_states` / `ha_5min` / `ha_hour` (period filled from HA history, §3.8). The source also gives the period's detail level (§3.8).
  - An HA entity can be the current link of only one meetpunt.
- `decimals`: 0–4; cannot change once the meetpunt has samples (API refuses; a hand-edited change makes the file invalid). Checked against `sensors.decimals` in the database (and samples still in the write buffer), so an edit made while the add-on was stopped is caught at startup.
- `detail`: `high` | `normal` | `low` | `custom`; default `normal`.
  - `high`, `normal`, `low`: `deadband`, `min_interval` and `bands` come from the detail presets in `settings.json` for the meetpunt's unit, and are not written in the file (writing them with a preset is a validation error). A change of the presets applies to all these meetpunten at once.
  - `custom`: `deadband` and `min_interval` are required; `bands` optional (default `[]`).
  - A file written before presets existed (no `detail`) still loads: a meetpunt whose `deadband`, `min_interval` and `bands` equal the built-in "normal" values of its unit becomes `normal`, any other becomes `custom`. The file is rewritten in the new form on the next save.
- Intervals in seconds: `1 ≤ min_interval ≤ max_interval` (for a preset, a `min_interval` above `max_interval` is used as `max_interval`); `stale_timeout` null (off) or > `max_interval`.
- Bands: `from` inclusive, `to` exclusive, no overlaps.
- `enabled: false` with no open entity link means **"Buiten gebruik"** (out of use): the sensor is gone, collection has stopped, the data and the meetpunt stay (§6.4).

**Defaults by unit** (filled in on creation, editable under "Geavanceerd"). A new meetpunt gets `detail: "normal"`:

| Unit | decimals | valid range |
|---|---|---|
| °C | 2 | −50 … 80 |
| % | 1 | 0 … 100 |
| hPa | 1 | 800 … 1100 |
| km/h, m/s | 1 | 0 … 250 |
| ° (direction) | 0 | 0 … 360 |
| W/m², W, lx | 0 | ≥ 0 |
| mm, mm/h | 1 | ≥ 0 |
| other | 2 | – |

`max_interval` is 300 s for all units and all presets (it sets `gap_after`, which also applies to old data).

**Built-in detail presets** (the defaults of `settings.json` → `presets`; deadband / min_interval):

| Unit | Hoog detail (`high`) | Normaal (`normal`) | Laag detail (`low`) |
|---|---|---|---|
| °C | 0.05 / 30 s; bands −20…3: 0.01/10 s, 3…10: 0.05/30 s, 10…100: 0.05/120 s | 0.1 / 60 s; bands −20…3: 0.02/10 s, 3…10: 0.1/60 s, 10…100: 0.1/300 s | 0.2 / 120 s; bands −20…3: 0.05/30 s, 3…10: 0.2/120 s, 10…100: 0.2/300 s |
| % | 0.5 / 30 s | 1 / 60 s | 2 / 120 s |
| hPa | 0.25 / 30 s | 0.5 / 60 s | 1 / 120 s |
| km/h, m/s | 0.5 / 30 s | 1 / 60 s | 2 / 120 s |
| ° (direction) | 5 / 30 s | 10 / 60 s | 20 / 120 s |
| W/m², W | 2.5 / 30 s | 5 / 60 s | 10 / 120 s |
| lx | 25 / 30 s | 50 / 60 s | 100 / 120 s |
| mm, mm/h | 0.05 / 30 s | 0.1 / 60 s | 0.2 / 120 s |
| other | 0.05 / 30 s | 0.1 / 60 s | 0.2 / 120 s |

The "normal" column equals the unit defaults before presets existed.

**dashboards.json**
```json
{
  "version": 1,
  "default": "ijsbaan",
  "dashboards": [
    {
      "id": "ijsbaan",
      "name": "IJsbaan",
      "panels": [
        {
          "id": "p1",
          "type": "line",
          "title": "IJsvloer",
          "width": "full",
          "sensors": [
            { "key": "noord_2", "color": null },
            { "key": "zuid_2", "color": "#1e88e5" }
          ],
          "y_soft_min": -5,
          "y_soft_max": 5,
          "reference_lines": [ { "value": 0, "label": "0 °C", "color": "#888888" } ],
          "show_band": true
        },
        {
          "id": "p2",
          "type": "stat",
          "title": "Nu",
          "width": "third",
          "sensor": "noord_2",
          "show_range_min_max": true
        }
      ]
    }
  ]
}
```
- `default` is `null` when there are no dashboards (the default file).
- `width`: `full` | `half` | `third`. Panel order = array order.
- Line panel: all sensors must have the same unit.

**settings.json**
```json
{
  "version": 1,
  "seasons": [
    { "name": "Seizoen 2025/26", "start": "2025-11-01", "end": "2026-03-31" }
  ],
  "presets": [
    {
      "unit": "°C",
      "high":   { "deadband": 0.05, "min_interval": 30,  "bands": [ { "from": -20, "to": 3, "deadband": 0.01, "min_interval": 10 } ] },
      "normal": { "deadband": 0.1,  "min_interval": 60,  "bands": [ { "from": -20, "to": 3, "deadband": 0.02, "min_interval": 10 } ] },
      "low":    { "deadband": 0.2,  "min_interval": 120, "bands": [ { "from": -20, "to": 3, "deadband": 0.05, "min_interval": 30 } ] }
    },
    { "unit": null, "high": { "deadband": 0.05, "min_interval": 30, "bands": [] }, "normal": { "…": "…" }, "low": { "…": "…" } }
  ]
}
```
- Seasons: local dates; `end` inclusive; seasons must not overlap.
- `presets`: one entry per unit (units unique, compared after normalising spellings such as `W/m^2`); `unit: null` is the entry for all other units and must exist. Each level holds `deadband` (≥ 0), `min_interval` (≥ 1) and `bands` (same rules as a meetpunt's bands). A file without `presets` gets the built-in table (§3.6 above). A meetpunt with a unit that has no entry uses the `null` entry.

**Read/write rules**
- The add-on keeps the SHA-256 of each file as last read/written.
- The UI sends the hash it loaded with every save (`base_hash`). If the file on disk has a different hash → `409 Conflict`; the UI offers to reload.
- Writes are atomic: temp file in the same folder + rename.
- External edits are detected (mtime/hash check on each API read and every 10 s) and applied without restart.
- Invalid file: keep the last valid version in memory, set status `error`, notification, show the validation error in the UI. Saves from the UI are refused until the file is fixed or reloaded.

### 3.7 InfluxDB import
Input: `homeassistant.jsonl.gz` (InfluxDB v1 data converted to JSON lines, 650 MB, 61M points, 272 series, 07-2021 … 14-09-2026), placed in `/config/import/` (no upload through Ingress).

Record format (verified against the real file):
```json
{"measurement":"°C","tags":{"domain":"sensor","entity_id":"calibrated_north_2"},
 "fields":{"friendly_name_str":"…","value":-1.25},"time":"…","time_ns":1704674077000000000}
```
- Source series = `tags.domain` + `.` + `tags.entity_id`; unit = `measurement` (`state` = no unit).
- Value = `fields.value`; records without a numeric `value` are skipped (text states).
- Time = `time_ns` → whole seconds (floor).
- `fields.friendly_name_str` (latest seen) is used as the suggested meetpunt name.
- Lines that cannot be parsed are counted and reported, not fatal.

Process:
1. **Scan:** read the file once; list per source series: friendly name, unit, number of points, first/last time. Result cached in `meta` so the mapping screen opens instantly afterwards.
2. **Mapping:** per source series choose: an existing meetpunt, a new meetpunt (name pre-filled from the friendly name; group starts empty, with the existing groups offered as choices), or skip.
   - Several source series can map to one meetpunt (e.g. `calibrated_north_2` → `n_2` → "Noord 2 – ijsvloer").
   - Sources with a different unit than the meetpunt are refused, except known spellings of the same unit (`W/m^2` = `W/m²`).
   - If sources of one meetpunt overlap in time, the screen shows it; in the overlap, the source that started later wins.
   - Default: series not mentioned in the mapping file are set to "skip".
   - **Mapping file:** `/config/import/mapping.json` (optional) pre-fills the screen: `{ "sensor.calibrated_north_2": "noord_2", … }` plus the meetpunt definitions to create. The mapping for the real export is `tools/import_mapping.json`.
3. **Run (background job with progress):**
   - Apply the meetpunt's valid range; round to its `decimals`.
   - Keep all points as they are (no deadband/heartbeat).
   - Only import points **before the first live sample** of that meetpunt, so live data always wins.
   - **Detail levels (§3.8):** points in time covered by data of an `ha_states` period are skipped (`existing`). Before writing, `ha_5min`/`ha_hour` samples inside each import period's range (first … last point from the scan) are deleted and those periods cut back; a later HA history import fills any gaps in the InfluxDB data again. Import periods are cut around `ha_states` periods (periods never overlap, §3.6); points in an outage inside an `ha_states` period are imported but get no import period (that time already has the same level).
   - Multiple points in one second: keep the last.
   - Insert in batches of ~50k rows per transaction; mark affected hours dirty; rollups are recomputed afterwards.
   - Add an `entities` period (`source: import`) per mapped source series: first … last imported point, trimmed by the overlap rule.
   - Idempotent: running it twice gives the same result.
4. Result on the status page: points imported per meetpunt, HA samples replaced, skipped (out of range, after live data, overlap, existing), unparseable lines.
- Gaps in the old data follow §3.3 (more than `gap_after` between points = gap).
- **`mapping.json` format:** `{ "version": 1, "mapping": { "sensor.x": "key" | null }, "meetpunten": [ { key, name, group?, unit?, decimals?, valid_min?, valid_max? } ] }`. Omitted fields take the unit defaults (unit from the earliest source). The mapping for the real export is kept in the repository as `tools/import_mapping.json`.
- **Live cutoff:** live data starts at the `from` of the meetpunt's earliest `source: live` entity period; points at or after it are not imported.
- **Overlap rule** uses the scan's first/last time per source; a source split by it gets several import periods. A period's `to` is the last imported point + 1 s (`to` is exclusive).
- **Reruns:** a rerun replaces the meetpunt's import periods for the mapped sources; a `new_meetpunten` entry whose key already exists is treated as that meetpunt.
- A source's unit is the unit of most of its points; points with another unit are skipped and counted.
- The scan cache and the last result are kept in `meta`; an import interrupted by a stop shows status `error` ("onderbroken") after restart. There is no cancel in v1.
- Result counts: `imported` = points written, `rows` = distinct rows stored (lower when several points fall in one second).
- **Mapping screen:** a new meetpunt's key is suggested by the backend (from the suggested name, as in §3.6) and cannot be edited; only name and group can. Rows are sorted once when the mapping loads (mapped sources first, by meetpunt name and then first point; skipped sources after them, by name) and do not move while editing. "Start" is disabled while the preview reports problems.
- Expected import time on the mini-PC: tens of minutes; collecting continues meanwhile.

### 3.8 Home Assistant history import
Fills time that has no data yet from Home Assistant's own history (recorder): sensors missing from the InfluxDB export, the period between the end of the export and going live, and meetpunten added later. A manual action on the Status page only; it never runs by itself.

**Sources** (WebSocket commands, queried per entity in chunks: states per 24 h, statistics per 30 days):

| `source` | HA data | Command | Detail level |
|---|---|---|---|
| `ha_states` | Recorder states: every state change | `history/history_during_period` (`minimal_response: true`, `significant_changes_only: false`) | full |
| `ha_5min` | 5-minute statistics, `mean` | `recorder/statistics_during_period`, `period: "5minute"` | 5 min |
| `ha_hour` | Hourly long-term statistics, `mean` | `recorder/statistics_during_period`, `period: "hour"` | hour |

- How far back each source goes depends on HA's recorder settings (states and 5-minute statistics are purged after `purge_keep_days`; hourly statistics are kept). The job uses whatever HA returns; nothing about retention is configured in the add-on.
- Statistics exist only for entities with a `state_class` and a `mean`; other entities only have states.
- Unit: for states, the `unit_of_measurement` of the first state of each chunk; for statistics, `statistics_unit_of_measurement` from `recorder/list_statistic_ids`. Data with another unit than the meetpunt (after known spellings, §3.7) is skipped and counted.
- Timestamps from HA (ISO, float seconds such as the compressed history fields `lu`/`lc`, or milliseconds such as statistics `start`/`end`) become unix seconds (floor).

**Detail levels.** Every `entities` period has a level from its `source`: `live`, `import` and `ha_states` = full; `ha_5min` = 5 min; `ha_hour` = hour (lowest). A sample has the level of the period that contains it; a sample in no period counts as full. Rule for every import (this one and §3.7): **data of the same or a better level is never touched; data of a lower level may be replaced.**

**Request:** a period `from` … `to` (default: as far back as HA has … now) and a selection of meetpunten (default: all meetpunten with at least one entity).
- **Finding the start of HA's data** (when `from` is null), per entity and source: hourly statistics: one `period: "month"` query over all time gives the first month with data; 5-minute statistics: walk back from `to` in 30-day chunks and stop at the first empty chunk; states: binary search on a 1-second window with `include_start_time_state: true` finds the oldest state HA still keeps (about 25 small calls). Chunked queries then run forward from that start.

**Plan per meetpunt:**
1. Candidate entities: every `entity_id` in the meetpunt's `entities` (all sources).
2. Target time for level L: the request period, minus every `live` period, minus the time covered by a held value (§3.3) of level L or better, minus every `ha_*` period of level L or better (an HA source decides its whole span, see below). Live periods are never filled, so gaps from add-on downtime inside a live period stay gaps. Gaps in `import` periods stay fillable.
3. Best level first: `ha_states` into its target time; then `ha_5min` into its target time minus the span of the planned states; then `ha_hour` likewise.

**Span.** The span of an entity's data from one source is the time that data decides, gaps included: for states, from the first state to the end of the query (the last state, also `unavailable`, holds until then); for statistics, from the first row's start to its last end marker + 1 s. Outages inside a span (`unavailable` states, periods without a row) are part of it, so lower-level data never fills them: an hourly or 5-minute mean only averages the time the sensor was available.
4. If several candidate entities have data of the same level at the same time, the entity whose data in HA starts later wins (as the overlap rule in §3.7).

**Points:**
- States: a numeric state within the valid range becomes a sample at `last_changed`, rounded to `decimals`. A non-numeric state (`unavailable`, `unknown`, text) becomes an end marker. An out-of-range state is skipped (the held value continues, as in §4.1). All changes are kept (no deadband); several in one second: keep the last. A held state is repeated every `max_interval` of the meetpunt until the next state (heartbeats, as in §4.3), so slow sensors show no gaps.
- Statistics: a row (start `s`, end `e` = `s` + 300 or `s` + 3600) whose mean `m` lies in the valid range becomes a **held mean**: samples with value `m` at `s` and then every `max_interval` of the meetpunt while before `e`. If the next period has no row, an end marker at `e`. Rows without a mean or out of range are skipped and count as a missing row (so the previous mean ends with an end marker at its `e`). Min/max within the period are not kept.
- Only points inside the target time are written (a held mean is clipped to it: its first sample moves to the start of the target time).

**Replacing lower-level data:** where the span of the new data holds lower-level data, the lower-level samples in it are deleted first. If the lower-level data still held a value at the end of the span, that value is written again at the span end, so it continues without a gap.

**Entity periods:** per entity and level, each range of the new data's span (within the target time) becomes a period (`source` = the level; `from`/`to` = the range, `to` exclusive), also where it holds no samples (an outage), so later runs do not fill it with lower-level data. Other non-`live` periods of the meetpunt are cut back where they overlap (trimmed, split in two, or dropped), so periods never overlap (§3.6). Because target time never holds data or `ha_*` periods of the same or a better level, only lower-level periods and gaps of `import` periods are cut.

**Job:**
- **"Controleren"** runs the plan as a dry run (queries HA, writes nothing) and shows per meetpunt: what is already present per level, and per source and entity the points and period that would be written or replaced, plus problems (no entities, unit mismatch, no data in HA).
- **"Importeren"** is enabled after a check of the same request. It queries HA again and handles one meetpunt at a time: plan, save its entity periods, then write its samples (lower-level samples deleted first). The periods may briefly claim time whose samples are not written yet; coverage is computed from samples, so a rerun after a stop fills it.
- Background job with progress; it shares the importer's one-job-at-a-time rule and status (§5.2), writes in batches under the writer lock (waiting while writes are paused), and marks affected hours dirty, also for deleted samples. It creates no meetpunten: a sensor without one is added first with "Meetpunt toevoegen"; its time before the live link is then target time.
- Lost HA connection or an HA error stops the job with status `error`; the data written so far stays. Idempotent: running it again writes nothing new.
- Result per meetpunt and source: points written, end markers, lower-level samples replaced, skipped (out of range, unit mismatch, no mean). The last result is kept in `meta`; a job interrupted by a stop shows `error` ("onderbroken") after restart.

---

## 4. Collection rules

### 4.1 Input
- `get_states` at (re)connect; `state_changed` events afterwards.
- Only enabled meetpunten in `meetpunten.json` with a current entity link (`to: null`) are processed; events are matched on that entity_id.
- A state is **valid** if it parses as a number and lies within `valid_min … valid_max`.
- `unavailable`, `unknown`, non-numeric → **unavailable**.
- Out of range → **ignored** (as if no update arrived; counted on the status page).

### 4.2 Band selection
The save rules of a meetpunt are its own `deadband`, `min_interval` and `bands` when `detail` is `custom`, otherwise those of its preset (§3.6). A change of the presets takes effect at once, like a config change. The band containing the received value (`from ≤ v < to`) gives `deadband` and `min_interval`; outside all bands the rules' own values apply. `max_interval` is per sensor.

### 4.3 Save rule (per sensor)
State kept in memory: last saved value and time, latest received value and time, pending flag.

When a valid value `v` arrives at time `t`:
1. If the series is not running (start, after a gap or unavailable): save `v` at `t` immediately.
2. Else if `|v − last_saved| ≥ deadband`:
   - if `t − last_saved_ts ≥ min_interval`: save `v` at `t`;
   - else mark pending. At `last_saved_ts + min_interval` the latest value is checked again: if it still differs from `last_saved` by at least the deadband (of its band), it is saved with that time; otherwise the pending flag is cleared.
3. Else: no save (held).

Heartbeat (timer, checked every second): if the series is running and `now − last_saved_ts ≥ max_interval`, save the latest received value at `now`.

### 4.4 Ending a series
An end marker (`value = NULL`) is written at time `t` when:
- the sensor becomes unavailable;
- `stale_timeout` is set and no state update (of any kind) arrived for `stale_timeout` seconds;
- the HA connection is lost (at the moment of loss);
- the add-on stops cleanly;
- the meetpunt is disabled, put "Buiten gebruik", removed from the config, or linked to another entity ("Sensor vervangen"). After a replace, the new entity's first valid value starts a new series.

### 4.5 Gaps
`gap_after = 1.5 × max_interval` (default 450 s). Time not covered by a held value is a gap (§3.3). Slow sensors that HA still reports as available keep getting heartbeats, so they show no gaps.

### 4.6 Time
- Timestamps are the add-on's receive time in whole seconds (UTC unix). HA's `last_changed` is used only for the first value after (re)connect, so a restart does not move old values to "now". It is used only if it is later than the meetpunt's last saved sample (end markers included, also from before a restart); otherwise the first value gets the receive time.
- If the system clock jumps backwards, samples with a `ts` before the last saved `ts` are dropped for that sensor (logged once). A sample in the same second as the last one replaces it (§3.2), so e.g. an end marker in the same second as a heartbeat wins. A new series that would start in the same second as the end marker of the previous one starts one second later, so the end marker is kept.

### 4.7 Write buffer
- Samples go into an in-memory buffer; the writer commits it once per minute in one transaction.
- Commit fails: keep the buffer, retry every minute, status `error`. The buffer holds up to 24 h (~260k samples worst case); beyond that the oldest are dropped (notification).
- During a backup pause the buffer grows and is committed on resume.

---

## 5. API

### 5.1 General
- Served via Ingress; requests are accepted only from the Supervisor Ingress proxy (172.30.32.2). `/internal/*` is accepted only from 127.0.0.1 (or `::1`).
- For local development and the Docker smoke test, the environment variable `WIJV_ALLOW_ANY_CLIENT=1` accepts requests from any address. It never relaxes the `/internal/*` rule and is not set in the add-on.
- JSON in/out; timestamps are unix seconds; values in the API are real numbers (already divided by 10^decimals).
- Errors: HTTP status + `{ "error": "<code>", "message": "<Dutch text for the UI>" }`.

### 5.2 Endpoints
| Method | Path | Description |
|---|---|---|
| GET | `/api/entities?unit=` | Numeric HA entities (`sensor.*` with a numeric state or a unit; the add-on's own health sensors excluded; `created_at` from `config/entity_registry/list`, cached 60 s, null if unavailable): `entity_id`, `name` (friendly), `unit`, `device_class`, `state`, `created_at` (entity registry), `linked_to` (meetpunt key or null). For the picker and replace suggestions. |
| GET | `/api/meetpunten` | `{ hash, config, has_data: {key: bool}, health: {key: {state, since}}, errors }` |
| PUT | `/api/meetpunten` | `{ base_hash, config }` → 200 `{hash}` / 409 conflict / 422 validation errors |
| POST | `/api/meetpunten/add` | `{ base_hash, entity_id, name, group }` → 200 `{ hash, key }`; creates the meetpunt with unit defaults and a `live` link. Same conflict rules. |
| POST | `/api/meetpunten/{key}/replace` | `{ base_hash, entity_id }`: closes the current entity period at now, opens a new one. A meetpunt that is "Buiten gebruik" is enabled again. Same conflict rules. |
| POST | `/api/meetpunten/{key}/retire` | `{ base_hash }`: "Buiten gebruik zetten": closes the current entity period at now (dropped if it started this second) and sets `enabled: false`. Same conflict rules. |
| GET/PUT | `/api/dashboards` | Same pattern: GET `{ hash, config, errors }`; PUT `{ base_hash, config }` → 200 `{hash}` / 409 `conflict` (also when the file on disk is invalid, with its own message) / 422 `{ error: "invalid", message, errors }` |
| GET/PUT | `/api/settings` | Same pattern; GET also returns `default_presets` (the built-in presets, for "Standaardwaarden herstellen") |
| GET | `/api/series` | See §5.3 |
| GET | `/api/current?sensors=a,b` | `[{ key, value, ts, state: "ok"\|"unavailable"\|"stale" }]` from memory. `ok`/`stale`: latest value and time of the last update; otherwise (also for a key not being collected) `unavailable`, `value` null, `ts` = time of the status change |
| GET | `/api/export.csv` | See §5.4 |
| GET | `/api/import/files` | Files in `/config/import/` |
| POST | `/api/import/scan` | `{ file }` → 202; scans in the background |
| GET | `/api/import/preview` | Source series (friendly name, unit, count, first/last) + pre-filled mapping from `mapping.json`, overlap warnings, problems (unit mismatch, unknown meetpunt, decimals locked); 409 `scan_required` without a current scan |
| POST | `/api/import/preview` | `{ mapping, new_meetpunten }` → the same body for an edited mapping (live check in the mapping screen) |
| POST | `/api/import/start` | `{ file, mapping: { "sensor.x": "key" \| null }, new_meetpunten: [...] }` → 202 |
| GET | `/api/import/status` | Progress and result of the current or last job; `job`: `scan` \| `import` \| `ha_check` \| `ha_import` |
| POST | `/api/ha-history/check` | `{ from: ts \| null, to: ts \| null, keys: [...] \| null }` → 202; dry run in the background (§3.8) |
| GET | `/api/ha-history/check` | Result of the last check: the request, per meetpunt what is present per level, planned writes and replacements per source and entity (points, first/last), problems; 409 `check_required` without one |
| POST | `/api/ha-history/start` | Same body as the check → 202; 409 `check_required` if the last check was for another request |
| GET | `/api/status` | `{ status: "ok"\|"error", message, version, ha_connected, time_zone (from HA's `get_config`), collecting (false after a failed migration), last_commit, buffer_size, paused, db_size (bytes), ignored: {key: count}, config_errors: {file: [errors]}, rollup_lag, import }` (`import` = the `/api/import/status` body) |
| POST | `/internal/backup/pause` | Flush buffer, `wal_checkpoint(TRUNCATE)`, pause writes; returns when done |
| POST | `/internal/backup/resume` | Resume writes and commit the buffer |

### 5.3 `/api/series`
Request: `?sensors=a,b&from=<ts>&to=<ts>`

Algorithm:
1. Budget `B = 2000` points per series.
2. Count raw points per sensor in the range (samples counted exactly, stopping at B + 1).
3. If every sensor ≤ B → resolution `raw`.
4. Else choose the smallest bucket from `[60, 300, 900, 1800, 3600, 10800, 21600, 43200, 86400, 604800]` seconds with `range / bucket ≤ B`. Buckets ≥ 1 day are aligned to local midnight (1 week: Monday); smaller ones to UTC multiples.
5. Bucket source: ≥ 86400 → `rollup_day`; ≥ 3600 → `rollup_hour`; smaller → computed from samples. Incomplete hours/days at the edges are computed from samples.

Response:
```json
{
  "resolution": "raw",
  "bucket": null,
  "series": [
    { "key": "noord_2", "name": "Noord 2 – ijsvloer", "unit": "°C", "decimals": 2,
      "points": [[1733900000, -1.25], [1733900010, -1.27], [1733900420, null]] }
  ]
}
```
- `raw`: `[ts, value]`; `null` marks a gap start. The frontend draws a step line (`step: 'end'`), and the line ends at a `null`.
- Bucketed (`"resolution": "bucket", "bucket": 900`): `[ts, mean, min, max]`; all `null` for a bucket that is entirely gap.
- All sensors of one request use the same resolution.
- Raw points also include the sample before `from` (at its own ts) when its value is still held at `from`.
- Bucket means are rounded to 6 decimals.
- An unknown sensor key gives `400 unknown_sensor`; at most 50 sensors per request.
- While HA's time zone is not known, day/week buckets are aligned to UTC and computed without `rollup_day`.

### 5.4 `/api/export.csv`
Request: `?sensors=a,b&from=&to=&bucket=<seconds|raw>` (the frontend passes the chart's current resolution; `raw` → 60 s grid).
- One row per grid step; columns `Tijd;<name> (<unit>);…`.
- Value = time-weighted mean over the step; empty when the step is entirely a gap.
- `;` separator, decimal comma, UTF-8 with BOM, time `dd-mm-yyyy HH:MM` local.
- Filename `wijv_<dashboard>_<panel>_<from>_<to>.csv`.
- `bucket` is `raw` or a bucket from the §5.3 ladder; omitted → the grid is chosen like §5.3 step 4 (used by stat panels). Grid alignment and value sources are those of §5.3 buckets; a step after now (or without data) is empty.
- Optional `dashboard` and `panel` (ids) fill the file name; `<from>`/`<to>` are local `yyyymmdd-HHMM`; unsafe characters become `_`, empty parts are left out. Sent via `Content-Disposition`.
- CRLF line endings; a header name is `<name> (<unit>)`, or `<name>` without unit; fields are quoted per RFC 4180 when needed. Decimals = the meetpunt's `decimals`. On the autumn DST day, one-hour-or-smaller steps between 02:00 and 03:00 appear twice with the same local time.
- At most 100 000 rows; above that `400 too_large` with a hint to choose a shorter range or coarser resolution. Invalid input → `400 bad_request`; unknown key → `400 unknown_sensor`.

---

## 6. UI

### 6.1 General
- Single-page app, Dutch, responsive. Top bar: dashboard dropdown, time picker, refresh button, menu (Sensoren, Instellingen, Status, Uitleg), theme toggle.
- Current dashboard and time range are kept in the URL hash, so a reload keeps the view.
- Theme follows `prefers-color-scheme`; the manual toggle is stored in `localStorage`.
- Dates/numbers formatted with `Intl` in `nl-NL` and the HA time zone (from `/api/status`).

### 6.2 Dashboard view
- Panels in array order; widths full/half/third on desktop, all full width below ~800 px.
- **Time picker:** presets Laatste 6 uur, 24 uur, 7 dagen, 30 dagen, Dit seizoen, Dit jaar, each configured season, Aangepast (from/to date-time).
- **Shared timeline:** all line panels are in one ECharts group, with a crosshair synced by time: it follows the pointer without snapping to points and shows at the same time in every panel, also where a panel has no data. Zooming or panning in any panel sets the page range; all panels refetch at the matching resolution (debounced ~300 ms). A "zoom out" button returns to the previous range.
  - Mouse: drag over the plot area to select a time span and zoom to it (as in Grafana); the mouse wheel zooms. Touch screens (coarse pointer): pinch zooms, one finger pans.
- **Hover values:** hovering a line panel shows no floating tooltip. Instead every line panel shows, in its legend, each series' value at the hovered time (bucketed: mean with min–max); the hovered time is shown as a label on the x-axis. The value is the last point at or before that time (raw data holds until the next sample; a bucket starts at its timestamp).
- **Auto-refresh:** every 60 s while the range ends at "now" and the page is visible.
- "Dit seizoen" = the season containing today, else the latest season that has started (disabled if none). A season runs from local midnight of `start` to the local midnight after `end`; an ongoing season ends at now and auto-refreshes.
- Zooming turns the range into "Aangepast" (not following now). The zoom-out stack holds zoom steps only; choosing a range in the time picker clears it.
- Stat panels refetch the current value every 60 s while the page is visible, also when the range is in the past; a stale value is shown grey with "niet beschikbaar".
- Reference lines do not widen the y-axis; beyond a soft bound the axis rounds to whole units.
- URL hash: `#d=<dashboard id>&r=<preset | s:<season name> | <from>-<to>>`, plus `p=<page>` for the other pages.
- Line panel: series per sensor, HTML legend above the chart (click toggles a series; shows hover values), reference lines (dashed), min/max band when bucketed and `show_band`, soft y-range, resolution label ("ruwe data", "per 15 min", "per uur", "per dag").
- Stat panel: big value + unit + age ("3 min geleden"); grey with "niet beschikbaar" when unavailable/stale; optional min/max over the range.
- Panel menu (⋮ in the panel header): Exporteer CSV (line panel: the chart's current resolution; stat panel: grid chosen by the backend) and Opslaan als PNG (line panels only; with the legend drawn in the image; 2× pixel ratio, panel background, same file name pattern as the CSV). A failed export shows the backend's message.
- Empty state: no dashboards → button to create one.

### 6.3 Dashboard edit mode
- Toggle "Bewerken" on the dashboard view.
- Dashboard: create, rename, delete (with confirmation), set as default. A new dashboard's id is made from its default name and does not follow a rename.
- Panel: add (type line/stat), edit, delete, move up/down, width.
- Line panel editor: title, sensors (only same unit as the first chosen), colour per sensor (auto or picker), soft y min/max, reference lines (add/remove: value, label, colour), band on/off. Live preview with the current range.
- Stat panel editor: title, sensor, show range min/max.
- Save writes `dashboards.json` (§3.6 conflict rules); "Annuleren" discards.

### 6.4 Sensoren page (meetpunten)
Users work with meetpunten; HA entity ids, keys and save settings stay out of sight unless opened.

- **List** grouped by `group`: name, current value, age, health badge. A menu badge shows the number of meetpunten with a problem.
- **Health per meetpunt** (computed by the add-on):
  - `ok`
  - "Sensor niet gevonden in Home Assistant" – the linked entity no longer exists
  - "Niet beschikbaar sinds …" – unavailable for more than 1 h
  - "Geen gegevens sinds …" – stale (if `stale_timeout` is set)
  - "Niet gekoppeld" – no current entity link (and enabled)
  - `disabled` – the meetpunt is disabled but still linked (not a problem)
  - "Buiten gebruik" – disabled and no current entity link (not a problem)
  - API states: `ok` | `not_found` | `unavailable` | `stale` | `unlinked` | `disabled` | `retired`. Unavailable for less than 1 h reports `ok`; while HA is disconnected nothing is reported as `not_found`. The menu badge counts every state except `ok`, `disabled` and `retired` (so `unlinked` counts).
- **"Meetpunt toevoegen":** step 1 choose an HA sensor (searchable list by friendly name, grouped by unit; entity_id in small grey text; already-linked ones hidden). Step 2 name and group (pre-filled from the friendly name). Key, decimals and save settings are filled in from the unit. The group starts empty. New keys avoid only keys in the config, so re-adding an old key reconnects its history (§3.2). Saved in one call: `POST /api/meetpunten/add`.
- **"Sensor vervangen"** (on every meetpunt, highlighted when health is not ok): list of HA sensors with the same unit that are not linked, sorted by a score of 50 % recency (`created_at`, scaled by time) and 50 % name similarity to the old entity. Replacing in the same second as the current link's start drops that link instead of closing it. Confirm → the old link is closed, the new one starts now; the graph line continues (with a short gap at most).
- **Edit:** name, group, enabled, **detail level** (Hoog detail / Normaal / Laag detail / Aangepast).
  - **"Geavanceerd"** (collapsed): decimals (locked once data exists, with explanation), deadband, min/max interval, stale timeout, valid range, bands table (add/remove/edit, overlap check). With a preset, deadband, min interval and bands show the preset's values; editing one of them switches the meetpunt to "Aangepast" (starting from the preset's values). Choosing a preset again drops the own values.
  - **"Technische details"** (collapsed): key, current entity_id, history of linked entities with periods ("Gekoppeld aan sensor.n_2 van 09-11-2025 tot 11-05-2026") and their source (InfluxDB, HA-historie, HA 5-minutengemiddelden, HA uurgemiddelden), ignored values counter.
- **"Buiten gebruik zetten"** (in the editor; highlighted when health is `not_found`): confirmation, then `POST /api/meetpunten/{key}/retire`. The current link is closed and the HA entity is free again.
- **"Buiten gebruik"** meetpunten are listed in their own collapsed section at the bottom of the page (not in their group). Their "Sensor koppelen" button reads "Weer in gebruik nemen" and opens the normal replace list; picking a sensor links it and enables the meetpunt again.
- Graph pickers (line and stat panel editors) still offer "Buiten gebruik" meetpunten, in a separate group "Buiten gebruik" at the end. Panels keep showing their data.
- **"Detailniveau instellen"** (button on the Sensoren page): choose a level (Hoog detail / Normaal / Laag detail) and a selection of meetpunten (checkboxes, per group "alles", meetpunten with "Aangepast" marked); saved in one `PUT /api/meetpunten`.
- **Remove:** confirmation; data is kept (explained in the dialog, which points to "Buiten gebruik zetten" as the usual choice). A removed meetpunt no longer appears anywhere in the UI.

### 6.5 Settings, status and help
- **Instellingen:** seasons table (name, start, end); **detail presets**: per unit (the units in the presets plus "Overige eenheden") the three levels, each with deadband, min interval and a bands table (add/remove/edit, overlap check); add a preset for a unit used by a meetpunt, remove a unit's presets (not "Overige eenheden"), "Standaardwaarden herstellen". Saved with `PUT /api/settings`; a note says how many meetpunten use each unit's presets.
- **Status:** HA connection, last commit, buffer, DB size, rollup lag, config errors, ignored values per meetpunt, version; InfluxDB import (file choice, scan, mapping table pre-filled from `mapping.json` with overlap warnings, start, progress, result); **"Historie uit Home Assistant"** (period, selection of meetpunten, "Controleren" with per meetpunt what is present and what would be filled or replaced at which detail, "Importeren", progress, result; §3.8).
- **Uitleg:** static Dutch help: how saving works (bands, heartbeat, gaps) in plain words, adding a sensor, creating a dashboard/graph, time picker/seasons/zoom (incl. phone), export, reading the status page, periods filled with 5-minute or hourly means from HA (less detail, no min/max within the period).

### 6.6 Health in Home Assistant
- States published once per minute and after HA restarts (via `POST /api/states/...`):
  - `sensor.wijv_frost_status`: `ok` | `error` (attribute `message`)
  - `sensor.wijv_frost_last_write`: timestamp of the last commit
  - `sensor.wijv_frost_db_size`: MB
- Persistent notifications (`notification_id` fixed per type, dismissed when solved):

| Type | When |
|---|---|
| `wijv_frost_write_error` | commits failing for 10 min |
| `wijv_frost_buffer_overflow` | buffer full, oldest samples dropped |
| `wijv_frost_config_invalid` | a config file is invalid |
| `wijv_frost_migration_failed` | migration failed, no collection |
| `wijv_frost_backup_timeout` | backup pause auto-resumed after 30 min |

### 6.7 Logging
- stdout (HA add-on log). `info`: startup line, HA connection lost/restored, backup pause/resume, warnings, errors. Identical repeated errors: logged once, then a summary when they stop. Details only at `debug`.

---

## 7. Backup and restore
1. HA starts a backup → `backup_pre` calls `/internal/backup/pause`: commit the buffer, `PRAGMA wal_checkpoint(TRUNCATE)`, stop writes and rollups. Returns when done.
2. HA copies `/data` (without `*.db-wal`, `*.db-shm`) and `/config` (addon_config).
3. `backup_post` calls `/internal/backup/resume`: writes resume, the buffer is committed, late hours are marked dirty.
4. If resume does not arrive within 30 min: auto-resume + notification.
- Restore: HA restores `/data` and `/config`; the add-on starts with a consistent DB. Data loss = time since that backup.
- The full DB is in every backup (accepted; review after the first season).

---

## 8. Test plan

### 8.1 Test data generator (`tools/`)
- Two parts: a **signal simulation** (M0) that emits HA-like state events (`ts`, `entity_id`, `state`), and a step that feeds those events through the real collector rules on a simulated clock and writes the samples to a database through the real migrations and writer (M1, `--db`).
- Produces samples by running the real collector rules on a simulated signal: seasonal pattern, daily cycle, noise, periods near 0 °C, slow ground sensors (report only on 0.2 °C change), unavailable periods, −127 / 85 °C spikes.
- Sizes: **small** (30 sensors × 1 month, CI) and **full** (30 sensors × 1.5 years, manual performance test).

### 8.2 Fake HA (`tools/`)
- WebSocket server implementing auth, `get_states`, `subscribe_events`, `call_service` (persistent notifications recorded), `history/history_during_period`, `recorder/statistics_during_period` and `recorder/list_statistic_ids` (served from the scenario or generator, with a configurable retention per source), plus REST `POST /api/states`. Scriptable events, or a real-time simulation of the generator's sensors (`--simulate`). Used for local development and integration tests.
- Development data: `tools/dev_data/` holds `meetpunten-dev.json`, `dashboards-dev.json` and `settings-dev.json` for the generator's 30 sensors; `python -m tools.dev --seed` copies them into `.local/config/` and generates N days of history up to now, which the simulation then continues live.

### 8.3 Automated tests (CI)
Testing is lean: automated tests cover the risky logic only. Rows marked **required** must have tests; the others are covered by an integration test or a manual check. When a bug is fixed in tested logic, add one regression test. Existing tests stay and must keep passing.

| Area | Tests | Status |
|---|---|---|
| Save rules | deadband, min/max interval, pending value, band boundaries (inclusive/exclusive), heartbeat, first value after reconnect uses `last_changed` | covered by integration test or manual check |
| Validity | −127 / 85 ignored, held value continues, counter | covered by integration test or manual check |
| Series end | end marker on unavailable, stale, disconnect, shutdown, disable; slow sensor shows no gaps | covered by integration test or manual check |
| Rollups | time-weighted sum/seconds, hold cap at `gap_after`, end markers, interval of the last sample before the hour, dirty recompute, watermark | **required** |
| DST | 30-03 and 26-10 (several years): 23 h / 25 h days in `rollup_day`, local-midnight alignment of day/week buckets | **required** |
| Series API | raw vs bucket choice, ladder, budget, mixed sources at edges, gaps as null | **required** (bucket choice) |
| CSV | grid, means, empty gaps, `;`/decimal comma/BOM, local times | **required** |
| Config | hash conflict | **required** |
| Config (other) | validation errors, atomic write, external change pickup, invalid file keeps last valid, `decimals` lock, default creation | covered by integration test or manual check |
| Migrations | from every earlier version to the latest | **required** |
| Import | JSONL parser (ns timestamps, missing/non-numeric `value`, bad lines), overlap rule | **required** |
| Import (other) | several sources per meetpunt, unit spellings, valid range, live-data cutoff, entity periods written, idempotency, dirty marking, replacing HA statistics data | covered by integration test or manual check |
| HA history | target time (live periods excluded, level priority, held values, `ha_*` periods), spans (outages not filled by lower levels), statistics → held-mean samples and end markers, replacing lower-level data (deleted samples, value written again at the span end), entity periods cut back without overlaps | **required** |
| HA history (other) | chunking, unit check, entity choice, states → samples/end markers, idempotency, dirty marking, stop and rerun | covered by integration test or manual check |
| Meetpunten | key generation (accents, duplicates), entity periods (one open, no overlap, entity linked once), replace flow ends/starts series, health states, defaults by unit | covered by integration test or manual check |
| Detail presets | preset resolution per unit (incl. fallback to "other"), `custom` override, loading files without `detail`, retire closes the link and frees the entity | **required** |
| Integration (fake HA) | full flow events → DB → API; reconnect; unavailable; backup pause/resume with buffer; notifications created/dismissed; health states | covered by integration test or manual check |
| Crash | kill the process during a commit; DB passes `integrity_check`; ≤ 1 min lost | covered by integration test or manual check |
| Backup | pause → copy `/data` → resume; copy passes `integrity_check` and contains all committed data | covered by integration test or manual check |
| Frontend (Vitest) | `nl-NL` number/date formatting, time picker presets and seasons | **required** |
| Frontend (other) | URL hash state, editor operations on the dashboard config, same-unit rule | covered by integration test or manual check |

### 8.4 Manual tests
- **Playwright (local only):** dashboard loads; zoom in one panel updates all; editor saves and conflict dialog.
- **Performance:** full dataset on the mini-PC VM against N1–N3.
- **InfluxDB import:** once locally with the real export, then on the live add-on.
- **HA history import:** check and import on the live add-on against the real recorder; spot-check graphs where states, 5-minute and hourly data meet.
- **First-install checklist on HA:** panel visible for a non-admin user; config files visible via Samba; HA backup shows pause/resume in the log; restore works; health sensors appear; a forced config error creates and clears a notification.

---

## 9. Milestones
Build everything locally; deploy only at M7. Each milestone ends with green CI.

| # | Milestone | Done when |
|---|---|---|
| M0 | Skeleton | Repo layout, pyproject (ruff, mypy, pytest), Vite project, Dockerfile, CI, fake HA, generator signal simulation; empty add-on image builds |
| M1 | Collector + storage | §4 save rules, end markers, valid range, writer + buffer, migrations, backup pause/resume, health states + notifications, `/api/status`; small generator produces samples through the real save rules; integration tests pass |
| M2 | Rollups + series API | §3.4, §5.3, `/api/current`; full generator; N2 met locally |
| M3 | Dashboard view | Line + stat panels, shared timeline, time picker, seasons, theme, auto-refresh, URL state (hand-written config) |
| M4 | Editors | Sensoren page (meetpunten, health, replace with suggestions), dashboard editor, settings, conflict handling, Uitleg page |
| M5 | Export | CSV + PNG |
| M6 | InfluxDB import | §3.7 with scan/mapping UI and `mapping.json`; tested with the real export |
| M6c | HA history import | §3.8 with check/import on the Status page; Influx import respects detail levels; fake HA serves history and statistics |
| M7 | Release + deploy | DOCS.md, CHANGELOG, v1.0.0 tag, install on HA, first-install checklist, performance check on the VM |

---

## 10. Build

### 10.1 Repository (public, GitHub, MIT license)
```
LICENSE                      MIT
repository.yaml              makes the repo an HA app/add-on repository
addon/wijv-frost/            config.yaml, Dockerfile, README.md (app store intro), DOCS.md, CHANGELOG.md, icon.png, logo.png (sources: icon.svg, logo.svg), translations/en.yaml
pyproject.toml
src/backend/wijv_frost/      Python package (incl. version.py)
src/frontend/                Vite project (package.json, src/version.ts)
tests/backend/
tests/frontend/
tools/                       fake HA, data generator
docs/                        README.md, NN-*.md, decisions/, spec/
.github/workflows/           ci.yml, release.yml
```
- Follows the layout of the other WIJV add-on repo (`addon/<name>/` with the Dockerfile inside the add-on folder).
- Code, comments, repo docs and DOCS.md in English; UI text in Dutch.
- Development workflow (branches, PRs, release order): `docs/30-development.md`.

### 10.2 Image
- Multi-stage `addon/wijv-frost/Dockerfile`, built by CI with the **repo root** as build context (so it can reach `src/`):
  1. Node (LTS) stage: `npm ci`, `vite build`.
  2. HA base Python image (`ghcr.io/home-assistant/base-python:<python>-alpine<version>`, pinned tag): install the backend package, copy the frontend build, start the process (s6-overlay v3 `s6-rc.d` longrun service, enabled in `user-bundles.d/user`). The image carries the `io.hass.version`, `io.hass.type`, `io.hass.arch` labels.
- `config.yaml`: `image: ghcr.io/<user>/wijv-frost` (one name for all architectures). The Supervisor pulls the tag equal to `version`; it never builds locally.
- Pushed to `ghcr.io/<user>/wijv-frost:<version>` (public package; HA needs no credentials). Adding aarch64 later means publishing a multi-arch image under the same name.

### 10.3 Versioning
- Semantic versioning. The version lives in **five places** and must be identical:
  `addon/wijv-frost/config.yaml`, `addon/wijv-frost/CHANGELOG.md` (top entry), `pyproject.toml`, `src/frontend/package.json`, `src/frontend/src/version.ts`.
- The backend reads its version from the installed package (from `pyproject.toml`); the status page shows backend and frontend version.
- Release = tag `vX.Y.Z` on the head commit of the release PR (order in `docs/30-development.md`).

### 10.4 CI (GitHub Actions)
- **`ci.yml`** on every pull request and every push to `main`:
  - Python: `ruff check`, `ruff format --check`, `mypy`, `pytest` (unit + fake-HA integration, small dataset).
  - Frontend: `tsc --noEmit`, `eslint`, `vitest`.
  - **Version check:** the five version places are identical; on a PR that changes `config.yaml`'s version, the CHANGELOG has an entry for it.
  - **Docker build + smoke test** (no push): build the image, start it against the fake HA, wait for `/api/status` to report `ok`, stop.
- **`release.yml`** on a tag `vX.Y.Z`: version check (tag = the five places), the same checks, build and push `wijv-frost:X.Y.Z` to GHCR.

---

## 11. Deploy and operate

### 11.1 First install
HA calls add-ons "Apps" (Settings → Apps).
1. HA: Settings → Apps → Install app → ⋮ → Repositories: `https://github.com/<user>/wijv-frost`. HA derives the app's identity from this exact URL, so it must not change after the install.
2. Install "WIJV FROST"; enable "Back up before update"; keep auto-update off; start.
3. Make a fresh InfluxDB export just before installing. Copy `homeassistant.jsonl.gz` and `mapping.json` into `addon_configs/<…>_wijv_frost/import/`; scan, check the mapping and run the import from the Status page. This also creates the meetpunten.
4. On the Sensoren page, link each meetpunt to its current HA sensor ("Sensor vervangen" / suggestions). Add meetpunten for sensors missing from the export with "Meetpunt toevoegen".
5. On the Status page, run "Historie uit Home Assistant" (check, then import) to fill what the export does not cover.
6. Run the first-install checklist (§8.4).

### 11.2 Updates
- HA offers an update as soon as the version in `addon/wijv-frost/config.yaml` changes on `main`. Therefore the image must exist before the release PR is merged (release order in `docs/30-development.md`).
- Read the changelog, update by hand; HA makes a backup first; migrations run at startup.
- Data and config are kept across updates.
- HA Core updates/restarts: the add-on reconnects; the short gap is accepted.

### 11.3 Monitoring
- Persistent notifications for the add-on's own problems; health sensors for optional user automations.
- The status page for details.

### 11.4 Documentation
- `DOCS.md` (admin): installation, backup and restore, updates, config files and git, InfluxDB import, HA history import (recorder retention, detail levels), notifications, troubleshooting.
- In-app "Uitleg" (all users, Dutch).

---

## 12. Remaining risks
| # | Risk | Impact | Mitigation |
|---|---|---|---|
| R1 | Backup size grows ~0.5–1 GB/year; every HA backup contains the full DB | Slow/large backups, cloud limits | Accepted for v1; review after the first season (rollups-only backup of old data, yearly archive file) |
| R2 | Sensor noise ≥ 0.02 °C in the −20…3 °C band saves every 10 s for the whole season | More data than estimated | Check real rates after the first weeks; adjust bands per sensor |
| R3 | Old → new mapping of series to meetpunten is partly guessed (renames, replaced hardware) | Wrong history under a meetpunt | Mapping in `tools/import_mapping.json` reviewed by you; import screen shows periods and overlaps before running; import is idempotent and can be redone after clearing a meetpunt |
| R4 | Imported data has different semantics (every state change, no heartbeat; HA statistics are 5-minute or hourly means) | Old periods may show more gaps, more detail or less detail | Accepted; the source of each period is shown under "Technische details"; documented in Uitleg/DOCS |
| R5 | `backup_pre`/`backup_post` behaviour and timing can only be verified on real HA | Inconsistent backup if a hook misbehaves | 30-min auto-resume; checkpoint + pause tested locally; first-install checklist |
| R6 | The app's identity in HA depends on the exact repository URL | Renaming or moving the repository gives a separate app without the existing data | Repository name fixed before the first install; URL documented in DOCS.md |
| R7 | Migration on a 3–5 GB DB is slow or fails | Long startup, add-on not collecting | Forward-only small migrations; "Back up before update"; failure notification |
| R8 | HA heartbeat assumption: a dead device that HA still shows as available keeps getting heartbeats | Flat line instead of a gap | Per-sensor `stale_timeout` for devices that report regularly |
| R9 | Server-side bucketing on very dense raw ranges (e.g. 2 weeks at 10 s for many sensors) | Slower than N2 | Measured in M2 with the full dataset; add a 5-minute rollup table if needed |
| R10 | Ingress body/timeout limits | Large CSV exports could time out | Bucketed CSV keeps files small; import uses a file in `/config/import/` instead of upload |
| R11 | Wind direction (°) is circular: a time-weighted mean of 350° and 10° gives 180° | Wrong bucketed wind direction | v1: document it; later a `circular` flag per meetpunt (vector mean) |
| R12 | Data gap between the end of the InfluxDB export and the add-on going live, and sensors missing from the export | Missing or less detailed periods | Fresh export just before installing; HA history import (§3.8) fills the rest as far as HA's recorder retention allows. Sensors without statistics beyond `purge_keep_days` stay missing (accepted) |
| R13 | A candidate entity's HA history may come from before it measured this meetpunt (entity reused or renamed) | Wrong data under a meetpunt | "Controleren" shows entity and period per meetpunt before importing; deselect the meetpunt or narrow the period |
