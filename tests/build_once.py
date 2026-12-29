"""Build slow test data once per test run, however many pytest-xdist workers need it."""
from __future__ import annotations

import os
import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

WAIT_S = 300.0      # the simulated history takes about 12 s alone, and has taken over 2 minutes on a busy CI machine


def run_folder(tmp_path_factory) -> Path:
    """A folder that is new for each test run and that all its workers share."""
    base = tmp_path_factory.getbasetemp()
    return base.parent if "PYTEST_XDIST_WORKER" in os.environ else base


def build_once(folder: Path, build: Callable[[Path], None], wait_s: float = WAIT_S) -> Path:
    """`folder`, filled by `build(folder)` in the first process that asks. The others wait for it, then only read it.

    A build that failed or was killed is not tried again: every caller gets the reason. The lock is a SQLite one
    because it is in the standard library, works the same on Windows, and the system frees it if its process dies.
    """
    result = folder.with_name(folder.name + ".result")      # read and written only by the holder of the lock
    with closing(sqlite3.connect(folder.with_name(folder.name + ".lock"), timeout=wait_s, isolation_level=None)) as lock:
        try:
            lock.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as e:
            raise RuntimeError(f"could not get the lock to build {folder.name} within {wait_s:g} s: {e}") from e
        if not folder.exists():
            folder.mkdir()
            try:
                build(folder)
            except BaseException as e:
                result.write_text(f"failed: {type(e).__name__}: {e}", encoding="utf-8")
                raise
            result.write_text("ok", encoding="utf-8")
        outcome = result.read_text(encoding="utf-8") if result.exists() else "was stopped before it finished"
    if outcome != "ok":
        raise RuntimeError(f"the one build of {folder.name} for this test run {outcome}")
    return folder
