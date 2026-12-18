#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"
set -a
# shellcheck disable=SC1091
source ./.env
set +a

echo "Checking Drupal installation state..."
for attempt in $(seq 1 60); do
  count="$(docker compose exec -T investors-drupal sh -c 'mysql -h "$DRUPAL_DB_HOST" -P "$DRUPAL_DB_PORT" -u "$DRUPAL_DB_USER" -p"$DRUPAL_DB_PASSWORD" "$DRUPAL_DB_NAME" -N -B -e "SELECT COUNT(*) FROM users;"' 2>/dev/null | tr -d '\r' | awk 'NF{print $1}' | tail -1 || true)"
  if [[ "${count:-0}" =~ ^[1-9][0-9]*$ ]]; then
    echo "Drupal is installed (${count} user(s))."
    exit 0
  fi
  sleep 3
done

echo "Drupal did not finish automatic installation. Check: docker compose logs investors-drupal" >&2
exit 1
