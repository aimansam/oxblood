#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"

COMPOSE_FILE="${COMPOSE_FILE:-compose.registry.yaml}"
export COMPOSE_FILE

if [[ ! -f .env ]]; then
  cp .env.example .env
  echo "Created .env from .env.example for baseline provisioning."
fi

# shellcheck disable=SC1091
set -a; source ./.env; set +a

echo "== Checking preloaded images (must not build or pull) =="
mapfile -t images < <(docker compose -f "${COMPOSE_FILE}" config --images | sort -u)
for image in "${images[@]}"; do
  if [[ -z "${image}" ]]; then
    continue
  fi
  if ! docker image inspect "${image}" >/dev/null 2>&1; then
    echo "ERROR: required image is not preloaded: ${image}" >&2
    echo "Build/pull images into the clean template first; baseline creation never builds." >&2
    exit 1
  fi
done
echo "All ${#images[@]} runtime images are preloaded."

echo "== Generating TLS material =="
./scripts/gen-certs.sh

echo "== Starting stack from preloaded images =="
docker compose -f "${COMPOSE_FILE}" up -d --pull never --no-build

echo "== Seeding applications =="
COMPOSE_FILE="${COMPOSE_FILE}" ./scripts/seed-all.sh

echo "== Stopping stack cleanly for baseline snapshot =="
docker compose -f "${COMPOSE_FILE}" stop
sync

echo "Baseline is seeded and stopped. Snapshot this VM now as the scenario baseline."
echo "The host flag is intentionally not created by this script; OxBlood runner handles it."
