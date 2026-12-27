# Changelog

## 1.0.0

First release installed on Home Assistant.

- Collects HA sensor values into SQLite with per-unit detail presets (deadband, min/max interval, bands), end markers for gaps, and valid ranges.
- Hourly and daily rollups; a series API that picks raw data or buckets.
- Dashboards with linked line and stat panels, time picker with seasons, zoom, dark theme.
- Editors for meetpunten (replace sensor, Buiten gebruik), dashboards and settings, with conflict handling.
- CSV and PNG export.
- InfluxDB import and HA history import on the Status page.
- Backup pause/resume, health sensors and notifications in HA.

## 0.1.0

- Project skeleton: add-on metadata, backend with `/api/status`, frontend status page, CI. No data collection yet.
