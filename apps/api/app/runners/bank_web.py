"""Seed payload for the Bank Harimau web challenge stack (challenge.zip apps)."""

from __future__ import annotations

import shlex
from typing import Any

from app.runners.dmz_web import is_dmz_web_template

BANK_WEB_SEED_TIMEOUT = 900
BANK_WEB_USER_FLAG_TIMEOUT = 420
ROOT_FLAG_PATH = "/root/root.txt"

_ENV_DEFAULTS: dict[str, str] = {
    "COMPOSE_PROJECT_NAME": "oxblood-bank-web",
    "PUBLIC_IP": "10.30.10.40",
    "INTERNAL_IP": "10.30.40.40",
    "WEB_DOMAIN": "bankharimau.lab",
    "TLS_CERT_NAME": "server",
    "CMDI_PORT": "31443",
    "SQLI_PORT": "31444",
    "TRAVERSAL_PORT": "31445",
    "XSS_PORT": "31446",
    "MYSQL_ROOT_PASSWORD": "BankDbRoot!2026",
    "SQLI_DB_NAME": "meridian",
    "SQLI_DB_USER": "sqli",
    "SQLI_DB_PASSWORD": "SqliUser!2026",
    "USER_FLAG": "replace-at-seed",
}


_BANK_SEED_ALL_SCRIPT = '#!/usr/bin/env bash\nset -euo pipefail\nROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"\ncd "${ROOT_DIR}"\nCOMPOSE_FILE="${COMPOSE_FILE:-compose.yaml}"\nexport COMPOSE_FILE\nif [[ ! -f .env ]]; then\n  echo "ERROR: .env is required for bank web baseline seeding" >&2\n  exit 1\nfi\nset -a\n# shellcheck disable=SC1091\nsource ./.env\nset +a\nPUBLIC_IP="${PUBLIC_IP:-10.30.10.40}"\nCMDI_PORT="${CMDI_PORT:-31443}"\nSQLI_PORT="${SQLI_PORT:-31444}"\nTRAVERSAL_PORT="${TRAVERSAL_PORT:-31445}"\nXSS_PORT="${XSS_PORT:-31446}"\nwait_url() {\n  local host="$1" port="$2" path="$3" label="$4"\n  local attempt code\n  for attempt in $(seq 1 120); do\n    code="$(curl -sk --max-time 10 --resolve "${host}:${port}:${PUBLIC_IP}" \\\n      -o /dev/null -w \'%{http_code}\' "https://${host}:${port}${path}" || true)"\n    if [[ "${code}" =~ ^(200|301|302|303|307|308|401|403)$ ]]; then\n      echo "READY: ${label} (${code})"\n      return 0\n    fi\n    sleep 2\n  done\n  echo "ERROR: ${label} did not become ready" >&2\n  return 1\n}\nwait_url network.bankharimau.lab "${CMDI_PORT}" / "CMDI"\nwait_url portal.bankharimau.lab "${SQLI_PORT}" / "SQLi"\nwait_url files.bankharimau.lab "${TRAVERSAL_PORT}" / "Traversal"\nwait_url news.bankharimau.lab "${XSS_PORT}" / "XSS"\n# Ensure MariaDB\'s docker-entrypoint init script has finished and the SQLi schema exists.\ndb_ready=0\nfor attempt in $(seq 1 120); do\n  if docker compose exec -T sqli-db mysql -uroot -p"${MYSQL_ROOT_PASSWORD}" -N -B -e "USE meridian; SELECT COUNT(*) FROM internal_memos;" >/dev/null 2>&1; then\n    db_ready=1\n    break\n  fi\n  sleep 2\ndone\nif [[ "${db_ready}" != "1" ]]; then\n  echo "ERROR: SQLi database schema did not initialize in time" >&2\n  exit 1\nfi\n./scripts/verify.sh\n'


# The user flag reaches the challenges as an environment variable, so its containers have to be
# recreated ("up" leaves unchanged ones alone and starts any that are stopped). nginx resolves its
# upstreams only when it starts, so the edge restarts after them.
# On any failure the previous value is put back, so the caller can trust "failed = unchanged".
_USER_FLAG_SCRIPT = """\
cd /opt/oxblood/bank-web
export COMPOSE_FILE=compose.registry.yaml
flag=__FLAG__
setting() { sed -n "s/^$1=//p" .env | tail -n 1; }
apply_env() {
  timeout 120 docker compose --env-file .env up -d -t 2 --pull never --no-build \\
    && timeout 40 docker compose restart -t 2 edge-public
}
serves_flag() {
  for svc in traversal cmdi xss; do
    [ "$(docker compose exec -T "$svc" printenv USER_FLAG)" = "$flag" ] || return 1
  done
  for site in "network CMDI_PORT" "files TRAVERSAL_PORT" "news XSS_PORT"; do
    name="${site% *}.$(setting WEB_DOMAIN)"; port="$(setting "${site#* }")"
    code="$(curl -sk --max-time 5 --resolve "$name:$port:$(setting PUBLIC_IP)" \\
      -o /dev/null -w '%{http_code}' "https://$name:$port/" || true)"
    case "$code" in 2??|3??|401|403) ;; *) return 1 ;; esac
  done
}
wait_ready() {
  end=$(($(date +%s) + 60))
  until serves_flag; do
    [ "$(date +%s)" -lt "$end" ] || return 1
    sleep 2
  done
}
cp -p .env .env.previous
{ grep -v '^USER_FLAG=' .env.previous; printf 'USER_FLAG=%s\\n' "$flag"; } > .env
if apply_env && wait_ready; then
  rm -f .env.previous
else
  cat .env.previous > .env
  rm -f .env.previous
  apply_env || true
  echo "the web challenges did not come back with the new user flag" >&2
  exit 1
fi
"""


def is_bank_web_machine(base_role: str, template: str, scenario_spec: dict[str, Any]) -> bool:
    seed = scenario_spec.get("seed")
    return (
        base_role == "dmz_gateway"
        and is_dmz_web_template(template)
        and isinstance(seed, dict)
        and isinstance(seed.get("bank_web"), dict)
    )


def bank_web_flag_ids(bank_seed: dict[str, Any]) -> tuple[str, str]:
    """The flag ids served as user.txt and root.txt."""
    return (
        str(bank_seed.get("user_flag_id") or "red-user"),
        str(bank_seed.get("root_flag_id") or "red-root"),
    )


def user_flag_commands(value: str) -> list[str]:
    """Give the running web challenges a new user flag."""
    return [_USER_FLAG_SCRIPT.replace("__FLAG__", shlex.quote(value))]


def _flag_values(flags: list[dict[str, Any]] | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for flag in flags or []:
        if not isinstance(flag, dict):
            continue
        flag_id = str(flag.get("id") or "")
        if flag_id:
            out[flag_id] = str(flag.get("value") or "")
    return out


def render_bank_web_env(
    bank_seed: dict[str, Any], *, flags: list[dict[str, Any]] | None = None
) -> str:
    values = dict(_ENV_DEFAULTS)
    for key in list(values):
        lower = key.lower()
        if lower in bank_seed and bank_seed[lower] is not None:
            values[key] = str(bank_seed[lower])
    if bank_seed.get("web_domain"):
        values["WEB_DOMAIN"] = str(bank_seed["web_domain"])
    if bank_seed.get("public_ip"):
        values["PUBLIC_IP"] = str(bank_seed["public_ip"])
    if bank_seed.get("internal_ip"):
        values["INTERNAL_IP"] = str(bank_seed["internal_ip"])

    by_id = _flag_values(flags)
    user_flag_id, _ = bank_web_flag_ids(bank_seed)
    values["USER_FLAG"] = str(by_id.get(user_flag_id) or values["USER_FLAG"])
    lines = [
        "# Generated by OxBlood runner for the Bank Harimau web challenge stack.",
        "# Contains lab credentials and the user flag only; root flag is host-only.",
    ]
    lines.extend(f"{key}={value}" for key, value in values.items())
    return "\n".join(lines) + "\n"


def build_bank_web_seed(
    bank_seed: dict[str, Any],
    *,
    flags: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, str], list[str]]:
    by_id = _flag_values(flags)
    _, root_flag_id = bank_web_flag_ids(bank_seed)
    root_flag = str(by_id.get(root_flag_id) or "")
    files: dict[str, str] = {
        "/opt/oxblood/bank-web/.env": render_bank_web_env(bank_seed, flags=flags),
        "/opt/oxblood/bank-web/scripts/seed-all.sh": _BANK_SEED_ALL_SCRIPT,
    }
    if root_flag:
        # HTB style: root.txt lives only on the DMZ01 host, root-owned mode 0600.
        files[ROOT_FLAG_PATH] = root_flag + "\n"
    commands = [
        "cd /opt/oxblood/bank-web && chmod +x scripts/*.sh",
        "cd /opt/oxblood/bank-web && COMPOSE_FILE=compose.registry.yaml ./scripts/gen-certs.sh",
        (
            "cd /opt/oxblood/bank-web && COMPOSE_FILE=compose.registry.yaml "
            "docker compose --env-file .env up -d --pull never --no-build"
        ),
        (
            "cd /opt/oxblood/bank-web && COMPOSE_FILE=compose.registry.yaml "
            "timeout 360 ./scripts/seed-all.sh"
        ),
        "cd /opt/oxblood/bank-web && COMPOSE_FILE=compose.registry.yaml docker compose stop",
    ]
    return files, commands
