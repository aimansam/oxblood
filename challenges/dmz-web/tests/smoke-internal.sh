#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"

set -a
# shellcheck disable=SC1091
source ./.env
set +a

INTERNAL_IP="${INTERNAL_IP:-10.30.40.40}"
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

check_url chat.bankharimau.lab 16373 /api/v1/info
check_url itadmin.bankharimau.lab 30251 /
check_url nms.bankharimau.lab 25991 /

# Mock Drupal/WordPress checks are in smoke-public.sh; verify internal DNS names
# are not published on the public edge by checking compose bindings.
for svc_port in "edge-public 16373" "edge-public 30251" "edge-public 25991"; do
  set -- ${svc_port}
  if docker compose port "$1" "$2" 2>/dev/null | grep -q .; then
    echo "FAIL: $1 publishes $2"
    fail=1
  else
    echo "PASS: $1 does not publish $2"
  fi
done

exit "${fail}"
