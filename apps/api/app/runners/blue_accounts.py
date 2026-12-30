"""Blue's own sign-ins on the range, as the scenario's ``blue.accounts`` names them.

``investigation`` only reads logs. ``repair`` may change the two settings Blue has to fix and nothing
else, and is locked until fixing opens. ``backup`` is the account the backup must keep working for.
A scenario without ``blue.accounts`` gets none of them.
"""

from __future__ import annotations

import shlex
from typing import Any

#: The machines the repair account works on.
REPAIR_ROLES = ("dc01", "file_server", "backup_server")
#: Role -> what the repair account may do there as root.
_REPAIRS = {
    "file_server": "sudoedit /etc/samba/smb.conf, /usr/bin/systemctl restart smbd",
    "backup_server": "sudoedit /etc/rsyncd.conf, /usr/bin/systemctl restart rsync",
}
#: Role -> the groups that can read its logs. On the DMZ host they are inside a container.
_LOG_GROUPS = {"file_server": "adm", "backup_server": "adm", "dmz_gateway": "adm,docker"}

RSYNC_SECRETS = "/etc/rsyncd.secrets"
_SSHD = "/etc/ssh/sshd_config.d/10-oxblood-blue.conf"
_SUDOERS = "/etc/sudoers.d/oxblood-repair"


def blue_account(spec: dict[str, Any], name: str) -> tuple[str, str] | None:
    """``(user, password)`` of one of the scenario's Blue accounts, or None."""
    accounts = (spec.get("blue") or {}).get("accounts") or {}
    account = accounts.get(name) or {}
    user, password = str(account.get("user") or ""), str(account.get("password") or "")
    return (user, password) if user and password else None


def _user(user: str, password: str) -> list[str]:
    name = shlex.quote(user)
    return [
        f"id {name} >/dev/null 2>&1 || useradd -m -s /bin/bash {name}",
        f"echo {shlex.quote(f'{user}:{password}')} | chpasswd",
    ]


def linux_seed(base_role: str, spec: dict[str, Any]) -> tuple[dict[str, str], list[str]]:
    """Files and commands that put Blue's accounts on one Linux machine."""
    files: dict[str, str] = {}
    commands: list[str] = []
    if base_role not in _LOG_GROUPS:
        return files, commands

    allowed = []
    if investigation := blue_account(spec, "investigation"):
        user, password = investigation
        allowed.append(user)
        commands += [
            *_user(user, password),
            f"usermod -aG {_LOG_GROUPS[base_role]} {shlex.quote(user)}",
        ]
        if base_role == "file_server":  # also the staff account that must keep reading the share
            twice = shlex.quote(f"{password}\n{password}\n")
            commands.append(f"printf %s {twice} | smbpasswd -a -s {shlex.quote(user)}")
    repair = blue_account(spec, "repair")
    if repair and base_role in _REPAIRS:
        user, password = repair
        allowed.append(user)
        files[_SUDOERS] = f"{user} ALL=(root) NOPASSWD: {_REPAIRS[base_role]}\n"
        commands += [
            *_user(user, password),
            f"usermod -e 1 {shlex.quote(user)}",
            f"chmod 440 {_SUDOERS}",
        ]
    if allowed:
        # The image refuses passwords over SSH; players have nothing else to sign in with.
        files[_SSHD] = (
            f"Match User {','.join(allowed)}\n    PasswordAuthentication yes\nMatch all\n"
        )
        commands.append("systemctl restart ssh")
    backup = blue_account(spec, "backup")
    if backup and base_role == "backup_server":
        files[RSYNC_SECRETS] = f"{backup[0]}:{backup[1]}\n"
        commands.append(f"chmod 600 {RSYNC_SECRETS}")
    return files, commands


def repair_lock_script(base_role: str, user: str, *, unlocked: bool) -> tuple[bool, str]:
    """``(windows, script)`` that lets the repair account in, or keeps it out. Prints REPAIR_OK."""
    if base_role == "dc01":
        name = user.replace("'", "''")
        verb = "Enable" if unlocked else "Disable"
        return True, (
            "$ErrorActionPreference='Stop';"
            f"{verb}-ADAccount -Identity '{name}';"
            f"if((Get-ADUser -Identity '{name}').Enabled -eq ${str(unlocked).lower()})"
            "{'REPAIR_OK'}"
        )
    return False, f"usermod -e {'-1' if unlocked else '1'} {shlex.quote(user)} && echo REPAIR_OK"
