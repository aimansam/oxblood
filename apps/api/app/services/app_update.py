"""Updating OxBlood from the web UI.

The app looks up versions and shows progress, but cannot install anything: it has no access to Docker. It leaves
a one-line request in a folder; a service on the server picks that up and runs ``scripts/update.sh``, which decides
for itself what the newest version is and writes its progress to a second folder the app can only read.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.models import Run
from app.db.models_drill import Drill, DrillStatus
from app.services.admin import list_in_progress

log = structlog.get_logger()

_CACHE_S = 300.0
_FAILURE_CACHE_S = 30.0
_NO_ANSWER_S = 60.0
_INTERRUPTED_S = 50 * 60.0  # the service itself is stopped after 45 minutes
_MAX_CHANGES = 30
_RELEASE = re.compile(r"v\d{1,6}\.\d{1,6}\.\d{1,6}", re.ASCII)
_VERSION = re.compile(rf"{_RELEASE.pattern}|sha-[0-9a-f]{{7,40}}", re.ASCII)
_TITLE = re.compile(r"(feat|fix|perf)(?:\([^)]*\))?!?:\s*(.+)")
_SHA = re.compile(r"[0-9a-f]{40}")
_GHCR_IMAGE = re.compile(r"ghcr\.io/([a-z0-9._-]+/[a-z0-9._-]+)")
_GITHUB_REPO = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)")
_INDEX_TYPES = (
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
)
_MANIFEST_TYPES = (
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
)


class UpdateError(Exception):
    """An update cannot be asked for right now; the text is for the admin."""


@dataclass
class Changes:
    """What is new for the people who use it; ``other`` counts docs, tests and internal work."""

    features: list[str] = field(default_factory=list)
    fixes: list[str] = field(default_factory=list)
    other: int = 0


@dataclass
class Latest:
    """The newest released version, or why it is unknown."""

    name: str = ""
    sha: str = ""
    built_at: str = ""
    changes: Changes = field(default_factory=Changes)
    newer: bool = False
    error: str | None = None


_cache: tuple[Latest, float] | None = None


def version_name(sha: str, release: str = "") -> str:
    """The release name, or the commit for a version in between."""
    if _RELEASE.fullmatch(release):
        return release
    return f"sha-{sha[:7]}" if sha else ""


def current_name() -> str:
    return version_name(settings.build_sha, settings.version)


def clear_cache() -> None:
    global _cache
    _cache = None


async def _published(client: httpx.AsyncClient, name: str) -> dict[str, str]:
    """The labels of ``latest`` in the GitHub container registry."""
    base = f"https://ghcr.io/v2/{name}"
    reply = await client.get(
        "https://ghcr.io/token", params={"scope": f"repository:{name}:pull", "service": "ghcr.io"}
    )
    reply.raise_for_status()
    auth = {"Authorization": f"Bearer {reply.json()['token']}"}

    async def manifest(ref: str) -> dict[str, Any]:
        headers = {**auth, "Accept": ", ".join(_INDEX_TYPES + _MANIFEST_TYPES)}
        reply = await client.get(f"{base}/manifests/{ref}", headers=headers)
        reply.raise_for_status()
        return dict(reply.json())

    found = await manifest("latest")
    if "manifests" in found:
        digest = next(
            m["digest"]
            for m in found["manifests"]
            if m.get("platform", {}).get("architecture") == "amd64"
        )
        found = await manifest(digest)
    reply = await client.get(f"{base}/blobs/{found['config']['digest']}", headers=auth)
    reply.raise_for_status()
    return dict(reply.json()["config"].get("Labels") or {})


def group_changes(titles: list[str], total: int) -> Changes:
    """Sort commit titles (newest first) by their "feat:" or "fix:" prefix."""
    changes = Changes()
    for title in titles:
        if match := _TITLE.fullmatch(title):
            group = changes.features if match[1] == "feat" else changes.fixes
            group.append(match[2][:1].upper() + match[2][1:200])
    changes.other = max(total, len(titles)) - len(changes.features) - len(changes.fixes)
    del changes.features[_MAX_CHANGES:], changes.fixes[_MAX_CHANGES:]
    return changes


async def _changes(client: httpx.AsyncClient, source: str, sha: str) -> tuple[bool, Changes]:
    """Whether ``sha`` comes after the running version, and what changed between them."""
    repo = _GITHUB_REPO.fullmatch(source)
    if repo is None:
        raise ValueError("the image does not name its GitHub repository")
    reply = await client.get(
        f"https://api.github.com/repos/{repo[1]}/compare/{settings.build_sha}...{sha}",
        headers={"Accept": "application/vnd.github+json"},
    )
    reply.raise_for_status()
    body = reply.json()
    titles = [str(c["commit"]["message"]).split("\n", 1)[0] for c in body.get("commits", [])]
    return body["status"] == "ahead", group_changes(titles[::-1], int(body.get("total_commits", 0)))


async def _look_up() -> Latest:
    image = _GHCR_IMAGE.fullmatch(settings.update_image)
    if image is None or not _SHA.fullmatch(settings.build_sha):
        return Latest(
            error="This copy was built from source, so it is not updated from here. Use git instead."
        )
    try:
        async with httpx.AsyncClient(timeout=6.0, follow_redirects=True) as client:
            labels = await _published(client, image[1])
            sha = labels.get("org.opencontainers.image.revision", "")
            if not _SHA.fullmatch(sha):
                raise ValueError("the published image does not say which version it is")
            latest = Latest(
                name=version_name(sha, labels.get("org.opencontainers.image.version", "")),
                sha=sha,
                built_at=labels.get("org.opencontainers.image.created", ""),
            )
            if sha != settings.build_sha:
                latest.newer = latest.built_at > settings.build_date
                try:
                    source = labels.get("org.opencontainers.image.source", "")
                    latest.newer, latest.changes = await _changes(client, source, sha)
                except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                    # Only the list is missing; the dates above already say which one is newer.
                    log.info("oxblood_api.update.changes_unavailable", error=str(exc))
            return latest
    except (httpx.HTTPError, ValueError, KeyError, TypeError, StopIteration) as exc:
        log.warning("oxblood_api.update.lookup_failed", error=str(exc))
        return Latest(error="The newest version could not be looked up. Is the internet reachable?")


async def latest_version(*, refresh: bool = False) -> Latest:
    global _cache
    if _cache is not None and not refresh and _cache[1] > time.monotonic():
        return _cache[0]
    latest = await _look_up()
    ttl = _FAILURE_CACHE_S if latest.error else _CACHE_S
    _cache = (latest, time.monotonic() + ttl)
    return latest


# ---- the two folders shared with the service on the server


def _request_file() -> Path:
    return Path(settings.update_dir) / "requests" / "request"


def _read_status(name: str) -> str:
    try:
        return (Path(settings.update_dir) / "status" / name).read_text(encoding="utf-8")[:4000]
    except (OSError, UnicodeDecodeError):
        return ""


def service_ready() -> bool:
    """``scripts/update.sh --setup`` was run on this server."""
    return bool(_read_status("service").strip())


def previous_version() -> str:
    name = _read_status("previous").strip()
    return name if _VERSION.fullmatch(name) else ""


def _age_s(stamp: str) -> float:
    try:
        return (datetime.now(UTC) - datetime.fromisoformat(stamp)).total_seconds()
    except (ValueError, TypeError):
        return float("inf")


def progress() -> dict[str, str]:
    """The last or running update: state, step, message. ``{}`` when there never was one."""
    try:
        waiting_s = time.time() - _request_file().stat().st_mtime
    except OSError:
        waiting_s = None
    if waiting_s is not None:
        if waiting_s < _NO_ANSWER_S:
            return {"state": "requested", "step": "", "message": "Waiting for the server to start"}
        return {
            "state": "no_answer",
            "step": "",
            "message": "The update service on the server did not react. "
            "Check there: systemctl status oxblood-update.path oxblood-update.service",
        }
    try:
        raw = json.loads(_read_status("status.json"))
    except ValueError:
        return {}
    if not isinstance(raw, dict):
        return {}
    state = {k: v for k, v in raw.items() if isinstance(v, str)}
    if state.get("state") == "running" and _age_s(state.get("updated_at", "")) > _INTERRUPTED_S:
        state["state"] = "failed"
        state["message"] = "The update was interrupted, perhaps by a restart of the server."
    return state


async def blocked_reason(session: AsyncSession) -> str | None:
    """Why a restart would hurt right now. ``scripts/update.sh`` checks the exercises again itself."""
    live = (
        (
            await session.execute(
                select(Drill.title)
                .where(Drill.deleted_at.is_(None))
                .where(Drill.status.in_([DrillStatus.ACTIVE, DrillStatus.PAUSED]))
                .limit(1)
            )
        )
        .scalars()
        .first()
    )
    if live is not None:
        return f"“{live}” is running. Stop it first: a restart breaks the players' VPN files."
    if (await session.execute(select(Run.id).where(Run.ended_at.is_(None)).limit(1))).first():
        return "A range is still up. Clean it up first: a restart breaks its VPN files."
    if any(job.get("status") == "running" for job in await list_in_progress()):
        return "Proxmox setup work is still running. Wait until it is done."
    return None


async def request(action: str, version: str, actor: str, session: AsyncSession) -> None:
    """Ask the server to update to ``version`` (the newest one) or to go back. Raises UpdateError."""
    if not service_ready():
        raise UpdateError("Updates from here are not set up on this server yet.")
    if progress().get("state") in {"requested", "running"}:
        raise UpdateError("An update is already running.")
    if reason := await blocked_reason(session):
        raise UpdateError(reason)
    if action == "back":
        if not previous_version():
            raise UpdateError("There is no earlier version to go back to.")
        line = "back"
    else:
        latest = await latest_version()
        if not latest.newer or version != latest.name:
            raise UpdateError("That is not the newest version. Check again first.")
        line = f"update {version}"
    path = _request_file()
    temporary = path.with_name("request.new")
    try:
        temporary.write_text(line + "\n", encoding="utf-8")
        os.replace(temporary, path)
    except OSError as exc:
        raise UpdateError(f"The request could not be written: {exc.strerror}") from exc
    log.info("oxblood_api.update.requested", request=line, actor=actor)
