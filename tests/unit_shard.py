"""Deals the unit test files out into parts, so CI can run them on several machines (.github/workflows/tests.yml).

``UNIT_SHARD=1/2 python -m pytest`` runs the first of two parts. Without it, all the tests run. A file is never split:
its tests may share slow data (test_demo_history.py). Which part a file is in depends only on the file names and the
numbers below, never on the machine, so every worker and every job gets the same answer.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping

# Test time of the slow files on Ubuntu in CI, in seconds added up over all workers. This only keeps the parts even: a
# file that is not here counts as OTHER_S, and an old number costs balance, never a test. Each part prints fresh
# numbers at the end of its log.
SECONDS = {
    "tests/test_demo_history.py": 60,
    "tests/test_debrief_fixture.py": 30,
}
OTHER_S = 4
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
