# CI/CD Plan

Status: implemented (defaults). CI is in `.github/workflows/ci.yml`, image
publishing in `.github/workflows/release.yml`, production deployment in
`.github/workflows/deploy.yml` + `scripts/deploy_production.sh`. Repository
settings (environment reviewers, secrets, branch protection) still need to be
configured once in GitHub.

## Current state

`ci.yml` runs on every push to `main` and every PR:

| Job | What it proves |
| --- | --- |
| `lint-test` | `ruff check`, `ruff format --check`, `mypy apps/api/app`, scenario YAML validation, OpenAPI snapshot, `pytest apps/api/tests tests` against Postgres 16 |
| `migrations-postgres` | Alembic `upgrade head`, `downgrade -1`, `upgrade head` on a clean DB |
| `web` | generated API types current, TypeScript, ESLint, Vitest, production build |
| `e2e` | Playwright browser tests against the production build + mock Proxmox |
| `diagrams` | generated architecture diagrams are committed |

Gaps:

- No container image build/test in CI and no image registry push. Production
  docs build `oxblood/api:latest` on the host by hand.
- No CD at all: no staging/production environments, approvals, rollout health
  gate or rollback.
- No `concurrency` cancellation, least-privilege `permissions`, job timeouts,
  dependency/security scanning or test artifact retention.
- No release/tag discipline (image tag is `latest`, not an immutable SHA/digest).

## Target pipeline

```
PR / push
  -> CI (fmt, lint, mypy, unit, migrations, web, e2e, diagrams)
  -> build image (no push, BuildKit cache) on every PR

push main
  -> CI
  -> publish image: ghcr.io/aimansam/oxblood:<short-sha> (+ main)
  -> optional auto-deploy to staging

tag vX.Y.Z (manual approval)
  -> publish image: ghcr.io/aimansam/oxblood:vX.Y.Z (+ short-sha, latest)
  -> deploy production (GitHub Environment: required reviewer)
       backup DB -> update checkout/scenarios -> pull pinned image ->
       compose up -d api -> wait /healthz + /readyz -> smoke /app/ ->
       rollback previous tag on failure
```

## 1. CI hardening (low risk, first)

Keep `ci.yml` as the single quality gate and add:

- `concurrency: {group: ci-${{ github.ref }}, cancel-in-progress: true}`.
- Top-level `permissions: {contents: read}`; jobs that need more declare it.
- `timeout-minutes` per job (lint-test ~20, web ~15, e2e ~25, migrations ~10).
- `docker build` smoke job (no push) using `docker/build-push-action` with
  `cache-from/to: type=gha`; build context is the repo root and Dockerfile
  `apps/api/Dockerfile` (it builds the web UI in stage `web`).
- Upload Playwright report on failure (already done) and keep `pytest`/coverage
  artifacts optional.
- Advisory security checks (fail only on high severity, or start with SARIF):
  `pip-audit` for `apps/api`, `npm audit --omit=dev` for `apps/web`, optional
  CodeQL for Python/TypeScript.
- Enable Dependabot for `pip` (`apps/api`), `npm` (`apps/web`), `docker`
  (`apps/api`) and `github-actions`.

Branch protection on `main`: require `lint-test`, `migrations-postgres`,
`web`, `e2e`, `diagrams` and the image build check; require PR review; no
direct pushes; linear history optional.

## 2. Image publish (GHCR)

Add `.github/workflows/release.yml` (triggered on `push main`, `push tags v*`,
and `workflow_dispatch`):

1. Reuse CI checks (or require them via `workflow_run` / branch protection).
2. `docker/setup-buildx-action`, `docker/login-action` to `ghcr.io` with
   `GITHUB_TOKEN` (`packages: write`).
3. `docker/metadata-action` tags:
   - `ghcr.io/aimansam/oxblood:sha-<7-char>` on every run
   - `:main` on main
   - `:vX.Y.Z`, `:X.Y`, `:latest` on semver tags
4. Build and push `linux/amd64` (host is x86-64 PVE/Docker); record the image
   digest in the job summary and as a workflow artifact. Enable BuildKit cache
   and `provenance: true` / SBOM.
5. Keep the image self-contained: no `.env`, no secrets; web build and API code
   are baked in. The runtime image already installs `genisoimage` and
   `cryptography` dependencies via `pyproject.toml`.

Release flow:

- Merge to `main` -> `sha-<short>` image published automatically.
- Choose a release -> tag `vX.Y.Z` (annotated) -> semver image tags published.
- Production pins an immutable tag/digest (never `latest`).

## 3. CD to production

Add `.github/workflows/deploy.yml` with GitHub Environments:

- `staging` (optional): auto-deploy `main` image after publish if a staging
  host exists.
- `production`: triggered by `release: published` or a tag `v*`, requires
  reviewer approval, and only allows `main`/tags.

Deployment host contract:

- Docker + Compose plugin, repo checkout at e.g. `/opt/oxblood` containing
  `deploy/docker-compose.production.yaml`, `scenarios/` (mounted read-only at
  `/scenarios`) and a pre-provisioned `deploy/.env.production` (never uploaded
  by CI).
- SSH access for a deploy user (`DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_SSH_KEY`,
  `DEPLOY_KNOWN_HOSTS` stored as environment secrets; key restricted to that
  host). If the host is not reachable from GitHub-hosted runners, run the same
  job on a self-hosted runner on the internal network instead.
- Traefik owns ports 80/443; Postgres data is the `postgres-data` volume.

Deploy steps (idempotent, host-side script or inline SSH):

1. **Preflight**: verify disk space, load `.env.production`, verify Compose file.
2. **Backup DB**: run `scripts/backup_db.sh` and verify the dump is non-empty
   (same guard as `scripts/cleanup.sh`).
3. **Update the Compose file and scripts**: `git fetch --tags && git checkout <tag/sha>`. The
   scenarios are in the image, so they always match it.
4. **Pull pinned image**: set `OXBLOOD_API_TAG=vX.Y.Z` (or digest) in the host
   env / compose invocation and `docker compose -f deploy/docker-compose.production.yaml
   --env-file deploy/.env.production pull api`.
5. **Roll out**: `up -d --no-deps api` (Postgres/Traefik stay running). The API
   `prestart.py` applies Alembic migrations before uvicorn starts.
6. **Health gate**: poll `http://127.0.0.1` via the container (`/healthz`,
   `/readyz`) and `/app/` with a timeout (e.g. 120s); fail if not healthy.
7. **Rollback**: if the gate fails, record the previous tag/digest, set it back
   and `up -d --no-deps api`; report failure. DB rollback is only from the
   pre-deploy backup because migrations already ran.
8. **Record**: write the deployed tag/digest and timestamp to the workflow
   summary / deployment record.

Migration policy for safe rollback: use expand/contract migrations (add
nullable columns/tables first, remove old ones in a later release), keep the
CI `downgrade -1` check, and take the backup in step 2 before every deploy.
Migrations currently run automatically in the API entrypoint, so a deploy and
migration are the same event; never deploy code that requires an irreversible
migration without the backup.

## 4. Environments and secrets

| Environment | Trigger | Protection | Secrets |
| --- | --- | --- | --- |
| `staging` (optional) | `main` publish | optional reviewers | SSH host/user/key, known_hosts |
| `production` | `v*` tag / manual approval | required reviewer, main/tag restrict | SSH host/user/key, known_hosts |

Rules:

- Image registry uses `GITHUB_TOKEN` only; no long-lived registry token.
- Host `.env.production` (Postgres password, token secret, PVE token, bootstrap
  admin, ACME email, hostname) lives on the host and is never committed or
  copied by workflows.
- PVE credentials stay in the host env/config, not in GitHub Actions.
- Rotation: SSH deploy key and `OXBLOOD_TOKEN_SECRET` rotation procedure in the
  runbook; least-privilege deploy user in the `docker` group.

## 5. Scope boundaries

- **PVE setup is not CD.** `scripts/pve_setup.sh` / `scripts/pve_cleanup.sh`
  manage host templates/baselines and need PVE credentials; they should remain
  explicit operator actions. Optional later: a self-hosted runner scheduled
  read-only `scripts/pve_setup.sh check` for drift alerts, never auto-baking
  from GitHub-hosted runners.
- **Database backups** stay host-local; optionally ship the dump to object
  storage from a scheduled host cron/job (not from privileged deploy secrets).
- **Observability** stays on `/healthz`, `/readyz`, `/metrics`; the deploy gate
  uses them and external scrapers can alert on `up == 0`.

## 6. Phases

1. **CI guardrails** — concurrency, permissions, timeouts, PR image build smoke,
   branch protection required checks, Dependabot.
2. **Publish** — `release.yml` to GHCR with SHA + semver tags, digest recorded;
   production docs switch from `docker build` to pulling pinned image.
3. **Deploy production** — host deploy script, `deploy.yml` with `production`
   environment approval, backup + health gate + rollback; run one dry run and
   one real release.
4. **Polish** — optional staging environment, security scans in CI, SBOM/
   provenance verification, scheduled PVE read-only check on self-hosted runner.

## Implemented defaults and one-time setup

Chosen defaults:

- **Registry:** GHCR `ghcr.io/<owner>/<repo>` using `GITHUB_TOKEN`; set package
  visibility to public so the host can pull without storing a registry token
  (or run `docker login ghcr.io` on the host for a private package).
- **Triggers:** `release.yml` publishes on pushes to `main` (`sha-<short>`,
  `main`); `version.yml` names that image on `vX.Y.Z` tags (`vX.Y.Z`, `latest`). `deploy.yml` deploys on a
  published GitHub Release or manual `workflow_dispatch` with a `vX.Y.Z` tag.
- **Approval:** `deploy.yml` uses the `production` GitHub Environment; add
  required reviewers there. Deploy also needs the secrets `DEPLOY_HOST`,
  `DEPLOY_USER`, `DEPLOY_SSH_KEY`, `DEPLOY_KNOWN_HOSTS` and optional variable
  `DEPLOY_PATH` (default `/opt/oxblood`).
- **Host contract:** clean repo checkout at `DEPLOY_PATH` with
  `deploy/.env.production`, Docker Compose, `scenarios/`, and network/SSH access
  from GitHub-hosted runners. If the host is not reachable from GitHub, move the
  `deploy` job to a self-hosted runner or run `scripts/deploy_production.sh` by
  hand after checkout.
- **Rollback:** previous container image tag is restored on a failed health
  gate; the pre-deploy DB backup is the recovery point for migrations.
- **CI:** `docker-build` job builds the image without pushing on every PR/push;
  Dependabot covers `apps/api` (pip + Docker), `apps/web` (npm), `deploy`
  (Docker) and GitHub Actions. Branch protection should require `lint-test`,
  `migrations-postgres`, `web`, `e2e`, `diagrams` and `docker-build`.
- **Staging:** not created; add a second GitHub Environment/host with the same
  workflow when needed.
- **PVE host:** remains managed explicitly with `scripts/pve_setup.sh` /
  `scripts/pve_cleanup.sh`, not by CD.
