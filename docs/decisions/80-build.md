# Build and implementation decisions

> **Superseded in part:** repository visibility, layout, image name, versioning and CI are updated in spec §10 and `docs/30-development.md` (add-on folder `addon/wijv-frost/`, image `wijv-frost`, version in five places, CI on PRs with a smoke test, PR-based release order). The build order (milestones) below is still current.

## Approach
- Build the full v1 locally first (against the fake HA and generated data), then deploy once.
- No early deployment to collect data; missing some data meanwhile is accepted.

## Build order (milestones)
Each milestone ends with passing tests; nothing is deployed until M7.

| # | Milestone | Result |
|---|---|---|
| M0 | Skeleton | Repo layout, pyproject, Vite project, Dockerfile, CI, fake HA, small data generator |
| M1 | Collector + storage | WebSocket client, save rules, bands, valid range, writer, migrations, backup pause/resume, health sensors, status page |
| M2 | Rollups + series API | Hourly/daily rollups, bucket selection, `/api/series`, `/api/current`; full (1.5 year) generator + performance check |
| M3 | Dashboard view | Line + stat panels, shared timeline, time picker, seasons, theme, auto-refresh (config files hand-written) |
| M4 | Editors | Sensor picker/editor, dashboard editor, settings screen, conflict handling |
| M5 | Export | CSV + PNG |
| M6 | InfluxDB import | Parser, mapping to sensor keys, valid-range filter, rollup recompute; tested once with the real export |
| M7 | Release + deploy | Docs, first release, install on HA, first-install checklist |

## Repository
- **Public** GitHub repository `wijv-frost` with a public GHCR image, MIT license (changed 2026-12-27; was private). HA needs no tokens.

### Layout
```
repository.yaml              HA: marks this as an add-on repository
wijv-frost/                  HA: add-on folder (metadata only)
  config.yaml  DOCS.md  CHANGELOG.md  icon.png  logo.png  translations/
Dockerfile                   built by CI with the repo root as context
pyproject.toml               Python project, ruff/mypy/pytest config
src/
  backend/wijv_frost/        Python package
  frontend/                  Vite + Preact + TS project
tests/
  backend/                   pytest (unit + fake-HA integration)
  frontend/                  vitest
tools/                       fake HA, data generator, import tool
docs/
.github/workflows/           CI + release
```
- Follows the official add-on repository structure (`repository.yaml` + one add-on folder with `config.yaml`, docs, icons, translations).
- Source lives in `src/` instead of the add-on folder. That works because HA does not build the image: `config.yaml` sets `image:` and HA pulls the ready-made image.

## Image
- Built by GitHub Actions and pushed to GHCR (`ghcr.io/<user>/wijv-frost`), amd64 only.
- Multi-stage Dockerfile:
  1. Node stage: build the frontend (Vite) into static files.
  2. Final stage: HA base Python image (Alpine), install the backend package, copy the static frontend. No Node.js at runtime.

## Versioning
- Semantic versioning (`MAJOR.MINOR.PATCH`) in `wijv-frost/config.yaml`.
- `CHANGELOG.md` in the add-on folder (shown by HA on update).
- Release = git tag `vX.Y.Z`; CI checks that the tag matches the version in `config.yaml`.

## CI (GitHub Actions)
- **On every push to `main`:**
  - Python: `ruff check`, `ruff format --check`, `mypy`, `pytest` (unit + fake-HA integration, small dataset).
  - Frontend: `tsc --noEmit`, `eslint`, `vitest`.
  - Docker image build (not pushed).
- **On a tag `vX.Y.Z`:** the same checks, then build and push the image to GHCR with that version tag.
- Playwright browser tests run only locally during development.
