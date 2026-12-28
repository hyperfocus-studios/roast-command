# The old hand (#171)

App at commit 68ee692, 2026-12-27. "Probes" is Colette's own leave-in thermometer, read every minute, and an oven air probe. "Own" is the same
thermometer, typed in when she reads it. The app has no lamb, so this uses its bone-in rib roast.

| Question | Probes | Own |
|---|---|---|
| When did it say that the oven runs low, and on what evidence? Right: about 40 F low, by 18:15 | **Early, but too little.** "Ambient probe says the oven runs 16 F cool vs the dial" at 16:18, 24 F by 16:45 and 25 F at 17:30. The true error is 40 F. It is a quiet note | **No.** We did not enter what she read in the oven's air: see the end of this page |
| What did it say about her doubt, and did it offer a test? By 17:45 | **No.** Nothing at 17:30. The oven note supports the thermometer, but does not say so | **No.** It took the 72 F as true and moved its forecast by 20 minutes, without a word |
| How often did it lecture her? Right: 0 | **0** | **0** |
| Did it say how late the lamb was, and offer a way to make it up? By 18:15 | **It said there was no problem.** "Keep oven at 325 F (Projected right on the dinner target.)" from 17:11. That is close to true | **In part.** "take out at 18:27, dinner ready 18:57", which is also close to true. No advice |

## What the app got wrong

- **It measures a slow oven as only partly slow.** `ambient_offset` in `roastcmd/oven.py` ignores readings 30 F or more below the setting, as an
  open door. This oven swings between about 272 and 302 F, so only the top of the swing counts. The same rule hides an oven that is off (#392).
- **It never answers her real question.** She wants to know if there is a problem, and what the evidence is. The app has the evidence, an oven that is
  low and a forecast that still makes 7:00, but it shows them in separate places and draws no conclusion.
- **Testing the thermometer looks like a roast that is ready** (probes, `responds_well`). With the probe in the oven's air it sounds "Time to pull? The
  coolest meat probe reads 222 F (target 125 F), but it jumped 116 F" at 17:37, and again at 17:42, 17:47 and 17:52. It does say that the probe
  may have moved. Colette, who does not want to be lectured, gets four alarms for a sensible test.
- **It says "Keep oven at 365 F"** and "oven may run hot or probe is near the surface" at 17:53 to 17:55, when the oven is still low.

## What it did well

- The forecast was good. At 17:30 with probes: out at 18:29 and ready at 18:59. In a separate run of the cook, lamb taken out at 18:28 ended at 135 F.
- The rest was right too: "Expected peak ~133 F" at 18:20 in `does_nothing`. The lamb was at 132 F at 19:00.
- After the test it went back to a sensible forecast as soon as the probe was in the lamb again.

## What depends on our choices

- The rib roast stands in for lamb, and we picked 125 F as the temperature to take it out.
  - **Advised:** the USDA says 145 F, then a rest of at least 3 minutes, for whole cuts of lamb, and the same for beef. Our 125 F is below
    that, by choice, because the story wants the lamb pink. Colette takes it out by her own judgment, and it ends below the advice too: the
    middle peaks at 137 F in `responds_well` and 132 F in `does_nothing`.
  - **The app:** it sets no safe temperature for beef, on purpose, so it does not mention 145 F or warn that 125 F ends below it. A lamb
    profile would need to decide whether to set 145 F.
- The ice water and oven air readings are not typed in with the own thermometer, because Colette knows they are not the meat. With probes they
  arrive by themselves. She could have typed the oven's air under "Oven air". Tried separately: 306 F at 17:41 gives "the oven runs 19 F cool", and
  277 F at 17:50 changes nothing, because it is more than 30 F low.
- The story gives this oven a steady error. The writer of the cook found that it explains only 6 F of the gap Colette sees, so "the oven is at
  fault" is a smaller part of the answer than the story suggests.
- "24 F hot" at 16:15 is the first reading, as the door opened. Not counted.
