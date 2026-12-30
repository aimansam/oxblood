"""Run a Blue fix's check on the range and decide whether the fix holds.

Each Blue fix carries a declarative ``check`` (a ``check_kind`` and params) copied from the
scenario. This module turns that into a read-only command run on the machine the check
names, then reads the output into a pass/fail with a short, secret-free explanation.

The checks mirror the reader's design: pure builders and parsers that never touch the
database, and a thin executor that resolves the target machine and runs the guest command.
Three kinds are supported:

* ``credential_rejected`` -- on the domain controller, the stolen account's known password
  is tried; the fix holds when the logon is refused (the account was disabled or reset).
* ``share_guest_closed`` -- on the file server, a guest open of the share must be refused
  while a staff account can still read it, so closing the share did not lock out staff.
* ``rsync_anon_closed`` -- on the backup server, an anonymous pull must be refused while the
  backup account still works.

Secrets (the known stolen password, the staff password, the backup password) are placed in
the guest command but never returned in ``detail`` or stored: a check that cannot run says
so plainly. A check that fails to execute returns ``ran=False`` so a round-end re-check
never reverses a fix just because a machine was briefly unreachable.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models_drill import DrillFix
from app.runners.adapter import ProxmoxAdapter
from app.services.blue_reader import _assets_by_role

log = logging.getLogger("app.services.blue_fixer")


@dataclass(frozen=True)
class FixCheckResult:
    """The outcome of running one fix's check.

    ``passed`` is whether the fix holds. ``ran`` is False when the check could not be
    performed (machine unreachable, bad output); callers use it so a re-check that could
    not run does not count against a fix that was earlier confirmed.
    """

    passed: bool
    detail: str
    ran: bool = True


def _ps(value: str) -> str:
    """Escape a value for a single-quoted PowerShell string."""
    return value.replace("'", "''")


def _sh(value: str) -> str:
    """Escape a value for a single-quoted POSIX shell string."""
    return value.replace("'", "'\\''")


def _rc(stdout: str, label: str) -> int | None:
    """Read an ``<label>=<int>`` exit code the check script printed, or None."""
    match = re.search(rf"{label}=(-?\d+)", stdout)
    return int(match.group(1)) if match else None


# --- credential_rejected -------------------------------------------------------------


def _build_credential(params: dict) -> tuple[bool, str] | None:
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


def _parse_credential(stdout: str) -> FixCheckResult:
    text = stdout.upper()
    if "CRED_REJECTED" in text:
        return FixCheckResult(True, "The stolen password is refused.")
    if "CRED_VALID" in text:
        return FixCheckResult(False, "The stolen password still works.")
    return FixCheckResult(False, "The check could not run; try again.", ran=False)


# --- share_guest_closed --------------------------------------------------------------


def _build_share(params: dict) -> tuple[bool, str] | None:
    share = str(params.get("share") or "").strip()
    staff_account = str(params.get("staff_account") or "").strip()
    staff_secret = params.get("staff_secret")
    if not share or not staff_account or staff_secret is None:
        return None
    unc = _sh(f"//localhost/{share}")
    cred = _sh(f"{staff_account}%{staff_secret}")
    script = (
        f"G=$(smbclient '{unc}' -N -c 'ls' >/dev/null 2>&1; echo $?); "
        f"S=$(smbclient '{unc}' -U '{cred}' -c 'ls' >/dev/null 2>&1; echo $?); "
        'echo "GUEST_RC=$G"; echo "STAFF_RC=$S"'
    )
    return False, script


def _parse_share(stdout: str) -> FixCheckResult:
    guest = _rc(stdout, "GUEST_RC")
    staff = _rc(stdout, "STAFF_RC")
    if guest is None or staff is None:
        return FixCheckResult(False, "The check could not run; try again.", ran=False)
    guest_closed = guest != 0
    staff_ok = staff == 0
    if guest_closed and staff_ok:
        return FixCheckResult(True, "Guests are refused and staff can still read the share.")
    if not guest_closed:
        return FixCheckResult(False, "Guests can still open the share.")
    return FixCheckResult(False, "Staff can no longer read the share.")


# --- rsync_anon_closed ---------------------------------------------------------------


def _build_rsync(params: dict) -> tuple[bool, str] | None:
    module = str(params.get("module") or "").strip()
    account = str(params.get("account") or "").strip()
    secret = params.get("secret")
    if not module or not account or secret is None:
        return None
    anon_url = _sh(f"rsync://localhost/{module}/")
    auth_url = _sh(f"rsync://{account}@localhost/{module}/")
    pw = _sh(str(secret))
    script = (
        f"A=$(rsync --contimeout=5 '{anon_url}' >/dev/null 2>&1; echo $?); "
        f"B=$(RSYNC_PASSWORD='{pw}' rsync --contimeout=5 '{auth_url}' >/dev/null 2>&1; echo $?); "
        'echo "ANON_RC=$A"; echo "AUTH_RC=$B"'
    )
    return False, script


def _parse_rsync(stdout: str) -> FixCheckResult:
    anon = _rc(stdout, "ANON_RC")
    auth = _rc(stdout, "AUTH_RC")
    if anon is None or auth is None:
        return FixCheckResult(False, "The check could not run; try again.", ran=False)
    anon_closed = anon != 0
    auth_ok = auth == 0
    if anon_closed and auth_ok:
        return FixCheckResult(True, "Strangers are refused and the backup account still works.")
    if not anon_closed:
        return FixCheckResult(False, "Strangers can still reach the backup.")
    return FixCheckResult(False, "The backup account can no longer reach the backup.")


# check_kind -> (builds the guest command, parses the output)
BUILDERS: dict[str, Callable[[dict], tuple[bool, str] | None]] = {
    "credential_rejected": _build_credential,
    "share_guest_closed": _build_share,
    "rsync_anon_closed": _build_rsync,
}
PARSERS: dict[str, Callable[[str], FixCheckResult]] = {
    "credential_rejected": _parse_credential,
    "share_guest_closed": _parse_share,
    "rsync_anon_closed": _parse_rsync,
}


async def run_fix_check(
    db: AsyncSession,
    *,
    drill_id: int,
    fix: DrillFix,
    run_id: int | None,
    adapter: ProxmoxAdapter,
) -> FixCheckResult:
    """Run one fix's check on its target machine and return the outcome.

    Nothing is written here; scoring and the check record live in the caller. A missing
    machine, an unknown check kind, or a command that will not run all return ``ran=False``
    so a re-check cannot reverse a fix over a transient failure.
    """
    builder = BUILDERS.get(fix.check_kind)
    parser = PARSERS.get(fix.check_kind)
    if builder is None or parser is None:
        return FixCheckResult(False, "This fix cannot be checked automatically.", ran=False)
    params = dict(fix.check_params or {})
    target = str(params.get("target") or "").strip()
    assets = await _assets_by_role(db, run_id)
    asset = assets.get(target)
    if asset is None or asset.pve_vmid is None or not asset.pve_node:
        return FixCheckResult(False, "The machine for this fix is not reachable.", ran=False)
    built = builder(params)
    if built is None:
        return FixCheckResult(False, "This fix is missing information to check.", ran=False)
    windows, script = built
    try:
        result = await adapter.run_guest_command(
            asset.pve_vmid, asset.pve_node, script, windows=windows
        )
    except Exception as exc:  # a check that cannot run must not reverse a fix
        log.warning("blue_fixer.check_failed fix=%s drill=%s err=%s", fix.fix_key, drill_id, exc)
        return FixCheckResult(False, "The check could not run; try again.", ran=False)
    return parser(result.stdout)
