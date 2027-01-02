# Roast Command web server

`python -m roastcmd.server` runs the cook (engine, cook store, radio, clock) and serves the
command center to every screen on the LAN. Interface: `docs/VIEW_STATE.md`.
Install once: `pip install -r requirements.txt` (FastAPI + uvicorn).

## Running it

| What | Command |
|---|---|
| Live cook with the ThermoPro probes | `python -m roastcmd.server --radio` (add `--gain 49.6` if the TP-07S drops out) |
| Resume the latest cook recorded here (or the given ones) | `python -m roastcmd.server --radio --resume [COOK_ID ...]` |
| Demo: synthetic 4-rib, cold-start 250 F cook at 60x | `python -m roastcmd.server --demo [--speed 60] [--seed 7] [--loop]` |
| Demo with two simulated cooks on one clock (below) | `python -m roastcmd.server --demo --cooks 2 [--shared-oven]` |
| Demo with a year of simulated past cooks (below) | `python -m roastcmd.server --demo --history` |
| Replay a recorded cook | `python -m roastcmd.server --replay COOK_ID [--speed 60]` |

Other options: `--host` (default `0.0.0.0`, all interfaces; a name given here is also answered to), `--port` (8433), `--exe` (rtl_433
path), `--probes` (`data/probes.json`), `--data` (cooks directory; replay reads from it, demo
writes to a temp dir unless given), `--gain`, `--radio-args` and `--radio-sim`/`--sim-speed` (a stand-in or simulated
radio, see below), `--seed` and `--loop`, `--ask-resume` (offer to resume the unfinished cooks from the last 24 h),
`--open` (open the control page in the browser), `--allow-sleep` (live mode: do not keep the PC awake) and
`--allow-host NAME` (also answer to this host name; repeatable; see "What the server refuses"). `--key` sets the
control key (or `ROAST_KEY`); it is hidden from `--help`, but it works.
`python -m roastcmd.server --help` lists the rest.

Live mode without `--resume` starts with no cook (`cook_id: null`); start one from the setup
page (`POST /api/cook`). With `--radio`, rtl_433 starts with the server, and each probe's readings
go to `data/cooks/<id>/` of the cook that holds the probe (below). If rtl_433 fails, the server
keeps running: you get a notice, `radio.running` turns false, and manual readings still work. Starting
or resuming a cook tries the radio again.

## Several cooks at once

Starting or resuming a cook adds it to the ones already running; it no longer replaces them
(a cook that is already `done` is closed then). Each cook has its own commands, state, socket and
forecast schedule, so a slow forecast for one never delays the other (`docs/VIEW_STATE.md`,
"Several cooks"). `GET /api/overview` lists the active cooks; `POST /api/cooks/{id}/close` stops
holding one without changing its files.

The dashboard and phone pages take a cook id (`/?cook=<id>`, `/phone.html?cook=<id>`). Opened without
one they work as before while one cook is active; with two they go to the overview, `/cooks.html`,
which links to each cook's pages. The setup page lets you pick the new cook's probes.

### What if the plan changed

`GET /api/cooks/{id}/what_if` answers what a change would do to a running cook. It changes and saves nothing, so it needs no control key.

* The changes, at least one: `oven_f` (the set point from now on), `dinner_time` (`18:30` or ISO 8601), `pull_temp_f` or `serve_temp_f`,
  `rest_min`, `rest_uncovered` (`true` or `false`). After the pull only the rest and the dinner time can change, and from the sear on only the
  dinner time.
* The answer is `{cook_id, now, phase, changes, current, changed}`. `current` and `changed` have the same shape, both forecast at `now`:
  `plan`, `prediction` (as in `docs/VIEW_STATE.md`, but with only four `fitted_params`), `end_of_rest` and `gray_band_in` (inches at the pull, before a sear;
  null where the app does not show it). The `notes` in `changed` are about that plan, not about the roast in the oven.
* `end_of_rest` is the center when the rest ends, `{temp_f, rise_f, rest_min, kind}`. `kind` is `modeled`, or `counted` with a serving
  temperature: the rise the plan counts on up to the plate, with the sear if there is one. Else it has `why_not`, for example when the meat probe is silent
  or may have moved.
* A forecast that never reaches the pull temperature has no times.
* 400 with a `message` for a bad value or a change that comes too late, 404 for a cook that is not running. One question is worked out at a
  time, and more than 8 at once get a 503.

### One radio, probes assigned to cooks

The server runs one rtl_433 for every cook. `data/probes.json` says which transmitter is which
probe (unchanged); the server says which cook holds each probe:

* `POST /api/cook` takes the cook's probe ids: `{"probes": ["rib-1", "rib-2", "air-a"], ...}`.
  If it names none and no other cook is running, the cook gets every probe in the map, as before.
  With another cook running it must name them (`[]` for none).
* A probe another running cook holds is refused (409) unless the request says `"move": [id]`, or,
  for an oven air probe in an oven both cooks share, `"share": [id]`. A meat probe is in one cook only.
* `GET /api/radio/heard` lists the devices the radio has heard since the server started that send a temperature (#114). With the control
  key it lists ours and the neighbors'; without it only ours, and `others` counts the rest (their ids are the
  neighbors', as in the raw log export): `{radio, running, full, others, devices: [{transport, model, device_id, band, ours, first_heard, last_heard, seconds_since,
  packets, packets_per_min, rssi_db, rssi_weakest_db, snr_db, signal_scale, rssi_age_s, battery_pct}]}`, ours first, then the
  most recently heard. `packets_per_min` is over the last 5 minutes and `rssi_weakest_db` over the last 10. Signal is
  rtl_433's own scale (`dbfs`), so compare devices, not units from another receiver. A Bluetooth thermometer (`transport` `ble`) has `signal_scale` `dbm`: one advertisement strength in dBm measured before it connected (it stops advertising once connected), and `rssi_age_s` says how long ago (a Combustion probe is never connected to, so its strength comes with each reading); never draw it on the dBFS scale. `battery_pct` is null for a
  device that does not report one (the ThermoPro radio probes do not). Without a radio: `{radio: false, ...,
  devices: []}`. Only devices the decoders in the rtl_433 command can decode, and that send a temperature, are heard at all.
  Each device also has `status` (`connected`, `weak` or `lost`, by the same limits as the pages' probe words: silent
  90 s is weak, 180 s lost, and a signal-to-noise ratio under 10 dB on rtl_433's scale is weak; `heard.py` and
  `LINK` in `web/js/util.js` are kept equal by a test), `rssi_avg_db`, `signal_drop_db` (how much weaker the last five
  minutes are than the best five minutes this run) and a `hint` when that drop is 10 dB or more (a guess for now: it
  says the distance, the oven door or the battery may be the cause, and leaves the battery out for a device that reports
  its own), and from the models table `name`, `tested` and `battery_reported` (null for a model not in it). The reply
  also has `summary`: `{ours, others, connected, weak, lost, not_heard, radio_silent, start_error, receiver_error, receiver_message, worst}` for a dashboard card. It starts
  from the probe map: `ours` counts the map's transmitters, and `not_heard` is those nothing has been heard from since the
  server started (a flat battery at the start looks like this), which `worst` ranks first, then lost, weak and connected;
  among equals `worst` is one with a hint. "Connected" means the transmitter is heard, not that a probe is plugged in
  (an unplugged jack still counts). When rtl_433 itself prints nothing, every transmitter turns "lost", so the card should
  check `radio_silent` first and say the radio is silent, as the pages do. `start_error` is why the radio is not running (a probe list that is missing or does not load), as in its notice, else null; it never holds the path of the list, which is only in the server log, because no key is needed to read it (#627). The Probes page shows it in place of the advice to restart the server (#584). `receiver_error` is what rtl_433 said when it keeps ending at once without printing (the `usb_open` or `usb_claim_interface` line when another program holds the USB receiver, "No supported devices found" when none is plugged in, otherwise its exit code; #274), otherwise null, and it clears when a run stays alive for 30 s or the radio is started again. `receiver_message` is what is wrong with the receiver in plain words, the same as the notice, and null while `receiver_error` is null; the Probes page and the home card show it with `receiver_error` in place of the advice to check the dongle and the antenna, also for a transmitter that was heard earlier in the cook (#312); the cook gets a notice too, and while `receiver_message` is set the Probes page and the home card say "the radio can't hear anything" in place of the counts, the silence notice, the Probes page and the home card leave out the advice to switch each transmitter off and on (the receiver message is the only advice), and every `not_heard` row's hint says what is wrong with the receiver, not that the battery is flat. A device that is not ours is named with "or a
  similar model", because the TP12 decoder also covers other ThermoPro models. `unheard` lists those never-heard
  transmitters in the shape of a device (with `probes`, `hint` and status `not_heard`, but no signal, first or last heard, or packet fields; `seconds_since` is a placeholder), so a page can show them.
  The setup page's systems check (#603) reads this route: one line for the radio and one for each selected probe. It never blocks Start.
  The 10 dB hint is a guess. In 4,795 packets from our logs (Dec 20 to 23) nothing was weaker than -12.1 dB, which looks like
  rtl_433's detection floor, and our best five-minute averages are -2.3 to +1.4 dB, so the hint can only fire when a probe is
  almost out of range. The logs hold no battery change, so they cannot say whether signal follows a dying battery. The
  simulated `fading` scenario goes to -34 dB, well past what can be received, so it makes the hint look more useful than it is.
  Each of our devices carries `probes`: `{probe_id, probe, label, role, cook_ids, temp_f, read_at}` for
  the probes mapped to it, with the cooks that hold them. Other devices carry `[]`. The Probes page and the Home card read this.
  Each row also has `unnamed`: `[{probe, temp_f, read_at}]`, the probes of a supported model that are in no entry of the
  probe map, for the control key only (`[]` without it). `temp_f` is null for an unplugged probe.
* `POST /api/radio/name` gives one of those probes a new name, or moves an existing name to it (#114; the body and the codes are in
  `docs/VIEW_STATE.md`). The change is saved in the probe map and used from the next packet, without a restart. It is refused, with
  nothing changed, when the transmitter has been silent for 180 s, the probe is unplugged or already named, the name is taken,
  or an active cook holds the name that would move: the pull alarm relies on that probe, so a running cook changes transmitter only
  through the battery question. For the same reason no probe of a new id can be named while a running cook's transmitter of that model
  has not been heard since the new id appeared: a named transmitter is never asked about. A done cook holds nothing back. It is also refused while a battery question is open about that transmitter or name (answer it
  first), and when the map file was changed since the radio started. Undoing an accepted battery question is not built.
* **An empty probe map is a new setup, not an error.** Without `--probes`, a missing `data/probes.json` counts as empty too. The radio
  starts, a notice says to name the probes on the Probes page, and the file is written when the first one is named. A path given with
  `--probes` that does not exist, a damaged file, and a file with no `probes` list still stop the radio with a message that names the file.
* `GET /api/about` gives `{version, source}`: this copy's version and the address of its source code (`SOURCE_URL` in
  `roastcmd/__init__.py`, which a fork changes to its own; a release image opens the commit it was built from, from the `ROAST_SOURCE_COMMIT` environment variable that the release build sets, or a tag named by `ROAST_SOURCE_TAG` when a build sets one; a release is the image of its candidate, so it cannot know its own tag). Settings shows it as "Source and license". Fixture: `web/fixtures/about.json`.
* `GET /api/radio/models` lists the supported probe models (`roastcmd/device_models.py`): `[{transport, model, name, band,
  probes, battery_reported, tested, note}]`. `tested` is `real cooks`, `decoder only` or `untested`.
* `POST /api/probes/assign` with `{"probe_id", "cook_id", "action": "move" | "share" | "remove"}`
  changes one during a cook. Readings already logged stay with the cook that had the probe then: they
  stay in its fit and chart, but from the move on its pull no longer waits for that probe, and it gives
  no warnings about it (`CookEngine.released`).
* Resuming a cook gives it back exactly the probes it holds in the log, even none. A cook from before
  assignments existed, resumed on its own, gets every probe.
* `GET /api/overview` lists every probe with the cooks holding it and its last reading.

Each cook warns about its own probes going quiet; a stopped radio is one notice for everyone.

**A probe that may have moved** (#194) is in doubt until a hand check agrees with it, or until the cook confirms its position with the
`confirm_probe` command (#455): `POST /api/cooks/{cook_id}/command` with `{"cmd": "confirm_probe", "args": {"probe_id": "tp08s-1"}}`. The
confirmation is logged in `events.jsonl`, `undo` takes it back, and it is for the pull only: the safe temperature still needs a reading
from another thermometer (`docs/VIEW_STATE.md`).

**Alerts for the steps after the pull** (`alerts.step_alerts`, #51) are checked on every server tick, not with the
forecast, and need no new readings. They are ordinary notices (`docs/VIEW_STATE.md` "Transport"). Marking the next step takes
an alert down on every page and stops its sound (`alerts.ended_steps`, `alarm_over`).

Whether the oven is at the sear temperature is decided in one place, `CookEngine.sear_oven`, which the forecast,
its notes and the pages' text in the rest and the preheat (State `rest_oven`) use too. With no oven probe reading, the
"check the oven" step and the alarm to start the sear both wait for the end of the rest and the planned preheat.
When the rest ends is also decided in one place, `CookEngine.rest_end`: with a sear, a rest waits for a later dinner, at most until
90 min after the pull (`docs/VIEW_STATE.md`, #398). "The rest" in the table is that one. When the dinner time moves the end of the
rest past an alert that is up, the alert is taken down and sounds again at its new time.

| Alert | Level | When |
|---|---|---|
| Start the sear preheat | `warn` | It is time to (the rest's end less the planned preheat, at least 2 min after the pull), it is not marked, and the oven probe does not already read hot |
| Preheat never marked | `alarm` | The rest is over, the preheat is still not marked, and the oven probe does not read hot |
| Start the sear | `alarm` | The rest is over and the oven probe has reached the sear temperature in the last 10 min and is not now more than 75 F below it. With no recent probe reading: the rest and the planned preheat are both over |
| Oven not at sear temperature | `alarm` | Rest and planned preheat have been over for 5 min and the probe still reads low |
| Sear time is up | `alarm` | The planned sear time after the sear was marked |
| Rest is over | `warn` | Only for a cook with no sear |

Each is raised once, and again only if an undo, a corrected time or a longer rest moves its due time later. After a
resume, alerts from before the stop are not replayed. One that came due in the last 30 min while the app was
down is raised 20 s after the resume, when the pages have connected again. The CLI checks every 20 s while its radio runs,
otherwise each time it shows the status.

Saved cookers are in `data/cookers/` (gitignored). Like `data/radio/`, it sits next to the cooks folder: with
`--data /x/cooks` it is `/x/cookers/`. Back up the parent folder to keep both.

### Cooker profiles

`GET /api/cookers/profiles` (no key) feeds the Cookers page (#135): `{cookers: [...], orphans: [...]}`. `cookers` is each saved cooker as in
`GET /api/cookers` plus `cooks` (how many cooks recorded here name it, for any phase), `moved_in` (`[{id, name}]`, deleted cookers whose data was moved to it, counted in with its own), `status`, `runs` and `forecast`. No prediction uses any of it. Fixture: `web/fixtures/cookers.json`,
made-up ovens from `web/fixtures/make_cookers.py`; run that again after changing the format.

* **`runs`**, oldest first: every closed cook whose `plan.cookers.low_roast` is this cooker, measured from the radio
  air probe heard most
  (`roastcmd/cooker_runs.py`). Left out: imported cooks, cooks still running, and cooks with typed oven readings only. When the
  sear was in another cooker, or the cook was seared and does not say in which, the run ends at the pull.
* **`orphans`**: deleted cookers whose data has not been moved, `{id, name, kind, cooks, runs}` with the two as counts. A deleted
  cooker with cooks or runs keeps its folder; `cooker.json` has `"deleted": true`, and `"moved_to"` once its data is moved.
* **`status`**: `{ready, runs, with_roast}`. `ready` is true once at least 3 runs have forecast scores and the profile's average
  error is below the app's own.
* **`forecast`**: scores of forecasts made with the learned profile. Nothing in the app makes them yet.

`GET /api/cookers/cooks` (no key) lists the cooks that page offers for "Which cooks were in this cooker?" (#432): `{cooks: [...]}`, newest first,
every cook recorded here that went in a cooker or names one. Imported cooks are left out.

| Field | |
|---|---|
| `id`, `name` | `name` is the label, or the cut and weight |
| `start` | When the roast went in, with the offset it was logged with, or null |
| `seared` | The cook's log has a sear |
| `cookers` | `{phase: {id, name}}`, the cooker each phase counts for now: for a deleted one, where its data was moved |
| `busy` | `running` (open in this server) or `unfinished` (started in the last day and not served): it can't be changed. Otherwise null |
| `run` | Whether its air readings give a run. Always false while `running` |
| `saved_runs` | `[{cooker, run}]`, names of the runs with a roast in a `profile.json` that are this cook or from the same day |

`POST /api/cookers/{id}/cooks` (control key) with `{"cooks": {cook id: {"low_roast"?: bool, "sear"?: bool}}}` records the cooker on those cooks
(true) or takes it off (false), and returns `{ok, message, cooker}`. Only `cookers` in each `plan.json` changes: a phase not named, and one recorded
in another cooker when the value is false, stay as they are. A `sear_preheat` recorded in the sear's cooker goes with the sear. 404 when `id` is not
saved, 400 for a cook that is not recorded here or whose plan can't be read, 409 for a `busy` one; then no cook is changed.
A 500 (a full disk) says how many were saved: send it again.
A run in a `profile.json` stays with that cooker, whatever its cook names: change the file to move or remove it.

A cooker's folder can also hold `profile.json`, `{runs: [...], forecast: [...]}` in the same format, for runs that are not cooks
(an empty-oven test), cooks that needed a correction, and all forecast scores. A cook listed there is not measured again. The
whole file is ignored, with a warning in the server's log, if any part is not in this format or a run is listed twice.

Minutes are from the run's first reading unless a row says otherwise. Every `air` is `[[minutes, F], ...]`, thinned.

| Part | Fields |
|---|---|
| run | `id`, `name`, `date`, `empty`, `minutes`, `readings`, `air`, `commands`, `changes`, `holds`, `doors`, `cooldowns` |
| `commands` | `at_min`, `kind` (`setpoint`, `load`, `unload`, `door`, `off`, `other`), `setpoint_f` (null when off), `logged` (false: found in the readings) |
| `changes` | `at_min`, `how` (`cold`, `in`, `up`, `down`), `setpoint_f`, `overshoot_f` (first peak), `at_least` (cut short, so a minimum), `peak_min` and `settle_min` (from the change; `settle_min` is null when not seen), `roast` (one was in), `air` (minutes from the change, F from the set point) |
| `holds` | `at_min`, `setpoint_f`, `offset_f`, `swing_f` (half of peak to trough), `period_min`, `cycles` |
| `doors` | `at_min`, `from_f`, `to_f`, `share` (of the heat above room), `back_min` (from opening), `logged`, `air` (minutes from opening, F from `from_f`) |
| `cooldowns` | Empty runs only: `at_min`, `from_f`, `tau_min`, `air` (minutes from the start of cooling) |
| `forecast` | `run` (its id), `start_min`, `end_min`, `with_f` and `without_f` (average error), `points` |
| `points` | `now_min`, `t_min`, `with_f` and `without_f` (forecast air at each `t_min`), `with_err_f`, `without_err_f` |

`with_f` and `without_f` must come from runs the profile had not learned from, or `ready` means nothing.

Files in `data/radio/` (gitignored, next to `data/cooks/`):

| File | What |
|---|---|
| `assignments.jsonl` | Each cook's chosen probes when it starts (even none), then every change of which cook holds which probe, with its time. Read at startup, so a restart (then `--resume`) gives each cook its probes back. |
| `unassigned.jsonl` | Readings from probes in the map that no running cook holds. They never enter a cook. |
| `rtl433_raw-YYYY-MM-DD.jsonl` | Everything rtl_433 printed, one file a day. Cooks from before keep theirs in their own folder. |

The CLI (`python -m roastcmd.cli ... --radio`) runs the same radio for its one cook, which gets
every probe, and also writes its raw log to `data/radio/`.

After a restart, `--resume A B` (or `--ask-resume`, which offers every unfinished cook from the last
24 h) brings back several cooks.

A damaged line in a cook's `readings.jsonl` does not stop a resume, here or through `POST /api/cook/resume` (#448): that reading is
skipped and stays in the file, the cook gets a `warn` notice that names the file and the line, and the server log says what was wrong
with it. The same goes for a line of `events.jsonl` that is not JSON, usually one cut short by a power cut (#650). It may have been a pull or
another phase, so the notice also says to check the phase and the oven set point. With no phase left in the log it may have been "in the
oven", so the notice says to mark the roast in again and check the set point: until then the forecast is for a roast outside the oven, and there is no pull
alarm. The cook's debrief lists the line under its problems.
Damage to `roast.json` or `plan.json`, or an event that is JSON with a time or phase that makes no sense, still refuses the cook.

### Two roasts in two ovens

Example: a pork rib roast in one oven and a pork loin in the other, each with two meat probes and its
own oven air probe.

1. **Map the probes once**, with the server stopped: `docs/RADIO_SETUP.md`, section 5, "Two ovens, two
   of each model". Name them after the roast and oven, for example `rib-1`, `rib-2`, `air-rib`,
   `loin-1`, `loin-2`, `air-loin`.
2. **Start the server** with the launcher, `Roast Command.cmd`. It starts the radio and opens the
   control page. Keep its window open for the whole cook.
3. **Check the overview** (`/cooks.html`): all six probes should show a
   temperature, each marked "Not in any cook" for now. If one is missing, check that its transmitter is on.
4. **Set up the first cook** on the setup page. Under probes, select only its three: `rib-1`, `rib-2`
   and `air-rib`. (With more than one air probe in the map, the setup page starts with nothing selected,
   so you choose; #109.) Start it.
5. **Set up the second cook** the same way with `loin-1`, `loin-2` and `air-loin`. A probe the first
   cook holds is refused unless you say to move it. For two roasts in **one** oven, select the
   same air probe for both and choose to share it.
6. **Phones:** open the overview on each phone and tap its cook, or open `/phone.html?cook=<id>`.
   Alarms from either cook show on every page, with the cook's name.
7. **If a probe moves** (you put `rib-2` into the loin), reassign it: `POST /api/probes/assign` with
   `{"probe_id": "rib-2", "cook_id": "<loin's id>", "action": "move"}`, or from the
   overview (`/cooks.html`). Its earlier readings stay with the rib roast, and the rib roast's pull no longer
   waits for it.
8. **After a restart** (the PC rebooted, the window was closed): run the launcher again and answer
   `y`. It offers every unfinished cook from the last 24 h, and each cook gets back exactly the
   probes it had.

Demo mode drives `sim.make_cook` through the same session on a virtual clock. Readings arrive as
if from the radio (`tp08s-1`, `tp08s-2`, `tp07s-1`, source `sim`), and the phase events fire on
their own: `in` 3 min after start, `pull` when the simulated probe hits 118 F, `preheat` 2 min
later, `sear` when both the rest and the preheat are over, then `done`. After that the demo
holds, or with `--loop` it starts a new cook. Replay does the same with
`data/cooks/<id>/readings.jsonl` and `events.jsonl` (and the cook folder's `rtl433_raw.jsonl`, for old
cooks whose readings file has no radio readings), into a temp copy.

### Demo with past cooks

`--demo --history` first makes 25 simulated past cooks (`server/demo_history.py`), so Past cooks, the Record and
Notifications have something to show. It works with `--cooks 2` too. The readings are simulated; the forecasts, alerts and
debriefs are what the app makes of them. The dates count back from today and include the last of each holiday. 24 of
the cooks count, one short of Lieutenant, so the demo's own cook earns that rank when it finishes. The server
answers once they are made: 12 s on a Windows desktop, longer with fewer processor cores. They go in the demo's temp folder; with
`--data`, that folder must have no cooks in it.

### Two-cook demo

`--demo --cooks 2` runs two simulated cooks on one virtual clock, for a rehearsal of a two-oven
cook. Both are made by `sim.make_cook`; nothing in them was measured.

| Cook | Profile | Probes |
|---|---|---|
| `demo-rib` | `prime-rib-cold-start`, 4 ribs | `rib-1`, `rib-2`, oven air `rib-air` |
| `demo-loin` | `top-loin-low-slow` (the simulated roast is made boneless, `top_loin`) | `loin-1`, `loin-2`, oven air `loin-air` |

The demo uses these two, not the pork rib roast and pork loin profiles.
The readings go through a simulated radio (`demo.SimRadio`) and the same routing as rtl_433:
each probe is assigned to its cook, and `GET /api/overview` lists both cooks with their probes.
`--cooks 1` (the default) is the one-cook demo above, unchanged.

`--shared-oven` puts both cooks in one oven: one air probe, `oven-air`, held by both cooks. The
loin then uses the rib roast's set point (250 F) and cold start. The air probe follows the rib
roast's oven the whole time, so it does not show the loin's own sear.

`--loop` starts both cooks over 10 minutes after the last item. `--seed` picks the rib roast; the
loin uses `seed + 500`.

### Simulated radio

`python -m roastcmd.server --radio-sim SCENARIO [--sim-speed N]` runs the live server on a made-up radio: no dongle, no
`rtl_433`. A small stand-in (`roastcmd/server/sim_rtl433.py`) prints the JSON lines `rtl_433` would for a TP-08S (id 56)
and a TP-07S (id 3508), at their real intervals, with signal strength, and the server reads them as it reads the real
thing, so `GET /api/radio/heard`, the probe map, relinks and the silence checks all run. It writes its own probe map
(`tp08s-1`, `tp08s-2`, `tp07s-1`) unless `--probes` names one. Scenarios: `basic`, `neighbors` (a neighbor's TP-08S and
TP-07S too), `fading` (our TP-08S gets weak, loses packets, comes back), `dropout` (our TP-07S silent for 5 minutes) and
`battery-change` (our TP-08S stops and a new id appears). `--sim-speed 10` makes packets come ten times as often, but the app's own time limits stay in real time: at speed 10 the
`dropout` silence lasts about 30 seconds, which is too short for a probe to go stale, and `battery-change` still takes 10
real minutes to ask its question. Use speed 1 for those two. The server keeps the simulated cooks and radio log in a new
temp folder (it prints where), never in `data/`, unless you give `--data`. `--sim-speed` and `--radio-args` are refused
when they would do nothing. The
temperatures mean nothing, and the timing and signal are not a model of a real transmitter: it is for trying the
screens and the radio code. Start a cook with those probes as in step 1 above to see readings reach it.

`--exe PROGRAM --radio-args "ARGS"` runs any other stand-in program in place of `rtl_433`, with exactly those arguments.

### Replay check

```
python -m roastcmd.server.replay_check COOK_ID [--data data/cooks] [--every 5]
```

Replays a recorded cook alone, as `--replay` does, and then next to a second, simulated cook (a top
loin) with the radio readings routed by probe assignment. The simulated cook also runs alone. Both
cooks predict every `--every` minutes on every run, and the check exits 1 if either cook's
predictions differ between alone and side by side. It checks both directions: the recorded cook
must not pick up the other cook's readings, and the simulated cook, standing in for a live one,
must not pick up the recorded cook's. A plan changed during the recorded cook (`plans.jsonl`) starts as it was and changes when it did,
as in `--replay`. It reads the cook and writes only to a temp folder.
`tests/test_two_cook_demo.py` does the same with a simulated cook.

## Copying a cook to another machine

```
python -m roastcmd.archive export COOK_ID [-o FILE] [--raw] [--no-names]     # writes cook-COOK_ID.zip
python -m roastcmd.archive export --all [-o FILE] [--raw] [--no-names]       # every finished cook, in one zip
python -m roastcmd.archive import FILE
```

On a page: open the cook under Past cooks and use "Export this cook" (only with the control key). It always leaves out the crew's names and the raw radio log. There is no import button yet.

For several cooks, tap "Select cooks" on the Past cooks list. The zip holds one zip per cook, and each of those imports by itself: unzip the
outer one first. "Select all" and `--all` take the finished cooks recorded here, not imported ones.
The page can't pick a cook it could not read; `--all` tries it and names it as skipped. A cook that can't be exported is left
out, and `skipped.txt` in the zip says which and why. This is for sharing. To back up everything, copy the cooks folder.

The server does the same with `GET /api/cooks/{id}/export`, `POST /api/cooks/export` (several) and `POST /api/cooks/import`, all with the
control key (`docs/VIEW_STATE.md`). A cook can be exported while it is running.

* The raw radio log is left out unless you ask for it (`--raw`, `?raw=1`), because it holds every nearby
  thermometer heard during the cook, not only yours, with their ids, so look before you share it. It comes from `data/radio/`, cut to the cook's time span (from 5 min before its first
  reading or event to 5 min after its last), or from the cook's folder for a cook from before. Nothing needs it unless the cook has no radio readings in `readings.jsonl`.
* `export.json` in the zip holds the cook's GUID, the app versions that opened it (`runs`) and the version that made the zip (`exported_by`).
  An import keeps the GUID, so copies of one cook can be matched even when the import gave it another id. A version from before GUIDs still
  imports the zip. An older cook gets its GUID when it is next opened or exported, and the versions that opened it before that are not known.
* The names of the people on the cook (`roast.crew`, #221) are included by default. Leave them out with `--no-names` or `?names=0`. What
  stays: names in the notes (`notes.txt`, timed notes, event notes) and in the cook's name, which is in the cook id and the zip's file name.
  An import keeps the names it can read and drops the rest, never refusing the cook for them.
* The cook's notes from the past cooks page (`notes.txt`, and `timed-notes.jsonl` for the ones with a time) and its kept alerts
  (`notices.jsonl`) go with it, and so does the history of its plan (`plans.jsonl`, `CONTRACT.md` "Cook storage"). A version from before
  alerts, timed notes or the plan history were exported refuses a zip that has them.
* A damaged line in any of these three `.jsonl` files is left out of the zip without a message, because an import would refuse the whole cook for
  it. The line stays in the cook's own folder, so back up the folder to keep it.
* An import never replaces or merges with a cook. If the id is taken, the cook gets a new one (`...-2`).
* An imported cook has an `imported.json` in its folder, with its original id and the import time. "Resume
  the latest cook" (`--resume`, `--ask-resume`, the API and the CLI) skips it; replay it, or resume it by id.
* The zip is checked before anything is written: only the cook's own files, no folders, at most 32 MB zipped
  and 96 MB unpacked, every line readable, times with a time zone, numbers in a plausible range.
* In demo and replay mode cooks are in a temp folder, so an import there is lost when the server stops.

## Desktop launcher and staying awake

`Roast Command.cmd` runs `python -m roastcmd.server --radio --ask-resume --open`: it offers to
resume the cooks from the last 24 h that never reached `done`, and opens the control page.

It uses `py -3.14`, not `python`: in a terminal where another project's virtual environment is
active, `python` is that environment's and fails with `No module named 'fastapi'`.

In live mode the server keeps the PC and its display awake until it stops (`--allow-sleep`
turns that off). This blocks idle sleep only, not choosing Sleep yourself.

## URLs and the control key

At startup the server prints:

```
  view:    http://192.168.1.23:8433/
  control: http://192.168.1.23:8433/?key=Xy12...
```

In a Docker container the server prints `<this machine's address>` in place of the address, because the container only
knows its own network address. Fill in your host's address, or set `ROAST_PUBLIC_URL` (for example
`http://roast.home:8433`) to have the links printed whole.

Open the control URL on the device you will command from (the laptop or your phone). To move a running cook to your phone,
open Home on the computer using the control link the server printed (not `localhost`: a phone cannot reach it, and the view link
gives a code with no control) and press **Open on phone** on the cook's card: scan the code with the phone's camera. A code
made by a controlling viewer carries the key in the address fragment (`phone.html?cook=<id>#key=<key>`). A fragment is not sent
to the server, and the server's own log has no line with it, but the page then opens `/ws?key=...`, so a reverse proxy's access
log can have the key, as it can for `?key=`. The page removes the key from the address bar after saving it for the tab, but the
browser's history keeps the full link, as it does for `?key=`. On a phone, **Open on phone** opens the phone page directly. Treat that code like the control URL: anyone who scans or photographs it can command
the cook. It is not shown in full screen (the page's own or the browser window's). A view-only viewer's code has no key. The pages also accept the key as `#key=`
where they accept `?key=`. Anyone
with the view URL sees everything but cannot change the cook. The key is new each run; pass
`--key` to fix it, or set `ROAST_KEY` (`--key` wins; spaces at either end are dropped, and empty or blank means a new key each run). Pages: `/` command center, `/setup.html`, `/phone.html`, `/cooks.html` (every cook),
`/debrief.html` (past cooks), `/record.html`, `/notifications.html`, `/probes.html`, `/cookers.html`, `/settings.html`, `/faq.html`, `/assets/...`.

### What the server refuses

The server is plain HTTP for a home network, with two checks against a web page on another site driving it:

* **Host.** A request is answered only if its `Host` is an IP address, `localhost`, a name with no dots
  (`brianserver`, a Docker service name), a name ending in `.local`, `.lan`, `.home`, `.home.arpa` or
  `.internal`, the name given to `--host`, or a name you list. Anything else gets a 421 with this text (the name is the one that was asked for):
  `Roast Command does not answer to the name 'roast.example.com'. Open it by its IP address or local name, or, if this
  is your own address (a reverse proxy, a domain), start the server with --allow-host roast.example.com (or set
  ROAST_ALLOWED_HOSTS=roast.example.com).` This stops DNS rebinding, where
  a hostile site points its own name at your server. Behind a reverse proxy or on a domain
  (`https://roast.example.com`), start with `--allow-host roast.example.com` (repeatable) or set
  `ROAST_ALLOWED_HOSTS=roast.example.com,*.ts.net` (comma separated; `*.` matches any name under that domain).
  In the compose setup (`docs/SELF_HOSTING.md`), add `"--allow-host", "roast.example.com"` to the end of the existing
  `command:` list (replacing the list loses the data folder and the key), or set `ROAST_ALLOWED_HOSTS=roast.example.com` in `.env`
  (`compose.yaml` passes it to the container; see `example.env`). A name like `roast` (the service) has no dots,
  so pages load, but if a proxy sends `Host: roast`, commands and live updates get a 403: pass the public name through.
* **Origin.** A WebSocket, or a POST, PUT, PATCH or DELETE, that carries an `Origin` header is refused (403) unless
  that origin is the request's own `Host`. Requests with no `Origin` (curl, scripts) are not affected. If a proxy
  rewrites `Host`, pass it through unchanged. The refusal is a 403 with the JSON
  `{"ok": false, "message": "Roast Command: this request came from another site, so it was refused."}` (for a WebSocket, the browser never sees a close code: the handshake fails with a 403, also when the host name is wrong).

The server's window shows one warning for each refused name or origin (the first 100 since it started), because a refused
page can only say that it is reconnecting.

Every response carries `Referrer-Policy: same-origin` (the key in a control URL is not sent on to other sites) and
`X-Content-Type-Options: nosniff`. A JSON request body over 256 KB is refused with 413 (cook notes: 64 KB; a cook
import: 32 MB).

An AI agent can read your cooks through this server without the key: see [MCP.md](MCP.md).

## Phones on the LAN, and Windows Firewall

Phones must be on the same Wi-Fi as the PC (not a guest network, which usually isolates
clients). The first time Python binds `0.0.0.0`, Windows Firewall asks whether to allow it:
check **Private networks** and allow. If you dismissed the prompt, either allow
`python.exe` under *Windows Security > Firewall > Allow an app*, or run once as admin:

```
netsh advfirewall firewall add rule name="Roast Command" dir=in action=allow protocol=TCP localport=8433 profile=private
```

Make sure the home Wi-Fi is set to a *Private* network in Windows. To test locally only, use
`--host 127.0.0.1`, which needs no firewall rule.

## Add to the home screen (#55)

`web/manifest.webmanifest` gives the pages a name, icons and a start page, so a phone or computer can add Roast Command to
its home screen or app list. An installed app opens Home (`/cooks.html`) with no address bar. Its icon points at the address
it was added from: if the computer's address changes, add it again. There is no service worker and no offline mode, so with
the server stopped the app shows the browser's own error page.

**Opened from its icon, the app is view only.** The control key is kept for one browser tab or app window (`sessionStorage`),
and the manifest never holds a key. An iPhone copies only cookies into a new home-screen app, and the key is not a cookie
([WebKit](https://webkit.org/blog/14787/webkit-features-in-safari-17-2/)). To control the cook, open the control link: the
window it opens in has control until it closes. That is usually the browser. On Android with HTTPS, Chrome can open the link in
the installed app instead ([web.dev](https://web.dev/articles/webapks)); that window then has control.

What works on plain `http://<lan-ip>:8433`, the usual address at home, and what needs HTTPS or `localhost`:

| Where | Plain http on the home network | HTTPS (`localhost` counts as HTTPS) | Source |
|---|---|---|---|
| iPhone, iPad, iOS 26 or later | Opens as an app: Safari has no requirements for this | Same | [WebKit](https://webkit.org/blog/17333/webkit-features-in-safari-26-0/) |
| iPhone, iPad, before iOS 26 | Opens as an app because the manifest asks for it. WebKit's text does not mention http | Same | Same page |
| Chrome on Android | No install as an app. Chrome's menu can still add a shortcut; whether it opens without the address bar is not known | Installs as an app | [web.dev](https://web.dev/articles/install-criteria), [MDN](https://developer.mozilla.org/en-US/docs/Web/Progressive_web_apps/Guides/Making_PWAs_installable) |
| Firefox on Android | A shortcut that opens in the browser | Same | MDN, same page |
| Chrome on a computer | Chrome says it cannot be installed as an app (`not-from-secure-origin`) | Chrome reports nothing missing. HTTPS itself was not tried | Measured 2026-12-30: Chrome 159, Windows, `localhost` and the LAN address |
| Safari on a Mac (macOS Sonoma or later) | File > Add to Dock works for any site; MDN does not mention http | Same | MDN, same page |

Only the "Measured" row was tried (Chrome's own check; the app was not installed); the others are what the browser makers and MDN say, and no real phone has been tested yet.
An iPhone uses `apple-touch-icon.png` or the manifest's icons; both show the same drawing. The pages have none of Apple's
older `apple-mobile-web-app-*` tags, because the manifest's `display` does the same job.

The browser asks for the manifest without cookies, and the server answers without a key. A proxy in front that asks for
a login can refuse that request; the pages then work but do not install.

## Behavior notes

* Predictions, for each cook on its own: live, at most every 30 s, or right after a command, a typed
  reading, a radio reading that reaches the pull temperature, or an alert in the rest. Demo and replay, every
  virtual minute. `prediction_history` keeps one point per 5 (virtual) minutes. Resuming a cook
  refills it from `predictions.jsonl`. Nothing is added once the cook is done.
* Readings go out in batches, at most once a second. `state` goes out on every change and at
  least every 60 s.
* `schedule` is derived: rest starts at the (predicted) pull. The oven heats to sear
  temperature during the rest, so the sear starts at max(end of the rest, pull + sear preheat), and
  done is the sear start + sear minutes, or now if the sear has run over. On the final rest after the sear, done is when
  that rest was marked, or now while the cut is "NOT SAFE YET" (then the reading that cleared it). An oven probe that reads sear temperature after the pull removes the preheat:
  the sear then starts at the end of the rest, or now if that has passed. Phases that have already happened carry their actual
  time and `estimated: false`.
* `peak_temp_f` comes from the engine (`fitted_params.peak_temp_f`). Before the pull it is the
  planned pull temperature plus the predicted rise. After it, the engine refits the readings up to
  the logged pull and adds the rise to the temperature at that moment, so an early or late pull
  counts and a resumed cook gives the same number. Once the coolest probe has rested 5 min and risen 2 F,
  the model's rest curve is scaled to the rise it has read, so the peak follows the probe (only that one; the
  5 min, 2 F and scale limits are provisional, from two cooks: `engine.LIVE_PEAK_*`). A cut with a fixed
  carryover (`profiles.Cut.carryover_f`, pork) has no peak until then: before the rest its rise is a rule of
  thumb, not a prediction. Chicken never has one (hollow: the model's curve has the wrong shape). Readings
  after `done` count when no sear was logged, and the server keeps predicting for a done cook while such a
  rest may still be rising (`CookEngine.rest_rising`: up to `rest_min` + 45 min after the pull). Pages keep
  the safe temperature next to the peak while a "NOT SAFE" note is out (`notYetSafe` in `web/js/util.js`).
* Example of real demo output mid-cook: `docs/examples/state_demo.json` (from an older version: it lacks fields added since,
  such as `cook_name`, `profile`, `step_alerts` and `rest_oven`).

## Simulations

The setup page can cook the planned roast many times before it goes in (`roastcmd/presim.py`, #283), to show how far the
finish can move and whether to put the roast in earlier. Nothing is saved: a run never touches the cooks folder, a real cook
or the Record.

**What the numbers are not.** The roasts come from the same kind of heat model the engine uses, so a real roast is harder to
predict, and the counts are not the odds of a good dinner. The person is assumed to follow the app's advice right away in a
third of the cooks, 15 min late in a third, and to miss it in a third: there is no data behind that split. The FAQ says all
this (`faq.html#simulations`), and the panel links to it.

On the page these are called "Simulations", and one is a "run".

`POST /api/simulations` needs the control key. The body is `{roast, plan, n}`: `roast` and `plan` as in `POST /api/cook`,
with the same limits, and `n` from 1 to 60 (default 42). Each cook borrows what goes wrong in one of the cooking stories, in
turn. Refused with a 400 and a reason: a plan outside the limits, one without a dinner time or with a serving temperature,
and one that does not reach its pull temperature in 16 hours.

* **A real cook comes first.** With any cook active that is not done (a demo counts), the answer is a 409. A run stops as
  soon as a cook starts.
* **One run at a time,** in at most 4 processes at lower priority. A second waits up to 3 s, then gets an `{error}` line.
* **Nothing is left running.** The processes end with the run, when the page goes away, and when the server stops, also if it
  is killed. A stop ends the run first (`launch.make_server`), so it does not wait for the cooks that are left.

It streams one JSON object a line: first `{n, can_start_earlier_min, t_in, starts_now, dinner, post_pull_min, pull_temp_f,
temp_off_f, safe_temp_f, notes}` (`notes` as in `prediction.notes`), then each cook as it finishes: `{run, seed, story, response, start_min, dinner, delay_min, oven_off_f,
door_min, pull_min, pull_f, early_min, not_safe, off_plan, finished, sets: [[min, set point]], out: [from, power back, on again] | null, did:
[[min, "oven" | "oven_found_off" | "turned_up" | "check" | "own_check" | "slip" | "dies" | "dinner", value]], curve: [[min, temp]]}`, with minutes
from the roast going in. `notes` holds the NOT SAFE warning of a pull that is too low. `response` is what the person does
with the app's advice, `now`, `late` or `missed`. In `did`, `check` is a check with a second thermometer that the app asked for and
`own_check` one it did not; `dies` (the meat probe's battery) has no value.
`start_min` is how late the roast goes in, `dinner` the time dinner ends up at, and `delay_min` how much later against
dinner the story made this cook. `pull_f` is the simulated center temperature, whatever the probe says; `early_min` is how
long before dinner it is finished, negative = late. `not_safe` is the rule of the NOT SAFE warning
(`engine.unsafe_pull_note`) for `pull_f`. `off_plan` is `under` or `over` when `pull_f` is more than `temp_off_f` (5) from the
planned pull temperature, else null. `finished` is false for a cook that is `not_safe` or `under`, or has no pull (a pull after
the 16 hours simulated counts as none): it does not count as finished by dinner, in the finish range or toward an earlier start,
and its `delay_min` is null. The page uses these fields and has no limits of its own.

When fewer than 9 of 10 finish by dinner, an earlier start is worth 10 min or more and there is time for it, the same cooks
run again with that start: `{trying, done}` at the start and after each (the minutes earlier, how many are done), then the result,
`{earlier_min, on_time}`. `run` numbers the cooks from 1 in the order they are started.

**Stopping early.** After 10 s the page estimates the time left. Its Stop button closes the stream, which ends the
run here, and the page keeps the cooks it has. The slipped probe with the advice missed is the second cook to start, so a
pork run that is stopped early still shows that NOT SAFE pull, unless it is stopped before that cook is done. A run that the server ends early has a
last line `{error}`.

`GET /api/stories` returns the stories in `scenarios/stories/` as `[{id, title, fields, story, good_outcome, behind, yours,
trouble, not_cooked}]`: the text as paragraphs, `yours` = what the story does to the user's roast (`trouble`: in a few
words), and `not_cooked` = why it can't be simulated. What each story does is in `roastcmd/presim_stories.py`: a new story
needs an entry there. The Docker image has the stories; without the folder the runs still work, but have no titles or
stories to read.
