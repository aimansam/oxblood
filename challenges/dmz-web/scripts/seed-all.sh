#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"

COMPOSE_FILE="${COMPOSE_FILE:-compose.yaml}"
export COMPOSE_FILE

if [[ ! -f .env ]]; then
  echo "WARNING: .env missing; copying .env.example for this lab run." >&2
  cp .env.example .env
fi

# shellcheck disable=SC1091
set -a; source ./.env; set +a

echo "== Ensuring TLS material =="
./scripts/gen-certs.sh

echo "== Seed 1/4: WordPress careers =="
./scripts/seed-wordpress.sh

echo "== Seed 2/4: Drupal investors =="
./scripts/seed-drupal.sh

echo "== Seed 3/4: Rocket.Chat internal chat =="
./scripts/seed-rocketchat.sh

echo "== Seed 4/4: Cacti NMS =="
./scripts/seed-cacti.sh

echo "== Verification =="
./scripts/verify.sh

echo "All DMZ web seed steps completed."
