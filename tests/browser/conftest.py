"""Runs one part of the browser tests, so CI can share them between jobs (.github/workflows/tests.yml).

``BROWSER_SHARD=1/4`` runs the first of four parts. Tests are dealt out in turn, so every test is in exactly one
part. Without it, all the tests run.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

HERE = Path(__file__).parent


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    shard = os.environ.get("BROWSER_SHARD")
    if not shard:
        return
    part, parts = (int(x) for x in shard.split("/"))
    if not 1 <= part <= parts:
        raise pytest.UsageError(f"BROWSER_SHARD={shard}: the part must be between 1 and {parts}")
    mine = [item for item in items if HERE in item.path.parents]
    skip = {id(item) for i, item in enumerate(mine) if i % parts != part - 1}
    config.hook.pytest_deselected(items=[item for item in items if id(item) in skip])
    items[:] = [item for item in items if id(item) not in skip]
