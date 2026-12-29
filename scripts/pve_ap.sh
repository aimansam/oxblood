#!/usr/bin/env bash
# Provision/revert the optional PVE-host Wi-Fi AP that fronts OpenVPN.
# Usage: scripts/pve_ap.sh [check|setup|down] [options]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
TEMPLATE_DIR="$REPO_ROOT/deploy/wifi-ap"
ENV_FILE="$REPO_ROOT/deploy/.env"

usage() {
    cat <<'USAGE'
Usage: scripts/pve_ap.sh <command> [options]

Commands:
  check    Inspect the PVE host Wi-Fi interface (AP capability first), rfkill,
           hostapd/dnsmasq availability, and AP service state.
  setup    Validate the Wi-Fi interface, render host configs from
           deploy/wifi-ap/, upload them to the PVE host, and start the AP.
  down     Stop and disable AP services; remove the host VLAN/iptables setup.
           Add --purge to also delete /etc/oxblood-ap and unit files.

Options:
  --interface NAME   Wireless interface on PVE (default: auto-detect AP-capable)
  --ssid NAME        SSID (default: OxBlood-Range)
  --passphrase PASS  Wi-Fi password, 8 to 63 characters. Without it: OXBLOOD_WIFI_AP_PASSPHRASE from
                     deploy/.env, else the one the AP already uses, else a new random one
  --new-passphrase   Make up a new random password; everyone has to join the Wi-Fi again
  --ap-ip IP         AP gateway IPv4 (default: 192.168.50.1)
  --portal-ip IP     Portal host IPv4 (default: 192.168.0.102)
  --vpn-ip IP        VPN gateway VM IPv4 (default: 10.30.10.5)
  --vpn-port PORT    OpenVPN UDP port (default: 1194)
  --vlan ID          PVE bridge VLAN for the VPN gateway (default: 23)
  --bridge NAME      PVE bridge for the VPN gateway (default: vmbr200)
  --update-env       Write OXBLOOD_OPENVPN_ENDPOINT=<ap-ip>:<vpn-port> and the Wi-Fi name and password to
                     deploy/.env, so that Settings > Wi-Fi in the web UI shows them
  --purge            With down: remove AP config and systemd unit files
  --help             Show this help

Environment:
  PVE_HOST           PVE host/IP (default: PROXMOX_HOST from deploy/.env or 192.168.0.10)
  PVE_SSH_USER       SSH user on PVE (default: OXBLOOD_PVE_SSH_USER or root)
USAGE
}

COMMAND="${1:-check}"
if [ "$#" -gt 0 ]; then shift; fi

WIFI_INTERFACE="${WIFI_INTERFACE:-auto}"
SSID="${AP_SSID:-}"
PASSPHRASE="${AP_PASSPHRASE:-}"
NEW_PASSPHRASE=0
AP_IP="${AP_IP:-192.168.50.1}"
AP_NETMASK="${AP_NETMASK:-24}"
PORTAL_IP="${PORTAL_IP:-192.168.0.102}"
VPN_IP="${VPN_IP:-10.30.10.5}"
VPN_PORT="${VPN_PORT:-1194}"
VLAN_ID="${VLAN_ID:-23}"
PVE_BRIDGE="${PVE_BRIDGE:-vmbr200}"
VETH_HOST="${VETH_HOST:-oxblood-tap}"
VETH_BR="${VETH_BR:-oxblood-br}"
VETH_IP="${VETH_IP:-10.30.10.254}"
VETH_NETMASK="${VETH_NETMASK:-24}"
UPDATE_ENV=0
PURGE=0

while [ "$#" -gt 0 ]; do
    case "$1" in
        --interface|--iface) WIFI_INTERFACE="$2"; shift 2 ;;
        --interface=*|--iface=*) WIFI_INTERFACE="${1#*=}"; shift ;;
        --ssid) SSID="$2"; shift 2 ;;
        --ssid=*) SSID="${1#*=}"; shift ;;
        --passphrase) PASSPHRASE="$2"; shift 2 ;;
        --passphrase=*) PASSPHRASE="${1#*=}"; shift ;;
        --new-passphrase) NEW_PASSPHRASE=1; shift ;;
        --ap-ip) AP_IP="$2"; shift 2 ;;
        --ap-ip=*) AP_IP="${1#*=}"; shift ;;
        --portal-ip) PORTAL_IP="$2"; shift 2 ;;
        --portal-ip=*) PORTAL_IP="${1#*=}"; shift ;;
        --vpn-ip) VPN_IP="$2"; shift 2 ;;
        --vpn-ip=*) VPN_IP="${1#*=}"; shift ;;
        --vpn-port) VPN_PORT="$2"; shift 2 ;;
        --vpn-port=*) VPN_PORT="${1#*=}"; shift ;;
        --vlan) VLAN_ID="$2"; shift 2 ;;
        --vlan=*) VLAN_ID="${1#*=}"; shift ;;
        --bridge) PVE_BRIDGE="$2"; shift 2 ;;
        --bridge=*) PVE_BRIDGE="${1#*=}"; shift ;;
        --update-env) UPDATE_ENV=1; shift ;;
        --purge) PURGE=1; shift ;;
        --help|-h) usage; exit 0 ;;
        *) echo "error: unknown option: $1" >&2; usage >&2; exit 2 ;;
    esac
done

case "$COMMAND" in
    check|status) COMMAND=check ;;
    setup|up) COMMAND=setup ;;
    down|revert) COMMAND=down ;;
    *) echo "error: unknown command: $COMMAND" >&2; usage >&2; exit 2 ;;
esac

# Defaults derived from the AP address.
AP_PREFIX="${AP_IP%.*}"
AP_CIDR="${AP_PREFIX}.0/${AP_NETMASK}"
DHCP_START="${DHCP_START:-${AP_PREFIX}.50}"
DHCP_END="${DHCP_END:-${AP_PREFIX}.199}"

env_value() {
    local key="$1" file="$2"
    [ -f "$file" ] || return 0
    sed -n "s/^${key}=//p" "$file" | tail -1 | sed -E "s/^([\"'])(.*)\1\$/\2/"
}

if [ -z "${PVE_HOST:-}" ]; then
    PVE_HOST="$(env_value PROXMOX_HOST "$ENV_FILE" | sed -E 's#^https?://##; s#/.*$##; s#:.*$##')"
fi
PVE_HOST="${PVE_HOST:-192.168.0.10}"
SSID="${SSID:-$(env_value OXBLOOD_WIFI_AP_SSID "$ENV_FILE")}"
SSID="${SSID:-OxBlood-Range}"
if [ -z "${PVE_SSH_USER:-}" ]; then
    PVE_SSH_USER="$(env_value OXBLOOD_PVE_SSH_USER "$ENV_FILE")"
fi
PVE_SSH_USER="${PVE_SSH_USER:-root}"
SSH_TARGET="${PVE_SSH_USER}@${PVE_HOST}"
SSH_OPTS=(-o BatchMode=yes -o StrictHostKeyChecking=no -o ConnectTimeout=8)
SSH=(ssh "${SSH_OPTS[@]}" "$SSH_TARGET")
SCP=(scp -q "${SSH_OPTS[@]}")

check_ssh() {
    if ! "${SSH[@]}" true >/dev/null 2>&1; then
        echo "[FAIL] pve-ssh             cannot SSH to ${SSH_TARGET} (check key/PVE_HOST/PVE_SSH_USER)" >&2
        return 1
    fi
    echo "[PASS] pve-ssh             ${SSH_TARGET}"
}

detect_remote() {
    "${SSH[@]}" 'bash -s' <<'REMOTE'
set -u
found=0
for sys in /sys/class/net/*; do
  [ -d "$sys/wireless" ] || continue
  iface=${sys##*/}
  phy=""
  if [ -e "$sys/phy80211" ]; then
    phy=$(basename "$(readlink -f "$sys/phy80211" 2>/dev/null || true)")
  fi
  ap="no"
  if command -v iw >/dev/null 2>&1 && [ -n "$phy" ]; then
    if iw phy "$phy" info 2>/dev/null | sed -n '/Supported interface modes:/,/valid interface combinations:/p' | grep -qE '^[[:space:]]+\* AP[[:space:]]*$'; then
      ap="yes"
    fi
  fi
  type="unknown"
  ssid=""
  if command -v iw >/dev/null 2>&1; then
    type=$(iw dev "$iface" info 2>/dev/null | awk '/^[[:space:]]*type /{print $2; exit}' || true)
    ssid=$(iw dev "$iface" info 2>/dev/null | awk '/^[[:space:]]*ssid /{ $1=""; sub(/^ /,""); print; exit}' || true)
  fi
  state=$(cat "$sys/operstate" 2>/dev/null || echo unknown)
  echo "IFACE|$iface|${phy:-none}|$ap|${type:-unknown}|${ssid:-}|$state"
  found=1
done
[ "$found" = 1 ] || echo "NONE"
REMOTE
}

rfkill_remote() {
    "${SSH[@]}" 'bash -s' <<'REMOTE'
for r in /sys/class/rfkill/rfkill*; do
  [ -e "$r/type" ] || continue
  [ "$(cat "$r/type" 2>/dev/null || true)" = "wlan" ] || continue
  echo "RFKILL|$r|$(cat "$r/soft" 2>/dev/null || echo 0)|$(cat "$r/hard" 2>/dev/null || echo 0)"
done
REMOTE
}

SELECTED_IFACE=""
SELECTED_PHY=""
SELECTED_AP=""
SELECTED_TYPE=""
SELECTED_SSID=""
SELECTED_STATE=""

select_interface() {
    local lines line tag name phy ap type ssid state
    local -a all=()
    mapfile -t lines < <(detect_remote)
    if [ "${#lines[@]}" -eq 0 ] || [ "${lines[0]}" = "NONE" ]; then
        echo "[FAIL] wifi-interface     no wireless interface found on PVE host"
        return 1
    fi

    for line in "${lines[@]}"; do
        IFS='|' read -r tag name phy ap type ssid state <<<"$line"
        [ "$tag" = "IFACE" ] || continue
        all+=("$name")
        if [ "$WIFI_INTERFACE" != "auto" ] && [ "$name" = "$WIFI_INTERFACE" ]; then
            SELECTED_IFACE="$name"; SELECTED_PHY="$phy"; SELECTED_AP="$ap"
            SELECTED_TYPE="$type"; SELECTED_SSID="$ssid"; SELECTED_STATE="$state"
            break
        fi
        if [ "$WIFI_INTERFACE" = "auto" ] && [ -z "$SELECTED_IFACE" ] && [ "$ap" = "yes" ]; then
            SELECTED_IFACE="$name"; SELECTED_PHY="$phy"; SELECTED_AP="$ap"
            SELECTED_TYPE="$type"; SELECTED_SSID="$ssid"; SELECTED_STATE="$state"
        fi
    done

    if [ -z "$SELECTED_IFACE" ]; then
        if [ "$WIFI_INTERFACE" != "auto" ]; then
            echo "[FAIL] wifi-interface     interface '$WIFI_INTERFACE' not found (wireless: ${all[*]:-none})"
        else
            echo "[FAIL] wifi-interface     no AP-capable wireless interface found (wireless: ${all[*]:-none})"
            for line in "${lines[@]}"; do
                IFS='|' read -r tag name phy ap type ssid state <<<"$line"
                [ "$tag" = "IFACE" ] || continue
                echo "       - $name phy=${phy} AP=${ap} type=${type}"
            done
        fi
        return 1
    fi
    if [ "$SELECTED_AP" != "yes" ]; then
        echo "[FAIL] wifi-ap-mode       $SELECTED_IFACE does not advertise AP mode (phy=${SELECTED_PHY})"
        return 1
    fi
    echo "[PASS] wifi-interface     ${SELECTED_IFACE} (phy=${SELECTED_PHY}, AP-capable, state=${SELECTED_STATE}, type=${SELECTED_TYPE}${SELECTED_SSID:+, ssid=${SELECTED_SSID}})"
}

rfkill_check() {
    local lines line tag path soft hard
    mapfile -t lines < <(rfkill_remote)
    if [ "${#lines[@]}" -eq 0 ]; then
        echo "[PASS] wifi-rfkill        no wlan rfkill block entries"
        return 0
    fi
    local blocked=0
    for line in "${lines[@]}"; do
        IFS='|' read -r tag path soft hard <<<"$line"
        [ "$tag" = "RFKILL" ] || continue
        if [ "$hard" = "1" ]; then
            echo "[FAIL] wifi-rfkill        ${path} is hard-blocked"
            blocked=1
        elif [ "$soft" = "1" ]; then
            echo "[WARN] wifi-rfkill        ${path} is soft-blocked (rfkill unblock wifi)"
            blocked=2
        fi
    done
    if [ "$blocked" -eq 0 ]; then
        echo "[PASS] wifi-rfkill        unblocked"
    fi
    return "$blocked"
}

services_remote() {
    "${SSH[@]}" 'bash -s' <<'REMOTE'
for u in oxblood-ap-network.service oxblood-ap-dnsmasq.service oxblood-ap-hostapd.service; do
  active=$(systemctl is-active "$u" 2>/dev/null || true)
  enabled=$(systemctl is-enabled "$u" 2>/dev/null || true)
  echo "UNIT|$u|${active:-unknown}|${enabled:-unknown}"
done
command -v hostapd >/dev/null 2>&1 && echo "BIN|hostapd|yes" || echo "BIN|hostapd|no"
command -v dnsmasq >/dev/null 2>&1 && echo "BIN|dnsmasq|yes" || echo "BIN|dnsmasq|no"
REMOTE
}

cmd_check() {
    check_ssh
    select_interface || return 1
    rfkill_check || true
    local line tag u active enabled name installed
    while IFS='|' read -r tag u active enabled; do
        case "$tag" in
            BIN)
                if [ "$active" = "yes" ]; then
                    echo "[PASS] $u               installed"
                else
                    echo "[WARN] $u               not installed (setup installs it)"
                fi
                ;;
            UNIT)
                if [ "$active" = "active" ]; then
                    echo "[PASS] ap-service        $u active, ${enabled}"
                else
                    echo "[WARN] ap-service        $u ${active}, ${enabled}"
                fi
                ;;
        esac
    done < <(services_remote)
    return 0
}

render_template() {
    local src="$1" dst="$2"
    shift 2
    python3 - "$src" "$dst" "$@" <<'PY'
import sys
from pathlib import Path
src, dst, *pairs = sys.argv[1:]
text = Path(src).read_text()
for pair in pairs:
    key, value = pair.split("=", 1)
    text = text.replace(f"__{key}__", value)
Path(dst).write_text(text)
PY
}

# Older versions of this script gave every AP the same password, which is public. Never keep that one.
PUBLISHED_PASSPHRASE_SHA256="d37542aaaa80a26d3f4fa46517356c1fb304e269b77c6394d7d693d25362d2ce"

is_published() {
    [ "$(printf '%s' "$1" | sha256sum | cut -d' ' -f1)" = "$PUBLISHED_PASSPHRASE_SHA256" ]
}

# No 0/O or 1/l/i: people type it from paper. 16 of 54 characters are more than 90 bits.
random_passphrase() {
    python3 -c 'import secrets; print("".join(secrets.choice("abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(16)))'
}

choose_passphrase() {
    if [ "$NEW_PASSPHRASE" -eq 1 ]; then
        PASSPHRASE="$(random_passphrase)"
    fi
    if [ -z "$PASSPHRASE" ]; then
        PASSPHRASE="$(env_value OXBLOOD_WIFI_AP_PASSPHRASE "$ENV_FILE")"
    fi
    if [ -z "$PASSPHRASE" ]; then
        PASSPHRASE="$("${SSH[@]}" "sed -n 's/^wpa_passphrase=//p' /etc/oxblood-ap/hostapd.conf 2>/dev/null" </dev/null || true)"
    fi
    if [ -n "$PASSPHRASE" ] && is_published "$PASSPHRASE"; then
        echo "[WARN] wifi-passphrase    the password is the published default; replacing it with a random one"
        PASSPHRASE=""
    fi
    if [ -z "$PASSPHRASE" ]; then
        PASSPHRASE="$(random_passphrase)"
    fi
    if [[ ! "$PASSPHRASE" =~ ^[\ -~]{8,63}$ || "$PASSPHRASE" == *"'"* ]]; then
        echo "error: the Wi-Fi password needs 8 to 63 plain characters without a single quote" >&2
        return 1
    fi
}

set_env_value() {
    local key="$1" value="$2"
    python3 - "$ENV_FILE" "$key" "$value" <<'PY'
import sys
from pathlib import Path

path, key, value = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
if set(value) & set(" #$\"\\"):
    value = f"'{value}'"  # Docker Compose takes it as it is
kept = [line for line in path.read_text().splitlines() if not line.startswith(f"{key}=")]
# Written in place, so the file keeps its owner and mode.
path.write_text("\n".join([*kept, f"{key}={value}"]) + "\n")
PY
}

update_env_file() {
    local endpoint="$1"
    [ -f "$ENV_FILE" ] || { echo "warning: $ENV_FILE not found; set OXBLOOD_OPENVPN_ENDPOINT=$endpoint and the OXBLOOD_WIFI_AP_ values manually"; return 0; }
    set_env_value OXBLOOD_OPENVPN_ENDPOINT "$endpoint"
    set_env_value OXBLOOD_WIFI_AP_SSID "$SSID"
    set_env_value OXBLOOD_WIFI_AP_PASSPHRASE "$PASSPHRASE"
    echo "Updated $ENV_FILE: OXBLOOD_OPENVPN_ENDPOINT=${endpoint} and the Wi-Fi name and password"
}

cmd_setup() {
    check_ssh
    choose_passphrase || return 1
    select_interface || return 1

    local rf_rc=0
    rfkill_check || rf_rc=$?
    if [ "$rf_rc" -eq 1 ]; then
        echo "error: Wi-Fi interface is hard-blocked; refusing to configure AP" >&2
        return 1
    fi
    if [ "$rf_rc" -eq 2 ]; then
        "${SSH[@]}" 'rfkill unblock wifi' >/dev/null 2>&1 || true
    fi

    echo "[..]   installing hostapd/dnsmasq if missing"
    "${SSH[@]}" 'bash -s' <<'REMOTE'
set -e
if ! command -v hostapd >/dev/null 2>&1 || ! command -v dnsmasq >/dev/null 2>&1; then
  DEBIAN_FRONTEND=noninteractive apt-get update -qq
  for pkg in hostapd dnsmasq; do
    if ! dpkg -s "$pkg" >/dev/null 2>&1; then
      DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "$pkg"
    fi
  done
fi
REMOTE

    local tmp
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' RETURN
    render_template "$TEMPLATE_DIR/hostapd.conf.in" "$tmp/hostapd.conf" \
        "WIFI_INTERFACE=$SELECTED_IFACE" "SSID=$SSID" "PASSPHRASE=$PASSPHRASE"
    render_template "$TEMPLATE_DIR/dnsmasq.conf.in" "$tmp/dnsmasq.conf" \
        "WIFI_INTERFACE=$SELECTED_IFACE" "DHCP_START=$DHCP_START" "DHCP_END=$DHCP_END" \
        "AP_IP=$AP_IP" "PORTAL_IP=$PORTAL_IP"
    render_template "$TEMPLATE_DIR/oxblood-ap-network.sh.in" "$tmp/oxblood-ap-network.sh" \
        "WIFI_INTERFACE=$SELECTED_IFACE" "AP_NETMASK=$AP_NETMASK" "AP_IP=$AP_IP" \
        "AP_CIDR=$AP_CIDR" "DHCP_START=$DHCP_START" "DHCP_END=$DHCP_END" \
        "VETH_HOST=$VETH_HOST" "VETH_BR=$VETH_BR" "VETH_IP=$VETH_IP" \
        "VETH_NETMASK=$VETH_NETMASK" "VPN_IP=$VPN_IP" "VPN_PORT=$VPN_PORT" \
        "PORTAL_IP=$PORTAL_IP" "PVE_BRIDGE=$PVE_BRIDGE" "VLAN_ID=$VLAN_ID"
    cp "$TEMPLATE_DIR/oxblood-ap-network.service" "$TEMPLATE_DIR/oxblood-ap-dnsmasq.service" \
        "$TEMPLATE_DIR/oxblood-ap-hostapd.service" "$tmp/"

    "${SSH[@]}" 'rm -rf /tmp/oxblood-ap-upload && mkdir -p /tmp/oxblood-ap-upload'
    "${SCP[@]}" "$tmp"/* "${SSH_TARGET}:/tmp/oxblood-ap-upload/"
    rm -rf "$tmp"
    trap - RETURN

    echo "[..]   installing AP files and starting services on ${PVE_HOST}"
    "${SSH[@]}" "bash -s -- '$SELECTED_IFACE'" <<'REMOTE'
set -euo pipefail
iface="$1"
install -d -m 755 /etc/oxblood-ap
install -m 600 /tmp/oxblood-ap-upload/hostapd.conf /etc/oxblood-ap/hostapd.conf
install -m 600 /tmp/oxblood-ap-upload/dnsmasq.conf /etc/oxblood-ap/dnsmasq.conf
install -m 700 /tmp/oxblood-ap-upload/oxblood-ap-network.sh /usr/local/sbin/oxblood-ap-network.sh
install -m 644 /tmp/oxblood-ap-upload/oxblood-ap-network.service /etc/systemd/system/oxblood-ap-network.service
install -m 644 /tmp/oxblood-ap-upload/oxblood-ap-dnsmasq.service /etc/systemd/system/oxblood-ap-dnsmasq.service
install -m 644 /tmp/oxblood-ap-upload/oxblood-ap-hostapd.service /etc/systemd/system/oxblood-ap-hostapd.service
rm -rf /tmp/oxblood-ap-upload
systemctl daemon-reload
systemctl enable oxblood-ap-network.service oxblood-ap-dnsmasq.service oxblood-ap-hostapd.service >/dev/null
systemctl stop oxblood-ap-hostapd.service oxblood-ap-dnsmasq.service 2>/dev/null || true
systemctl restart oxblood-ap-network.service
systemctl start oxblood-ap-dnsmasq.service oxblood-ap-hostapd.service
sleep 2
systemctl is-active --quiet oxblood-ap-network.service
systemctl is-active --quiet oxblood-ap-dnsmasq.service
systemctl is-active --quiet oxblood-ap-hostapd.service
for _ in $(seq 1 15); do
  if iw dev "$iface" info 2>/dev/null | grep -qE '^[[:space:]]*type AP[[:space:]]*$'; then
    break
  fi
  sleep 1
done
iw dev "$iface" info 2>/dev/null | grep -qE '^[[:space:]]*type AP[[:space:]]*$'
REMOTE

    if [ "$UPDATE_ENV" -eq 1 ]; then
        update_env_file "${AP_IP}:${VPN_PORT}"
    fi

    echo "Wi-Fi AP configured on ${SELECTED_IFACE}:"
    echo "  SSID:              ${SSID}"
    echo "  Passphrase:        ${PASSPHRASE}"
    echo "  AP gateway:        ${AP_IP}/${AP_NETMASK}"
    echo "  Portal:            http://oxblood:5000/app/ (resolves to ${PORTAL_IP})"
    echo "  OpenVPN endpoint:  ${AP_IP}:${VPN_PORT} (forwarded to ${VPN_IP}:${VPN_PORT})"
    if [ "$UPDATE_ENV" -eq 0 ]; then
        echo "  Set OXBLOOD_OPENVPN_ENDPOINT=${AP_IP}:${VPN_PORT}, OXBLOOD_WIFI_AP_SSID and OXBLOOD_WIFI_AP_PASSPHRASE"
        echo "  in deploy/.env (or rerun with --update-env)."
    fi
    cmd_check
}

cmd_down() {
    check_ssh
    echo "[..]   stopping Wi-Fi AP services on ${PVE_HOST}"
    "${SSH[@]}" 'bash -s -- '"$PURGE" <<'REMOTE'
set -u
purge="${1:-0}"
systemctl disable --now oxblood-ap-hostapd.service oxblood-ap-dnsmasq.service 2>/dev/null || true
systemctl stop oxblood-ap-hostapd.service oxblood-ap-dnsmasq.service 2>/dev/null || true
systemctl disable --now oxblood-ap-network.service 2>/dev/null || true
systemctl stop oxblood-ap-network.service 2>/dev/null || true
if [ "$purge" = "1" ]; then
  rm -rf /etc/oxblood-ap /usr/local/sbin/oxblood-ap-network.sh
  rm -f /etc/systemd/system/oxblood-ap-network.service \
        /etc/systemd/system/oxblood-ap-dnsmasq.service \
        /etc/systemd/system/oxblood-ap-hostapd.service
  systemctl daemon-reload
  echo "Removed AP config and systemd unit files."
fi
REMOTE
    if [ "$PURGE" -eq 1 ]; then
        echo "[DONE] Wi-Fi AP stopped/disabled; config and unit files removed"
    else
        echo "[DONE] Wi-Fi AP stopped/disabled"
    fi
}

case "$COMMAND" in
    check) cmd_check ;;
    setup) cmd_setup ;;
    down) cmd_down ;;
esac
