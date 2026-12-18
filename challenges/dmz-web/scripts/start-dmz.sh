#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"

COMPOSE_FILE="${COMPOSE_FILE:-compose.registry.yaml}"
export COMPOSE_FILE

if [[ ! -f .env ]]; then
  echo "ERROR: .env is required (scenario/baseline values)" >&2
  exit 1
fi

mapfile -t images < <(docker compose -f "${COMPOSE_FILE}" config --images | sort -u)
for image in "${images[@]}"; do
  [[ -z "${image}" ]] && continue
  if ! docker image inspect "${image}" >/dev/null 2>&1; then
    echo "ERROR: required image missing: ${image}" >&2
    echo "This start path is pull-never/no-build. Restore the preloaded template/baseline." >&2
    exit 1
  fi
done

docker compose -f "${COMPOSE_FILE}" up -d --pull never --no-build
echo "DMZ web stack started from preloaded images (no build, no pull, no seed)."
