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
edge-public 17321 ${PUBLIC_IP}
edge-public 24683 ${PUBLIC_IP}
edge-internal 16373 ${INTERNAL_IP}
edge-internal 30251 ${INTERNAL_IP}
edge-internal 25991 ${INTERNAL_IP}
EOF

# No internal app port should be published on the public IP.
for port in 16373 30251 25991; do
  if docker compose port edge-public "${port}" 2>/dev/null | grep -q .; then
    check "FAIL:" "internal port ${port} published by public edge"
  else
    check "PASS:" "internal port ${port} not published by public edge"
  fi
done

if command -v dig >/dev/null 2>&1; then
  for name in chat.bankharimau.lab itadmin.bankharimau.lab nms.bankharimau.lab; do
    ans="$(dig +short @"${PUBLIC_IP}" "${name}" 2>/dev/null | head -1 || true)"
    if [[ -z "${ans}" ]]; then
      check "PASS:" "public DNS hides ${name}"
    else
      check "FAIL:" "public DNS resolved ${name} -> ${ans}"
    fi
  done
  for name in careers.bankharimau.lab investors.bankharimau.lab; do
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
