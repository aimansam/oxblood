"""Windows guests are set to true UTC time before any other setup step."""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import yaml
from app.db import models
from app.runners.guest_clock import UTC_NOW, render_utc_now, windows_clock_commands
from app.runners.mock_adapter import MockProxmoxAdapter
from app.runners.real_adapter_guest import _powershell
from app.runners.runner import Runner

_SCENARIOS = sorted((Path(__file__).resolve().parents[3] / "scenarios").glob("*.scenario.yaml"))


def test_the_clock_step_marks_the_hardware_clock_utc_and_sets_the_time() -> None:
    script = "\n".join(windows_clock_commands())
    assert "RealTimeIsUniversal" in script and "-Value 1" in script
    assert "tzutil /s UTC" in script and "$LASTEXITCODE" in script
    # Set-Date works in local time: the zone PowerShell cached at start must be dropped after
    # tzutil, or a guest that started in Pacific time ends 8 hours behind.
    assert "Set-Date -Adjust ($target - [DateTime]::UtcNow)" in script
    assert (
        script.index("tzutil /s UTC")
        < script.index("[TimeZoneInfo]::ClearCachedData()")
        < script.index("Set-Date")
    )
    assert UTC_NOW in script
    # Scoped, so its Stop preference does not change the commands that follow it.
    assert script.startswith("& {") and script.endswith("}")


def test_the_time_is_filled_in_only_where_asked() -> None:
    at = datetime(2026, 12, 31, 9, 5, 7, tzinfo=UTC)
    assert render_utc_now(f"x '{UTC_NOW}' y", at) == "x '2026-12-31T09:05:07' y"
    # A time with an offset is written as UTC.
    plus8 = at.astimezone(ZoneInfo("Asia/Kuala_Lumpur"))
    assert render_utc_now(UTC_NOW, plus8) == "2026-12-31T09:05:07"
    assert render_utc_now("Get-Date") == "Get-Date"


def test_the_script_handed_to_the_guest_carries_the_current_time() -> None:
    command = _powershell("\n".join(windows_clock_commands()))
    assert command[:2] == ["powershell.exe", "-NoProfile"] and command[-2] == "-EncodedCommand"
    script = base64.b64decode(command[-1]).decode("utf-16le")
    assert UTC_NOW not in script
    stamp = script.split("ParseExact('", 1)[1].split("'", 1)[0]
    sent = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S").replace(tzinfo=UTC)
    assert abs(datetime.now(UTC) - sent) < timedelta(seconds=5)


@pytest.mark.parametrize("path", _SCENARIOS, ids=lambda p: p.name)
def test_every_windows_machine_sets_its_clock_first(path) -> None:
    spec = yaml.safe_load(path.read_text())["spec"]
    runner = Runner(MockProxmoxAdapter())
    for asset_spec in spec["assets"]:
        template = str(asset_spec.get("template") or "")
        asset = models.Asset(run_id=1, role=asset_spec["role"], template=template)
        seed = runner._build_seed_spec(asset=asset, asset_spec=asset_spec, scenario_spec=spec)
        if seed is None:
            continue
        steps = [p["commands"] for p in seed.windows_phases or []]
        if "win" in template.lower():
            assert seed.windows_phases and seed.windows_phases[0]["name"] == "clock"
            assert seed.windows_phases[0]["commands"] == windows_clock_commands()
            assert seed.windows_phases[0]["reboot"] is False
            assert sum(p["name"] == "clock" for p in seed.windows_phases) == 1
        else:
            assert not any(UTC_NOW in c for cmds in steps for c in cmds)
            assert not any(UTC_NOW in c for c in seed.windows_commands or [])
