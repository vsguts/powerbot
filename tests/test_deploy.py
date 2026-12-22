import json
import os
import sqlite3
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "deploy" / "deploy.sh"
CANARY, SECOND = "powerbot-luxpower", "powerbot-deye"
TOKEN = "123:secret"

# A container's id is its install's folder. A release with a file "crashes" restarts forever, one with
# "nobuild" does not build; an install with a file "stopped" has its bot stopped by hand.
FAKE_DOCKER = """#!/bin/sh
case "$1 $2" in
  "compose ps") pwd ;;
  "compose up")
    echo "up $(basename "$PWD") $(git rev-parse HEAD)" >>"$FAKE_LOG"
    [ ! -f nobuild ] ;;
  "inspect -f")
    if [ -f "$4/stopped" ]; then echo "$4 exited 0"; exit; fi
    if [ -f "$4/crashes" ]; then echo x >>"$4/data/restarts"; fi
    echo "$4 running $(cat "$4/data/restarts" 2>/dev/null | wc -l | tr -d ' ')" ;;
esac
"""
FAKE_CURL = """#!/bin/sh
case "$*" in
  *api.github.com*) cat "$FAKE_CHECKS" ;;
  *) cat >>"$FAKE_LOG.token"; echo "$*" >>"$FAKE_LOG.sent" ;;
esac
"""


def git(cwd: Path, *args: str) -> str:
    identity = ("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false")
    return subprocess.run(["git", *identity, *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class Host:
    def __init__(self, tmp: Path):
        self.root, self.log, self.checks = tmp / "root", tmp / "log", tmp / "checks.json"
        self.root.mkdir()
        self.state = tmp / "state"
        self.source, self.origin, fakes = tmp / "source", tmp / "origin.git", tmp / "bin"
        self.source.mkdir()
        git(self.source, "init", "-q", "-b", "main")
        (self.source / ".gitignore").write_text(".env\ndata/\n")
        self.first = self.release(compose_yaml="v1", push=False)
        git(tmp, "clone", "-q", "--bare", str(self.source), str(self.origin))
        git(self.source, "remote", "add", "origin", str(self.origin))
        for name in (CANARY, SECOND):
            self.install(name)
        fakes.mkdir()
        for name, body in {"docker": FAKE_DOCKER, "curl": FAKE_CURL, "flock": "#!/bin/sh\n"}.items():
            (fakes / name).write_text(body)
            (fakes / name).chmod(0o755)
        self.env = os.environ | {
            "PATH": f"{fakes}:{os.environ['PATH']}",
            "FAKE_LOG": str(self.log),
            "FAKE_CHECKS": str(self.checks),
            "POWERBOT_ROOT": str(self.root),
            "POWERBOT_STATE_DIR": str(self.state),
            "POWERBOT_LOCK_FILE": str(tmp / "lock"),
            "POWERBOT_SETTLE_SECONDS": "0",
        }
        self.ci("success")

    def install(self, name: str) -> None:
        folder = self.root / name
        git(self.root, "clone", "-q", str(self.origin), str(folder))
        (folder / ".env").write_text(f'BOT_TOKEN="{TOKEN}"\nADMIN_CHAT_ID=1,2\n')
        (folder / "data").mkdir()
        with sqlite3.connect(folder / "data" / "bot.sqlite3") as db:
            db.execute("CREATE TABLE subscribers AS SELECT 42 AS chat_id")

    def release(self, *, compose_yaml: str, flaw: str | None = None, push: bool = True) -> str:
        (self.source / "compose.yaml").write_text(compose_yaml)
        if flaw:
            (self.source / flaw).touch()
        git(self.source, "add", "-A")
        git(self.source, "commit", "-q", "-m", f"Release {compose_yaml}")
        if push:
            git(self.source, "push", "-q", "origin", "main")
        return git(self.source, "rev-parse", "HEAD")

    def ci(self, *conclusions: str | None) -> None:
        runs = [{"status": "completed" if c else "in_progress", "conclusion": c} for c in conclusions]
        self.checks.write_text(json.dumps({"check_runs": runs}))

    def deploy(self) -> subprocess.CompletedProcess:
        return subprocess.run([str(SCRIPT)], env=self.env, capture_output=True, text=True, timeout=60)

    def version(self, name: str) -> str:
        return git(self.root / name, "rev-parse", "HEAD")

    def ups(self) -> list[str]:
        return self.log.read_text().splitlines() if self.log.exists() else []

    def sent(self) -> str:
        path = Path(f"{self.log}.sent")
        return path.read_text() if path.exists() else ""


@pytest.fixture
def host(tmp_path):
    return Host(tmp_path)


def test_nothing_happens_when_every_install_is_current(host):
    assert host.deploy().returncode == 0
    assert (host.ups(), host.sent()) == ([], "")
    assert not (host.root / "backups").exists()


def test_a_green_release_reaches_every_install_canary_first_with_a_backup(host):
    release = host.release(compose_yaml="v2")
    result = host.deploy()
    assert result.returncode == 0, result.stderr
    assert host.ups() == [f"up {CANARY} {release}", f"up {SECOND} {release}"]
    [backup] = (host.root / "backups" / "auto").iterdir()
    for name in (CANARY, SECOND):
        with sqlite3.connect(backup / f"{name}.sqlite3") as db:
            assert db.execute("SELECT chat_id FROM subscribers").fetchall() == [(42,)]
    assert host.sent().count("Release v2") == 2  # one report per admin


def test_the_token_reaches_curl_on_stdin_only(host):
    host.release(compose_yaml="v2")
    result = host.deploy()
    assert TOKEN in Path(f"{host.log}.token").read_text()
    assert TOKEN not in host.sent() + result.stdout + result.stderr


@pytest.mark.parametrize("conclusions", [(), (None,), ("success", None), ("failure",), ("success", "failure")])
def test_a_release_without_a_green_ci_waits(host, conclusions):
    host.release(compose_yaml="v2")
    host.ci(*conclusions)
    assert host.deploy().returncode == 0
    assert host.ups() == []
    host.ci("success")
    host.deploy()
    assert len(host.ups()) == 2


@pytest.mark.parametrize("flaw", ["crashes", "nobuild"])
def test_a_bad_release_is_rolled_back_on_the_canary_and_goes_no_further(host, flaw):
    bad = host.release(compose_yaml="v2", flaw=flaw)
    assert host.deploy().returncode == 1
    assert (host.version(CANARY), host.version(SECOND)) == (host.first, host.first)
    assert host.ups() == [f"up {CANARY} {bad}", f"up {CANARY} {host.first}"]
    assert "rolled back" in host.sent()

    host.deploy()
    assert len(host.ups()) == 2, "the same bad release must not be tried again"

    (host.source / flaw).unlink()
    fixed = host.release(compose_yaml="v3")
    assert host.deploy().returncode == 0
    assert (host.version(CANARY), host.version(SECOND)) == (fixed, fixed)


def test_a_bot_stopped_by_hand_is_left_alone(host):
    (host.root / SECOND / "stopped").touch()
    release = host.release(compose_yaml="v2")
    host.deploy()
    assert host.ups() == [f"up {CANARY} {release}"]


def test_local_changes_stop_the_deploy_and_survive_it(host):
    edited = host.root / CANARY / "compose.yaml"
    edited.write_text("edited by hand")
    host.release(compose_yaml="v2")
    assert host.deploy().returncode == 1
    assert edited.read_text() == "edited by hand"
    assert host.ups() == []
    assert "local changes" in host.sent()


def test_an_unreachable_github_is_not_a_failure(host):
    host.release(compose_yaml="v2")
    host.origin.rename(host.origin.with_suffix(".gone"))
    assert host.deploy().returncode == 0
    assert (host.ups(), host.sent()) == ([], "")


def test_only_the_latest_backups_are_kept(host):
    old = host.root / "backups" / "auto"
    for day in range(1, 8):
        (old / f"2026010{day}-000000").mkdir(parents=True)
    manual = host.root / "backups" / "deploy-by-hand"
    manual.mkdir()
    host.release(compose_yaml="v2")
    host.deploy()
    kept = sorted(path.name for path in old.iterdir())
    assert kept[:4] == [f"2026010{day}-000000" for day in range(4, 8)]
    assert len(kept) == 5
    assert manual.exists()
