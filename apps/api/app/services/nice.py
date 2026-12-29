"""The part of the NICE Framework this app uses, and the team positions built on it (schemas/nice.json).

NICE is NIST's public catalogue of cyber security jobs. Statement texts are kept word for word. Which
step shows which skill is our own choice, made in the scenario files.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

_SKILL = "Skill in "


@dataclass(frozen=True)
class Statement:
    code: str
    job: str
    text: str

    @property
    def kind(self) -> str:
        return "skill" if self.code.startswith("S") else "task"

    @property
    def label(self) -> str:
        """Plain words: "Skill in analyzing software configurations" without its first two words."""
        short = self.text.removeprefix(_SKILL)
        return short[:1].upper() + short[1:]


@dataclass(frozen=True)
class Job:
    code: str
    name: str
    side: str
    #: How many the job has in NICE, so nobody takes ours for all of it.
    tasks: int
    skills: int


@dataclass(frozen=True)
class Position:
    id: str
    side: str
    name: str
    about: str
    skills: tuple[str, ...]
    #: Held by the team's captain, so it is never chosen or stored.
    captain: bool = False


@dataclass(frozen=True)
class Nice:
    version: str
    source: str
    jobs: tuple[Job, ...]
    statements: dict[str, Statement]
    positions: dict[str, Position]

    def known(self, codes: Any) -> list[str]:
        return [c for c in codes if c in self.statements] if isinstance(codes, list) else []

    def labels(self, codes: Iterable[str]) -> list[str]:
        """The skills in plain words, without the tasks."""
        found = (self.statements.get(code) for code in codes)
        return [s.label for s in found if s is not None and s.kind == "skill"]

    def positions_of(self, side: str) -> list[Position]:
        return [p for p in self.positions.values() if p.side == side]


def _path() -> Path:
    # /app/schemas in the image, the repository's own folder in development.
    here = Path(__file__).resolve()
    for depth in (2, 4):
        if len(here.parents) > depth:
            candidate = here.parents[depth] / "schemas" / "nice.json"
            if candidate.is_file():
                return candidate
    raise FileNotFoundError("schemas/nice.json not found")


@lru_cache(maxsize=1)
def nice() -> Nice:
    data = json.loads(_path().read_text(encoding="utf-8"))
    return Nice(
        version=data["version"],
        source=data["source"],
        jobs=tuple(Job(**job) for job in data["jobs"]),
        statements={code: Statement(code, **row) for code, row in data["statements"].items()},
        positions={
            row["id"]: Position(**{**row, "skills": tuple(row["skills"])})
            for row in data["positions"]
        },
    )


def trains(flags: Any) -> list[dict[str, Any]]:
    """What a scenario's flags train, per job: the counts behind "Trains 2 tasks and 3 skills of …"."""
    catalog = nice()
    codes = {
        code
        for flag in (flags if isinstance(flags, list) else [])
        if isinstance(flag, dict)
        for code in catalog.known(flag.get("nice"))
    }
    out = []
    for job in catalog.jobs:
        mine = [catalog.statements[c] for c in codes if catalog.statements[c].job == job.code]
        if mine:
            tasks = sum(s.kind == "task" for s in mine)
            out.append(
                {"job": job.name, "side": job.side, "tasks": tasks, "skills": len(mine) - tasks}
            )
    return out
