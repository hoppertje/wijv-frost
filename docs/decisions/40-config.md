# Configuration decisions

Sensor and dashboard configuration is stored as plain JSON files, not in the database, so it can be read, diffed and committed to git.

## Location
- Add-on config folder (`map: addon_config:rw`): `/config` inside the container, `addon_configs/<slug>/` on the HA host (reachable via Samba / Studio Code Server).
- Included in the HA backup of the add-on.
- Git is managed by you; the add-on never runs git.

## Files
| File | Contents |
|---|---|
| `sensors.json` | Logged sensors and their save settings |
| `dashboards.json` | Dashboards, panels and their layout |
| `settings.json` | Global settings: seasons (name, start, end date) |

### settings.json (example)
```json
{
  "version": 1,
  "seasons": [
    { "name": "Seizoen 2025/26", "start": "2025-11-01", "end": "2026-03-31" }
  ]
}
```
- Dates are local dates (Europe/Amsterdam); `end` is inclusive.

Both files contain a `"version"` field for future format changes.

### sensors.json (example)
```json
{
  "version": 1,
  "sensors": [
    {
      "key": "ijsvloer_midden",
      "entity_id": "sensor.ijsvloer_midden_temperature",
      "name": "IJsvloer midden",
      "unit": "°C",
      "decimals": 2,
      "enabled": true,
      "deadband": 0.1,
      "min_interval": 60,
      "max_interval": 300,
      "stale_timeout": null,
      "valid_min": -50,
      "valid_max": 80,
      "bands": [
        { "from": -20, "to": 3,   "deadband": 0.02, "min_interval": 10 },
        { "from": 3,   "to": 10,  "deadband": 0.1,  "min_interval": 60 },
        { "from": 10,  "to": 100, "deadband": 0.1,  "min_interval": 300 }
      ]
    }
  ]
}
```
- `key` is fixed once created; `entity_id` can be changed (replaced hardware keeps the history).
- Intervals in seconds; deadband in the sensor's unit.
- Band `from` is inclusive, `to` is exclusive.
- `decimals` cannot be changed once the sensor has data (v1). The API refuses the change, and a hand-edited file with a changed `decimals` is rejected as invalid.

## Writing and reading rules
- The UI saves through the API; the add-on writes the file atomically (temp file + rename).
- Pretty-printed, 2-space indent, stable key order, so git diffs stay small.
- The add-on keeps a hash of the file it last wrote or read. If the file was changed on disk since then (hand edit, git checkout), a save from the UI is refused with a conflict and the UI offers to reload.
- External changes are picked up automatically (file watcher or check on every API read) without restarting the add-on.
- On load the file is validated against a schema. If invalid: keep using the last valid version, log the error and show it in the UI. The add-on does not crash.
- Missing files are created with empty defaults on first start.
