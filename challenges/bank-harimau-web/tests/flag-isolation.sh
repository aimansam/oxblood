#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"
set -a
# shellcheck disable=SC1091
source ./.env
set +a
fail=0
for svc in sqli traversal xss cmdi; do
  cid="$(docker compose ps -q "${svc}" 2>/dev/null || true)"
  [[ -z "${cid}" ]] && continue
  mounts="$(docker inspect -f '{{range .Mounts}}{{.Destination}} {{end}}' "${cid}")"
  if [[ "${svc}" == "cmdi" ]]; then
    [[ "${mounts}" == *"/var/run/docker.sock"* ]] && echo "PASS: cmdi has Docker socket" || { echo "FAIL: cmdi missing socket"; fail=1; }
  else
    [[ "${mounts}" != *"/var/run/docker.sock"* ]] && echo "PASS: ${svc} has no Docker socket" || { echo "FAIL: ${svc} has Docker socket"; fail=1; }
  fi
  if docker exec "${cid}" test -e /root/root.txt 2>/dev/null; then
    echo "FAIL: root.txt exists in ${svc}"; fail=1
  else
    echo "PASS: root.txt not in ${svc}"
  fi
done
exit "${fail}"
