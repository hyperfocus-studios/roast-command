# Calibration test: can P(anomaly) be carried from reading to reading?

December 26, 2026. Windows 11, Python 3.14, `master` at `abbef37`. Offline only: nothing in the app changed.

**Short answer: mostly yes, with two conditions.** The detector must track how far off the forecast's heating rate is, and the forecast must know
about logged oven changes up to now. Then readings land in the tails about as often as they should. The tri-tips still show short runs.

## Cooks

Real: beef (Dec 19), pork (Dec 20), two tri-tips (Dec 22, same oven, same time), prime rib (Dec 25). Judged with noises learned on the other days only.
Simulated: 20 from `sim.py`, 36 judged in 3D, with noises learned on 45 others. One-minute means, before the pull, once a probe has warmed 10 F.

## Do readings land where they should?

A good result is 10% above P90, 10% below P10, and 10% of readings that follow a P90 reading also above P90.

| Real roasts | Above P90 | Below P10 | Above P90 right after one | Longest run in a tail |
|---|---|---|---|---|
| Forecast as issued, 15 min ahead | 25% | 7% | 99% | 100 min |
| Level tracked | 10% | 7% | 39% | 13 min |
| Level and rate tracked | 9% | 10% | 24% | 8 min |
| The same, oven log up to now | 10% | 10% | 18% | 5 min |

Simulated cooks, last row: 11 to 14% above, 7 to 8% below, 13 to 17% after one. By roast, last row: beef and prime rib are fine; the tri-tips (62% and 60%)
and one pork probe (50%) still run.

## A saved forecast is not enough

A forecast saved 15 minutes ago does not know about an oven change logged since. Both tri-tips were flagged about 10 minutes after the logged change
from 220 to 300 F. So the detector has to ask the forecast: "without the last 15 minutes of meat readings, but knowing the oven log, how much should this probe rise now?"
That is a question to the forecast, not a change to how it is built. The engine answers it today.

## False alarms and faults (oven log up to now)

An anomaly has one size: F a minute away from the expected rise. Flagged above 90%. Faults were added to the readings; caught means within 15 min, and before any flag on the same cook without the fault.

| Size | Real roasts flagged | Simulated flagged | Real: 20 F / 11 F / 5 F in 10 min | Real: 10 F in 20 min | Real: stuck |
|---|---|---|---|---|---|
| 0.1 | 3 of 5 | 14 of 56 | 42 / 40 / 40 of 42 | 39 of 42 | 41 of 42 |
| **0.2** | **0 of 5** | 4 of 56 | 45 / 43 / 40 of 46 | 39 of 46 | 44 of 46 |
| 0.3 | 0 of 5 | 2 of 56 | 43 / 41 / 37 of 46 | 36 of 46 | 36 of 46 |
| 0.5 | 0 of 5 | 2 of 56 | 40 / 37 / 25 of 46 | 19 of 46 | 4 of 46 |

Typical time to a flag: 4 min. Simulated cooks caught nearly every fault at every size.

## Read these numbers with care

- **The design was chosen after seeing these cooks.** Rate tracking, the size of 0.2, the cap of 20 times a reading and the oven-log question all came from looking at them. This is not a blind test.
- 0.2 flags 7% of simulated cooks, over the first trial's limit of 5%.
- Five real roasts, all with an oven probe. The two tri-tips are nearly one case.
- The faults are simple ones added by the script. No real fault has been tested.
- Not tested: swapped or put-back probes, unlogged oven changes, lost packets, no oven probe, chicken, the rest. Not yet compared with the first trial's check.
- `detector.py` prints catch rates that are too high: it counts a flag the cook would have raised anyway. Use `known_oven.py` for those.

## Run it again

```
PYTHONPATH=. py -3.14 scripts/anomaly/calibration.py <cooks folder>
PYTHONPATH=. py -3.14 scripts/anomaly/detector.py <cooks folder> <cache file>
PYTHONPATH=. py -3.14 scripts/anomaly/known_oven.py <cooks folder> <cache file>
```

About 100 s each; the last two reuse their cache file. Keep it out of the repo: it holds real cook readings.
