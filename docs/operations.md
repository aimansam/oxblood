# Operations runbook

## What runs

| Container | What it is |
| --- | --- |
| `api` | One FastAPI service: the web UI at `/app/`, the REST API under `/api/`, and the runner that clones, seeds and tears down machines on Proxmox. |
| `postgres` | The only database: exercises, players, the score ledger and the audit log. |

The production compose file adds `traefik` in front for HTTPS. Nothing else ships: no cache, no object store and
no monitoring servers.

## Deploying

The everyday stack lives in `deploy/docker-compose.yml`. Settings come from `deploy/.env` (git-ignored).
`scripts/install.sh` creates it with generated secrets on the first run, pulls the published GHCR API image
(`ghcr.io/aimansam/oxblood:<tag>`), starts the stack and waits until it is ready; it never overwrites an existing
`deploy/.env`. It falls back to a local build if the pull fails (set `OXBLOOD_NO_BUILD_FALLBACK=1` to reject that,
or `OXBLOOD_INSTALL_SOURCE=build` / a local `OXBLOOD_API_IMAGE=oxblood/api` to build locally). By hand:

    cp deploy/.env.example deploy/.env                 # first time only; set the secrets
    docker compose -f deploy/docker-compose.yml pull api
    docker compose -f deploy/docker-compose.yml up -d --no-build --remove-orphans

The API image includes the web UI build, the scenarios and the VM template list; pulling a newer tag ships them all.
A server therefore needs only `deploy/docker-compose.yml` and `deploy/.env`, without a checkout; clone the repo for the
scripts in `scripts/`. To build from the local
checkout instead, set `OXBLOOD_API_IMAGE=oxblood/api` and `OXBLOOD_API_TAG=dev` and use `up -d --build`. On start the API
applies any pending database migrations, then syncs the scenario catalog. Check it:

    curl -s localhost:5000/readyz          # {"status":"ok","checks":{"postgres":"ok"}}
    docker logs oxblood-api | tail

Admins can also install (or uninstall) a scenario from **Organizations → Install
scenario** in the web UI: install syncs the scenario's YAML, bakes missing
Linux templates and builds snapshot baselines when capacity allows; uninstall
archives the scenario, removes its snapshot baselines and can optionally remove
auto-bake templates used only by it. For the full PVE prep flow and CLI scripts
(`scripts/pve_setup.sh`, `scripts/pve_cleanup.sh`) see `docs/pve-setup-plan.md`.

**Editing scenarios.** To use the checkout's `scenarios/` instead of the image's, set
`OXBLOOD_SCENARIOS_DIR=/workdir/scenarios` in `deploy/.env` and recreate the API. An `.env` from before the image
included scenarios has this line already; remove it to use the image's. Images older than that have no scenarios, so
keep the line when going back to one.

**Sharing a Proxmox host.** Each install tags the machines it creates with `oxblood-install-<id>`. **Settings >
Maintenance** lists only machines with the install's own tag, and stop, reset, delete and uninstall refuse a
machine tagged by another install. Machines from before this have no tag: the button never lists them (remove them in
Proxmox), but the other actions still accept them. So do not point a copy of a live database at the same Proxmox while
live still uses untagged machines. The id belongs to the database server, not the data: after restoring a backup on a
new server, set `OXBLOOD_INSTALL_ID` to the old id, which the refusal message shows, to take over its machines.

**Upgrading.** Back up first (`scripts/backup_db.sh`, see `deploy/backup/README.md`), pull the new image tag and
recreate the API (`docker compose -f deploy/docker-compose.yml pull api && docker compose -f deploy/docker-compose.yml up -d --no-build api`).
`--remove-orphans` removes containers that earlier versions started and the current compose file no longer
defines. It never removes volumes; old ones such as `oxblood-cyber-drill_redis-data` stay until you
`docker volume rm` them. To go back, restore the dump and run the previous commit.

**Accounts.** Admins manage them under **Settings > Users**. Disabling or deleting an account, or giving it another
name, role or password, signs it out at once. Deleting a player keeps their results in the exercises they played.
The last admin who can sign in cannot be disabled, demoted or deleted. New passwords need 10 characters. Every change
is in the audit log with who made it: `GET /api/v1/audit?action=user.` There are no reset links; an admin gives a new
password with **New password**. If no admin can sign in any more, make a token on the server with
`tools/issue_token.py --role admin --ttl 1h` and use it with the API.

**Changing Proxmox.** Under **Settings > Proxmox** another address, node or storage is refused while an exercise or a
range is up. A new token for the same place is not, so an expired one can be replaced at any time.

**Demo.** `deploy/docker-compose.demo.yml` runs the whole app against an in-memory Proxmox, seeded with a live
team competition, on port 5050 (see the README). It needs no `.env` and keeps nothing between runs.

### Updating

Once per server, as root (new control VMs made by `pve_setup.sh control setup` have it already):

    scripts/update.sh --setup

After that, use **Settings > Updates** in the web UI, or on the server:

    scripts/update.sh            # to the newest released version
    scripts/update.sh --check    # only look
    scripts/update.sh --back     # to the version used before the last update

An update is refused while an exercise is active or paused or its range is up. Otherwise it downloads the new
version, backs up the database, restarts only the app (about a minute) and checks it. If the new version does not come
up, the old one returns by itself. The backup is loaded only if the failed version had already changed the database
structure; the replaced database is kept as `oxblood_failed_<date>`. Going back is refused when the older version
cannot read the current database. `deploy/.env` keeps its values: only `OXBLOOD_API_TAG` changes. The Compose file and
the scripts are updated along, except files you changed yourself, which are left alone and named in the result.

How it works: the app has no access to Docker. It writes one line to `/var/lib/oxblood-update/requests`, and the
systemd unit `oxblood-update` runs the script, which accepts only "back" or the newest version by name. Its log is
`journalctl -u oxblood-update`. A copy built from source is updated with
`git pull && docker compose -f deploy/docker-compose.yml up -d --build api`.

### Releasing a version

Pushing to `main` offers nothing to servers. To release what is on `main`, tag it:

    git tag v0.4.0 && git push origin v0.4.0

OxBlood is still in development, so versions are 0.x; 1.0.0 is kept for the launch. Raise the last number for fixes
and the middle one for new features. After the launch, raise the first one when people have to do something themselves
after updating. `.github/workflows/version.yml` then waits for CI and the image of that commit, puts the
name on that same image and moves `latest`, which is what servers update to. It refuses a commit that failed CI or is
not on `main`, a lower number than the last release, and a name that was already used. Settings > Updates lists the
`feat:` and `fix:` commit titles since the running version, so write those for the people who use OxBlood.

To try a commit before releasing it: `scripts/update.sh --to sha-1a2b3c4`.

### Removing OxBlood

    scripts/cleanup.sh

No arguments, no questions. It removes this project's containers, network and data volumes for the everyday stack and
the demo, the configured API image (default `oxblood/api:dev`) and `deploy/.env`. Since that deletes the database, it writes a backup first
to `~/oxblood-backups/oxblood-<date>.sql.gz` (set `OXBLOOD_BACKUP_DIR` to put it elsewhere). If the database is
stopped it starts it just long enough to dump it, and if the dump cannot be made or is empty it stops **before
deleting anything**. The image is kept if something else still uses it, and the production stack is never touched.
To restore a backup into a fresh install, see `deploy/backup/README.md`.

### Production (HTTPS)

`deploy/docker-compose.production.yaml` puts Traefik in front of the API with a Let's Encrypt certificate and does not
publish the API port. It runs the published GHCR image and reads its settings from an env file:

    cp deploy/.env.example deploy/.env.production      # edit: secrets and the public hostname

Images are published by `.github/workflows/release.yml` on `main` (`sha-<short>`, `main`) and named by
`version.yml` (`vX.Y.Z`, `latest`; see "Releasing a version"). Production deploys use the version tag:

    # on the production host, after the GitHub `production` environment is approved
    RELEASE_TAG=vX.Y.Z OXBLOOD_API_IMAGE=ghcr.io/aimansam/oxblood ./scripts/deploy_production.sh

or manually:

    export OXBLOOD_API_IMAGE=ghcr.io/aimansam/oxblood OXBLOOD_API_TAG=vX.Y.Z
    docker compose -f deploy/docker-compose.production.yaml --env-file deploy/.env.production pull api
    docker compose -f deploy/docker-compose.production.yaml --env-file deploy/.env.production up -d --no-deps api

`.github/workflows/deploy.yml` runs the host script over SSH on published releases (or
`workflow_dispatch` with a tag); configure the `production` GitHub Environment with required
reviewers and secrets `DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_SSH_KEY`, `DEPLOY_KNOWN_HOSTS`
(optional variable `DEPLOY_PATH`, default `/opt/oxblood`). The host needs a clean checkout of
this repo at that path, Docker Compose, and read access to the GHCR package (public, or
`docker login ghcr.io` on the host). Deploys back up the DB, pull the pinned image, run migrations
via `prestart.py`, health-gate `/readyz` + `/app/`, and roll back to the previous image on failure.

Required values: `POSTGRES_PASSWORD`, `OXBLOOD_TOKEN_SECRET` (random, 32+ characters), `PROXMOX_HOST`,
`PROXMOX_TOKEN_ID`, `PROXMOX_TOKEN_SECRET`, `OXBLOOD_BOOTSTRAP_ADMIN_SUB`, `OXBLOOD_BOOTSTRAP_ADMIN_PASSWORD`,
`ACME_EMAIL` and `PUBLIC_HOSTNAME`. Traefik needs host ports 80 and 443, so it cannot share a host with another
reverse proxy that already uses them; in that case run the everyday stack behind your proxy instead.

## Before a drill

1. `python tools/range_dry_run.py --scenario <name>` prepares the range, validates every VM, then
   tears it down. Add `--keep` to leave it running. It creates real VMs.
2. With a range up, `python tools/isolation_check.py --pve-host <ip>` tests from inside the red VMs
   that the Proxmox web UI and SSH (and any `--block HOST:PORT` you add) are unreachable.
3. `python tools/preflight.py` checks the API, the Proxmox connection and permissions, the template and the scenario.
   Set `OXBLOOD_TOKEN` to an admin or leader (operator) token first (`tools/issue_token.py`); the Proxmox and scenario checks need it.
4. `python tools/watch_drill.py` waits for a run to reach a status, and can cancel it after a delay.

## Always on

- **Health:** `/healthz` (liveness; answers GET and HEAD) and `/readyz` (Postgres reachable; GET). Both are also
  available under `/api/`.
- **Web UI:** the API serves the React build at `/app/`. The build is baked into the image (no bind mount), so a git
  checkout cannot break it. If the build is missing, `/app/` answers 503.
- **One worker.** Login and drill-start rate limits, and the progress of setup jobs (uploads, templates, snapshot
  builds), live in the API's memory. Restarting the API clears them, which is also the way to lift a login lockout.
  Do not run several workers: each would keep its own counters and progress.
- **Metrics:** the API exposes Prometheus-format counters at `/metrics` for any scraper you choose to run. It is open
  on the internal network; if the API port is reachable from outside, set `OXBLOOD_METRICS_TOKEN` and send it as a
  bearer token.
- **Backups:** nightly after `scripts/update.sh --setup`, or `scripts/backup_db.sh` by hand (see
  `deploy/backup/README.md`). Test a restore occasionally.
