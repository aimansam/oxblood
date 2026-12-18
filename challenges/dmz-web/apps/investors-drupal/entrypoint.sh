#!/bin/bash
set -euo pipefail

: "${DRUPAL_DB_HOST:=db-public}"
: "${DRUPAL_DB_PORT:=3306}"
: "${DRUPAL_DB_NAME:=investors_drupal}"
: "${DRUPAL_DB_USER:=investors_drupal}"
: "${DRUPAL_DB_PASSWORD:?DRUPAL_DB_PASSWORD required}"
: "${DRUPAL_ADMIN_USER:=iradmin}"
: "${DRUPAL_ADMIN_PASSWORD:?DRUPAL_ADMIN_PASSWORD required}"
: "${DRUPAL_ADMIN_EMAIL:=investors@bankharimau.lab}"

cd /var/www/html

# Official Drupal images may keep the application tree under /usr/src/drupal
# until first start. Copy it before bootstrapping settings/Drush.
if [ ! -f /var/www/html/index.php ] && [ -d /usr/src/drupal ]; then
    cp -a /usr/src/drupal/. /var/www/html/
fi

# Wait for the shared MariaDB instance.
for attempt in $(seq 1 90); do
    if php -r '
        $dsn = "mysql:host=" . getenv("DRUPAL_DB_HOST") . ";port=" . getenv("DRUPAL_DB_PORT") . ";dbname=" . getenv("DRUPAL_DB_NAME");
        try { new PDO($dsn, getenv("DRUPAL_DB_USER"), getenv("DRUPAL_DB_PASSWORD")); echo "ok\n"; }
        catch (Throwable $e) { exit(1); }
    ' >/dev/null 2>&1; then
        break
    fi
    if [ "$attempt" -eq 90 ]; then
        echo "Drupal: database did not become ready" >&2
        exit 1
    fi
    sleep 2
done

mkdir -p sites/default/files
chown -R www-data:www-data sites/default/files || true

if [ ! -f sites/default/settings.php ]; then
    cp sites/default/default.settings.php sites/default/settings.php
    chmod 666 sites/default/settings.php
fi

if ! grep -q 'OXBLOOD_DMZ_PROXY' sites/default/settings.php; then
    cat >> sites/default/settings.php <<'PHP'

// OXBLOOD_DMZ_PROXY: TLS terminates at the Docker Nginx edge.
if (
  isset($_SERVER['HTTP_X_FORWARDED_PROTO'])
  && strtolower((string) $_SERVER['HTTP_X_FORWARDED_PROTO']) === 'https'
) {
  $_SERVER['HTTPS'] = 'on';
  $_SERVER['SERVER_PORT'] = 443;
}
$base_url = 'https://investors.bankharimau.lab:24683';
PHP
fi

user_count="$(mysql -h "${DRUPAL_DB_HOST}" -P "${DRUPAL_DB_PORT}" -u "${DRUPAL_DB_USER}" -p"${DRUPAL_DB_PASSWORD}" "${DRUPAL_DB_NAME}" -N -B -e "SELECT COUNT(*) FROM users;" 2>/dev/null | tr -d '\r' | awk 'NF{print $1}' | tail -1 || true)"
if [[ ! "${user_count:-0}" =~ ^[1-9][0-9]*$ ]]; then
    set +e
    drush -r /var/www/html site-install standard -y --notify=0 \
        --site-name="Bank Harimau Investor Relations" \
        --site-mail="${DRUPAL_ADMIN_EMAIL}" \
        --account-name="${DRUPAL_ADMIN_USER}" \
        --account-pass="${DRUPAL_ADMIN_PASSWORD}" \
        --account-mail="${DRUPAL_ADMIN_EMAIL}" \
        --db-url="mysql://${DRUPAL_DB_USER}:${DRUPAL_DB_PASSWORD}@${DRUPAL_DB_HOST}:${DRUPAL_DB_PORT}/${DRUPAL_DB_NAME}"
    install_rc=$?
    set -e
    user_count="$(mysql -h "${DRUPAL_DB_HOST}" -P "${DRUPAL_DB_PORT}" -u "${DRUPAL_DB_USER}" -p"${DRUPAL_DB_PASSWORD}" "${DRUPAL_DB_NAME}" -N -B -e "SELECT COUNT(*) FROM users;" 2>/dev/null | tr -d '\r' | awk 'NF{print $1}' | tail -1 || true)"
    if [[ ! "${user_count:-0}" =~ ^[1-9][0-9]*$ ]]; then
        echo "ERROR: Drupal site-install failed (rc=${install_rc})" >&2
        exit 1
    fi
    echo "Drupal installation completed (mail warnings ignored)."
else
    echo "Drupal already installed (${user_count} user(s))."
fi

chmod 444 sites/default/settings.php 2>/dev/null || true

if [ -x /usr/local/bin/docker-entrypoint.sh ]; then
    exec /usr/local/bin/docker-entrypoint.sh apache2-foreground
fi
exec apache2-foreground
