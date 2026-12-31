"""The weekly backtest: new simulated cooks each week, and a report of how close the forecast was.

    python scripts/weekly_backtest.py                       # this week's cooks (several minutes)
    python scripts/weekly_backtest.py --week 2026-W53       # the cooks of an earlier week again
    python scripts/weekly_backtest.py --n 2                 # a quick try

.github/workflows/weekly-backtest.yml runs it on Mondays (#222). It writes report.md and backtest.csv to --out and
only reports: no figure makes it fail and it changes nothing. A crash, or a run without predictions, does fail.

`--previous` is a file with the text of earlier reports. Each report holds its own figures as CSV, so the newest one
from another week is what this week is compared with.
"""
from __future__ import annotations

import argparse
import csv
import io
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from roastcmd.backtest import Row, run_synthetic, summarize  # noqa: E402

COOKS = 80
SEEDS_PER_WEEK = 1000   # cook k of a week has seed + k, so weeks must be further apart than the number of cooks
MARKER = "<!-- weekly-backtest -->"

# name: (heading, options of `python -m roastcmd.backtest`, what they pass to run_synthetic)
VARIANTS = {
    "manual": ("Manual entry", "", {"oven_sp_f": 200.0, "radio": False}),
    "wet": ("Manual entry, wet surface", " --wet", {"oven_sp_f": 200.0, "radio": False, "evap_tau_h": (8.0, 20.0)}),
    "radio": ("Radio probes", " --radio", {"oven_sp_f": 200.0, "radio": True}),
}
# column: (row label, unit)
FIGURES = {
    "within10_pct": ("Within 10 min, from halfway on", "%"),
    "miss_q1_min": ("Average miss, first quarter", " min"),
    "miss_q2_min": ("Average miss, second quarter", " min"),
    "miss_q3_min": ("Average miss, third quarter", " min"),
    "miss_q4_min": ("Average miss, last quarter", " min"),
    "cover80_pct": ("Pull time inside the 80% window", "%"),
}
README = {"within10_pct": "90%", "miss_q1_min": "45 min"}   # keep equal to README.md (a test checks)
COLUMNS = ["week", "commit", "variant", "first_seed", "cooks", "predictions", *FIGURES]


def this_week() -> str:
    year, week, _ = datetime.now(timezone.utc).isocalendar()
    return f"{year}-W{week:02d}"


def seed_for(week: str) -> int:
    """The first seed of an ISO week such as 2026-W53. No two weeks share a cook, in any year."""
    m = re.fullmatch(r"(\d{4})-W(\d{2})", week)
    if not m:
        raise ValueError(f"{week!r} is not a week like 2026-W53")
    year, number = int(m[1]), int(m[2])
    datetime.fromisocalendar(year, number, 1)   # raises for a week that year does not have
    return (year * 100 + number) * SEEDS_PER_WEEK


def figures(rows: list[Row]) -> dict[str, float]:
    """The headline figures, from the same rows and limits as `summarize`."""
    err = np.array([abs(r.err) for r in rows])
    frac = np.array([r.frac for r in rows])
    parts = {"within10_pct": (err <= 10)[frac >= 0.5] * 100.0,
             "cover80_pct": np.array([r.covered for r in rows]) * 100.0}
    for q in range(4):
        parts[f"miss_q{q + 1}_min"] = err[(frac >= q / 4) & (frac < (q + 1) / 4 if q < 3 else True)]
    empty = [name for name in FIGURES if len(parts[name]) == 0]
    if empty:
        raise RuntimeError(f"no predictions to work out {', '.join(empty)} from")
    return {name: round(float(np.mean(parts[name])), 1) for name in FIGURES}


def to_csv(records: list[dict]) -> str:
    out = io.StringIO()
    w = csv.DictWriter(out, COLUMNS, lineterminator="\n")
    w.writeheader()
    w.writerows(records)
    return out.getvalue()


def last_run(text: str, week: str) -> dict[str, dict]:
    """The records of the newest report in `text` that is not from `week`, by variant. Empty if there is none."""
    for block in reversed(re.findall(re.escape(MARKER) + r".*?```csv\n(.*?)```", text, re.S)):
        records = list(csv.DictReader(io.StringIO(block)))
        if records and all(r.get("week") and r["week"] != week for r in records):
            return {r["variant"]: r for r in records}
    return {}


def report(records: list[dict], tables: dict[str, str], n: int, before: dict[str, dict]) -> str:
    first = records[0]
    week, seed = first["week"], first["first_seed"]

    def cell(record: dict, name: str) -> str:
        text = f"{record[name]:.1f}{FIGURES[name][1]}"
        old = before.get(record["variant"], {}).get(name)
        return f"{text} ({record[name] - float(old):+.1f})" if old else text

    out = [MARKER, f"### Weekly backtest, {week}", "",
           f"Simulated cooks with seeds {seed} to {seed + n - 1}, at commit {first['commit']}.", "",
           "| | " + " | ".join(VARIANTS[r["variant"]][0] for r in records) + " | README (manual entry) |",
           "|---" * (len(records) + 2) + "|"]
    for name, (label, _) in FIGURES.items():
        out.append(f"| {label} | " + " | ".join(cell(r, name) for r in records) + f" | {README.get(name, '')} |")
    old = next(iter(before.values()), None)
    out += ["", (f"In parentheses: the change from {old['week']}, at commit {old.get('commit')}. " if old else
                 "No earlier report to compare with. ")
            + "Each week has different cooks, so a change of a few points can be chance. The README figures are "
            "from 40 other simulated cooks. Wet surface is a stress test, with a roast that stays wet much longer than "
            "the model expects: the 80% goal in the full tables is not meant for it.",
            "", "<details><summary>Full tables</summary>", ""]
    for r in records:
        heading, options, _ = VARIANTS[r["variant"]]
        out += [f"**{heading}**, {r['cooks']} cooks: `python -m roastcmd.backtest --n {n} --seed {seed}{options}`", "",
                "```", tables[r["variant"]], "```", ""]
    out += ["</details>", "", "<details><summary>Figures as CSV</summary>", "",
            "```csv", to_csv(records) + "```", "", "</details>", ""]
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Backtest this week's simulated cooks and write a report.")
    ap.add_argument("--n", type=int, default=COOKS, help=f"cooks per variant (default {COOKS})")
    ap.add_argument("--week", default=this_week(), help="ISO week that picks the cooks, such as 2026-W53 (default: now, UTC)")
    ap.add_argument("--previous", type=Path, help="file with the text of earlier reports, oldest first")
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "analysis" / "weekly-backtest")
    a = ap.parse_args(argv)
    if not 1 <= a.n <= SEEDS_PER_WEEK:
        ap.error(f"--n must be 1 to {SEEDS_PER_WEEK}, or the cooks would overlap with next week's")
    try:
        seed = seed_for(a.week)
    except ValueError as e:
        ap.error(str(e))
    # Read before the long part, so that a bad file fails at once
    before = last_run(a.previous.read_text(encoding="utf-8"), a.week) if a.previous else {}

    records, tables = [], {}
    for variant, (heading, _, options) in VARIANTS.items():
        rows = run_synthetic(a.n, seed, **options)
        tables[variant] = summarize(rows)
        print(f"{heading}\n{tables[variant]}\n", flush=True)
        records.append({"week": a.week, "commit": os.environ.get("GITHUB_SHA", "local")[:10], "variant": variant,
                        "first_seed": seed, "cooks": len({r.cook for r in rows}), "predictions": len(rows),
                        **figures(rows)})
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "report.md").write_text(report(records, tables, a.n, before), encoding="utf-8", newline="\n")
    (a.out / "backtest.csv").write_text(to_csv(records), encoding="utf-8", newline="\n")
    print(f"Wrote report.md and backtest.csv to {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
