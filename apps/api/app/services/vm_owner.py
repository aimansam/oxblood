"""Which install a VM belongs to.

Several OxBlood installs can share one Proxmox. Each numbers its runs from 1 and names VMs alike,
and a database copied from another install lists that install's VMs as its own. So every VM gets a
Proxmox tag naming the install that created it, and that tag decides what may be removed.

The tag comes from the identity Postgres gives a database server when it is first created. It is not
stored in our tables: a copied database would carry it along, and both installs would claim the same
VMs. An install rebuilt from a backup takes over its old VMs with ``OXBLOOD_INSTALL_ID``.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.services.proxmox import ProxmoxAPIError

MARK_PREFIX = "oxblood-install-"
# Name and tag that tools/pve_control.py gives the VM OxBlood itself runs on.
CONTROL_VM = "oxblood-control"

_loaded_mark: str | None = None


def split_tags(value: Any) -> set[str]:
    return {tag for tag in re.split(r"[;, ]+", str(value or "")) if tag}


def current_mark() -> str | None:
    """This install's tag, or None before ``load_mark`` has run."""
    return MARK_PREFIX + settings.install_id if settings.install_id else _loaded_mark


async def load_mark(session: AsyncSession) -> str:
    """This install's tag, read from the database server the first time."""
    global _loaded_mark
    mark = current_mark()
    if mark is None:
        row = (
            await session.execute(
                text("SELECT system_identifier, current_database() FROM pg_control_system()")
            )
        ).one()
        digest = hashlib.sha256(f"{row[0]}/{row[1]}".encode()).hexdigest()
        mark = _loaded_mark = MARK_PREFIX + digest[:12]
    return mark


def refuse_protected_vm(vmid: int, config: dict[str, Any] | None) -> None:
    """Raise when this VM must not be stopped, reset or deleted by this install.

    Callers pass VM numbers kept in the database, and those can be wrong: Proxmox reuses numbers and
    databases get copied. So the VM's own config is checked right before the action. A VM without
    any mark is allowed here, because VMs from before marking are still in use.
    """
    config = config or {}
    tags = split_tags(config.get("tags"))
    if CONTROL_VM in tags or config.get("name") == CONTROL_VM:
        raise ProxmoxAPIError(f"VM {vmid} is the OxBlood control VM; refusing to touch it")
    marks = {tag for tag in tags if tag.startswith(MARK_PREFIX)}
    if marks and current_mark() not in marks:
        owner = ", ".join(sorted(mark.removeprefix(MARK_PREFIX) for mark in marks))
        raise ProxmoxAPIError(
            f"VM {vmid} belongs to another OxBlood install ({owner}); refusing to touch it. "
            f"If this install replaced that one, set OXBLOOD_INSTALL_ID={owner} in deploy/.env"
        )
