# DMZ Web Challenge Plan — Hospital Pantai Damai (formerly Bank Harimau)

Ownership update: this five-app stack now belongs to `hospital-pantai-damai`
(web domain `pantaidamai.lab`, flag `red-hospital-portal`). Bank Harimau now uses
the separate `challenges/bank-harimau-web` stack. Template version is
`tpl-debian-dmz-web-2026.12.2` (shared with bank web stack).

Status: **images published to GHCR, local integration validated, shared clean
template `tpl-debian-dmz-web-2026.12.2` built as PVE VM 151, control VM API
rebuilt and scenarios synced; hospital v2/bank v13 baseline rebuild remains
pending PVE memory capacity (19.0 GiB needed vs 15.8 GiB available).** Challenge
source files exist under `challenges/dmz-web/`. Custom images were built/pushed by
the `dmz-web-v2026.12.1` workflow (run 50257592284), all runtime images are
available under private GHCR, and PVE VMID `150` has been converted to the clean
template `tpl-debian-dmz-web-2026.12.1` containing the preloaded images and static
stack with no seed, secrets, CA keys or flag. The full five-app stack seeded and
ran locally; all five CVEs were exercised or verified at their vulnerability
paths. No live DMZ drill, seeded baseline or scenario v12 has been created yet.

This document is the authoritative plan for the DMZ web challenge stack, the
open-source OxBlood deployment model, and the build/template/baseline/setup
workflow.

## 1. Key decisions

1. **Five Docker web applications on one DMZ VM (`DMZ01`)** — not one merged
   Docker container.
2. **Two public unauth-RCE corporate sites** and **three internal-only apps**.
3. **One flag**, located only on the `DMZ01` host at
   `/opt/oxblood/flags/red-dmz-foothold.txt`.
4. All names use **`*.bankharimau.lab`** with split-horizon DNS, custom
   non-sequential ports and a single wildcard TLS certificate generated per
   deployment.
5. The only intentional challenge dependency is:
   `chat.bankharimau.lab` → leaks Webmin admin credential →
   `itadmin.bankharimau.lab` authenticated CMDI → Docker socket escape → host
   flag.
6. **OxBlood must be deployable on any Proxmox VE host.** Treat the project as
   portable source + reproducible clean artifacts, not a prebuilt secret-filled
   VM.
7. **Do not publish a seeded baseline in the public repo or public registry.**
   The seeded baseline contains credentials, chat state, database state and
   possibly CA keys. Create it locally/privately and automatically per
   deployment.
8. **No local image builds on a target PVE.** Custom images are built once in
   CI/build host and pushed to GHCR (or exported as an offline image bundle);
   setup pulls or loads images by pinned digest.
9. **No `docker build` and no manual seed at drill setup.** The clean template
   contains OS + Docker + preloaded images + static stack files. OxBlood creates
   the scenario baseline automatically with `seed-all.sh` using the
   non-interactive seeders, then snapshots it once.
10. **Drills run offline from the prepared baseline/template:**
    `--pull never --no-build`, no internet/registry dependency on `DMZ01`.
11. **Same clean-template/auto-baseline model applies to other range VMs**, but
    each role keeps its own template/baseline; do not bundle all machines into
    the DMZ image or publish seeded baselines.

## 2. Visibility and artifact boundary

| Item | Visibility | Notes |
| --- | --- | --- |
| Source, Dockerfiles, compose, scripts, writeups | Public Git repo | Open source |
| Custom Docker images | GHCR, public or private | No flags, `.env`, private keys or credentials inside |
| Clean DMZ template builder/config | Public repo | Debian + Docker + pinned images + static files |
| Clean DMZ template | Proxmox storage on each deployment | No seeded DB, no CA private key, no flag |
| Scenario baseline | Local/private per PVE deployment | Created automatically from clean template + seed run |
| Seeded baseline upload | Optional private artifact only | Never in public repo/releases/registry |
| Scenario credentials / TLS CA key / flag | Private, generated per deployment/drill | Runtime only |

If the project needs a downloadable prebuilt baseline for a closed deployment,
store it only in private artifact storage (for example
`/mnt/oxblood-artifacts/dmz-web/<version>/` on the PVE/NAS side) and never in
the public repo. Public users should build their own baseline from the public
source, images and seed automation.

## 3. Web applications

### Public (`10.30.10.40`)

| Hostname | Port | Application | CVE | Result |
| --- | ---: | --- | --- | --- |
| `careers.bankharimau.lab` | 17321 | WordPress `6.4.3` + WP File Manager `6.0` | CVE-2020-25213 | Unauthenticated arbitrary PHP upload / RCE |
| `investors.bankharimau.lab` | 24683 | Drupal `7.57` | CVE-2018-7600 | Unauthenticated Drupalgeddon2 RCE |

### Internal only (`10.30.40.40`)

| Hostname | Port | Application | CVE | Result |
| --- | ---: | --- | --- | --- |
| `chat.bankharimau.lab` | 16373 | Rocket.Chat `3.13.1` | CVE-2021-48022 | Unauthenticated room history read |
| `itadmin.bankharimau.lab` | 30251 | Webmin `2.104` | CVE-2024-12828 | Authenticated root RCE + Docker escape |
| `nms.bankharimau.lab` | 25991 | Cacti `1.2.22` | CVE-2022-46169 | Unauthenticated command injection |

No landing page or catch-all portal exists. Bare `bankharimau.lab` and unknown
subdomains are not served. Public sites and Cacti are independent targets with
no flag.

### WordPress image note

`wp-file-manager.6.0.zip` from `downloads.wordpress.org` is a nested archive:
the outer ZIP contains the actual plugin ZIP. The Dockerfile extracts both
layers and installs the plugin at
`/usr/src/wordpress/wp-content/plugins/wp-file-manager/`. Plugin version `6.0` is
vulnerable (`< 6.9`); version `6.8` is no longer available from the WordPress
download endpoint.

## 4. Domains, DNS and TLS

### Wildcard domain

All names use `*.bankharimau.lab` by default. Hostnames, ports and DNS zone are
scenario parameters so another deployment can substitute its own domain/ports.

### Split-horizon DNS

Public resolver (`dns-public`, bound only to `10.30.10.40:53/udp+tcp`):

- `careers.bankharimau.lab` → `10.30.10.40`
- `investors.bankharimau.lab` → `10.30.10.40`
- Every other `*.bankharimau.lab` name → NXDOMAIN
- No upstream recursion.

Internal resolver (`dns-internal`, bound only to `10.30.40.40:53/udp+tcp`):

- Resolves all five application names.
- Public names → `10.30.10.40`.
- Internal names → `10.30.40.40`.
- Forwards `oxblood.lab` queries to DC01 at `10.30.40.10`.

OpenVPN DNS push (pending VPN generator update):

- Red side: DNS `10.30.10.40`, search `bankharimau.lab`.
- Blue side: DNS `10.30.40.40`, search `bankharimau.lab oxblood.lab`.

### TLS

- One wildcard certificate `*.bankharimau.lab` (SAN includes `bankharimau.lab`)
  from a range-local CA.
- Generated per deployment during baseline provisioning by
  `scripts/gen-certs.sh` under `challenges/dmz-web/certs/`.
- CA private key and server private key are never in Git, images or the clean
  template; only `ca.crt` is distributed to clients.
- Nginx terminates TLS on every custom port.

## 5. Docker topology

```text
                     PVE host / DMZ01 VM
 ┌──────────────────────────────────────────────────────────────────┐
 │ public IP 10.30.10.40                  internal IP 10.30.40.40   │
 │                                                                  │
 │  dns-public :53                        dns-internal :53         │
 │      │                                      │                    │
 │  edge-public :17321, :24683            edge-internal :16373,     │
 │      │                                   :30251, :25991          │
 │      ├─ careers-wordpress ─┐                ├─ chat-rocketchat ──┼─ mongo
 │      │                      ├─ db-public    ├─ nms-cacti ─────────┼─ db-internal
 │      └─ investors-drupal ──┘                └─ itadmin-webmin     │
 │                                                  │               │
 │                                                  └─ /var/run/docker.sock
 └──────────────────────────────────────────────────────────────────┘
```

- Two Docker networks: `dmz_public` and `dmz_internal`.
- Public Nginx reaches only the two public CMS containers and their database.
- Internal Nginx reaches only internal containers and their database.
- No app container publishes a host port directly. Only `edge-public`,
  `edge-internal`, `dns-public` and `dns-internal` bind host ports, each to one
  interface IP.
- Only `itadmin-webmin` receives `/var/run/docker.sock` and Docker CLI.
- Webmin has no host filesystem mount, no privileged mode and no host PID.
- No Docker TCP API is enabled.

## 6. Flag model

- One flag: `red-dmz-foothold`, planted on `dmz_gateway` at
  `/opt/oxblood/flags/red-dmz-foothold.txt`.
- The flag is **not included in the clean template or any image**, and not in
  `.env` examples, compose, DNS, databases in the template, chat messages in the
  template, or mounts.
- The flag is planted by the OxBlood runner during baseline creation or drill
  provisioning on the host.
- Public apps and Cacti have no flag.
- Rocket.Chat contains only the seeded Webmin admin credential.
- Webmin path:
  1. Exploit Rocket.Chat CVE-2021-48022 to read the seeded credential from
     `GENERAL`.
  2. Authenticate to Webmin `2.104`.
  3. Exploit CVE-2024-12828 for root in the Webmin container.
  4. Use `/var/run/docker.sock` to start a helper container with host `/`
     mounted and read `/host/opt/oxblood/flags/red-dmz-foothold.txt`.
- Helper containers must be removed on stop/reset.

## 7. Build, template, baseline and setup workflow

### 7.1 Image build/publish (once, CI/build host)

- Build custom images from `challenges/dmz-web/apps/*` and `infra/*`.
- Pull/mirror upstream runtime images.
- Push to GHCR under `ghcr.io/aimansam/oxblood-*` with immutable tags and
  digests, or produce an offline image bundle with checksums.
- Publish only artifacts with no secrets, flags, `.env` or private keys.
- Image builds are never required on a target PVE.

Planned images:

```text
ghcr.io/aimansam/oxblood-careers-wordpress:6.4.3-fm6.0
ghcr.io/aimansam/oxblood-investors-drupal:7.57
ghcr.io/aimansam/oxblood-nms-cacti:1.2.22
ghcr.io/aimansam/oxblood-itadmin-webmin:2.104
ghcr.io/aimansam/oxblood-dmz-edge:<version>
ghcr.io/aimansam/oxblood-dmz-dns:<version>
ghcr.io/aimansam/oxblood-rocketchat:3.13.1      # optional mirror
ghcr.io/aimansam/oxblood-mongo:4.0              # optional mirror
ghcr.io/aimansam/oxblood-mariadb:10.6           # optional mirror
```

### 7.2 Clean DMZ template (per PVE, automated)

1. Start from a clean Debian cloud image.
2. Install Docker Engine, Compose plugin, OpenSSL, curl and dig.
3. Pull pinned images from GHCR by digest (online), or load the offline image
   bundle.
4. Copy static stack files to `/opt/oxblood/dmz-web/`.
5. Use image-only `compose.registry.yaml` (no `build:` blocks).
6. Do **not** run seed-all, generate CA private keys, plant a flag or bake seeded
   database state into the clean template.
7. Verify Docker/image availability and clean state.
8. Convert to `tpl-debian-dmz-web-<version>` (or export a clean qcow2/OVA if a
   PVE import flow needs it).
9. Write `/opt/oxblood/dmz-web/VERSION` and a clean template manifest with image
   digests and commit SHA.

The clean template can be public or shared because it contains no
scenario-specific secrets.

### 7.3 Scenario baseline creation (automatic, local/private)

1. OxBlood clones the clean template for the DMZ baseline.
2. Start the stack with preloaded images:
   ```bash
   docker compose -f compose.registry.yaml up -d --pull never --no-build
   ```
3. Generate per-deployment TLS certificates and lab credentials.
4. Run `seed-all.sh` once, non-interactively:
   - WordPress install, content, WP File Manager activation
   - Drupal installation
   - Rocket.Chat admin, room, seeded Webmin credential message
   - Cacti install, admin password, device and action-2 poller item
   - Webmin admin credential setup
5. Verify apps, DNS split, CVEs/health, no flag in containers and only Webmin has
   the Docker socket.
6. Plant the host flag on `DMZ01` if baseline snapshots should include it, or
   inject at drill restore per scenario policy.
7. Stop containers cleanly and snapshot the baseline.
8. Store baseline metadata in the OxBlood database: template version, image
   digests, scenario version and seed version.

This baseline is **private/local to the deployment**. It is not published in
the public repo or public registry.

### 7.4 Drill/setup runtime

1. Clone/restore the scenario baseline as `DMZ01`.
2. Attach/configure:
   - public VLAN IP `10.30.10.40`
   - internal VLAN IP `10.30.40.40`
3. Boot and start preloaded containers:
   ```bash
   docker compose -f compose.registry.yaml up -d --pull never --no-build
   ```
4. OxBlood runner injects any per-drill host flag/values as required.
5. No build, no manual seed, no app downloads, no registry access.

### 7.5 Optional offline bundle / private baseline

- For air-gapped PVE, CI exports a versioned image bundle; template build loads
  it locally.
- For closed deployments that need prebuilt baseline downloads, store the seeded
  baseline only in private artifact storage, e.g.:
  ```text
  /mnt/oxblood-artifacts/dmz-web/<version>/
    dmz-web-baseline-<version>.qcow2.zst
    manifest.json
    sha256
  ```
- Never upload the seeded baseline to a public GitHub Release or public
  registry.

## 8. Portability across any Proxmox VE host

Parameterize all environment-specific values:

- PVE node, storage, bridges/VLANs, VMIDs and disk sizes
- Public/internal IPs, OpenVPN endpoint and DNS forwarder
- DNS zone/hostnames/ports (defaults `*.bankharimau.lab`)
- Registry prefix/digests vs offline bundle path
- Template/baseline/artifact version names
- CPU/RAM limits and `linux/amd64` architecture

Use the existing Proxmox API/cloud-init tooling and keep setup scripts
idempotent. Avoid hardcoded paths on the control VM or PVE host.

## 9. Other range machines and template/baseline strategy

The same clean-template + automated local baseline model should be applied to
other range machines, but not by bundling everything into one DMZ image and not
by publishing seeded baselines.

### Rules

- **Clean reusable templates** contain OS, runtime packages and static tooling
  only. They contain no scenario credentials, seeded databases, TLS private keys
  or flags.
- **Scenario baselines** are created automatically per scenario/PVE, kept local
  or private, and snapshotted by OxBlood. They are never uploaded to the public
  repo or public registry.
- **Flags and per-deployment secrets** are planted/injected by the OxBlood
  runner during baseline creation or drill provisioning.
- Avoid rebuilding all services into one shared image. Each VM role keeps its
  own template and baseline snapshot.

### Per-machine model

| Machine / role | Template/baseline approach | Public artifact policy |
| --- | --- | --- |
| `DMZ01` web | Dedicated clean `tpl-debian-dmz-web` with Docker + preloaded images; seeded baseline created automatically per scenario | Clean builder/template recipe public; seeded baseline local/private |
| `VPN01` gateway | Shared Debian template + OpenVPN packages; PKI/secrets generated per drill/baseline and rehydrated by runner | Clean template recipe public; PKI private |
| `FS01` file server | Shared Debian template; Samba/AD/share seed data applied during baseline creation | Clean template recipe public; seeded baseline local/private |
| `BAK01` backup server | Shared Debian template; rsync/backup seed state applied during baseline creation | Same |
| `DC01` AD | Existing Windows Server template; domain/users seeded per scenario baseline | Local only; Windows licensing prevents public redistribution |
| `WS01` workstation | Existing Windows 11 template; user/domain state seeded per baseline | Local only |
| OPNsense router | Existing appliance template; VLAN/firewall rules seeded per baseline | Local only |
| Control VM / OxBlood portal | Separate Docker Compose deployment for portal + PostgreSQL; not part of DMZ baseline | Source public; portal image public/private as appropriate |

### Rollout order

1. Complete and validate the DMZ web pipeline first:
   image publish → clean template → automatic baseline → pull-only start.
2. Extend clean-template recipes to the Linux range roles (`VPN01`, `FS01`,
   `BAK01`) where the existing Debian base is sufficient.
3. Keep Windows and appliance templates local/manual/gated because of licensing
   and installation constraints.
4. Rely on OxBlood `auto_baseline` so scenario seed changes mark old baselines
   stale and trigger a per-PVE rebuild.
5. Do not add non-DMZ roles to the Docker/registry pipeline unless they actually
   need containers.

## 10. Secret management and security

- Public repo contains only `.env.example` and placeholder values.
- Per-install credentials, scenario secrets, TLS CA private keys and flags stay
  out of Git and images.
- Generate unique lab credentials and TLS CA per deployment; store private keys
  with `0600` permissions.
- Use scoped Proxmox API tokens, not root passwords, for automation.
- Build hosts use short-lived/read-only GHCR tokens; remove credentials after
  template pull.
- The DMZ web stack is intentionally vulnerable and EOL; isolate it in lab
  VLANs and never expose it to the internet.
- Only `itadmin-webmin` gets the Docker socket; helper containers from escape
  attempts must be cleaned up on stop/reset.

## 11. Repository layout and planned additions

Current files:

```text
challenges/dmz-web/
  README.md
  compose.yaml
  .env.example
  scenario.seed.example.yaml
  apps/
    careers-wordpress/
    investors-drupal/
    chat-rocketchat/
    nms-cacti/
    itadmin-webmin/
  infra/
    dns/
    dns-public/
    dns-internal/
    nginx/
    wordpress/
    seed/
  scripts/
    gen-certs.sh
    bootstrap.sh
    seed-wordpress.sh
    seed-drupal.sh
    seed-rocketchat.sh
    seed-cacti.sh
    verify.sh
  tests/
    internal-only.sh
    smoke-public.sh
    smoke-internal.sh
    flag-isolation.sh
  writeups/
```

Added in the first implementation pass:

```text
.github/workflows/dmz-web-images.yml        # build/publish images to GHCR
.github/workflows/dmz-web-template.yml      # clean template build runner scaffold
challenges/dmz-web/compose.registry.yaml    # image-only, no build:
challenges/dmz-web/scripts/seed-all.sh      # non-interactive baseline seeding
challenges/dmz-web/scripts/build-template.sh
challenges/dmz-web/scripts/create-baseline.sh
challenges/dmz-web/scripts/start-dmz.sh
challenges/dmz-web/scripts/export-offline-bundle.sh
challenges/dmz-web/scripts/load-images.sh
challenges/dmz-web/template/metadata.yaml
challenges/dmz-web/template/cloud-init.yaml
challenges/dmz-web/baseline.manifest.example.json
```

Still pending before live deployment:

- validate clean template boot (build VM contents were validated before conversion)
- deploy updated API/runner code and scenario v12 to the control VM
- create and verify a private/local seeded baseline on `DMZ01`
- validate scenario v12 live (including DMZ-to-internal pivot credential handoff and VPN DNS push)
- update OpenVPN DNS push and scenario docs
- roll out clean-template/auto-baseline recipes to other Linux roles after DMZ validation; keep Windows/appliance builds local

## 12. OxBlood integration (pending)

1. Add template/baseline version references to scenario/conductor flow.
2. Add clean template builder and automatic baseline creation using
   `seed-all.sh`.
3. Disable legacy `oxblood-webapp` and remove old helper containers on reset.
4. Extend scenario seed/schema for interface IPs, hostnames, ports, credentials,
   Rocket.Chat Webmin message and DNS/TLS settings.
5. Extend OpenVPN profile generation for side-specific DNS push.
6. Add validation probes for public/internal DNS and ports, container health,
   Cacti poller seed, Webmin socket isolation and host-only flag.
7. Add scenario version `bank-harimau` v12 with updated attack path,
   vulnerabilities, objectives, play guide and `docs/template-attack-chain.md`.
8. Keep v11 and existing baselines untouched.

## 13. Validation and acceptance

- Build/publish images once; verify GHCR tags/digests and no flag/secrets in
  layers, history or env.
- Build a clean template on a fresh PVE; verify no seeded credentials, CA keys or
  flag exist in it.
- Provision a scenario baseline automatically; verify `seed-all.sh` completes
  without manual interaction.
- Confirm setup/drill:
  - no source build context, no `docker build`, no manual seed, no app downloads
  - containers start from preloaded images
- Verify:
  - public resolver returns only public names; internal names NXDOMAIN;
  - public ports on `10.30.10.40`, internal ports on `10.30.40.40` only;
  - all five vulnerable versions active;
  - Rocket.Chat reveals seeded Webmin credential;
  - only Webmin has Docker socket;
  - Rocket.Chat → Webmin → Docker escape → exact host flag works;
  - flag absent from clean template, images, env, databases in template and
    mounts;
  - baseline snapshot/restore and version rollback work across a clean PVE
    deployment.

## 14. Remaining build-time risks

- Build-time network access is needed once for WordPress plugin `6.0`, Drupal
  `7.57`/Drush, Webmin `2.104` `.deb` and Cacti `1.2.22`; after images/bundle
  build, drills are offline.
- Legacy Drupal 7.57 (PHP 7.0, Drush 8.1.18) and Cacti 1.2.22 (PHP 7.4) use
  Debian archive mirrors for build-time packages; both must stay isolated in
  the lab VLAN.
- Webmin must use the bundled Authentic Theme from `2.104`; disable theme
  auto-updates because the CVE-2024-12828 fix landed in Authentic Theme.
- Rocket.Chat seeding was validated against `3.13.1` with a single-node Mongo
  replica set (`rs0`), `MONGO_OPLOG_URL` and `OVERWRITE_SETTING_Show_Setup_Wizard=completed`.
  Cacti CLI installer validation required PHP `gmp`/`sockets` extensions and a
  pre-imported base schema; with those in place, all 10 templates import in
  about 70 seconds. `seed-cacti.sh` now runs it with a timeout and ensures an
  action=2 poller item exists for CVE-2022-46169. Full stack seeding was then
  validated locally, including WordPress over HTTPS, Drupal, Rocket.Chat
  credential leak, Cacti command injection and Webmin Docker-socket helper
  escape.
- GitHub file-size limits make local/private artifact storage preferable to
  Git/LFS for multi-GB baseline VM images.
