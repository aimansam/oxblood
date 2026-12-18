#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STACK_DIR="${STACK_DIR:-/opt/oxblood/bank-web}"
VERSION="${VERSION:-2026.12.2}"
GHCR_USER="${GHCR_USER:-}"
GHCR_READ_TOKEN="${GHCR_READ_TOKEN:-}"
if [[ "$(id -u)" -ne 0 ]]; then echo "ERROR: run as root inside clean build VM" >&2; exit 1; fi
command -v docker >/dev/null 2>&1 || { echo "ERROR: docker missing" >&2; exit 1; }
docker compose version >/dev/null 2>&1 || { echo "ERROR: docker compose missing" >&2; exit 1; }
mkdir -p "${STACK_DIR}"
if [[ "$(readlink -f "${ROOT_DIR}")" != "$(readlink -f "${STACK_DIR}")" ]]; then cp -a "${ROOT_DIR}/." "${STACK_DIR}/"; fi
rm -f "${STACK_DIR}/.env"
find "${STACK_DIR}/certs" -maxdepth 1 -type f \( -name '*.crt' -o -name '*.key' -o -name '*.csr' -o -name '*.srl' \) -delete 2>/dev/null || true
echo "${VERSION}" > "${STACK_DIR}/VERSION"
if [[ -n "${GHCR_READ_TOKEN}" ]]; then
  [[ -n "${GHCR_USER}" ]] || { echo "ERROR: GHCR_USER required" >&2; exit 1; }
  printf '%s' "${GHCR_READ_TOKEN}" | docker login ghcr.io -u "${GHCR_USER}" --password-stdin >/dev/null
fi
COMPOSE=(docker compose --env-file "${STACK_DIR}/.env.example" -f "${STACK_DIR}/compose.registry.yaml")
echo "== Pulling pinned Bank Harimau runtime images =="
"${COMPOSE[@]}" pull
mapfile -t images < <("${COMPOSE[@]}" config --images | sort -u)
for image in "${images[@]}"; do [[ -z "${image}" ]] && continue; docker image inspect "${image}" >/dev/null; echo "  loaded: ${image}"; done
if [[ -n "${GHCR_READ_TOKEN}" ]]; then docker logout ghcr.io >/dev/null 2>&1 || true; rm -f /root/.docker/config.json; fi
rm -f "${STACK_DIR}/.env"
echo "Clean Bank Harimau template contents ready under ${STACK_DIR}."
