# DMZ Challenge Reassignment Plan — Hospital Pantai Damai & Bank Harimau

Status: **Implemented, deployed, and baselines ready. CI image publish succeeded; clean shared template `tpl-debian-dmz-web-2026.12.2` built as PVE VM 155; bank-harimau v13 and hospital-pantai-damai v2 baselines are ready; `pve_setup.py check` passes (memory warning only: 20.4 GiB available vs 19.0 GiB needed).**
Date: 2026-12-18  
Revision: 2026-12-18 — updated per decisions: **all Bank Harimau web applications are public/external; CMDI hostname is `network.bankharimau.lab`; CMDI runs in Docker with a deliberate Docker-socket escape path; CI image/template builds are included; Bank Harimau uses Hack The Box style `user.txt` + `root.txt` flags; SQLi is a dead-end challenge that reveals no useful information, flags, or credentials.**

This plan moves the existing five-application DMZ web challenge from
`bank-harimau` to `hospital-pantai-damai`, and replaces the Bank Harimau DMZ
challenge with a new stack built from `challenge.zip` using the same overall
DMZ deployment model (Docker on `DMZ01`, split-horizon DNS, wildcard TLS,
custom ports, clean template, pull-only runtime, automated baseline seeding).

Implementation decisions are recorded in section 11; deployment and baseline
steps require a maintenance window and PVE memory capacity.

---

## 1. Goals and scope

### Goals

1. Keep the existing five-app DMZ challenge intact in behaviour while moving it
   to `hospital-pantai-damai`.
2. Make the hospital DMZ stack hospital-branded and hospital-addressed, without
   changing the existing hospital Windows/AD/file-server/backup chain.
3. Build a new Bank Harimau DMZ challenge stack from the four applications in
   `challenge.zip`:
   - `challenge-sqli`
   - `challenge-traversal`
   - `challenge-xss`
   - `challenge-cmdi`
4. Expose **all four Bank Harimau web applications** on the external/public
   network (`10.30.10.40`), as requested, while keeping the hospital DMZ stack
   split between public and internal apps.
5. Preserve the existing clean-template, private baseline, pull-only deployment
   model:
   - no runtime `docker build`
   - no registry access at drill time
   - no flags, private keys, `.env`, or seeded database state in the clean
     template or public images.
6. Keep existing live drills and VM `121` undisturbed until an approved
   maintenance window.
7. Use a **Hack The Box style `user.txt` + `root.txt` flag model** for the
   Bank Harimau web stack:
   - `user.txt` is the user-level flag recovered from the web application
     foothold/exploit;
   - `root.txt` is the root-level flag on the `DMZ01` host, readable only after
     the CMDI Docker-socket escape.
8. Update tests and documentation so the repository reflects the new scenario
   ownership.

### Non-goals

- No changes to the Windows 11, Windows Server 2022, or OPNsense templates.
- No changes to the existing AD domain, workstation pivot, file-server, or
  backup-server gameplay except where the DMZ seed payload changes.
- No live deployment or baseline rebuild during implementation of the plan
  without resolving the PVE memory capacity issue.
- No public publication of seeded baselines.

---

## 2. Current state summary

### Existing DMZ stack (`challenges/dmz-web`)

The current stack runs five applications on one `DMZ01` VM:

| Exposure | Application | Vulnerability | Flag |
| --- | --- | --- | --- |
| Public | WordPress 6.4.3 + WP File Manager 6.0 | CVE-2020-25213 | None |
| Public | Drupal 7.57 | CVE-2018-7600 | None |
| Internal | Rocket.Chat 3.13.1 | CVE-2021-48022 | None; leaks credentials |
| Internal | Webmin 2.104 | CVE-2024-12828 + Docker socket escape | Host flag |
| Internal | Cacti 1.2.22 | CVE-2022-46169 | None |

Current hardcoded assumptions that block moving it directly to hospital:

- Numbered domain and certificate: `*.bankharimau.lab`, cert files named
  `bankharimau.crt` / `bankharimau.key`.
- Hardcoded DNS zones, resolver answers, upstream zone `oxblood.lab`, and
  Nginx `server_name` values.
- Hardcoded app hostnames, ports, admin emails, and URLs inside seed scripts,
  compose `ROOT_URL`, and verification scripts.
- Hardcoded DMZ pivot values: `svc_app / AppSvc@2024! (dc01.oxblood.lab)`.
- Hardcoded flag ID `red-dmz-foothold` in the Webmin escape writeup/helper.
- Clean template `tpl-debian-dmz-web-2026.12.1` contains static stack files
  configured for Bank Harimau only.

### Existing scenarios

`hospital-pantai-damai` currently uses the legacy single-file Flask DMZ app on
`tpl-debian-base`. `bank-harimau` v12 uses `tpl-debian-dmz-web-2026.12.1` with a
6 GB DMZ VM.

### `challenge.zip`

The archive contains four independent applications, no shared compose file, and
hardcoded default flags:

```text
divide{Tp5qRw8xYm3nVb7kJf2hLs9gUc4eDa6z}
```

| Directory | App persona | Stack | Vulnerability path | Flag location / behaviour |
| --- | --- | --- | --- | --- |
| `challenge-sqli` | Meridian Technologies employee portal | PHP 8.2 + Apache + MariaDB | SQL injection in `login.php` | No flag and no useful information; integration removes the `TOP SECRET` flag row and seeds only non-useful employee/memo data |
| `challenge-traversal` | Horizon Vault document portal | Flask 3 + Gunicorn | `/download?file=` strips `../` once; `....//` bypass | `/flag.txt` written by entrypoint |
| `challenge-xss` | Pinnacle Press blog | Node 20 + EJS + Puppeteer/Chromium | Stored XSS in comments plus admin bot report flow | Admin panel renders `FLAG` env after cookie auth |
| `challenge-cmdi` | Atlas Networks network tools | Go 1.22 + Alpine (Dockerized) | `/api/lookup` runs `sh -c "nslookup <domain>"`; `;|&` blocked, `$()` allowed | Current archive writes container-local `/flag.txt`; integration will seed `/home/user/user.txt` as `user.txt` and host-only `/root/root.txt` as `root.txt` via Docker-socket escape |

Integration issues already identified in these apps:

- Default flags are embedded in source/entrypoints and must be removed.
- SQLi app hardcodes local MariaDB and root/empty credentials; should use a
  separate database container and environment configuration.
- SQLi is intentionally a dead-end challenge: its database seed must contain no
  flag (`user.txt`/`root.txt`), no pivot credential, no domain/host secrets, and
  no hints useful to other challenges; remove the `TOP SECRET`/`__FLAG__` row
  and any credential-like memo rows.
- XSS admin bot sets cookie domain `localhost`; verify/fix the cookie host when
  the app is behind the reverse proxy or when `APP_URL` is not localhost.
- Traversal and CMDI entrypoints currently write a flag file inside their
  containers; the integration must inject scenario flags at seed time and never
  bake them into images or the clean template. For CMDI, the flag will instead
  be hosted only on `DMZ01` and recovered through the Docker-socket escape.
- CMDI blocklist is bypassable with command substitution in the DNS lookup
  endpoint; this must be validated through the edge proxy.
- CMDI must run as a Docker container with Docker CLI installed and
  `/var/run/docker.sock` mounted deliberately, so post-exploitation command
  execution can escape via a helper container and read the host flag.
- The archive has no compose, DNS, TLS, reverse proxy, seed, or verification
  scripts; these must be added for the OxBlood model.

---

## 3. Target topology

### 3.1 Hospital Pantai Damai — existing DMZ stack moved

`DMZ01` uses the shared clean Docker DMZ template. Applications and
vulnerabilities remain the same; branding and addressing become hospital
specific.

Proposed naming:

- AD domain: `pantai.lab` (unchanged)
- Web/DNS application domain: `pantaidamai.lab` (recommended to avoid DNS zone
  collision with AD)
- Internal DNS forwarder: `pantai.lab` → `10.30.40.10`

| Exposure | Hostname | Port | Application |
| --- | --- | ---: | --- |
| Public `10.30.10.40` | `careers.pantaidamai.lab` | 17321 | WordPress + WP File Manager |
| Public `10.30.10.40` | `investors.pantaidamai.lab` | 24683 | Drupal |
| Internal `10.30.40.40` | `chat.pantaidamai.lab` | 16373 | Rocket.Chat |
| Internal `10.30.40.40` | `itadmin.pantaidamai.lab` | 30251 | Webmin |
| Internal `10.30.40.40` | `nms.pantaidamai.lab` | 25991 | Cacti |

Chain:

1. Public corporate web targets are available independently (no flag).
2. Internal Rocket.Chat leaks Webmin credentials.
3. Rocket.Chat also carries the hospital domain pivot credential:
   `svc_portal / PortalSvc@2026! (dc01.pantai.lab)`.
4. Authenticated Webmin CMDI → Docker socket escape → read the hospital host
   flag `/opt/oxblood/flags/red-hospital-portal.txt`.
5. Use `svc_portal` for the existing hospital WS01 → DC01 WinRM chain.

Hospital host flag stays:

- ID: `red-hospital-portal`
- Value: existing `FLAG{hospital_dmz_foothold}`
- Only on `DMZ01` host under `/opt/oxblood/flags/`.

The Webmin escape helper and writeup must discover flag files under
`/opt/oxblood/flags/` rather than hardcoding `red-dmz-foothold.txt`.

VPN DNS/search:

- Red: DNS `10.30.10.40`, search `pantaidamai.lab`
- Blue: DNS `10.30.40.40`, search `pantaidamai.lab pantai.lab`
- Internal resolver answers all five app names and forwards `pantai.lab` to
  `10.30.40.10`.

### 3.2 Bank Harimau — new `challenge.zip` stack (all public)

Create a separate challenge stack directory:

```text
challenges/bank-harimau-web/
```

**Decision:** all four Bank Harimau web applications are exposed on the public
network at `10.30.10.40`.

| Exposure | Hostname | Port | App | Challenge |
| --- | --- | ---: | --- | --- |
| Public `10.30.10.40` | `network.bankharimau.lab` | 31443 | Atlas Networks | CMDI |
| Public `10.30.10.40` | `portal.bankharimau.lab` | 31444 | Meridian Technologies | SQLi |
| Public `10.30.10.40` | `files.bankharimau.lab` | 31445 | Horizon Vault | traversal |
| Public `10.30.10.40` | `news.bankharimau.lab` | 31446 | Pinnacle Press | XSS |

Network layout:

- A single Docker network for the Bank Harimau web stack, e.g. `dmz_public`.
- One public edge container binds all four ports on `10.30.10.40`:
  - `10.30.10.40:31443` → CMDI
  - `10.30.10.40:31444` → SQLi
  - `10.30.10.40:31445` → traversal
  - `10.30.10.40:31446` → XSS
- No internal edge container and no `10.30.40.40` web bindings for Bank
  Harimau.
- Databases and app containers do not publish host ports.
- No CMDI dual-homing is required; red can reach all four challenges directly
  from the public VLAN.
- CMDI is still a Docker container on the Bank Harimau Docker network; its
  deliberate post-exploitation escape path is the mounted host Docker socket:
  - only the `cmdi` container receives `/var/run/docker.sock`;
  - the CMDI image includes Docker CLI;
  - no host root mount, privileged mode, or host PID namespace is added to the
    CMDI container itself.
- The DMZ01 VM stays dual-homed at the VM network level because the existing
  bank pivot to WS01/DC01 remains in the scenario, but the Bank Harimau web
  stack itself only publishes on `10.30.10.40`.

DNS and TLS:

- Public resolver `10.30.10.40`: resolves all four Bank Harimau app names to
  `10.30.10.40`; unknown names return NXDOMAIN.
- Internal resolver `10.30.40.40`: resolves all four app names to
  `10.30.10.40` and forwards `oxblood.lab` to DC01 `10.30.40.10`.
- Wildcard TLS certificate `*.bankharimau.lab`.
- Red VPN: DNS `10.30.10.40`, search `bankharimau.lab`.
- Blue VPN: DNS `10.30.40.40`, search `bankharimau.lab oxblood.lab`.

Bank chain after replacement:

1. Red reaches all four web challenges directly on the public VLAN:
   - `network.bankharimau.lab:31443` — CMDI
   - `portal.bankharimau.lab:31444` — SQLi
   - `files.bankharimau.lab:31445` — traversal
   - `news.bankharimau.lab:31446` — XSS
2. HTB-style flag results:
   - `user.txt`: user-level flag; seeded in the user-accessible locations of the
     intended web challenges:
     - CMDI: `/home/user/user.txt` inside the CMDI container after `/api/lookup`
       command injection
     - traversal: `/home/user/user.txt` inside the traversal container
     - XSS: `user.txt` content rendered on `/admin`
   - `root.txt`: host-only `/root/root.txt` on `DMZ01` (mode `600`, root-owned),
     readable only via the CMDI Docker-socket escape.
   - SQLi: dead-end challenge; no `user.txt`, no `root.txt`, no flag, no pivot
     credential, and no useful information.
3. A seeded document in the traversal app (e.g. a maintenance/handover note in
   `documents/`) exposes the existing bank pivot credential
   `svc_app / AppSvc@2024! (dc01.oxblood.lab)`.
4. Red uses the pivot credential for the existing WS01 → DC01 → FS01 → BAK01
   chain, which remains unchanged.

Recommended placement for the bank pivot credential: a seeded traversal document
readable through the traversal challenge. The SQLi database must remain useless
for chain progression and must not expose this credential.

CMDI Docker-escape path:

1. Exploit `/api/lookup` command injection on `network.bankharimau.lab:31443`.
2. Confirm code execution inside the `cmdi` container and read user-level
   `/home/user/user.txt`.
3. Use the mounted `/var/run/docker.sock` and Docker CLI to start a short-lived
   helper container with host `/` mounted.
4. Read the root-level flag at `/host/root/root.txt` (host path `/root/root.txt`).
5. Helper containers must be removed on stop/reset; only CMDI has the socket.

---

## 4. Flag and credential model

### Hospital

- Keep existing hospital flags and values.
- DMZ flag `red-hospital-portal` remains host-only on `DMZ01`; it is the
  root-tier flag recovered through the Webmin Docker-socket escape.
- Public apps, Rocket.Chat, and Cacti contain no flags.
- Rocket.Chat contains Webmin admin credentials and the hospital domain pivot
  credential only.
- Webmin container gets only `/var/run/docker.sock` and Docker CLI; no host root
  mount, no privileged mode, no host PID.
- Optional: add a separate hospital user-tier flag later if full user/root
  symmetry is wanted; current plan keeps the existing hospital flag model.

### Bank — Hack The Box style `user.txt` + `root.txt`

The Bank Harimau web stack uses exactly two HTB-style web flags:

| Tier | Flag ID | File / result | Seeded location |
| --- | --- | --- | --- |
| User | `red-user` | `user.txt` | User-accessible locations in intended challenges: CMDI `/home/user/user.txt`, traversal `/home/user/user.txt`, XSS admin panel; same user flag value |
| Root | `red-root` | `root.txt` | Host-only `/root/root.txt` on `DMZ01`, mode `600`, root-owned; only via CMDI Docker-socket escape |

SQLi is explicitly excluded from the flag and credential paths: the SQLi
challenge must not return any `user.txt`/`root.txt` content, pivot credential,
domain information, or other useful chain information.

Rules:

- All default `divide{...}` values must be removed from `challenge.zip` source
  and images.
- Clean template and images must contain no `FLAG{...}`, `user.txt`, or
  `root.txt` values.
- `user.txt` is seeded into app containers/DB only at baseline/seed time; the
  value is the same across the intended user-level paths (CMDI, traversal, XSS)
  so any of those intended web footholds yields `user.txt`.
- SQLi seeds must be scrubbed: no flag values, no `user.txt`/`root.txt` values,
  no `svc_app`/`AppSvc@2024!` or `dc01.oxblood.lab` data, no credentials or
  chain-useful hints.
- `root.txt` is seeded only on the `DMZ01` host at `/root/root.txt` with
  root-only permissions. No container gets a host flag mount; CMDI reaches it
  only via Docker socket escape using a short-lived helper container.
- Seeded baseline snapshots remain private/local.
- Existing Bank Harimau non-DMZ flags remain unchanged:
  - `red-workstation-lateral`
  - `red-file-access`
  - `red-backup-access`
  - Existing blue flags
- If separate `user.txt` + `root.txt` pairs are wanted per individual app
  (SQLi/traversal/XSS each with their own root escalation), those apps need
  additional privilege-escalation/escape stages not present in `challenge.zip`;
  this plan uses one HTB-style pair for the Bank Harimau DMZ compromise. See
  open decisions.

CMDI Docker-escape guardrails:

- CMDI is the only Bank Harimau container with `/var/run/docker.sock`.
- No other Bank Harimau app (SQLi, traversal, XSS or their databases) gets the
  Docker socket.
- CMDI has no host root bind, privileged mode or host PID namespace in its own
  container definition; escape is only through the Docker socket.
- Helper containers must be removed on stop/reset.

---

## 5. Work breakdown

### Phase 0 — Approve plan and decisions

- Review section 11 decisions.
- Confirm PVE memory approach before any baseline work.
- Confirm maintenance window for control-VM deployment and live-drill safety.

### Phase 1 — Parameterize the shared DMZ stack for Hospital

Repository areas:

- `challenges/dmz-web/`
- `apps/api/app/runners/dmz_web.py`
- `apps/api/app/runners/runner_assets.py`
- `scenarios/hospital-pantai-damai.scenario.yaml`
- `tests/test_hospital_scenario.py`
- `tests/test_dmz_web_runner.py`

Work:

1. Replace hardcoded Bank Harimau values with scenario/profile values:
   - web domain, AD forward zone, DNS answers
   - hostnames and ports
   - certificate filenames/CN/SAN
   - Nginx server names and certificate paths
   - `.env` admin emails, DB names, chat room, Webmin credentials
   - seed script URLs/hostnames
   - pivot host/user/password
   - flag ID(s) and host paths
2. Prefer a profile-based layout so the clean template can contain static files
   for both scenarios without embedding secrets. Example:
   ```text
   profile/common
   profile/hospital
   ```
   The runner selects the profile and renders/writes `.env` and any remaining
   per-scenario values at seed time.
3. Update `dmz_web.py`:
   - accept profile/scenario configuration from `scenario_spec`
   - render `.env` and pivot script with scenario values
   - keep `seed-all.sh`, graceful stop, and timeout handling
   - ensure Webmin flag escape is dynamic
4. Update hospital scenario:
   - bump `metadata.version` to `2`
   - DMZ template → new shared clean DMZ template version
   - add `entry.red.dns` / `search` and `entry.blue.dns` / `search`
   - add explicit hospital `seed.dmz` values:
     - `webmin_user`, `webmin_password`, `chat_room`
     - `db_host: dc01.pantai.lab`
     - `db_user: svc_portal`
     - `db_pass: PortalSvc@2026!`
   - update summary, play guide, vulnerabilities, objectives, validation
5. Update tests:
   - hospital now uses the Docker DMZ stack, not legacy Flask `_DMZ_WEBAPP`
   - verify hospital `.env`, DNS/search, pivot values, flag path
   - verify hospital and bank stacks remain distinct in credentials/flags/domain
   - update diagram and template expectation tests.

### Phase 2 — Build Bank Harimau web challenge stack

Repository areas:

- `challenges/bank-harimau-web/` (new)
- `apps/api/app/runners/bank_web.py` or generalized web-stack runner module
- `apps/api/app/runners/runner_assets.py`
- `scenarios/bank-harimau.scenario.yaml`
- `templates/manifest.yaml`
- `tests/`

Work:

1. Import the four apps from `challenge.zip` into the new stack.
2. Remove default flags from source; replace with environment/seed injection.
3. Standardize images and compose:
   - SQLi: split MariaDB into a `db` container; PHP app uses env DB settings;
     initialize `meridian` with non-useful synthetic employee/memo data only;
     remove the `TOP SECRET`/`__FLAG__` row and all flag/pivot/credential memo
     content so SQLi reveals no useful information.
   - Traversal: Flask/Gunicorn app in container; write `/home/user/user.txt`
     from injected `red-user` value; verify `....//` bypass returns `user.txt`
     content.
   - XSS: Node/EJS/Puppeteer app; require `user.txt` flag value; fix admin bot
     cookie/domain handling for the proxied URL; verify stored XSS report flow
     shows `user.txt` content on `/admin`.
   - CMDI: Go/Alpine Docker image with Docker CLI; expose on public edge at
     `network.bankharimau.lab:31443`; verify `$()` lookup injection; remove
     default container-local flag; seed `/home/user/user.txt` inside the
     container as the HTB user flag; mount `/var/run/docker.sock` only on this
     container and seed host-only `/root/root.txt` (`red-root`) on DMZ01;
     verify helper-container Docker escape reads `/host/root/root.txt`.
   - Expose SQLi, traversal, XSS, and CMDI all through the public edge on
     `10.30.10.40`; no internal-only Bank Harimau app.
4. Add:
   - `compose.yaml` and pull-only `compose.registry.yaml`
   - one public edge Nginx config for all four Bank Harimau apps
   - public/internal DNS configs for `bankharimau.lab` and `oxblood.lab`
     (all four names resolve to `10.30.10.40` from both resolvers)
   - `gen-certs.sh` for `*.bankharimau.lab`
   - non-interactive `seed-all.sh` and `verify.sh`
   - writeups for all four challenges
   - tests for public exposure, DNS, isolation, and exploit paths.
5. Add runner seed module that:
   - generates `.env` with app credentials and challenge flag values
   - starts compose with `--pull never --no-build`
   - seeds DB and app state
   - seeds HTB `user.txt` (`red-user`) into CMDI/traversal/XSS user-accessible
     locations with the same value; SQLi gets no flag or useful data
   - seeds HTB `root.txt` (`red-root`) only on the DMZ01 host at `/root/root.txt`
     with mode `600`, root-owned; not inside any container or public image
   - verification and graceful compose stop
   - preserves the `svc_app` pivot credential note and cleans helper containers.
6. Update `bank-harimau` scenario:
   - bump `metadata.version` to `13`
   - set DMZ template to new shared clean template
   - add explicit `seed` block for bank web settings/credentials/flags
   - add `entry.red` / `entry.blue` DNS/search
   - replace old DMZ attack path/vulnerabilities/play guide/objectives with the
     four-app challenge narrative
   - update flags list and validation probes
   - keep WS/DC/FS/BAK assets and existing flags/chain unchanged.

### Phase 3 — Images, clean template, and CI

**CI build is explicitly included in this plan.** The build/publish pipeline is
part of the implementation, not a manual local-only step.

1. Extend CI image publishing:
   - extend `.github/workflows/dmz-web-images.yml` or add
     `.github/workflows/bank-harimau-web-images.yml`;
   - add matrix jobs for new bank images:
     - SQLi app
     - Traversal app
     - XSS app
     - CMDI app
     - edge/DNS image updates if needed
     - optional MariaDB mirror or reuse existing mirrored MariaDB;
   - publish immutable tags/digests to GHCR, for example:
     ```text
     ghcr.io/aimansam/oxblood-bank-sqli:1.0.0
     ghcr.io/aimansam/oxblood-bank-traversal:1.0.0
     ghcr.io/aimansam/oxblood-bank-xss:1.0.0
     ghcr.io/aimansam/oxblood-bank-cmdi:1.0.0
     ```
   - trigger on relevant tag/workflow dispatch; record image digests in the
     workflow summary;
   - never build flags, secrets, `.env`, or seeded state into images.
2. Extend CI verification:
   - update `.github/workflows/ci.yml` to run the new bank/hospital runner tests
     and challenge stack tests;
   - add a build-only verification job (no push) for the new bank app images;
   - validate scenario YAML, template manifest references, and clean-template
     checks in CI.
3. Extend clean-template CI build:
   - update `.github/workflows/dmz-web-template.yml` (and/or add a bank stack
     template workflow) to build the shared clean template contents on the
     self-hosted template runner label;
   - run `challenges/dmz-web/scripts/build-template.sh` and the new
     `challenges/bank-harimau-web/scripts/build-template.sh` (or one shared
     template builder) to copy static files and pull preloaded images;
   - template output layout:
     ```text
     /opt/oxblood/dmz-web/
     /opt/oxblood/bank-web/
     ```
   - proposed name/version: `tpl-debian-dmz-web-2026.12.2`;
   - verify no `.env`, CA/private keys, seeded DB state, flags, or helper
     containers before conversion.
4. Update:
   - `templates/manifest.yaml`
   - `challenges/dmz-web/template/` metadata
   - new bank stack template metadata
   - `.github/workflows/dmz-web-images.yml` and/or new bank images workflow
   - `.github/workflows/dmz-web-template.yml`
   - `.github/workflows/ci.yml` if new checks/jobs are added
   - `apps/api/app/services/pve_setup.py` template expectations
   - tests that reference `tpl-debian-dmz-web-2026.12.1`.

### Phase 4 — Control VM deployment and baselines

1. Only after approval and memory resolution:
   - commit/push changes
   - update control VM `/opt/oxblood` with updated runner/scenarios/templates
   - rebuild `oxblood-api`
   - sync scenarios; confirm hospital v2 and bank v13
2. Retire stale baselines (bank current v11/v12, hospital if applicable).
3. Rebuild private/local baselines for:
   - `hospital-pantai-damai` v2
   - `bank-harimau` v13
4. Validate:
   - pull-only boot and `restore_commands`
   - DNS split-horizon and VPN DNS/search
   - flag isolation and intended exploit accessibility
   - hospital Webmin Docker escape reads `red-hospital-portal`
   - all four bank web apps reachable from the public VLAN
   - bank SQLi/traversal/XSS/CMDI exploit chains
   - bank WS/DC/FS/BAK chain still works
   - helper containers removed and no stray state.
5. Preserve live drill assets and VM `121`; do not start baseline operations
   until capacity is available.

### Phase 5 — Documentation and cleanup

Update:

- `docs/dmz-web-challenges-plan.md` (rename/split to hospital DMZ plan and bank
  challenge plan as appropriate)
- `docs/template-attack-chain.md`
- `docs/pve-setup-plan.md` status/notes
- `README.md`
- challenge READMEs and writeups
- diagrams/tests if scenario descriptions change.

---

## 6. PVE capacity and baseline constraints

Current PVE capacity check previously reported:

- Bank Harimau needs ~19.0 GiB RAM with the 6 GB DMZ VM.
- Only ~15.1 GiB available after host reserve while VM `121` is running.
- Hospital will also need ~19.0 GiB once its DMZ VM is increased to the Docker
  DMZ stack.

Required before rebuilding either baseline:

- Free or add at least ~4 GiB RAM, or
- Temporarily stop VM `121` if approved, or
- Reduce allocated RAM across range VMs after measuring actual stack usage.

Storage caution: available clone storage was around 45.8 GiB; prefer one shared
clean template rather than separate 40 GiB templates for each scenario. Monitor
thin-pool usage before creating baselines.

No baseline rebuild should attempt to overcommit the PVE host or disrupt the
live drill/VM `121`.

---

## 7. Files expected to change

### New

```text
challenges/bank-harimau-web/
  README.md
  compose.yaml
  compose.registry.yaml
  .env.example
  apps/
    sqli/
    traversal/
    xss/
    cmdi/
  infra/
    nginx/
    dns/
    seed/
  scripts/
    gen-certs.sh
    seed-all.sh
    verify.sh
    build-template.sh
    create-baseline.sh
    start-dmz.sh
  template/
    metadata.yaml
  tests/
  writeups/
docs/dmz-scenario-migration-plan.md
apps/api/app/runners/bank_web.py   # or shared web-stack module
tests/test_bank_web_runner.py
```

### Modified

```text
challenges/dmz-web/
scenarios/hospital-pantai-damai.scenario.yaml
scenarios/bank-harimau.scenario.yaml
apps/api/app/runners/dmz_web.py
apps/api/app/runners/runner_assets.py
templates/manifest.yaml
.github/workflows/dmz-web-images.yml
.github/workflows/bank-harimau-web-images.yml  # if split into dedicated workflow
.github/workflows/dmz-web-template.yml
.github/workflows/ci.yml                      # new tests/build verification
tests/test_hospital_scenario.py
tests/test_dmz_web_runner.py
tests/test_diagram_data.py
tests/test_pve_setup.py
docs/dmz-web-challenges-plan.md
docs/template-attack-chain.md
docs/pve-setup-plan.md
README.md
```

---

## 8. Test and validation plan

### Unit / repository tests

- Schema validation for both scenarios.
- Hospital scenario:
  - uses Docker DMZ template
  - hospital domain/hostnames/TLS/DNS seeded
  - pivot credential `svc_portal / PortalSvc@2026!`
  - flag path `red-hospital-portal`
  - no Bank Harimau credentials in hospital seed.
- Bank scenario:
  - uses Bank web stack template
  - all four bank app names resolve publicly to `10.30.10.40`, including
    `network.bankharimau.lab` for CMDI
  - all four public ports are bound on `10.30.10.40` only
  - HTB-style `red-user` / `user.txt` injected at seed, not in source images
  - HTB-style `red-root` / `root.txt` seeded only on DMZ01 host, not in
    containers/images
  - `svc_app` pivot note seeded in traversal document, not SQLi
  - SQLi returns no flag, no `user.txt`/`root.txt`, no pivot credential, and
    no useful chain information
  - CMDI container has `/var/run/docker.sock` and Docker CLI; no other bank
    app container has the Docker socket
- OpenVPN CCD DNS/search push for both scenarios.
- Runner seed generation, timeout, restore commands, and clean stop.
- Diagram/template alignment tests.
- Static checks that no default `divide{...}` flag remains in images/source
  runtime paths and no flags are in `.env.example` or clean template metadata.

### Local stack validation

- Hospital DMZ stack:
  - all five apps boot from preloaded images
  - DNS split public/internal works
  - Rocket.Chat leak works
  - Webmin authenticated CMDI + Docker escape reads dynamic flag file
  - WordPress/Drupal/Cacti smoke tests still pass.
- Bank stack:
  - SQLi UNION extraction returns only non-useful employee/memo data; no flag,
    no `user.txt`/`root.txt`, no `svc_app`/`AppSvc@2024!`/`dc01.oxblood.lab`,
    and no chain-useful information
  - traversal `....//....//home/user/user.txt` returns `user.txt` content and a
    traversal document exposes the `svc_app` pivot credential
  - stored XSS + admin bot shows `user.txt` content from `/admin`
  - CMDI `/api/lookup` command substitution executes inside the CMDI container
    and reads `/home/user/user.txt`
  - CMDI Docker-socket escape with a short-lived helper container reads host-only
    `/root/root.txt` (`red-root`)
  - public DNS resolves all four app names to `10.30.10.40`; unknown names
    return NXDOMAIN
  - all four HTTPS endpoints respond on `10.30.10.40` custom ports
    (`network.bankharimau.lab:31443` for CMDI)
  - flag isolation: `user.txt` only inside intended app/user-accessible
    locations; `root.txt` only on the DMZ01 host at `/root/root.txt`; no root
    flag in containers/clean template
  - container isolation: only CMDI has `/var/run/docker.sock`; no other app has
    a host flag mount or Docker socket; escape helper containers are cleaned up.
- CI build validation:
  - new/changed bank image workflow builds and pushes all four images;
  - `dmz-web-images.yml` and template workflow complete successfully;
  - clean template workflow produces `tpl-debian-dmz-web-2026.12.2` contents with
    no secrets, flags, private keys, or seeded state.

### PVE/baseline validation

- Clean template has no secrets/flags/seed/private keys.
- Baselines created only after memory/storage check passes.
- Baseline restore starts containers without build/pull.
- Reboot/stop helper validation and container cleanup.
- No live VM `121` or active drill disruption.

---

## 9. Rollout order

1. Approve plan and open decisions.
2. Resolve PVE memory/capacity approach and maintenance window.
3. Refactor `challenges/dmz-web` for hospital parameterization.
4. Add bank web stack from `challenge.zip`.
5. Add runner/scenario/template/test changes.
6. Run CI build/publish workflows for GHCR images (including new bank app
   images and build-only verification jobs).
7. Run the clean-template CI workflow and build `tpl-debian-dmz-web-2026.12.2`;
   verify clean contents.
8. Commit/push and deploy updates to control VM `130` in maintenance window.
9. Sync scenarios: hospital v2 and bank v13.
10. Retire stale baselines and build new private baselines.
11. Run end-to-end validation and update docs.
12. Start new drills only after validation passes.

---

## 10. Acceptance criteria

- [ ] Hospital scenario uses the five-app DMZ stack and all hospital credentials,
      DNS, TLS, flags, and pivot values are hospital-specific.
- [ ] Hospital Webmin chain recovers `red-hospital-portal` from host-only flags.
- [ ] Bank scenario no longer references `challenges/dmz-web` or the old DMZ
      Flask app.
- [ ] Bank scenario runs all four `challenge.zip` apps publicly on `10.30.10.40`,
      with CMDI at `network.bankharimau.lab:31443`.
- [ ] Bank Harimau uses Hack The Box style flags: `user.txt` (`red-user`) and
      `root.txt` (`red-root`).
- [ ] SQLi reveals no useful information: no flags, no pivot/domain credentials,
      no chain hints, and no `user.txt`/`root.txt` content.
- [ ] CMDI runs in Docker with Docker CLI and `/var/run/docker.sock`; Docker
      escape reads host-only `/root/root.txt`; only CMDI has the socket.
- [ ] Default `divide{...}` flags are removed from source/images and replaced
      with seeded scenario flags.
- [ ] CI image build/publish and clean-template workflows succeed, including new
      bank image jobs.
- [ ] Both stacks start pull-only from clean template/baseline.
- [ ] No flags, `.env`, CA private keys, or seeded database state exist in the
      clean template or public images.
- [ ] All targeted tests pass.
- [ ] Baselines are rebuilt and validated for both scenarios.
- [ ] Active live drill assets and VM `121` remain untouched until approved
      maintenance.

---

## 11. Open decisions requiring confirmation

1. **Hospital web domain**
   - Recommended: `pantaidamai.lab` (AD stays `pantai.lab`).
   - Alternatives: another app zone or explicit DNS records for `pantai.lab`
     without breaking AD delegation.

2. **Bank public/internal placement — DECIDED**
   - All four Bank Harimau web apps are public on `10.30.10.40`:
     CMDI, SQLi, traversal, and XSS.
   - CMDI subdomain is `network.bankharimau.lab`.
   - CMDI is a Docker container with Docker CLI and `/var/run/docker.sock`
     mounted for a deliberate Docker-socket escape.
   - No internal-only Bank Harimau web app or CMDI dual-homing.

3. **Bank flag model — Hack The Box style `user.txt` + `root.txt`**
   - Recommended: exactly two HTB-style web flags:
     - `red-user` = `user.txt`, same value accessible from the intended user-level
       web exploit paths (CMDI, traversal, XSS); SQLi provides no flag
     - `red-root` = `root.txt`, host-only `/root/root.txt` on DMZ01, readable
       only through CMDI Docker-socket escape
   - Existing WS/FS/BAK and blue flags remain unchanged.
   - **SQLi is a dead end** and must not reveal any flag, pivot credential, or
     useful information.
   - Alternative: separate `user.txt` + `root.txt` pairs per individual app
     (SQLi/traversal/XSS too) — requires designing and seeding additional
     privilege-escalation paths not present in `challenge.zip`; confirm if
     required.

4. **Bank pivot credential location**
   - Recommended: seeded document in the public traversal app (e.g.
     `documents/it-handover.txt` or `documents/onboarding-guide.txt`) containing
     `svc_app / AppSvc@2024! (dc01.oxblood.lab)`.
   - SQLi is excluded: its database must not reveal any useful information,
     credentials, or chain hints.
   - Alternative: CMDI config or XSS admin content; confirm preferred location.

5. **PVE memory capacity approach**
   - Free/add ~4 GiB RAM, temporarily stop VM `121` during baseline build,
     or reduce scenario VM allocations.

6. **Template layout**
   - Recommended: one shared clean template
     `tpl-debian-dmz-web-2026.12.2` containing both stacks' static files and
     preloaded images.
   - Alternative: two separate templates (higher disk usage).
