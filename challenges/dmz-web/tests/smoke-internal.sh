#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"

set -a
# shellcheck disable=SC1091
source ./.env
set +a

INTERNAL_IP="${INTERNAL_IP:-10.30.40.40}"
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
fail=0

check_url() {
  local host="$1" port="$2" path="$3"
  local code
  code="$(curl -sk --max-time 20 --resolve "${host}:${port}:${INTERNAL_IP}" \
    -o /dev/null -w '%{http_code}' "https://${host}:${port}${path}" || true)"
  if [[ "${code}" =~ ^(200|301|302|303|307|308|401|403)$ ]]; then
    echo "PASS: ${host}:${port}${path} -> ${code}"
  else
    echo "FAIL: ${host}:${port}${path} -> ${code}"
    fail=1
  fi
}

check_url ${CHAT_HOST} ${CHAT_PORT} /api/v1/info
check_url ${WEBMIN_HOST} ${WEBMIN_PORT} /
check_url ${CACTI_HOST} ${CACTI_PORT} /

# Mock Drupal/WordPress checks are in smoke-public.sh; verify internal DNS names
# are not published on the public edge by checking compose bindings.
for svc_port in "edge-public ${CHAT_PORT}" "edge-public ${WEBMIN_PORT}" "edge-public ${CACTI_PORT}"; do
  set -- ${svc_port}
  if docker compose port "$1" "$2" 2>/dev/null | grep -q .; then
    echo "FAIL: $1 publishes $2"
    fail=1
  else
    echo "PASS: $1 does not publish $2"
  fi
done

exit "${fail}"
