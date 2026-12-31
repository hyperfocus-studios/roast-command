"""Shared test setup."""
from __future__ import annotations

import logging
import os
from collections import Counter
from pathlib import Path

import pytest
from unit_shard import deal, read_shard

ROOT = Path(__file__).parents[1]


def pytest_configure(config):
    config.addinivalue_line("markers", "scenario(*numbers): the test checks something the cooking scenario issues (#162) need; see docs/SCENARIO_COVERAGE.md")


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    """With ``UNIT_SHARD=1/2``, keep only the files of that part (tests/unit_shard.py)."""
    shard = os.environ.get("UNIT_SHARD")
    if not shard:
        return
    try:
        part, parts = read_shard(shard)
    except ValueError as e:
        raise pytest.UsageError(str(e)) from None
    files = [item.path.relative_to(ROOT).as_posix() for item in items]
    dealt = deal(files, parts)
    config.hook.pytest_deselected(items=[item for item, f in zip(items, files, strict=True) if dealt[f] != part])
    items[:] = [item for item, f in zip(items, files, strict=True) if dealt[f] == part]


def pytest_terminal_summary(terminalreporter):
    """In a part, print the time each slow file took: the numbers to put in tests/unit_shard.py."""
    if not os.environ.get("UNIT_SHARD"):
        return
    took = Counter()
    for reports in terminalreporter.stats.values():
        for r in reports:
            if hasattr(r, "duration") and hasattr(r, "nodeid"):
                took[r.nodeid.split("::")[0]] += r.duration
    if took:
        terminalreporter.section(f"seconds by file ({took.total():.0f} in all)")
        for file, s in took.most_common():
            if s >= 5:
                terminalreporter.line(f"{s:6.0f}  {file}")


@pytest.fixture(autouse=True)
def _restore_roastcmd_logger():
    """Put the `roastcmd` logger back as it was after each test.

    The server and cook CLI entry points add a timestamped handler to it (#143). Without this, a test
    that runs one of them would leave that handler and the INFO level in place for every later test.
    """
    lg = logging.getLogger("roastcmd")
    handlers, level = list(lg.handlers), lg.level
    yield
    lg.handlers[:] = handlers
    lg.setLevel(level)
