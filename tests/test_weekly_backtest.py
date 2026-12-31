"""The weekly backtest report (scripts/weekly_backtest.py) and the workflow that runs it."""
import csv
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import weekly_backtest as W  # noqa: E402
from roastcmd import backtest  # noqa: E402

WORKFLOW = (ROOT / ".github" / "workflows" / "weekly-backtest.yml").read_text(encoding="utf-8")


def rows(shift=0.0):
    """100 predictions of one cook: far off at first, close at the end."""
    return [backtest.Row("sim1", k / 100, 300 - 3 * k, (50 - k / 2) * (-1) ** k + shift, k % 5 > 0, 30.0, 0.01)
            for k in range(100)]


def run(monkeypatch, out, *args, made=None):
    monkeypatch.setattr(W, "run_synthetic", lambda n, seed, **kw: rows() if made is None else made)
    assert W.main(["--out", str(out), *args]) == 0
    return (out / "report.md").read_text(encoding="utf-8")


def test_weeks_never_share_a_cook():
    weeks = [f"{y}-W{w:02d}" for y in (2026, 2027) for w in range(1, 53)] + ["2026-W53"]
    seeds = sorted(W.seed_for(w) for w in weeks)
    assert min(b - a for a, b in zip(seeds, seeds[1:])) >= W.SEEDS_PER_WEEK >= W.COOKS


@pytest.mark.parametrize("args", [["--week", "2027-W53"], ["--week", "53"], ["--n", "0"], ["--n", "1001"]])
def test_a_wrong_week_or_number_of_cooks_is_refused(args, tmp_path):
    with pytest.raises(SystemExit) as e:
        W.main([*args, "--out", str(tmp_path)])
    assert e.value.code == 2


def test_figures_agree_with_the_backtest_table():
    got, table = W.figures(rows()), backtest.summarize(rows())
    assert f"within +/-10 min): {got['within10_pct']:.1f}%" in table
    misses = [float(m) for m in re.findall(r"MAE +([\d.]+)", table)][:4]
    assert [got[f"miss_q{q}_min"] for q in (1, 2, 3, 4)] == misses
    assert got["cover80_pct"] == 80.0


def test_each_variant_is_what_its_command_runs(monkeypatch):
    seen = []
    monkeypatch.setattr(backtest, "run_synthetic", lambda n, seed, verbose, **kw: seen.append(kw) or rows())
    for _, options, _ in W.VARIANTS.values():
        backtest.main(["--n", "1", *options.split()])
    assert seen == [kw for _, _, kw in W.VARIANTS.values()]


def test_the_report_compares_with_the_newest_other_week(monkeypatch, tmp_path):
    older = run(monkeypatch, tmp_path / "a", "--week", "2026-W51", made=rows(20))
    last = run(monkeypatch, tmp_path / "b", "--week", "2026-W52", made=rows(5))
    same = run(monkeypatch, tmp_path / "c", "--week", "2026-W53", made=rows(9))
    assert "No earlier report" in last
    previous = tmp_path / "previous.md"
    previous.write_text("\n".join([older, last, "Some other comment", same]), encoding="utf-8")
    text = run(monkeypatch, tmp_path / "d", "--week", "2026-W53", "--previous", str(previous))
    assert "the change from 2026-W52, at commit " in text
    now, then = W.figures(rows()), W.figures(rows(5))
    assert f"{now['miss_q4_min']:.1f} min ({now['miss_q4_min'] - then['miss_q4_min']:+.1f})" in text
    with (tmp_path / "d" / "backtest.csv").open(encoding="utf-8") as f:
        records = list(csv.DictReader(f))
    assert [r["variant"] for r in records] == list(W.VARIANTS)
    assert {r["first_seed"] for r in records} == {"202653000"}


def test_an_empty_file_of_earlier_reports_is_fine(monkeypatch, tmp_path):
    previous = tmp_path / "previous.md"
    previous.write_text("", encoding="utf-8")
    assert "No earlier report" in run(monkeypatch, tmp_path, "--previous", str(previous))


def test_a_run_without_predictions_or_a_crash_fails_and_writes_no_report(monkeypatch, tmp_path):
    with pytest.raises(RuntimeError, match="no predictions"):
        run(monkeypatch, tmp_path, made=[])

    def crash(*a, **kw):
        raise ZeroDivisionError
    monkeypatch.setattr(W, "run_synthetic", crash)
    with pytest.raises(ZeroDivisionError):
        W.main(["--out", str(tmp_path)])
    assert not list(tmp_path.iterdir())


def test_real_cooks_go_through(tmp_path):
    assert W.main(["--n", "1", "--week", "2026-W53", "--out", str(tmp_path)]) == 0
    assert "Radio probes" in (tmp_path / "report.md").read_text(encoding="utf-8")


def test_readme_figures_match_the_readme():
    text = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
    assert f"{W.README['within10_pct']} of predictions from the halfway point on" in text
    assert f"in the first quarter the average miss was {W.README['miss_q1_min'].removesuffix(' min')} minutes" in text
    site = " ".join((ROOT / "site" / "index.html").read_text(encoding="utf-8").split())
    assert f"{W.README['within10_pct']} of forecasts from the halfway point on" in site


def test_the_workflow_can_only_read_code_and_write_issues():
    assert re.findall(r"^permissions:\n((?:  .+\n)+)", WORKFLOW, re.M) == ["  contents: read\n  issues: write\n"]
    assert WORKFLOW.count("permissions:") == 1
    assert "pull_request" not in WORKFLOW and "continue-on-error" not in WORKFLOW
    # Reports come from this job's own comments, and only master's figures go on the issue
    assert '.user.login == "github-actions[bot]"' in WORKFLOW
    assert "ISSUE: ${{ github.ref == 'refs/heads/master' && vars.BACKTEST_ISSUE || '' }}" in WORKFLOW
    # `shell: bash` is what turns on pipefail
    assert WORKFLOW.count("shell: bash") == len(re.findall(r"^ +run:", WORKFLOW, re.M))
