"""scripts/qa_docker.py, run against a fake `docker`: it keeps away from the real compose project and volume, and says
what went wrong and what it left behind. Nothing here starts the real docker."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import qa_docker  # noqa: E402

# Picks its compose file as Compose does: -f, then COMPOSE_FILE, then the working folder. Containers, volumes and images
# are files in FAKE_DOCKER_STATE. A command that contains FAKE_DOCKER_FAIL (one text per line) fails and does nothing.
FAKE_DOCKER = r'''
import json, os, re, sys
from pathlib import Path

args, state = sys.argv[1:], Path(os.environ["FAKE_DOCKER_STATE"])
with open(state / "calls.jsonl", "a", encoding="utf-8") as f:
    f.write(json.dumps({"args": args, "env": dict(os.environ)}) + "\n")
if any(text and text in " ".join(args) for text in os.environ.get("FAKE_DOCKER_FAIL", "").split("\n")):
    sys.exit("fake reason for: " + " ".join(args))

def after(flag):
    return args[args.index(flag) + 1] if flag in args else None

def add(kind, name):
    (state / kind / name.replace(":", "@")).touch()

def drop(kind, name):
    (state / kind / name.replace(":", "@")).unlink(missing_ok=True)

def names(kind):
    print("\n".join(p.name.replace("@", ":") for p in (state / kind).iterdir()))

if args[0] == "compose":
    file = Path(after("-f") or os.environ.get("COMPOSE_FILE") or "compose.yaml")
    volume = re.search(r"^    name: (\S+)", file.read_text(encoding="utf-8"), re.M).group(1)
    service = after("-p") + "-roast-1"
    if "up" in args:
        add("containers", service)
        add("volumes", volume)
        add("networks", after("-p") + "_default")
    elif "ps" in args:
        print(service)
    elif "down" in args:
        drop("containers", service)
        drop("networks", after("-p") + "_default")
        if "-v" in args:
            drop("volumes", volume)
elif args[0] == "run" and "--name" in args:
    add("containers", after("--name"))
    if after("-v") and not Path(after("-v").rsplit(":", 1)[0]).is_absolute():
        add("volumes", after("-v").split(":")[0])
elif args[0] == "build":
    add("images", after("-t"))
elif args[0] == "rmi":
    drop("images", args[1])
elif args[0] == "rm":
    drop("containers", args[-1])
elif args[:2] == ["volume", "rm"]:
    for name in args[2:]:
        drop("volumes", name)
elif args[0] == "ps":
    names("containers")
elif args[:2] == ["volume", "ls"]:
    names("volumes")
elif args[:2] == ["network", "ls"]:
    names("networks")
elif args[:2] == ["image", "ls"]:
    names("images")
elif args[0] == "inspect":
    print("healthy")
elif args[0] == "logs":
    print("from stdout")
    print("from stderr", file=sys.stderr)
'''


class Fake:
    def __init__(self, folder: Path) -> None:
        self.state = folder / "state"
        for kind in ("containers", "volumes", "networks", "images"):
            (self.state / kind).mkdir(parents=True)
        self.script = folder / "docker.py"
        self.script.write_text(FAKE_DOCKER, encoding="utf-8")
        (self.state / "volumes" / "roast-data").touch()      # someone's real cooks

    def names(self, kind: str) -> list[str]:
        return sorted(p.name for p in (self.state / kind).iterdir())

    def calls(self, *first: str) -> list[dict]:
        rows = [json.loads(ln) for ln in (self.state / "calls.jsonl").read_text(encoding="utf-8").splitlines()]
        return [r for r in rows if r["args"][:len(first)] == list(first)]


@pytest.fixture
def fake(tmp_path, monkeypatch):
    it = Fake(tmp_path)
    real_run = subprocess.run

    def run(cmd, **kw):
        assert cmd[0] == "docker"       # so that nothing here can reach the real one
        return real_run([sys.executable, "-S", "-E", str(it.script), *cmd[1:]], **kw)

    monkeypatch.setattr(qa_docker.subprocess, "run", run)
    monkeypatch.setattr(qa_docker.shutil, "which", lambda name: name)
    monkeypatch.setattr(qa_docker, "http", lambda *a, **k: (0, ""))      # the page checks fail; the run goes on
    monkeypatch.setattr(qa_docker, "FAILS", [])
    monkeypatch.setattr(qa_docker.time, "sleep", lambda s: None)
    monkeypatch.setenv("FAKE_DOCKER_STATE", str(it.state))
    monkeypatch.delenv("COMPOSE_FILE", raising=False)
    return it


def test_the_real_compose_file_and_volume_are_never_used(fake, monkeypatch, tmp_path, capsys):
    decoy = tmp_path / "decoy" / "compose.yaml"
    decoy.parent.mkdir()
    decoy.write_text((ROOT / "compose.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setenv("COMPOSE_FILE", str(decoy))
    monkeypatch.setenv("COMPOSE_PROJECT_NAME", "roast-command")
    monkeypatch.setenv("COMPOSE_PROFILES", "real")
    monkeypatch.setenv("COMPOSE_ENV_FILES", str(decoy.parent / ".env"))
    monkeypatch.setenv("COMPOSE_DISABLE_ENV_FILE", "1")
    monkeypatch.setenv("ROAST_KEY", "a real key")
    monkeypatch.setenv("ROAST_ALLOWED_HOSTS", "real.example.com")
    monkeypatch.setenv("TZ", "America/Los_Angeles")

    qa_docker.main([])

    assert fake.names("volumes") == ["roast-data"]
    calls = fake.calls("compose")
    assert [c for c in ("up", "ps", "down") if any(c in r["args"] for r in calls)] == ["up", "ps", "down"]
    for call in calls:
        args = call["args"]
        file = Path(args[args.index("-f") + 1])
        assert file.is_absolute() and file.parent.name.startswith(qa_docker.P)
        assert Path(args[args.index("--project-directory") + 1]) == file.parent
        assert Path(args[args.index("--env-file") + 1]) == file.parent / ".env"
        assert args[args.index("-p") + 1] == f"{qa_docker.P}-c"
        left = [k for k in call["env"] if k.upper().startswith(("COMPOSE_", "ROAST_")) or k.upper() == "TZ"]
        assert left == []
    assert "left behind" not in capsys.readouterr().out


def test_compose_can_only_be_called_through_the_helper(fake):
    with pytest.raises(ValueError):
        qa_docker.docker("compose", "down", "-v")
    assert not (fake.state / "calls.jsonl").exists()


def test_a_failed_restart_is_a_failed_check(fake, monkeypatch, capsys):
    monkeypatch.setenv("FAKE_DOCKER_FAIL", "restart")
    assert qa_docker.main([]) == 1
    out = capsys.readouterr().out
    assert "FAIL  docker restart" in out
    assert "fake reason for: restart" in out
    assert "ok    healthy again after a restart" not in out


def test_a_failed_build_says_why(fake, monkeypatch, capsys):
    monkeypatch.setenv("FAKE_DOCKER_FAIL", "build")
    assert qa_docker.main([]) == 1
    assert "fake reason for: build" in capsys.readouterr().out


def test_a_failed_pull_says_why_and_tests_the_local_copy(fake, monkeypatch, capsys):
    monkeypatch.setenv("FAKE_DOCKER_FAIL", "pull")
    qa_docker.main(["some/image"])
    out = capsys.readouterr().out
    assert "testing the copy on this machine. fake reason for: pull some/image" in out
    assert fake.calls("run") and not fake.calls("build") and not fake.calls("rmi")


def test_a_failed_pull_with_no_local_copy_stops_and_says_why(fake, monkeypatch, capsys):
    monkeypatch.setenv("FAKE_DOCKER_FAIL", "pull\nimage inspect")
    assert qa_docker.main(["some/image"]) == 1
    assert "no local copy: fake reason for: pull some/image" in capsys.readouterr().out
    assert not fake.calls("run", "-d")


def test_a_failed_compose_up_says_why(fake, monkeypatch, capsys):
    monkeypatch.setenv("FAKE_DOCKER_FAIL", " up -d")
    assert qa_docker.main([]) == 1
    out = capsys.readouterr().out
    assert "FAIL  docker compose up" in out
    assert "fake reason for: compose" in out


def test_an_unhealthy_container_shows_both_log_streams(fake, monkeypatch, capsys):
    monkeypatch.setattr(qa_docker, "wait_healthy", lambda name: False)
    qa_docker.main([])
    out = capsys.readouterr().out
    # the first container, the restart, the demo, the compose service and the ./data folder
    assert out.count("from stdout") == out.count("from stderr") == 5


def test_logs_that_cannot_be_read_say_why(fake, monkeypatch, capsys):
    monkeypatch.setattr(qa_docker, "wait_healthy", lambda name: False)
    monkeypatch.setenv("FAKE_DOCKER_FAIL", "logs")
    qa_docker.main([])
    assert "fake reason for: logs" in capsys.readouterr().out


def test_failed_cleanup_lists_what_is_left(fake, monkeypatch, capsys):
    monkeypatch.setenv("FAKE_DOCKER_FAIL", "down -v\nvolume rm\nrmi")
    (fake.state / "containers" / f"{qa_docker.P}9-demo").touch()        # another run's: not ours to report
    qa_docker.main([])
    out = capsys.readouterr().out
    p = qa_docker.P
    assert "docker compose down failed: fake reason for: compose" in out
    left = out[out.index("left behind"):]
    for what in (f"container {p}-c-roast-1", f"volume {p}-data", f"volume {p}-compose-data", f"network {p}-c_default",
                 f"image {qa_docker.P.replace('smoke-', 'smoke:')}", "fake reason for: volume rm"):
        assert what in left
    assert f"{p}9" not in out
    assert "roast-data" not in left


def test_cleanup_that_cannot_be_checked_says_so(fake, monkeypatch, capsys):
    monkeypatch.setenv("FAKE_DOCKER_FAIL", "volume ls")
    qa_docker.main([])
    assert "could not check for a volume left behind: fake reason for: volume ls" in capsys.readouterr().out
