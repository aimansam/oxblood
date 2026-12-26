"""Control VM helper tests (no Proxmox connection)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))

import pve_control  # noqa: E402


def test_render_control_env_overrides_paths_and_validates_required_keys() -> None:
    source = (
        "POSTGRES_PASSWORD=secret\n"
        "OXBLOOD_TOKEN_SECRET=tok\n"
        "OXBLOOD_ENV=dev\n"
        "OXBLOOD_DEV_SCENARIOS=true\n"
        "OXBLOOD_SCENARIOS_DIR=/workdir/scenarios\n"
        "OXBLOOD_REPO_ROOT=..\n"
        "OXBLOOD_OPENVPN_ENDPOINT=192.168.50.1:1194\n"
    )
    rendered = pve_control.render_control_env(source)
    assert "POSTGRES_PASSWORD=secret" in rendered
    assert "OXBLOOD_TOKEN_SECRET=tok" in rendered
    assert "OXBLOOD_SCENARIOS_DIR=/workdir/scenarios" in rendered
    assert "OXBLOOD_SYNC_ON_STARTUP=true" in rendered
    # A developer's switch must not travel to the machine that runs real exercises.
    assert "OXBLOOD_DEV_SCENARIOS=false" in rendered
    assert "OXBLOOD_DEV_SCENARIOS=true" not in rendered
    assert "OXBLOOD_OPENVPN_ENDPOINT=192.168.50.1:1194" in rendered


def test_render_control_env_rejects_missing_secrets() -> None:
    with pytest.raises(ValueError, match="POSTGRES_PASSWORD"):
        pve_control.render_control_env("OXBLOOD_TOKEN_SECRET=tok\n")
    with pytest.raises(ValueError, match="OXBLOOD_TOKEN_SECRET"):
        pve_control.render_control_env("POSTGRES_PASSWORD=secret\n")


def test_parse_ip_requires_ipv4() -> None:
    assert pve_control._parse_ip("192.168.0.121") == ("192.168.0.121", 24)
    with pytest.raises(ValueError):
        pve_control._parse_ip("not-an-ip")
    with pytest.raises(ValueError):
        pve_control._parse_ip("fd00::1")


def test_render_control_env_applies_image_overrides() -> None:
    source = "POSTGRES_PASSWORD=secret\nOXBLOOD_TOKEN_SECRET=tok\n"
    rendered = pve_control.render_control_env(
        source,
        overrides={
            "OXBLOOD_API_IMAGE": "ghcr.io/aimansam/oxblood",
            "OXBLOOD_API_TAG": "sha-abc1234",
        },
    )
    assert "OXBLOOD_API_IMAGE=ghcr.io/aimansam/oxblood" in rendered
    assert "OXBLOOD_API_TAG=sha-abc1234" in rendered


def test_compose_start_script_pulls_and_falls_back_to_build() -> None:
    script = pve_control._compose_start_script()
    assert "docker compose -f deploy/docker-compose.yml pull api" in script
    assert "up -d --no-build --wait" in script
    assert "up -d --build --wait" in script


def test_bootstrap_script_contains_docker_repo_and_repo_clone() -> None:
    script = pve_control._bootstrap_script("https://github.com/aimansam/oxblood.git", "main")
    assert "download.docker.com/linux/debian" in script
    assert "docker-compose-plugin" in script
    assert "git clone --depth 1 --branch main" in script
    assert "https://github.com/aimansam/oxblood.git" in script
