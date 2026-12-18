#!/bin/bash
set -euo pipefail

: "${CACTI_DB_HOST:=db-internal}"
: "${CACTI_DB_PORT:=3306}"
: "${CACTI_DB_NAME:=cacti}"
: "${CACTI_DB_USER:=cacti}"
: "${CACTI_DB_PASSWORD:?CACTI_DB_PASSWORD required}"

# Wait for the internal MariaDB instance.
for attempt in $(seq 1 90); do
    if php -r '
        $dsn = "mysql:host=" . getenv("CACTI_DB_HOST") . ";port=" . getenv("CACTI_DB_PORT") . ";dbname=" . getenv("CACTI_DB_NAME");
        try { new PDO($dsn, getenv("CACTI_DB_USER"), getenv("CACTI_DB_PASSWORD")); exit(0); }
        catch (Throwable $e) { exit(1); }
    ' >/dev/null 2>&1; then
        break
    fi
    if [ "$attempt" -eq 90 ]; then
        echo "Cacti: database did not become ready" >&2
        exit 1
    fi
    sleep 2
done

if [ ! -f /var/www/html/include/config.php ]; then
    cat > /var/www/html/include/config.php <<PHP
<?php
\$database_type     = 'mysql';
\$database_default  = '${CACTI_DB_NAME}';
\$database_hostname = '${CACTI_DB_HOST}';
\$database_username = '${CACTI_DB_USER}';
\$database_password = '${CACTI_DB_PASSWORD}';
\$database_port     = '${CACTI_DB_PORT}';
\$database_ssl      = false;
\$database_ssl_key  = '';
\$database_ssl_cert = '';
\$database_ssl_ca   = '';
\$database_retries  = 5;
\$database_persist  = false;
\$poller_id         = 1;
\$url_path         = '/';
\$cacti_session_name = 'Cacti';
\$cacti_version     = '${CACTI_VERSION:-1.2.22}';
PHP
    chown www-data:www-data /var/www/html/include/config.php
fi

# Import the base schema once if the database is empty; the seed script then
# runs the Cacti installer to import templates and finish installation.
if [ -f /var/www/html/cacti.sql ]; then
    table_count="$(mysql -N -B -h "${CACTI_DB_HOST}" -P "${CACTI_DB_PORT}" -u "${CACTI_DB_USER}" -p"${CACTI_DB_PASSWORD}" "${CACTI_DB_NAME}" -e "SHOW TABLES LIKE 'settings';" 2>/dev/null | wc -l || true)"
    if [ "${table_count}" = "0" ]; then
        mysql -h "${CACTI_DB_HOST}" -P "${CACTI_DB_PORT}" -u "${CACTI_DB_USER}" -p"${CACTI_DB_PASSWORD}" "${CACTI_DB_NAME}" < /var/www/html/cacti.sql
    fi
fi

mkdir -p /var/www/html/log
chown -R www-data:www-data /var/www/html/log

exec apache2-foreground
