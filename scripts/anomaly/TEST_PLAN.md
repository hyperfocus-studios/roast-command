# Test plan: the sequential detector against the first trial's check

Written and committed before any fault or cook with these seeds was generated.

## Frozen

- **Sequential detector:** `sequential.py` (size 0.2 F a minute, 90%, chance of a new fault 0.001 a minute, one reading counts at most 20 times, no clip) and the
  noises in `frozen.json`, learned on the real roasts with nothing wrong. Real roasts use the noises of the other days; simulated cooks those of all real days.
- **First check, drift sum, today's rules:** as frozen in the first trial. The first check never saw the prime rib.
- **Faults:** the first trial's `faults.py`, unchanged: stuck, swapped, oven change not logged, put back elsewhere. Same deadlines and same rule for what counts. The prime rib is added,
  with its logged change at minute 126 as the unlogged one.
- Slips (11 F up or down in 10 min, 10 F in 20 min, 15 min to catch) are reported apart: both methods were tuned on slips.

## Cooks

The five real roasts, and simulated cooks with seed shifts 400 and 500 (20 in 2D and up to 60 in 3D each). Neither shift has been used. Each is judged as logged, without the oven
probe, and with lost packets. Both shifts are run and pooled whatever the first one shows.

## The sequential detector replaces the first check if

1. Its mean catch rate over the four faults is at least the first check's, pooled.
2. No false alarm on the five real roasts as logged.
3. False alarms on at most 1 in 20 simulated cooks, for each of the three conditions.

## Known before the test

- Real roasts as logged: no false alarm, on cooks the design was chosen on. So mark 2 is not a blind test.
- The noises for "no oven probe" were learned, but false alarms there were not looked at.
- Swapped, put back, unlogged oven and lost packets have never been tried on this detector.
