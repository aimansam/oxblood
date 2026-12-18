#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"

VERSION="${VERSION:-2026.12.1}"
OUT_DIR="${OUT_DIR:-${ROOT_DIR}/dist/dmz-web-offline-${VERSION}}"
ARCHIVE="${ARCHIVE:-${ROOT_DIR}/dist/dmz-web-offline-${VERSION}.tar.zst}"

if ! command -v zstd >/dev/null 2>&1; then
  echo "ERROR: zstd is required to build the offline bundle" >&2
  exit 1
fi
if ! command -v docker >/dev/null 2>&1; then
  echo "ERROR: docker is required" >&2
  exit 1
fi

rm -rf "${OUT_DIR}"
mkdir -p "${OUT_DIR}/images" "${OUT_DIR}/certs"

# Copy deployment assets; never include .env or private keys.
cp -a "${ROOT_DIR}/compose.registry.yaml" "${ROOT_DIR}/.env.example" \
      "${ROOT_DIR}/README.md" "${ROOT_DIR}/scenario.seed.example.yaml" \
      "${ROOT_DIR}/infra" "${ROOT_DIR}/scripts" "${ROOT_DIR}/tests" \
      "${ROOT_DIR}/template" "${ROOT_DIR}/writeups" "${OUT_DIR}/"
echo "${VERSION}" > "${OUT_DIR}/VERSION"
rm -f "${OUT_DIR}/scripts/export-offline-bundle.sh" \
      "${OUT_DIR}/scripts/load-images.sh"

mapfile -t images < <(docker compose --env-file "${ROOT_DIR}/.env.example" -f "${ROOT_DIR}/compose.registry.yaml" config --images | sort -u)
entries=()
for image in "${images[@]}"; do
  [[ -z "${image}" ]] && continue
  if ! docker image inspect "${image}" >/dev/null 2>&1; then
    echo "ERROR: image not available locally: ${image}" >&2
    exit 1
  fi
  safe_name="$(printf '%s' "${image}" | tr '/:@' '___')"
  archive="${OUT_DIR}/images/${safe_name}.tar.zst"
  echo "Saving ${image} -> ${archive}"
  docker save "${image}" | zstd -q -T0 -o "${archive}"
  image_id="$(docker image inspect -f '{{.Id}}' "${image}")"
  entries+=("${image}|${image_id}|images/${safe_name}.tar.zst")
done

OUT_DIR="${OUT_DIR}" VERSION="${VERSION}" python3 - "${entries[@]}" <<'PY'
import datetime, hashlib, json, os, sys

out_dir = os.environ["OUT_DIR"]
version = os.environ["VERSION"]
images = []
for raw in sys.argv[1:]:
    ref, image_id, archive = raw.split("|", 2)
    path = os.path.join(out_dir, archive)
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    images.append({
        "ref": ref,
        "id": image_id,
        "archive": archive,
        "size": os.path.getsize(path),
        "sha256": digest.hexdigest(),
    })
with open(os.path.join(out_dir, "manifest.json"), "w", encoding="utf-8") as fh:
    json.dump({
        "name": "dmz-web-offline",
        "version": version,
        "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "images": images,
    }, fh, indent=2)
    fh.write("\n")
PY

copy_load() {
  cp "${ROOT_DIR}/scripts/load-images.sh" "${OUT_DIR}/scripts/load-images.sh"
}
copy_load

( cd "${OUT_DIR}" && find . -type f ! -name 'checksums.sha256' -print0 | sort -z | xargs -0 sha256sum > checksums.sha256 )
mkdir -p "$(dirname "${ARCHIVE}")"
tar -C "$(dirname "${OUT_DIR}")" -I 'zstd -T0' -cf "${ARCHIVE}" "$(basename "${OUT_DIR}")"
sha256sum "${ARCHIVE}" > "${ARCHIVE}.sha256"

echo "Offline bundle written: ${ARCHIVE}"
echo "Checksum: ${ARCHIVE}.sha256"
