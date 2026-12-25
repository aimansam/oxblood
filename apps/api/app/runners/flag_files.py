"""Where each kind of machine keeps its flags, and how to write one there.

Used when a range is built and when a round gives the flags new values, so the two always agree.
"""

from __future__ import annotations

import re

from app.runners.adapter import SeedSpec
from app.runners.bank_web import (
    BANK_WEB_USER_FLAG_TIMEOUT,
    ROOT_FLAG_PATH,
    bank_web_flag_ids,
    is_bank_web_machine,
    user_flag_commands,
)

LINUX_FLAG_DIR = "/opt/oxblood/flags"
WINDOWS_FLAG_DIR = "C:\\oxblood\\flags"


def is_windows_template(template: str) -> bool:
    return "win" in str(template or "").lower()


def windows_flag_commands(flags: dict[str, str]) -> list[str]:
    """PowerShell that writes ``{flag id: value}``; any failure fails the whole script."""
    commands = [
        "$ErrorActionPreference = 'Stop'",
        f"New-Item -Path '{WINDOWS_FLAG_DIR}' -ItemType Directory -Force | Out-Null",
    ]
    for flag_id, value in flags.items():
        path = f"{WINDOWS_FLAG_DIR}\\{flag_id}.txt"
        quoted = value.replace("'", "''")
        commands += [
            f"Set-Content -Path '{path}' -Value '{quoted}' -Force",
            f"icacls '{path}' /grant 'Everyone:(R)' | Out-Null",
            "if ($LASTEXITCODE -ne 0) { exit 1 }",
        ]
    return commands


def build_flag_seed(
    *, role: str, template: str, scenario_spec: dict, flag_id: str, value: str
) -> SeedSpec:
    """Everything needed to put ``value`` where a player on this machine would find ``flag_id``."""
    if is_windows_template(template):
        return SeedSpec(role=role, windows_commands=windows_flag_commands({flag_id: value}))
    if is_bank_web_machine(re.sub(r"_\d+$", "", role), template, scenario_spec):
        user_flag_id, root_flag_id = bank_web_flag_ids(scenario_spec["seed"]["bank_web"])
        if flag_id == user_flag_id:
            return SeedSpec(
                role=role,
                runcmd=user_flag_commands(value),
                timeout_seconds=BANK_WEB_USER_FLAG_TIMEOUT,
            )
        if flag_id == root_flag_id:
            return SeedSpec(role=role, files={ROOT_FLAG_PATH: value + "\n"})
    return SeedSpec(
        role=role,
        files={f"{LINUX_FLAG_DIR}/{flag_id}.txt": value + "\n"},
        # Not recursive from /opt/oxblood: web stacks bind-mount files from there.
        runcmd=[f"chmod 700 {LINUX_FLAG_DIR}"],
    )
