## Documentation

- All documentation goes in `docs/`.
- File names follow `NN-<slug>.md`: a two-digit number that sets the order, then a short kebab-case slug.
- Number in steps of 10 (10, 20, 30, …) so new files can be slotted in between.
- Subfolders `docs/decisions/` and `docs/spec/` follow the same numbering. Exception: `docs/README.md` (the index, shown by GitHub) keeps its name.

## Key docs (read these before searching)

- Index of all docs: `docs/README.md`.
- Spec (source of truth): `docs/spec/10-spec.md`. Architecture §2, data model §3, collection rules §4, API §5, UI §6, test plan §8, milestones §9, build §10.
- Architecture decisions: `docs/decisions/60-architecture.md`.
- Development workflow: `docs/30-development.md`. Setup §2.2, run locally with seeded data §2.3 (`python -m tools.dev --seed`), all checks §2.4, image and smoke test §2.5, branches/commits/PRs §3–5, versions and releases §7–9.
- Release and first-install checklist: `docs/40-release-checklist.md`.
- Dev tooling: `tools/dev.py` (full local stack), `tools/dev_seed.py` (seed data), `tools/fake_ha/` (fake HA), `tools/generator/` (test data).

## Working with prompts

- Start every response to a request by restating it in your own words. Improve or sharpen it where that helps.
- If your restatement changes the request substantially (scope, intent, or a design choice), ask before acting.
- If a request is unclear, ask for clarification instead of guessing.


## Project

- Home Assistant add-on "WIJV FROST" (slug `wijv_frost`): long-term sensor storage + linked graphs for the Winterswijk ice rink.
- The spec in `docs/spec/10-spec.md` is the source of truth. Where a decision file differs, the spec wins.
- Build in milestone order (spec §9, M0 → M7). Finish a milestone (green checks) before starting the next.
- Do not deviate from the spec silently. If something in the spec is wrong, unclear or missing, ask first; after agreement, update the spec in the same commit as the change.

## Languages

- Code, identifiers, comments, commit messages, docs and `DOCS.md`: English.
- All user-facing UI text: Dutch, kept in one place in the frontend (no Dutch strings scattered through components).
- Domain term "meetpunt" (plural "meetpunten") is used untranslated, also in code.

## Development rules

- Python: type hints everywhere, `mypy` must pass, format and lint with `ruff`.
- TypeScript: `strict` mode, no `any` without a comment explaining why.
- Async backend: never block the event loop. SQLite and file I/O run in a thread/executor.
- Time: store and pass unix seconds (UTC) everywhere; convert to local time (HA time zone) only for display, daily buckets and CSV.
- Values: stored as integers × 10^decimals; convert only at the database boundary.
- Config files (`meetpunten.json`, `dashboards.json`, `settings.json`): always written atomically, pretty-printed with stable key order, validated with pydantic.
- Schema changes only via a new numbered migration; never edit an existing migration.
- Logging stays minimal (spec §6.7): no per-value or per-minute logging at `info`.
- No new runtime dependencies (Python or npm) without asking first. Allowed: aiohttp, pydantic, Preact, ECharts (pinned), Vite, and the test/lint tools in the spec.

## Testing

- Tests cover the risky logic only (see spec §8.3). Prefer fixing a bug quickly over writing tests in advance. When fixing a bug in that logic, add one regression test.
- Before each commit run the checks that apply: `ruff check`, `ruff format --check`, `mypy`, `pytest`, `tsc --noEmit`, `eslint`, `vitest`. Do not commit with failing checks.
- Never weaken or delete a test to make it pass; fix the code, or ask if the test itself is wrong.
- Tests must not depend on a real Home Assistant: use the fake HA in `tools/`.
- Playwright browser tests are run locally only, not in CI.

## Data and secrets

- `export/` holds the real InfluxDB export: read-only, never modified, never committed. Process it with scripts outside that folder.
- Never commit tokens, `.env` files or generated databases (`*.db`).

## Git

- Commit often, without asking: after each meaningful step (a new idea written down, a decision recorded, a file restructured).
- Never include Claude Co-Author in your commit. 
- Commit messages in the imperative ("Add grouping sensor"), stating what changed, not the conversation behind it.
- Workflow, branches, merge methods and release order: `docs/30-development.md`.
- `dev` is the working branch: commit and push to it without asking. Use a short-lived branch from `dev` (`feature/…`, `task/…`, `docs/…`) only for large or experimental work, and merge it back into `dev` locally, without a PR.
- Never commit or push directly to `main`. It changes only through a release PR (`dev` → `main`) or a hotfix PR (`fix/…` from `main`).
- Open release or hotfix PRs only when asked. Merge into `main` only when the user explicitly says so; never approve, tag or create releases.
- Version bumps happen only in the release commit on `dev` or in a hotfix branch, in all five places at once (see `docs/30-development.md` §7–9).
