# View-state contract: Python server ↔ browser

The server owns the cook. That means the engine, the cook store, the radio and the clock.
Browsers only render what the server sends and post commands back. This document is the
interface between `roastcmd/server/` (server agent) and `web/` (dashboard and 3D agents). Change
it only deliberately, and update the example fixture (`web/fixtures/state.json`) with it.
`web/fixtures/state_safety.json` has the same object for a pork loin before and after it reaches its safe temperature, and for a finished chicken read at one spot.

Base URL: `http://<pc>:8433/`, served on the LAN so the TV, laptop and phones can connect.

## Pages (static files from `web/`)

| Path | Page |
|---|---|
| `/` | Command center. This is mock-up A (`mockups/command-center.html`), wired to live data. |
| `/setup.html` | New-cook setup and planner (mock-up `setup.html`). With `?from=<id>`, that past cook's settings are filled in. |
| `/phone.html` | Phone status view (mock-up `mobile.html`). |
| `/debrief.html` | Past cooks. With `?cook=<id>`, that cook's debrief. Its fixture is `web/fixtures/debrief.json`. |
| `/done.html` | The completed-cook screen (`?cook=<id>`): result, stats and accomplishments of one finished cook, from the debrief and `GET /api/awards?cook=<id>`. The dashboard and phone pages open the same screen over themselves when a cook is marked done (`web/js/done.js`, opened by `banners.js`). Its fixtures are `web/fixtures/debrief.json` (the first finished cook) and the `this_cook` example in `web/fixtures/awards.json`. |
| `/notifications.html` | Kept alerts of every cook and of the app (`GET /api/notices`). With `?cook=<id>`, just that cook's. An alert of a running cook (from the overview) links to its live screen, any other to its debrief. Its fixture is `web/fixtures/notices.json`. |
| `/record.html` | Rank and trophies (`GET /api/awards`). Its fixture is `web/fixtures/awards.json`. |
| `/probes.html` | Every device the radio hears and the supported models (`GET /api/radio/heard`, `GET /api/radio/models`, both in `docs/SERVER.md`). With the control key it names a heard probe (`POST /api/radio/name`, below). Its fixtures are `web/fixtures/heard.json` and `web/fixtures/models.json`. |
| `/cookers.html` | What each saved cooker's runs show (`GET /api/cookers/profiles`, in `docs/SERVER.md` "Cooker profiles"). `#<cooker id>` opens that one; without it, the cooker with the most runs. Its fixture is `web/fixtures/cookers.json`. |
| `/settings.html` | Every setting of this browser. It reads `GET /api/awards` for the looks the Record unlocks. |
| `/faq.html` | Questions and answers (static text, no data). `faq.html#<id>` opens that question. It is not on the phone bar; the setup page links to it (in a new tab) and Home has a link at the foot. |
| `/cooks.html` | Overview of every cook (`GET /api/overview`): cards with links to each cook's pages, cooks that can be resumed, which cook holds each probe, close a cook, move or share a probe. It polls the overview and has no WebSocket, so it shows no notices and plays no alarm sound: alarms sound on each cook's dashboard and phone pages. It does show the radio's open battery-change questions (`radio.relink`) with **Accept** / **Not mine**. |
| `/roast3d/demo.html` | Standalone 3D viewer demo (3D agent). |
| `/assets/*` | The repository's `assets/` folder (glb and cross-section JSON). |

Every page also works with `?fixture=1`, which loads `web/fixtures/state.json` instead of
connecting, and with `?fixture=1&play=1`, which reads `web/fixtures/cook_timeline.json` when that file exists: the dashboard opens on one frame of it and a demo slider moves through it (`web/js/scrub.js`), and the phone page steps through it. The overview (and the cook count on the other pages) reads
`web/fixtures/overview.json` in fixture mode. The fixtures hold one cook's replay (`state.json`'s cook): a page opened with `?cook=<id>` for any other cook shows no cook running, not that replay. `web/fixtures/debrief.json` holds every cook the Record fixture links to, so each link on the Record page opens a debrief (`make_debrief_fixture.py` builds them, with the ids `awards.json` uses). Its `20261114-1410-simulated-stop` has a skipped event line in `problems`.

The dashboard and phone pages take `?cook=<cook_id>`: they open `WS /ws?cook=` and send commands to
`/api/cooks/{cook_id}/command`. Without it they use the bare paths, as before. When the server answers
409, or a socket gets a `cooks` message and is closed (4409), they go to `/cooks.html`. A socket closed with 4404 (that cook is not
active) on a page that named a `?cook=` stays on the page, which says "Cook not found" with a link to `/cooks.html` (#512); with no `?cook=` it goes to `/cooks.html`. The setup
page stays: when the probe map has probes it shows a probe picker built from the overview, and after a start
or resume it opens `/?cook=<new id>`.

## Control vs. view

At startup the server makes a random control key and prints two URLs: a view URL and
`.../?key=<key>`, the control URL. Clients with the key may send commands and get
`can_control: true`; everyone else is read-only. Pages keep the key in `sessionStorage` and
send it as the `X-Roast-Key` header.

## Several cooks

The server can run several cooks at once (#21). Each cook has its own `State`, addressed by its
cook id. A cook is **active** while the server holds it: from when it is started or resumed until
it is closed (`POST /api/cooks/{cook_id}/close`), or until another cook is started or resumed
after it reached `done`. A cook that is done stays active until then, so its page still shows it
and `undo` still works. When a new cook closes it, its pages first get an `info` notice saying so. Cooks on disk that are not active are not addressable; resume them.

The paths without a cook id are the ones today's pages use. They mean "the only active cook":

| Active cooks | `GET /api/state` | `POST /api/command` | bare `WS /ws` |
|---|---|---|---|
| None | The State with no cook | `{ok: false}` (no cook) | The State with no cook |
| One | That cook's State | That cook | That cook |
| Two or more | 409 | 409 | One `cooks` message, then the server closes it (code 4409) |

The 409 body is `{"ok": false, "message": str, "cook_ids": [id, ...]}`. The server never guesses.
A bare socket that was open when a second cook started gets the same `cooks` message and is
closed. A page that gets either should let the person pick a cook (the overview).

| Path | What |
|---|---|
| `GET /api/cooks/{cook_id}/state` | That cook's `State`. 404 with `{ok, message, cook_ids}` if the cook is not active. |
| `WS /ws?cook={cook_id}` | That cook's messages, as below. Not active: one `cooks` message, then closed (code 4404). The socket of a cook that is closed later gets the same. |
| `POST /api/cooks/{cook_id}/command` | A command for that cook (see Commands). 404 if not active. |
| `POST /api/cooks/{cook_id}/close` | Stop holding the cook (control key). Its files stay; it can be resumed. 404 if not active. |
| `GET /api/overview` | The `Overview` below. No key needed. |

`cooks` message: `{"type": "cooks", "cook_ids": [id, ...], "message": str}`, the active cook ids.

```jsonc
// Overview
{
  "now": "...", "speed": 1, "mode": "live", "can_control": false,
  "radio": { "enabled": true, "running": true, "gain": 30, "last_packet": "...", "silent_since": null,  // the one radio
             "relink": [] },          // every open battery-change question (see the cook State)
  "probes": [                         // every probe in data/probes.json; [] without --radio
    { "probe_id": "tp07s-1", "role": "ambient", "label": "oven air",
      "cook_ids": ["20261224-1340-rib"],   // active cooks holding it; [] = unassigned: its readings
                                           // go to data/radio/unassigned.jsonl, not into a cook
      "last_seen": "...", "last_temp_f": 251.0 }   // last radio reading, assigned or not; or null
  ],
  "cooks": [                          // active cooks, in the order they were started
    { "cook_id": "20261224-1340-rib", "name": "Prime rib, medium-rare",  // name: as State.cook_name
      "tag": null,                    // what the name starts with while another active cook has the same one ("Rib 1"), else null
      "phase": "low_roast",           // null only while the cook has been busy since it started
      "profile": { /* as State.profile */ },
      "meat_f": 92.7,                 // coolest meat probe heard within 3 min, or null
      "oven_f": 251.0,                // latest oven air reading heard within 3 min, or null
      "oven_setpoint_f": 250, "pull_temp_f": 118,
      "serve_temp_f": null,           // the serving temperature the pull is worked out from, or null: with one, the pull changes during the cook
      "status": "on_track",           // prediction.status, or null before the first prediction
      "pull_time": "...", "dinner_ready_time": "...",   // from the prediction, or null
      "pull_due": null,               // prediction.fitted_params.pull_due in the low roast: show that the pull is due, not a time
      "probe_ids": ["tp08s-1", "tp08s-2", "tp07s-1"],  // radio probes this cook holds
      "attention": { "level": "alarm", "id": "20261224-1340-rib/n7", "t": "..." } }  // newest alarm or warning
                                      // (level "alarm" or "warn"; id = that notice's id), or null. Dropped
                                      // 10 minutes after `t`. The menu badges a cook you are not viewing
                                      // until the viewer's browser has seen that id (opening the cook counts).
  ],
  "resumable": ["20261223-1700-loin"] // unfinished cooks from the last 24 h that are not active
}
```

A cook busy with a slow forecast answers with the numbers from its last overview.

## Transport

* `GET /api/state` returns a full `State` snapshot (see Several cooks for which cook).
* `WS /ws` (append `?key=` to get control, `&cook=<id>` for one cook) sends:
  * on connect, and after an `undo`: `{"type": "snapshot", "state": State}`, including the full reading history. After an
    undo it goes to every page of that cook, before the new forecast, and readings that came meanwhile follow it (#649);
  * `{"type": "readings", "readings": [Reading, ...]}`, batched, at most once a second;
  * `{"type": "state", "state": State}`, the same as a snapshot but with
    `readings` omitted. It is sent whenever the prediction, events, plan, phase or probe health
    change, and at least every 60 s;
  * `{"type": "notice", "id": str, "level": "info"|"warn"|"alarm", "text": str, "t": iso,
    "cook_id": str|null, "cook_name": str|null, "cook_tag"?: str}`
    for radio relinks, dropouts, a stopped radio, command errors and similar, and the pull
    alerts from `roastcmd/alerts.py` (warn about 15 and 5 min before the forecast pull, alarm
    when the coolest meat probe reaches the pull temperature; and, at most twice, a `warn` that asks for a first meat
    reading while there is none: #231). Pages play a chime for `warn` (unless turned off in the settings)
    and a repeating alarm for `alarm` (`web/js/alerts.js`); `level` is the contract for that.
    Notices from **every** cook go to **every** socket, so an alarm for one cook shows on the
    other's pages: `cook_id` and `cook_name` say which cook it is about (null: about none, e.g.
    the server, or the radio: a stopped radio). A quiet probe is a notice of the cook that
    holds it, and so is a radio notice about probes (the battery-change question and its answer):
    it goes once to each active cook holding one of those probes, so a shared air probe's question
    comes twice, once per cook; with no cook holding them it has a null `cook_id`. The text does not name the cook; with several cooks, pages should show
    `cook_name` with it. `cook_tag` ("Rib 1") is there only while another active cook has the same name: the cook's own
    pages then start the text with it. `id` is unique across cooks.
    A page that connects later gets the `warn` notices of its cook from the last 15 minutes right after its snapshot, the
    time a warning's banner stays on a page (#470). They are the same notices, with the same `id` and `t`, and also
    `"age_s": number`, how long ago in real seconds they were sent. A page shows the banner for the time that is left,
    plays no sound for it, skips a notice it already has, and leaves out one that was dismissed in that browser. A warning
    that is over is not sent (its step alert has ended, the moved probe is settled, the quiet probe is back, the cook
    holds the lost probe again, the cook has left setup), nor is a failed command or forecast (it happened once), nor is an older one with the same text, nor one with a null `cook_id`: State has the radio's condition.
    `alarm` and `info` notices are not sent again; a pull alarm repeats by itself. A notice of any level sent while a page
    is still connecting reaches that page as a new one, without `age_s`. The list is in memory: a server restart or closing
    the cook empties it.
    The alarm for a probe at the pull temp that is a reading to trust (not "pull-doubt", not "check", not a probe that may
    have moved, and not a reading that has stopped: "Confirm roast still in oven") also has `"pull_next": {"ask": str,
    "rest_min": number, "preheat_f": number|null, "preheat": bool, "heat_at": iso|null}` (#586): the question and what Yes
    starts. Yes marks the rest and, for a cook with a sear, the preheat only when `preheat` is true: the oven is due within
    15 min of the pull (the end of the rest less the planned preheat; `rest_oven.heat_at` when dinner stretches the rest).
    Later, `preheat` is false, Yes marks only the rest, and `ask` says to turn the oven to `preheat_f` at `heat_at`. `ask`
    names the oven as the cook's to turn on ("Turn oven to 550 F now.") and, for a preheat now, any other roast that may be in
    it. A page with the control key shows Yes, Earlier (2, 5 or 10 min: the pull is backdated, and the preheat is marked now
    when `preheat` is true) and Not yet; Yes and Earlier send the `pull` command with `{"prompt": true, "preheat": <the preheat of the question on
    that screen>}`, so that they do what it said, also minutes later (#644), and the page takes the question down only when
    the reply is `ok`, otherwise it shows it again with the reason. Not yet sends `silence` with `"snooze_min": 5`: quiet for
    5 min on every screen, then the alarm asks again, with the reading then. Nothing starts before a tap. Other screens show
    the question and SILENCE. A repeat of the alarm has the question again when it still holds.
    A pull alarm also has `"pull_alarm": str`. A missed one is raised again, as a new notice with a new `id`
    but the same `pull_alarm`: every 5 min with the reading now, or every 10 min when there is no recent
    reading (radio over 3 min old, typed in over 10 min for the first request). That goes on until the
    roast is marked pulled, the reason goes away, or the alarm is silenced (the `silence` command). The newest one
    replaces the older ones of its cook, whose readings are out of date.
    A silence covers only the alarm that was silenced, never the rest of the cook:
    a request to check stays silenced until there is a newer meat reading. If the readings then stop
    again, it asks again, at least 10 min after it last sounded. A pull alarm stays silenced until the coolest
    reading has been more than 2 F below the pull, or below it at all for 5 min. Either ends when the pull temperature is
    changed by 2 F or more. `pull_alarm` follows the same rule whether or not the server knows of a silence, so a
    page that can only remember the id stays silent, and sounds again, when the others do. An alarm that nobody
    silenced on the server sounds as soon as a short dip is over, with the same id. An alarm from a probe that may have moved is a separate one: silencing it does
    not silence the alarm that comes when the model's estimate also reaches the pull. After a silence ends, the next
    alarm has a new `pull_alarm`. A server restart forgets silences.
    An alert about a step has `"step_alert": str` instead, its kind: `pull-soon` (both warnings before the pull),
    `first-reading` (asks for a first meat reading; a reading or the pull ends it, and an undo does not raise it again), `preheat`,
    `preheat-missed`, `sear-in`, `oven-late`, `sear-out` or `rest-over`. If it is raised again while up, an `alarm_over` comes first.
  * `{"type": "alerts", "cook_id": str, "alerts_rev": int, "alerts": [Notice, ...]}`, to every socket when a cook's list of
    **active alerts** changes, and for each other active cook right after a snapshot (#561). The list is also in State, as `alerts`
    and `alerts_rev`. It is the one answer to "what holds now": a `notice` starts the sound and goes in the log, the list says when it is over.
    - On it is every notice that has an end: a pull alarm (the newest notice of it), a step alert, a probe that may have moved, a
      quiet probe, a lost probe, no meat reading, and the oven-ready note. Not on it: `info` notices, something that happened
      once (a failed command, the door question), a warning with no end the server knows, and battery-change questions (`radio.relink`).
    - Each is its notice, with the same `id` and `t`, plus `"age_s": number`, its age in real seconds, and `"silenced": true` once the alarm
      was silenced on the server (it still holds). `"pending": true` means that its own notice has not gone out yet: it comes within a
      second, with the sound, so a page does not show it from the list. A step alert that is up when the server restarts is back on the list with the
      same `id` and `t` (not `pull-soon`); every other kind is raised anew while it holds. Ids start again then, so two alerts can share
      an `id`: only `id` and `t` together name one. A silence is forgotten.
    - `alerts_rev` goes up with every change of the list, also across a restart. A notice that is on the list has the number from when it
      was put there. A page ignores a list older than the newest it has, and takes down an alert only when a list **at least as new as that
      alert** does not have it, so a list or State that comes late cannot bring an alert back or take a newer one down. A notice is always shown, also if it comes after
      the list that ended it: an alarm is never dropped for its order. The next State or list takes it down.
    - For its own cook a page also shows what is on the list and it does not have, without sound: a warning for what is left of
      its 15 minutes, an alarm that is not silenced until it is over. If the alert's own `notice` comes after that, it sounds as usual.
      For another cook a list only takes down.
    - `alarm_over`, `notice_over` and `age_s` notices (below and above) say the same in the older way. They stay until part 4 of #561.
  * `{"type": "alarm_over", "pull_alarm": str, "cook_id": str}`, to every socket: that pull alarm no longer holds
    (a reading answered it, the roast was marked pulled, or another alarm took its place). Pages take down its notices and
    banner and stop its sound, and leave every other alarm alone. State has the one that still holds in `pull_alarm`.
    With `"step_alert": str` in place of `pull_alarm`, it ends that cook's alerts of that kind in the same way: a later
    step was marked (the pull, the preheat, the sear, the final rest, done), or a changed time made it due later. `sear-in` stays up when only
    the preheat is marked, unless it went by the planned preheat time and that is now later. An undo of the pull ends all alerts
    for the steps after it; any other undo ends nothing. If the mark that ended an alert is undone, the alert
    is raised again. State has the kinds that still hold in `step_alerts`; for the **other** active cooks, a socket
    gets an `alarm_over` for each kind that is not up right after its snapshot, so a page that was away catches up.
  * `{"type": "notice_over", "id": str, "t": iso, "cook_id": str}`, to every socket: the warning with that notice `id` and `t` (ids can
    repeat after a server restart) no longer holds (a probe that went quiet is back or was moved to another cook, a probe that was moved away is back, the roast is in so the oven-ready note is over). Pages take down its banner and notice. The
    newest 20 are sent again to a socket right after its snapshot, so a page that was away catches up; a page that connects later
    and never had the warning is not sent it (#470, #560).
  * `{"type": "silenced", "cook_id": str|null, "id"?: str, "t"?: iso, "pull_alarm"?: str, "answered"?: true, "snooze"?: true}`, to every socket: a page with
    the control key silenced that alarm (the `silence` command). With `"snooze": true` (Not yet, #586) it is quiet for a few minutes only:
    pages take down the banner of that notice and nothing else, and its repeats are not hushed. Pages take its banner down and stop its sound, on every screen,
    and keep its notice: it was heard, not answered. It is for the notice with that `id` and `t` (ids can repeat after a
    server restart) and, with `pull_alarm`, for every repeat of that alarm of that cook. Anything else that sounds goes on: a
    newer alarm, another cook's, or the same step raised again. A socket gets the newest 20 right after its snapshot, so a page that was away
    catches up; ones that match nothing are to be ignored, but remembered in case the notice comes later.
    With `"answered": true` it is about a battery-change question that was answered (below), not a press of SILENCE: one message for
    each notice of that question (its newest 10), so one for each cook sharing the probe. A socket
    gets the newest 20 of these too, after the others. If the question had taken the
    banner of another alarm of that cook that still holds, a pull or step alarm that nobody silenced, pages bring that one back.
  * After a battery change the radio never switches a probe to a new transmitter on its own: it
    asks with an `alarm` notice that also has `"relink": {"model": str, "old_id": str, "new_id": str}`.
    Pages with the control key show **Accept** / **Not mine** on it, which call
    `POST /api/radio/relink` (below); the CLI answers with `relink yes` / `relink no`. The open
    questions are also in State (`radio.relink`), and pages show the question and its buttons from
    there: a page opened or reloaded after the notice still has it, and a question sent to two cooks
    shows once. An unanswered question is raised again (a new notice) every 20 min while the new
    transmitter is on the air, and withdrawn once it has gone quiet.
  `readings` and `state` go only to sockets of their cook, and to bare sockets while it is the
  only active cook.
* Clients keep the reading history themselves: the snapshot, then appended `readings`
  batches. Every later snapshot replaces it (a reconnect, or an undo: an undone reading must
  not stay on screen). Countdowns tick locally from `now` plus the local time elapsed × `speed`.

## State

All datetimes are ISO-8601 with offset. Temperatures are °F. Any field may be `null` when it is
not known yet, and pages must render `null` gracefully, as "--" or with the panel dimmed.

```jsonc
{
  "now": "2026-12-24T16:12:00-08:00",   // server clock (virtual clock in demo mode)
  "speed": 1,                            // demo/replay time multiplier; 1 = live
  "mode": "live",                        // "live" | "demo" | "replay"
  "can_control": true,
  "cook_id": "20261224-1340-xmas",       // null = no active cook: pages show the setup prompt
  "cook_name": "Prime rib, medium-rare", // short name for this cook: the profile's name without
                                         // " (changed)", else the cut's; null with no cook. While another
                                         // active cook has the same name, both start with what differs: the
                                         // label, else the weight, else the id: "Rib 1 (Prime rib, medium-rare)"
  "phase": "low_roast",                  // setup|low_roast|rest|sear_preheat|sear|done
  "oven_setpoint_f": 250,
  "roast": { /* models.Roast as a dict */ },
  "plan":  { /* models.CookPlan as a dict; dinner_time ISO or null */ },
  "profile": {                       // profiles.display_info(); null when there is no cook
    "id": "prime-rib-cold-start",    // id and name are null for cooks without a known profile
    "name": "Prime rib, medium-rare", // ends in " (changed)" if the cook departs from the method
    "cut": "prime_rib", "cut_name": "prime rib",
    "safe_temp_f": null,             // e.g. 165 for chicken, 145 for pork: must be reached before serving
    "safe_spot": "the thickest part", // what must reach it, for use in a sentence
    "safe_two_spots": false,         // true when safe_spot names two spots that must both reach it (chicken)
    "can_serve_temp": true,          // this cut can be planned from a serving temperature (`servetemp`)
    "visual": "rib_roast"            // 3D look, see web/js/looks.js; unknown = standard roast
  },
  "events": [ { "t": "...", "phase": "low_roast", "oven_setpoint_f": 250, "note": "" } ],
  "readings": [ { "t": "...", "probe_id": "tp08s-1", "role": "meat", "temp_f": 92.7, "source": "rtl_433",
                  "signal": { "scale": "dbfs", "rssi_db": -9.1, "snr_db": 22.4, "noise_db": -31.5 } } ],
                                     // signal: only when the source reports it (see probes)
  "prediction": { /* models.Prediction.to_dict(), or null before the first prediction */ },
  "prediction_history": [            // at most 1 point per 5 min, oldest first
    { "computed_at": "...", "pull_time": "...", "pull_time_lo": "...", "pull_time_hi": "...",
      "dinner_ready_time": "..." }
  ],
  "probes": [
    { "probe_id": "tp08s-1", "role": "meat", "label": "probe 1", "source": "rtl_433",
      "last_seen": "...", "last_temp_f": 92.7, "stale": false,   // stale = silent > 3 min
      // label: from the probe map, else "probe 1", "probe 2" or "oven air"; typed in: "Meat 1 (manual)". Two probes with the
      // same label have the id added: "center (tp08s-1)". Notes and alerts use this name (roastcmd/probe_names.py, #435).
      // NOT SAFE YET says "enter it as Meat 1", or "Meat 1 (manual)" when a radio probe is called Meat 1 too
      "signal": { "scale": "dbfs", "rssi_db": -9.1, "snr_db": 22.4, "noise_db": -31.5 } }
      // signal: of the last reading, or null (manual, sim, or a source without levels).
      // Compare values only within one scale: "dbfs" = rtl_433, relative to the receiver's
      // full scale; "dbm" = Bluetooth LE. Any of the three numbers may be missing.
      // "age_s" (Bluetooth only): seconds before the reading that the strength was measured.
      // Saved with the reading, so it keeps its age after a restart, an import or a replay.
  ],
  "schedule": [                      // planned phase starts; from the engine/plan
    { "phase": "rest", "start": "...", "estimated": true }
  ],
  "radio": { "enabled": true, "running": true, "gain": 30, "last_packet": "...", "silent_since": null,
             "relink": [             // open battery-change questions about this cook's probes, or probes
                                     // no active cook holds (no cook: all of them); [] when none
               { "model": "Thermopro-TP12", "old_id": "53", "new_id": "118",
                 "probe_ids": ["tp08s-1", "tp08s-2"], "text": "tp08s-1 and tp08s-2 have been silent 12 min, ..." } ] },
                                     // enabled/running/gain: the server's one radio. last_packet: the last
                                     // radio reading from a probe this cook holds (no cook: from any probe)
                                     // silent_since: set once rtl_433 has printed nothing at all for 2.5 min while a cook holds probes: to
                                     // the last line it printed, or to when that cook began waiting if later. null again when
                                     // it prints. The pages then call a probe that was still heard at that time "radio
                                     // silent", not "lost". A radio that printed nothing this run is never silent: rtl_433 prints
                                     // nothing when no probe is on.
  "pull_alarm": null,                // id of the pull alarm whose reason still holds, silenced or not; see "Transport"
  "step_alerts": [],                 // kinds of step alert raised and still holding, e.g. ["sear-out"]; see "Transport". After a
                                     // server restart it may name one that was never raised
  "alerts": [],                      // the cook's active alerts, oldest first: each is its notice, with age_s; see "Transport"
  "alerts_rev": 0,                   // the number of that list: a higher one is newer. 0 with no cook
  "moved_probes": [],                // meat probes that may have moved, from the low roast until the sear, e.g.
                                     // [{"probe_id": "tp08s-1", "t": "...", "from_f": 125, "to_f": 148}]; t: when it jumped
  "peak_temp_f": null,               // predicted carryover peak; null without meat readings or a logged pull, for chicken,
                                     // and for pork until it has risen in the rest (see below)
  "rest_oven": null,                 // in the rest and the preheat of a cook with a sear: what to do about the sear oven, e.g.
                                     // {"step": "heat", "rest_over": false, "marked": false, "target_f": 550, "oven_f": 252.1,
                                     //  "rest_end": "...", "heat_at": null, "tent": false, "cool": false}
  "step": {                          // the current step; null with no cook; see "The current step"
    "name": "rest",                  // setup|low_roast|rest|sear_preheat|sear|final_rest|done
    "ends_at": "...",                // when it is planned to end; null for a step with no clock
    "rest_end": "...",               // when the rest is due to end; null until there is a pull or a forecast of one
    "label": "Rest ends in",         // over the countdown
    "headline": "Sear at {2026-12-24T18:30:00-08:00}",   // what to do, and why or how (`detail`); null before the pull
    "detail": "Leave meat probe in.",
    "line": "Resting uncovered · sear at {2026-12-24T18:30:00-08:00}",   // the same in one short line; null before the pull
    "over": { "label": "Rest is over", "headline": "Sear now", "detail": "...", "line": "Sear now" } },   // from ends_at on, or null
  "cookers": {}                      // the saved cookers plan.cookers names, by id: {"top-oven": {"name": "Top oven", "kind": "oven"}}
}
```

### The current step

`step` is the server's one answer to what is going on now, when it ends and what to do (`roastcmd/steps.py`, #561). The dashboard, the phone
page and the alerts go by the same times (`CookEngine.rest_end`, `heated_at` and `sear_end`), so they cannot disagree. Don't work a step's end
or its words out again in a page: use `stepAt(st, now)` in `web/js/step.js`.

* **The words change on time.** At `ends_at`, by the page's own clock (the cook's clock, so replay and demo speeds work), a page shows the words in
  `over` until the next State: "Sear time is up" does not wait for a message. `over` is null when nothing changes then, when the
  time has passed (the words are then right as they are), or when another mark comes first. The low roast has no `over`: the pull is due by a
  reading or the forecast, never by the clock alone, so "Pull is due" comes with a State.
* **A time in the words** is an ISO time in braces. Show it in the page's own time zone: a server in a container is often on UTC.
* **The words are text:** escape them.
* The dashboard shows `label` and `line`, the phone page `label`, `headline` and `detail`. In `setup` and `low_roast` the pages show the pull time
  and `prediction.recommendation` instead. The expected peak on the dashboard is added by the page.
* `ends_at` is the forecast pull in the low roast, the time the roast goes back in during the preheat, and the planned end of the sear: it stays
  there when the sear runs over. `final_rest` (after the sear), `setup` and `done` have none.
* `rest_end` stays the same after the rest: a rest that waited for a later dinner keeps its end in the sear. Once the cook is done it is the planned one.
* An older server does not send `step`. The pages then show the name of the phase, its clock and the check before carving (when done, only while the cook is not safe yet).

Notes for page builders:
* `plan.rest_uncovered` says how the roast rests (bare, or tented with foil). Don't infer it from
  `plan.cold_start`.
* `plan.serve_temp_f` is the serving temperature the cook is planned from, or null: the center when it is carved, so after the sear. When it is set,
  `plan.pull_temp_f` is worked out by the engine and changes during the cook, by several degrees after an oven change:
  always show the latest. It stops changing at the pull. A `pulltemp` command clears `serve_temp_f`. If a new
  cook sends both, `serve_temp_f` wins. For
  these cooks `prediction.fitted_params.carryover_f` is the rise counted on. The sear's part of it is provisional, not calibrated:
  both seared roasts logged so far rose 0.7 to 1.7 F more than the model says (`docs/NEW_PROFILE.md`, step 4; #302).
* `prediction.fitted_params.at_serve_temp` (after the pull) is true in the rest of a cook with no sear while every meat probe reads the serving
  temperature: show "carve now". It goes by the readings since the
  roast last came out of the oven, never the forecast. It is false with a silent or moved radio probe, after a hand check in this rest
  below the serving temperature until that spot is checked again, and for a cut with a safe temperature until every
  probe has stayed at it for 3 min. Other hand checks over 10 min old don't count. Once there, a probe may read up to 1 F lower
  (never below the safe temperature), so the cue does not flicker.
* `prediction.fitted_params.one_spot` (after the pull, #647) is null unless the `one-spot-reached` note stands. `"one"`: every meat reading since
  the roast went in is from one probe that shows no sign of a move, or is a single typed-in reading. `"maybe"`: a hand check, another probe or a
  probe that jumped, or fell and climbed again by more than 5 F, may have read the other spot, as when a hand check settled a silent probe (#605). Once the cook is done the dashboard and
  the phone page say "Only one spot was checked." for `"one"` and "Only one spot may have been checked." for `"maybe"`, and nothing when it is
  missing (an older server). The note itself does not change.
* `plan.cookers` maps a phase to a cooker id. It is left out when the cook names no cookers.
  Show the name from `cookers`, and go by its `kind` (`oven`, `smoker` or `grill`), not by words in the id. An id is
  missing from `cookers` when this server has no record of it, e.g. for a cook from another computer: show the id then.
* The oven preheats for the sear during the rest, so dinner is ready `max(rest_min, sear_preheat_min) +
  sear_min` after the pull. An oven probe that reads sear temperature after the pull removes the preheat: the sear can
  start when the rest ends, or now if it has. Once the pull is logged, a rest before a sear waits for a later dinner: it is
  stretched until the sear ends at `plan.dinner_time`, at most to 90 min after the pull (`MAX_STRETCHED_REST_MIN` in `planner.py`)
  or to `rest_min` if that is longer, and the preheat moves with it (`CookEngine.rest_end`, #398). If that limit still leaves
  dinner early by more than the buffer and the on-track band, `status` is `ahead`. Before the pull the forecast counts the planned rest. `sear_min` 0 means no sear: dinner is ready `rest_min` after the pull,
  `schedule` has no `sear_preheat` / `sear` rows, and those commands are refused. Use `hasSear(plan)`. `schedule` and `prediction.dinner_ready_time` use the same calculation.
* While the roast is in the sear, dinner is never ready before now: a sear that runs over its time moves
  `dinner_ready_time` and `schedule`'s `done` with the clock, and `status` with them (#387). The planned end of the sear is the
  `sear` start plus `sear_min`.
* A `rest` marked in the sear is one of two things (`CookEngine._sear`). Once 75% of `sear_min` is over
  (`SEAR_DONE_SHARE`) it is the final rest: the sear stands (`estimated: false` in `schedule`), dinner was ready at that mark (for a cut with a safe temperature: at the reading that cleared "NOT SAFE YET", and now until one has), `rest_oven` is
  null and no step alert is up. Earlier, it is a return to the rest: the sear is still to come (`estimated: true`). `phase` is `rest` in both; `step.name` is
  `final_rest` in the first (#361).
* `rest_oven` is the engine's answer (`CookEngine.rest_oven`) to what the cook should do about the sear oven. It is null
  outside the `rest` and `sear_preheat` phases, in the final rest after the sear and for a cook with no sear, and it is null in the preheat if no pull was logged. The oven note in `prediction.notes` (the rest note, or in the preheat "Preheating for the sear." and its relatives) agrees with it. There is no such note while an alarm gives the
  step (`in` or `check` with the rest over). It goes by the same check as the alarm to start the sear, so don't judge the oven probe again in a page:
  `step` has the words. It is worked out for each State, so it can be up to one forecast (30 s) newer than the note.
  `rest_end`: when the rest ends, the planned one or the one stretched for a later dinner (as `step.rest_end`). `heat_at`: when to heat the oven in a stretched rest, null in a planned one. `step` is `wait` until then, if the
  preheat is not marked and the oven is not hot. `tent`: the planned rest is over and the roast is still waiting for dinner: say to tent
  it with foil, or to keep it tented (`plan.rest_uncovered` says which). False in a planned rest and once `rest_over`.
  `cool`: the rest is stretched so long that the roast will be cool at dinner: by the model, its center ends the rest 10 F or more below where it was
  at the pull (`COOL_BELOW_PULL_F` in `planner.py`). Say so from the pull on, so the cook can move dinner earlier. It is about how the roast eats, not food safety.
  False in a planned rest, once `rest_over`, for a bird and with no meat reading to fit. The same line is in `prediction.notes`.
  `rest_over`: that rest has ended. `marked`: the preheat was marked (always true in `sear_preheat`). `target_f`: the sear
  temperature, the one logged with the preheat if there is one. `oven_f`: the last oven reading, null with no recent one.
  `step`: `in` (the oven is at sear temperature: roast in when the rest ends, or now if `rest_over`), `heat` (it is not:
  heat it now), `heating` (it is not, but the preheat is marked) or `check` (the rest and the planned preheat are over and there is no recent
  oven reading: it may be there already, so look first; with no oven reading and the preheat marked, `step` stays `heating` until the
  planned preheat is over, as the alarm waits). An older server does not send the field.
  An alarm that is already up can outlast the answer: if the oven cools or its probe goes silent after "Roast in for the
  sear now", `step` changes and the alarm stays until the next step is marked.
* `prediction.profile` is `[[depth_fraction, temp_f], ...]` with 0 = surface and
  1 = thermal center. The 3D cutaway colors from it. The fraction is of the model's effective radius,
  `prediction.fitted_params.effective_radius_in`, not of `roast.girth_in / 2π`: depth in inches =
  fraction × that radius. It is missing before the first fit and after the pull (#122).
* `prediction.core_forecast` is `[[iso, temp_f], ...]`. There is no per-point
  uncertainty yet, so draw the cone from `pull_time_lo` and `pull_time_hi` only, and
  label it as the pull-time range.
* `prediction.notes` are `{code, level, unsafe, text}` (`models.Note`, #561). Show `text`, and go by the other fields, never by the
  words: a reworded note must not change what a page does. `level` is `info`, `warn` or `alarm`. `unsafe` true is a food-safety
  warning ("NOT SAFE ..."): pages must always show it, whatever else they cap (`warnNotes` in `web/js/util.js`). To tell the
  alarms apart, use `code` or `pull_due` below. For one release the pages also take a plain string from an older server, and count one that
  starts with "NOT SAFE" as `unsafe` (`noteList` in `web/js/util.js`). Forecasts saved before this change (`predictions.jsonl`) have plain strings; nothing reads them.

| Note `code` | `level` | When |
|---|---|---|
| `pull-now` | alarm | A meat reading is at the pull temperature |
| `pull-doubt` | alarm | The same, from a probe that may have moved |
| `pull-estimate` | alarm | Only the model says so, with no fresh meat reading |
| `unsafe-plan` | warn, `unsafe` | The planned pull or serving temperature may never reach the cut's safe temperature |
| `not-safe-yet` | warn, `unsafe` | After the pull: the readings do not show the safe temperature |
| `safe-temp-reached` | info | After the pull: they do |
| `one-spot-reached` | info | The same for a cut with two spots, but only one of them was read: the note asks to check both. Also when a radio probe went silent below the safe temperature and a typed-in meat check settled it: a check does not say which spot it read (#605, #606) |
| `oven-start` | warn or info | In setup: the oven against the start the plan assumes. A warning when it is already hot for a cold start, or holds the wrong temperature |
| `never-reaches-pull` | warn | The forecast never gets to the pull temperature |
| `silent-probe` | warn | A meat probe the pull no longer waits for |
| `probes-disagree` | warn | One meat probe reads much hotter than another |
| `pull-too-low` | warn | The roast will rise less than the pull temperature counts on |
| `readings-mismatch` | warn | The readings do not match the forecast |
| `heating-fast` | warn | The roast heats faster than expected |
| `oven-offset` | warn | The oven probe reads away from the set point |
| `serve-plan` | info or warn | The pull worked out from a serving temperature. During the cook, a warning when it is held at its lowest, so the roast may be served hotter |
| `setup-estimate` | info | The estimate before the roast is in |
| `slower-spot` | info | For a cut with two spots: which one the pull waits for |
| `expected-rise` | info | The expected rise in the rest |
| `early-forecast` | info | Too early to trust the forecast |
| `surely-late` | info | Early, but even the early end misses the target |
| `resting` | info | The rest of a cook with no sear |
| `rest-uncovered` | info | How to rest before a sear |
| `rest-tent` | info | The planned rest is over and the roast waits for a later dinner: keep it under foil |
| `cool-by-dinner` | info | The rest is stretched so long that the roast will be cool at dinner (`rest_oven.cool`) |
| `rest-oven` | info | What the oven should do in the rest and the preheat |
| `carve-now` | info | At the serving temperature |
| `sear-at` | info | When the sear starts |
| `searing` | info | When the sear ends |
| `sear-done` | info | The final rest |
| `peak-since-pull` | info | The highest meat reading since the pull |
| `expected-peak` | info | The expected peak in the rest |
| `done` | info | The cook is marked done |
| `uneven-oven` | info | Only in `plan_preview`: a tapered cut in a hotter oven than its profile's |

* `prediction.safety` is the check against the cut's safe temperature: `null` for a cut without one (no check, which does not mean
  that it is safe), `"unknown"` before the pull, `"not_yet"` while an `unsafe` note is up, and `"reached"` when the readings after the
  pull show it. It is `"not_yet"` before the pull too when the plan may never get there. Only readings make it `"reached"`, never
  the forecast. Treat anything but `"reached"` as not confirmed.
* The oven probe note, "Oven probe reads 15 F hot. Forecast allows for it.", uses the oven probe's own reading alone (its
  median offset from the set point's air over the last 45 min). It does not match `fitted_params.oven_offset_f`, which adds
  the fit's own term. It says nothing about the dial: the forecast already counts the offset, so a dial instruction would
  disagree with the oven advice. It comes on at 10 F or more and stays until the offset is under 5 F. Only readings from
  after the settling time count: 30 min after the roast goes in or the set point changes, and the note waits until they
  span 20 min. It also waits until the forecast's own offset (every reading in the last 45 min, settling time included) is
  within 5 F of the note's to come on (and within 10 F to stay on, so it does not flicker), so it never says "Forecast allows for it" before the forecast does. It is left out with no oven probe reading in 45 min, when an oven probe reading in the last 15 min is 30 F
  or more below the set point's air (an oven that is off, or a door: a known gap, see #392), and when the pull is due
  (PULL NOW or CHECK NOW). It is a note only: `recommendation` does not use it.
* The coolest meat probe decides "PULL NOW", but only among probes heard within 3 minutes of the newest
  meat reading, the same limit as `probes[].stale`, or within 10 minutes
  for a typed-in reading. A note (a warning: "Check the meat at ...") names a probe left out.
* `prediction.fitted_params.pull_due` is null until the pull is due in the low roast, then
  `{"reading": bool, "estimated": bool, "doubt": bool, "past_f": n, "estimate_f": n, "read_f": n|null, "read_min": n|null, "unread_min": n,
  "read_at": iso|null, "since": iso|null, "well_past": bool}`.
  `reading`: a meat reading says so ("PULL NOW", or "CHECK NOW" with `doubt`); false: only the model does ("CHECK NOW"), and `since` is
  when the model passed the pull temperature. `past_f` is how far past it the meat is, by the model's
  estimate when `estimated` is true (the last reading, `read_f`, is `read_min` minutes old). `unread_min` is the same, counted from when the roast went in when there is no reading yet. Never show an estimate as a
  reading. `doubt`: the reading is from a probe that may have moved. `past_f` then goes by the model only and can be
  negative, and must not be shown as a fact. `well_past`: say how far past the pull it is, in place of the status (see `status` below).
  `pull_time` is then `computed_at`, so it moves with the clock: show that the pull is due, not a countdown.
* A meat probe that rises faster than meat heats may have moved (`spikes.moved_probes`, #194). A `warn` notice
  says so once. The pull alarm still sounds, with what to check, and its note is "CHECK NOW". After the pull the note stays "NOT SAFE YET"
  until a typed-in reading from another thermometer: if it agrees with the probe (within 2 F), the probe counts
  again; if not, the typed-in readings and the other probes decide. Putting the probe back does not clear it by
  itself. A probe that had already reached the safe temperature after the pull keeps that. A slip in small steps is
  found too, and the readings from where the rise began do not count (`ProbeMove.began`, #239).
* A fall in the oven air probe during the low roast, too fast for a closed oven (`cooker_profile.door_dips`, the test that finds
  unlogged doors after a cook) with no logged `door` within 1.5 min of it (the time the roast went in counts as one, and a dip that began before it is not asked about), once the air has turned back up by 3 F (#590): a `warn`
  notice, "The oven air dropped from 348 to 305 F. Was the door opened?", with `door_dip: {"at": iso, "from_f": number, "to_f": number}`,
  `at` being when the fall began. Once per fall, and not for a fall to under 60% of the set point (the probe left the oven). With the control
  key the banner has **Yes, door opened**, which sends `door` with `t` = `door_dip.at`, and **No**. Nothing else changes: the door is
  the same event the **Door opened** button logs. A page that connects later is not sent it again.
* While a probe is in `moved_probes`, pages show **Confirm probe position** for it: on the warning's banner (that notice has
  `moved_probe`, the probe id, and `moved_at`, the time of the jump) and in a line that stays after the banner is gone. It sends
  `confirm_probe` (#455). The cook has looked and says that the probe is in the right place, so it is trusted again for the pull from then
  on, and "PULL NOW" and its alarm are the normal ones. That starts with its first reading after the confirmation that is not still
  falling from the wrong spot (more than 0.5 F lower than the one before), nor, in the first 2 minutes, still rising faster than meat
  heats: until then the pull stays "CHECK NOW". Every page gets an `info` notice, "Correct probe position confirmed: ...", with
  `confirmed_probe`. The readings between the jump and the confirmation still do not count, and a new jump, from the level the probe had when
  it was confirmed, warns again. For 2 minutes (`spikes.SETTLE_FOR`, #467) a climb back to within 5 F of the level from before the jump does
  not: the tip is warming up again. It is saved as an event with the note `probe_confirmed <probe id>` in the current phase. Like `door` and `setpoint`, that
  event does not start a phase (`isMarker` in `web/js/util.js`).
  It never counts for the safe temperature: the note stays "NOT SAFE YET" after the pull, and the debrief agrees, until a typed-in reading
  from another thermometer.
* The safe-temperature note and the debrief use one rule (`roastcmd/safecheck.py`, #235). The hand checks from the
  10 minutes before the pull and those in the rest are judged together, per typed-in line (#424). A line can hold different
  spots, so the lowest reading on it counts (#346): a higher one replaces it only if it rose 1 F a minute or less since
  then (resting pork rises at most 0.7), or the low one is more than 10 minutes old. A lower one always replaces it. A check from
  before the pull that is more than 10 minutes older than the line's newest reading is dropped first, and the later ones are then
  judged by themselves, so it cannot hide a low one in the rest; the time to check again allows for that. So
  138 F a minute before the pull and 147 F a minute after it is "NOT SAFE YET", and an early safe check cannot hide a later
  low one. A low check from before the pull is left out only when it, and every other check on its line in those 10 minutes,
  was in line with a probe that reached the safe temperature in the rest. A check at the pull itself is never left out. When the
  lowest number is a hand check, the note names it and says where to enter the next one ("Your hand check read 140 F
  at 13:08 ... enter it as Meat 1"). If a higher reading did not count, the note says when to check again and adds which
  one ("... again after 13:26 and enter it as Meat 2. Your 168 F at 13:18 did not count: meat does not warm that
  fast."; a sooner check can still count), and the debrief's `safe_why` names the spot ("Meat 1 read 140 F at 13:12, below 165 F. ..."). A cook
  marked done with no pull logged uses the time it was marked done as the pull, so a low reading typed after that still
  undoes "Reached" (it is a rest check). With a pull logged before done, a reading typed after the cook was marked done can't undo
  "Reached" (the note as of done is kept if it says Reached), but can still clear "NOT SAFE YET": if the note as of done
  does not say Reached, every reading counts. The debrief leaves such readings out. A reading in the sear still counts on the live page; the
  debrief stops at the sear.
* `peak_temp_f` is a prediction for one probe, the coolest meat probe (after the pull: the coolest at the
  pull; the others don't change it), in every phase: label it "expected", not "peaked at". It assumes the roast keeps resting, and the peak often comes after `rest_min`. It is
  never below what that probe has read in the rest; sear readings do not count. Once the probe has
  rested 5 min and risen 2 F since the pull, it follows the probe: the model's rest curve is scaled to
  the rise read so far, and a note says "Expected peak: X F at H:MM PM.", or "Expected peak without the sear: X F at H:MM PM." with a
  sear still ahead. The peak never counts the sear, so pages say "without the sear" beside it when the cook has one (#302), but not for a cook
  marked done with no sear logged. If that probe goes silent, the value holds at its last
  forecast, with no age limit (`probes[]` shows that it is stale). If it reads less than 2 F above the pull again,
  as when it is taken out of the meat, it is no longer followed: pork goes back to null, and other cuts to the
  model's own peak. How well the followed peak matches a real one is not yet checked (provisional, #128).
  It is null for a bird
  (chicken), and for a cut with a fixed carryover (pork) until then: before that the carryover is a
  rule of thumb, so show `profile.safe_temp_f`. A predicted peak never clears a "NOT SAFE" note: that
  goes by readings only. The server keeps predicting after `done` while an unseared rest may still be
  rising (`rest_min` + 45 min from the pull), so the value keeps moving after a cook is marked done.
* `prediction.status`: `insufficient_data` | `ahead` | `on_track` | `behind`. It stays `insufficient_data`, with no
  `recommendation`, until the coolest meat probe is a fifth of the way from its start to the pull temp;
  a note says at what temperature advice starts. The exception is a cook that is clearly late: from 20 min in, if
  even `pull_time_lo` misses the planned pull (`plan.buffer_min` before the latest one) by more than the on-track band
  (10-20 min), it can have a `recommendation` (never to lower the oven) and is `behind`, or `on_track` if only the buffer is
  at stake. It goes back to `insufficient_data` once `pull_time_lo` no longer misses the planned pull, for example after
  the oven is raised. Once the roast is 5 F or more past its pull temperature
  (`pull_due.past_f`) and still in, it is `behind` with `minutes_vs_target` null, whatever the dinner time (#196), and
  `pull_due.well_past` is true. Both stay until it is less than 3 F past, so a wobble does not flip them. From the pull temperature on
  it is never `ahead`: a roast that is ready before dinner is `on_track` with `minutes_vs_target` null, until the coolest
  reading is more than 2 F below the pull. A server restart forgets these margins and starts from the reading.
  If only a probe that may have moved says that the pull is due, it is `insufficient_data`: pages say "Check the probe".
* `prediction.minutes_vs_target`: + is ahead, - is behind, null without a dinner time. In every phase it is the dinner time
  minus `dinner_ready_time`, and `status` and the text of `recommendation` follow it. `plan.buffer_min` is not in it (#243,
  #262), so a cook with a 20 min buffer that goes exactly to plan reads 20 before the pull (and null while the pull is due, see
  `status` above). After the pull it reads 0 with a sear, because the rest waits for dinner and uses up the buffer (#398, at most
  90 min after the pull), and still 20 with no sear. A cook that is early by more than its buffer goes from `ahead` to
  `on_track` at the pull in the same way, when the rest can take up enough of it. A cook that is late for dinner does not
  change at the pull. `ahead` is more than `plan.buffer_min` plus the on-track band before dinner, `behind` is more than
  the band after it, and anything between is `on_track`, so a cook that goes to plan is `on_track` in every phase.
  Until the pull the pages show the buffer beside the dinner time, and it still guides the oven: `recommendation` aims to
  have dinner ready that much early, so it can say to raise the oven while `status` is `on_track`; its reason names the
  buffer when dinner itself is not late. `status` is never `ahead` while the forecast is late for that plan.
* In the `setup` phase the last note compares the oven probe with the start the plan assumes (`oven.oven_check`). It
  is a warning when a cold-start oven is already hot, or a preheated one is holding away from its set point (and has
  stopped climbing or cooling). A preheated oven whose air has held near the set point for 5 min gets a note that the
  air is up to temperature and the walls need about 10 min more; at 15 min it is ready, and the server also sends one
  `warn` notice, so the pages chime.

## Commands (need the control key)

`POST /api/cooks/{cook_id}/command` (or `POST /api/command` for the only active cook, see Several
cooks) takes `{"cmd": ..., "args": {...}, "t": iso | null}`, where `t` defaults to now
and lets a command be backdated by up to 48 hours. Temperatures outside a plausible range are refused
(`roastcmd/limits.py`); `POST /api/cook` checks its values the same way, as a 400 naming the field. The response is `{"ok": bool, "message": str}`, followed by a
pushed `state` update. A command with a bad value or an unknown name is still a 200, with `ok: false`; without the control key it is a 403.

| cmd | args | Same as CLI |
|---|---|---|
| `in` | `{"setpoint_f"?: n}` | `in [250]` (cold start: when the oven is switched on) |
| `pull` / `preheat` / `sear` / `done` | `{"setpoint_f"?: n}`; for `pull` also `{"prompt": true, "preheat"?: bool}`, the answer to the question at the pull temp | phase changes. With `prompt` (#586) the pull is marked at `t` and, when `preheat` is true, the preheat now (at `t` too when `t` is now). `preheat` is the `pull_next.preheat` of the question that was answered (#644); left out or null, the server works it out for a pull at `t`; anything but true or false is refused; and a cook with no sear never gets a preheat. It is one step for `undo`. A roast that is already out is left as it is and the reply says so |
| `setpoint` | `{"setpoint_f": n}` | `sp 225` |
| `door` | `{}` | `door` |
| `reading` | `{"probe": "m"\|"m2"\|"o", "temp_f": n}` | manual reading |
| `confirm_probe` | `{"probe_id": str}`, one of `moved_probes`; refused for any other. Always from now: `t` is not used | none |
| `dinner` | `{"time": "2030-01-01T18:30:00-08:00"}` | `dinner 18:30` (pages send ISO with the browser's offset; a bare `"18:30"` is read in the server's timezone) |
| `pulltemp` | `{"temp_f": n}` | `pulltemp 120` |
| `servetemp` | `{"temp_f": n}`, until the pull; refused below the cut's safe temperature and for a cut that can't have one | `servetemp 130` |
| `undo` | `{}` | `undo` |
| `silence` | `{"id": str, "t": iso, "pull_alarm"?: str, "snooze_min"?: n}`, from the alarm's notice | none. Stops that alarm, and only that one, on every screen (the `silenced` message); a pull alarm also stops repeating, or with `snooze_min` (a pull alarm, over 0 up to 60) only for that long, then asks again. Nothing else changes: the step is not marked and the notice is kept. Send it to the notice's cook, active or not, or to `/api/command` when its `cook_id` is null (also with several cooks active). `{"pull_alarm": str}` alone works for an active cook's pull alarm. `ok` too when it is already over |

Other endpoints:
* `POST /api/cook` starts a new cook from `{roast: {...}, plan: {...}, label?, probes?, move?, share?}`,
  alongside any active cooks (it closes the ones already `done`), and returns `{ok, message, cook_id, probe_ids}`.
  `probes` is the list of radio probe ids the cook holds. Left out: with no other cook running, every probe
  in the map (as before); with one running, a 400 asking for them (`[]`: none). A probe another running cook
  holds is a 409 unless it is also in `move` (the other cook loses it) or, for an `ambient` probe, `share`
  (both cooks get its readings: one oven). A meat probe can't be shared (400). Without `--radio`, naming
  probes is a 400. `plan.profile` is the
  profile id (default: the first profile); its defaults, from `roastcmd/profiles.py`, fill in any plan
  field left out, plus `roast.cut` and `roast.bone_in`. An unknown id is a 400.
  `roast.cut_quality` is `"unstated"` (left out, and what every cook saved before it reads as), `"budget"` (budget or tough), `"typical"` or `"premium"`: the
  cook's own word about the cut, saved in `roast.json` and sent in `state.roast`. Anything else is a 400. The planner, the engine and every alarm
  ignore it, and `plan_preview` does not take it. Only the Record reads it (Made It Work, below).
* `POST /api/probes/assign` (control key) with `{"probe_id": str, "cook_id": str | null, "action": "move" |
  "share" | "remove"}` changes one probe during a cook. `move` (the default) gives it to that cook only,
  `share` adds that cook (`ambient` probes only, while another cook holds it), `remove` takes it from that cook
  (`cook_id` null: from every cook). Readings already logged stay with the cook that had the probe then.
  The cook that loses a probe keeps its readings (chart, fit), drops it from `probes`, and from then on
  its PULL NOW does not wait for it and no note names it. That cook gets a notice saying where the probe
  went (`warn` for a meat probe: check that spot by hand); removing a meat probe says so in `message` too.
  Returns `{ok, message, cook_ids}`, the active cooks holding it now. 400 for an unknown probe or action, 404
  for a cook that is not active.
* `GET /api/profiles` returns `profiles.catalog()`: `{default: id, profiles: [...]}`. Each profile has
  `id`, `name`, `description`, `cut`, `cut_name`, `has_ribs`, `bone_in`, `visual`,
  `safe_temp_f`, `safe_spot`, `safe_two_spots` (true when `safe_spot` names two spots that must both reach `safe_temp_f`, as for chicken), `probe_hint`, `probe2_hint` (null, or the other muscle for a second probe),
  `length_hint` and `girth_hint` (null, or how to measure this cut), `example: [weight_lb, length_in, girth_in]`,
  `pull_options: [[temp_f, text], ...]`, `serve_rise_share` (null = no serving temperature for this cut) and the default for each `CookPlan` field it sets. No key needed.
  Fixture mode reads the same object from `web/fixtures/profiles.json`.
* Cookers: `GET /api/cookers` returns the user's saved cookers, `{cookers: [{id, name, kind, temp_min_f, temp_max_f,
  convection}], last_used}`, by name. `last_used` is the id the newest cook that names one roasted in, or null; setup starts with
  it. No key needed. The rest need the control key and return `{ok, message, cooker}`:
  * `POST /api/cookers` with `{"name": str, "kind"?: "oven"|"smoker"|"grill"}` saves a new one (an oven when `kind` is left out).
    400 for a missing or bad name (1 to 40 characters) or kind, 409 for a name already used.
  * `POST /api/cookers/{id}` with `{"name"?: str, "kind"?: str}` changes it. The id never changes, even when the name does.
    400 and 409 as above, 404 for an id that is not saved.
  * `POST /api/cookers/{id}/delete` with `{"move_to"?: id}` deletes it and keeps its cooks and runs: they go to `move_to`, or
    stay without a cooker. 400 when `move_to` is not another saved cooker, 404 as above.
  * `POST /api/cookers/{id}/move` with `{"to": id or null}` gives a deleted cooker's cooks and runs to a saved one; null takes
    them out again. 404 when `id` is not a deleted cooker. Cooks keep the old id in `plan.cookers`; `cookers` in the
    state then has the name and kind of the cooker they were moved to. So a move, here or with a delete, changes the cooker
    shown for past and active cooks, in the header for example. This is display only: `plan.json` and the predictions
    stay the same, and taking the data out again brings the old name and kind back.
* `plan.cookers` of `POST /api/cook`, e.g. `{"low_roast": "top-oven", "sear": "top-oven"}`, records which one a cook
  uses; an id that is not saved is a 400. No estimate depends on it yet.
* `POST /api/cook/resume` with `{"cook_id"?: str}` resumes a cook alongside any active cooks (a cook
  that is already active is left as it is); the default is the most recent one recorded on this
  machine. An imported cook is resumed only by its id. The response has `probe_notes`: probes the cook does
  not get back because another active cook holds them now (a meat probe is never in two cooks); the cook
  gets the same as `warn` notices. An unknown id, or nothing to resume, is a 404. A cook whose files are there but damaged (not JSON, the wrong shape, a time or phase that makes no sense)
  is a 400 with `{ok, message}`, and the traceback goes in the server log. A damaged line of `readings.jsonl`, or one of `events.jsonl`
  that is not JSON, is skipped instead, with a `warn` notice.
* `GET /api/cooks/{cook_id}/export` returns the cook as a zip (`application/zip`). `?raw=1` adds the raw radio
  log: every nearby thermometer heard during the cook, not only yours, with their ids. Names are included by default; `?names=0` leaves out the names of the cook's crew (`roast.crew`). Names in the notes (`notes.txt`, timed notes, event notes) and in the cook's name (the cook id and the zip's file name) stay. Any other value of `names` is a 400. Needs the control key. Errors are `{ok, message}`: 404 for an
  unknown cook, 413 if it is too big.
* `POST /api/cooks/import` takes such a zip as the raw request body (not a form) and returns
  `{ok, message, cook_id, original_id}`. `cook_id` differs from `original_id` when that id was taken;
  `original_id` is null if the zip does not name one. It does not change the live cook or push a `state`.
  Needs the control key. Errors are `{ok, message}`: 400 for a bad zip, 413 over 32 MB or if its files are too big.
* `POST /api/radio/relink` with `{"model": str, "old_id": str, "new_id": str, "accept": bool}` answers
  the radio's question after a battery change (the `relink` notice). `accept: true` switches the old id's
  probes to the new id, saves the probe map and adds the readings held while asking; `false` drops them and
  ignores the new id until the server stops. Returns `{ok, message}`; needs the control key (403). 400 for a
  bad body; 404 when the radio is off or there is no such open question (answered already, or the old id
  came back). The radio is the server's, not a cook's, so no cook id is needed. The answer is a notice to
  the cooks holding those probes, and the question leaves `radio.relink` in the next `state`. The question's alarms stop on
  every screen (the `silenced` message) and all others go on; a refused answer stops nothing.
* `POST /api/radio/name` names one probe of a transmitter the radio hears (#114): `{"model": str, "device_id": str, "probe": int,
  "confirm": true}` with either `"name": str, "role": "meat" | "ambient"` (a new name, 40 characters or fewer) or `"probe_id": str`
  (an existing name, which moves to this transmitter). Saves the probe map and uses it at once. Returns `{ok, message, probe_id}`;
  needs the control key (403). 400 for a bad body or without `confirm: true`; 404 when the radio is off;
  409 when it is refused, and then nothing has changed (the reasons are in `docs/SERVER.md`).
* `GET /api/plan_preview?weight_lb=&length_in=&girth_in=&...` takes any `Roast` or `CookPlan` field, with the
  same defaults as `POST /api/cook`, and returns the setup screen's numbers:
  `{prior_minutes: {p10, p50, p90}, put_in_by: iso|null, table: [{oven_f, p10, p50, p90, put_in_by}],
  pull_temp_f, notes: [{code, level, unsafe, text}]}`. `pull_temp_f` is worked out with a `serve_temp_f`, else the one asked for. `p10` to `p90` is the 80% range to show. With a dinner time it assumes the cook follows the app's oven
  advice within the plan's oven limits; without one, that the oven is left alone. `put_in_by` is planned from a wider,
  more cautious range, so it can't be worked out from these. `notes` has the engine's "NOT SAFE" warning when the
  pull temperature may never reach the cut's safe minimum, in the same words as `prediction.notes` once the cook runs. With a
  `serve_temp_f` (refused if it is unsafe) it says when a low pull is safe to eat. For a
  tapered cut (`Cut.taper` over 1) with a `low_oven_f` above its profile's, it also says that a hotter oven cooks unevenly.
  Otherwise it is empty. Every field is always there: without a dinner time each `put_in_by` is null. Example: `web/fixtures/plan_preview.json`, a real answer for a pork rib roast with a
  dinner time and a `serve_temp_f` of 145. No page reads it: in fixture mode the setup page shows its own rough estimate.

## Past cooks

The server computes these from the cook's folder (`roastcmd/debrief.py`), so nothing is
saved and they work for any cook, finished or not. A debrief is computed each time; a line of the list is kept in memory
until the cook's files change. Times, units and errors (`{ok, message}`) are as
above. Reading needs no key. An id that is not in the cooks folder is a 404; a cook whose files are
missing or can't be read is a 400 (and listed with a `problem`).

* `GET /api/cooks` returns `{cooks: [...], data_folder}`, newest first. `data_folder` is `{path, cooks, cookers, container, new}`: the full
  path of the cooks folder in use, how many cooks and saved cookers it holds, whether the server runs in a container, and `new`
  (a live server on a folder that lasts, with no cooks and no cookers: not a demo, a replay, or a simulated radio without `--data`).
  **`data_folder` needs the control key** (a path can hold a person's name); without it the field is missing, and the setup page
  hides the path and the note. The setup page shows the path and, when `new`, a note (#591). Each cook has `id`, `label`, `created` (the clock
  time in the id, which does not say its time zone, sent as UTC: show it in UTC),
  `start` (roast in, or null), `cut_name`, `weight_lb`, `finished` (marked done), `phase`,
  `setup` (below, or null), `error_min` (below, or null) and `problem`: null, or why the cook's files could not be read.
* `GET /api/cooks/{cook_id}/debrief` returns the same fields (without `error_min` and `problem`) plus:

| Field | What |
|---|---|
| `accuracy` | The headline. `error_min` is the error of the last forecast at or before `halfway` between roast in and pull. Also that `forecast`, and `in_window`: was the pull inside its 80% window |
| `forecast` | `points`, at most one per 5 min for the chart, and `checkpoints` at 0, 25, 50, 75 and 100% of the way to the pull. Each has `computed_at`, `pull_time`, `pull_time_lo`, `pull_time_hi`, `error_min` |
| `pull`, `dinner` | `t` (actual), `target`, `late_min`. The pull also has `temp_target_f`, the pull temperature it is judged by, and `reached`: when the coolest meat probe first read it |
| `phases`, `rest` | Time in each phase. `rest.minutes` is the whole time from the pull to the sear, or to done without one. `rest.planned_min` is the rest the plan asked for |
| `temps` | For each meat probe `at_pull_f`, the highest reading in the rest `peak_f`, and `carryover_f` between them. `still_rising`: the rest ended before it peaked. `forecast_peak_f` is a prediction, not a reading. `reached_safe`: every probe that counts reached `safe_temp_f`; null when that is not known, as when a radio meat probe went silent below `safe_temp_f` with no reading at the pull or in the rest and no typed-in meat check of `safe_temp_f` or more in the rest after its last reading (#579; a typed-in oven temperature never counts, #604; the same rule gives the live "NOT SAFE YET" note). `safe_why`: set when a probe that may have moved, with no hand check, is the reason, or a probe went silent (its last reading and when; when a hand check settled it, which check, and on a cut with two spots that a check does not say which spot it read, #605, #606), or when `reached_safe` is false: the probe that read lowest, what it read and when. `safe_skipped_f`: per typed-in line, the hand check before the pull that was below `safe_temp_f` and would have kept `reached_safe` false, but was left out. That takes every check on that line in the 10 min before the pull to read no more than 2 F below a probe that went on to reach it in the rest without a jump first. Each is compared with the probe's readings on both sides of it, the nearest within 10 min, and its warmest in the 30 min before. `one_spot`: `"one"`, `"maybe"` or null, as `prediction.fitted_params.one_spot`, when `reached_safe` is true (#647); the results page has the same lines |
| `oven` | Set point against the middle (median) probe reading for each `periods` entry, once settled and without the readings from the recovery after each logged door opening (the model's recovery time, about 4.5 min at 250 F, 11 min at 500 F); `offset_f` over all of them; `heatup_min` for a cold start; the hottest reading for the sear. A period with only recovery readings has the `why` "Every settled oven reading was just after a door opening." `longest_hold` (the completed-cook screen calls it "Longest steady oven temperature", because it is not time at the set point): the longest stretch where the oven probe stayed within `within_f` (10 F) of its own settled median (`read_f`) at one set point (`setpoint_f`), as `{start, end, minutes, setpoint_f, read_f, within_f}`, or null with the reason in `hold_why`. It is measured from the oven's own reading, so an oven that reads 19 F high still holds. A logged door opening, a set point change, a silence longer than the stale limit or a reading outside the band ends a stretch, and the recovery readings after a door opening are not counted. |
| `gaps` | Radio probes silent for longer than the stale limit, until the sear (meat) or done (oven); a cook never marked done ends at its last reading or button press |
| `alerts` | The notices the server raised during the cook, oldest first: `[{id, level, text, t, cook_id, cook_name, pull_alarm?, step_alert?}]` (see "Alerts"). A cook from before alerts were kept has `[]` |
| `log` | What happened, as one list, oldest first (below) |
| `profile`, `roast`, `plan` | As in State |
| `stale_after_min`, `radio_probes`, `manual_readings`, `door_openings` | The stale limit in minutes, and counts: radio probes with readings, typed-in readings, logged door openings |
| `readings_received` | How many readings the radio gave this cook (every reading that was not typed in). The completed-cook screen shows it |
| `notes`, `problems`, `can_control` | The free-text note; files that could not be read, and damaged lines of `events.jsonl` that were skipped; whether this request had the control key |

  `setup` is what a new cook can copy: `profile` (its id), `bone_in`, `pull_temp_f`, `serve_temp_f`, `cold_start`, `low_oven_f`,
  `rest_min`, `rest_uncovered`, `sear_oven_f`, `sear_preheat_min`, `sear_min`, `buffer_min` and `convection`, named as in
  the plan. `low_oven_f` and `sear_oven_f` are the first set points logged for the low roast and the sear, or the plan's
  if none were. `oven_changes_f` lists the later set points of the low roast, in order. It is null until the roast is
  pulled, and for a cook saved without a profile. With a `serve_temp_f`, plan the new cook from that: `pull_temp_f` was
  worked out for the past roast. `serve_temp_f` is null when the cook was planned from a pull temperature, and for a cut that
  can't have one. `/setup.html?from=<id>` opens the setup page with it filled in.

  `log` puts what the cook's files already hold in order (#212). Each entry has `t` and a `kind`:

  | `kind` | Fields |
  |---|---|
  | `phase` | `phase`, and `from`: the phase before it, null for the first. The same phase in both means it was marked again |
  | `setpoint` | `setpoint_f`: each one the user set, and one logged with a phase when it differs from the last |
  | `door` | A door opening. No other fields |
  | `reading` | A typed-in reading: `probe_id`, `temp_f` |
  | `gap` | An entry of `gaps`, at its start: `probe_id`, `end`, `minutes` |
  | `plan` | A change someone made to the plan (#132): `field` (`dinner_time`, `pull_temp_f`, `serve_temp_f`, `rest_min` or `low_oven_f`), and its `old` and `new` value, null for one that was not set. The app's own moves of a pull temperature it works out are left out |
  | `alert` | A warning or an alarm from `alerts`: `level`, `text`, `count`, `last_t`. The repeats of a pull alarm (one `pull_alarm`) are one entry with the first time and text, counted in `count`, the latest at `last_t` |
  | `note` | A note someone wrote with a time (#463): `id`, `text`. Its text is untrusted, like a label |

  Entries with the same `t` keep the order of this table, and phases, set points and door openings the order they were logged in.
  An alert without a time that can be read comes last, with `t` null. Radio readings, forecasts, info alerts and the free-text note (`notes`), which has no
  time, are not in it. An undone entry is gone from the cook's files, so it is not in it either.

  `error_min` is forecast minus actual: + means the forecast was too late. `late_min` is actual minus
  target: + means it happened late. A null value has its reason in the `why` beside it.
  Only forecasts made during the low roast and before the logged pull count. Each target comes from the
  plan in force at the moment it is about (#132): the pull time and pull temperature at the pull, dinner when the cook
  was marked done, and the rest when it ended. For a cut with a safe temperature, `temp_target_f` is the higher of the
  pull temperature at the pull and the last saved one, so a change never makes the check easier. A moment that was not
  logged, and a cook with no plan history, use the plan as it was last saved, which is always what `plan` and `setup`
  hold. Alerts and notes are not worked out: they are read as saved.
* `POST /api/cooks/{cook_id}/notes` (control key) takes `{"text": str}`, at most 10,000 characters, and
  replaces the note in the cook's `notes.txt`. It returns `{ok, message, notes}` with the text as saved.
  Too long is a 400, or a 413 when the request is over 64 KB.
* `roast.crew` (State and the debrief) is `[{name}]` and is left out when empty. It says who took part in the cook (#221): a name
  the user typed, at most 40 characters, with no control characters. At most 12 people, each once. It is a label: no login, contact details or sync.
  A reader skips an entry it can't read and ignores other keys (a role from a newer version, say), so an import is never refused for its crew. The debrief has
  `crew_names` only when the request has the control key: every name on any cook here, once each, for the page to suggest; nothing is saved for it.
  Names are untrusted text: show them as text.
* `POST /api/cooks/{cook_id}/crew` (control key) takes `{"crew": [{name}]}` and replaces the crew of a finished cook, an imported one too, `[]` to clear it. It changes only the
  `crew` of `roast.json`. It returns `{ok, message, crew, crew_names}`. A refused list is a 400 naming why; a cook that is open, or has no `done` event
  however old it is, is a 409; the request is limited to 8 KB. The page shows the form only when the debrief's `finished` is true.
* Notes with a time are the `note` entries of `log`. They are kept in the cook's `timed-notes.jsonl`, one `{id, t, text}` per
  line (`roastcmd/timed_notes.py`), and never reach the engine. A damaged line is skipped when reading and kept when saving. Both
  requests need the control key and return `{ok, message, timed_notes}`, with every note as a `log` entry, oldest first:
  * `POST /api/cooks/{cook_id}/timed_notes` with `{"note": {"id", "t", "text"}, "was": null | {"t", "text"}}` adds a note (`was` null) or
    corrects the one that read `was`. The page makes the `id` (letters, digits, `-` and `_`, at most 64), so the same save sent twice
    is one note. `t` needs a time zone and can't be in the future (5 min of slack); `text` is 1 to 1,000 characters. At most 500 notes in a cook.
  * `POST /api/cooks/{cook_id}/timed_notes/delete` with `{"id", "was": {"t", "text"}}` deletes one. One that is already gone is not an error.
  * 409 when the note no longer reads `was`, because it was changed or deleted since the page read it. Nothing is saved, and `timed_notes` has
    the notes as they are now. 400 for a bad note, 404 for an unknown cook, 413 over 64 KB.

## Alerts

Every notice the server sends (`notice` messages, above) is also kept, so a page opened later can list it (#203).
A cook's notices are appended to `notices.jsonl` in its folder; notices that belong to no cook (the radio
stopped, a question about a probe id) go to `app-notices.jsonl` in the cooks folder. One JSON object per line:
`{id, level: "info"|"warn"|"alarm", text, t, cook_id, cook_name}` (`text` cut to 500 characters). A pull alarm also has
`pull_alarm`: each repeat is kept as its own alert with the same `pull_alarm`, so a page can group them by `cook_id`
and `pull_alarm` (the debrief's `log` does). `step_alert` is kept too, so that a step that is up is back on the list of active alerts after a restart. `cook_tag` is not kept. It is otherwise the
notice as it was sent; nothing is added to `models.py`.

Only that a notice **happened** is kept. Silencing or dismissing one is not recorded, and neither is `alarm_over` or `silenced`.
Nothing is deleted: the files stay with the cook. The server hands each notice to one background writer with a
bounded queue, so a slow disk never delays the alarm that is being sent; a write that fails is logged once and
dropped, never raised into the cook. A cook's own file is kept whole (a 20 MB ceiling stops a runaway, and logs it).
The app file drops its oldest alerts past 1 MB, and logs that. A damaged line, one that is not UTF-8, or one whose
`t` is not text is skipped when reading, and a write cut short is closed off before the next line. Cooks from before this have
no file and no alerts. Reading needs no key.

* `GET /api/notices?limit=300&info=1` (limit 1 to 1000, anything else is a 422; `info=0` leaves info messages out before the cut) returns `{cooks: [...], app: [...], truncated}`, each newest first and
  cut to `limit`. `cooks` are the notices that name a cook, `app` the rest.
* `GET /api/cooks/{cook_id}/notices` returns `{cook_id, notices: [...]}`, oldest first. An unknown id is a 404.
* The same notices are `alerts` in the cook's debrief (Past cooks, above).
* The Notifications page asks for `?cook=<id>` through the cook's own endpoint, not the list above, so an older cook is never lost behind newer alerts.
* Exporting a cook takes its `notices.jsonl` along, and an imported cook lists those alerts like any other (#220). `cook_id` is always the
  id the cook has here, also when the import gave it a new one; `id` stays as it was sent. The app's own alerts are not exported. Importing
  sends no `notice`, so nothing sounds. A zip without the file imports as a cook with no alerts. One with an alert that has an unknown level,
  no text or more than 500 characters, or no time with a time zone is refused.

## Awards

`GET /api/awards` (`roastcmd/awards.py`, #35). Read only, no key. Nothing is stored: it is worked out from
the finished cooks each time (cached per cook until its files change), so changing a rule changes the
past too. Four kinds: **permanent** trophies with levels (some hidden until earned), **recurring** awards
(a calendar month, quarter or year), **seasonal** holiday editions (once a year) and **limited** editions
(open between two dates, closed for good after). `rules_version` says which rules made the answer. On a demo or replay server simulated cooks
count; on a live server they do not. Fixture: `web/fixtures/awards.json`.

Awards reward an accurate forecast and a cook done properly. Never speed, a lower pull temperature or a
shorter rest. A cook whose safe-temperature check is in doubt earns nothing.

A cook **counts** when it is finished, real (not simulated, not imported), at least 30 minutes from roast in
to pull, and, for a cut with a safe temperature, every meat probe that was used read it in the rest (the
debrief's `reached_safe` and each probe's own highest reading both have to agree). A hand check more than 10
minutes before the pull, not repeated in the rest, is not one of those probes; a later one can still count
against the cook (`safe_skipped_f` has one that was left out and was below the safe temperature). A counted cook is
**full method** when it was pulled at or after the pull temperature and at most 15 minutes after it was
reached, the whole rest was held (2 minutes of slack) and the pull temperature is one the profile offers (or
worked out from a serving temperature). The rest it must hold is the longer of the cook's own plan and its
profile's, at least 3 minutes for pork, and at most 2 hours, so planning no rest earns nothing. Accuracy and
discipline trophies need a full-method cook. A recurring award, once reached in a period, stays reached. A dinner
finished before 3 am belongs to the day before, for every rule that uses a day, week, month, quarter or year (months aboard, returns,
long weekend, Second Helping, Double Header, February 29, Friday the 13th, the weekly streak, the recurring awards, by-month totals and holidays);
`earned_on` is that same day, so a trophy is dated the day of the dinner. A limited edition that closed unearned is no longer listed.
The facts of a cook are cached until `roast.json`, `plan.json`, `events.jsonl`, `predictions.jsonl`,
`readings.jsonl`, `notes.txt`, `timed-notes.jsonl` or `imported.json` changes. The two note awards count the free-text note
or any one note with a time that has at least 10 characters; short notes are not added together.
Nothing is stored per cook, so a trophy added later is earned by cooks logged before it existed, from the files they already have
(a cook that lacks the data a rule reads simply does not earn it; nothing is rewritten). The cache is in memory only and starts empty
with the server.

A counted cook whose pull temperature was typed in (a custom pull, #216) is not one the profile offers, so it can never be full method.
It is listed in `custom_pull`, with the sentence the Record page shows; it still counts toward the rank and the service and completion trophies.

```
{rules_version, counted_cooks,
 skipped: [{cook_id, label, why}],
 custom_pull: [{cook_id, label, why}],     // counted cooks whose pull temperature was typed in (#216): no full-method trophy is possible
 rank: {id, name, insignia: {kind: "bars"|"diamonds", count}, next: {id, name, need, have, left} | null},
 latest: [{id, name, group, level, levels, earned_on, cook_id, period?}],        // newest first, at most 5
 groups: [{id, name, levels_earned, levels_total, percent,                         // one per group, in page order; hidden trophies are not counted
           tier: {id, name} | null, next: {id, name, need, left} | null,           // the highest tier reached; the next one, null at Gold
           tiers: [{id: "bronze"|"silver"|"gold", name, percent: 25|50|75, need, earned, earned_on, cook_id}]}],
 platinum: {id: "platinum", name, earned, groups_gold, groups_total, rule_text, earned_on, cook_id},   // Gold in all five groups
 trophies: [{id, name, group, kind: "permanent", rule_text, levels: [{level, need}],
             earned: [{level, earned_on, cook_id}], progress: {level, have, need, unit, detail} | null,
             provisional, hidden, veiled}],   // veiled: hidden and not earned, so it has the name "Hidden trophy" and no progress
 seasonal: [{id, name, kind: "seasonal"|"limited", rule_text, when,
             current: {label, from, to, state: "earned"|"open"|"upcoming"},   // this year's edition, or the next one
             editions: [{label, year, earned_on, cook_id}]}],                          // every edition earned, kept
 recurring: [{id, name, group, period: {kind: "month"|"quarter"|"year", key, label}, rule_text, top,
              this_period: {level, earned, detail}, history: [{key, label, level, earned_on, cook_id}], periods_earned}],
 themes: [{id, name, unlocked, rank_id, rank_name, need, left, how}],   // looks the Record unlocks (Mission Ops at Senior Cook, Ember at Roast Officer)
 in_progress: [trophy, ...],                                                       // closest to the next level, at most 3
 stats: {totals: {cooks, hours, pounds},                                           // counted cooks only; hours = roast in to pull
         by_cut: [{cut, name, cooks, pounds, avg_error_min, forecast_cooks}],      // most cooks first; the average miss is full-method cooks only, null with none
         by_month: [{key: "YYYY-MM", label, cooks}],                               // oldest first, the latest 12 months
         records: [{id, name, value, unit, text, earned_on, cook_id, label}],     // a record is left out when there is no data
         streak: {best, current}}}                                                 // weeks in a row; current is 0 when none is going
```

`stats.records` are personal bests, each with the cook that set it (the earlier cook when two tie): `heaviest-roast`,
`closest-forecast` (a full-method cook only, like the accuracy trophies), `longest-rest` (a full-method cook only; a rest over
2 hours is ignored, as it is a forgotten Done button) and `busiest-month` (`earned_on` is the first of that month; left out until
a month has at least 2 cooks, and when two months tie the later one is shown). `heaviest-roast` text is in pounds and ounces.
There is no longest-cook record: a longer cook is never rewarded. They are never a miss, a low or a broken run.
`avg_error_min` is the average distance between the forecast pull time and the real pull, in minutes, over the `forecast_cooks`
full-method cooks of that cut; the forecast used is the halfway one (the same `error_min` the accuracy trophies use).

`stats.streak` counts weeks in a row (Monday to Sunday) with at least one counted cook. A dinner finished before 3 am belongs to the
evening before, so a Sunday dinner finished at 12:30 am still counts for that Sunday's week. One missing week in each calendar
quarter is forgiven by itself: it does not break the run and does not count as a week. A missed week belongs to the quarter its
Monday is in. Two missing weeks in a row end the run. A second missing week in the same quarter also ends it, and the next run
restarts just after the first missing week of that quarter, so an extra earlier cook never shortens the count that follows
(weeks 2-5 and 7-9 give 7, and so do weeks 0, 2-5 and 7-9). `best` is the longest run (kept); `current` is the run that is still
going: its last week is this week or the one before, or it is two weeks back and the one full week missed can still be forgiven,
so a forgiven week never makes the run vanish. When that missed week's quarter has already used its skip, `current` counts from just
after that skip, as the next cook will (cooks in weeks 0 and 2-5 show 4 in week 7, the same as weeks 2-5 alone). Otherwise `current`
is 0 and the page shows only the best with no warning. `current` does not count the forgiven week.

The permanent trophy `weekly-streak` (service) has levels at 2, 4, 8, 12, 26 and 52 weeks. Hidden trophies, from #268: Operation Whole Hog (50 lb), Heavy Ordnance (full method, 20 lb), Light Duty
(full method, under 2 lb), Second Helping (the same cut on two different days of one week; two roasts in the oven together on one day do not count), Bullseye (all three checks within 2 minutes), Intercalary Service (February 29),
Ill-Omened Service (Friday the 13th) and Long Weekend Campaign (three days in a row), besides On the Minute and Full Muster.
Made It Work (craft, hidden, one level) is a full-method cook with `roast.cut_quality` `budget`, pulled within 5 minutes after the coolest probe reached the
pull temperature (the Prompt Pull rule). The halfway forecast is not part of it: that is the Forecast Accuracy Commendation's job. Typical and premium earn nothing. The flag is the cook's own word, so it
unlocks only this trophy: it adds no count, level, record or rank anywhere else. A cook without it, and any cook saved before it, reads as
`unstated` and does not earn it. The facts have `budget_cut`.

Permanent trophies added in rules version 8, each from a counted cook (full method where it says so):
Wireless Duty (completion: a Bluetooth meat probe used between roast in and the pull, judged by readings with a signal in dBm, since a Bluetooth
bridge's readings carry source `rtl_433`), Two Ways Agree (accuracy: full method, a thermometer reading within 3°F of the coolest meat probe before the pull: the last hand check in the 10 minutes before it, against that probe's reading closest in time, within 2 minutes), Sear Discipline (craft: full
method, the sear held within 1 minute of the planned sear time either way), Quiet Door (craft: full method, no door opening logged), Rest as
Planned (discipline: full method, the rest within 2 minutes of the planned rest either way) and Double Header (service: two counted cooks finished
on one day, one unit for each such day).

Group tiers and Platinum (rules version 9, #268): `groups` gives each of the five groups its share of the trophy levels earned,
counting the levels of its permanent trophies that are not hidden (a hidden trophy never has to be found for a tier, and its levels are in
neither number). Wireless Duty is left out of the totals too: it needs a Bluetooth probe the cook may not own, so it is still a trophy
but adds nothing to a group (`NOT_FOR_TIERS` in `awards.py`). Bronze, Silver and Gold are a quarter, half and three quarters of those levels (`need` is the number of levels, rounded up). Platinum
is Gold in all five groups. Nothing is stored: tiers come from the earned levels each time, so cooks logged before this rule count, and a tier is
dated by the cook that earned the level that reached it (`earned_on` and `cook_id` are null until it is reached). Recurring awards, seasonal and
limited editions are not part of a group's tiers. A trophy added in a later rules version adds its levels to its group.
A tier is never shown as a loss: with `tier` null the page shows no tier word, and `next.left` is what is left, in levels. Cosmetic only: a tier unlocks nothing.

`themes` lists the looks a rank unlocks (#258). Night, Day and High contrast are never in it: readability is not a reward. A look changes the
palette only; every text pair passes 4.5:1 (`tests/test_tokens.py`), and alarm words, shapes and sounds are the same in every look. It is unlocked
when `counted_cooks` reaches the rank's `need`. A live server saves that the first time it is earned, in `unlocks.json` in the cooks
folder (not inside a cook), and reads it back, so a look stays unlocked if a cook is later removed or cannot be read; a demo or replay
server neither reads nor writes it. Settings lists every look, shows a locked one with `how` and how many are left, and cannot pick it.
The browser only keeps which look is chosen (`rc-theme`: auto, night, day, contrast, mission or ember), and Settings never changes a saved
look, even when the server says it is locked.

`GET /api/awards?cook=<id>` adds `this_cook` for the completed-cook screen: `{cook_id, counted, why, earned, rank_before, rank, rank_up}`.
`earned` is the rows of `latest`-shaped awards (`id, name, group, level, levels, earned_on, cook_id, period?`) whose `cook_id` is this cook,
and `[]` when it did not count; `counted` is false with the reason in `why` (the same words as `skipped`). `rank_before` and `rank` are the
rank (`id, name, insignia, next`) just before and just after this cook, at its place among the counted cooks, so the screen can show
the rank it was promoted to (`rank_up`) and the progress to `rank.next`. Without `?cook`, `this_cook` is absent. The fixture
(`web/fixtures/awards.json`) has one example; the screen ignores which cook it names.

`GET /api/awards?reveal=hidden` returns the name, rule and progress of hidden trophies that are not earned yet (`veiled` is false, `hidden` stays
true). Anything else for `reveal` is ignored. The Record page asks for it only when the Settings option "Reveal hidden trophies"
(`revealHidden` in `rc-settings`, off by default, turned on only after an inline spoiler question) is on. A revealed trophy never appears in
`in_progress`. The Record page fetches the awards again on the `rc-prefs` event when that option changes, so turning it on or off
changes the page without a reload. A veiled trophy's `id` is not hidden: it is the trophy's key in the page and in this fixture, and it
is only a short name for the trophy, but anyone reading the API can see which ids exist. `rules_version` is 10.

`earned_on` is the date of the dinner in the cook's own time zone. Groups: `service`, `accuracy`,
`completion`, `craft`, `discipline` (and `season` for editions in `latest`). A holiday is judged on the cook's own calendar date.
`provisional` marks a cut whose profile is still experimental. A recurring award can be earned again each period; missing a period
costs nothing. A cook that cannot be read is listed in `skipped` and the rest still count.
