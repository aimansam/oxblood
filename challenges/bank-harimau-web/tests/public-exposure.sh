#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"
set -a
# shellcheck disable=SC1091
source ./.env
set +a
PUBLIC_IP="${PUBLIC_IP:-10.30.10.40}"
fail=0
check() {
  local host="$1" port="$2" code
  code="$(curl -sk --max-time 10 --resolve "${host}:${port}:${PUBLIC_IP}" -o /dev/null -w '%{http_code}' "https://${host}:${port}/" || true)"
  if [[ "${code}" =~ ^(200|301|302|303|307|308|401|403)$ ]]; then echo "PASS: ${host}:${port} -> ${code}"; else echo "FAIL: ${host}:${port} -> ${code}"; fail=1; fi
}
check network.bankharimau.lab "${CMDI_PORT:-31443}"
check portal.bankharimau.lab "${SQLI_PORT:-31444}"
check files.bankharimau.lab "${TRAVERSAL_PORT:-31445}"
check news.bankharimau.lab "${XSS_PORT:-31446}"
exit "${fail}"
