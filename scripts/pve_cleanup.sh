#!/usr/bin/env bash
# Clean OxBlood PVE setup artifacts (templates, uploads, baselines, bake leftovers).
# Usage: scripts/pve_cleanup.sh [--dry-run] [--yes] [--scenario NAME] ...
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONTAINER="${OXBLOOD_API_CONTAINER:-oxblood-api}"

if ! command -v docker >/dev/null 2>&1; then
    echo "error: docker is not installed or not in PATH" >&2
    exit 2
fi
if ! docker ps --format '{{.Names}}' | grep -qx "$CONTAINER"; then
    echo "error: container '$CONTAINER' is not running" >&2
    echo "       start it with: docker compose -f deploy/docker-compose.yml up -d" >&2
    exit 2
fi

if [ -t 0 ]; then
    exec docker exec -it "$CONTAINER" python /workdir/tools/pve_cleanup.py "$@"
else
    exec docker exec -i "$CONTAINER" python /workdir/tools/pve_cleanup.py "$@"
fi
