# Copy style

How to write the words users read: pages, alerts, chart text and the FAQ. Colors, type and icons are in
[DESIGN_SYSTEM.md](DESIGN_SYSTEM.md).

This guide is the copy style authority across the application. Local exceptions may exist, such as the invitation letter, which
has its own, more theatrical voice ([tone.md](onboarding/letter/tone.md)). An exception should not be used outside its intended
scope.

## The voice

The app sounds like mission control: calm, exact and sure of what it says. The user reading the copy is cooking, often with their hands
full, so each line has to work at a glance.

## Rules

When two rules conflict, safety comes first, then truth, then the action, then brevity.

### 1. State it plainly

Leave out "about", "roughly", "usually" and "a cautious guess". Give the number or the instruction.

| Instead of | Write |
|---|---|
| Serve at about 130°F when you carve, after the rest and the sear | Serve at 130°F |
| Usually runs hot after a change. Give it up to 20 minutes to settle. | Runs hot after a change. Allow 20 min to settle. |

- **Keep the mark on an estimate.** If "about" is the only sign that a number stands in for a reading, don't just delete it. Say
  "estimated" instead: "Past the pull by an estimated 8°F" (rule 2).
- **Food-safety lines are exempt** from this rule (rule 5).

### 2. Plain must still be true

If a line is false without its "usually", don't just delete the word. Show the measured numbers.

| Instead of | Write |
|---|---|
| Usually within 10°F of the set point. | Median offset: −4°F. Range: −21 to +20°F. |

- Show a forecast's uncertainty as its range (the 80% window), not as a hedge word. An alert can
  give one time.
- When an estimate stands in for a missing reading, say that it is an estimate. Users must never take it for a reading:
  "Estimated center: 128 F. No meat reading for 25 min."
- Label a planned value as planned: "Planned preheat: 15 min". In an instruction, give the clock time: "Turn the oven on at 3:40 PM."
- "May" is fine for a cause the app can't confirm. Give the evidence: "It may have moved: its reading jumped from 96 F to 118 F in
  2 min."

### 3. Lead with the action

When users need to do something, the first words say what. The reason comes second, and only if it helps them act.

| Instead of | Write |
|---|---|
| About 15 min to the pull (forecast 4:10 PM). Get ready to take the roast out. | Pull roast in 15 min. |
| Sear time is up: take the roast out now. | Take the roast out now. Sear time is up. |
| The rest and the planned preheat are over, but the oven probe reads only 430 F of 500 F. Check the oven. | Check the oven. It reads 430 F and should be at 500 F. |

- **Say only what the next step needs.** Leave out what the app will do later, such as "An alarm sounds when it gets there".
- **Put steps in the order users do them, and name the thing:** "Heat the oven to 500°F now. Take the meat probe out before the
  roast goes back in." With only "take the probe out", users could remove the oven probe that is watching the preheat.

When there is nothing to do, state the status and stop: "The radio is not running". If the status is already on screen,
leave the line out.

### 4. Be concise and don't repeat

- Don't repeat a heading, a label or a nearby value in a sentence.
- Keep panel values to the value: "Serve at 130°F", with no explanation after it.
- If a line explains how to use something, first try a clearer label. Then the line can go.

### 5. Safety must be clear

Clear beats short here. Don't trim a food-safety line to match these rules, and don't joke in one.

- Never say or hint that food is safe, or that the app is certified or approved. Report the reading and tell users to check.
- Keep "Before serving, confirm the final temperature in the thickest part with a thermometer you trust" and lines like it.
- Naming the safe temperature is fine: "NOT SAFE YET. The center reads 141°F and must reach 145°F." Always give the next step too: "If
  it stalls, put it back in the oven."
- When a reading reaches the safe temperature, report it and keep the check: "The meat probe reads 165°F, the safe temperature for
  chicken. Before serving, confirm the final temperature in the thickest part with a thermometer you trust."
- At the serving temperature with no sear left, "Carve now" is fine with "check with a thermometer you trust" beside it. If a sear
  is still planned, give the sear step instead. "Safe to eat" is never fine.
- Say in the PR when a change touches safety text.

## Charts

- **Label the axes, units included:** "Deviation from set point, °F", running up the side.
- **Legends name the thing and nothing else:** "Bottom oven", not "One change, bottom oven".
- **A subtitle states a finding:** "Half the heat is gone in 30 min". With no finding, leave it out. Cut one that explains how to read the chart, such as
  "Each line is one change. Zero is the set point.", and label the axis instead.
- **Keep a caption to one line:** "Prime rib, Dec 25, 120 min in: off by 6°F with the profile, 17°F without".
- **Analysis pages may use technical titles,** such as "Peak overshoot by set point". Pages used during a cook use everyday words.

## Errors, empty pages and confirmations

- **An error says what went wrong, then how to fix it:** "Could not load the cook profiles, so a cook can't be started yet. Check
  that the server is running, then reload this page." The problem comes first here, because the fix makes no sense without it.
- **If users' typed work is still there, say so** right after the problem, and don't suggest a reload that would lose it.
- **An empty page says what will appear there:** "No alerts yet. When a cook raises a warning or an alarm it is listed here."
- **A confirmation names the action and the item, then says what is kept or lost:** "Remove this oven? Past cooks that used it are
  kept."

## FAQ

- Answer the question in the first sentence, then give the best advice for the problem.
- Leave out stories about our own cooks and how the code works, unless that is the question.
- An answer doesn't need to repeat the on-screen message, but it must not contradict it.

## Mechanics

- US spelling. Short sentences. No exclamation marks or emoji.
- Sentence case for headings, labels and buttons: "Start cook". Capitals are for phase buttons (PULL, SEAR) and
  alarm states (NOT SAFE YET, PULL NOW).
- A button names its action: "Save notes", not "OK". In a sentence, users "tap" it.
- Temperatures on pages are "130°F", with no space. Messages written in Python use "130 F" today; match the lines around yours.
- Clock times are "4:10 PM". Durations are "25 min". Ranges use "to": "155 to 165".

## Words we use

| Use | For | Not |
|---|---|---|
| pull | Taking the roast out of the oven at the end of the low roast | Taking a probe out: write "take the probe out" |
| pull temperature | The center temperature to pull at ("pull temp" where space is short) | target temp |
| serving temperature | The center temperature when it is carved | final temp (the safety line in rule 5 keeps "final temperature") |
| meat probe, oven probe | The two kinds of probe | "the probe", when it could be either |
| set point | What the oven is set to ("set 225°F" where space is short) | setpoint, dial temperature. "Dial" is only the knob: "Check the dial" |
| rest, sear preheat, sear | The steps after the pull | |
| cook | One roast from setup to served | A person: write "you" on screen and "users" in docs |
| center | The middle of the thickest part, in sentences ("Core" is for labels: the big readout, chart legends, field names) | |

## Changing copy

1. Search for the old words in `web/`, `roastcmd/` and `tests/`. The same message can appear on several pages, and tests check some
   of the wording.
2. Check every number and claim against the code.
3. Put before and after text or screenshots in the PR.

Some older text doesn't follow this guide yet. Fix it when you are already changing that text, or in a PR of its own.
