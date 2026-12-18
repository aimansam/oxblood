"""Read-only Wi-Fi AP configuration shown to admins in Settings."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from app.core.auth import Role, require_role
from app.core.config import settings

router = APIRouter(dependencies=[Depends(require_role(Role.ADMIN))])


@router.get(
    "/wifi-ap",
    summary="Wi-Fi AP connection details (admin only)",
)
async def get_wifi_ap_config() -> dict[str, Any]:
    """Return the host AP/portal/OpenVPN details configured for participants."""
    endpoint = settings.openvpn_endpoint
    return {
        "ssid": settings.wifi_ap_ssid,
        "passphrase": settings.wifi_ap_passphrase,
        "gateway": settings.wifi_ap_gateway,
        "portal_url": settings.wifi_ap_portal_url,
        "openvpn_endpoint": endpoint,
        "host_setup_command": (
            "scripts/pve_setup.sh ap setup "
            f"--ssid {settings.wifi_ap_ssid} --passphrase {settings.wifi_ap_passphrase}"
        ),
    }
