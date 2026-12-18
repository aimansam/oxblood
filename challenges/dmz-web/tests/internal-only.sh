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
check() { printf '%s %s\n' "$1" "$2"; [[ "$1" == "PASS:" ]] || fail=1; }

# Interface-bound published ports.
while read -r svc port ip; do
  bound="$(docker compose port "${svc}" "${port}" 2>/dev/null || true)"
  if [[ "${bound}" == "${ip}:${port}" ]]; then
    check "PASS:" "${svc}:${port} -> ${bound}"
  else
    check "FAIL:" "${svc}:${port} expected ${ip}:${port}, got '${bound}'"
  fi
done <<EOF
edge-public ${CAREERS_PORT} ${PUBLIC_IP}
edge-public ${INVESTORS_PORT} ${PUBLIC_IP}
edge-internal ${CHAT_PORT} ${INTERNAL_IP}
edge-internal ${WEBMIN_PORT} ${INTERNAL_IP}
edge-internal ${CACTI_PORT} ${INTERNAL_IP}
EOF

# No internal app port should be published on the public IP.
for port in ${CHAT_PORT} ${WEBMIN_PORT} ${CACTI_PORT}; do
  if docker compose port edge-public "${port}" 2>/dev/null | grep -q .; then
    check "FAIL:" "internal port ${port} published by public edge"
  else
    check "PASS:" "internal port ${port} not published by public edge"
  fi
done

if command -v dig >/dev/null 2>&1; then
  for name in ${CHAT_HOST} ${WEBMIN_HOST} ${CACTI_HOST}; do
    ans="$(dig +short @"${PUBLIC_IP}" "${name}" 2>/dev/null | head -1 || true)"
    if [[ -z "${ans}" ]]; then
      check "PASS:" "public DNS hides ${name}"
    else
      check "FAIL:" "public DNS resolved ${name} -> ${ans}"
    fi
  done
  for name in ${CAREERS_HOST} ${INVESTORS_HOST}; do
    ans="$(dig +short @"${PUBLIC_IP}" "${name}" 2>/dev/null | head -1 || true)"
    if [[ "${ans}" == "${PUBLIC_IP}" ]]; then
      check "PASS:" "public DNS ${name} -> ${ans}"
    else
      check "FAIL:" "public DNS ${name} -> '${ans}'"
    fi
  done
else
  echo "SKIP: dig not installed"
fi

exit "${fail}"
