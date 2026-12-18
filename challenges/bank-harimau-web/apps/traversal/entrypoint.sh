#!/bin/bash
set -euo pipefail
FLAG="${USER_FLAG:-${FLAG:-}}"
if [ -z "${FLAG}" ]; then
  echo "USER_FLAG or FLAG is required" >&2
  exit 1
fi
mkdir -p /home/user
printf '%s' "${FLAG}" > /home/user/user.txt
chmod 444 /home/user/user.txt

exec gunicorn -b 0.0.0.0:8080 app:app
