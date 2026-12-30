"""Read the range logs and record the first time of each Blue question's event.

The scoring server calls :func:`read_round` once a minute for a running round. For each
question it runs a read-only command on the machine named by the question's ``source``,
parses the log, and keeps the earliest matching event in ``drill_question_observations``.
Because it re-reads the whole log every time and keeps the earliest, wiping a log later
cannot move the answer.

Sources and events (set on each drill question as ``source`` / ``event`` / ``field``):

* ``dc01_security_log`` -- the domain controller's Security log (event 4624, logon).
  ``first_internal_logon`` is the earliest remote sign-in by a real domain account from a
  real internal address; ``first_second_account_logon`` is the earliest one by a
  *different* account after that.
* ``dmz_web_log`` -- the public web edge's access log, read through Docker.
  ``first_handover_download`` is the earliest request for the IT handover document that
  leaks the service credential.
* ``backup_rsync_log`` -- the backup server's rsync daemon log. ``first_transfer`` is the
  earliest archive transfer.

Anything from Blue's own VPN address is dropped, so a defender poking at the range cannot
manufacture the event they are being asked about. Nothing here scores: a machine that will
not answer simply leaves its questions unobserved, and the answer endpoint treats an
unobserved question as "Red never got that far".
"""

from __future__ import annotations

import ipaddress
import logging
import re
from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models
from app.db.models_drill import DrillQuestion, DrillQuestionObservation
from app.runners.adapter import ProxmoxAdapter

log = logging.getLogger("app.services.blue_reader")

# A question's source maps to the asset role whose log holds the answer.
SOURCE_ROLE: dict[str, str] = {
    "dc01_security_log": "dc01",
    "dmz_web_log": "dmz_gateway",
    "backup_rsync_log": "backup_server",
}

# PowerShell: print the recent logon events as "iso|account|ip|logontype".
_DC01_SCRIPT = (
    "$ErrorActionPreference='SilentlyContinue';"
    "Get-WinEvent -FilterHashtable @{LogName='Security';Id=4624} -MaxEvents 1000 | "
    "ForEach-Object { $x=[xml]$_.ToXml(); $d=@{}; "
    "foreach($n in $x.Event.EventData.Data){ $d[$n.Name]=[string]$n.'#text' }; "
    "'{0}|{1}|{2}|{3}' -f $_.TimeCreated.ToUniversalTime().ToString('o'),"
    "$d['TargetUserName'],$d['IpAddress'],$d['LogonType'] }"
)
# Read the web edge's access log through Docker (it lives inside the container), timestamped.
_WEB_SCRIPT = (
    "c=$(docker ps --format '{{.Names}}' 2>/dev/null | grep -m1 edge-public); "
    '[ -n "$c" ] && docker logs -t "$c" 2>&1 | grep -i handover | head -500 || true'
)
# The rsync daemon log, only the lines where a client opened the archives module.
_RSYNC_SCRIPT = "grep -iE 'rsync on|rsync to' /var/log/rsyncd.log 2>/dev/null | head -500 || true"

# source -> (is a Windows/PowerShell command, the command)
SOURCE_SCRIPT: dict[str, tuple[bool, str]] = {
    "dc01_security_log": (True, _DC01_SCRIPT),
    "dmz_web_log": (False, _WEB_SCRIPT),
    "backup_rsync_log": (False, _RSYNC_SCRIPT),
}

# Logon accounts that are the machine or the OS, never a person the attacker could be.
_WELL_KNOWN = {
    "",
    "-",
    "system",
    "anonymous logon",
    "local service",
    "network service",
}
# WinRM (3) and remote-interactive/RDP (10); skip local, service and unlock logons.
_REMOTE_LOGON_TYPES = {"3", "10"}

_IPV4 = re.compile(r"(\d{1,3}(?:\.\d{1,3}){3})")


@dataclass(frozen=True)
class LogEvent:
    """One parsed log record that could answer a question."""

    at: datetime | None
    account: str | None
    source_ip: str | None
    line: str


@dataclass(frozen=True)
class Observation:
    """What the reader decided a question's first event was."""

    value: str | None
    at: datetime | None
    evidence: str | None


def _parse_iso(text: str) -> datetime | None:
    """Parse an ISO-8601 time, tolerating a trailing Z and over-long fractional seconds."""
    s = text.strip()
    if not s:
        return None
    s = s.replace("Z", "+00:00")
    s = re.sub(r"(\.\d{6})\d+", r"\1", s)  # datetime handles at most microseconds
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _ip_ignored(ip: str | None, ignore: list[str]) -> bool:
    """True if ip is missing/local, or inside any ignored address or CIDR (Blue's own source)."""
    if not ip or ip in {"-", "::1"} or ip.startswith("127.") or ip.lower().startswith("fe80:"):
        return True
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return True
    for entry in ignore:
        try:
            if "/" in entry:
                if addr in ipaddress.ip_network(entry, strict=False):
                    return True
            elif addr == ipaddress.ip_address(entry):
                return True
        except ValueError:
            continue
    return False


def _sorted(events: list[LogEvent]) -> list[LogEvent]:
    return sorted(events, key=lambda e: e.at or datetime.max.replace(tzinfo=UTC))


def parse_security_log(stdout: str) -> list[LogEvent]:
    """Parse the DC01 ``iso|account|ip|logontype`` lines, oldest first.

    Machine accounts, well-known accounts and non-remote logon types are dropped here; the
    attacker-vs-Blue address filter is applied later in :func:`resolve_event`.
    """
    events: list[LogEvent] = []
    for raw in stdout.splitlines():
        line = raw.strip()
        if line.count("|") < 3:
            continue
        iso, account, ip, logon_type = (p.strip() for p in line.split("|", 3))
        if logon_type not in _REMOTE_LOGON_TYPES:
            continue
        if account.endswith("$") or account.lower() in _WELL_KNOWN:
            continue
        events.append(LogEvent(_parse_iso(iso), account, ip or None, line))
    return _sorted(events)


def parse_web_log(stdout: str) -> list[LogEvent]:
    """Parse ``docker logs -t`` lines: a leading RFC3339 stamp then the nginx access line."""
    events: list[LogEvent] = []
    for raw in stdout.splitlines():
        line = raw.strip()
        if not line:
            continue
        stamp, _, rest = line.partition(" ")
        at = _parse_iso(stamp)
        ip_match = _IPV4.match(rest)
        events.append(LogEvent(at, None, ip_match.group(1) if ip_match else None, line))
    return _sorted(events)


def parse_rsync_log(stdout: str) -> list[LogEvent]:
    """Parse rsyncd log lines: ``YYYY/MM/DD HH:MM:SS ... from host (ip)``, oldest first."""
    events: list[LogEvent] = []
    for raw in stdout.splitlines():
        line = raw.strip()
        m = re.match(r"(\d{4}/\d{2}/\d{2} \d{2}:\d{2}:\d{2})", line)
        if not m:
            continue
        try:
            at = datetime.strptime(m.group(1), "%Y/%m/%d %H:%M:%S").replace(tzinfo=UTC)
        except ValueError:
            at = None
        ip_match = re.search(r"\((\d{1,3}(?:\.\d{1,3}){3})\)", line)
        events.append(LogEvent(at, None, ip_match.group(1) if ip_match else None, line))
    return _sorted(events)


SOURCE_PARSER = {
    "dc01_security_log": parse_security_log,
    "dmz_web_log": parse_web_log,
    "backup_rsync_log": parse_rsync_log,
}


def resolve_event(event: str, events: list[LogEvent], ignore: list[str]) -> LogEvent | None:
    """The earliest event of the named kind not coming from Blue's own address, or None."""
    kept = [e for e in events if not _ip_ignored(e.source_ip, ignore)]
    if event == "first_second_account_logon":
        if not kept:
            return None
        first_account = kept[0].account
        return next((e for e in kept if e.account != first_account), None)
    if event in {"first_internal_logon", "first_handover_download", "first_transfer"}:
        return kept[0] if kept else None
    log.warning("blue_reader.unknown_event event=%s", event)
    return None


def observe_question(
    question: DrillQuestion, events: list[LogEvent], ignore: list[str]
) -> Observation | None:
    """Resolve one question's event and read the field it asks for off it."""
    chosen = resolve_event(question.event, events, ignore)
    if chosen is None:
        return None
    if question.field == "source_ip":
        value = chosen.source_ip
    elif question.field == "account":
        value = chosen.account
    else:
        value = None
    if question.field in {"source_ip", "account"} and not value:
        return None
    if question.field == "time" and chosen.at is None:
        return None
    return Observation(value=value, at=chosen.at, evidence=chosen.line)


def collect_observations(
    questions: list[DrillQuestion],
    outputs: dict[str, str],
    ignore: list[str],
    *,
    since: datetime | None = None,
    ignore_accounts: Collection[str] = (),
    own_address: dict[str, str] | None = None,
) -> dict[int, Observation]:
    """Pure core: given each source's raw output, resolve every question's first event.

    Nothing from before ``since`` counts: the logs also hold how the machines were set up. Neither do
    ``ignore_accounts``, Blue's own sign-ins, which the service checks use too, nor a machine's
    connections to itself (``own_address``, by source): those are the server's checks.
    """
    itself = own_address or {}
    own = {a.lower() for a in ignore_accounts}
    parsed: dict[str, list[LogEvent]] = {}
    for source, text in outputs.items():
        parser = SOURCE_PARSER.get(source)
        if parser is not None:
            parsed[source] = [
                e
                for e in parser(text)
                if (since is None or e.at is None or e.at >= since)
                and (e.account or "").lower() not in own
                and (e.source_ip is None or e.source_ip != itself.get(source))
            ]
    found: dict[int, Observation] = {}
    for question in questions:
        events = parsed.get(question.source)
        if events is None:
            continue
        obs = observe_question(question, events, ignore)
        if obs is not None:
            found[question.id] = obs
    return found


def internal_vpn_ignore(scenario_spec: dict) -> list[str]:
    """Blue's own address to drop: the VPN gateway's internal leg (host .5 of internal_vlan).

    Blue reaches the internal VLAN over the VPN and so appears as the gateway's masqueraded
    internal address. Dropping it stops Blue manufacturing the event it is asked to find.
    """
    out: list[str] = []
    for net in scenario_spec.get("networks") or []:
        if not isinstance(net, dict) or net.get("name") != "internal_vlan" or not net.get("cidr"):
            continue
        try:
            network = ipaddress.ip_network(str(net["cidr"]), strict=False)
        except ValueError:
            continue
        out.append(str(network.network_address + 5))
    return out


async def assets_by_role(db: AsyncSession, run_id: int | None) -> dict[str, models.Asset]:
    if run_id is None:
        return {}
    rows = (
        (await db.execute(select(models.Asset).where(models.Asset.run_id == run_id)))
        .scalars()
        .all()
    )
    by_role: dict[str, models.Asset] = {}
    for a in rows:
        if a.pve_vmid is None or not a.pve_node:
            continue
        # Range copies prefix the role with Mn-; the base role names the log we want.
        base = a.role.rsplit("_", 1)[0] if a.role.rsplit("_", 1)[-1].isdigit() else a.role
        by_role.setdefault(base, a)
    return by_role


async def read_round(
    db: AsyncSession,
    *,
    drill_id: int,
    run_id: int,
    round_id: int | None,
    adapter: ProxmoxAdapter,
    ignore_sources: list[str],
    since: datetime | None = None,
    ignore_accounts: Collection[str] = (),
) -> dict[int, Observation]:
    """Read the logs once for one round and store the first time of each question's event.

    An event already recorded is never moved: the earliest stays. A machine that does not
    answer is skipped, so nobody loses points over a read failure. Returns what was found
    this pass (including events already stored before).
    """
    questions = list(
        (await db.execute(select(DrillQuestion).where(DrillQuestion.drill_id == drill_id)))
        .scalars()
        .all()
    )
    if not questions:
        return {}
    assets = await assets_by_role(db, run_id)

    outputs: dict[str, str] = {}
    own_address: dict[str, str] = {}
    for source in {q.source for q in questions}:
        role = SOURCE_ROLE.get(source)
        spec = SOURCE_SCRIPT.get(source)
        asset = assets.get(role) if role else None
        if spec is None or asset is None or asset.pve_vmid is None or not asset.pve_node:
            continue
        if asset.pve_ip:
            own_address[source] = asset.pve_ip
        windows, script = spec
        try:
            result = await adapter.run_guest_command(
                asset.pve_vmid, asset.pve_node, script, windows=windows
            )
        except Exception as exc:  # a read failure must not penalise anyone
            log.warning("blue_reader.read_failed source=%s drill=%s err=%s", source, drill_id, exc)
            continue
        if result.exit_code != 0:
            log.info("blue_reader.read_nonzero source=%s exit=%s", source, result.exit_code)
        outputs[source] = result.stdout

    found = collect_observations(
        questions,
        outputs,
        ignore_sources,
        since=since,
        ignore_accounts=ignore_accounts,
        own_address=own_address,
    )
    for question_id, obs in found.items():
        await db.execute(
            pg_insert(DrillQuestionObservation)
            .values(
                drill_id=drill_id,
                question_id=question_id,
                round_id=round_id,
                observed_value=obs.value,
                observed_at=obs.at,
                evidence=obs.evidence[:1000] if obs.evidence else None,
            )
            .on_conflict_do_nothing(constraint="uq_drill_question_observations")
        )
    await db.commit()
    return found
