"""CookSession: the prediction history survives a restart."""
import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from roastcmd.planner import has_sear
from roastcmd.words import clock
from roastcmd.profiles import plan_for
from roastcmd.engine import CookEngine
from roastcmd.models import Note, Phase, PhaseEvent, Prediction, ProbeRole, Reading, Roast, Status
from roastcmd.server.app import Hub
from roastcmd.server.demo import replay_driver
from roastcmd.session import HISTORY_EVERY, CookSession
from roastcmd.store import CookStore

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone(timedelta(hours=-8)))
ROAST = Roast(9.6, 9.5, 23, ribs=4, start_temp_f=38)
PULL_FIRST = "Pull roast now and confirm meat temperature with a thermometer you trust."


class Clock:
    speed = 1.0

    def __init__(self, t=T0):
        self.t = t

    def now(self):
        return self.t


def at(m):
    return T0 + timedelta(minutes=m)


def record(m, **kw):
    return {"computed_at": at(m).isoformat(), "pull_time": at(200).isoformat(),
            "pull_time_lo": at(180).isoformat(), "pull_time_hi": at(220).isoformat(),
            "dinner_ready_time": at(240).isoformat(), "fitted_params": {}, **kw}


@pytest.fixture
def cook(tmp_path):
    """(store, cook id, clock) of a cook with nothing logged yet."""
    store = CookStore(tmp_path / "cooks")
    return store, store.create(ROAST, plan_for(None), T0), Clock()


def write_log(store, cid, lines):
    text = "\n".join(x if isinstance(x, str) else json.dumps(x) for x in lines)
    (store.path(cid) / "predictions.jsonl").write_text(text + "\n", encoding="utf-8")


def resume(store, cid, clock):
    return CookSession(store, cid, store.load_engine(cid), clock=clock)


def test_resumed_history_matches_uninterrupted_session(cook):
    store, cid, clock = cook
    live = CookSession(store, cid, CookEngine(ROAST, plan_for(None)), clock=clock)
    assert live.prediction_history == []
    events = {6: Phase.LOW_ROAST, 60: Phase.REST, 80: Phase.SEAR, 90: Phase.DONE}
    phases = set()
    # 2 min steps: not a divisor of the 5 min spacing, so the thinning has to agree too
    for m in range(0, 92, 2):
        clock.t = at(m)
        if m in events:
            live.phase_change(events[m], clock.t)
        if m < 80:
            live.ingest_reading(Reading(clock.t, "tp08s-1", ProbeRole.MEAT, 38 + m * 0.5, "sim"))
        live.predict()
        phases.add(live.eng.phase_at(clock.t))
        if m in (30, 70):  # mid-roast, and after the pull
            assert resume(store, cid, clock).prediction_history == live.prediction_history
    assert phases == {Phase.SETUP, *events.values()}
    assert len(store.load_predictions(cid)) > len(live.prediction_history) > 10

    # days later, through the server; its first prediction must not add a point to a finished cook
    clock.t = at(3 * 24 * 60)
    hub = Hub(store, clock=clock)
    hub.resume(cid)
    assert hub.session.prediction_history == live.prediction_history
    hub.session.predict()
    assert hub.session.prediction_history == live.prediction_history
    assert len(hub.state()["prediction_history"]) == len(live.prediction_history)


def test_spacing_continues_across_a_resume(cook):
    store, cid, clock = cook
    write_log(store, cid, [record(0), record(4), record(5)])
    clock.t = at(8)
    s = resume(store, cid, clock)
    s.predict()
    assert [h["computed_at"] for h in s.prediction_history] == [at(0), at(5)]
    clock.t = at(5) + HISTORY_EVERY
    s.predict()
    assert [h["computed_at"] for h in s.prediction_history] == [at(0), at(5), at(10)]


def test_unusable_records_are_skipped(cook):
    store, cid, clock = cook
    clock.t = at(60)
    no_key = record(10)
    del no_key["dinner_ready_time"]
    write_log(store, cid, [
        record(0), no_key, record(10, pull_time=None), record(10, pull_time="soon"), record(10, pull_time=5),
        record(10, computed_at=None), record(10, computed_at="2026-12-01T12:10:00"),
        record(10, pull_time_lo="2026-12-01T15:00:00"), record(10, fitted_params=[1]),
        "5", "null", "[]", "", record(90),  # 90: later than now
        record(20, computed_at=at(20).astimezone(timezone.utc).isoformat()),
        record(30, pull_time_lo=None, pull_time_hi=None), '{"computed_at": "2026-12-'])
    s = resume(store, cid, clock)
    assert [h["computed_at"] for h in s.prediction_history] == [at(0), at(20), at(30)]
    s.predict()
    assert s.prediction_history[-1]["computed_at"] == at(60)


def test_unreadable_log_does_not_stop_a_resume(cook):
    store, cid, clock = cook
    log = store.path(cid) / "predictions.jsonl"
    log.write_bytes(b"\xff\xfe\x00")
    assert resume(store, cid, clock).prediction_history == []
    log.unlink()
    assert resume(store, cid, clock).prediction_history == []


def test_replay_starts_without_the_recorded_history(cook, tmp_path):
    store, cid, clock = cook
    store.append_reading(cid, Reading(T0, "tp08s-1", ProbeRole.MEAT, 40.0, "sim"))
    write_log(store, cid, [record(0), record(5)])
    hub = Hub(CookStore(tmp_path / "replay"), mode="replay")
    replay_driver(hub, hub.store, store, cid)
    assert hub.session.prediction_history == []


def test_signal_level_is_saved_resumed_and_shown_per_probe(cook):
    from roastcmd.models import Signal
    store, cid, clock = cook
    s = CookSession(store, cid, CookEngine(ROAST, plan_for(None)), clock=clock)
    sig = Signal(scale="dbfs", rssi_db=-9.1, snr_db=22.4, noise_db=-31.5)
    s.ingest_reading(Reading(at(1), "tp08s-1", ProbeRole.MEAT, 40.0, "rtl_433", sig))
    s.ingest_reading(Reading(at(1), "tp07s-1", ProbeRole.AMBIENT, 70.0, "rtl_433"))
    lines = (store.path(cid) / "readings.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(lines[0])["signal"] == {"scale": "dbfs", "rssi_db": -9.1, "snr_db": 22.4, "noise_db": -31.5}
    assert "signal" not in json.loads(lines[1])  # no level: saved as before
    probes = {p["probe_id"]: p for p in s.probes(at(2))}
    assert probes["tp08s-1"]["signal"]["rssi_db"] == -9.1
    assert probes["tp07s-1"]["signal"] is None
    again = store.load_engine(cid)
    assert [r.signal for r in again.readings] == [sig, None]


def test_a_hand_edited_signal_does_not_lose_the_reading(tmp_path):
    from roastcmd.store import reading_from_dict
    base = {"t": at(1).isoformat(), "probe_id": "tp08s-1", "role": "meat", "temp_f": 40.0, "source": "rtl_433"}
    for bad in ("loud", {"rssi_db": -9}, {"scale": "dbfs", "rssi_db": "x"}):
        r = reading_from_dict({**base, "signal": bad})
        assert r.temp_f == 40.0
    assert reading_from_dict({**base, "signal": "loud"}).signal is None
    assert reading_from_dict({**base, "signal": {"scale": "dbfs", "rssi_db": "x"}}).signal.rssi_db is None


def test_a_saved_bluetooth_signal_keeps_its_age(cook):
    """A strength measured an hour before the packet must still say so after a restart, an import or a replay."""
    from roastcmd.models import Signal
    from roastcmd.store import reading_from_dict, reading_to_dict
    store, cid, clock = cook
    sig = Signal(scale="dbm", rssi_db=-61.0, age_s=3600.0)
    r = Reading(at(1), "tp930-1", ProbeRole.MEAT, 40.0, "ble", sig)
    assert reading_to_dict(r)["signal"] == {"scale": "dbm", "rssi_db": -61.0, "age_s": 3600.0}
    assert reading_from_dict(reading_to_dict(r)).signal == sig
    store.append_reading(cid, r)
    assert [x.signal for x in store.load_engine(cid).readings] == [sig]


def test_pull_alerts_reach_listeners_once(cook):
    from roastcmd.models import PhaseEvent
    store, cid, clock = cook
    eng = CookEngine(ROAST, plan_for(None))
    s = CookSession(store, cid, eng, clock=clock)
    eng.add_event(PhaseEvent(at(0), Phase.LOW_ROAST, 250.0))
    got = []
    s.listeners.append(lambda ev: got.append(ev) if ev["type"] == "notice" else None)
    for m in range(0, 5):
        s.ingest_reading(Reading(at(10 + m), "tp08s-1", ProbeRole.MEAT, 117.0 + m, "rtl_433"))
    s.predict(at(15))
    s.predict(at(16))
    alarms = [e for e in got if e["level"] == "alarm"]
    assert len(alarms) == 1 and alarms[0]["text"] == PULL_FIRST
    s.ingest_reading(Reading(at(20), "tp08s-1", ProbeRole.MEAT, 124.0, "rtl_433"))
    s.predict(at(20))
    alarms = [e for e in got if e["level"] == "alarm"]
    assert len(alarms) == 2 and alarms[0]["pull_alarm"] == alarms[1]["pull_alarm"]   # missed: again (#196)
    assert s.silence_alarm("another") == "that alarm is already over"
    assert s.silence_alarm(alarms[0]["pull_alarm"]) == "alarm silenced"
    s.predict(at(40))
    assert len([e for e in got if e["level"] == "alarm"]) == 2


def test_a_raised_pull_ends_a_silence_while_the_roast_is_past_it(cook):
    from roastcmd.models import PhaseEvent
    store, cid, clock = cook
    eng = CookEngine(ROAST, plan_for(None))
    s = CookSession(store, cid, eng, clock=clock)
    eng.add_event(PhaseEvent(at(0), Phase.LOW_ROAST, 250.0))
    s.set_pull_temp(125)
    got = []
    s.listeners.append(lambda ev: got.append(ev) if ev["type"] == "alarm_over" or ev.get("pull_alarm") else None)
    s.add_reading("m", 131.0, at(200))
    s.predict(at(200))
    first = got[-1]["pull_alarm"]
    s.silence_alarm(first)
    s.predict(at(206))
    assert len(got) == 1
    s.set_pull_temp(128)
    s.predict(at(207))
    assert got[1] == {"type": "alarm_over", "pull_alarm": first}   # the pages take the old one down, then ring
    assert got[2]["level"] == "alarm" and got[2]["pull_alarm"] != first and got[2]["text"] == PULL_FIRST
    s.add_event(Phase.REST, at(208))
    s.predict(at(208))
    s.undo()                                                       # not pulled after all: it sounds at once
    s.predict(at(209))
    assert got[-1]["level"] == "alarm" and got[-1]["pull_alarm"] not in (first, got[2]["pull_alarm"])


def test_an_answered_check_is_reported_as_over(cook):
    from roastcmd.models import PhaseEvent
    store, cid, clock = cook
    eng = CookEngine(ROAST, plan_for(None))
    s = CookSession(store, cid, eng, clock=clock)
    eng.add_event(PhaseEvent(at(0), Phase.LOW_ROAST, 250.0))
    got = []
    s.listeners.append(lambda ev: got.append(ev) if ev["type"] in ("notice", "alarm_over") else None)
    clock.t = at(600)
    s.predict()
    check = got[-1]["pull_alarm"]
    assert got[-1]["text"].startswith("Check center with a thermometer and enter reading. No meat reading for")
    s.add_reading("m", 150.0, at(601))
    s.predict(at(601))      # the reading is at the pull: the request is over before the real alarm sounds
    assert got[1] == {"type": "alarm_over", "pull_alarm": check}
    assert got[2]["text"] == PULL_FIRST and got[2]["pull_alarm"] != check
    s.add_event(Phase.REST, at(602))
    s.predict(at(602))
    assert {"type": "alarm_over", "pull_alarm": got[2]["pull_alarm"]} in got


def test_pulling_into_a_hot_oven_ends_the_pull_alarm_and_still_calls_for_the_sear(cook):   # #196 with #219
    from roastcmd.models import PhaseEvent
    store, cid, clock = cook
    eng = CookEngine(ROAST, plan_for(None))
    s = CookSession(store, cid, eng, clock=clock)
    eng.add_event(PhaseEvent(at(0), Phase.LOW_ROAST, 250.0))
    got = []
    s.listeners.append(lambda ev: got.append(ev) if ev["type"] in ("notice", "alarm_over") else None)
    s.add_reading("m", 150.0, at(200))
    s.predict(at(200))
    pull = got[-1]["pull_alarm"]
    s.add_event(Phase.REST, at(201))
    s.predict(at(201))
    assert got[-1] == {"type": "alarm_over", "pull_alarm": pull}
    end = 201 + eng.plan.rest_min
    s.ingest_reading(Reading(at(end), "air", ProbeRole.AMBIENT, eng.plan.sear_oven_f, "rtl_433"))
    n = len(got)
    s.predict(at(end))
    sear = [e for e in got[n:] if e["type"] == "notice" and e["level"] == "alarm"]
    assert len(sear) == 1 and sear[0]["text"].startswith("Take meat probe out, put roast in oven") and "pull_alarm" not in sear[0]
    s.ingest_reading(Reading(at(end + 10), "air", ProbeRole.AMBIENT, eng.plan.sear_oven_f, "rtl_433"))
    s.predict(at(end + 10))      # the sear alarm sounds once: only a pull alarm repeats
    assert len([e for e in got[n:] if e["type"] == "notice" and e["level"] == "alarm"]) == 1


@pytest.mark.scenario(177)
def test_a_probe_that_goes_quiet_is_warned_about_once(cook):
    """#177: the probe dies before the roast is done; the cook is told it has gone quiet, once, and the others are not."""
    from roastcmd.models import PhaseEvent
    store, cid, clock = cook
    eng = CookEngine(ROAST, plan_for(None))
    s = CookSession(store, cid, eng, clock=clock)
    eng.add_event(PhaseEvent(at(0), Phase.LOW_ROAST, 250.0))
    s.expect_probes({"tp08s-1": "meat", "tp08s-2": "meat"}, {}, at(0))
    got = []
    s.listeners.append(lambda ev: got.append(ev) if ev["type"] == "notice" else None)
    for m in range(0, 60, 2):
        s.ingest_reading(Reading(at(m), "tp08s-2", ProbeRole.MEAT, 50.0 + m / 3, "rtl_433"))
        if m < 20:
            s.ingest_reading(Reading(at(m), "tp08s-1", ProbeRole.MEAT, 50.0 + m / 3, "rtl_433"))
    s.check_probes(at(21))
    assert got == []                                     # not yet: under the stale limit
    s.check_probes(at(30))
    s.check_probes(at(31))
    quiet = [e for e in got if e["text"].endswith("plug, distance, and batteries. No reading for 12 min.")]
    assert len(quiet) == 1 and "probe 1" in quiet[0]["text"] and quiet[0]["level"] == "warn"
    assert not any("tp08s-2" in e["text"] for e in got)


def test_no_lost_probe_warning_once_the_cook_is_done(cook):
    """#369: probes are switched off after Done, so a quiet one is not worth a warning."""
    from roastcmd.models import PhaseEvent
    store, cid, clock = cook
    eng = CookEngine(ROAST, plan_for(None))
    s = CookSession(store, cid, eng, clock=clock)
    eng.add_event(PhaseEvent(at(0), Phase.LOW_ROAST, 250.0))
    s.expect_probes({"tp08s-1": "meat", "tp08s-2": "meat"}, {}, at(0))
    s.ingest_reading(Reading(at(5), "tp08s-1", ProbeRole.MEAT, 120.0, "rtl_433"))
    eng.add_event(PhaseEvent(at(10), Phase.DONE))
    got = []
    s.listeners.append(lambda ev: got.append(ev) if ev["type"] == "notice" else None)
    s.check_probes(at(60))
    assert got == []


@pytest.mark.parametrize("cut,profile,pull_f", [("chicken", "roast-chicken", 160.0), ("pork_loin", "pork-loin", 135.0)])
def test_a_quiet_meat_probe_is_still_warned_about_after_done_until_it_is_safe(tmp_path, cut, profile, pull_f):
    """#369: after Done, a quiet meat probe is worth a warning only while the rest may still rise and NOT SAFE is up."""
    from roastcmd.models import PhaseEvent
    roast = Roast(4.0, 9.0, 14.0, bone_in=False, start_temp_f=38, cut=cut)
    safe = {"chicken": 165.0, "pork_loin": 145.0}[cut]
    for peak, warned in ((safe - 8, 1), (safe + 2, 0)):
        store = CookStore(tmp_path / f"{cut}-{peak}")
        cid = store.create(roast, plan_for(profile), T0)
        eng = CookEngine(roast, plan_for(profile))
        s = CookSession(store, cid, eng, clock=Clock())
        eng.add_event(PhaseEvent(at(0), Phase.LOW_ROAST, 425.0))
        s.expect_probes({"tp08s-1": "meat", "tp08s-2": "ambient"}, {}, at(0))
        eng.add_event(PhaseEvent(at(100), Phase.REST))
        s.ingest_reading(Reading(at(100), "tp08s-1", ProbeRole.MEAT, pull_f, "rtl_433"))
        s.ingest_reading(Reading(at(105), "tp08s-1", ProbeRole.MEAT, peak, "rtl_433"))
        eng.add_event(PhaseEvent(at(106), Phase.DONE))
        s.predict(at(106))
        assert eng.rest_rising(at(115))
        got = []
        s.listeners.append(lambda ev: got.append(ev) if ev["type"] == "notice" else None)
        s.check_probes(at(115))
        assert [e["text"].split(":")[0] for e in got] == ["Check probe 1"] * warned   # the air probe is never warned about


@pytest.mark.parametrize("safety,watched", [("not_yet", ["tp08s-1"]), ("reached", []), ("unknown", []), (None, [])])
def test_the_probes_worth_watching_after_done_go_by_the_safety_field(cook, safety, watched):
    """#561: by `prediction.safety`, whatever the notes say; only a meat probe, and only while the roast may still rise."""
    store, cid, clock = cook
    s = CookSession(store, cid, CookEngine(ROAST, plan_for("prime-rib-preheated")), clock=clock)
    s.eng.add_event(PhaseEvent(at(0), Phase.LOW_ROAST, 250.0))
    s.expect_probes({"tp08s-1": "meat", "tp07s-1": "ambient"}, {}, at(0))
    words = Note("NOT SAFE YET, say these words.", "resting")
    s.prediction = replace(s.predict(at(30)), safety=safety, notes=[words])
    assert s._probes_worth_watching(at(30)) == ["tp08s-1", "tp07s-1"]        # until Done, every probe
    s.eng.add_event(PhaseEvent(at(100), Phase.REST))
    s.eng.add_event(PhaseEvent(at(106), Phase.DONE))
    assert s.eng.rest_rising(at(115)) and s._probes_worth_watching(at(115)) == watched
    late = at(106 + 24 * 60)
    assert not s.eng.rest_rising(late) and s._probes_worth_watching(late) == []
    s.prediction = None
    assert s._probes_worth_watching(at(115)) == []


def _seared(cook):
    """A cook seared at minute 100 for 8 min, its app stopped at minute 100: (store, cook id, clock)."""
    store, cid, clock = cook
    s = CookSession(store, cid, CookEngine(ROAST, plan_for("prime-rib-preheated")), clock=clock)
    store.save_plan(cid, s.eng.plan)
    for m, ph in ((0, Phase.LOW_ROAST), (60, Phase.REST), (61, Phase.SEAR_PREHEAT), (100, Phase.SEAR)):
        clock.t = at(m)
        s.phase_change(ph, at(m))
    return store, cid, clock, s


def _heard(s):
    got = []
    s.add_listener(lambda ev: got.append(ev) if ev["type"] == "notice" else None)
    return got


def test_step_alerts_need_no_reading_and_no_forecast(cook):
    _, _, clock, s = _seared(cook)
    got = _heard(s)
    for m in (107.9, 108, 108.1):
        clock.t = at(m)
        s.check_steps()
    s.predict(at(108.2))
    assert [(e["level"], e["t"]) for e in got] == [("alarm", at(108))] and "Sear time is up" in got[0]["text"]


def test_resume_does_not_replay_a_step_alert(cook):
    store, cid, clock, s = _seared(cook)
    s.predict(at(109))                       # raised, and logged as the last sign of life
    clock.t = at(110)
    r = resume(store, cid, clock)
    got = _heard(r)
    for m in (110, 111, 130):
        clock.t = at(m)
        r.check_steps()
    assert got == []


@pytest.mark.parametrize("back,heard", [(112, 1), (100 + 24 * 60, 0)])
def test_resume_tells_a_step_that_came_due_while_the_app_was_down(cook, back, heard):
    store, cid, clock, _ = _seared(cook)
    clock.t = at(back)
    r = resume(store, cid, clock)
    got = _heard(r)
    r.check_steps()
    assert got == []                         # the pages are still connecting
    for m in (1, 2):
        clock.t = at(back + m)
        r.check_steps()
    assert len(got) == heard


def test_undo_then_a_new_sear_and_a_longer_rest_tell_again(cook):
    _, _, clock, s = _seared(cook)
    got = _heard(s)

    def go(m):
        clock.t = at(m)
        s.check_steps()
        out = [e["text"] for e in got]
        got.clear()
        return out
    assert "Sear time is up" in go(108)[0]
    s.undo()
    assert "put roast in oven, and mark the sear" in go(109)[0]     # never told: the sear was marked before the first check
    s.set_rest_min(60)
    assert go(110) == [] and "put roast in oven" in go(120)[0]
    s.phase_change(Phase.SEAR, at(121))
    assert go(121) == [] and "Sear time is up" in go(129)[0] and go(130) == []


def test_check_steps_does_not_wait_for_a_slow_forecast(cook):
    import threading
    _, _, clock, s = _seared(cook)
    got = _heard(s)
    clock.t = at(108)
    with s.lock:
        t = threading.Thread(target=lambda: s.check_steps(wait=False))
        t.start()
        t.join(5)
        assert not t.is_alive() and got == []
    s.check_steps(wait=False)
    assert len(got) == 1


# ---------------------------------------------------------------- a mark takes down the alerts before it (#242, #244)
def _stepping(cook, sear=True):
    """(session, clock, events, go) of a roast put in at 0. go(m) checks the steps at minute m and returns what was sent:
    "+kind" for an alert raised, "-kind" for one taken down."""
    from dataclasses import replace
    store, cid, clock = cook
    plan = replace(plan_for("prime-rib-preheated"), rest_min=30, sear_preheat_min=15, sear_min=8 if sear else 0)
    s = CookSession(store, cid, CookEngine(ROAST, plan), clock=clock)
    store.save_plan(cid, plan)
    s.phase_change(Phase.LOW_ROAST, at(0))
    got = []
    s.add_listener(lambda ev: got.append(("+" if ev["type"] == "notice" else "-") + ev["step_alert"]) if "step_alert" in ev else None)

    def go(m):
        clock.t = at(m)
        s.check_steps()
        out = got[:]
        got.clear()
        return out
    return s, clock, go


def _mark(s, clock, phase, m):
    clock.t = at(m)
    s.phase_change(phase, at(m))


def _hot(s, m, f=None):
    s.ingest_reading(Reading(at(m), "air", ProbeRole.AMBIENT, f or s.eng.plan.sear_oven_f, "rtl_433"))


def test_each_mark_takes_down_the_alerts_of_the_step_before(cook):
    s, clock, go = _stepping(cook)
    _mark(s, clock, Phase.REST, 100)
    assert go(115) == ["+preheat"] and go(130) == ["+preheat-missed"] and s.steps_up == {"preheat", "preheat-missed"}
    _mark(s, clock, Phase.SEAR_PREHEAT, 131)
    assert go(131) == ["-preheat", "-preheat-missed"] and not s.steps_up
    _hot(s, 150, 300)
    assert go(151) == ["+oven-late"]
    _hot(s, 151.5)
    _hot(s, 152)                                            # a lone jump is held as a possible bad reading
    assert go(152) == ["+sear-in"] and s.steps_up == {"oven-late", "sear-in"}   # only a mark takes one down
    _mark(s, clock, Phase.SEAR, 153)
    assert go(153) == ["-oven-late", "-sear-in"]
    assert go(161) == ["+sear-out"] and go(162) == []
    _mark(s, clock, Phase.DONE, 163)
    assert go(163) == ["-sear-out"] and go(164) == [] and not s.steps_up


def test_rest_over_ends_with_done(cook):
    s, clock, go = _stepping(cook, sear=False)
    _mark(s, clock, Phase.REST, 100)
    assert go(130) == ["+rest-over"]
    _mark(s, clock, Phase.DONE, 135)
    assert go(135) == ["-rest-over"]


def test_a_preheat_marked_late_leaves_the_call_for_the_sear_up(cook):
    s, clock, go = _stepping(cook)
    _mark(s, clock, Phase.REST, 100)
    _hot(s, 129)
    assert go(130) == ["+sear-in"]
    _mark(s, clock, Phase.SEAR_PREHEAT, 131)
    assert go(131) == [] and s.steps_up == {"sear-in"}      # the roast is still not in
    s.door(at(132))                                         # not a step
    assert go(132) == []
    _mark(s, clock, Phase.DONE, 133)                        # steps skipped
    assert go(133) == ["-sear-in"]


def test_undoing_the_mark_brings_the_alert_back(cook):
    s, clock, go = _stepping(cook)
    _mark(s, clock, Phase.REST, 100)
    _mark(s, clock, Phase.SEAR, 131)
    assert go(139) == ["+sear-out"]
    _mark(s, clock, Phase.DONE, 140)
    assert go(140) == ["-sear-out"]
    s.undo()                                                # not done after all: the roast is still in there
    assert go(141) == ["+sear-out"] and go(142) == []
    _mark(s, clock, Phase.DONE, 143)
    assert go(143) == ["-sear-out"]


def test_correcting_a_mark_follows_the_rules_for_raising(cook):
    s, clock, go = _stepping(cook)
    _mark(s, clock, Phase.REST, 100)
    _mark(s, clock, Phase.SEAR, 131)
    assert go(139) == ["+sear-out"]
    s.undo()
    assert "-sear-out" not in go(140)
    s.phase_change(Phase.SEAR, at(130))                     # corrected to earlier: it still holds, and was said
    out = go(141)
    assert not any("sear-out" in e for e in out) and "sear-out" in s.steps_up
    s.undo()
    _mark(s, clock, Phase.SEAR, 142)                        # the real sear is later: the old alarm goes, and it is told again
    assert "-sear-out" in go(142) and "sear-out" not in s.steps_up
    assert go(150) == ["+sear-out"]


def test_a_longer_rest_takes_the_call_for_the_sear_down_until_it_is_due(cook):
    s, clock, go = _stepping(cook)
    _mark(s, clock, Phase.REST, 100)
    _hot(s, 129)
    assert go(130) == ["+sear-in"]
    s.set_rest_min(40)
    assert go(131) == ["-sear-in"]
    _hot(s, 139)
    assert go(140) == ["+sear-in"]


def test_the_warnings_before_the_pull_end_with_the_pull(cook, monkeypatch):   # #244
    from types import SimpleNamespace
    s, clock, go = _stepping(cook)
    monkeypatch.setattr(s.eng, "predict", lambda now: SimpleNamespace(
        computed_at=now, notes=[], fitted_params={}, pull_time=at(100), pull_time_lo=None, pull_time_hi=None, dinner_ready_time=None))
    for m in (86, 87, 96):
        clock.t = at(m)
        s.predict(log=False)
    assert go(97) == ["+pull-soon"] * 2 and s.steps_up == {"pull-soon"}
    _mark(s, clock, Phase.REST, 98)
    assert go(98) == ["-pull-soon"] and not s.steps_up
    s.undo()
    s.predict(log=False)
    assert go(98) == ["+pull-soon"]                          # not pulled: the warning still holds


def test_after_a_restart_the_next_mark_still_takes_the_alert_down(cook):
    store, cid, _ = cook
    s, clock, go = _stepping(cook)
    _mark(s, clock, Phase.REST, 100)
    _mark(s, clock, Phase.SEAR, 131)
    assert go(139) == ["+sear-out"]
    clock.t = at(140)
    r = resume(store, cid, clock)
    assert r.steps_up == {"sear-out"}                       # so a page that shows it keeps it
    got = []
    r.add_listener(lambda ev: got.append(ev) if ev["type"] == "alarm_over" else None)
    r.phase_change(Phase.DONE, at(140))
    r.check_steps()
    assert got == [{"type": "alarm_over", "step_alert": "sear-out"}] and not r.steps_up


def test_a_later_preheat_mark_takes_down_a_call_that_went_by_the_planned_preheat(cook):
    s, clock, go = _stepping(cook)
    _mark(s, clock, Phase.REST, 100)
    _mark(s, clock, Phase.SEAR_PREHEAT, 110)
    assert go(130) == ["+sear-in"]                          # no oven probe: rest and planned preheat are over
    s.undo()
    _mark(s, clock, Phase.SEAR_PREHEAT, 131)                # it was really marked now: not hot before 146
    assert go(131) == ["-sear-in"] and go(140) == [] and not s.steps_up
    assert go(146) == ["+sear-in"] and go(147) == []


def test_a_call_from_a_hot_oven_outlasts_a_late_preheat_mark_and_a_silent_probe(cook):
    s, clock, go = _stepping(cook)
    _mark(s, clock, Phase.REST, 100)
    _hot(s, 129)
    assert go(130) == ["+sear-in"]
    _mark(s, clock, Phase.SEAR_PREHEAT, 131)
    assert go(131) == [] and go(145) == [] and s.steps_up == {"sear-in"}
    assert go(146) == ["-sear-in", "+sear-in"]              # told again by the clock: the new one replaces the old
    assert s.steps_up == {"sear-in"} and go(147) == []


def test_undoing_the_pull_ends_the_alerts_after_it_and_not_those_before_it(cook):
    s, clock, go = _stepping(cook)
    pulls = []
    s.add_listener(lambda ev: pulls.append(ev) if ev.get("pull_alarm") else None)
    _mark(s, clock, Phase.REST, 100)
    assert go(115) == ["+preheat"] and go(130) == ["+preheat-missed"]
    s.undo()                                                # never pulled: do not heat an oven with the roast in it
    assert go(131) == ["-preheat", "-preheat-missed"] and go(140) == [] and not s.steps_up
    s.add_reading("m", 150.0, at(141))
    clock.t = at(141)
    s.predict()
    assert pulls[-1]["type"] == "notice" and pulls[-1]["level"] == "alarm"   # the pull alarm still works
    s.phase_change(Phase.REST, at(100))                     # pulled at 100 after all
    assert go(142) == ["+preheat-missed"]
    s.predict()
    assert pulls[-1]["type"] == "alarm_over"


def test_pull_warnings_still_come_and_go_after_an_undone_pull(cook, monkeypatch):
    from types import SimpleNamespace
    s, clock, go = _stepping(cook)
    monkeypatch.setattr(s.eng, "predict", lambda now: SimpleNamespace(
        computed_at=now, notes=[], fitted_params={}, pull_time=at(150), pull_time_lo=None, pull_time_hi=None, dinner_ready_time=None))
    _mark(s, clock, Phase.REST, 100)
    assert go(130) == ["+preheat-missed"]
    s.undo()
    assert go(131) == ["-preheat-missed"]
    clock.t = at(136)
    s.predict(log=False)
    assert go(136) == ["+pull-soon"] and go(137) == [] and s.steps_up == {"pull-soon"}
    _mark(s, clock, Phase.REST, 149)
    assert go(149) == ["-pull-soon"]


def test_a_late_oven_alarm_in_the_rest_survives_a_restart(cook):
    store, cid, _ = cook
    s, clock, go = _stepping(cook)
    _mark(s, clock, Phase.SEAR_PREHEAT, 95)                 # before the pull, so the phase is "rest"
    _mark(s, clock, Phase.REST, 100)
    _hot(s, 134, 300)
    assert go(135) == ["+oven-late"]
    clock.t = at(136)
    r = resume(store, cid, clock)
    assert "oven-late" in r.steps_up and r.eng.phase_at(at(136)) == Phase.REST
    r.check_steps()
    assert "oven-late" in r.steps_up


ASK = "Check center with a thermometer and enter reading. No meat reading"


def _asked(s, clock, minutes, heard):
    """Predict at each minute; the minutes at which a first meat reading was asked for."""
    out = []
    for m in minutes:
        clock.t = at(m)
        n = len(heard)
        s.predict()
        out += [m for text in heard[n:] if text.startswith(ASK)]
    return out


def _listen(s):
    heard = []
    s.add_listener(lambda ev: heard.append(ev["text"]) if ev["type"] == "notice" else None)
    return heard


def _forecast(s, monkeypatch, pull=100, lo=80):
    """Give this session a fixed forecast, so that only the requests are tested."""
    def predict(now):
        return Prediction(computed_at=now, status=Status.INSUFFICIENT_DATA, pull_time=at(pull), pull_time_lo=at(lo),
                          pull_time_hi=at(pull + 20), dinner_ready_time=at(pull + 40), minutes_vs_target=None,
                          recommendation=None)
    monkeypatch.setattr(s.eng, "predict", predict)


@pytest.fixture
def unread(cook, monkeypatch):   # #231
    store, cid, clock = cook
    s = CookSession(store, cid, CookEngine(ROAST, plan_for(None)), clock=clock)
    _forecast(s, monkeypatch)
    s.phase_change(Phase.LOW_ROAST, at(0))
    return s, clock, _listen(s)


def test_a_first_reading_is_asked_for_twice_at_most(unread):
    s, clock, heard = unread
    assert _asked(s, clock, range(0, 90), heard) == [50, 65]


def test_a_working_probe_or_a_typed_reading_gets_no_request(unread):
    s, clock, heard = unread
    clock.t = at(45)
    s.add_reading("m", 90, at(45))
    assert _asked(s, clock, range(45, 90), heard) == []
    assert any(t.startswith("Pull roast in") for t in heard) and not any(t.startswith(ASK) for t in heard)


def test_a_reading_that_is_removed_does_not_bring_a_request_at_once(unread):
    s, clock, heard = unread
    clock.t = at(45)
    s.add_reading("m", 90, at(45))
    assert _asked(s, clock, range(45, 55), heard) == []
    s.undo()
    assert _asked(s, clock, range(55, 75), heard) == [65]


@pytest.mark.parametrize("stop, after", [(40, [51]), (55, [65]), (70, [])])
def test_a_resume_does_not_repeat_a_request_and_still_makes_a_missed_one(unread, cook, monkeypatch, stop, after):
    s, clock, heard = unread
    before = _asked(s, clock, range(0, stop + 1), heard)
    store, cid, _ = cook
    clock.t = at(50 if stop == 40 else stop + 2)
    r = resume(store, cid, clock)
    _forecast(r, monkeypatch)
    heard = _listen(r)
    start = int((clock.t - T0).total_seconds() // 60)
    assert _asked(r, clock, range(start, 75), heard)[:1] == after   # not in the first seconds, before a page is back
    assert len(before) + len(after) <= 2


def test_going_in_again_after_an_undo_starts_the_requests_afresh(unread, monkeypatch):
    s, clock, heard = unread
    assert _asked(s, clock, range(0, 60), heard) == [50]
    s.undo()                                   # it was not in yet
    s.phase_change(Phase.LOW_ROAST, at(59))    # pressed again before any forecast ran
    _forecast(s, monkeypatch, pull=200, lo=180)
    assert _asked(s, clock, range(60, 190), heard) == [130, 165]


def test_a_start_temperature_typed_just_after_in_does_not_count(unread):
    s, clock, heard = unread
    s.add_reading("m", 38, at(1))
    out = []
    for m in range(0, 90):
        clock.t = at(m)
        n = len(heard)
        s.predict()
        out += [m for t in heard[n:] if t == f"{ASK} for {m - 1} min."]
    assert out == [50, 65]   # counted from the start temperature


def test_a_request_is_taken_down_by_a_reading_by_the_next_one_and_by_the_pull(unread):
    s, clock, _ = unread
    seen = []
    s.add_listener(lambda ev: seen.append(("+" if ev["type"] == "notice" else "-") + ev["step_alert"])
                   if ev["type"] in ("notice", "alarm_over") and ev.get("step_alert") == "first-reading" else None)

    def go(m):
        clock.t = at(m)
        s.predict()
        out = seen[:]
        seen.clear()
        return out
    assert go(50) == ["+first-reading"] and "first-reading" in s.steps_up
    s.add_reading("m", 38, at(1))              # only the start temperature: still asked for
    assert go(60) == [] and go(65) == ["-first-reading", "+first-reading"]
    s.add_reading("m", 90, at(66))
    assert go(66) == ["-first-reading"] and "first-reading" not in s.steps_up
    s.undo()
    assert go(67) == []
    s.steps_up |= {"first-reading"}
    s.phase_change(Phase.REST, at(68))
    assert go(68) == ["-first-reading"]


def test_two_cooks_are_asked_apart(unread, cook, monkeypatch):
    s, clock, heard = unread
    store = cook[0]
    other = CookSession(store, store.create(ROAST, plan_for(None), T0), CookEngine(ROAST, plan_for(None)), clock=clock)
    _forecast(other, monkeypatch)
    other.phase_change(Phase.LOW_ROAST, at(0))
    other.add_reading("m", 60, at(25))
    theirs = _listen(other)
    assert _asked(s, clock, range(40, 60), heard) == [50]
    assert _asked(other, clock, range(40, 90), theirs) == []


@pytest.mark.parametrize("m, final", [(103, False), (108, True)])
def test_the_final_rest_is_not_answered_as_a_pull_and_survives_a_resume(cook, m, final):   # #361
    store, cid, clock, s = _seared(cook)
    s.eng.plan.sear_min = 8.0
    store.save_plan(cid, s.eng.plan)
    clock.t = at(m)
    (said,) = s.phase_change(Phase.REST, at(m))
    assert said.startswith("ok: out of the sear at" if final else "ok: pulled at")
    assert ("Carve when you are ready." in said) is final and ("leave meat probe in" in said) is not final
    clock.t = at(m + 5)
    r = resume(store, cid, clock)
    got = _heard(r)
    for later in (m + 5, m + 10, m + 40):
        clock.t = at(later)
        r.check_steps()
    assert got == [] and ("sear-in" in r.steps_up) is not final   # the sear step was due before the restart: still up, not sounded again


def test_typing_a_pull_temperature_again_clears_the_cooler_oven_note(cook):
    """#198: the note goes by the oven at the time the pull temperature was typed, also after a restart."""
    store, cid, clock = cook
    s = resume(store, cid, clock)
    s.eng.plan.low_oven_f, s.eng.plan.sear_min, s.eng.plan.sear_preheat_min, s.eng.plan.rest_min = 250, 0, 0, 30
    s.eng.plan.cold_start = s.eng.plan.rest_uncovered = False
    s.set_pull_temp(118)
    s.phase_change(Phase.LOW_ROAST, T0, 250)
    for m in range(0, 121, 5):
        clock.t = at(m)
        s.ingest_reading(Reading(clock.t, "m1", ProbeRole.MEAT, 40 + 45 * (m / 120) ** 1.5, "manual"))
    s.set_setpoint(200, clock.t)

    def noted(x):
        return any(n.startswith("Check pull temperature") for n in x.predict().notes)
    clock.t = at(121)
    assert noted(s) and noted(resume(store, cid, clock))
    s.set_pull_temp(121)
    assert not noted(s) and not noted(resume(store, cid, clock))
    s.set_dinner(at(400))   # any other plan change keeps it
    assert not noted(resume(store, cid, clock))
    path = store.path(cid) / "plan.json"
    for odd in ("nonsense", 5, "2026-12-01T12:00:00"):
        path.write_text(json.dumps(json.loads(path.read_text(encoding="utf-8")) | {"pull_typed_at": odd}), encoding="utf-8")
        assert store.load_engine(cid).pull_typed_at is None


@pytest.mark.parametrize("profile, roast", [("prime-rib-preheated", "low roast"), ("roast-chicken", "roast")])
def test_replies_use_12_hour_times_and_plain_phase_names(tmp_path, profile, roast):   # #246
    store, plan, clock = CookStore(tmp_path / "cooks"), plan_for(profile, low_oven_f=250), Clock(at(72))
    s = CookSession(store, store.create(ROAST, plan, T0), CookEngine(ROAST, plan), clock=clock)
    assert s.set_dinner(at(390)) == "dinner target Tue 6:30 PM"
    assert s.phase_change(Phase.LOW_ROAST, at(72)) == [f"ok: {roast} at 1:12 PM, oven 250 F"]
    assert s.set_setpoint(225, at(80)) == "ok: oven set to 225 F at 1:20 PM"
    assert s.door(at(85)) == "ok: door opened at 1:25 PM"
    s.add_reading("m", 60, at(90))
    assert [s.undo() for _ in range(4)] == [
        "removed reading Meat 1 (manual) 60 F at 1:30 PM", "removed event: door opened at 1:25 PM",
        "removed event: oven set to 225 F at 1:20 PM", f"removed event: {roast} at 1:12 PM"]
    assert s.phase_change(Phase.DONE, at(95)) == ["ok: served at 1:35 PM"]


def _pull_alarm_cook(cook, plan, temps=None, later=()):
    """A roast with the probe at the pull temp at minute 15: its alarms, and the session. `later`: more forecasts, by minute."""
    from roastcmd.models import PhaseEvent
    store, cid, clock = cook
    eng = CookEngine(ROAST, plan)
    s = CookSession(store, cid, eng, clock=clock)
    eng.add_event(PhaseEvent(at(0), Phase.LOW_ROAST, 250.0))
    got = []
    s.listeners.append(lambda ev: got.append(ev) if ev["type"] == "notice" else None)
    for m, f in temps or [(10 + m, 117.0 + m) for m in range(5)]:
        s.ingest_reading(Reading(at(m), "tp08s-1", ProbeRole.MEAT, f, "rtl_433"))
    for m in (15, *later):
        clock.t = at(m)
        s.predict(at(m))
    return s, [e for e in got if e["level"] == "alarm"]


def _ask(plan):
    return {"rest_min": plan.rest_min, "preheat_f": plan.sear_oven_f}


def test_the_pull_alarm_asks_and_says_what_yes_starts_and_to_turn_the_oven_on(cook):   # #586
    s, alarms = _pull_alarm_cook(cook, plan_for(None))
    plan = s.eng.plan
    assert len(alarms) == 1 and alarms[0]["text"] == PULL_FIRST
    assert alarms[0]["pull_next"] == {**_ask(plan), "ask": "Pull roast? Rest 30 min. Turn oven to 550 F now.",
                                      "preheat": True, "heat_at": None}   # the oven is due 15 min after the pull
    assert s.eng.events[-1].phase == Phase.LOW_ROAST   # nothing starts before the tap


def test_a_later_oven_is_not_started_and_the_question_says_when_to_heat_it(cook):   # #586
    from dataclasses import replace
    s, alarms = _pull_alarm_cook(cook, replace(plan_for(None), rest_min=60.0))   # the oven is due 45 min after the pull
    heat_at = at(15 + 45)
    assert alarms[0]["pull_next"]["preheat"] is False and alarms[0]["pull_next"]["heat_at"] == heat_at.isoformat()
    assert alarms[0]["pull_next"]["ask"] == f"Pull roast? Rest 60 min. Turn oven to 550 F at {clock(heat_at)}."
    s.pull_from_prompt(at(15))
    assert [e.phase for e in s.eng.events] == [Phase.LOW_ROAST, Phase.REST]   # only the rest: the preheat alert comes in time


def test_a_dinner_far_off_stretches_the_rest_and_the_oven_waits_for_it(cook):   # #586: with #540
    from dataclasses import replace
    s, alarms = _pull_alarm_cook(cook, replace(plan_for(None), dinner_time=at(15 + 120)))
    n = alarms[0]["pull_next"]
    assert n["preheat"] is False and n["heat_at"] == at(15 + 75).isoformat()
    assert n["ask"] == f"Pull roast? Rest until {clock(at(15 + 90))}. Turn oven to 550 F at {clock(at(15 + 75))}."
    s.pull_from_prompt(at(15))
    ro = s.eng.rest_oven(at(15))
    assert ro["heat_at"] == at(15 + 75) and ro["rest_end"] == at(15 + 90) and ro["step"] == "wait"   # the question agrees with #540


def test_the_question_names_the_roast_that_may_still_be_in_the_oven(cook):   # #586: the preheat alert would have said it
    from roastcmd.alerts import Kitchen
    store, cid, clock_ = cook
    s, _ = _pull_alarm_cook(cook, plan_for(None))
    s.kitchen = lambda: Kitchen(roasting=("2.4 lb pork loin",))
    assert s.pull_next(at(15))["ask"] == ("Pull roast? Rest 30 min. Turn oven to 550 F now. "
                                          "If 2.4 lb pork loin is still in this oven, don't turn it up.")


def test_the_pull_prompt_for_a_cook_with_no_sear_names_only_the_rest(cook):   # #586
    from dataclasses import replace
    s, alarms = _pull_alarm_cook(cook, replace(plan_for(None), sear_min=0))
    assert not has_sear(s.eng.plan)
    assert alarms[0]["pull_next"] == {"ask": "Pull roast? Rest 30 min.", "rest_min": 30.0, "preheat_f": None, "preheat": False, "heat_at": None}
    s.pull_from_prompt(at(15))
    assert s.eng.events[-1].phase == Phase.REST and Phase.SEAR_PREHEAT not in [e.phase for e in s.eng.events]


def test_yes_writes_the_pull_and_the_preheat_at_one_time(cook):   # #586
    s, _ = _pull_alarm_cook(cook, plan_for(None))
    s.pull_from_prompt(at(15))
    assert [(e.phase, e.t) for e in s.eng.events[-2:]] == [(Phase.REST, at(15)), (Phase.SEAR_PREHEAT, at(15))]
    pre, sear, _ = s.eng.post_pull_times(at(15), at(15))
    assert pre == at(15) and sear == at(15 + 30)


def test_earlier_backdates_the_pull_but_marks_the_preheat_now(cook):   # #586: nobody turned the oven on 10 min ago
    s, _ = _pull_alarm_cook(cook, plan_for(None))
    s.pull_from_prompt(at(15 - 10))
    assert [(e.phase, e.t) for e in s.eng.events[-2:]] == [(Phase.REST, at(5)), (Phase.SEAR_PREHEAT, at(15))]


def _steps(s, clock_, minutes):
    """The step notices (rest, sear oven) by minute, over these minutes."""
    got = []
    s.listeners.append(lambda ev: got.append((round((clock_.t - T0).total_seconds() / 60), ev["text"])) if ev["type"] == "notice" else None)
    for m in minutes:
        clock_.t = at(m)
        s.check_steps(at(m))
    return got


@pytest.mark.parametrize("tap, heat_at", [(17, 32), (18, 33)])   # from 12:18 the shortest rest, 30 min, ends a minute after 12:47
def test_a_yes_minutes_later_leaves_the_oven_for_the_time_the_question_gave(cook, tap, heat_at):   # #644
    from dataclasses import replace
    from roastcmd.alerts import Kitchen
    clock_ = cook[2]
    s, alarms = _pull_alarm_cook(cook, replace(plan_for(None), dinner_time=at(57)))
    s.kitchen = lambda: Kitchen(roasting=("2.4 lb pork loin",))
    shown = alarms[0]["pull_next"]
    assert shown["preheat"] is False and shown["heat_at"] == at(32).isoformat()
    clock_.t = at(tap)   # by now the oven is due within 15 min of the pull
    assert s.pull_next(at(tap))["preheat"] is True
    s.pull_from_prompt(at(tap), shown["preheat"])
    assert [(e.phase, e.t) for e in s.eng.events[1:]] == [(Phase.REST, at(tap))]
    heat = [(m, text) for m, text in _steps(s, clock_, range(tap + 1, 40)) if "Heat oven to 550 F" in text]
    assert [m for m, _ in heat] == [heat_at] and "If 2.4 lb pork loin is still in this oven, don't turn it up." in heat[0][1]


def test_earlier_marks_the_preheat_now_when_the_question_said_now(cook):   # #644: for the earlier pull it would be later
    from dataclasses import replace
    clock_ = cook[2]
    s, alarms = _pull_alarm_cook(cook, replace(plan_for(None), dinner_time=at(51)))
    shown = alarms[0]["pull_next"]
    assert shown["preheat"] is True and "Turn oven to 550 F now." in shown["ask"]
    clock_.t = at(16)
    assert s.pull_next(at(6))["preheat"] is False
    s.pull_from_prompt(at(6), shown["preheat"])
    assert [(e.phase, e.t) for e in s.eng.events[1:]] == [(Phase.REST, at(6)), (Phase.SEAR_PREHEAT, at(16))]
    assert not [text for _, text in _steps(s, clock_, range(17, 35)) if "Heat oven" in text]
    s.undo()   # still one step
    assert [e.phase for e in s.eng.events] == [Phase.LOW_ROAST]


def test_a_preheat_is_never_marked_for_a_cook_with_no_sear(cook):   # #644: the sear was taken out after the question
    from dataclasses import replace
    s, _ = _pull_alarm_cook(cook, replace(plan_for(None), sear_min=0))
    s.pull_from_prompt(at(15), True)
    assert [e.phase for e in s.eng.events] == [Phase.LOW_ROAST, Phase.REST]


def test_a_second_screens_yes_changes_nothing(cook):   # #586
    s, _ = _pull_alarm_cook(cook, plan_for(None))
    s.pull_from_prompt(at(15))
    events = list(s.eng.events)
    assert "already out" in s.pull_from_prompt(at(15))[0]
    assert s.eng.events == events


def test_one_undo_takes_back_the_whole_yes(cook):   # #586
    s, _ = _pull_alarm_cook(cook, plan_for(None))
    s.pull_from_prompt(at(15))
    msg = s.undo()
    assert [e.phase for e in s.eng.events] == [Phase.LOW_ROAST] and "pull" in msg.lower().replace("rest", "pull") and "preheat" in msg.lower()
    assert s.eng.phase_at(at(16)) == Phase.LOW_ROAST
    s.pull_from_prompt(at(16))   # and it can be answered again
    assert [e.phase for e in s.eng.events] == [Phase.LOW_ROAST, Phase.REST, Phase.SEAR_PREHEAT]


def test_the_rest_advice_stays_beside_the_preheat_until_the_rest_is_over(cook):   # #586
    s, _ = _pull_alarm_cook(cook, plan_for(None))
    s.pull_from_prompt(at(15))
    advice = "Rest roast uncovered in a warm spot. Leave meat probe in until the sear."
    assert advice in s.predict(at(20)).notes
    assert advice not in s.predict(at(15 + 31)).notes


def test_no_question_for_a_reading_in_doubt_or_one_that_has_stopped(cook):   # #586
    stopped = _pull_alarm_cook(cook, plan_for(None), later=(27,))[1]
    assert ["pull_next" in a for a in stopped] == [True, False] and stopped[1]["text"].startswith("Confirm roast still in oven.")


def test_no_question_on_a_probe_that_may_have_moved(tmp_path):   # #586
    store = CookStore(tmp_path / "cooks")
    doubt = _pull_alarm_cook((store, store.create(ROAST, plan_for(None), T0), Clock()), plan_for(None),
                             temps=[(m, 80 + m * 4) for m in range(10)] + [(10, 127)])[1]
    assert doubt and "Probe move suspected" in doubt[0]["text"] and "pull_next" not in doubt[0]


def test_not_yet_is_a_five_minute_snooze_not_a_silence_for_good(cook):   # #586
    store, cid, clock_ = cook
    s, alarms = _pull_alarm_cook(cook, plan_for(None))
    aid = alarms[0]["pull_alarm"]
    assert "5 min" in s.silence_alarm(aid, 5)
    got = []
    s.listeners.append(lambda ev: got.append(ev) if ev["type"] == "notice" and ev["level"] == "alarm" else None)
    for m in range(16, 20):   # the readings go on, as they would
        s.ingest_reading(Reading(at(m), "tp08s-1", ProbeRole.MEAT, 122.0 + m - 16, "rtl_433"))
        clock_.t = at(m)
        s.predict(at(m))
    assert got == []   # quiet for the five minutes
    s.ingest_reading(Reading(at(20), "tp08s-1", ProbeRole.MEAT, 127.0, "rtl_433"))
    clock_.t = at(20.5)
    s.predict(at(20.5))
    assert len(got) == 1 and got[0]["pull_alarm"] == aid and "pull_next" in got[0]   # it asks again, with the same alarm


def test_silence_is_still_for_good(cook):   # #586: only Not yet snoozes
    store, cid, clock_ = cook
    s, alarms = _pull_alarm_cook(cook, plan_for(None))
    s.silence_alarm(alarms[0]["pull_alarm"])
    got = []
    s.listeners.append(lambda ev: got.append(ev) if ev["type"] == "notice" and ev["level"] == "alarm" else None)
    for m in range(16, 40):
        s.ingest_reading(Reading(at(m), "tp08s-1", ProbeRole.MEAT, 122.0 + (m - 16) * 0.5, "rtl_433"))
        clock_.t = at(m)
        s.predict(at(m))
    assert got == []


def _roast_in(cook, probes=None, ble=None):
    from roastcmd.models import PhaseEvent
    store, cid, clock = cook
    eng = CookEngine(ROAST, plan_for(None))
    s = CookSession(store, cid, eng, clock=clock)
    eng.add_event(PhaseEvent(at(0), Phase.LOW_ROAST, 250.0))
    if probes:
        s.expect_probes(probes, {}, at(0), ble=ble)
    got = []
    s.listeners.append(lambda ev: got.append(ev) if ev["type"] == "notice" else None)
    return s, got


def test_a_roast_in_with_no_meat_reading_says_so_once(cook):
    """#584: no probe mapped and nothing heard (no radio, no bridge): the cook is told, once, and a reading ends the spell."""
    s, got = _roast_in(cook)
    s.check_readings(at(0.5))
    assert got == []                                      # still inside the first minute
    s.check_readings(at(2))
    s.check_readings(at(3))
    assert [e["text"] for e in got] == ["Check meat probe, then radio or Bluetooth bridge. No meat reading for 2 min."]
    assert got[0]["level"] == "warn" and s.no_readings_up
    s.ingest_reading(Reading(at(4), "tp08s-1", ProbeRole.MEAT, 50.0, "rtl_433"))
    s.check_readings(at(5))
    assert not s.no_readings_up                           # the reading ended it
    s.check_readings(at(8))                               # quiet again for more than the stale limit: told again
    assert len(got) == 2 and got[1]["text"].endswith("No meat reading for 4 min.")


def test_no_reading_warning_waits_while_the_latest_reading_is_typed(cook):
    """A handheld thermometer: typed readings are not a probe gone quiet, so no warning after each one."""
    s, got = _roast_in(cook)
    s.add_reading("m", 60, at(10))
    s.check_readings(at(14))
    s.check_readings(at(40))
    assert got == [] and not s.no_readings_up
    s.ingest_reading(Reading(at(41), "tp08s-1", ProbeRole.MEAT, 80.0, "rtl_433"))   # a probe reading, then quiet
    s.check_readings(at(50))
    assert len(got) == 1


def test_no_reading_warning_leaves_a_mapped_probe_on_a_running_radio_to_check_probes(cook):
    s, got = _roast_in(cook, {"tp08s-1": "meat", "tp08s-2": "meat"})
    s.check_readings(at(10))
    s.check_probes(at(10))
    assert [e["text"][:14] for e in got] == ["Check probe 1:", "Check probe 2:"]
    s.expect_probes({"tp08s-1": "meat"}, {}, None)        # the radio is not running: this check applies again
    s.check_readings(at(11))
    assert got[-1]["text"].startswith("Check meat probe, then radio")


def test_no_reading_warning_stops_once_the_roast_is_pulled(cook):
    from roastcmd.models import PhaseEvent
    s, got = _roast_in(cook)
    s.eng.add_event(PhaseEvent(at(10), Phase.REST))       # the probe is out of the roast
    s.check_readings(at(30))
    assert got == [] and not s.no_readings_up


def test_no_reading_warning_before_the_roast_goes_in_or_after_the_cook(cook):
    store, cid, clock = cook
    s = CookSession(store, cid, CookEngine(ROAST, plan_for(None)), clock=clock)
    got = []
    s.listeners.append(lambda ev: got.append(ev))
    s.check_readings(at(30))
    assert got == []


def test_a_silent_bluetooth_probe_is_not_told_to_check_its_plug(cook):
    """#581: a TempPro Bluetooth probe has no plug and no batteries to check."""
    s, got = _roast_in(cook, {"tp930-1": "meat"}, ble={"tp930-1"})
    s.check_probes(at(10))
    assert [e["text"] for e in got] == ["Check probe 1: power, distance, and TempPro app closed. No reading for 10 min."]
