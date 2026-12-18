#!/bin/bash
set -euo pipefail
FLAG="${USER_FLAG:-${FLAG:-}}"
if [ -z "${FLAG}" ]; then
  echo "USER_FLAG or FLAG is required" >&2
  exit 1
fi
export FLAG
mkdir -p /app/data

exec node /app/server.js
