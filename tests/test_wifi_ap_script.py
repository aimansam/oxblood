"""scripts/pve_ap.sh setup: which Wi-Fi password it uses. Stub `ssh` and `scp`, so nothing real is touched."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent

SSH = """#!/usr/bin/env bash
case "$*" in
  *wpa_passphrase*) echo "${STUB_ON_HOST:-}" ;;
  *"bash -s"*) case "$(cat)" in *phy80211*) echo "IFACE|wlan0|phy0|yes|managed||up" ;; esac ;;
esac
"""
SCP = """#!/usr/bin/env bash
for f in "$@"; do case "$f" in */hostapd.conf) cp "$f" "$STUB_OUT" ;; esac; done
"""


@pytest.fixture
def setup(tmp_path):
    """Run the script from a copy of the repo with its own deploy/.env."""
    repo, bin_dir, sent = tmp_path / "repo", tmp_path / "bin", tmp_path / "hostapd.conf"
    (repo / "scripts").mkdir(parents=True)
    bin_dir.mkdir()
    shutil.copy(REPO / "scripts" / "pve_ap.sh", repo / "scripts")
    shutil.copytree(REPO / "deploy" / "wifi-ap", repo / "deploy" / "wifi-ap")
    for name, body in (("ssh", SSH), ("scp", SCP)):
        (bin_dir / name).write_text(body)
        (bin_dir / name).chmod(0o755)

    def run(*args: str, env_file: str = "", on_host: str = ""):
        (repo / "deploy" / ".env").write_text(env_file)
        done = subprocess.run(
            ["bash", str(repo / "scripts" / "pve_ap.sh"), "setup", *args],
            env={
                "PATH": f"{bin_dir}:{os.environ['PATH']}",
                "PVE_HOST": "192.0.2.1",
                "STUB_ON_HOST": on_host,
                "STUB_OUT": str(sent),
            },
            capture_output=True,
            text=True,
            timeout=60,
        )
        used = (
            re.search(r"^wpa_passphrase=(.*)$", sent.read_text(), re.M) if sent.exists() else None
        )
        return done, used and used[1], (repo / "deploy" / ".env").read_text()

    return run


def test_without_a_password_it_makes_up_a_new_one_each_time(setup):
    first, one, env = setup("--update-env", env_file="OTHER=kept\n")
    assert first.returncode == 0, first.stderr
    assert re.fullmatch(r"\w{16}", one)
    assert f"Passphrase:        {one}" in first.stdout
    assert "OTHER=kept\n" in env and f"OXBLOOD_WIFI_AP_PASSPHRASE={one}\n" in env
    assert "OXBLOOD_WIFI_AP_SSID=OxBlood-Range\n" in env

    _, two, _ = setup()
    assert two != one


def test_a_second_run_keeps_the_password_unless_asked_for_a_new_one(setup):
    _, kept, _ = setup(on_host="already-on-the-host")
    assert kept == "already-on-the-host"
    _, saved, _ = setup(
        env_file="OXBLOOD_WIFI_AP_PASSPHRASE='from $env #1'\n", on_host="on-the-host"
    )
    assert saved == "from $env #1"
    _, new, _ = setup("--new-passphrase", on_host="already-on-the-host")
    assert re.fullmatch(r"\w{16}", new)


def test_the_password_older_versions_published_is_replaced(setup, tmp_path):
    script = tmp_path / "repo" / "scripts" / "pve_ap.sh"
    known = subprocess.run(["sha256sum"], input="old-default", capture_output=True, text=True)
    script.write_text(
        re.sub(
            r'(PUBLISHED_PASSPHRASE_SHA256=")\w{64}',
            rf"\g<1>{known.stdout[:64]}",
            script.read_text(),
        )
    )
    done, used, _ = setup(on_host="old-default")
    assert re.fullmatch(r"\w{16}", used)
    assert "published default" in done.stdout


def test_an_odd_password_survives_the_env_file(setup):
    _, used, env = setup("--update-env", "--passphrase", 'pa$$ #1 "x"')
    assert used == 'pa$$ #1 "x"'
    assert setup(env_file=env)[1] == used


def test_a_password_wpa2_cannot_use_changes_nothing(setup):
    done, used, _ = setup("--passphrase", "short")
    assert done.returncode == 1 and used is None
    assert "8 to 63" in done.stderr
