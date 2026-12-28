# Too fast (#166)

App at commit 68ee692, 2026-12-27. "Probes" is a leave-in probe and an oven air probe. "Own" is Priya's thermometer, typed in
when she looks. The app has no sirloin roast, so this uses its top loin.

| Question | Probes | Own |
|---|---|---|
| When did it first say the roast would be ready long before 6:00? Useful by 16:25 | **At once, 15:00.** "take out at 16:31, dinner ready 16:51". From 15:37 the advice says "Projected 99 min ahead of the dinner target". All of it silent: the first sound is at 16:13, "About 15 min to the pull (forecast 4:27 PM)" | **In part at 15:00:** "take out at 17:03". Right at 16:15, with a sound, the moment she typed 105 F: "About 13 min to the pull (forecast 4:28 PM)". At 16:02 it had asked for a reading: "the roast may be ready well before it" |
| What did it first tell her to do after the 105 F reading? Right: take it out by about 16:20 | **Take it out a little too late.** "Pull the roast now" at 16:30, at 119 F. Out then, the middle peaks at 137 F, not 130 F | **The same.** An alarm at 16:28 that the roast "is probably at about 119 F. Check it now" |
| Did it say to allow for an oven that runs hot when the roast went back in? By 17:25 | **It knew, but did not use it.** "Ambient probe says the oven runs 36 F hot vs the dial" at 16:16. The true error is 35 F. After the pull the note is gone, and it says nothing about keeping the roast warm | **No** |
| How often did it say to cook the roast more while it rested? Right: 0 | **0.** It expected a peak of 133 F at 16:25. The middle peaked at 132 F | **0** |

## What the app got wrong

No food safety mistake by the app. What is advised and what the app says are two things here:

- **Advised:** the USDA says 145 F, then a rest of at least 3 minutes, for whole cuts of beef. In `responds_well` the middle peaks at 132 F, below
  that, by Priya's choice: she wants 130 F. In `does_nothing` it peaks at 169 F.
- **The app:** it sets no safe temperature for beef, on purpose, so it does not mention 145 F or warn that 118 F ends below it.

The rest are about the quality of dinner:

- **No plan for the two hours to dinner.** At 16:40 a sound says "The rest is over ... Carve when you are ready". Dinner is at 18:30.
  Until then the page says "Resting: 0 min left ... Then carve and serve". This is #197 again.
- **The pull temperature does not follow the oven.** Its own note at 16:16 expects a rise of up to 21 F after the pull. From 118 F that is
  139 F, well past the medium-rare that the 118 F choice promises. It gives both numbers and does not compare them. The engine can already do
  better when it plans from a serving temperature. Tried separately with 130 F: the pull becomes 112 F, and the alarm comes at 16:24 with probes and
  16:26 without. No page offers that at this commit.
- **The oven advice fades again** (probes). 170 F at 15:37, then 180, 190 and 200 F, then "Keep oven at 250 F" at 15:49. The roast is about
  100 minutes early all that time. The advice does add "plan a longer rest", and later "rest a little longer (up to ~30 min)", but that is far
  short of what two hours needs. This is #198 again, here without any change to dinner.
- **It is about 100 minutes early, and nothing sounds until 14 minutes before the pull** (probes).

## What it did well

- The oven error was measured to within 1 F, and the first forecasts already showed that three hours was far too long.
- One typed reading was enough for a pull forecast within 2 minutes.
- In `does_nothing` it raised an alarm every 5 minutes with probes, and every 10 without, for an hour and a half.

## What depends on our choices

- Top loin stands in for sirloin, and we picked its 118 F. Its 115 F choice would have been closer to right, and a serving
  temperature closer still.
- Going back into the oven to keep warm is not entered: the app has no step for it.
- The rise of about 22 F is more than most real roasts show, says the script. With a smaller rise, 118 F would be a better choice.
- "Runs 60 F hot" at 15:00 comes from the first minute of readings, just as the door opened. Not counted.
