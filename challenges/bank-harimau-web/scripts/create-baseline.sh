#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"
COMPOSE_FILE="${COMPOSE_FILE:-compose.registry.yaml}"
export COMPOSE_FILE
if [[ ! -f .env ]]; then cp .env.example .env; echo "Created .env from .env.example for local baseline testing" >&2; fi
set -a
# shellcheck disable=SC1091
source ./.env
set +a
mapfile -t images < <(docker compose -f "${COMPOSE_FILE}" config --images | sort -u)
for image in "${images[@]}"; do
  [[ -z "${image}" ]] && continue
  docker image inspect "${image}" >/dev/null 2>&1 || { echo "ERROR: required image missing: ${image}" >&2; exit 1; }
done
./scripts/gen-certs.sh
docker compose -f "${COMPOSE_FILE}" up -d --pull never --no-build
./scripts/seed-all.sh
docker compose -f "${COMPOSE_FILE}" stop
sync
echo "Baseline seeded and stopped."
