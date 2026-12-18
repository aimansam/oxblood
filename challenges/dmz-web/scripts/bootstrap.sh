#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"

if [[ ! -f .env ]]; then
  cp .env.example .env
  echo "Created .env from .env.example; review credentials before shared use."
fi

if ! command -v docker >/dev/null 2>&1; then
  echo "docker is required" >&2
  exit 1
fi

./scripts/gen-certs.sh

echo "Validating compose configuration..."
docker compose config >/dev/null

echo "Building and starting DMZ web stack..."
docker compose up -d --build

echo
echo "Stack started. Next steps:"
echo "  1. Wait for containers to become healthy: docker compose ps"
echo "  2. Seed WordPress: ./scripts/seed-wordpress.sh"
echo "  3. Complete/verify Rocket.Chat setup then run: ./scripts/seed-rocketchat.sh"
echo "  4. Complete/verify Cacti setup then run: ./scripts/seed-cacti.sh"
echo "  5. Run verification: ./scripts/verify.sh"
echo
echo "No live DMZ environment was modified by this script."
