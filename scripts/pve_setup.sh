#!/usr/bin/env bash
# Run tools/pve_setup.py inside the oxblood-api container.
# Usage: scripts/pve_setup.sh [setup|check|bake|verify|sync|baselines|ensure|control|ap] [options]
# With no arguments it runs the guided interactive `setup` flow.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
CONTAINER="${OXBLOOD_API_CONTAINER:-oxblood-api}"

# Host-level Wi-Fi AP provisioning runs over SSH on the PVE host and does not
# need the API container.
if [ "${1:-}" = "ap" ]; then
    shift
    exec bash "$SCRIPT_DIR/pve_ap.sh" "$@"
fi

if ! command -v docker >/dev/null 2>&1; then
    echo "error: docker is not installed or not in PATH" >&2
    exit 2
fi
if ! docker ps --format '{{.Names}}' | grep -qx "$CONTAINER"; then
    echo "error: container '$CONTAINER' is not running" >&2
    echo "       start it with: docker compose -f deploy/docker-compose.yml up -d" >&2
    exit 2
fi

if [ "$#" -eq 0 ]; then
    set -- setup
fi
if [ "${1:-}" = "control" ]; then
    shift
    if [ -t 0 ]; then
        exec docker exec -it "$CONTAINER" python /workdir/tools/pve_control.py "$@"
    else
        exec docker exec -i "$CONTAINER" python /workdir/tools/pve_control.py "$@"
    fi
fi

if [ -t 0 ]; then
    exec docker exec -it "$CONTAINER" python /workdir/tools/pve_setup.py "$@"
else
    exec docker exec -i "$CONTAINER" python /workdir/tools/pve_setup.py "$@"
fi
