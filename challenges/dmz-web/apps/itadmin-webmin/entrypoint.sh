#!/bin/bash
set -euo pipefail

: "${WEBMIN_ADMIN_USER:=root}"
: "${WEBMIN_ADMIN_PASSWORD:?WEBMIN_ADMIN_PASSWORD required}"

if [ "${WEBMIN_ADMIN_USER}" = "root" ]; then
    echo "root:${WEBMIN_ADMIN_PASSWORD}" | chpasswd
else
    if ! id "${WEBMIN_ADMIN_USER}" >/dev/null 2>&1; then
        useradd -m -s /bin/bash "${WEBMIN_ADMIN_USER}"
    fi
    echo "${WEBMIN_ADMIN_USER}:${WEBMIN_ADMIN_PASSWORD}" | chpasswd

    # Grant the seeded account full Webmin access in the lab.
    if [ -f /etc/webmin/webmin.acl ]; then
        if ! grep -q "^${WEBMIN_ADMIN_USER}:" /etc/webmin/webmin.acl; then
            echo "${WEBMIN_ADMIN_USER}: *" >> /etc/webmin/webmin.acl
        fi
    fi
fi

# Miniserv may be started in the foreground by exec; validate exact invocation
# during first local container build.
MINISERV="$(command -v miniserv.pl || true)"
if [ -z "${MINISERV}" ]; then
    MINISERV="$(find /usr /opt -name miniserv.pl -type f 2>/dev/null | head -n 1 || true)"
fi
if [ -z "${MINISERV}" ]; then
    echo "Webmin miniserv.pl not found" >&2
    exit 1
fi

exec /usr/bin/perl "${MINISERV}" --nofork /etc/webmin/miniserv.conf
