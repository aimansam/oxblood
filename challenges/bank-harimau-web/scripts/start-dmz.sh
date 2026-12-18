#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"
COMPOSE_FILE="${COMPOSE_FILE:-compose.registry.yaml}"
export COMPOSE_FILE
[[ -f .env ]] || { echo "ERROR: .env is required" >&2; exit 1; }
mapfile -t images < <(docker compose -f "${COMPOSE_FILE}" config --images | sort -u)
for image in "${images[@]}"; do
  [[ -z "${image}" ]] && continue
  docker image inspect "${image}" >/dev/null 2>&1 || { echo "ERROR: required image missing: ${image}" >&2; exit 1; }
done
docker compose -f "${COMPOSE_FILE}" up -d --pull never --no-build
echo "Bank Harimau web stack started from preloaded images."
