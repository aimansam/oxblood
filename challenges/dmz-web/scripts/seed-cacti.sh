#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"

set -a
# shellcheck disable=SC1091
source ./.env
set +a

DB_USER="${CACTI_DB_USER:-cacti}"
DB_PASS="${CACTI_DB_PASSWORD:?CACTI_DB_PASSWORD required}"
DB_NAME="${CACTI_DB_NAME:-cacti}"
ADMIN_USER="${CACTI_ADMIN_USER:-admin}"
ADMIN_PASS="${CACTI_ADMIN_PASSWORD:?CACTI_ADMIN_PASSWORD required}"

CACTI_HOST="${CACTI_HOST:-nms.pantaidamai.lab}"
CACTI_PORT="${CACTI_PORT:-25991}"
CURL=(curl -sk --resolve "${CACTI_HOST}:${CACTI_PORT}:${INTERNAL_IP:-10.30.40.40}" --max-time 15)
echo "Waiting for Cacti web service..."
for attempt in $(seq 1 90); do
  if "${CURL[@]}" -fsS "https://${CACTI_HOST}:${CACTI_PORT}/" >/dev/null 2>&1; then
    break
  fi
  if [[ "${attempt}" -eq 90 ]]; then
    echo "Cacti did not become ready" >&2
    exit 1
  fi
  sleep 3
done

CACTI_VERSION_STATE="$(docker compose exec -T db-internal mysql -N -B -u"${DB_USER}" -p"${DB_PASS}" "${DB_NAME}" \
  -e "SELECT cacti FROM version LIMIT 1;" 2>/dev/null | tr -d '\r' | awk 'NF{print $1}' | tail -1 || true)"
if [[ -z "${CACTI_VERSION_STATE}" || "${CACTI_VERSION_STATE}" == "new_install" ]]; then
  echo "Running Cacti first-run CLI installer..."
  if ! timeout -k 5 240 docker compose exec -T nms-cacti php -q /var/www/html/cli/install_cacti.php \
      --install --accept-eula >/tmp/cacti-install.log 2>&1; then
    echo "ERROR: Cacti CLI installer failed or timed out; inspect /tmp/cacti-install.log" >&2
    tail -n 60 /tmp/cacti-install.log >&2 || true
    exit 1
  fi
else
  echo "Cacti already installed (version ${CACTI_VERSION_STATE}); skipping installer."
fi

echo "Setting seeded Cacti admin password..."
ADMIN_MD5="$(printf '%s' "${ADMIN_PASS}" | md5sum | awk '{print $1}')"
docker compose exec -T db-internal mysql -u"${DB_USER}" -p"${DB_PASS}" "${DB_NAME}" \
  -e "UPDATE user_auth SET username='${ADMIN_USER}', password='${ADMIN_MD5}' WHERE id=1;" >/dev/null

echo "Ensuring a local device and action=2 script-server poller item..."
HOST_COUNT="$(docker compose exec -T db-internal mysql -N -B -u"${DB_USER}" -p"${DB_PASS}" "${DB_NAME}" \
  -e "SELECT COUNT(*) FROM host;" 2>/dev/null | tr -d '\r' | awk 'NF{print $1}' | tail -1 || true)"
if [[ "${HOST_COUNT:-0}" == "0" ]]; then
  TEMPLATE_ID="$(docker compose exec -T db-internal mysql -N -B -u"${DB_USER}" -p"${DB_PASS}" "${DB_NAME}" \
    -e "SELECT id FROM host_template WHERE name LIKE '%Local Linux%' ORDER BY id LIMIT 1;" 2>/dev/null | tr -d '\r' | awk 'NF{print $1}' | head -1)"
  if [[ -n "${TEMPLATE_ID}" ]]; then
    docker compose exec -T nms-cacti php -q /var/www/html/cli/add_device.php \
      --description="nms-local" --ip="127.0.0.1" --template="${TEMPLATE_ID}" \
      --avail=none --poller=1 --site=0 || true
  fi
fi

ACTION_COUNT="$(docker compose exec -T db-internal mysql -N -B -u"${DB_USER}" -p"${DB_PASS}" "${DB_NAME}" \
  -e "SELECT COUNT(*) FROM poller_item WHERE action=2;" 2>/dev/null | tr -d '\r' | awk 'NF{print $1}' | tail -1 || true)"
if [[ "${ACTION_COUNT:-0}" == "0" ]]; then
  echo "Converting one seeded poller_item to script-server action=2 for the CMDI challenge..."
  docker compose exec -T db-internal mysql -u"${DB_USER}" -p"${DB_PASS}" "${DB_NAME}" \
    -e "UPDATE poller_item SET action=2 WHERE action<>2 ORDER BY local_data_id LIMIT 1;" >/dev/null
  ACTION_COUNT="$(docker compose exec -T db-internal mysql -N -B -u"${DB_USER}" -p"${DB_PASS}" "${DB_NAME}" \
    -e "SELECT COUNT(*) FROM poller_item WHERE action=2;" 2>/dev/null | tr -d '\r' | awk 'NF{print $1}' | tail -1 || true)"
fi

if [[ "${ACTION_COUNT:-0}" == "0" ]]; then
  echo "ERROR: no poller_item with action=2 found; CVE-2022-46169 requires one." >&2
  exit 1
else
  echo "Cacti poller_item action=2 seed present (${ACTION_COUNT})."
fi
