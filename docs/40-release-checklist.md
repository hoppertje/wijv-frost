# v1.0.0 release and first-install checklist

Manual steps for M7 (spec §8.4, §9, §11.1). Tick them off in this file and commit, or copy them into the release PR.

## 1. Before tagging (locally)
- [ ] Mapping table renders with the **real export** (242 sources): scroll, filter, change some rows; no layout break, the live preview responds quickly.
  - 2026-12-14, local run: 242 rows render, search and "Alleen gekoppelde reeksen" work, live preview answers in ms after its 400 ms debounce. Still to do by hand: scroll and change some rows.
- [ ] Full import of the real export, run locally with `tools/import_mapping.json` as `mapping.json`. The result has plausible counts per meetpunt, and the graphs of a few meetpunten show history from 2021.
  - 2026-12-14, local run: scan 212 s, import 346 s; 61.2M lines, 0 unparseable, 46.4M points into 34 new meetpunten (65 sources), 436 out of range, 0 overlap/unit problems; history from 2021-07/09 (krabbelbaan from 2022-10); DB 763 MB, integrity ok, rollups caught up; backend 84 MB RAM afterwards. Still to do: look at the graphs of a few meetpunten.
- [x] Run a scan after an import: the import result keeps its counts. Known gap: the file name and finish time disappear (fix after v1 or accept).
  - 2026-12-14, local run: counts kept after a rescan; the file name and finish time show the scan (known gap, accepted for v1 unless decided otherwise).
- [x] Playwright, locally: the dashboard loads, zooming one panel updates all of them, the editor saves, and the conflict dialog appears after a hand edit.
- [x] HA history import against the fake HA (`python -m tools.dev`): check and import on the Status page; a second import writes nothing.
- [ ] CI is green on the release PR, including the Docker build and smoke test. No Docker on the dev machine, so CI covers the image.

## 2. Release (`docs/30-development.md` §8)
- [x] On `dev`: version 1.0.0 in all five places and the CHANGELOG entry, committed and pushed.
- [ ] Release PR `dev` → `main` opened; CI green.
- [ ] Tag the head commit of the release PR with `v1.0.0` and push the tag.
- [ ] `release.yml` finished; `ghcr.io/hoppertje/wijv-frost:1.0.0` exists and the package is **public**.
- [ ] Only then merge the release PR (merge commit), and merge `main` back into `dev`.

## 3. First install on HA (spec §11.1)
- [ ] Repository added with exactly `https://github.com/hoppertje/wijv-frost` (no token; the URL determines the app's identity in HA).
- [ ] Installed; **Back up before update** on, auto-update off; started without errors in the log; one `info` startup line.
- [ ] `homeassistant.jsonl.gz` and `mapping.json` copied to `addon_configs/<hash>_wijv_frost/import/`; scan, mapping and import done from the Status page.
- [ ] Every meetpunt linked to its current HA sensor (Sensoren → Sensor vervangen); new values arrive.
- [ ] HA history import (Status → Historie uit Home Assistant): **Controleren** for all meetpunten shows plausible filled time per level; **Importeren**; a second check shows nothing left to fill.
- [ ] Spot-check graphs where InfluxDB, HA states, 5-minute and hourly data meet: no overlapping lines, gaps only where a sensor was really unavailable; Technische details shows the source per period.

## 4. First-install checks (spec §8.4)
- [ ] The **Grafieken** panel is visible and works for a **non-admin** user.
- [ ] The config files (`meetpunten.json`, `dashboards.json`, `settings.json`) are visible via Samba.
- [ ] An HA backup shows backup pause and resume in the app log.
- [ ] Restore works: restore that backup; the app starts and its data is intact up to the backup time.
- [ ] Health sensors appear: `sensor.wijv_frost_status`, `sensor.wijv_frost_last_write`, `sensor.wijv_frost_db_size`.
- [ ] A forced config error (for example, break the JSON in `settings.json`) creates the `wijv_frost_config_invalid` notification. Fixing the file dismisses it within about 10 seconds.

## 5. Performance on the mini-PC VM (spec §1.4)
- [ ] N1: a dashboard with 6 panels, any range, loads in < 2 s on a desktop at home and < 4 s on a phone via Nabu Casa.
- [ ] N2: `/api/series` for a 5-year range takes < 500 ms server-side (browser network tab: request time).
- [ ] N3: app RAM stays < 150 MB (Settings → Apps → WIJV FROST → resource use), also during an import.
- [ ] N8: at `info`, the log stays quiet during normal running.

## 6. Afterwards
- [ ] Old InfluxDB + Grafana kept read-only until the new history has been checked.
- [ ] Review the backup size after the first season (spec §7).
