# Performance and testing decisions

> **Superseded** by the lean testing policy in spec §8.3: automated tests cover the risky logic only.

## Platform
- HA OS in VirtualBox on a mini-PC; VM has at least 2 GB RAM and 2 cores.
- The add-on should stay under ~150 MB RAM.

## Performance targets (measured on the mini-PC VM, with the full test dataset)
| What | Target |
|---|---|
| Dashboard with 6 panels, any range (24 h … 5 years), desktop at home | < 2 s |
| Same dashboard on a phone via Nabu Casa | < 4 s |
| One `/api/series` call for a 5-year range, server-side | < 500 ms |

## Test data generator
Generates realistic event-based data using the real save rules (bands, deadband, heartbeat): seasonal pattern, daily cycle, noise, periods near 0 °C, gaps, slow ground sensors (report only on 0.2 °C change), and occasional −127 / 85 °C spikes.

| Size | Contents | Use |
|---|---|---|
| small | 30 sensors × 1 month | CI and unit/integration tests |
| full | 30 sensors × 1.5 years | Manual performance test on the mini-PC / dev machine |

## Automated tests
1. **Python unit tests (pytest)**
   - Save rules: deadband, min/max interval, bands and band boundaries, held-back last value.
   - Valid range: −127 / 85 °C ignored, held value continues.
   - Gaps: unavailable, stale timeout, slow sensors without false gaps.
   - Time-weighted rollups, dirty-bucket recompute.
   - Bucket selection for `/api/series` and CSV.
   - DST: 30 March and 26 October (23 h and 25 h days) in daily rollups.
   - Config: validation, atomic write, conflict when the file changed on disk, `decimals` lock.
   - Migrations from every earlier schema version.
   - InfluxDB import parser, with a small sample file.
2. **Integration tests with a fake HA WebSocket server:** send events, check DB and API; reconnects, `unavailable`, backup pause/resume. The same fake HA is used for local development.
3. **Frontend logic tests (Vitest):** Dutch number/date formats, time picker and seasons, editor changes to the dashboard config.
4. **Crash test:** kill the process during a commit; DB must be intact and lose at most 1 minute.
5. **Backup/restore test:** pause, copy `/data`, resume; the copy must open and pass `PRAGMA integrity_check`.

## Manual tests
- **Browser tests (Playwright):** only during development (2–3 smoke tests: dashboard loads, zoom keeps panels linked, editor saves). Not in CI.
- **InfluxDB import:** once, with the real export, locally first; then on the live add-on.
- **First-install checklist on the real HA** (things that cannot be tested locally): Ingress panel visible for a non-admin user, `addon_config` files visible via Samba, HA backup runs and pause/resume appears in the log, restore of that backup works, health sensors appear in HA. Repeat the relevant items after updates that touch them.

## No dev add-on on HA
- Development and testing are local (fake HA + generated data). The real HA only runs the released add-on.
