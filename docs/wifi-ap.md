# Optional Wi-Fi AP in front of OpenVPN (CGNAT-friendly)

When the PVE host has no public IP, participants can join a local Wi-Fi AP on
the PVE host and connect OpenVPN to the host gateway. The AP is host-level; it
does not change templates or snapshot baselines.

## Usage

Run from the repo host (e.g. the API container host) with SSH access to PVE:

```bash
./scripts/pve_setup.sh ap check                 # verifies interface/AP-mode first
./scripts/pve_setup.sh ap setup                 # configures and starts AP
./scripts/pve_setup.sh ap setup --update-env    # also writes OXBLOOD_OPENVPN_ENDPOINT
./scripts/pve_setup.sh ap down                  # stop and disable AP
./scripts/pve_setup.sh ap down --purge          # also remove config/unit files
```

`ap setup` refuses to change the host if no wireless interface exists, the
interface does not advertise AP mode in `iw phy ... info`, or Wi-Fi is
hard-blocked by rfkill. Use `--interface NAME` to select one explicitly;
otherwise the first AP-capable wireless interface is chosen.

## Layout

Templates live in `deploy/wifi-ap/`:

- `hostapd.conf.in` — WPA2 AP on 2.4 GHz channel 6 (`OxBlood-Range` by default)
- `dnsmasq.conf.in` — DHCP `192.168.50.50-199`, gateway/DNS `192.168.50.1`, `oxblood` → portal IP
- `oxblood-ap-network.sh.in` — veth port in PVE VLAN 23, DNAT UDP 1194 to VPN01, NAT/FORWARD/INPUT rules
- `oxblood-ap-*.service` — network setup, dnsmasq, and hostapd units

Host files installed by setup: `/etc/oxblood-ap/`,
`/usr/local/sbin/oxblood-ap-network.sh`, and
`/etc/systemd/system/oxblood-ap-*.service`.

Defaults: AP gateway `192.168.50.1/24`, portal `192.168.0.102:5000`, VPN01
`10.30.10.5:1194`, PVE bridge `vmbr200`, VLAN `23`. Override with flags
(`--ap-ip`, `--portal-ip`, `--vpn-ip`, `--vpn-port`, `--vlan`, `--bridge`,
`--ssid`, `--passphrase`) or environment variables.

AP clients can reach the portal (`http://oxblood:5000/app/` or
`http://192.168.0.102:5000/app/`), download the OpenVPN `.ovpn` while a drill
is live, and reach the internet through the host NAT; other private ranges and
lab VLANs are blocked. `OXBLOOD_OPENVPN_ENDPOINT` should be
`192.168.50.1:1194` for this layout; recreate the API container after changing
`deploy/.env`.
