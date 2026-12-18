# WordPress 6.4.3 + vulnerable WP File Manager plugin 6.0 (CVE-2020-25213).
FROM wordpress:6.4.3-php8.2-apache

ARG WP_FILE_MANAGER_VERSION=6.0

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl unzip \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /usr/src/wordpress/wp-content/plugins /usr/src/wordpress/wp-content/mu-plugins \
    && curl -fsSL "https://downloads.wordpress.org/plugin/wp-file-manager.${WP_FILE_MANAGER_VERSION}.zip" -o /tmp/wp-file-manager.zip \
    && mkdir -p /tmp/wp-file-manager-outer \
    && unzip -q /tmp/wp-file-manager.zip -d /tmp/wp-file-manager-outer \
    && inner_zip="$(find /tmp/wp-file-manager-outer -name '*.zip' | head -n 1)" \
    && unzip -q "$inner_zip" -d /usr/src/wordpress/wp-content/plugins \
    && rm -rf /tmp/wp-file-manager-outer /tmp/wp-file-manager.zip \
    && curl -fsSL "https://raw.githubusercontent.com/wp-cli/builds/gh-pages/phar/wp-cli.phar" -o /usr/local/bin/wp \
    && chmod +x /usr/local/bin/wp

COPY wp-proxy-https.php /usr/src/wordpress/wp-content/mu-plugins/01-proxy-https.php

# The official entrypoint copies /usr/src/wordpress into /var/www/html.
# WordPress File Manager 6.0 remains active and unauthenticated-upload vulnerable.
