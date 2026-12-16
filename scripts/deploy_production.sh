#!/usr/bin/env bash
# Deploy production OxBlood on the host from a checked-out release tag.
#
# Usage (from the repo root on the production host):
#   RELEASE_TAG=vX.Y.Z OXBLOOD_API_IMAGE=ghcr.io/<owner>/oxblood ./scripts/deploy_production.sh
#
# Steps: validate -> backup DB -> pull pinned image -> up -d api -> health gate -> rollback on failure.
# Env overrides: COMPOSE_FILE, ENV_FILE, API_CONTAINER, DEPLOY_HEALTH_TIMEOUT_S, DEPLOY_DRY_RUN=1.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$REPO_ROOT"

RELEASE_TAG="${RELEASE_TAG:-${1:-}}"
if [ -z "$RELEASE_TAG" ]; then
    RELEASE_TAG="$(git describe --tags --exact-match 2>/dev/null || true)"
fi
if [[ ! "$RELEASE_TAG" =~ ^v[0-9]+\.[0-9]+\.[0-9]+([-+][0-9A-Za-z.-]+)?$ ]]; then
    echo "error: RELEASE_TAG must be a version tag like v1.2.3 (got '$RELEASE_TAG')" >&2
    exit 2
fi

COMPOSE_FILE="${COMPOSE_FILE:-deploy/docker-compose.production.yaml}"
ENV_FILE="${ENV_FILE:-deploy/.env.production}"
IMAGE_REPO="${OXBLOOD_API_IMAGE:-ghcr.io/aimansam/oxblood}"
API_CONTAINER="${API_CONTAINER:-oxblood-api}"
HEALTH_TIMEOUT_S="${DEPLOY_HEALTH_TIMEOUT_S:-180}"
DRY_RUN="${DEPLOY_DRY_RUN:-0}"

if [ ! -f "$COMPOSE_FILE" ]; then
    echo "error: compose file not found: $COMPOSE_FILE" >&2
    exit 2
fi
if [ ! -f "$ENV_FILE" ]; then
    echo "error: production env file not found: $ENV_FILE" >&2
    exit 2
fi
if ! docker compose version >/dev/null 2>&1; then
    echo "error: docker compose plugin is required" >&2
    exit 2
fi

export OXBLOOD_API_IMAGE="$IMAGE_REPO"
export OXBLOOD_API_TAG="$RELEASE_TAG"
COMPOSE=(docker compose -f "$COMPOSE_FILE" --env-file "$ENV_FILE")

log() { printf '[deploy %s] %s\n' "$(date -u +%FT%TZ)" "$*"; }

if [ "$DRY_RUN" = "1" ]; then
    log "dry run: validating compose config for ${OXBLOOD_API_IMAGE}:${OXBLOOD_API_TAG}"
    "${COMPOSE[@]}" config --quiet
    log "dry run OK"
    exit 0
fi

PREV_IMAGE="$(docker inspect -f '{{.Config.Image}}' "$API_CONTAINER" 2>/dev/null || true)"
log "current image: ${PREV_IMAGE:-none}; target: ${OXBLOOD_API_IMAGE}:${OXBLOOD_API_TAG}"

log "backing up database"
if [ -x "$SCRIPT_DIR/backup_db.sh" ]; then
    "$SCRIPT_DIR/backup_db.sh"
else
    bash "$SCRIPT_DIR/backup_db.sh"
fi

log "pulling api image"
"${COMPOSE[@]}" pull api

wait_ready() {
    local deadline=$(( $(date +%s) + HEALTH_TIMEOUT_S ))
    while [ "$(date +%s)" -lt "$deadline" ]; do
        local status
        status="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$API_CONTAINER" 2>/dev/null || echo missing)"
        if [ "$status" = "healthy" ] \
            && docker exec "$API_CONTAINER" curl -fsS http://127.0.0.1:8000/readyz >/dev/null 2>&1 \
            && docker exec "$API_CONTAINER" curl -fsS -o /dev/null http://127.0.0.1:8000/app/ 2>/dev/null; then
            return 0
        fi
        sleep 3
    done
    return 1
}

rollback() {
    if [ -z "$PREV_IMAGE" ] || [ "$PREV_IMAGE" = "${OXBLOOD_API_IMAGE}:${OXBLOOD_API_TAG}" ]; then
        log "no previous image recorded; leaving container state for inspection"
        return 0
    fi
    local prev_repo prev_tag
    if [[ "$PREV_IMAGE" == *@* ]]; then
        log "previous image is digest-pinned (${PREV_IMAGE}); re-tag/pin manually to roll back"
        return 0
    fi
    if [[ "$PREV_IMAGE" == *:* ]]; then
        prev_repo="${PREV_IMAGE%:*}"
        prev_tag="${PREV_IMAGE##*:}"
    else
        prev_repo="$PREV_IMAGE"
        prev_tag="latest"
    fi
    log "rolling back to ${prev_repo}:${prev_tag}"
    (
        export OXBLOOD_API_IMAGE="$prev_repo"
        export OXBLOOD_API_TAG="$prev_tag"
        "${COMPOSE[@]}" up -d --no-deps api
    ) || log "rollback failed; inspect the host manually"
}

log "starting api"
if ! "${COMPOSE[@]}" up -d --no-deps api; then
    log "compose up failed"
    rollback
    exit 1
fi

if wait_ready; then
    log "deployment healthy: ${OXBLOOD_API_IMAGE}:${OXBLOOD_API_TAG}"
    exit 0
fi

log "health gate failed within ${HEALTH_TIMEOUT_S}s; recent logs:"
docker logs --tail 80 "$API_CONTAINER" >&2 || true
rollback
exit 1
