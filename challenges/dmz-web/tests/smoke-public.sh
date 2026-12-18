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

http_code() {
  local host="$1" port="$2" path="$3"
  curl -sk --max-time 20 --resolve "${host}:${port}:${PUBLIC_IP}" \
    -o /dev/null -w '%{http_code}' "https://${host}:${port}${path}" || true
}

careers_code="$(http_code careers.bankharimau.lab 17321 /)"
[[ "${careers_code}" =~ ^(200|301|302)$ ]] && echo "PASS: careers homepage ${careers_code}" || { echo "FAIL: careers homepage ${careers_code}"; fail=1; }

connector_code="$(http_code careers.bankharimau.lab 17321 /wp-content/plugins/wp-file-manager/lib/php/connector.minimal.php)"
if [[ "${connector_code}" != "404" && "${connector_code}" != "000" ]]; then
  echo "PASS: WP File Manager connector reachable (${connector_code})"
else
  echo "FAIL: WP File Manager connector not reachable (${connector_code})"
  fail=1
fi

investors_code="$(http_code investors.bankharimau.lab 24683 /)"
[[ "${investors_code}" =~ ^(200|301|302)$ ]] && echo "PASS: investors homepage ${investors_code}" || { echo "FAIL: investors homepage ${investors_code}"; fail=1; }

# Unknown hostname on a public port must return 404.
unknown_code="$(curl -sk --max-time 15 --resolve "unknown.bankharimau.lab:17321:${PUBLIC_IP}" \
  -o /dev/null -w '%{http_code}' 'https://unknown.bankharimau.lab:17321/' || true)"
[[ "${unknown_code}" == "404" ]] && echo "PASS: unknown host returns 404" || { echo "FAIL: unknown host returned ${unknown_code}"; fail=1; }

exit "${fail}"
