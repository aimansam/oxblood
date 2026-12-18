#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CERT_DIR="${CERT_DIR:-${ROOT_DIR}/certs}"
FORCE="${FORCE:-0}"

if [[ -f "${ROOT_DIR}/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "${ROOT_DIR}/.env"
  set +a
fi

DOMAIN="${WEB_DOMAIN:-pantaidamai.lab}"
CERT_NAME="${TLS_CERT_NAME:-server}"

mkdir -p "${CERT_DIR}"

if [[ -f "${CERT_DIR}/${CERT_NAME}.crt" && -f "${CERT_DIR}/${CERT_NAME}.key" && "${FORCE}" != "1" ]]; then
  echo "Certificates already exist in ${CERT_DIR}; set FORCE=1 to regenerate."
  exit 0
fi

if ! command -v openssl >/dev/null 2>&1; then
  echo "openssl is required" >&2
  exit 1
fi

cd "${CERT_DIR}"

openssl req -x509 -newkey rsa:2048 -nodes \
  -keyout ca.key \
  -out ca.crt \
  -days 3650 \
  -sha256 \
  -subj "/CN=OxBlood DMZ Lab CA" \
  -addext "basicConstraints=critical,CA:TRUE" \
  -addext "keyUsage=critical,keyCertSign,cRLSign"

cat > "${CERT_NAME}.ext" <<EOF
authorityKeyIdentifier=keyid,issuer
basicConstraints=CA:FALSE
keyUsage = digitalSignature, keyEncipherment
extendedKeyUsage = serverAuth
subjectAltName = DNS:*.${DOMAIN}, DNS:${DOMAIN}
EOF

openssl req -newkey rsa:2048 -nodes \
  -keyout "${CERT_NAME}.key" \
  -out "${CERT_NAME}.csr" \
  -subj "/CN=*.${DOMAIN}"

openssl x509 -req \
  -in "${CERT_NAME}.csr" \
  -CA ca.crt \
  -CAkey ca.key \
  -CAcreateserial \
  -out "${CERT_NAME}.crt" \
  -days 825 \
  -sha256 \
  -extfile "${CERT_NAME}.ext"

chmod 600 ca.key "${CERT_NAME}.key"
chmod 644 ca.crt "${CERT_NAME}.crt"
rm -f "${CERT_NAME}.csr" "${CERT_NAME}.ext"

echo "Generated range local CA and wildcard certificate for *.${DOMAIN} in ${CERT_DIR}"
echo "Distribute ${CERT_DIR}/ca.crt to clients that need to trust the TLS endpoints."
