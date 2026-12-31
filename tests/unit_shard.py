"""Deals the unit test files out into parts, so CI can run them on several machines (.github/workflows/tests.yml).

``UNIT_SHARD=1/2 python -m pytest`` runs the first of two parts. Without it, all the tests run. A file is never split:
its tests may share slow data (test_demo_history.py). Which part a file is in depends only on the file names and the
numbers below, never on the machine, so every worker and every job gets the same answer.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping

# Test time of the slow files on Ubuntu in CI, in seconds added up over all workers. This only keeps the parts even: a
# file that is not here counts as OTHER_S, and an old number costs balance, never a test. Each part prints fresh
# numbers at the end of its log; CI machines differ two to three times in speed, so look at a few runs.
SECONDS = {
    "scenarios/tests/test_simulate.py": 156,
    "tests/test_engine.py": 89,
    "tests/test_scenarios.py": 87,
    "tests/test_profile_check.py": 67,
    "tests/test_simulation_routes.py": 66,
    "tests/test_demo_history.py": 65,
    "tests/test_server.py": 56,
    "tests/test_two_cook_demo.py": 54,
    "tests/test_debrief_fixture.py": 42,
    "tests/test_presim.py": 32,
    "tests/test_mcp_tools.py": 21,
    "tests/test_serve_temp.py": 21,
    "tests/test_build_icons.py": 17,
    "tests/test_ble_bridge.py": 16,
}
OTHER_S = 3
# Part 1 also runs the backtest: about 25 s in which the four test workers do nothing.
BACKTEST_S = 100


def deal(files: Iterable[str], parts: int, seconds: Mapping[str, float] = SECONDS) -> dict[str, int]:
    """The part (from 1) of each file: the slowest file first, each to the part with the least to do so far."""
    load = [BACKTEST_S] + [0] * (parts - 1)
    dealt = {}
    for file in sorted(set(files), key=lambda f: (-seconds.get(f, OTHER_S), f)):
        i = load.index(min(load))
        load[i] += seconds.get(file, OTHER_S)
        dealt[file] = i + 1
    return dealt


def read_shard(text: str) -> tuple[int, int]:
    """``"1/2"`` as (1, 2)."""
    try:
        part, parts = (int(x) for x in text.split("/"))
    except ValueError:
        raise ValueError(f"UNIT_SHARD={text}: write it as part/parts, such as 1/2") from None
    if not 1 <= part <= parts:
        raise ValueError(f"UNIT_SHARD={text}: the part must be between 1 and {parts}")
    return part, parts
