# Development workflow

How changes go from an idea to a release on Home Assistant. Applies to people and to Claude (the LLM); rules specific to Claude are in `CLAUDE.md`.

## 1. Principles
- `main` is the released add-on: Home Assistant follows it, and it changes only through a release or hotfix pull request (PR).
- `dev` is the working branch. Work is committed to it directly; CI runs on every push.
- The spec (`docs/spec/10-spec.md`) is the source of truth. A change that deviates from it updates the spec in the same commit.
- Small steps: small, focused commits with green checks.

## 2. Local development
Everything is built and tested locally; the real Home Assistant only runs released versions.

### 2.1 Requirements
- Python 3.14 (the version of the HA base image), Node.js 24 LTS with npm, Docker (image build and smoke test), git.
- Commands run from the repository root unless stated otherwise. Windows (PowerShell) variants are given where they differ.

### 2.2 Set up
```sh
# Backend: virtual environment, package in editable mode plus dev tools (ruff, mypy, pytest)
python3.14 -m venv .venv                # Windows: py -3.14 -m venv .venv
source .venv/bin/activate               # Windows: .venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"

# Frontend
cd src/frontend && npm ci && cd ../..
```

### 2.3 Run locally
One command starts all three processes below in one console; Ctrl+C (or any of them exiting) stops all of them. Then open http://localhost:5173.

```sh
python -m tools.dev --seed                # first time, or to start over: 30 sensors, 30 days of history
python -m tools.dev                       # later runs: continue with the data in .local/
                                          # options: --days N (with --seed), --scenario PATH, --no-frontend
```

- The fake HA simulates the 30 sensors of `tools/dev_data/meetpunten-dev.json` in real time, so live data continues where the seeded history ends. It also records the last 10 days of their HA history (`--ha-history-days N`, 0 = none) for the HA history and statistics commands; states and 5-minute statistics are kept 10 days, hourly statistics forever, as in HA's default recorder settings. `--scenario PATH` plays a fixed scenario instead, such as `tools/fake_ha/scenarios/dev.json` (3 sensors).
- `--seed` moves the existing `.local/data` and `.local/config` to `.local/previous/<time>/`, copies `meetpunten-dev.json`, `dashboards-dev.json` and `settings-dev.json` into `.local/config/`, and generates the history through the real save rules (30 days: about 1 M samples, ~15 s). Stop a running `tools.dev` first. The rollups catch up within a minute or two after the start.
- To change the dev meetpunten or dashboards, edit `tools/dev_seed.py` and regenerate the files with `python -m tools.dev_seed --write-files`.
- `--local DIR` runs the backend on `DIR/data` and `DIR/config` instead of `.local/`. Use it for a kept data set, such as `.local/real-import/`: the full import of the real InfluxDB export (34 meetpunten, 46 M points, ~740 MB), made with `tools/import_mapping.json` (`python -m tools.dev --local .local/real-import`). Its meetpunten are not linked to the fake HA's sensors, so they show only the imported history. To make it again: put a copy of `export/homeassistant.jsonl.gz` and `tools/import_mapping.json` (as `mapping.json`) in `DIR/config/import/`, start with `--local DIR` on an empty `DIR/data`, and run scan and import on the Status page (~10 minutes).

Or by hand, in three terminals, each with the virtual environment active:

```sh
# 1. Fake HA on port 8123 (token "dev-token"), simulating the 30 dev sensors
#    (or: --scenario tools/fake_ha/scenarios/dev.json --repeat)
python -m tools.fake_ha --port 8123 --token dev-token --simulate

# 2. Backend on port 8099 against the fake HA, data in .local/
#    Windows: $env:WIJV_DATA_DIR=".local/data"; $env:WIJV_CONFIG_DIR=".local/config"; ...
WIJV_DATA_DIR=.local/data WIJV_CONFIG_DIR=.local/config \
WIJV_HA_URL=http://localhost:8123 WIJV_HA_TOKEN=dev-token WIJV_ALLOW_ANY_CLIENT=1 \
python -m wijv_frost

# 3. Vite dev server on http://localhost:5173 (proxies /api to the backend on 8099)
cd src/frontend && npm run dev
```

- Backend environment variables: `WIJV_DATA_DIR` (default `/data`, also holds `options.json`), `WIJV_CONFIG_DIR` (default `/config`), `WIJV_PORT` (default `8099`), `WIJV_HA_URL` (default `http://supervisor/core`), `WIJV_HA_TOKEN` (falls back to `SUPERVISOR_TOKEN`), `WIJV_FRONTEND_DIR` (built frontend to serve; unset in development, Vite serves it), `WIJV_ALLOW_ANY_CLIENT` (`1` accepts API requests from any address instead of only the Ingress proxy; needed locally, never set in the add-on).
- Log level: put `{"log_level": "debug"}` in `.local/data/options.json`.
- Generated test data: HA state events as JSON lines (`--out`) and/or samples produced by the real save rules in a database (`--db`, must not exist yet):
  ```sh
  python -m tools.generator --size small --out .local/small-events.jsonl.gz   # 30 sensors x 1 month
  python -m tools.generator --size small --db .local/small.db                 # ~1 M samples, ~15 s
  python -m tools.generator --size full  --db .local/full.db                  # 30 sensors x 1.5 years
  ```
- `.local/` is ignored by git.

### 2.4 Run all checks
The same checks as CI (`.github/workflows/ci.yml`); run them before every commit.

```sh
# Backend and tools
ruff check .
ruff format --check .
mypy
pytest

# Frontend
cd src/frontend
npx tsc --noEmit
npx eslint .
npx vitest run
cd ../..

# Versions (the five places in §7 are equal)
python tools/check_version.py
```

### 2.5 Build the image and run the smoke test
```sh
# Build only (repository root is the build context)
docker build -f addon/wijv-frost/Dockerfile --build-arg BUILD_VERSION=0.1.0 -t wijv-frost:dev .

# Build, start against the fake HA, wait for /api/status "ok", stop
python -m tools.smoke_test --build --image wijv-frost:dev
```

## 3. Branches
| Branch | Purpose | Branches from | Merges into | How |
|---|---|---|---|---|
| `main` | The released add-on. HA follows it. | – | – | Changes only through a release PR or a hotfix PR |
| `dev` | Integration: all ongoing work | `main` (once) | `main` | Release PR, **merge commit** |
| `feature/<slug>`, `task/<slug>`, `docs/<slug>` (optional) | Large or experimental work you may throw away | `dev` | `dev` | Locally, no PR (merge or squash, your choice) |
| `fix/<slug>` | Hotfix for a released version | `main` | `main`, then `main` → `dev` | Hotfix PR, **merge commit** |

- Most work is committed straight to `dev`. A short-lived branch is optional, for when you want to keep `dev` usable while something big or uncertain is in progress.
- Slugs are short kebab-case. Delete a short-lived branch after it is merged.
- No rebasing of `main` or `dev`. Releases and hotfixes use merge commits, so `main` and `dev` keep one shared history.
- After every release or hotfix, merge `main` back into `dev`. After a release this is a fast-forward (it only adds the merge commit); after a hotfix it brings the fix into `dev`.

## 4. Commits
- Commit often: after each meaningful step, with checks green.
- Message in the imperative, describing what changed: `Add band selection to save rules`.
- Commits made by Claude carry no `Co-Authored-By: Claude …` line (see `CLAUDE.md`).
- Never commit secrets, `*.db` files or anything from `export/`.

## 5. Pull requests
There are only two kinds, both into `main`:
- **Release PR** (`dev` → `main`), one per release (§8). This is the moment to review everything since the last release.
- **Hotfix PR** (`fix/<slug>` → `main`) (§9).

- PR description: what changed since the last release (the CHANGELOG entry is a good start), the spec sections touched, how it was tested, screenshots for UI changes.
- CI (`ci.yml`) must be green: lint, type checks, tests, version check, Docker build + smoke test. CI also runs on every push to `dev`, so problems show up before the release PR.
- A PR into `dev` is optional, for when you want CI or a review of one change in isolation.
- Branch protection on `main` (require PR + green CI) is recommended. It is free for a public repository.

## 6. Who does what
| Action | You | Claude |
|---|---|---|
| Commit to `dev` or a short-lived branch | ✓ | ✓ (without asking) |
| Push `dev` or a short-lived branch | ✓ | ✓ (without asking) |
| Open a release or hotfix PR | ✓ | only when asked |
| Approve / merge a PR into `main` | ✓ | only when you explicitly say so |
| Commit or push directly to `main` | avoid | never |
| Create a tag / release | ✓ | never |
| Change the spec | ✓ | after agreement, in the same commit as the change |

## 7. Versions
The version (semantic versioning, `MAJOR.MINOR.PATCH`) lives in five places that must be identical. CI checks this.

| File | Field |
|---|---|
| `addon/wijv-frost/config.yaml` | `version` |
| `addon/wijv-frost/CHANGELOG.md` | top entry `## X.Y.Z` |
| `pyproject.toml` | `version` |
| `src/frontend/package.json` | `version` |
| `src/frontend/src/version.ts` | exported constant |

- **MAJOR:** incompatible changes (e.g. a config file format change that needs manual action).
- **MINOR:** new features, including schema migrations that run automatically.
- **PATCH:** fixes.
- The version changes only in the release commit on `dev` (§8) or in a hotfix branch (§9), in all five places at once.
- During v1 development (before the first install) the version stays `0.x`; `1.0.0` is the first release installed on HA (M7).

## 8. Release order
Home Assistant offers an update **as soon as the version in `addon/wijv-frost/config.yaml` changes on `main`**. The image must therefore exist on GHCR *before* the release PR is merged.

1. Make sure `dev` contains everything for the release, CI on `dev` is green and the manual checks are done.
2. On `dev`: bump the version in all five places and write the CHANGELOG entry. Commit (`Release X.Y.Z`) and push.
3. Open the release PR `dev` → `main` (`Release vX.Y.Z`). Wait for CI, and review the whole diff.
4. **Tag the head commit of the release PR** with `vX.Y.Z` and push the tag.
5. Wait until `release.yml` has finished and `ghcr.io/<user>/wijv-frost:X.Y.Z` exists.
6. **Then merge** the release PR with a **merge commit** (not squash, so `main` and `dev` keep one history).
7. In HA: the update appears; read the changelog and update by hand ("Back up before update" on).

- Between steps 3 and 6, do not push to `dev`: every new commit joins the open PR, and the tag must be on its final head. Work that is not for this release waits on a short-lived branch.
- If step 6 happens before step 5, HA offers an update whose image does not exist and the update fails.

**First release only:** check after step 5 that the GHCR package is public (GitHub → Packages → `wijv-frost` → Package settings → Change visibility). HA pulls the image without credentials, so do this before step 6. A public package cannot be made private again.

## 9. Hotfix
For a fix that cannot wait for the next release from `dev`:
1. Create `fix/<slug>` from `main`. Commit the fix, bump the version to `X.Y.(Z+1)` in all five places and add the CHANGELOG entry.
2. Open the hotfix PR into `main`; wait for CI.
3. Tag its head commit, wait for the image, then merge with a merge commit (same order as §8 steps 4–6).
4. Merge `main` into `dev`, so the fix and the new version are in `dev` too.

## 10. Changing the spec or a decision
- Small clarifications: update the spec in the same commit as the code.
- A changed decision (scope, data model, API, UI behaviour): discuss first, then update the spec (and mark the decision file as superseded if needed) on `dev`, in the same commit as the change.
