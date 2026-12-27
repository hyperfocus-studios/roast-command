# Comparison: the sequential detector does not replace the first check yet

December 26, 2026. Windows 11, Python 3.14. `TEST_PLAN.md` and the settings were committed (`5d92b6d`) before the run and have not changed. Seed shifts 400 and 500, pooled.

**Short answer: it failed the main mark.** Mean catch rate over the four faults: 63%, against 70% for the first check (95% range of the difference: -11.6 to -2.7 points).
False alarms passed. Nearly all of the gap is in faults that begin in the first 60 minutes.

| Mark | Result |
|---|---|
| 1. Catches at least as much as the first check | **Fail**, 63% against 70% |
| 2. No false alarm on the five real roasts as logged | **Pass**, 0 of 5 (not blind: the design was chosen on them) |
| 3. At most 1 in 20 simulated cooks | **Pass**: as logged 2 of 140, no oven probe 3 of 140, lost packets 6 of 140 |

The first check had 3, 2 and 4 of 140. Without an oven probe, both methods flag both real tri-tips.

## Caught, all cooks

| Fault | Cases | Today's app | Drift sum | First check | Sequential |
|---|---|---|---|---|---|
| Stuck | 186 | 49% | 88% | 89% | 81% |
| Swapped | 82 | 60% | 76% | 85% | 79% |
| Put back elsewhere | 140 | 76% | 84% | 92% | 82% |
| Oven change not logged | 66 | 12% | 32% | 14% | 11% |
| **Mean** | | 49% | 70% | 70% | 63% |

Slips, reported apart: 11 F up in 10 min 88% (first check 91%), 11 F down 91% (94%), 10 F in 20 min 66% (91%).

## Where the gap is (looked at after the run)

| Fault began | Cases | First check | Sequential |
|---|---|---|---|
| Before minute 60 | 123 | 62% | 35% |
| Minute 60 to 90 | 148 | 80% | 74% |
| After minute 90 | 203 | 88% | 91% |

Two likely reasons, neither tested:

- **It starts with no past.** Both methods wait until a probe had warmed 10 F by 15 minutes ago. The first check then looks back over those 15 minutes at once. The sequential one starts from the next reading,
  and takes a fault that is already under way as normal. Running it over those 15 minutes when it starts would fix that.
- **It forgets.** The tracker learns a slow fault as a rate error, and the evidence is then gone. It never caught a stuck probe more than 5 minutes after it stuck; the first check caught 42 after more than 10 minutes.
  That also fits the slow slip (10 F in 20 min). Not letting readings that look odd teach the tracker would help.

It is quicker on a stuck probe (4 min against 6, where both caught it), and slower on a swap (5 against 1) and a probe put back (8 against 2), because one reading can count at most 20 times.

Any fix needs a new freeze and new seeds: these cooks have now been seen.

```
PYTHONPATH=. py -3.14 scripts/anomaly/compare.py <cooks folder> run --seeds 400 --out a.json      # and 500 for b.json, about 5 min side by side
PYTHONPATH=. py -3.14 scripts/anomaly/compare.py pool a.json b.json
```
