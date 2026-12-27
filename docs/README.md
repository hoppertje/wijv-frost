# wijv-frost documentation

Home Assistant add-on that stores long-term sensor data for the Winterswijk ice rink and shows it in linked graphs. Replaces InfluxDB + Grafana.

## Quick start (local)
After the one-time setup in [30-development.md §2.2](30-development.md#22-set-up), activate the virtual environment and run from the repository root:

```sh
python -m tools.dev --seed   # fake HA + backend + frontend, 30 days of seeded history
python -m tools.dev          # later runs: keep the data in .local/
```

Then open http://localhost:5173. Options and the manual three-terminal variant: [30-development.md §2.3](30-development.md#23-run-locally). All checks: [§2.4](30-development.md#24-run-all-checks).

## Folders
- `decisions/` – agreed design decisions, one file per area. Each decision is final unless reopened.
- `spec/` – the full specification: [spec/10-spec.md](spec/10-spec.md). Where it differs from a decision file, the spec wins.

## Decision files
| File | Covers |
|---|---|
| [decisions/10-scope.md](decisions/10-scope.md) | Goals, users, devices, v1 vs later |
| [decisions/20-collection.md](decisions/20-collection.md) | Getting data from HA, when a value is saved, gaps |
| [decisions/30-storage.md](decisions/30-storage.md) | SQLite schema, rollups, writing, backup |
| [decisions/40-config.md](decisions/40-config.md) | JSON config files (sensors, dashboards) |
| [decisions/50-graphs.md](decisions/50-graphs.md) | Chart library, panel types, timeline, export |
| [decisions/60-architecture.md](decisions/60-architecture.md) | Add-on setup, process layout, API, errors, logging |
| [decisions/70-testing.md](decisions/70-testing.md) | Performance targets, test data, automated and manual tests |
| [decisions/80-build.md](decisions/80-build.md) | Build order, repository layout, image, versioning, CI |
| [decisions/90-deploy.md](decisions/90-deploy.md) | Installation, updates, notifications, backup size, documentation |


## Other
- [30-development.md](30-development.md) – development workflow: setup, running locally with seeded data, checks, branches, PRs, versions, release order.
- [40-release-checklist.md](40-release-checklist.md) – manual v1.0.0 release, first-install and performance checklist.
- The decision files use the older term "sensor" and `sensors.json`; the spec uses **meetpunt** and `meetpunten.json`. Where they differ, the spec wins.
