#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"
COMPOSE_FILE="${COMPOSE_FILE:-compose.yaml}"
export COMPOSE_FILE
if [[ ! -f .env ]]; then
  echo "ERROR: .env is required for bank web baseline seeding" >&2
  exit 1
fi
set -a
# shellcheck disable=SC1091
source ./.env
set +a
PUBLIC_IP="${PUBLIC_IP:-10.30.10.40}"
CMDI_PORT="${CMDI_PORT:-31443}"
SQLI_PORT="${SQLI_PORT:-31444}"
TRAVERSAL_PORT="${TRAVERSAL_PORT:-31445}"
XSS_PORT="${XSS_PORT:-31446}"
wait_url() {
  local host="$1" port="$2" path="$3" label="$4"
  local attempt code
  for attempt in $(seq 1 120); do
    code="$(curl -sk --max-time 10 --resolve "${host}:${port}:${PUBLIC_IP}" \
      -o /dev/null -w '%{http_code}' "https://${host}:${port}${path}" || true)"
    if [[ "${code}" =~ ^(200|301|302|303|307|308|401|403)$ ]]; then
      echo "READY: ${label} (${code})"
      return 0
    fi
    sleep 2
  done
  echo "ERROR: ${label} did not become ready" >&2
  return 1
}
wait_url network.bankharimau.lab "${CMDI_PORT}" / "CMDI"
wait_url portal.bankharimau.lab "${SQLI_PORT}" / "SQLi"
wait_url files.bankharimau.lab "${TRAVERSAL_PORT}" / "Traversal"
wait_url news.bankharimau.lab "${XSS_PORT}" / "XSS"
# Ensure MariaDB's docker-entrypoint init script has finished and the SQLi schema exists.
db_ready=0
for attempt in $(seq 1 120); do
  if docker compose exec -T sqli-db mysql -uroot -p"${MYSQL_ROOT_PASSWORD}" -N -B -e "USE meridian; SELECT COUNT(*) FROM internal_memos;" >/dev/null 2>&1; then
    db_ready=1
    break
  fi
  sleep 2
done
if [[ "${db_ready}" != "1" ]]; then
  echo "ERROR: SQLi database schema did not initialize in time" >&2
  exit 1
fi
./scripts/verify.sh
