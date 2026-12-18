# Drupal 7.57 with vulnerable Drupalgeddon2 core (CVE-2018-7600).
FROM drupal:7.57

# Debian jessie is EOL; use the archive mirror to install the MySQL client
# Drush needs for database creation checks.
RUN printf 'deb http://archive.debian.org/debian jessie main\ndeb http://archive.debian.org/debian-security jessie/updates main\n' > /etc/apt/sources.list \
    && apt-get -o Acquire::Check-Valid-Until=false update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --force-yes --no-install-recommends mariadb-client \
    && rm -rf /var/lib/apt/lists/*

ADD https://github.com/drush-ops/drush/releases/download/8.1.18/drush.phar /usr/local/bin/drush
RUN chmod +x /usr/local/bin/drush

COPY entrypoint.sh /usr/local/bin/oxblood-drupal-entrypoint.sh
RUN chmod +x /usr/local/bin/oxblood-drupal-entrypoint.sh

ENTRYPOINT ["/usr/local/bin/oxblood-drupal-entrypoint.sh"]
CMD ["apache2-foreground"]
