#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"

set -a
# shellcheck disable=SC1091
source ./.env
set +a

WP_URL="https://${CAREERS_HOST:-careers.pantaidamai.lab}:${CAREERS_PORT:-17321}"

echo "Waiting for WordPress files/database..."
for attempt in $(seq 1 90); do
  if docker compose exec -T careers-wordpress wp --allow-root --path=/var/www/html core is-installed >/dev/null 2>&1; then
    echo "WordPress already installed."
    installed=1
    break
  fi
  # Wait for WordPress files and wp-config.php; compose already waits for the
  # database healthcheck. The image does not include the mysqlcheck binary.
  if docker compose exec -T careers-wordpress test -f /var/www/html/wp-includes/version.php >/dev/null 2>&1 \
     && docker compose exec -T careers-wordpress test -f /var/www/html/wp-config.php >/dev/null 2>&1; then
    installed=0
    break
  fi
  sleep 2
done

if [[ "${installed:-}" == "" ]]; then
  echo "WordPress database did not become ready" >&2
  exit 1
fi

if [[ "${installed}" == "0" ]]; then
  docker compose exec -T careers-wordpress wp --allow-root --path=/var/www/html core install \
    --url="${WP_URL}" \
    --title="${SITE_TITLE:-Hospital Pantai Damai Careers}" \
    --admin_user="${WORDPRESS_ADMIN_USER}" \
    --admin_password="${WORDPRESS_ADMIN_PASSWORD}" \
    --admin_email="${WORDPRESS_ADMIN_EMAIL}" \
    --skip-email
fi

docker compose exec -T careers-wordpress wp --allow-root --path=/var/www/html option update home "${WP_URL}"
docker compose exec -T careers-wordpress wp --allow-root --path=/var/www/html option update siteurl "${WP_URL}"
docker compose exec -T careers-wordpress wp --allow-root --path=/var/www/html plugin activate wp-file-manager || true
docker compose exec -T careers-wordpress wp --allow-root --path=/var/www/html rewrite structure '/%postname%/' --hard || true

# Realistic corporate content (idempotent enough for a lab seed).
docker compose exec -T careers-wordpress wp --allow-root --path=/var/www/html post list --post_type=page --name=careers --format=ids | grep -q . || \
  docker compose exec -T careers-wordpress wp --allow-root --path=/var/www/html post create \
    --post_type=page --post_status=publish --post_title="Careers at Bank Harimau" \
    --post_name=careers --post_content="<h1>Build your career with Hospital Pantai Damai</h1><p>Explore clinical, engineering, operations and support roles across our hospital.</p>"

docker compose exec -T careers-wordpress wp --allow-root --path=/var/www/html post create \
  --post_type=post --post_status=publish --post_title="${POST_TITLE:-Clinical Careers 2026 applications open}" \
  --post_content="<p>Applications for our 2026 clinical and support roles are now open across the hospital.</p>" >/dev/null || true

# wp-cli runs as root; return uploads to www-data so the vulnerable plugin and
# normal media handling can write without PHP fatal errors.
docker compose exec -T careers-wordpress chown -R www-data:www-data /var/www/html/wp-content/uploads || true

echo "WordPress careers site seeded."
