#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"
set -a
# shellcheck disable=SC1091
source ./.env
set +a
PUBLIC_IP="${PUBLIC_IP:-10.30.10.40}"
INTERNAL_IP="${INTERNAL_IP:-10.30.40.40}"
CMDI_PORT="${CMDI_PORT:-31443}"
SQLI_PORT="${SQLI_PORT:-31444}"
TRAVERSAL_PORT="${TRAVERSAL_PORT:-31445}"
XSS_PORT="${XSS_PORT:-31446}"
fail=0
pass() { printf 'PASS: %s\n' "$*"; }
warn() { printf 'WARN: %s\n' "$*"; }
failmsg() { printf 'FAIL: %s\n' "$*"; fail=1; }
echo "== Compose =="
docker compose config >/dev/null 2>&1 && pass "compose config valid" || failmsg "compose config invalid"
echo "== Port bindings =="
for mapping in "edge-public ${CMDI_PORT} ${PUBLIC_IP}" "edge-public ${SQLI_PORT} ${PUBLIC_IP}" \
               "edge-public ${TRAVERSAL_PORT} ${PUBLIC_IP}" "edge-public ${XSS_PORT} ${PUBLIC_IP}"; do
  set -- ${mapping}; svc="$1"; port="$2"; ip="$3"
  bound="$(docker compose port "${svc}" "${port}" 2>/dev/null || true)"
  if [[ "${bound}" == "${ip}:${port}" ]]; then pass "${svc} ${port} bound to ${bound}"; else failmsg "${svc} ${port} expected ${ip}:${port}, got '${bound}'"; fi
done
echo "== DNS =="
if command -v dig >/dev/null 2>&1; then
  for host in network portal files news; do
    name="${host}.bankharimau.lab"
    pub="$(dig +short @"${PUBLIC_IP}" "${name}" 2>/dev/null | head -1 || true)"
    [[ "${pub}" == "${PUBLIC_IP}" ]] && pass "public DNS ${name} -> ${pub}" || failmsg "public DNS ${name} -> '${pub}'"
  done
  unknown="$(dig +short @"${PUBLIC_IP}" unknown.bankharimau.lab 2>/dev/null | head -1 || true)"
  [[ -z "${unknown}" ]] && pass "unknown name NXDOMAIN" || failmsg "unknown name resolved -> '${unknown}'"
else
  warn "dig not installed; skipping DNS checks"
fi
echo "== HTTPS endpoints =="
check_url() {
  local host="$1" port="$2" code
  code="$(curl -sk --max-time 10 --resolve "${host}:${port}:${PUBLIC_IP}" -o /dev/null -w '%{http_code}' "https://${host}:${port}/" || true)"
  if [[ "${code}" =~ ^(200|301|302|303|307|308|401|403)$ ]]; then pass "${host}:${port} responds (${code})"; else failmsg "${host}:${port} unexpected HTTP '${code}'"; fi
}
check_url network.bankharimau.lab "${CMDI_PORT}"
check_url portal.bankharimau.lab "${SQLI_PORT}"
check_url files.bankharimau.lab "${TRAVERSAL_PORT}"
check_url news.bankharimau.lab "${XSS_PORT}"
echo "== SQLi non-useful data =="
for pattern in 'FLAG{' 'svc_app' 'AppSvc@2024!' 'dc01.oxblood.lab'; do
  if docker compose exec -T sqli-db mysql -uroot -p"${MYSQL_ROOT_PASSWORD}" -N -B -e "USE meridian; SELECT COUNT(*) FROM internal_memos WHERE content LIKE '%${pattern}%';" 2>/dev/null | tr -d '\r' | grep -q '^0$'; then
    pass "SQLi DB does not contain ${pattern}"
  else
    failmsg "SQLi DB contains or could not check ${pattern}"
  fi
done
echo "== Docker socket / flag isolation =="
for svc in sqli traversal xss cmdi; do
  cid="$(docker compose ps -q "${svc}" 2>/dev/null || true)"
  [[ -z "${cid}" ]] && { warn "${svc} container not found"; continue; }
  mounts="$(docker inspect -f '{{range .Mounts}}{{.Destination}} {{end}}' "${cid}")"
  if [[ "${svc}" == "cmdi" ]]; then
    [[ "${mounts}" == *"/var/run/docker.sock"* ]] && pass "CMDI has Docker socket" || failmsg "CMDI missing Docker socket"
  else
    [[ "${mounts}" != *"/var/run/docker.sock"* ]] && pass "${svc} has no Docker socket" || failmsg "${svc} unexpectedly has Docker socket"
  fi
done
for cid in $(docker compose ps -q); do
  name="$(docker inspect -f '{{.Name}}' "${cid}" | sed 's#^/##')"
  if docker exec "${cid}" test -e /root/root.txt 2>/dev/null; then
    failmsg "root.txt found inside container ${name}"
  fi
done
echo "Verification completed."
exit "${fail}"
