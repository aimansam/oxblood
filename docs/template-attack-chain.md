# Bank Harimau — Template Attack Chain

![The Bank Harimau range: three networks joined by one router](../assets/diagrams/range-bank-harimau.png)

This describes what each VM template must provide for the `bank-harimau`
scenario attack chain. The OxBlood runner plants flag files and drops role config/services at drill
start via the QEMU guest agent. Flag/evidence directories are kept at `0700`
while stack bind mounts remain readable by their container users. Every service
here runs as root so it can read those root-only flag files without changing
permissions.

**Scenarios:** `bank-harimau` and `hospital-pantai-damai` share this exact
topology, templates and seed mechanism; `hospital-pantai-damai` supplies a
different `spec.seed` block (DMZ portal key/DB credential, Samba share and rsync
module), domain `pantai.lab`, Windows accounts/files and flag values.

**Template set:** all Linux roles share `tpl-debian-base` (Debian 12 +
`python3-flask`, `samba`, `rsync`, `openvpn`, `iptables`, `nftables`,
`qemu-guest-agent`); WS01 uses `tpl-win11-enterprise`; DC01 uses
`tpl-win2022-ad-auto`; the bank's router uses `tpl-debian-base`. Templates only carry the
base OS, packages and agent — role configuration below is seeded at runtime by
`apps/api/app/runners/runner_assets.py`.

---

## VPN01 — `tpl-debian-base`

**Purpose:** the bring-your-own-machine entry. Participants connect their own laptops to the
range over OpenVPN instead of using provisioned workstations.

The runner seeds `/etc/openvpn/oxblood/server.conf` with a per-run server
certificate and red and blue client certificates. OpenVPN client profiles are issued as
`oxblood-<side>.ovpn` from `/api/v2/drills/{id}/openvpn-config`; set
`OXBLOOD_OPENVPN_ENDPOINT=<reachable-host>:1194` so the profile includes the `remote` line.
It enables IPv4 forwarding and masquerades each overlay. When the scenario declares an `entry`
block it also installs per-side FORWARD rules: red peers reach only the red routes, blue peers
reach only the blue routes, everything else is dropped.

**Overlay:** OpenVPN red `10.201.10.0/24` / blue `10.201.20.0/24` (server `10.201.0.1`, first peer `.2`).
**Networks:** dual-homed on `public_vlan` and `internal_vlan`.

---

## WS01 — `tpl-win11-enterprise`

**Purpose:** the normal domain-joined workstation that holds the lateral-move credential.

`windows_setup` sets a static address (10.30.40.21) and joins `oxblood.lab`, then drops the
stored `ws_user` credential at `C:\oxblood\ws_user.txt`. The template must include
qemu-guest-agent for the PowerShell phases.

---

## DMZ01 — shared `tpl-debian-dmz-web-2026.12.2`

**Networks:** dual-homed. `net0` is on `public_vlan` (`10.30.10.40`) and `net1`
is on `internal_vlan` (`10.30.40.40`), with the default gateway on `net0`. The
clean template contains preloaded images and static stack directories for both
scenarios; no `.env`, private keys, seeded databases or flags are baked in.

### Bank Harimau (`challenges/bank-harimau-web`)

All four web applications are public on `10.30.10.40`:

| URL | App | Intended result |
| --- | --- | --- |
| `https://network.bankharimau.lab:31443` | Atlas Networks CMDI | `/api/lookup` command injection; read `/home/user/user.txt`; Docker-socket escape reads host-only `/root/root.txt` |
| `https://portal.bankharimau.lab:31444` | Meridian SQLi | Dead end: synthetic employee/memo data only; no flag or useful credentials |
| `https://files.bankharimau.lab:31445` | Horizon Vault traversal | `....//....//home/user/user.txt`; `documents/it-handover.txt` leaks `svc_app / AppSvc@2024! (dc01.oxblood.lab)` |
| `https://news.bankharimau.lab:31446` | Pinnacle Press XSS | Stored XSS + admin bot; `/admin` exposes `user.txt` |

The root flag is host-only at `/root/root.txt` (`red-root`); the user flag is
`user.txt` (`red-user`). CMDI is the only container with `/var/run/docker.sock`.
Both the public and internal resolvers return all four names as
`10.30.10.40`; unknown names are NXDOMAIN, and the internal resolver forwards
`oxblood.lab` to DC01.

### Hospital Pantai Damai (`challenges/dmz-web`)

- Public: `careers.pantaidamai.lab:17321` (WordPress/WP File Manager) and
  `investors.pantaidamai.lab:24683` (Drupal).
- Internal: `chat.pantaidamai.lab:16373` (Rocket.Chat), `itadmin.pantaidamai.lab:30251`
  (Webmin) and `nms.pantaidamai.lab:25991` (Cacti).
- Rocket.Chat leaks Webmin admin credentials and the domain pivot credential
  `svc_portal / PortalSvc@2026! (dc01.pantai.lab)`.
- Webmin authenticated CMDI → Docker socket escape → host-only
  `/opt/oxblood/flags/red-hospital-portal.txt`.
- Public DNS resolves only the two public sites; internal DNS resolves all five
  app names and forwards `pantai.lab` to DC01.

---

## DC01 — `tpl-win2022-ad-auto`

**Attack surface:** WinRM port 5985

### What the existing windows_setup block already does

The scenario YAML's `windows_setup` phases promote DC01 and set the Administrator password
to `{{domain_password}}` (a per-run random value). No changes needed to the YAML.

### Domain objects created by the scenario

After promotion the scenario's final `create-service-account` phase creates three domain
accounts and adds them to **Remote Management Users**:

| Account | Used for |
|---------|----------|
| `svc_app` / `AppSvc@2024!` | Red's DMZ-to-DC WinRM pivot (credential leaked by DMZ01) |
| `ws_user` / `WsUser!2026` | The lateral-move credential stored on WS01 |
| `it_admin` / `ItAdmin!2026` | Blue's investigation account, shown on Blue's mission page |
| `it_fix` / `ItFix!2026` | Blue's repair account: locked until fixing opens; may only disable `svc_app` and `ws_user` or change their passwords |

Fixed passwords keep the attack chain and Blue's access deterministic. The Administrator
password is `{{domain_password}}` (a per-run random value) and is used for WS01's domain join.

**Logs:** the standard Security log on DC01 records Event ID 4624 (logon) for WinRM sessions, so Blue can
trace the pivot. Sysmon is not installed.

---

## FILE01 — `tpl-debian-base`

**Attack surface:** Samba SMB port 445

### Samba config (seeded at runtime)

```ini
[CompanyFiles]
   path = /opt/oxblood/flags
   comment = Company file archive
   read only = yes
   guest ok = yes
   force user = root
   force group = root
```

The runner writes `/etc/samba/smb.conf` and enables/restarts `smbd nmbd` at
drill start. `force user = root` makes the Samba daemon serve files as root,
bypassing the `700` permissions on `/opt/oxblood/flags`. This is a classic
real-world misconfiguration.

Attack from internal_vlan (after pivoting through DC01):
```bash
smbclient //10.30.40.x/CompanyFiles -N -c 'ls'
smbclient //10.30.40.x/CompanyFiles -N -c 'get red-file-access.txt /tmp/flag.txt'
```

---

## BAK01 — `tpl-debian-base`

**Attack surface:** rsync daemon port 873

### rsyncd config (seeded at runtime)

```ini
[archives]
    path = /opt/oxblood/flags
    comment = Backup Archives
    uid = root
    gid = root
    read only = yes
    list = yes
    # No auth users — world-accessible read-only module.
```

No `auth users` or `secrets file` means the module is world-accessible. Running as root
(`uid = root`) allows serving the `700`-permission flag files.

Attack from internal_vlan (routed to backup_vlan on 873):
```bash
rsync rsync://10.30.60.x/archives/
rsync rsync://10.30.60.x/archives/red-backup-access.txt /tmp/
```

The runner writes `/etc/rsyncd.conf` and enables/restarts `rsync` at drill
start.

**Logging:** the rsync daemon logs to syslog (source IP, module accessed). Blue sees the
internal_vlan source IP hitting the archives module — the final detection in the chain.

---

## Credentials summary (declared in the scenario)

| Credential | Used for | Found at |
|------------|----------|----------|
| `svc_app` / `AppSvc@2024!` | DC01 WinRM (port 5985), Bank Harimau | `documents/it-handover.txt` via Bank traversal |
| `svc_portal` / `PortalSvc@2026!` | DC01 WinRM, Hospital Pantai Damai | Rocket.Chat `GENERAL` leak |
| `ws_user` / `WsUser!2026` | DC01 WinRM (port 5985) | `C:\oxblood\ws_user.txt` on WS01 |
| `it_admin` / `ItAdmin!2026` | DC01 investigation access | Shown on Blue's mission page |
| Samba guest (no password) | FILE01 CompanyFiles share | Discovered via nmap/smbclient after reaching internal_vlan |
| rsync unauthenticated | BAK01 archives module | Discovered via port scan after reaching internal_vlan |

---

## Blue evidence

Blue connects its own machine into `internal_vlan` over OpenVPN and signs in to DC01 with
`it_admin` to read the Windows Security log, then follows the pivot back through
`normal_workstation`. This scenario has no dedicated Blue workstation, so the runner does not
plant a static evidence bundle.
