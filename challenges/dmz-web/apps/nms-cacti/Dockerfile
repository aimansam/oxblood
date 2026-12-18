# Cacti 1.2.22 with vulnerable remote_agent.php command injection (CVE-2022-46169).
FROM php:7.4-apache

ARG CACTI_VERSION=1.2.22

# Debian bullseye is EOL in this environment; use the archive mirror.
RUN printf 'deb http://archive.debian.org/debian bullseye main\ndeb http://archive.debian.org/debian-security bullseye-security main\n' > /etc/apt/sources.list \
    && apt-get -o Acquire::Check-Valid-Until=false update \
    && apt-get install -y --force-yes --no-install-recommends \
        ca-certificates \
        curl \
        default-mysql-client \
        libfreetype6-dev \
        libgmp-dev \
        libjpeg62-turbo-dev \
        libldap2-dev \
        libonig-dev \
        libpng-dev \
        libsnmp-dev \
        libssl-dev \
        libxml2-dev \
        libzip-dev \
        rrdtool \
        snmp \
    && docker-php-ext-configure gd --with-freetype --with-jpeg \
    && docker-php-ext-install -j"$(nproc)" gd gmp ldap mbstring mysqli pdo_mysql snmp sockets xml zip \
    && rm -rf /var/lib/apt/lists/*

RUN curl -fsSL "https://www.cacti.net/downloads/cacti-${CACTI_VERSION}.tar.gz" -o /tmp/cacti.tar.gz \
    && tar -xzf /tmp/cacti.tar.gz -C /tmp \
    && cp -a "/tmp/cacti-${CACTI_VERSION}/." /var/www/html/ \
    && rm -rf "/tmp/cacti-${CACTI_VERSION}" /tmp/cacti.tar.gz \
    && a2enmod rewrite \
    && chown -R www-data:www-data /var/www/html

COPY entrypoint.sh /usr/local/bin/oxblood-cacti-entrypoint.sh
RUN chmod +x /usr/local/bin/oxblood-cacti-entrypoint.sh

EXPOSE 80
ENTRYPOINT ["/usr/local/bin/oxblood-cacti-entrypoint.sh"]
CMD ["apache2-foreground"]
