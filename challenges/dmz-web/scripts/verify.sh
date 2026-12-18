#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"

set -a
# shellcheck disable=SC1091
source ./.env
set +a

PUBLIC_IP="${PUBLIC_IP:-10.30.10.40}"
WEB_DOMAIN="${WEB_DOMAIN:-pantaidamai.lab}"
CAREERS_HOST="${CAREERS_HOST:-careers.${WEB_DOMAIN}}"
INVESTORS_HOST="${INVESTORS_HOST:-investors.${WEB_DOMAIN}}"
CHAT_HOST="${CHAT_HOST:-chat.${WEB_DOMAIN}}"
WEBMIN_HOST="${WEBMIN_HOST:-itadmin.${WEB_DOMAIN}}"
CACTI_HOST="${CACTI_HOST:-nms.${WEB_DOMAIN}}"
CAREERS_PORT="${CAREERS_PORT:-17321}"
INVESTORS_PORT="${INVESTORS_PORT:-24683}"
CHAT_PORT="${CHAT_PORT:-16373}"
WEBMIN_PORT="${WEBMIN_PORT:-30251}"
CACTI_PORT="${CACTI_PORT:-25991}"
INTERNAL_IP="${INTERNAL_IP:-10.30.40.40}"
fail=0
pass() { printf 'PASS: %s\n' "$*"; }
warn() { printf 'WARN: %s\n' "$*"; }
failmsg() { printf 'FAIL: %s\n' "$*"; fail=1; }

echo "== Compose =="
if docker compose config >/dev/null 2>&1; then pass "compose config valid"; else failmsg "compose config invalid"; fi

echo "== Containers =="
docker compose ps

echo "== Port bindings =="
for mapping in "edge-public ${CAREERS_PORT} ${PUBLIC_IP}" "edge-public ${INVESTORS_PORT} ${PUBLIC_IP}" \
               "edge-internal ${CHAT_PORT} ${INTERNAL_IP}" "edge-internal ${WEBMIN_PORT} ${INTERNAL_IP}" \
               "edge-internal ${CACTI_PORT} ${INTERNAL_IP}"; do
  set -- ${mapping}
  svc="$1"; port="$2"; ip="$3"
  bound="$(docker compose port "${svc}" "${port}" 2>/dev/null || true)"
  if [[ "${bound}" == "${ip}:${port}" ]]; then
    pass "${svc} ${port} bound to ${bound}"
  else
    failmsg "${svc} ${port} expected ${ip}:${port}, got '${bound}'"
  fi
done

echo "== DNS split-horizon =="
if command -v dig >/dev/null 2>&1; then
  pub_careers="$(dig +short @"${PUBLIC_IP}" ${CAREERS_HOST} 2>/dev/null | head -1 || true)"
  pub_chat="$(dig +short @"${PUBLIC_IP}" ${CHAT_HOST} 2>/dev/null | head -1 || true)"
  int_chat="$(dig +short @"${INTERNAL_IP}" ${CHAT_HOST} 2>/dev/null | head -1 || true)"
  [[ "${pub_careers}" == "${PUBLIC_IP}" ]] && pass "public DNS careers -> ${pub_careers}" || failmsg "public DNS careers -> '${pub_careers}'"
  [[ -z "${pub_chat}" ]] && pass "public DNS internal name NXDOMAIN" || failmsg "public DNS resolved internal chat -> '${pub_chat}'"
  [[ "${int_chat}" == "${INTERNAL_IP}" ]] && pass "internal DNS chat -> ${int_chat}" || failmsg "internal DNS chat -> '${int_chat}'"
else
  warn "dig not installed; skipping DNS checks"
fi

echo "== HTTPS endpoints =="
check_url() {
  local host="$1" port="$2" ip="$3"
  local code
  code="$(curl -sk --max-time 15 --resolve "${host}:${port}:${ip}" -o /dev/null -w '%{http_code}' "https://${host}:${port}/" || true)"
  if [[ "${code}" =~ ^(200|301|302|303|307|308|401|403)$ ]]; then
    pass "${host}:${port} responds (${code})"
  else
    failmsg "${host}:${port} unexpected HTTP '${code}'"
  fi
}
check_url ${CAREERS_HOST} ${CAREERS_PORT} "${PUBLIC_IP}"
check_url ${INVESTORS_HOST} ${INVESTORS_PORT} "${PUBLIC_IP}"
check_url ${CHAT_HOST} ${CHAT_PORT} "${INTERNAL_IP}"
check_url ${WEBMIN_HOST} ${WEBMIN_PORT} "${INTERNAL_IP}"
check_url ${CACTI_HOST} ${CACTI_PORT} "${INTERNAL_IP}"

echo "== Docker socket isolation =="
for svc in careers-wordpress investors-drupal chat-rocketchat nms-cacti itadmin-webmin; do
  cid="$(docker compose ps -q "${svc}" 2>/dev/null || true)"
  if [[ -z "${cid}" ]]; then
    warn "${svc} container not found"
    continue
  fi
  mounts="$(docker inspect -f '{{range .Mounts}}{{.Destination}} {{end}}' "${cid}")"
  if [[ "${svc}" == "itadmin-webmin" ]]; then
    [[ "${mounts}" == *"/var/run/docker.sock"* ]] && pass "Webmin has Docker socket" || failmsg "Webmin missing Docker socket"
  else
    [[ "${mounts}" != *"/var/run/docker.sock"* ]] && pass "${svc} has no Docker socket" || failmsg "${svc} unexpectedly has Docker socket"
  fi
  if [[ "${mounts}" == *"/opt/oxblood"* ]]; then
    failmsg "${svc} has host /opt/oxblood mount"
  else
    pass "${svc} has no /opt/oxblood mount"
  fi
done

echo "== Flag isolation =="
for cid in $(docker compose ps -q); do
  env_dump="$(docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "${cid}")"
  if grep -q 'FLAG{' <<<"${env_dump}"; then
    failmsg "flag-like value found in container env for ${cid}"
  fi
done
pass "no FLAG{...} value in container environment"

echo
if [[ "${fail}" -eq 0 ]]; then
  echo "Verification completed with no failures."
else
  echo "Verification completed with failures." >&2
  exit 1
fi
