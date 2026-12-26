# AI.md — Development Playbook

Short, repeatable workflow for making changes in this repo with minimal rework. Read this,
[README.md](README.md), and the relevant guide in `docs/` before editing.

## Repo map

- `apps/api` — FastAPI control plane (SQLAlchemy 2 async, Alembic). Routers in `app/routers`
  (`drills_v2/` and `admin/` are packages); Proxmox access in `app/runners` (`adapter.py` interface;
  `real_adapter*.py` mixins; `mock_adapter.py`); runner state machine in `runner*.py` mixins.
- `apps/web` — React 18 + TypeScript + Vite + Tailwind UI served at `/app/`. Typed API client is
  generated from `apps/web/openapi.json`. The live range map is React + SVG in
  `src/features/threat-map/map/` (pure layout in `model.ts` with tests).
- `apps/api` also serves the React build at `/app/` (`app/routers/web.py`, registered last). There is
  no separate portal, Flask app or proxy. The web build is baked into the API image.
- `scenarios/` — shipped scenario YAML, built into the API image with `templates/manifest.yaml` (schema `schemas/scenario.schema.json`); `scenarios/dev/` is a
  two-VM test range, loaded only with `OXBLOOD_DEV_SCENARIOS=true` (see `scenarios/README.md`); frozen retired test
  scenarios live in `apps/api/tests/fixtures/scenarios/`.
- `deploy/` — Compose stacks: everyday `docker-compose.yml` (api + postgres, port 5000), demo
  `docker-compose.demo.yml` (mock Proxmox on 5050), production `docker-compose.production.yaml`
  (Traefik/HTTPS).
- Competition: `apps/api/app/services/teams.py`, `competition_flags.py`, router
  `routers/drills_v2/competition.py`, UI `apps/web/src/features/competition/`; guide
  `docs/competition.md`.
- `docs/` — architecture, operations runbook, range preparation, PVE setup, control VM, Wi-Fi/OpenVPN,
  competition, database, CI/CD. Prefer these references over guessing.

## Default loop

1. **Read the nearby code and tests first.** Match existing patterns; do not introduce a new library,
   service, proxy, queue or database without checking `README.md`, `docs/`, and existing code.
2. **Keep changes small and focused.** Stage only intended files. Never commit `challenge.zip`, `.env`,
   generated certs, backups or credentials.
3. **Backend changes**
   - Add/adjust API tests in `apps/api/tests/` and pure tests in `tests/` when relevant.
   - If the API request/response changes, update the OpenAPI snapshot and generated web types (below).
   - Run targeted tests while iterating, then ensure CI checks pass.
4. **Web changes**
   - Follow existing React Query keys/invalidation patterns and component conventions.
   - In `apps/web`: `npm run typecheck && npm run lint && npm test && npm run build`.
5. **Before pushing**
   - `ruff check . && ruff format --check .`
   - `mypy apps/api/app`
   - `python3 tools/validate_scenario.py scenarios/`
   - OpenAPI check and targeted/affected `pytest` (plus full `pytest apps/api/tests tests` for broad changes).
   - Web typecheck/lint/test/build.
6. **Commit, push, and watch CI.** Every completed change is committed and pushed to `main`; do not
   leave work only local. Then wait for CI to be green on the pushed commit:
   `gh run list --workflow CI --limit 1` and `gh run watch <run-id> --exit-status`.
   `Publish image` is a separate workflow and should also be checked for runtime changes.

   ```bash
   git add <intended files>
   git commit -m "<concise summary>"
   git push origin main
   ```

7. **Update the control VM for runtime changes.** A committed/pushed change is not deployed until the
   control VM pulls the published GHCR API image (which includes the web build; wait for `Publish image`
   to finish first) and restarts the API. Setup scripts and the control VM pull from
   `ghcr.io/aimansam/oxblood:<tag>` by default, with local build as a fallback. Docs-only changes do not
   need a VM rebuild. See the control VM section below.

## Important repo invariants and gotchas

- **PostgreSQL only.** There is no SQLite mode. Tests rebuild a `_test` database with Alembic and wipe
  it between tests; never point tests at the live DB. `apps/api/tests/pgutil.py` refuses unsafe names.
- **Migrations.** A new table must be added to `tools/erd_data.py` (a test fails otherwise), then run
  `python3 tools/gen_diagrams.py`. `test_alembic.py` runs full downgrade/upgrade; CI runs
  `migrations-postgres`.
- **Single API worker.** Rate limits and setup-job progress live in process memory. Do not run multiple
  workers or reintroduce Redis/monitoring stacks that were removed on purpose.
- **Do not reintroduce removed pieces** (MinIO, WireGuard/VPN, Authentik, Flask portal) without a real
  feature need.
- **VM ownership.** VMs carry an `oxblood-install-<id>` Proxmox tag (`services/vm_owner.py`). Any new code that
  stops, resets or deletes a VM must go through the adapter or call `refuse_protected_vm` first.
- **VM seeding** uses the QEMU guest agent, not cloud-init snippets (PVE 9 rejects snippet uploads).
- **Tests patch names** through the submodule that uses them; an imported-inside-function name must be
  patched at its source module, otherwise tests silently call the real service.
- **Removed/renamed roles and APIs** are covered by E2E; check `apps/web/e2e/` when changing flags,
  templates or roster visibility.
- **No attribution trailers** (e.g. generated-by/co-authored markers) in commit messages.

## Fast commands

### Web

```bash
cd apps/web
npm run typecheck
npm run lint
npm test
npm run build
```

### Backend tests (PostgreSQL is required)

The API test suite must use a database whose name ends in `_test`. Do not point it at the live DB.

```bash
# Throwaway database (choose a free port; 55432 avoids the usual localhost:5432 service)
docker run -d --rm --name oxblood-test-pg \
  -e POSTGRES_USER=oxblood -e POSTGRES_PASSWORD=oxblood -e POSTGRES_DB=oxblood_test \
  -p 55432:5432 postgres:16-alpine

OXBLOOD_TEST_DB_URL=postgresql+asyncpg://oxblood:oxblood@localhost:55432/oxblood_test \
  pytest -q apps/api/tests/test_bulk_players.py apps/api/tests/test_roster_edit_status.py

docker rm -f oxblood-test-pg
```

Run the full suite when shared services/routers/models change:
`pytest apps/api/tests tests` (it is slow; run targeted tests while iterating).

### Lint and type checks

```bash
ruff check .
ruff format --check .
mypy apps/api/app
python3 tools/validate_scenario.py scenarios/
```

`mypy` is blocking in CI but may not be installed globally. Run it in the API dev environment or a
Python 3.12 container (`pip install -e "apps/api[dev]"`).

## API changes: OpenAPI and generated types

After any API request/response/schema change, regenerate BOTH:

```bash
# Source of truth matches CI: Python 3.12 and a clean API dev install.
docker run --rm -v "$PWD":/repo -w /repo python:3.12-slim \
  sh -c "pip install -q -e 'apps/api[dev]' && python tools/export_openapi.py"

cd apps/web && npm run gen:api
```

Important: the local `python3` may be Python 3.11, while CI uses Python 3.12. OpenAPI output can differ
(for example `UploadFile` gains `"format": "binary"` under 3.12). If local
`python3 tools/export_openapi.py --check` disagrees with CI, generate under Python 3.12 and treat the
CI environment as authoritative. Inspect `git diff apps/web/openapi.json apps/web/src/api/schema.d.ts`
before committing.

## Web/player-management invariants

- Roster edits are allowed only for `scheduled`, `active` and `paused` exercises; completed/cancelled
  exercises are locked. Keep backend enforcement and UI disabled states in sync.
- Bulk account creation must remain atomic: send all pasted names in one request (`rows` payload) and
  show one-time generated passwords only after success. Never loop over independent create requests
  without handling partial failure.
- Existing accounts should be enrolled and placed on a team in one API call; do not split that into two
  user-visible mutations.
- Team sides change per round in swap competitions. Derive sides from round assignments
  (`teamSides()`), never assume the first half is always red.
- Generated passwords are one-time secrets: keep CSV formula escaping and never log or persist them.

## Migrations and data

- New tables must also be added to `tools/erd_data.py`; run `python3 tools/gen_diagrams.py`.
- Test migrations with `pytest apps/api/tests/test_alembic.py` (or rely on CI's
  `migrations-postgres` job).
- Do not use SQLite; PostgreSQL-only tests and models are intentional.
- One API worker only (rate limits/setup jobs live in memory).

## CI jobs to expect

`CI` runs: `lint-test` (Ruff, format, MyPy, scenario/schema checks, OpenAPI snapshot, API pytest),
`migrations-postgres`, `web`, `e2e`, `docker-build`, `bank-challenge-build` matrix, and `diagrams`.
`Publish image` builds/pushes runtime images on `main`.

Common failures and fixes:
- **OpenAPI snapshot out of date / format differences** → regenerate under Python 3.12 (above).
- **MyPy** → run `mypy apps/api/app`; avoid reusing a loop/query variable with a different result type.
- **E2E flags/templates** → update hardcoded red flag constants and the mock template list in
  `apps/web/e2e/serve_api.py` when templates change.
- **E2E lifecycle/map** → shared DMZ machines are visible to players; update stale “no machines”
  expectations if visibility rules change.

## Control VM deployment (lab / live environment)

**Current lab target:** we have a dedicated control VM (`oxblood-control`, VMID `130`) managed through
the lab PVE host. Use the operator-provided PVE/control host values for SSH/QGA access; do not hardcode
IP addresses or credentials in this repo.
- Checkout: `/opt/oxblood`
- App is served on port `5000` (`/app/`); API health is `/healthz`

The API image is built and published to GHCR by `.github/workflows/release.yml` on `main`
(`sha-<short>`, `main`, `latest`) and `v*` tags (`vX.Y.Z`, `X.Y`, `latest`). It builds the React UI in
a first stage, so pulling the image ships both backend and web changes. `scripts/install.sh`,
`tools/pve_control.py`, and the control VM pull from GHCR by default; they fall back to a local build
if the pull fails. Never deploy with `git reset --hard` on the control VM because `/opt/oxblood` has
deployment-local modifications and an existing `deploy/.env`.

Typical control VM deploy flow:

1. Add a temporary SSH public key to the control VM through the PVE host's QGA interface, or use the
   existing operator SSH path.
2. Wait for `Publish image` to finish for the target commit, then fetch and apply only the
   config/compose/scenario files changed by the commit (do not reset unrelated local changes):

   ```bash
   ssh root@<control-vm> '
     cd /opt/oxblood &&
     git fetch origin main &&
     git checkout origin/main -- <changed non-image paths...>
   '
   ```

3. Pin the immutable image tag in `/opt/oxblood/deploy/.env` (preserve all secrets and other values):

   ```bash
   OXBLOOD_API_IMAGE=ghcr.io/aimansam/oxblood
   OXBLOOD_API_TAG=sha-<short-commit>
   ```

4. Pull and restart the API from GHCR, then verify health, UI, and favicon:

   ```bash
   ssh root@<control-vm> '
     cd /opt/oxblood &&
     docker compose -f deploy/docker-compose.yml pull api &&
     docker compose -f deploy/docker-compose.yml up -d --no-build api &&
     docker ps --format "{{.Names}} {{.Status}}" | grep oxblood &&
     curl -fsS http://localhost:5000/healthz &&
     curl -fsS -o /dev/null -w "%{http_code}\n" http://localhost:5000/app/ &&
     curl -fsS -o /dev/null -w "%{http_code}\n" http://localhost:5000/app/favicon.svg
   '
   ```

   If GHCR is unreachable, fall back explicitly with
   `docker compose -f deploy/docker-compose.yml up -d --build api`.

5. Remove the temporary SSH key from `/root/.ssh/authorized_keys` when done (the VM normally has an
   empty `authorized_keys`; add a key through the PVE host QGA only for the deploy, then remove it).

Fresh setup scripts:
- `scripts/install.sh`: pulls the published image by default (`OXBLOOD_API_IMAGE` /
  `OXBLOOD_API_TAG` in `deploy/.env`, default `ghcr.io/aimansam/oxblood:latest`), with local build
  fallback (`OXBLOOD_INSTALL_SOURCE=build` or a local image repo forces build;
  `OXBLOOD_NO_BUILD_FALLBACK=1` rejects fallback).
- `tools/pve_control.py` / `scripts/pve_setup.sh control setup`: renders the image values into the
  control VM env, pulls first, and falls back to a local build if pull fails.

Safety rules:
- Do not disrupt live drill VMs or the running baseline; only restart the API container for a normal
  code deploy.
- Preserve `/opt/oxblood/deploy/.env` and local deployment changes.
- If backend or web code changed, wait for the new GHCR image and pull that immutable tag on the
  control VM; syncing source files alone does not change the running container. Compose/config changes
  still need their changed paths synced.
- Do not commit credentials or secrets.

## Definition of done

- [ ] Intended files changed; no secrets, `challenge.zip`, or unrelated files staged.
- [ ] API schema/OpenAPI/types regenerated when needed.
- [ ] Ruff, MyPy, affected pytest, scenario validation pass.
- [ ] Web typecheck, lint, tests, build pass.
- [ ] Changes committed and pushed to `main`.
- [ ] CI green (and `Publish image` green for runtime changes).
- [ ] If runtime behavior changed: published image pulled/restarted on the control VM (or local build
      fallback), health/UI verified, temporary access removed.
