"""Read-only Wi-Fi AP configuration shown to admins in Settings."""

from __future__ import annotations

import shlex

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.core.auth import Role, require_role
from app.core.config import settings

router = APIRouter(dependencies=[Depends(require_role(Role.ADMIN))])


class WifiOut(BaseModel):
    ssid: str
    #: None: this server was not told the password.
    passphrase: str | None
    gateway: str
    portal_url: str
    openvpn_endpoint: str
    host_setup_command: str


@router.get(
    "/wifi-ap",
    summary="Wi-Fi AP connection details (admin only)",
)
async def get_wifi_ap_config() -> WifiOut:
    """Return the host AP/portal/OpenVPN details configured for participants."""
    # The script makes up a password by itself and shows it, so none stands in the command.
    command = ["scripts/pve_setup.sh", "ap", "setup", "--ssid", settings.wifi_ap_ssid]
    return WifiOut(
        ssid=settings.wifi_ap_ssid,
        passphrase=settings.wifi_ap_passphrase or None,
        gateway=settings.wifi_ap_gateway,
        portal_url=settings.wifi_ap_portal_url,
        openvpn_endpoint=settings.openvpn_endpoint,
        host_setup_command=f"{shlex.join(command)} --update-env",
    )
