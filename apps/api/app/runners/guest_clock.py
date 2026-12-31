"""Windows guests keep true UTC time.

Proxmox starts a Windows VM with its hardware clock in the Proxmox host's local time, and the
Windows templates are set to Pacific time. On a host at UTC+8 a fresh clone therefore ran 16
hours ahead. Its Security log then put the round's sign-ins outside the round, so Blue's
questions recorded the wrong account. Two parts fix it:

* the clone's hardware clock is UTC (``localtime=0``, set by the real adapter on Windows clones);
* the first setup step tells Windows the hardware clock is UTC, moves it to UTC and sets the
  true time, which the adapter fills in at the moment it hands the script to the guest.

Baselines are disk snapshots without memory, so every restore boots again from that UTC clock.
"""

from __future__ import annotations

from datetime import UTC, datetime

UTC_NOW = "{{utc_now}}"
_STAMP = "%Y-%m-%dT%H:%M:%S"


def windows_clock_commands() -> list[str]:
    """PowerShell that sets the guest to true UTC; any failure fails the script.

    One script block, so its ``Stop`` preference does not leak into commands that follow it.
    ``Set-Date -Adjust`` works in local time, and PowerShell keeps the zone it started in, so the
    cached zone is cleared after ``tzutil``. Without that, a guest that started in Pacific time
    ended 8 hours behind until its next restart (seen on a real clone of the DC template).
    """
    return [
        "& {",
        "  $ErrorActionPreference = 'Stop'",
        "  Set-ItemProperty -Path 'HKLM:\\SYSTEM\\CurrentControlSet\\Control\\TimeZoneInformation'"
        " -Name RealTimeIsUniversal -Type DWord -Value 1",
        "  tzutil /s UTC",
        '  if ($LASTEXITCODE -ne 0) { throw "tzutil failed with exit code $LASTEXITCODE" }',
        "  [TimeZoneInfo]::ClearCachedData()",
        f"  $target = [DateTime]::ParseExact('{UTC_NOW}', 'yyyy-MM-ddTHH:mm:ss',"
        " [Globalization.CultureInfo]::InvariantCulture)",
        "  Set-Date -Adjust ($target - [DateTime]::UtcNow) | Out-Null",
        "}",
    ]


def render_utc_now(script: str, now: datetime | None = None) -> str:
    """Put the current UTC time into a script that asks for it."""
    if UTC_NOW not in script:
        return script
    return script.replace(UTC_NOW, (now or datetime.now(UTC)).astimezone(UTC).strftime(_STAMP))
