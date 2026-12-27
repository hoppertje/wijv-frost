# Deploy and operate decisions

## Identity in Home Assistant
| Item | Value |
|---|---|
| Slug (permanent) | `wijv_frost` → config in `addon_configs/<repo-hash>_wijv_frost/` |
| Sidebar title | Grafieken |
| Sidebar icon | `mdi:chart-line` |
| Add-on name in the store | WIJV FROST (Frozen Rink Observation & Sensor Timeline) |

## Installation (admin, once)
1. Add the public repository URL to the HA add-on store (no token).
2. Install the add-on, enable **"Back up before update"**, keep auto-update **off**, start it.
3. Add sensors in the UI (or place a prepared `sensors.json` in the add-on config folder).
4. Run the InfluxDB import once.
5. Run the first-install checklist (70-testing.md).

## Updates
- Auto-update off. Update by hand after reading the changelog.
- "Back up before update" on: protects against a failing migration.
- Data (`/data/wijv.db`) and config (`addon_configs/…`) are kept across updates.
- HA Core updates restart HA; the add-on reconnects and the short gap is accepted (no backfill).

## Notifications in Home Assistant
The add-on creates a **persistent notification** (HA bell) for its own problems and dismisses it automatically when the problem is solved. One fixed `notification_id` per problem type, so no duplicates.

| Problem | Notification after |
|---|---|
| Database write failing | 10 min |
| Memory buffer full, oldest values dropped | immediately |
| Invalid JSON config file | immediately |
| Migration failed (collection stopped) | immediately |
| Backup pause not resumed (auto-resume after 30 min) | at auto-resume |

- Uses the HA services `persistent_notification.create` / `dismiss`.
- Not possible while the HA connection itself is down; the `sensor.wijv_frost_last_write` health sensor covers that case for anyone who wants an automation.
- No sensor monitoring (e.g. a sensor unavailable for a long time); that stays in HA automations.
- No ready-made automation is shipped.

## Backup size
- Accepted for now: the full DB is in every HA backup (first year < 1 GB).
- Review after the first season. Possible later options: raw data older than N months left out of the backup (rollups only), or a separate archive file per year.

## Documentation
- Language: code, comments, repo docs and `DOCS.md` in English; only the UI is in Dutch.
- `DOCS.md` (add-on Documentation tab) is for the admin: installation, credentials, backup, updates, import, config files and git, notifications, troubleshooting.
- **In-app help page "Uitleg"** (Dutch) for all users:
  - How it works: what is saved and when (bands, heartbeat, gaps) in plain words.
  - Adding a sensor.
  - Creating a dashboard and a graph.
  - Time picker, seasons, zooming and panning (also on a phone).
  - Export to CSV/PNG.
  - Reading the status page.
