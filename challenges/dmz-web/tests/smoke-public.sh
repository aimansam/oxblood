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
fail=0

http_code() {
  local host="$1" port="$2" path="$3"
  curl -sk --max-time 20 --resolve "${host}:${port}:${PUBLIC_IP}" \
    -o /dev/null -w '%{http_code}' "https://${host}:${port}${path}" || true
}

careers_code="$(http_code ${CAREERS_HOST} ${CAREERS_PORT} /)"
[[ "${careers_code}" =~ ^(200|301|302)$ ]] && echo "PASS: careers homepage ${careers_code}" || { echo "FAIL: careers homepage ${careers_code}"; fail=1; }

connector_code="$(http_code ${CAREERS_HOST} ${CAREERS_PORT} /wp-content/plugins/wp-file-manager/lib/php/connector.minimal.php)"
if [[ "${connector_code}" != "404" && "${connector_code}" != "000" ]]; then
  echo "PASS: WP File Manager connector reachable (${connector_code})"
else
  echo "FAIL: WP File Manager connector not reachable (${connector_code})"
  fail=1
fi

investors_code="$(http_code ${INVESTORS_HOST} ${INVESTORS_PORT} /)"
[[ "${investors_code}" =~ ^(200|301|302)$ ]] && echo "PASS: investors homepage ${investors_code}" || { echo "FAIL: investors homepage ${investors_code}"; fail=1; }

# Unknown hostname on a public port must return 404.
unknown_code="$(curl -sk --max-time 15 --resolve "unknown.${WEB_DOMAIN}:17321:${PUBLIC_IP}" \
  -o /dev/null -w '%{http_code}' 'https://unknown.${WEB_DOMAIN}:17321/' || true)"
[[ "${unknown_code}" == "404" ]] && echo "PASS: unknown host returns 404" || { echo "FAIL: unknown host returned ${unknown_code}"; fail=1; }

exit "${fail}"
