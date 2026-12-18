#!/usr/bin/env bash
set -euo pipefail

# Runs inside a clean Debian build VM before it is converted to a Proxmox
# template. Pulls pinned images from GHCR and installs static stack files.
# It never seeds databases, generates CA keys, writes .env or plants a flag.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STACK_DIR="${STACK_DIR:-/opt/oxblood/dmz-web}"
VERSION="${VERSION:-2026.12.1}"
GHCR_USER="${GHCR_USER:-}"
GHCR_READ_TOKEN="${GHCR_READ_TOKEN:-}"

if [[ "$(id -u)" -ne 0 ]]; then
  echo "ERROR: run build-template.sh as root inside the clean build VM" >&2
  exit 1
fi

if ! command -v docker >/dev/null 2>&1; then
  echo "ERROR: docker is not installed in this build VM" >&2
  exit 1
fi
if ! docker compose version >/dev/null 2>&1; then
  echo "ERROR: docker compose v2 plugin is not installed" >&2
  exit 1
fi

echo "== Installing static stack files to ${STACK_DIR} =="
mkdir -p "${STACK_DIR}"
if [[ "$(readlink -f "${ROOT_DIR}")" != "$(readlink -f "${STACK_DIR}")" ]]; then
  cp -a "${ROOT_DIR}/." "${STACK_DIR}/"
fi

# Never ship deployment secrets or private keys into a clean template.
rm -f "${STACK_DIR}/.env"
find "${STACK_DIR}/certs" -maxdepth 1 -type f \( -name '*.crt' -o -name '*.key' -o -name '*.csr' -o -name '*.srl' \) -delete 2>/dev/null || true
echo "${VERSION}" > "${STACK_DIR}/VERSION"

if [[ -n "${GHCR_READ_TOKEN}" ]]; then
  echo "== Logging in to ghcr.io for image pull =="
  if [[ -z "${GHCR_USER}" ]]; then
    echo "ERROR: GHCR_USER is required when GHCR_READ_TOKEN is set" >&2
    exit 1
  fi
  printf '%s' "${GHCR_READ_TOKEN}" | docker login ghcr.io -u "${GHCR_USER}" --password-stdin >/dev/null
fi

COMPOSE=(docker compose --env-file "${STACK_DIR}/.env.example" -f "${STACK_DIR}/compose.registry.yaml")

echo "== Pulling pinned runtime images =="
"${COMPOSE[@]}" pull

echo "== Verifying images =="
mapfile -t images < <("${COMPOSE[@]}" config --images | sort -u)
for image in "${images[@]}"; do
  [[ -z "${image}" ]] && continue
  docker image inspect "${image}" >/dev/null
  echo "  loaded: ${image}"
done

echo "== Writing clean template manifest =="
GIT_SHA="${GIT_SHA:-$(git -C "${ROOT_DIR}" rev-parse HEAD 2>/dev/null || echo unknown)}" \
VERSION="${VERSION}" \
IMAGES_FILE="/tmp/dmz-web-images.txt" \
python3 - "${images[@]}" > "${STACK_DIR}/template-manifest.json" <<'PY'
import json
import os
import subprocess
import sys
import datetime

images = []
for ref in sys.argv[1:]:
    if not ref:
        continue
    inspect = subprocess.run(
        ["docker", "image", "inspect", ref,
         "--format", "{{.Id}}|{{json .RepoDigests}}"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    image_id, repo_digests = inspect.split("|", 1)
    images.append({
        "ref": ref,
        "id": image_id,
        "repo_digests": json.loads(repo_digests),
    })

print(json.dumps({
    "name": "tpl-debian-dmz-web",
    "version": os.environ["VERSION"],
    "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    "git_sha": os.environ.get("GIT_SHA", "unknown"),
    "compose_file": "compose.registry.yaml",
    "seeded": False,
    "contains_flag": False,
    "contains_secrets": False,
    "images": images,
}, indent=2))
PY

# Remove registry credentials after pulling.
if [[ -n "${GHCR_READ_TOKEN}" ]]; then
  docker logout ghcr.io >/dev/null 2>&1 || true
  rm -f /root/.docker/config.json
fi

rm -f "${STACK_DIR}/.template-staging" "${STACK_DIR}/.env"
echo "Clean DMZ template build contents are ready under ${STACK_DIR}."
echo "Next: stop/convert this VM to a Proxmox template (no seed, no flag)."
