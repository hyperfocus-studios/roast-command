"""The unit tests are dealt out into parts for CI, by file (tests/unit_shard.py)."""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from unit_shard import BACKTEST_S, OTHER_S, SECONDS, deal, read_shard

ROOT = Path(__file__).parents[1]


def collect(shard=None):
    env = {k: v for k, v in os.environ.items() if k != "UNIT_SHARD" and not k.startswith("PYTEST_")}
    r = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "--ignore=tests/browser"], cwd=ROOT,
                       env=env | ({"UNIT_SHARD": shard} if shard else {}), capture_output=True, text=True, encoding="utf-8")
    return r.returncode, [line for line in r.stdout.splitlines() if "::" in line], r.stdout + r.stderr


def test_the_two_parts_add_up_to_every_test_and_no_file_is_split():
    code, everything, out = collect()
    assert code == 0 and any(t.startswith("scenarios/tests/") for t in everything), out
    parts = [collect(shard)[1] for shard in ("1/2", "2/2")]
    assert all(parts)
    assert sorted(parts[0] + parts[1]) == sorted(everything)
    files = [{t.split("::")[0] for t in part} for part in parts]
    assert not files[0] & files[1]


def test_the_workflow_runs_every_part():
    """A part missing from the list in tests.yml would leave its tests out while the required checks stay green."""
    jobs = (ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8").split("  browser-part:")[0]
    lists = re.findall(r"shard: \[(.*)\]", jobs)
    assert len(lists) == 1      # Windows and Ubuntu share it
    shards = lists[0].split(", ")
    assert shards == [f"{i}/{len(shards)}" for i in range(1, len(shards) + 1)]


def test_a_wrong_part_stops_the_run():
    code, _, out = collect("3/2")
    assert code == pytest.ExitCode.USAGE_ERROR
    assert "the part must be between 1 and 2" in out


@pytest.mark.parametrize("text", ["0/2", "3/2", "2", "a/b", "1/2/3"])
def test_a_shard_that_makes_no_sense_is_refused(text):
    with pytest.raises(ValueError, match="UNIT_SHARD="):
        read_shard(text)


def test_a_new_file_is_dealt_out_without_a_known_time():
    dealt = deal([*SECONDS, "tests/test_brand_new.py"], 2)
    assert dealt["tests/test_brand_new.py"] in (1, 2)


@pytest.mark.parametrize("parts", [1, 2, 3])
def test_the_order_of_the_files_does_not_matter_and_the_parts_are_even(parts):
    files = [*SECONDS, *(f"tests/test_other_{i}.py" for i in range(40))]
    dealt = deal(files, parts)
    assert dealt == deal(reversed(files), parts) and set(dealt) == set(files)
    load = [BACKTEST_S] + [0] * (parts - 1)
    for f, part in dealt.items():
        load[part - 1] += SECONDS.get(f, OTHER_S)
    assert max(load) - min(load) <= max(SECONDS.values())
