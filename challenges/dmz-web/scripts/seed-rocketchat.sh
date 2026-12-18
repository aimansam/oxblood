#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"

set -a
# shellcheck disable=SC1091
source ./.env
set +a

CHAT_HOST="${CHAT_HOST:-chat.pantaidamai.lab}"
CHAT_PORT="${CHAT_PORT:-16373}"
CHAT_IP="${INTERNAL_IP:-10.30.40.40}"
BASE_URL="https://${CHAT_HOST}:${CHAT_PORT}"

CURL=(curl -sk --resolve "${CHAT_HOST}:${CHAT_PORT}:${CHAT_IP}" --max-time 15)

echo "Waiting for Rocket.Chat at ${BASE_URL}..."
for attempt in $(seq 1 90); do
  if "${CURL[@]}" -fsS "${BASE_URL}/api/v1/info" 2>/dev/null | grep -q '"success":true'; then
    break
  fi
  if [[ "${attempt}" -eq 90 ]]; then
    echo "Rocket.Chat did not become ready" >&2
    exit 1
  fi
  sleep 3
done

register_payload="$(python3 - <<PY
import json
print(json.dumps({
    "username": "${ROCKETCHAT_ADMIN_USER:-itadmin}",
    "email": "${ROCKETCHAT_ADMIN_EMAIL:-itadmin@pantaidamai.lab}",
    "pass": "${ROCKETCHAT_ADMIN_PASSWORD}",
    "name": "IT Admin",
}))
PY
)"

echo "Registering/ensuring Rocket.Chat admin account..."
"${CURL[@]}" -sS -X POST -H 'Content-Type: application/json' \
  -d "${register_payload}" "${BASE_URL}/api/v1/users.register" >/tmp/rocketchat-register.json || true

# Ensure the account has admin + user roles and verified email for API login.
docker compose exec -T mongo mongo rocketchat --quiet --eval \
  "db.users.updateOne({username: '${ROCKETCHAT_ADMIN_USER:-itadmin}'}, {\$set: {roles: ['admin', 'user'], emailVerified: true, active: true}})" >/dev/null

login_payload="$(python3 - <<PY
import json
print(json.dumps({
    "user": "${ROCKETCHAT_ADMIN_USER:-itadmin}",
    "password": "${ROCKETCHAT_ADMIN_PASSWORD}",
}))
PY
)"

login_response_file="$(mktemp)"
if ! "${CURL[@]}" -fsS -X POST -H 'Content-Type: application/json' \
    -d "${login_payload}" "${BASE_URL}/api/v1/login" >"${login_response_file}"; then
  echo "ERROR: Rocket.Chat login failed. Check first-run setup/wizard state:" >&2
  cat "${login_response_file}" >&2 || true
  echo >&2
  rm -f "${login_response_file}"
  exit 1
fi
AUTH_TOKEN="$(python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["data"]["authToken"])' <"${login_response_file}")"
USER_ID="$(python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["data"]["userId"])' <"${login_response_file}")"
rm -f "${login_response_file}"

message="$(python3 - <<PY
import json
text = (
    "Webmin: https://${WEBMIN_HOST:-itadmin.pantaidamai.lab}:${WEBMIN_PORT:-30251}\\n"
    "webmin admin: ${WEBMIN_ADMIN_USER:-root} / ${WEBMIN_ADMIN_PASSWORD}\\n"
    "Use the internal admin console for the NMS maintenance window."
)
print(json.dumps({"roomId": "${ROCKETCHAT_CHAT_ROOM:-GENERAL}", "text": text}))
PY
)"

ROOM_ID="${ROCKETCHAT_CHAT_ROOM:-GENERAL}"
existing_history="$("${CURL[@]}" -fsS -G \
  -H "X-Auth-Token: ${AUTH_TOKEN}" \
  -H "X-User-Id: ${USER_ID}" \
  --data-urlencode "roomId=${ROOM_ID}" \
  --data-urlencode "count=50" \
  "${BASE_URL}/api/v1/channels.history" 2>/dev/null || true)"
if grep -q "Webmin: https://${WEBMIN_HOST:-itadmin.pantaidamai.lab}:${WEBMIN_PORT:-30251}" <<<"${existing_history}"; then
  echo "Rocket.Chat already contains the seeded Webmin credential message."
else
  echo "Posting seeded IT/admin message into ${ROOM_ID}..."
  "${CURL[@]}" -fsS -X POST \
    -H 'Content-Type: application/json' \
    -H "X-Auth-Token: ${AUTH_TOKEN}" \
    -H "X-User-Id: ${USER_ID}" \
    -d "${message}" "${BASE_URL}/api/v1/chat.postMessage" >/dev/null
  echo "Rocket.Chat seeded with Webmin credential message."
fi
