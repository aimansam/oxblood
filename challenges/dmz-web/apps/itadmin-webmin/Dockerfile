# Webmin 2.104 with authenticated CGI command injection (CVE-2024-12828).
# The container is intentionally given the Docker socket by compose for the
# final Docker-escape challenge. It has no host flag bind mount.
FROM docker:27-cli AS dockercli

FROM debian:bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive

ARG WEBMIN_VERSION=2.104

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        procps \
        passwd \
        adduser \
    && curl -fsSL "https://github.com/webmin/webmin/releases/download/${WEBMIN_VERSION}/webmin_${WEBMIN_VERSION}_all.deb" -o /tmp/webmin.deb \
    && apt-get install -y --no-install-recommends /tmp/webmin.deb \
    && rm -rf /var/lib/apt/lists/* /tmp/webmin.deb \
    && test -f /etc/webmin/miniserv.conf

# Nginx terminates TLS in front of Webmin; expose plain HTTP inside the
# internal Docker network only.
RUN if grep -q '^ssl=' /etc/webmin/miniserv.conf; then \
        sed -i 's/^ssl=.*/ssl=0/' /etc/webmin/miniserv.conf; \
    else \
        echo 'ssl=0' >> /etc/webmin/miniserv.conf; \
    fi \
    && grep -q '^port=' /etc/webmin/miniserv.conf || echo 'port=10000' >> /etc/webmin/miniserv.conf \
    && grep -q '^listen=' /etc/webmin/miniserv.conf || echo 'listen=0.0.0.0' >> /etc/webmin/miniserv.conf

# Docker CLI is needed by the challenge player after root RCE to use the socket.
COPY --from=dockercli /usr/local/bin/docker /usr/local/bin/docker
COPY entrypoint.sh /usr/local/bin/oxblood-webmin-entrypoint.sh
RUN chmod +x /usr/local/bin/oxblood-webmin-entrypoint.sh

EXPOSE 10000
ENTRYPOINT ["/usr/local/bin/oxblood-webmin-entrypoint.sh"]
