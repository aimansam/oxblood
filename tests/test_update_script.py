"""scripts/update.sh against a simulated `docker`: a small JSON file holds the images, the app and the database.

The same cases were run once on a real server (systemd, a registry and deliberately broken images); this keeps the
decisions from regressing: when it refuses, when it rolls back, and what a request from the web UI can do.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
IMAGE = "ghcr.io/x/oxblood"
A, B = "sha-aaaaaaa", "sha-bbbbbbb"
V1, V2 = "v1.0.0", "v1.1.0"

DOCKER = r"""
import json, os, re, shutil, sys
from pathlib import Path

path = Path(os.environ["FAKE_DOCKER"])
s = json.loads(path.read_text())
a = sys.argv[1:]
line = " ".join(a)
s["log"].append(line)


def done(text="", code=0):
    path.write_text(json.dumps(s))
    if text:
        print(text)
    sys.exit(code)


def version(ref):
    tag = ref.rsplit(":", 1)[1]
    return s["versions"].get(s["tags"].get(tag, tag))


if a[0] == "compose":
    if "config" in a:
        done(code=int("BROKEN" in Path(a[a.index("-f") + 1]).read_text()))
    env = Path(a[a.index("--env-file") + 1]).read_text()
    tag = re.search(r"^OXBLOOD_API_TAG=(\S+)", env, re.M)[1]
    new = version(f"x:{tag}")
    s["running"], s["healthy"] = tag, new["works"]
    if new["db"] > s["db"]:
        s["db"] = new["db"]
    done()
if a[0] == "pull":
    ref = a[-1].rsplit(":", 1)[1]
    if ref == "latest":
        s["tags"]["latest"] = s["published"]
    done(code=int(s["offline"] or version(a[-1]) is None))
if a[0] == "tag":
    old, new = (x.rsplit(":", 1)[1] for x in a[1:])
    if new not in s["versions"]:
        s["tags"][new] = s["tags"].get(old, old)
    if new not in s["local"]:
        s["local"].insert(0, new)
    done()
if a[0] == "inspect":
    if "Health" in line:
        done(f"{s['image']}:{s['running']} {'healthy 0' if s['healthy'] else 'starting 2'}")
    done(f"{s['image']}:{s['running']}")
if a[:2] == ["image", "inspect"]:
    v = version(a[-1]) or done(code=1)
    key = {"image.revision": "rev", "image.created": "created", "image.version": "name"}
    done(next((v[k] for text, k in key.items() if text in line), ""))
if a[:2] == ["image", "ls"]:
    ids = {t: s["versions"].get(s["tags"].get(t, t), {}).get("rev", t) for t in s["local"]}
    done("\n".join(f"{t} {ids[t]}" for t in s["local"]))
if a[:2] == ["image", "rm"]:
    s["local"].remove(a[-1].rsplit(":", 1)[1])
    done()
if a[0] == "run":  # does the image know the current database structure?
    done("1" if version(next(x for x in a if x.startswith(s["image"])))["db"] >= s["db"] else "0")
if a[0] == "create":
    done(a[-1].rsplit(":", 1)[1])
if a[0] == "cp":
    tag = a[1].split(":")[0]
    files = Path(os.environ["FAKE_FILES"]) / tag
    if files.exists():
        shutil.copytree(files, a[2], dirs_exist_ok=True)
    done()
if a[0] == "exec" and "psql" in a:
    if s["db_down"]:
        done(code=1)
    if "ended_at" in line:
        s["asked"] += 1
        done("1" if s["busy_from"] and s["asked"] >= s["busy_from"] else "0")
    if "version_num" in line:
        done(s["backup_db"] if "oxblood_restore" in a else s["db"])
    if "-i" in a:
        sys.stdin.read()
    if "rename to" in line:
        s["db"] = s["backup_db"]
        s["restored"] = True
    done()
if a[0] == "exec":
    done('{"status":"ok"}' if s["healthy"] else "", int(not s["healthy"]))
done()
"""


class Server:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.repo, self.state, self.files = root / "repo", root / "state", root / "files"
        for folder in ("repo/deploy", "repo/scripts", "state/requests", "state/status", "bin"):
            (root / folder).mkdir(parents=True)
        shutil.copy(REPO / "scripts" / "update.sh", self.repo / "scripts" / "update.sh")
        backup = root / "backup.sql.gz"
        backup.write_bytes(
            b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\x03\x03\x00\x00\x00\x00\x00\x00\x00\x00\x00"
        )
        self.backup_script(f'echo "now backup_db: wrote {backup} (1K)"')
        self.compose = self.repo / "deploy" / "docker-compose.yml"
        self.compose.write_text("version a\n")
        self.env = self.repo / "deploy" / ".env"
        self.env.write_text(
            f"SECRET=keep=me\nOXBLOOD_API_IMAGE={IMAGE}\nOXBLOOD_API_TAG={A}\nLAST=1\n"
        )
        self.env.chmod(0o600)
        for tag, text in ((A, "version a\n"), (B, "version b\n")):
            (self.files / tag / "deploy").mkdir(parents=True)
            (self.files / tag / "deploy" / "docker-compose.yml").write_text(text)
        docker = root / "bin" / "docker"
        docker.write_text(f"#!{sys.executable}\n{DOCKER}")
        docker.chmod(0o755)
        self.fake = root / "docker.json"
        self.fake.write_text(
            json.dumps(
                {
                    "image": IMAGE,
                    "versions": {
                        t: {
                            "rev": t[4] * 40,
                            "name": "main",
                            "created": f"2026-12-0{n}",
                            "works": True,
                            "db": "0044",
                        }
                        for n, t in ((1, A), (2, B))
                    },
                    "tags": {},
                    "local": [B, "sha-1111111", "sha-2222222", A, "latest"],
                    "published": B,
                    "running": A,
                    "healthy": True,
                    "db": "0044",
                    "backup_db": "0044",
                    "busy_from": 0,
                    "asked": 0,
                    "db_down": False,
                    "offline": False,
                    "restored": False,
                    "log": [],
                }
            )
        )

    def backup_script(self, body: str) -> None:
        script = self.repo / "scripts" / "backup_db.sh"
        script.write_text(f"#!/bin/sh\n{body}\n")
        script.chmod(0o755)

    def set(self, **values) -> None:
        self.fake.write_text(json.dumps({**self.now(), **values}))

    def version(self, tag: str, **values) -> None:
        now = self.now()
        now["versions"][tag].update(values)
        self.set(**now)

    def now(self) -> dict:
        return json.loads(self.fake.read_text())

    def status(self) -> dict:
        return json.loads((self.state / "status" / "status.json").read_text())

    def run(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(self.repo / "scripts" / "update.sh"), *args],
            env={
                **os.environ,
                "PATH": f"{self.root / 'bin'}{os.pathsep}{os.environ['PATH']}",
                "FAKE_DOCKER": str(self.fake),
                "FAKE_FILES": str(self.files),
                "OXBLOOD_UPDATE_DIR": str(self.state),
                "OXBLOOD_UPDATE_TIMEOUT_S": "10",
                "OXBLOOD_API_TAG": "sha-9999999",  # a stray variable must not win over deploy/.env
            },
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def ask(self, text: str) -> subprocess.CompletedProcess:
        (self.state / "requests" / "request").write_text(text)
        return self.run("--requested")

    def untouched(self) -> bool:
        return (
            self.now()["running"] == A
            and f"OXBLOOD_API_TAG={A}\n" in self.env.read_text()
            and self.compose.read_text() == "version a\n"
        )


@pytest.fixture
def server(tmp_path) -> Server:
    return Server(tmp_path)


def test_updates_and_changes_only_the_version_line(server):
    result = server.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert server.now()["running"] == B
    assert server.env.read_text() == (
        f"SECRET=keep=me\nOXBLOOD_API_IMAGE={IMAGE}\nOXBLOOD_API_TAG={B}\nLAST=1\n"
    )
    assert server.env.stat().st_mode & 0o777 == 0o600
    assert server.compose.read_text() == "version b\n"
    assert server.status()["state"] == "done"
    assert (server.state / "status" / "previous").read_text() == f"{A}\n"
    ups = [c for c in server.now()["log"] if " up " in c]
    assert len(ups) == 1 and ups[0].endswith("--no-deps api"), "the database is never restarted"


def test_keeps_three_versions(server):
    server.run()
    assert server.now()["local"] == [B, "sha-1111111", A, "latest"]


def release(server, tag: str, name: str) -> None:
    """The next version has a release name; it is known by that name as well."""
    server.version(tag, name=name)
    now = server.now()
    server.set(versions={**now["versions"], name: now["versions"][tag]})
    files = server.files / name / "deploy"
    files.mkdir(parents=True)
    (files / "docker-compose.yml").write_text(
        (server.files / tag / "deploy" / "docker-compose.yml").read_text()
    )


def test_a_release_goes_by_its_name(server):
    release(server, B, V2)
    result = server.ask(f"update {V2}\n")
    assert result.returncode == 0, result.stdout + result.stderr
    assert server.now()["running"] == V2 and f"OXBLOOD_API_TAG={V2}\n" in server.env.read_text()
    assert server.status()["message"] == f"OxBlood now runs {V2}."
    assert server.run("--back").returncode == 0 and server.now()["running"] == A


def test_a_release_installed_by_its_commit_is_still_shown_by_name(server):
    """The updater from before releases had names installs them by commit."""
    release(server, A, V1)
    release(server, B, V2)
    assert f"{V2} is available (this server runs {V1})" in server.run("--check").stdout
    assert f"already runs {V1}" in server.run("--to", V1).stdout and server.untouched()
    assert server.run().returncode == 0
    assert (server.state / "status" / "previous").read_text() == f"{V1}\n"
    assert server.run("--back").returncode == 0 and server.now()["running"] == V1


def test_the_same_commit_is_not_an_update(server):
    release(server, A, V1)
    server.set(published=V1)
    result = server.run()
    assert result.returncode == 0 and "already up to date" in result.stdout and server.untouched()


def test_check_only_looks(server):
    result = server.run("--check")
    assert result.returncode == 0 and f"{B} is available" in result.stdout
    assert server.untouched()


def test_nothing_newer(server):
    server.version(B, created="2026-11-01")
    result = server.run()
    assert result.returncode == 0 and "already up to date" in result.stdout
    assert server.untouched()


@pytest.mark.parametrize("busy_from", [1, 2])  # already running, or started during the backup
def test_refused_while_an_exercise_runs(server, busy_from):
    server.set(busy_from=busy_from)
    result = server.run()
    assert result.returncode == 3 and server.status()["state"] == "refused"
    assert server.untouched()


@pytest.mark.parametrize("problem", ["db_down", "offline"])
def test_nothing_changes_when_it_cannot_be_sure(server, problem):
    server.set(**{problem: True})
    assert server.run().returncode != 0
    assert server.untouched()


@pytest.mark.parametrize("body", ["exit 1", "echo no file"])
def test_no_backup_no_update(server, body):
    server.backup_script(body)
    assert server.run().returncode == 1
    assert "backup failed" in server.status()["message"] and server.untouched()


def test_a_version_that_does_not_start_is_rolled_back(server):
    server.version(B, works=False)
    result = server.run()
    assert result.returncode == 1 and server.status()["state"] == "rolled_back"
    assert server.untouched() and server.now()["healthy"]
    assert not server.now()["restored"], "the database was not changed, so newer data must survive"
    assert not (server.state / "status" / "previous").exists()


def test_the_backup_is_loaded_when_the_failed_version_changed_the_database(server):
    server.version(B, works=False, db="0045")
    server.run()
    assert server.status()["state"] == "rolled_back"
    assert "restored from the backup" in server.status()["message"]
    assert server.now()["db"] == "0044" and server.untouched()


def test_going_back(server):
    server.run()
    result = server.run("--back")
    assert result.returncode == 0, result.stdout
    assert server.now()["running"] == A and server.compose.read_text() == "version a\n"


def test_going_back_is_refused_across_a_database_change(server):
    server.version(B, db="0045")
    server.run()
    result = server.run("--back")
    assert result.returncode == 3 and "older than the current database" in result.stdout
    assert server.now()["running"] == B


def test_a_compose_file_changed_on_the_server_is_left_alone(server):
    server.compose.write_text("my own\n")
    result = server.run()
    assert result.returncode == 0 and "was changed on this server" in server.status()["message"]
    assert server.compose.read_text() == "my own\n"


def test_an_unusable_compose_file_stops_the_update(server):
    (server.files / B / "deploy" / "docker-compose.yml").write_text("BROKEN\n")
    assert server.run().returncode == 1
    assert server.untouched()


def test_the_web_request(server):
    result = server.ask(f"update {B}\n")
    assert result.returncode == 0 and server.now()["running"] == B
    assert not (server.state / "requests" / "request").exists()
    assert server.ask("back\n").returncode == 0
    assert server.now()["running"] == A and server.status()["action"] == "back"


@pytest.mark.parametrize(
    "text",
    [
        "",
        "update sha-ccccccc",
        "update v1.1.0",
        "update v1.1",
        "update latest",
        f"update {B}; touch pwned",
        "$(touch pwned)",
        f"--to {B}",
    ],
)
def test_any_other_web_request_does_nothing(server, text):
    assert server.ask(text).returncode == 3
    assert server.untouched() and server.status()["state"] == "refused"
    assert not (server.state / "requests" / "request").exists(), "or systemd would start it again"


def test_a_link_or_folder_as_request_is_thrown_away(server):
    request, secret = server.state / "requests" / "request", server.root / "secret"
    secret.write_text("back\n")
    request.symlink_to(secret)
    assert server.run("--requested").returncode == 3
    request.mkdir()
    (request / "x").write_text("")
    assert server.run("--requested").returncode == 3
    assert not request.exists() and secret.exists()


def test_a_copy_built_from_source_is_refused(server):
    server.env.write_text("OXBLOOD_API_IMAGE=oxblood/api\nOXBLOOD_API_TAG=dev\n")
    result = server.run()
    assert result.returncode == 3 and "built from source" in result.stdout


@pytest.mark.parametrize(
    "args",
    [
        ["--to"],
        ["--to", "latest"],
        ["--to", "v1"],
        ["--to", "v1.0.0-rc1"],
        ["--to", "sha-aaaaaaa;id"],
        ["--x"],
        ["--back", "y"],
    ],
)
def test_bad_arguments(server, args):
    assert server.run(*args).returncode == 2
    assert server.now()["log"] == []


def test_the_image_carries_every_file_the_script_updates():
    dockerfile = (REPO / "apps/api/Dockerfile").read_text()
    script = (REPO / "scripts/update.sh").read_text()
    files = script.split('\nFILES="', 1)[1].split('"', 1)[0].split()
    assert files and all(f in dockerfile and (REPO / f).is_file() for f in files)


def test_only_a_release_moves_latest_and_only_after_ci():
    workflows = {p.name: p.read_text() for p in (REPO / ".github/workflows").glob("*.yml")}
    movers = {n for n, text in workflows.items() if '$IMAGE:latest" -' in text}
    assert movers == {"version.yml"}
    assert "latest=false" in workflows["release.yml"] and "tags: [" not in workflows["release.yml"]
    release = workflows["version.yml"]
    assert 'for name in "CI" "Publish image"' in release and "is-ancestor" in release
    assert release.index("Wait for CI") < release.index("buildx build")
