#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"

if [[ ! -d images ]]; then
  echo "ERROR: images/ directory not found; run from an unpacked offline bundle" >&2
  exit 1
fi
if [[ -f checksums.sha256 ]]; then
  echo "== Verifying bundle checksums =="
  sha256sum -c checksums.sha256 >/dev/null
fi

echo "== Loading prebuilt Docker images =="
shopt -s nullglob
archives=(images/*.tar.zst)
if [[ "${#archives[@]}" -eq 0 ]]; then
  echo "ERROR: no image archives found in images/" >&2
  exit 1
fi
for archive in "${archives[@]}"; do
  echo "  loading ${archive}"
  zstd -q -dc "${archive}" | docker load
done

echo "Images loaded from offline bundle. Start with: docker compose -f compose.registry.yaml up -d --pull never --no-build"
