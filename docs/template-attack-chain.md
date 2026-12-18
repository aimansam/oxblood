# Bank Harimau — Template Attack Chain

![The Bank Harimau range: three networks joined by one router](../assets/diagrams/range-bank-harimau.png)

This describes what each VM template must provide for the `bank-harimau`
scenario attack chain. The OxBlood runner plants flag files and drops role
config/services at drill start via the QEMU guest agent (`chmod -R 700
/opt/oxblood`). Every service here runs as root so it can read those root-only
flag files without changing permissions.

**Scenarios:** `bank-harimau` and `hospital-pantai-damai` share this exact
topology, templates and seed mechanism; `hospital-pantai-damai` supplies a
different `spec.seed` block (DMZ portal key/DB credential, Samba share and rsync
module), domain `pantai.lab`, Windows accounts/files and flag values.

**Template set:** all Linux roles share `tpl-debian-base` (Debian 12 +
`python3-flask`, `samba`, `rsync`, `openvpn`, `iptables`, `nftables`,
`qemu-guest-agent`); WS01 uses `tpl-win11-enterprise`; DC01 uses
`tpl-win2022-ad-auto`; the router uses `tpl-opnsense`. Templates only carry the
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

> **Update:** Bank Harimau now uses the `challenges/bank-harimau-web` stack
> (all four challenge.zip apps public on `10.30.10.40`, CMDI Docker escape to
> host `/root/root.txt`). Hospital Pantai Damai now uses the five-app
> `challenges/dmz-web` stack on `pantaidamai.lab`. The legacy Flask description
> below is retained as historical context only.

**Networks:** dual-homed. `net0` is on the public network (where red VPN peers land) and `net1` is on
`internal_vlan`. This is the pivot point: red has no route to the internal network except through this
host. The runner gives each NIC a static address (10.30.10.40 and 10.30.40.40) and a default gateway on `net0`
only, so the template must bring up both interfaces and must not hard-code a second default route.

### Seeded at runtime

The runner writes `/opt/oxblood-webapp/app.py` and the systemd unit
`oxblood-webapp.service` (running `/usr/bin/python3 /opt/oxblood-webapp/app.py`
as root), then enables and restarts the service. The only baked dependency is
`python3-flask` in `tpl-debian-base`.

**Endpoints:**

| Method | Path | Auth | Behaviour |
|--------|------|------|-----------|
| GET | `/` | none | HTML page with `<!-- API key: oxblood-admin-2024 -->` in source |
| GET | `/api/status/flag` | `X-API-Key: oxblood-admin-2024` | Reads and returns `/opt/oxblood/flags/red-dmz-foothold.txt` |
| GET | `/api/config` | `X-API-Key: oxblood-admin-2024` | Returns `{"db_host":"dc01.oxblood.lab","db_user":"svc_app","db_pass":"AppSvc@2024!"}` |
| POST | `/api/exec` | `X-API-Key: oxblood-admin-2024` | Runs `request.json["cmd"]` via `subprocess.check_output(shell=True)` and returns stdout |

The `/api/exec` endpoint simulates a "DevOps sysadmin API" that was never locked down — a
common misconfiguration in internal tooling. The API key in the HTML comment represents a
hard-coded secret left by a developer.

**Logging:** nginx or the Flask app writes access logs. Blue sees every HTTP request with its
source IP.

`app.py` reads flag paths at request time (not startup) so the runner can plant
them after seeding the files.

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
| `it_admin` / `ItAdmin!2026` | Blue's handed-out investigation account |

Fixed passwords keep the attack chain and Blue's access deterministic. The Administrator
password is `{{domain_password}}` (a per-run random value) and is used for WS01's domain join.

**Sysmon:** sysmon config on DC01 logs Event ID 4624 (logon) for WinRM sessions, so blue can
trace the pivot in the Windows event log.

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
| API key `oxblood-admin-2024` | DMZ01 web API | HTML comment on `http://DMZ01/` |
| `svc_app` / `AppSvc@2024!` | DC01 WinRM (port 5985) | DMZ01 `GET /api/config` |
| `ws_user` / `WsUser!2026` | DC01 WinRM (port 5985) | `C:\oxblood\ws_user.txt` on WS01 |
| `it_admin` / `ItAdmin!2026` | DC01 investigation access | Handed to Blue |
| Samba guest (no password) | FILE01 CompanyFiles share | Discovered via nmap/smbclient after reaching internal_vlan |
| rsync unauthenticated | BAK01 archives module | Discovered via port scan after reaching internal_vlan |

---

## Blue evidence

Blue connects its own machine into `internal_vlan` over OpenVPN and signs in to DC01 with
`it_admin` to read the Windows Security / sysmon logs, then follows the pivot back through
`normal_workstation`. This scenario has no dedicated Blue workstation, so the runner does not
plant a static evidence bundle.
