"""`build_once`: test data that is built once per run and shared by the pytest-xdist workers."""
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from build_once import build_once

# One process per caller, as with xdist. Each says it is ready, then waits for a line so that all start together.
CALLER = """
import os, sys, time
from pathlib import Path
from build_once import build_once
folder, how = Path(sys.argv[1]), sys.argv[2]
def build(f):
    with open(f.with_name("builds"), "a") as log:
        log.write("built\\n")
    (f / "first").write_text("1")
    time.sleep(0.5)
    if how == "raise":
        raise ValueError("no oven")
    if how == "kill":
        os._exit(9)
    (f / "last").write_text("2")
print("ready", flush=True)
sys.stdin.readline()
try:
    print(sorted(p.name for p in build_once(folder, build, 30).iterdir()))
except Exception as e:
    print(f"{type(e).__name__}: {e}")
"""


def call_together(folder: Path, how: str, n: int = 4) -> list[str]:
    """What each of `n` processes got from asking for `folder` at the same moment."""
    ps = [subprocess.Popen([sys.executable, "-c", CALLER, str(folder), how], cwd=Path(__file__).parent, text=True,
                           stdin=subprocess.PIPE, stdout=subprocess.PIPE) for _ in range(n)]
    try:
        for p in ps:
            assert p.stdout.readline() == "ready\n"
        for p in ps:
            p.stdin.write("go\n")
            p.stdin.flush()
        return sorted(p.communicate(timeout=60)[0].strip() for p in ps)
    finally:
        for p in ps:
            p.kill()
            p.wait()


def test_callers_at_the_same_moment_share_one_whole_build(tmp_path):
    assert call_together(tmp_path / "data", "ok") == ["['first', 'last']"] * 4
    assert (tmp_path / "builds").read_text() == "built\n"


def test_a_failed_build_gives_every_caller_the_reason(tmp_path):
    waited = "RuntimeError: the one build of data for this test run failed: ValueError: no oven"
    assert call_together(tmp_path / "data", "raise") == [waited] * 3 + ["ValueError: no oven"]
    assert (tmp_path / "builds").read_text() == "built\n"


def test_a_killed_build_fails_the_others(tmp_path):
    waited = "RuntimeError: the one build of data for this test run was stopped before it finished"
    assert call_together(tmp_path / "data", "kill") == [""] + [waited] * 3
    assert (tmp_path / "builds").read_text() == "built\n"


def test_the_wait_has_a_limit(tmp_path):
    started, finish = threading.Event(), threading.Event()

    def build(folder):
        started.set()
        finish.wait(30)

    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(build_once, tmp_path / "data", build)
        try:
            assert started.wait(10)
            t = time.monotonic()
            with pytest.raises(RuntimeError, match="could not get the lock to build data within 0.2 s"):
                build_once(tmp_path / "data", build, wait_s=0.2)
            assert time.monotonic() - t < 10
        finally:
            finish.set()
        assert first.result(30) == tmp_path / "data"
