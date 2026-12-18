# DMZ Web Challenges — Hospital Pantai Damai

Five Dockerized web applications, all under `*.pantaidamai.lab`:

- **Public** (`10.30.10.40`): two independent unauthenticated-RCE corporate sites.
- **Internal only** (`10.30.40.40`): internal chat, Cacti, and Webmin.
- **One flag**, on the `DMZ01` host only: `/opt/oxblood/flags/red-hospital-portal.txt`.

The stack is prepared in files only. **Nothing has been deployed to the live DMZ.**
The authoritative migration, build/baseline/setup workflow and current status are in
[`docs/dmz-scenario-migration-plan.md`](../../docs/dmz-scenario-migration-plan.md).
The local bootstrap in this directory is for development only. Best practice for
portable OxBlood deployment: publish source/clean images publicly, build a clean
template from pinned images per PVE, create the seeded baseline automatically on
that PVE with `seed-all.sh`, and run drills with `--pull never --no-build`. Do not
publish a seeded baseline in the public repo or public registry.

## Applications

| Access | URL | Software | CVE |
| --- | --- | --- | --- |
| Public | `https://careers.pantaidamai.lab:17321` | WordPress 6.4.3 + WP File Manager 6.0 | CVE-2020-25213 |
| Public | `https://investors.pantaidamai.lab:24683` | Drupal 7.57 | CVE-2018-7600 |
| Internal | `https://chat.pantaidamai.lab:16373` | Rocket.Chat 3.13.1 | CVE-2021-48022 |
| Internal | `https://itadmin.pantaidamai.lab:30251` | Webmin 2.104 | CVE-2024-12828 |
| Internal | `https://nms.pantaidamai.lab:25991` | Cacti 1.2.22 | CVE-2022-46169 |

There is no landing page. Unknown hostnames are not served.

## Prerequisites

- Docker Engine with Compose v2.
- `openssl`, `curl`, `dig`/`dnsutils`, `python3` for helper scripts.
- A host able to bind `10.30.10.40` and `10.30.40.40` (the future `DMZ01`
  VM). For local dry-runs, change `PUBLIC_IP`/`INTERNAL_IP` in `.env` or use a
  lab VM with both addresses on its interfaces.
- **Build-time network access** is needed once to download WordPress File
  Manager 6.0, Drupal 7.57, Webmin 2.104 and Cacti 1.2.22. After building,
  images can be preloaded into the DMZ template for offline drills.

## Quick start (local/VM dry-run)

```bash
cd challenges/dmz-web
cp .env.example .env
./scripts/gen-certs.sh
docker compose config
./scripts/bootstrap.sh
```

`bootstrap.sh` copies `.env` if missing, generates the wildcard certificate,
validates compose, starts the stack and runs the seed helpers that are ready.
Some first-run seed helpers (Rocket.Chat setup, Cacti installer) may require
manual completion during the initial image validation phase.

Trust `certs/ca.crt` on test clients before opening the HTTPS URLs.

## DNS

Two split-horizon dnsmasq containers are part of the stack:

- Public resolver: `${PUBLIC_IP}:53` (`udp` and `tcp`).
- Internal resolver: `${INTERNAL_IP}:53` (`udp` and `tcp`).

Public resolver answers only:

```text
careers.pantaidamai.lab   -> 10.30.10.40
investors.pantaidamai.lab -> 10.30.10.40
```

All internal names return NXDOMAIN from the public resolver. The internal
resolver answers all five names and forwards `pantai.lab` to DC01
(`10.30.40.10`).

For manual testing from the Docker host:

```bash
dig @10.30.10.40 careers.pantaidamai.lab +short
dig @10.30.10.40 chat.pantaidamai.lab +short       # NXDOMAIN
dig @10.30.40.40 chat.pantaidamai.lab +short
curl -sk --resolve careers.pantaidamai.lab:17321:10.30.10.40 \
  https://careers.pantaidamai.lab:17321/
```

## Flag handling

This repository intentionally contains **no flag value**. For local testing,
create a temporary file outside any container bind mount on the Docker host:

```bash
sudo mkdir -p /opt/oxblood/flags
printf 'FLAG{local-test-only}\n' | sudo tee /opt/oxblood/flags/red-hospital-portal.txt
sudo chmod 700 /opt/oxblood/flags
```

The real drill flag is planted by OxBlood on `DMZ01`. No container mount points
at `/opt/oxblood/flags`. Only Webmin has `/var/run/docker.sock`, allowing the
documented authenticated-CMDI → Docker-escape path to read that host file.

## Seed credentials and message

`.env.example` contains lab defaults. The Webmin credential in `.env` is what
`seed-rocketchat.sh` inserts into the seeded IT/admin message. Change all
defaults before any shared use.

## Repository files

- `compose.yaml` — full Docker stack, networks and interface-specific port
  bindings.
- `apps/` — custom Dockerfiles/entrypoints for WordPress, Drupal, Cacti and
  Webmin; Rocket.Chat uses its pinned upstream image.
- `infra/` — split-horizon dnsmasq configs and Nginx TLS vhost configs.
- `scripts/` — certificate generation, bootstrap, seeding and verification.
- `tests/` — shell checks for interface isolation, public/internal smoke tests
  and flag isolation.
- `scenario.seed.example.yaml` — draft values for the future OxBlood v12 seed.
- `writeups/` — per-challenge technical writeups and exploit outlines.

## Security guardrails

- Lab-only. The pinned applications are intentionally vulnerable and
  end-of-life. Never expose this stack outside the isolated range.
- Public apps get no Docker socket, no host mounts and no flag.
- Only Webmin gets the Docker socket, and only on a disposable DMZ VM.
- Do not add Docker TCP API, privileged mode, host PID or a host root bind into
  the Webmin container.
- Teardown should remove the stack and any helper containers created during a
  Docker-escape attempt.
