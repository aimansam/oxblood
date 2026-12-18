#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CERT_DIR="${CERT_DIR:-${ROOT_DIR}/certs}"
FORCE="${FORCE:-0}"

mkdir -p "${CERT_DIR}"

if [[ -f "${CERT_DIR}/bankharimau.crt" && -f "${CERT_DIR}/bankharimau.key" && "${FORCE}" != "1" ]]; then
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
  -subj "/CN=OxBlood Bank Harimau Lab CA" \
  -addext "basicConstraints=critical,CA:TRUE" \
  -addext "keyUsage=critical,keyCertSign,cRLSign"

cat > bankharimau.ext <<'EOF'
authorityKeyIdentifier=keyid,issuer
basicConstraints=CA:FALSE
keyUsage = digitalSignature, keyEncipherment
extendedKeyUsage = serverAuth
subjectAltName = DNS:*.bankharimau.lab, DNS:bankharimau.lab
EOF

openssl req -newkey rsa:2048 -nodes \
  -keyout bankharimau.key \
  -out bankharimau.csr \
  -subj "/CN=*.bankharimau.lab"

openssl x509 -req \
  -in bankharimau.csr \
  -CA ca.crt \
  -CAkey ca.key \
  -CAcreateserial \
  -out bankharimau.crt \
  -days 825 \
  -sha256 \
  -extfile bankharimau.ext

chmod 600 ca.key bankharimau.key
chmod 644 ca.crt bankharimau.crt
rm -f bankharimau.csr bankharimau.ext

echo "Generated range local CA and wildcard certificate in ${CERT_DIR}"
echo "Distribute ${CERT_DIR}/ca.crt to clients that need to trust the TLS endpoints."
