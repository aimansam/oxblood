# PVE Setup & Template Bake Plan

Status: implemented — one shared `tpl-debian-base` (not per-role Debian
templates; latest vmid 106, 20 GiB), guided interactive `setup` (detect → scenario
select → plan → confirm → run all), `check`/`bake`/`verify`/`sync`/`baselines`/
`ensure`, `templates/manifest.yaml`, the admin readiness/sync endpoints, the web
scenario installer/uninstaller (**Organizations → Manage scenarios**), and the
cleanup scripts are live. `bank-harimau` is synced at v11. Snapshot baselines
are built for `bank-harimau`; the in-PVE Debian control VM (`control setup`)
is implemented — see [control-vm.md](control-vm.md).

## Goal

One idempotent command run against PVE that checks readiness, bakes any missing
templates, verifies, and syncs scenarios. After that the web UI only does:
**create drill → prepare → start**.

## Execution model

- Runs inside the `oxblood-api` container via `scripts/pve_setup.sh` →
  `tools/pve_setup.py` (the container already has `proxmoxer`, the `PROXMOX_*`
  credentials, DB access, and `/workdir`).
- Talks to PVE over its API; **no SSH required** for Debian baking.
- Core logic lives in `apps/api/app/services/pve_setup.py`; admin endpoints:
  `GET /api/v1/admin/setup/readiness`, `POST /api/v1/admin/sync-scenarios`,
  `GET /api/v1/admin/scenarios/installable`,
  `POST /api/v1/admin/scenarios/{name}/install`,
  `POST /api/v1/admin/scenarios/{name}/uninstall`, and
  `GET /api/v1/admin/progress/scenario/{job_id}`.
- Default command (`scripts/pve_setup.sh` with no args) is now guided `setup`:
  1. **Detect** — run the full doctor/readiness report.
  2. **Select scenario(s)** — list the scenarios found with version/duration
     and ask which one(s) to install (`1,2`, names, or all/empty;
     `--scenario NAME` skips the prompt, `--yes` selects all).
  3. **Plan** — show detected conditions and automated steps for the selected
     scenario(s): bake missing required templates (+ verify), sync scenarios,
     build missing snapshot baselines when capacity allows; list manual
     templates, stale/blocked baselines, and manual conditions (VPN endpoint,
     host memory).
  4. **Ask** — single `[y/N]` confirmation (`--yes` skips it for automation).
  5. **Run all** — bake → verify → sync → baselines → final readiness for the
     selected scenario(s).
- Explicit commands: `setup`, `check` (doctor only), `bake` (build missing
  templates), `verify`, `sync`, `baselines` (build/retire snapshot baselines),
  `ensure` (non-interactive check → bake → verify → sync, plus `--baselines`).
- The API runtime image installs `genisoimage` (NoCloud seed ISO builder) and
  declares `cryptography` (OpenVPN certificate generation).

## 1. Readiness / doctor (read-only)

| Check | Source |
| --- | --- |
| API + Postgres | `GET /api/readyz` |
| PVE reachable, version, node online | `admin_svc.probe_pve()` / `/api/v1/admin/probe` |
| Token privileges | drill privs (`VM.Allocate/Clone/PowerMgmt`) + setup privs (`Datastore.*`) |
| Required templates | derive from all `scenarios/*.scenario.yaml` (`spec.assets[].template`) vs PVE templates → present / missing / unused |
| Storage capacity | `PROXMOX_CLONE_STORAGE` free space vs scenario disk requirement × count + reserve |
| Node memory | free RAM vs scenario `ram_mb` sum + `OXBLOOD_RANGE_HOST_RESERVE_MB` |
| ISO / cloud image prereqs | Debian qcow2 downloadable; Windows ISO present; OPNsense ISO |
| VPN config | `OXBLOOD_OPENVPN_ENDPOINT` set |
| Scenario sync | local YAML `version` vs DB `scenarios.version` |

Output: PASS / WARN / FAIL table; non-zero exit on FAIL. `ensure` refuses to
bake while a non-template FAIL exists.

## 2. Bake (idempotent — only missing, `--force` to rebuild)

Template manifest (`templates/manifest.yaml`): template name → OS / base image →
package set → resources → scenario roles.

**Debian base template — one shared `tpl-debian-base` (fully automated)**
Replaces the four role templates (`tpl-debian-vpn`, `tpl-debian-dmz-docker`,
`tpl-debian-file-server`, `tpl-debian-backup-server`): all role differences are
seeded at runtime.
1. Ensure the Debian cloud image (`tools/cloud-images/debian-cloud.qcow2`,
   downloaded on demand to a cache if missing), upload it once as `import`
   content on PVE storage, and reuse the uploaded volume.
2. Generate a NoCloud seed ISO (label `cidata`, `genisoimage`) with a
   cloud-config `runcmd` that waits for DNS, runs `apt-get install` for:
   `qemu-guest-agent`, `python3`, `python3-flask`, `samba`, `rsync`,
   `iptables`, `nftables`, starts the agent, and touches
   `/var/lib/oxblood-bake-done`. Cloud images do not ship
   qemu-guest-agent preinstalled, so the package install runs from cloud-init
   before the guest agent is available.
3. Create the bake VM at the image's native 3 GiB size (do **not** resize
   before first boot — pre-boot `qm resize` triggered intermittent boot
   panics), boot it, wait for QGA, and verify the marker + every package via
   QGA `exec`.
4. Online-resize the disk to 20 GiB, then via QGA run `growpart` on the root
   partition and `resize2fs`, verifying the root filesystem is ~20 GiB.
5. Graceful shutdown → detach the seed ISO → attach `local-lvm:cloudinit`
   (`citype=nocloud`, `ciuser=debian`, `ipconfig0=ip=dhcp`) → `template=1`.
6. The role configs (Flask app, smb.conf, rsyncd.conf, server.conf (OpenVPN), units) are
   already dropped by the runner via guest agent — nothing role-specific is
   baked.

**Windows** (`tpl-win2022-ad-auto`, `tpl-win11-enterprise`) — already present;
verify-only by default. Missing → gated `--windows` path via
`auto_install_windows.py` (ISO + autounattend + floppy + agent-verified
completion, 30–45 min each). Name fix done: the scenario now references
`tpl-win11-enterprise`.

**OPNsense** (`tpl-opnsense`) — present; verify-only. If missing, mark
"manual required" (installer-interactive).

## 3. Verify

- Re-list PVE templates → every required template from every scenario exists.
- Spot-check each: `template=1`, `agent=1`, cloud-init drive (Linux), disk ≥
  scenario need, no leftover bake VMs.
- Print final readiness summary.

## 4. Sync + web handoff

- Sync scenario YAML → DB without restart: add
  `POST /api/v1/admin/sync-scenarios` (or restart `oxblood-api`).
- `baselines` command (and `ensure --baselines`) builds missing persistent
  snapshot baselines via `Runner.build_snapshot_baselines()` for scenarios with
  `spec.provisioning.auto_baseline: true`, after verify + sync and a per-scenario
  capacity gate (node memory + clone-storage free space). Flags:
  `--scenario NAME` (repeatable), `--instance N` (default 1),
  `--snapshot-name` (default `clean-baseline`), `--retire-stale`,
  `--rebuild`, `--retire-only`.
- `retire_baselines()` stops/deletes the persistent baseline VMs and deletes
  their DB rows; it refuses while an active run uses a baseline VMID.
- Readiness/doctor adds a `baselines` check: PASS when ready for the synced
  scenario version; WARN when not built (with VM count + storage-delta estimate
  and the clone+seed fallback note); FAIL for stale-version or partial sets
  (hint `--retire-stale` / `--rebuild`).
- Still pending: web Setup button calling `ensure` (with optional baselines) as
  a background job.

## Web scenario installer

Admins can install scenarios from the web UI: **Organizations → Manage scenarios**.
The dialog lists the scenarios found under `scenarios/` with version, template
readiness, baseline state, VM/storage estimate and a status badge (`Ready`,
`Not installed`, `Update available`, `Templates missing`, `Baselines missing`).

Clicking **Install** starts a background job:

1. Bake missing auto-bake templates required by the scenario and verify them
   (missing manual templates fail the job, and nothing is added).
2. Sync the scenario YAML into the DB (single-file sync, does not archive others).
3. Build snapshot baselines when the scenario has `auto_baseline: true` and the
   memory/storage gate passes, replacing those of an older version. If that is
   blocked or fails, the job finishes with a warning.

Each installed scenario also has **Uninstall** (with inline confirmation):

- Archives the scenario in the DB (removes it from active catalog/Organizations).
  It stays uninstalled after a restart or an update, until it is installed again.
- Stops/deletes its persistent snapshot baselines (refuses while a run or a
  live or scheduled exercise uses it).
- Keeps templates: they are shared between installs on one Proxmox host.

One install or uninstall runs at a time; a second one gets a 409.

Backend endpoints (admin only):

- `GET  /api/v1/admin/scenarios/installable` — disk scenarios + install state
- `POST /api/v1/admin/scenarios/{name}/install` — queue install job
- `POST /api/v1/admin/scenarios/{name}/uninstall` — queue uninstall job
  (`{"instance": int|null}`)
- `GET  /api/v1/admin/progress/scenario/{job_id}` — poll job progress/result

UI files: `apps/web/src/features/scenarios/OrganizationsPage.tsx`,
`ScenariosDialog.tsx`, `install.ts` and `install.test.ts`; backend logic:
`pve_setup.list_installable_scenarios()`, `pve_setup.install_scenario()` and
`pve_setup.uninstall_scenario()`.

## Files added/changed

- `templates/manifest.yaml` — template → base/packages/resources.
- `apps/api/app/services/pve_setup.py` — readiness checks, manifest/scenario
  derivation, bake/verify, sync, baseline readiness/retire helpers, web
  scenario install/uninstall logic.
- `tools/pve_setup.py` — `setup | check | bake | verify | sync | baselines | ensure`.
- `scripts/pve_setup.sh` — runs `tools/pve_setup.py` in the API container
  (defaults to guided `setup`).
- `tools/pve_cleanup.py` + `scripts/pve_cleanup.sh` — detect/confirm/remove
  setup-managed artifacts (templates, uploads, bake leftovers, baselines).
- `apps/api/app/routers/admin/wizard.py` — `sync-scenarios`, `setup/readiness`,
  `scenarios/installable`, `scenarios/{name}/install`,
  `scenarios/{name}/uninstall`, `progress/scenario/{job_id}`.
- `apps/web/src/features/scenarios/OrganizationsPage.tsx` +
  `ScenariosDialog.tsx` + `install.ts` — **Manage scenarios** dialog with
  status, progress, install/update/reinstall and uninstall confirmation.
- `apps/api/Dockerfile` — installs `genisoimage` for NoCloud seed ISOs.
- `apps/api/pyproject.toml` — declares `cryptography` (OpenVPN).
- `deploy/docker-compose.yml` + `.env.example` — pass `OXBLOOD_OPENVPN_ENDPOINT`;
  scenarios dir points at the copy in the image, `/app/scenarios`.
- `scenarios/bank-harimau.scenario.yaml` — done: four role templates replaced
  with `tpl-debian-base`; `tpl-win11` → `tpl-win11-enterprise`; version bumped
  to 11. Old role templates were removed from PVE on 2026-12-16.
- Tests: `tests/test_pve_setup.py` (manifest/requirements, mocked readiness,
  bake plan, seed ISO, scenario selection, baseline coverage/capacity,
  install/uninstall states and routes) and
  `apps/web/src/features/scenarios/install.test.ts`.

## Cleanup

`scripts/pve_cleanup.sh` detects and safely removes setup-managed artifacts after
a `[y/N]` confirmation:

- auto-bake templates from `templates/manifest.yaml` (e.g. `tpl-debian-base`)
- uploaded cloud-image import volumes (`local:import/debian-cloud.qcow2`)
- leftover bake VMs (`oxblood-bake-*`) and seed ISOs (`oxblood-bake-*.iso`)
- persistent snapshot baselines (DB rows + PVE VMs; refuses while an active run
  uses their VMIDs)

Does not touch DB scenario rows, manual templates (Windows/OPNsense), or
unrelated VMs. Options: `--dry-run` (detect only), `--yes`, `--scenario NAME`
(repeatable, filters baselines), `--instance N`, and `--no-templates` /
`--no-uploads` / `--no-bake-leftovers` / `--no-baselines`.

## Current gaps (live check 2026-12-16)

Resolved:
1. `tpl-debian-base` baked (vmid 106, 20 GiB, packages verified); `bank-harimau`
   repointed from the four role templates to it and `tpl-win11-enterprise`.
2. DB synced: `bank-harimau` v11 is in sync via startup sync /
   `POST /api/v1/admin/sync-scenarios`.
3. Doctor/verify green for templates (4 required now: `tpl-debian-base`,
   `tpl-opnsense`, `tpl-win11-enterprise`, `tpl-win2022-ad-auto`; no leftover
   bake VMs or seed ISOs).

Still open:
4. `OXBLOOD_OPENVPN_ENDPOINT` is wired in compose/`.env.example` but still empty in
   `deploy/.env` → doctor FAIL until the real `host:port` is set.
5. Host memory capacity: doctor reports FAIL — both `bank-harimau` and
   `hospital-pantai-damai` need ~20 GiB RAM; only ~8 GiB is available after
   reserve while VM 102 (`casaos`) and VM 121 (`windows11enterprise`) run.
   Stop idle VMs or lower scenario resources before starting a range.
6. `SSD-Backups` free 16.5 GiB vs 8 GiB linked-clone delta — currently PASS,
   but headroom is limited for larger ranges.
7. Snapshot baselines not built yet (doctor WARN). Both scenarios need ~20 GiB
   RAM to build; only ~8 GiB is available while VM 102/121 run, so
   `scripts/pve_setup.sh baselines` reports `[BLOCK]` until idle VMs are stopped
   / scenario resources lowered. Once memory is free:
   `scripts/pve_setup.sh baselines` (or `ensure --baselines`). Use
   `baselines --retire-stale` after scenario version bumps.

## Minimal template set — what really needs baking

Verified in `runner_assets.py`: **all role configuration is seeded at runtime**
via the QEMU guest agent — DMZ Flask app + systemd unit (`:520`), Samba config
(`:532`), rsyncd config (`:541`), OpenVPN config, rsyslog forwarding, flags,
evidence; Windows AD/domain joins are `windows_setup` phases. Templates only
need to provide the **base OS + agent + packages**.

What a template is genuinely required for:

| Template | Why it must be baked | Runtime seeding on top |
| --- | --- | --- |
| `tpl-win2022-ad-auto` | Windows install (autounattend, 30–45 min) cannot happen per drill; needs qemu-guest-agent / Cloudbase-Init | static IP, AD promote, `svc_app` / `ws_user` / `it_admin` |
| `tpl-win11-enterprise` | same (Windows client); scenario reference fixed | static IP, domain join, stored cred |
| `tpl-opnsense` | installer appliance; its config is baked in the template (runner skips seeding it) | none (trunk router) |
| `tpl-debian-base` | Debian 12 cloud image + cloud-init + qemu-guest-agent + packages (`python3`, `python3-flask`, `samba`, `rsync`, `iptables`, `nftables`) | Flask app, smb.conf, rsyncd.conf, server.conf (OpenVPN), runs/units |

**Decision — single `tpl-debian-base`:** replaces the four Debian role
templates (`tpl-debian-vpn`, `tpl-debian-dmz-docker`, `tpl-debian-file-server`,
`tpl-debian-backup-server`) — all role differences are already seeded at
runtime. One template to bake/maintain vs four. The old role templates become
retire candidates after the scenario is repointed.
(The `dmz-docker` template name is legacy: the runner seeds a Python Flask
systemd service, not Docker.)

**Why not "provision straightly" (zero templates):**
- Windows and OPNsense cannot be provisioned from a cloud image — they need a
  one-time OS install.
- Importing a Debian qcow2 per drill + `apt-get install` via QGA needs package
  access while the drill VLANs block egress, is slow per prepare, and bypasses
  the linked-clone / snapshot-baseline machinery (which clones templates and
  restores snapshots after the first baseline build).
- So: keep a small template set, bake once, clone per drill.

**Unused templates cleaned (2026-12-16):** removed `tpl-win2022-dc`,
`tpl-debian-file-server`, `tpl-debian-log-aggregator`,
`tpl-debian-web-gateway-wazuh`, `tpl-debian-backup-server` and
`tpl-debian-dmz-docker`, plus stale linked-clone VM 116 (FILE01) that pinned
`tpl-debian-file-server`. After Hospital Pantai Damai moved to the Bank Harimau
BYOM stack, the remaining legacy templates — `tpl-kali-gui-xrdp`,
`tpl-debian-blue-gui-xrdp`, `tpl-win2022-ad-tools` and `tpl-win2022-member` —
were also removed. The PVE template set is now exactly the 4 required
templates: `tpl-debian-base`, `tpl-opnsense`, `tpl-win11-enterprise` and
`tpl-win2022-ad-auto`. Old stopped range VMs 106 (RED01), 107 (FW01), 108
(DMZ01), 109 (DC01), 117 (BAK01), 118 (BLUE01) and 170
(cyberdrill-virtual-router) were also removed.

**Control VM base:** reuse `tpl-debian-base` + first-boot cloud-init (Docker
install) — one Debian base covers both range guests and the control VM; bake
`tpl-oxblood-control` (base + Docker preinstalled) only if an offline first
boot is required.

## Manual prerequisites (unavoidable)

- Windows / OPNsense ISO in PVE ISO storage.
- Free `SSD-Backups` (or repoint `PROXMOX_CLONE_STORAGE`).
- Set the real `OXBLOOD_OPENVPN_ENDPOINT` (host:port players can reach).

## Build order

1. [done] Doctor + manifest + readiness endpoint.
2. [done] `tpl-debian-base` bake + scenario repoint to it + verify.
3. [done] Sync endpoint + env wiring + scenario template name fixes.
4. [done] Baseline prebuild + retire/rebuild commands + readiness check.
   [done] Web scenario installer/uninstaller (Organizations → Install scenario).
   [pending] web Setup button calling `ensure`.
5. [pending] Windows automate path (gated `--windows`).
6. [done] Guided `setup` (detect → scenario select → plan → confirm → run all)
   and `scripts/pve_cleanup.sh`.

## Control VM (Debian) — implemented (`control`)

Status: implemented as `scripts/pve_setup.sh control setup|status|down`
(see [control-vm.md](control-vm.md)). It reuses `tpl-debian-base` + first-boot
Docker install, clones the repo, writes `deploy/.env` (0600) on the VM and
starts the Compose stack; no new template is required.

Decision: bake an OxBlood control VM inside PVE, on a dedicated management
bridge, Debian-based. Provisioning still goes through the PVE API (clone,
config, start, QEMU guest-agent exec); the control plane needs **no network path
into the drill VLANs**.

**Template `tpl-oxblood-control`** — built from the same Debian 12 genericcloud
qcow2 already in `tools/cloud-images/debian-cloud.qcow2`.

- **Baked (immutable, no secrets):** Debian 12 + qemu-guest-agent, docker +
  compose plugin, git/curl/jq/rsync, pinned OxBlood app image / repo copy, and
  a first-boot systemd unit.
- **Per-instance (cloud-init, never in the template):** management-bridge
  static IP, SSH key, `/etc/oxblood/control.env` (0600) with `PROXMOX_*`,
  `OXBLOOD_TOKEN_SECRET`, bootstrap admin, `POSTGRES_PASSWORD`,
  `OXBLOOD_OPENVPN_ENDPOINT`, `OXBLOOD_SCENARIOS_DIR`.
- **First boot:** `docker compose -f deploy/docker-compose.yml up -d` → API →
  `tools/pve_setup.py ensure` (check PVE, bake missing Debian templates, verify,
  sync scenarios).
- **Size:** 2 vCPU / 4 GB RAM / 40 GB disk on `local-lvm` (not `SSD-Backups`).
- **Network:** management bridge only. Operator LAN → API UI; control VM → PVE
  API `:8006` only; **deny drill VLANs** (`public_vlan`, `internal_vlan`,
  `backup_vlan`). Excluded from scenarios, snapshot baselines and the orphan
  janitor.
- **State:** Postgres volume inside the VM; back up the VM (not range
  snapshots); don't roll back the control VM like a range guest.
- **Bootstrap (chicken-and-egg):** `tools/pve_setup.py bootstrap-control` from
  any machine holding `PROXMOX_*` credentials imports the Debian cloud image,
  applies cloud-init, and starts the VM. After that the web UI is the entry
  point.
- **Open choices:** app-image delivery (bake `docker save` image vs build on
  first boot vs pull from registry), template name, management bridge id,
  whether to keep the external docker-host deployment alongside it.

## Optional host Wi-Fi AP

If the PVE host has an AP-capable Wi-Fi adapter (checked by `scripts/pve_setup.sh ap check`),
`scripts/pve_setup.sh ap setup` can provision a local WPA2 AP that forwards OpenVPN UDP 1194
to VPN01 and serves the portal without a public IP. It makes up a random Wi-Fi password. See [wifi-ap.md](wifi-ap.md).
