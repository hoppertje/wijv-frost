# WIJV FROST

**FROST** stands for **Frozen Rink Observation & Sensor Timeline**. It stores sensor data from Home Assistant for the long term and shows it in linked graphs. It replaces InfluxDB + Grafana for the Winterswijk ice rink.

This page is for the administrator. Users find a Dutch explanation in the app itself, under **Menu → Uitleg**.

## Installation

1. Settings → Apps → Install app → ⋮ → Repositories, add `https://github.com/hoppertje/wijv-frost`. The repository and the image are public, so no token is needed.
   Always use exactly this URL: Home Assistant derives the app's identity from it, so another spelling of the URL gives a separate app with its own data.
2. Install **WIJV FROST**. Turn on **Back up before update** and leave auto-update **off**. Start the app.
3. The **Grafieken** panel appears in the sidebar for all users, admins and non-admins.
4. Import the old InfluxDB data (see [InfluxDB import](#influxdb-import)). The import also creates the meetpunten.
5. On the **Sensoren** page, link every meetpunt to its current HA sensor with **Sensor vervangen**. The app suggests the most likely sensor.
6. Optional: fill the time between the end of the InfluxDB export and going live from Home Assistant's own history (see [HA history import](#ha-history-import)).

## Options

| Option | Values | Default |
|---|---|---|
| `log_level` | `debug`, `info`, `warning`, `error` | `info` |

`info` logs only the startup line, a lost or restored HA connection, backup pause/resume, warnings and errors. Use `debug` only while you look for a problem.

## Files

| In the container | On the HA host | Contents |
|---|---|---|
| `/data/wijv.db` | inside the app's data, not visible | SQLite database with all measurements |
| `/config/meetpunten.json` | `addon_configs/<hash>_wijv_frost/` | Meetpunten and the HA sensors they were linked to, per period |
| `/config/dashboards.json` | same folder | Dashboards and panels |
| `/config/settings.json` | same folder | Seasons and the detail presets per unit |
| `/config/import/` | same folder, `import/` | InfluxDB export and an optional `mapping.json` |

You reach the `addon_configs` folder through the Samba or Studio Code Server app.

## Config files and git

The three JSON files are meant to be read, compared and kept in git. The app itself never runs git.

- The app writes the files atomically, pretty-printed with a stable key order, so diffs stay small.
- You can edit a file by hand or with `git checkout`. The app picks up the change within about 10 seconds, without a restart.
- If the file changed on disk while someone was editing in the app, saving from the app is refused, and the app offers to reload.
- If a file is invalid, the app keeps using the last valid version, sets its status to `error`, shows the error on the **Status** page and creates a notification. Saves from the app are refused until the file is valid again.
- A meetpunt's `key` never changes, and neither does `decimals` once the meetpunt has measurements. A file with a changed `decimals` is rejected as invalid.

## InfluxDB import

The import is a one-time job that loads the old history.

1. Copy `homeassistant.jsonl.gz` into `addon_configs/<hash>_wijv_frost/import/`. The file is too large to upload through the browser.
2. Optional: copy `mapping.json` into the same folder, to pre-fill the mapping. The repository version is `tools/import_mapping.json`. Rename it to `mapping.json`.
3. In the app, open **Menu → Status → InfluxDB-import**. Choose the file and click **Scannen**. The scan reads the whole file once, which takes a few minutes.
4. Check the mapping table. For each old series you can choose an existing meetpunt, a new meetpunt or skip. The table shows unit problems and periods where sources overlap. **Import starten** stays disabled while there are problems.
5. Start the import. It runs in the background and can take tens of minutes; collecting continues meanwhile. When it finishes, the Status page shows the counts per meetpunt.

Good to know:

- Live data always wins: points at or after a meetpunt's first live measurement are not imported.
- Running the import again gives the same result, so a rerun is safe.
- If the app stops during an import, the Status page shows it as interrupted. Start it again.
- The old data was recorded differently: every state change, with no heartbeat. A long pause between two old points therefore shows as a gap, even if the sensor was working.
- Data already filled from Home Assistant's own state history is kept. Five-minute or hourly means from Home Assistant in the same time are replaced by the more detailed InfluxDB points. A later HA history import fills any gaps that remain.

## HA history import

Fills time that has no data yet from Home Assistant's own history (the recorder). Examples are sensors that are missing from the InfluxDB export, the time between the end of the export and going live, and meetpunten added later. It never runs by itself.

1. Open **Menu → Status → Historie uit Home Assistant**.
2. Choose a period (empty means as far back as Home Assistant has data, until now) and the meetpunten (default: all meetpunten linked to a sensor).
3. Click **Controleren**. This queries Home Assistant and writes nothing. Per meetpunt it shows how much time already has data (full detail, 5-minute or hourly), what would be filled or replaced, and any problems.
4. If the check looks right, click **Importeren**. It is only enabled after a check of the same period and selection.

Good to know:

- **Retention:** how far back you can go depends on the recorder settings in Home Assistant. Every state change and the 5-minute statistics are kept for `purge_keep_days` (default 10 days); hourly statistics are kept forever. Statistics exist only for sensors with a `state_class`.
- **Detail levels:** every state change gives full detail, 5-minute means less, and hourly means the least. Data of the same or a better level is never touched; lower-level data may be replaced. Live periods are never filled.
- A period filled with means shows one held value per 5 minutes or per hour, with no min/max within that time. Under **Sensoren → Technische details** each period shows its source.
- Running the import again writes nothing new. If Home Assistant disconnects, the job stops with an error and the data written so far stays; run it again.
- A sensor without a meetpunt is not imported. Add it first with **Meetpunt toevoegen**; its time before the link is then filled.

## Backup and restore

- The app takes part in HA backups. When a backup starts, the app writes its buffer, makes the database consistent and pauses writing. It resumes when the backup is done. Measurements that arrive in the meantime are kept in memory and written afterwards. The log shows both the pause and the resume.
- If the resume never arrives, the app resumes on its own after 30 minutes and creates a notification.
- Every backup contains the full database and the config folder.
- **Restore:** restore the app from an HA backup in the usual way. Measurements from between the backup and the restore are lost.

## Updates

- HA offers an update as soon as a new version is released. Read the changelog first, then update by hand.
- With **Back up before update** on, HA makes a backup first. Database changes (migrations) run automatically at startup.
- Data and config files are kept across updates.

## Notifications and health

The app creates a persistent notification in HA when something goes wrong, and dismisses it when the problem is solved:

| Notification | When |
|---|---|
| `wijv_frost_write_error` | Writing to the database has failed for 10 minutes |
| `wijv_frost_buffer_overflow` | The write buffer is full; the oldest measurements were dropped |
| `wijv_frost_config_invalid` | A config file is invalid |
| `wijv_frost_migration_failed` | A database migration failed; no data is collected |
| `wijv_frost_backup_timeout` | A backup pause was ended automatically after 30 minutes |

The app also publishes three sensors, which you can use in your own automations:

- `sensor.wijv_frost_status`: `ok` or `error`, with the reason in the `message` attribute
- `sensor.wijv_frost_last_write`: time of the last database write
- `sensor.wijv_frost_db_size`: database size in MB

## Troubleshooting

Start with **Menu → Status**: it shows the HA connection, the last write, the buffer, the database size, rollup lag, config errors and ignored values per meetpunt.

| Symptom | What to do |
|---|---|
| Install or update fails with a pull error | Check the internet connection of Home Assistant and whether `ghcr.io` is reachable, then try again. |
| Status `error`, "config invalid" | Open the named file and fix the error shown on the Status page; `git diff` helps. The app picks up the fix without a restart. |
| Status `error` after an update, no new data | A migration failed. Check the app log, then restore the backup HA made before the update and report the log. |
| A meetpunt shows no new data | Check on the Sensoren page that it is linked to the right HA sensor, and whether that sensor still exists. Use **Sensor vervangen** if the hardware was replaced. |
| A sensor was removed from HA and will not come back | Open the meetpunt on the Sensoren page and choose **Buiten gebruik zetten**. Its data stays visible in graphs; **Weer in gebruik nemen** links it to a sensor again later. |
| Many ignored values for a meetpunt | The sensor reports values outside the meetpunt's valid range. Check the sensor, or widen the range on the Sensoren page. |
| Graphs for long periods are slow right after an import | The rollups are still being recalculated; rollup lag on the Status page goes down to 0. |

For more detail, set `log_level` to `debug`, restart the app and look at the log. Set it back to `info` afterwards.

## Known limitations

- Runs on `amd64` only, and the user interface is only available in Dutch.
- Only numeric sensors are stored; on/off sensors and text states are not.
- There are no alerts on sensor values. Use Home Assistant automations for that.
- Data is never deleted automatically, so the database and every backup keep growing (roughly 0.5 to 1 GB per year for 30 sensors).
- For wind direction, averages over time are wrong around north: 350° and 10° average to 180°.
- There is no downgrade: after an update has changed the database, an older version refuses to open it. Restore the backup from before the update instead.

## Help and reporting problems

Report problems and ask questions in the [GitHub issues](https://github.com/hoppertje/wijv-frost/issues). Include the app version (**Menu → Status**) and the relevant lines from the app log, and remove anything private first.

## License

WIJV FROST is released under the [MIT license](https://github.com/hoppertje/wijv-frost/blob/main/LICENSE).
