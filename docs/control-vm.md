# Debian control VM (portal host)

The control VM hosts the OxBlood portal/API + PostgreSQL inside Proxmox VE so
the portal no longer depends on a separate Docker host or the CasaOS LXC. It is
cloned from the existing `tpl-debian-base` template (no new template required)
and uses the management bridge (`vmbr0` by default).

## Commands

Run from the repo host with the API container available:

```bash
./scripts/pve_setup.sh control status
./scripts/pve_setup.sh control setup \
  --ip 192.168.0.121 \
  --gateway 192.168.0.1 \
  --env-file deploy/.env
./scripts/pve_setup.sh control down --yes   # deletes the VM and its PostgreSQL data
```

`scripts/pve_setup.sh control setup` performs:

1. Clones `tpl-debian-base` to `oxblood-control` (default VMID `130`, 2 vCPU,
   4096 MiB RAM, 40 GiB disk on the template's storage).
2. Applies cloud-init static networking (`ip = 192.168.0.121/24`, gateway
   `192.168.0.1`, DNS `1.1.1.1`) and grows the root filesystem to 40 GiB.
3. Over QEMU guest agent: installs Docker Engine + Compose v2 from Docker's
   Debian repository, clones the repository into `/opt/oxblood`, writes
   `/opt/oxblood/deploy/.env` (`0600`) from `deploy/.env` with control-VM
   overrides (`OXBLOOD_SCENARIOS_DIR=/app/scenarios` (the catalog in the image), `OXBLOOD_DEV_SCENARIOS=false`,
   `OXBLOOD_SYNC_ON_STARTUP=true`, `OXBLOOD_REPO_ROOT=..`), writes the published image settings
   (`OXBLOOD_API_IMAGE`, `OXBLOOD_API_TAG`), then runs `docker compose -f deploy/docker-compose.yml pull api`
   followed by `up -d --no-build`. If the pull fails it falls back to a local `up -d --build`.
4. Waits for `http://<ip>:5000/readyz`.

Options: `--name`, `--vmid`, `--template`, `--bridge`, `--dns`, `--cores`,
`--memory-mb`, `--disk-gb`, `--repo-url`, `--repo-ref`, `--image`, `--image-tag`, `--recreate`. The image
defaults to `ghcr.io/aimansam/oxblood:latest`; pin a release (`vX.Y.Z`) or an immutable `sha-<short>` for deployments.
For later upgrades, update `OXBLOOD_API_TAG` in `/opt/oxblood/deploy/.env`, then run `pull api` and
`up -d --no-build api`. Secrets
are read from `deploy/.env` inside the API container and written only to the
VM; they are never printed.

The existing `deploy/.env` is reused (same `POSTGRES_PASSWORD`,
`OXBLOOD_TOKEN_SECRET`, `PROXMOX_*`, bootstrap admin and endpoint values). The
control VM gets a fresh PostgreSQL volume; to carry over existing exercises and
baseline rows, migrate/restore a database backup into the new stack.

## Local Wi-Fi AP portal update

If the PVE-host AP is in use, point its DNS alias and firewall allow rule at
the new VM:

```bash
./scripts/pve_setup.sh ap setup --portal-ip 192.168.0.121
```

If the AP still has the password older versions gave everybody, this also replaces it, and players have to
join the Wi-Fi again ([wifi-ap.md](wifi-ap.md)).

OpenVPN endpoint stays the AP gateway (`192.168.50.1:1194`); participants keep
downloading `.ovpn` profiles from the portal at
`http://oxblood:5000/app/` (now resolving to the control VM).

## Revert

`./scripts/pve_setup.sh control down --yes` stops/deletes only the
`oxblood-control` VM; templates, baselines and the AP are untouched. The
CasaOS-hosted stack remains available as a fallback until you stop it.
