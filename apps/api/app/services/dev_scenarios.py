"""Which scenarios this install may use.

A scenario marked ``metadata.dev_only: true`` exists to test the platform, not to be played. It is
usable only where ``OXBLOOD_DEV_SCENARIOS=true``. ``OXBLOOD_ENV`` cannot decide this by itself: it
defaults to ``dev``, so live installs that never set it report ``dev`` too.
"""

from __future__ import annotations

from typing import Any

from app.core.config import settings


def is_dev_only(document: Any) -> bool:
    metadata = document.get("metadata") if isinstance(document, dict) else None
    return isinstance(metadata, dict) and metadata.get("dev_only") is True


def is_blocked(document: Any) -> bool:
    """True for a development scenario on an install that has not opted in to them."""
    allowed = settings.dev_scenarios and settings.env == "dev"
    return is_dev_only(document) and not allowed
