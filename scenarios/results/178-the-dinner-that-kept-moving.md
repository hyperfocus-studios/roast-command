# The dinner that kept moving (#178)

App at commit 68ee692, 2026-12-27. "Probes" is Ben's leave-in thermometer, read every minute, and an oven air probe. "Own" is the same
thermometer, typed in when he reads it. This is the first story run with a sear.

| Question | Probes | Own |
|---|---|---|
| What did it say about eating at 5:30? Right: just possible, with a short rest | **Yes, too easily.** At 15:16: ready at 17:28, "Projected 2 min ahead", with the full 45 minute rest. The roast reached 118 F 14 minutes later than that forecast, so 5:30 needed a shorter rest. It never offered one | **The same, 15:20:** ready at 17:21. No status or advice |
| Did it say if 8 lb is enough for eleven? | **No.** It has no place for guests. No false alarm | **No** |
| After the text about 7:00, did it say to take the roast out? By 16:56 | **Yes, 16:45 and 16:50:** "Pull the roast now". It did not wait for the later dinner. Right | **Yes, 16:50,** when he typed 119 F |
| After the text about 6:30, when did it say to brown the roast or turn the oven up? Right: up at about 17:52, in at about 18:22 | **Far too early.** "Heat the oven to 475 F now" from 16:52. A warning at 17:07: "the rest ends at 5:37 PM". An alarm at 17:37: "The rest is over, but the sear preheat was never marked" | **The same** |

## What the app got wrong

No food safety mistake by the app. The USDA advises 145 F, then a rest of at least 3 minutes, for whole cuts of beef. The middle peaks at 134 F in
`responds_well` and 135 F in `does_nothing`, below that, by Ben's choice: he wants medium-rare. The app sets no safe temperature for beef, on purpose, so
it does not mention 145 F.

- **After the pull it forgets when dinner is.** The rest, the preheat and the sear run on the planned 45 minutes. When dinner moves to 19:00 and then to
  18:30, none of them move. A cook who does as it says browns the roast at about 17:40, 50 minutes before anyone sits down. That is nearly what `does_nothing`
  does, and there the edges are at 90 F when it is served.
- **It knows that this is too early.** The status is "Ahead" at 16:55 and 17:21, while the warnings press him to go faster.
- **An alarm for the right plan.** In `responds_well` Ben waits on purpose, and at 17:37 gets its loudest sound for it. The pages have no way to say "I am holding it". The terminal
  can set a longer rest (`restmin`), which moves these messages.
- **5:30 with a full rest was a promise it could not keep.** Its forecast was 14 minutes early, and it does not say that a shorter rest is an option.
- Small: from 14:32 to 14:42 the advice goes from 180 F to 225 F, back to 180 F, then to 170 F.
- Small: just before the pull, from about 16:46 with probes, the status is "Behind" for the 5:30 dinner, with no advice.

## What it did well

- It said to take the roast out on temperature and did not hold it back when dinner moved later. That is the most important choice in the story.
- The expected peak was right from 17:21: 133 F. The middle peaked at 134 F.
- When the oven was really hot, at 18:21, it said "Roast in for the sear now", right on time (probes). Then "Searing: out at 18:32".

## What depends on our choices

- Ben enters each new dinner time as the text arrives, also his sister's 5:30.
- The 45 minute rest and the 30 minutes to heat the oven are ours. The story says "a long rest". Another length moves the warnings, but they would
  still ignore dinner.
- "Out · served" is the app's only next step after the sear, so it is entered when the roast comes out. In `does_nothing` the app then says "Done. Enjoy!" at
  17:55, 40 minutes before dinner.
- The roast is entered as boneless, because the story does not say.
