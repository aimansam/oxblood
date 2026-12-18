#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"

fail=0

if docker compose config 2>/dev/null | grep -q '/opt/oxblood/flags'; then
  echo "FAIL: compose mounts a host flag path"
  fail=1
else
  echo "PASS: compose contains no /opt/oxblood/flags mount"
fi

containers="$(docker compose ps -q 2>/dev/null || true)"
if [[ -z "${containers}" ]]; then
  echo "FAIL: stack is not running"
  exit 1
fi

for cid in ${containers}; do
  name="$(docker inspect -f '{{.Name}}' "${cid}" | sed 's#^/##')"
  env_dump="$(docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "${cid}")"
  mounts="$(docker inspect -f '{{range .Mounts}}{{.Source}}->{{.Destination}} {{end}}' "${cid}")"

  if grep -q 'FLAG{' <<<"${env_dump}"; then
    echo "FAIL: ${name} environment contains a flag-like value"
    fail=1
  fi
  if [[ "${mounts}" == *"/opt/oxblood"* ]]; then
    echo "FAIL: ${name} has a host flag path mount"
    fail=1
  fi

  if [[ "${name}" == *itadmin-webmin* ]]; then
    if [[ "${mounts}" == *"/var/run/docker.sock"* ]]; then
      echo "PASS: ${name} has Docker socket"
    else
      echo "FAIL: ${name} missing Docker socket"
      fail=1
    fi
  else
    if [[ "${mounts}" == *"/var/run/docker.sock"* ]]; then
      echo "FAIL: ${name} unexpectedly has Docker socket"
      fail=1
    else
      echo "PASS: ${name} has no Docker socket"
    fi
  fi
done

echo "PASS: flag isolation checks completed"
exit "${fail}"
