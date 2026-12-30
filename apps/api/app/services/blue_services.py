"""Check whether a watched bank service works for a user, for the uptime penalty.

Each watched service carries a declarative ``check`` (a ``check_kind`` and params) copied from the
scenario. This module turns that into a read-only command run on the machine the check names and
reads the output into up/down with a short, secret-free note. The checks act like a real user:

* ``http_ok`` -- fetch a page and accept a 2xx/3xx reply.
* ``domain_signin`` -- a staff account still authenticates to the domain controller.
* ``file_readable`` -- a staff account still lists the file share.
* ``backup_pull`` -- the backup account still reaches the backup module.

This only reads. The per-minute penalty and its cap live in the monitor; a check that cannot run
(``ran=False``) is treated by the monitor as "not down", so a read failure never costs Blue points.
Secrets are placed in the guest command but never returned in ``detail`` or stored.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models_drill import DrillService
from app.runners.adapter import ProxmoxAdapter
from app.services.blue_reader import assets_by_role
from app.services.guest_smb import list_share

log = logging.getLogger("app.services.blue_services")


@dataclass(frozen=True)
class ServiceCheckResult:
    """The outcome of one service check. ``ran`` is False when it could not be performed."""

    up: bool
    detail: str
    ran: bool = True


def _ps(value: str) -> str:
    """Escape a value for a single-quoted PowerShell string."""
    return value.replace("'", "''")


def _sh(value: str) -> str:
    """Escape a value for a single-quoted POSIX shell string."""
    return value.replace("'", "'\\''")


def _rc(stdout: str, label: str) -> int | None:
    """Read a ``<label>=<int>`` value the check script printed, or None."""
    match = re.search(rf"{label}=(-?\d+)", stdout)
    return int(match.group(1)) if match else None


# --- http_ok -------------------------------------------------------------------------


def _build_http(params: dict) -> tuple[bool, str] | None:
    url = str(params.get("url") or "").strip()
    if not url:
        return None
    # The site's own name with the machine's own address: names do not resolve on the machine itself.
    address = str(params.get("address") or "").strip()
    connect = f" --connect-to '::{_sh(address)}:'" if address else ""
    script = (
        f"code=$(curl -sk -o /dev/null -w '%{{http_code}}' --max-time 5{connect} '{_sh(url)}' "
        "2>/dev/null); "
        'echo "HTTP=$code"'
    )
    return False, script


def _parse_http(stdout: str) -> ServiceCheckResult:
    code = _rc(stdout, "HTTP")
    if code is None:
        return ServiceCheckResult(False, "The check could not run.", ran=False)
    if 200 <= code < 400:
        return ServiceCheckResult(True, "The page answers.")
    return ServiceCheckResult(False, f"The page did not answer ({code}).")


# --- domain_signin -------------------------------------------------------------------


def _build_signin(params: dict) -> tuple[bool, str] | None:
    account = str(params.get("account") or "").strip()
    secret = params.get("secret")
    if not account or secret is None:
        return None
    user = account.split("\\")[-1]
    script = (
        "Add-Type -AssemblyName System.DirectoryServices.AccountManagement "
        "-ErrorAction SilentlyContinue;"
        "$ctx=New-Object System.DirectoryServices.AccountManagement.PrincipalContext('Domain');"
        f"try{{$ok=$ctx.ValidateCredentials('{_ps(user)}','{_ps(str(secret))}')}}"
        "catch{$ok=$false};"
        "if($ok){'CRED_VALID'}else{'CRED_REJECTED'}"
    )
    return True, script


def _parse_signin(stdout: str) -> ServiceCheckResult:
    text = stdout.upper()
    if "CRED_VALID" in text:
        return ServiceCheckResult(True, "Staff can sign in.")
    if "CRED_REJECTED" in text:
        return ServiceCheckResult(False, "Staff cannot sign in.")
    return ServiceCheckResult(False, "The check could not run.", ran=False)


# --- file_readable -------------------------------------------------------------------


def _build_file(params: dict) -> tuple[bool, str] | None:
    share = str(params.get("share") or "").strip()
    account = str(params.get("account") or "").strip()
    secret = params.get("secret")
    if not share or not account or secret is None:
        return None
    return False, list_share("SMB", share, account, str(secret))


def _parse_file(stdout: str) -> ServiceCheckResult:
    rc = _rc(stdout, "SMB")
    if rc is None:
        return ServiceCheckResult(False, "The check could not run.", ran=False)
    if rc == 0:
        return ServiceCheckResult(True, "Staff can read the share.")
    return ServiceCheckResult(False, "Staff cannot read the share.")


# --- backup_pull ---------------------------------------------------------------------


def _build_backup(params: dict) -> tuple[bool, str] | None:
    module = str(params.get("module") or "").strip()
    account = str(params.get("account") or "").strip()
    secret = params.get("secret")
    if not module or not account or secret is None:
        return None
    url = _sh(f"rsync://{account}@localhost/{module}/")
    pw = _sh(str(secret))
    script = (
        f"B=$(RSYNC_PASSWORD='{pw}' rsync --contimeout=5 '{url}' >/dev/null 2>&1; echo $?); "
        'echo "RSYNC=$B"'
    )
    return False, script


def _parse_backup(stdout: str) -> ServiceCheckResult:
    rc = _rc(stdout, "RSYNC")
    if rc is None:
        return ServiceCheckResult(False, "The check could not run.", ran=False)
    if rc == 0:
        return ServiceCheckResult(True, "The backup account can reach the backup.")
    return ServiceCheckResult(False, "The backup account cannot reach the backup.")


# check_kind -> (builds the guest command, parses the output)
BUILDERS: dict[str, Callable[[dict], tuple[bool, str] | None]] = {
    "http_ok": _build_http,
    "domain_signin": _build_signin,
    "file_readable": _build_file,
    "backup_pull": _build_backup,
}
PARSERS: dict[str, Callable[[str], ServiceCheckResult]] = {
    "http_ok": _parse_http,
    "domain_signin": _parse_signin,
    "file_readable": _parse_file,
    "backup_pull": _parse_backup,
}


async def run_service_check(
    db: AsyncSession,
    *,
    drill_id: int,
    service: DrillService,
    run_id: int | None,
    adapter: ProxmoxAdapter,
) -> ServiceCheckResult:
    """Run one service's check on its target machine and return whether it is up.

    Nothing is written here. A missing machine, an unknown kind, or a command that will not run all
    return ``ran=False`` so the monitor does not count the service as down over a read failure.
    """
    builder = BUILDERS.get(service.check_kind)
    parser = PARSERS.get(service.check_kind)
    if builder is None or parser is None:
        return ServiceCheckResult(False, "This service cannot be checked automatically.", ran=False)
    params = dict(service.check_params or {})
    target = str(params.get("target") or "").strip()
    assets = await assets_by_role(db, run_id)
    asset = assets.get(target)
    if asset is None or asset.pve_vmid is None or not asset.pve_node:
        return ServiceCheckResult(
            False, "The machine for this service is not reachable.", ran=False
        )
    built = builder(params)
    if built is None:
        return ServiceCheckResult(False, "This service is missing information to check.", ran=False)
    windows, script = built
    try:
        result = await adapter.run_guest_command(
            asset.pve_vmid, asset.pve_node, script, windows=windows
        )
    except Exception as exc:  # a read failure must not count the service as down
        log.warning(
            "blue_services.check_failed service=%s drill=%s err=%s",
            service.service_key,
            drill_id,
            exc,
        )
        return ServiceCheckResult(False, "The check could not run.", ran=False)
    return parser(result.stdout)
