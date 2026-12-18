#!/bin/sh
set -eu

# MariaDB docker-entrypoint-initdb.d helper for the internal Cacti database.
mysql -uroot -p"${MARIADB_ROOT_PASSWORD}" <<SQL
CREATE DATABASE IF NOT EXISTS \`${CACTI_DB_NAME}\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER IF NOT EXISTS '${CACTI_DB_USER}'@'%' IDENTIFIED BY '${CACTI_DB_PASSWORD}';
GRANT ALL PRIVILEGES ON \`${CACTI_DB_NAME}\`.* TO '${CACTI_DB_USER}'@'%';
GRANT SELECT ON mysql.time_zone_name TO '${CACTI_DB_USER}'@'%';
FLUSH PRIVILEGES;
SQL
