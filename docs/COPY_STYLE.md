# Copy style

How to write the words users read: pages, alerts, chart text, and the FAQ. Colors, type, and icons are in
[DESIGN_SYSTEM.md](DESIGN_SYSTEM.md).

This guide is the copy style authority across the application. Local exceptions may exist, such as the invitation letter, which
has its own, more theatrical voice ([tone.md](onboarding/letter/tone.md)). An exception should not be used outside its intended
scope.

## The voice

The app sounds like mission control: calm, exact, and sure of what it says. The user reading the copy is cooking, often with their hands
full, so each line has to work at a glance.

## The short form

Alerts, notes, and next steps use one form: **a command, then a short reason. Then stop.**

> Confirm roast still in oven. No meat reading for 20 min.

- **One command.** Give a second only when users do both now: "Pull roast now and mark it pulled."
- **One reason, as a fact.** Leave it out when the command is clear alone.
- **15 words or fewer.** Go over only for a second step, or for readings users must compare.
- **A PULL NOW or CHECK NOW line gives the state and nothing else:** "PULL NOW: pull temperature reached." The state must agree with
  the command beside it. When the probe is in doubt: "CHECK NOW: pull temperature reached, but probe move suspected."
- **Use words a home cook knows.** Readers took "range" for the stove, and did not know "stalls" or "gray band".
- **The command must work alone.** An alert also shows as a banner on other pages, without the note beside it. Only its reason may
  rely on the cook's own page.
- **Put a condition before the step it controls:** "When oven is at 500 F, take meat probe out, put roast in oven, and mark the sear."
  Never order a step that is wrong when the check fails.
- **No "the" before roast, oven, center, probe, or reading.** Setup, the FAQ, and food-safety lines keep it. Lines
  shown before the roast goes in count as setup. Shared lines are exempt: use them word for word.

Leave out:

- a number the screen already shows, such as the reading, the pull temperature, or the countdown. A number in the headline right above
  counts
- a reason the heading beside it already gives
- how the app knows: the model, the estimate's history, how fast a reading jumped (except once, in the first warning)
- a list of possible causes: write "Probe move suspected."
- what happens later, or what another line on the screen says. Shared wording is for different screens: one screen shows a line once

Real edits, as examples:

| Instead of | Write |
|---|---|
| Is the roast still in? Check it with a thermometer now, or mark it pulled. No meat reading for 20 min. | Confirm roast still in oven. No meat reading for 20 min. |
| Pull the roast now. If it is already out, mark it pulled. | Pull roast now and mark it pulled. |
| PULL NOW: the coolest meat probe reads 129 F. Your pull temperature is 129 F. | PULL NOW: pull temperature reached. |

**Write it from nothing.** Trimming an old line keeps its shape. Close it, ask "What do users do now? Why?", and write only that.
Then try deleting each sentence. If users would still do the right thing, it stays out.

## Shared lines

When two messages mean the same thing, they use the same words. Look here before writing a line, and add a line here when a second
message needs it. N is a number or a name. Pages write "°F" where alerts write "F". A condition may come before a shared line ("If ...,")
and the rest stays word for word. If a shared line is false in some state, that state gets its own line.

| When | Write |
|---|---|
| A meat reading is needed | Check center with a thermometer and enter reading. |
| The probe may have moved and the pull is due | Check center with another thermometer before you pull. |
| It is time to pull, first alarm | Pull roast now and confirm meat temperature with a thermometer you trust. |
| The pull alarm repeats | Pull roast now and mark it pulled. |
| Preheat for the sear | Heat oven to N for the sear and mark the preheat. |
| Start the sear | Take meat probe out, put roast in oven, and mark the sear. |
| Start the sear, oven not confirmed | When oven is at N, take meat probe out, put roast in oven, and mark the sear. |
| The rest, until it is over | Leave meat probe in. |
| The rest runs past the planned one to wait for dinner | Tent roast with foil until the sear. It cools while it waits for dinner. (Already tented: "Keep roast tented with foil until the sear.") |
| The same wait leaves the roast cool at dinner | To serve roast warmer, move dinner earlier. It will be cool by N. (With it, the foil line above stops after "until the sear.") |
| Check before carving (food safety) | Before carving, check the thickest part with a thermometer you trust. It must read N or higher. |
| The same, for chicken | Before carving, check the thickest breast and thigh with a thermometer you trust. Both must read N or higher. |
| It may not reach that temperature (food safety; only after a line that names the temperature) | If the temperature stops rising before that, put the roast back in the oven. |
| The same, in a label or an option | Check for N before carving |
| The radio hears nothing | Check the USB receiver, then switch each transmitter off and on, 1 min apart. |
| The radio has stopped | Check that rtl_433 is installed, then restart the server. |
| Something did not load | Could not load N. Check that the server is running, then reload this page. (If the server gave a reason, show that instead. If a reload would lose typed work, leave it out and say the work is kept.) |
| One probe is silent | Check N: plug, distance, and batteries. No reading for N. |
| One Bluetooth probe is silent | Check N: power, distance, and TempPro app closed. No reading for N. |
| The roast is in and no meat probe is read | Check meat probe, then radio or Bluetooth bridge. No meat reading for N min. |
| Reason: no recent reading, or none yet | No meat reading for N. (With none yet, count from when the roast went in.) |
| Reason: a jump | Probe move suspected. |

## Rules

When two rules conflict, safety comes first, then truth, then the action, then brevity.

### 1. State it plainly

Leave out "about", "roughly", "usually", and "a cautious guess". Give the number or the instruction.

| Instead of | Write |
|---|---|
| Serve at about 130°F when you carve, after the rest and the sear | Serve at 130°F |
| Usually runs hot after a change. Give it up to 20 minutes to settle. | Allow 20 min to settle. Runs hot after a change. |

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
  "CHECK NOW: pull temperature reached, by estimate only."
- Label a planned value as planned: "Planned preheat: 15 min". In an instruction, give the clock time: "Turn the oven on at 3:40 PM."
- For a cause the app can't confirm, write "suspected" or "may": "Probe move suspected." Give the evidence once, as the reason in the first warning:
  "Probe move suspected: Meat 1 jumped 22 F in 2 min."

### 3. Lead with the action

When users need to do something, the first words say what. The reason comes second, and only if it helps them act.

| Instead of | Write |
|---|---|
| About 15 min to the pull (forecast 4:10 PM). Get ready to take the roast out. | Pull roast in 15 min. |
| About 15 min to the pull (forecast 4:10 PM). No meat temperature has been entered. Check it with a thermometer now. | Check center with a thermometer and enter reading. Estimated pull in 15 min. |
| Sear time is up: take the roast out now. | Take roast out now. Sear time is up. |
| The rest and the planned preheat are over, but the oven probe reads only 430 F of 500 F. Check the oven. | Check oven. It reads 430 F and should be at 500 F. If it has stopped climbing, take meat probe out, put roast in oven, and mark the sear. |

- **Put steps in the order users do them, and name the thing:** "Take meat probe out, put roast in oven, and mark the sear." With only "take
  the probe out", users could remove the oven probe that is watching the preheat.

When there is nothing to do, state the status and stop: "Early forecast." If the status is already on screen,
leave the line out.

### 4. Keep labels and panels short

- Keep panel values to the value: "Serve at 130°F", with no explanation after it.
- If a line explains how to use something, first try a clearer label. Then the line can go.
- A hint or a detail may be empty. If the label says it all, delete the hint.

### 5. Safety must be clear

A food-safety line is one about the safe temperature or the check before carving or serving. Clear beats short here: don't trim one
to match these rules, and don't joke in one. A pull alert is not a food-safety line, so it uses the short form.

- Never say or hint that food is safe, or that the app is certified or approved. Report the reading and tell users to check.
- Keep the check before carving, in the words of the shared line. For a cut with no safe temperature in the app, such as beef, write
  "check with a thermometer you trust" instead, and never make up a number. The setup page has its own: "Before serving, confirm the final
  temperature in the thickest part with a thermometer you trust."
- Naming the safe temperature is fine: "NOT SAFE YET. The center reads 141 F and must reach 145 F." Always give the next step too: "If the
  temperature stops rising before that, put the roast back in the oven."
- When the readings reach the safe temperature, the note may report that alone: "Reached 145 F at the probe." If only one spot of a
  chicken has been read, keep the check: "One spot reached 165 F. Before carving, check the thickest breast and thigh with a
  thermometer you trust. Both must read 165 F or higher." The exception is the Done screens (dashboard, phone, results): the cook has
  decided, so they state the fact alone, "Only one spot was checked.", or "Only one spot may have been checked." when the app cannot tell.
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

## Errors, empty pages, and confirmations

- **An error on a page says what went wrong, unless the heading beside it does, then how to fix it:** "Could not load the cook
  profiles. Check that the server is running, then reload this page." The problem comes first here, because the fix makes no sense
  without it. An alert still starts with the command.
- **If users' typed work is still there, say so** right after the problem, and don't suggest a reload that would lose it.
- **An empty page says what will appear there:** "No alerts yet. When a cook raises a warning or an alarm it is listed here."
- **A confirmation names the action and the item, then says what is kept or lost:** "Remove this oven? Past cooks that used it are
  kept." To mark a step, ask what has happened and put the action on the button: "Roast out of the oven?" [Mark pulled].

## FAQ

- Answer the question in the first sentence, then give the best advice for the problem.
- Leave out stories about our own cooks and how the code works, unless that is the question.
- An answer doesn't need to repeat the on-screen message, but it must not contradict it.

## Mechanics

- US spelling. Short sentences. No exclamation marks or emoji.
- Use the Oxford comma in a list of three or more: "plug, distance, and batteries".
- Sentence case for headings, labels, and buttons: "Start cook". Capitals are for phase buttons (PULL, SEAR), alarm
  states (NOT SAFE YET, PULL NOW, CHECK NOW), and cockpit labels (FULL, CONTROL, CLOSE, RADIO OFF, CONNECTION LOST).
- A button names its action: "Save notes", not "OK". In a sentence, users "tap" it.
- Temperatures on pages are "130°F", with no space. Messages written in Python use "130 F" today; match the lines around yours.
- Clock times are "4:10 PM". Durations are "25 min". Never use 24-hour times. Ranges use "to" in sentences
  ("155 to 165") and with signed numbers ("−21 to +20°F"), and a dash in other readouts and tables ("3:40–4:25").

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

1. Check the shared lines above. If one fits, use it word for word.
2. Search for the old words in `web/`, `roastcmd/`, and `tests/`. The same message can appear on several pages, and tests check some
   of the wording.
3. Check every number and claim against the code.
4. Run `python scripts/check.py --quick`. It notes a few words this guide rules out, such as "setpoint" and "usually", in text your
   branch adds. It can't judge the rest, and it never asks you to change a food-safety line.
5. Put before and after text in the PR. Add screenshots too where the new text wraps or changes the layout, and for any
   change to one page or a few.

Some older text doesn't follow this guide yet. Fix it when you are already changing that text, or in a PR of its own.
