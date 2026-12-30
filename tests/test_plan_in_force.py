"""Replay and the debrief use the plan that was in force at each moment (#132). plans.jsonl itself: test_plan_history.py."""
import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from roastcmd import awards
from roastcmd import debrief as db
from roastcmd.engine import CookEngine
from roastcmd.models import CookPlan, Phase, PhaseEvent, ProbeRole, Reading, Roast
from roastcmd.profiles import plan_for
from roastcmd.server.demo import TimelineDriver, demo_timeline, play, replay_timeline
from roastcmd.server.replay_check import StepClock, compare
from roastcmd.session import CookSession
from roastcmd.store import PLANS_FILE, CookStore, PlanChange, plan_at

T0 = datetime(2026, 3, 1, 12, 0, tzinfo=timezone(timedelta(hours=-8)))   # roast in
BEEF, PORK = Roast(9, 9, 19, ribs=4), Roast(3.5, 9, 13, bone_in=False, cut="pork_loin")
DINNER = T0 + timedelta(minutes=240)
# in at 0, pull at 200, sear preheat at 202, sear at 230, done at 240
EVENTS = [(0, Phase.LOW_ROAST), (200, Phase.REST), (202, Phase.SEAR_PREHEAT), (230, Phase.SEAR), (240, Phase.DONE)]


def at(m):
    return T0 + timedelta(minutes=m)


def line(m, field, old, new, by="cook"):
    val = {k: v.isoformat() if isinstance(v, datetime) else v for k, v in (("old", old), ("new", new))}
    return {"t": at(m).isoformat(), "field": field, **val, "by": by}


def change(m, field, old, new, by="cook"):
    return PlanChange(at(m), field, old, new, by)


@pytest.fixture
def store(tmp_path):
    return CookStore(tmp_path / "cooks")


def save(store, lines=(), roast=BEEF, events=EVENTS, readings=(), **plan):
    """A cook whose plan.json holds `plan` and whose plans.jsonl holds `lines`."""
    cid = store.create(roast, replace(plan_for(), **{"dinner_time": DINNER, "pull_temp_f": 120.0, "serve_temp_f": None, **plan}), T0, "t")
    for m, phase in events:
        store.append_event(cid, PhaseEvent(at(m), phase))
    for m, f in readings:
        store.append_reading(cid, Reading(at(m), "tp08s-1", ProbeRole.MEAT, f, "rtl_433"))
    if lines:
        store.append_plan_changes(cid, list(lines))
    return cid


# ------------------------------------------------------------------ the plan at a moment

def test_the_first_value_is_the_old_of_the_first_change():
    plan = CookPlan(rest_min=60, pull_temp_f=125)
    changes = [change(10, "rest_min", 20, 45), change(30, "rest_min", 45, 60)]
    assert [plan_at(plan, changes, at(m)).rest_min for m in (0, 9, 10, 29, 30, 99)] == [20, 20, 45, 45, 60, 60]
    assert plan_at(plan, changes, at(0)).pull_temp_f == 125          # never changed: the saved value
    assert plan_at(plan, [], at(0)) == plan and plan_at(plan, [], at(0)) is not plan
    assert plan.rest_min == 60                                       # the saved plan itself is left alone


def test_a_change_that_was_taken_back_and_two_in_the_same_moment():
    changes = [change(10, "rest_min", 30, 50), change(20, "rest_min", 50, 30),
               change(40, "rest_min", 30, 35), change(40, "rest_min", 35, 40)]
    assert [plan_at(CookPlan(rest_min=40), changes, at(m)).rest_min for m in (5, 15, 25, 39, 40)] == [30, 50, 30, 30, 40]


def test_a_typed_pull_is_not_taken_from_a_serving_temperature_set_later():
    """The app moves the pull it works out by up to 1 F without a line, so plan.json can differ from the typed one."""
    plan = CookPlan(pull_temp_f=122.6, serve_temp_f=130)
    changes = [change(10, "pull_temp_f", 118, 122), change(50, "serve_temp_f", None, 130)]
    assert plan_at(plan, changes, at(30)).pull_temp_f == 122 and plan_at(plan, changes, at(60)).pull_temp_f == 122.6


def test_the_history_is_read_past_damaged_lines(store):
    cid = save(store)
    assert store.plan_changes(cid) == []                             # no file, as in a cook from before it was kept
    good = json.dumps(line(20, "rest_min", 30, 45)).encode()
    late = json.dumps(line(50, "dinner_time", None, DINNER)).encode()
    bad = [b"", b"\xff\xfe", b"[]", b"7", b"null", b"[" * 100_000, good[:-9],
           *(json.dumps({**line(5, "rest_min", 1, 2), **x}).encode() for x in (
               {"t": "soon"}, {"t": 5}, {"t": "2026-03-01T12:05:00"}, {"field": "no_such_field"}, {"field": ["rest_min"]}, {"old": "30"},
               {"old": True}, {"new": None}, {"new": float("nan")}, {"new": 10 ** 400}, {"field": "dinner_time", "old": 5},
               {"field": "cookers", "old": {"no-such-phase": "x"}}, {"field": "cookers", "old": ["x"]}, {"field": "cold_start"},
               {"field": "profile"}))]
    (store.path(cid) / PLANS_FILE).write_bytes(b"\n".join([late, *bad, good, good[:30]]))     # out of order, and torn at the end
    assert store.plan_changes(cid) == [change(20, "rest_min", 30.0, 45.0), change(50, "dinner_time", None, DINNER)]
    assert db.debrief(store, cid)["rest"]["planned_min"] == store.load_plan(cid).rest_min     # and nothing else falls over


def test_every_field_a_session_saves_can_be_read_back(store):
    was = plan_for()
    cid = store.create(BEEF, was, T0, "t")
    s = CookSession(store, cid, store.load_engine(cid), clock=StepClock(T0))
    now = replace(was, dinner_time=DINNER, rest_min=41, convection=True, profile="other", serve_temp_f=None, pull_temp_f=121.5,
                  cookers=((Phase.SEAR, "grill"),))
    s.eng.plan = now
    s._save_plan()
    assert store.plan_changes(cid)
    assert plan_at(store.load_plan(cid), store.plan_changes(cid), T0 - timedelta(minutes=1)) == was


# ------------------------------------------------------------------ debrief

def test_each_part_is_judged_by_the_plan_of_its_moment(store):
    later = DINNER + timedelta(hours=1)
    cid = save(store, [line(-30, "rest_min", 20, 30), line(60, "pull_temp_f", 118, 120), line(210, "pull_temp_f", 120, 110),
                       line(220, "rest_min", 30, 45), line(235, "rest_min", 45, 90), line(300, "dinner_time", DINNER, later)],
               readings=[(100, 111), (150, 119), (195, 121)], pull_temp_f=110.0, rest_min=90.0, dinner_time=later)
    d = db.debrief(store, cid)
    assert d["pull"]["temp_target_f"] == 120 and d["pull"]["reached"] == at(195)       # not 110, set after the pull
    in_force = replace(store.load_plan(cid), dinner_time=DINNER, rest_min=30.0)
    assert d["pull"]["target"] == db.planner.target_pull_time(in_force)
    assert (d["dinner"]["target"], d["dinner"]["late_min"]) == (DINNER, 0.0)           # moved after it was served
    assert d["rest"]["planned_min"] == 45                                              # in force when the sear began
    assert (d["plan"]["pull_temp_f"], d["plan"]["rest_min"], d["setup"]["rest_min"]) == (110, 90, 90)   # the saved plan


def test_a_change_during_the_roast_counts_at_the_pull(store):
    cid = save(store, [line(60, "pull_temp_f", 118, 120)], readings=[(100, 119), (195, 121)])
    assert db.debrief(store, cid)["pull"]["reached"] == at(195)


def test_a_moment_that_was_not_logged_uses_the_saved_plan(store):
    cid = save(store, [line(60, "rest_min", 20, 45), line(70, "dinner_time", None, DINNER), line(80, "pull_temp_f", 118, 120)],
               events=EVENTS[:1], rest_min=45.0)
    d = db.debrief(store, cid)
    assert (d["pull"]["temp_target_f"], d["dinner"]["target"], d["rest"]["planned_min"]) == (120, DINNER, 45)


@pytest.mark.parametrize("at_pull,saved", [(145.0, 138.0), (138.0, 145.0)])
def test_a_cut_with_a_safe_temperature_is_held_to_the_higher_pull(store, at_pull, saved):
    """Pulled at 140 F. Whichever way the pull temperature was changed afterward, it never reads as reached."""
    cid = save(store, [line(210, "pull_temp_f", at_pull, saved)], roast=PORK, readings=[(150, 130), (199, 140), (225, 141)], pull_temp_f=saved)
    d = db.debrief(store, cid)
    assert d["pull"]["temp_target_f"] == 145 and d["pull"]["reached"] is None and "145 F" in d["pull"]["reached_why"]
    assert d["temps"]["reached_safe"] is False                                         # the safety result has no plan in it
    (store.path(cid) / PLANS_FILE).unlink()
    assert db.debrief(store, cid)["temps"] == d["temps"]


def test_the_log_lists_what_the_cook_changed(store):
    cid = save(store, [line(5, "pull_temp_f", 118, 119, "app"), line(60, "serve_temp_f", 130, None), line(60, "pull_temp_f", 119, 120),
                       line(61, "cookers", None, {"sear": "grill"}), line(200, "dinner_time", None, DINNER)])
    log = db.debrief(store, cid)["log"]
    assert [x for x in log if x["kind"] == "plan"] == [
        {"t": at(60), "kind": "plan", "field": "serve_temp_f", "old": 130, "new": None},
        {"t": at(60), "kind": "plan", "field": "pull_temp_f", "old": 119, "new": 120},
        {"t": at(200), "kind": "plan", "field": "dinner_time", "old": None, "new": DINNER}]
    assert [x["kind"] for x in log if x["t"] == at(200)] == ["phase", "plan"] and log == sorted(log, key=lambda x: x["t"])


def test_a_cook_without_a_history_reads_as_before(store):
    d = db.debrief(store, save(store, readings=[(100, 119), (195, 121)]))
    assert d["pull"]["temp_target_f"] == d["plan"]["pull_temp_f"] == 120 and d["dinner"]["target"] == DINNER
    assert d["rest"]["planned_min"] == d["plan"]["rest_min"] and not any(x["kind"] == "plan" for x in d["log"])


def test_the_exact_worked_out_pull_saved_just_after_the_pull_is_the_one_in_force(store):
    """The app logs a move of 1 F or more, dated when it saves the exact value: seconds after the pull."""
    app = [line(10, "pull_temp_f", 118, 115, "app"), line(200.1, "pull_temp_f", 115, 116.2, "app")]
    temps = [(100, 111), (190, 115.5), (195, 116.5)]
    for later, saved in (([], {"pull_temp_f": 116.2, "serve_temp_f": 125.0}),
                         ([line(210, "pull_temp_f", 116.2, 120), line(210, "serve_temp_f", 125, None)], {"pull_temp_f": 120.0}),
                         ([line(210, "serve_temp_f", 125, 130), line(211, "pull_temp_f", 116.2, 121, "app")],
                          {"pull_temp_f": 121.0, "serve_temp_f": 130.0})):
        d = db.debrief(store, save(store, app + later, readings=temps, **saved))
        assert (d["pull"]["temp_target_f"], d["pull"]["reached"]) == (116.2, at(195)), later


def test_a_serving_temperature_set_after_the_pull_does_not_change_the_pull_it_was_judged_by(store):
    cid = save(store, [line(210, "serve_temp_f", None, 125), line(210.1, "pull_temp_f", 120, 114, "app")], pull_temp_f=114.0, serve_temp_f=125.0)
    assert db.debrief(store, cid)["pull"]["temp_target_f"] == 120


@pytest.mark.parametrize("lines, saved, full", [
    ([], {}, True),
    ([line(210, "pull_temp_f", 90, 120)], {}, False),                                       # 90 F at the pull: not offered
    ([line(210, "pull_temp_f", 120, 90)], {"pull_temp_f": 90.0}, True),
    ([line(210, "pull_temp_f", 90, 95), line(210, "serve_temp_f", None, 125)], {"pull_temp_f": 95.0, "serve_temp_f": 125.0}, False),
    ([line(210, "serve_temp_f", 125, None), line(210, "pull_temp_f", 114, 90)], {"pull_temp_f": 90.0}, True)])
def test_full_method_goes_by_the_plan_at_the_pull(store, lines, saved, full):
    events = [(0, Phase.LOW_ROAST), (200, Phase.REST), (290, Phase.SEAR), (300, Phase.DONE)]
    hot = lines[0]["old"] if lines and lines[0]["field"] == "pull_temp_f" else 114 if lines else 120
    cid = save(store, lines, events=events, readings=[(m, 60 + (hot + 0.5 - 60) * m / 195) for m in range(0, 196, 5)], **saved)
    f = awards._facts(store, cid, allow_sim=False)
    assert f["counted"] and f["pull_after_reached_min"] == 5 and f["full_method"] is full
    assert f["custom_pull"] is not full   # the Record says "typed in" by the same plan


def test_awards_are_worked_out_again_when_the_history_changes(store):
    cid = save(store)
    before = awards._stamp(store.path(cid))
    store.append_plan_changes(cid, [line(300, "rest_min", 20, 30)])
    assert awards._stamp(store.path(cid)) != before


# ------------------------------------------------------------------ replay

def fields(items):
    return [(t, it) for t, it in items if isinstance(it, dict)]


def test_a_replay_starts_with_the_first_plan_and_changes_it_when_the_cook_did(store):
    early = DINNER - timedelta(hours=1)
    cid = save(store, [line(-60, "rest_min", 20, 25), line(30, "dinner_time", early, DINNER), line(90, "rest_min", 25, 40),
                       line(90, "rest_min", 40, 45), line(200, "pull_temp_f", 118, 120), line(5000, "rest_min", 45, 50)],
               readings=[(90, 60)], rest_min=50.0)
    _, plan, items = replay_timeline(store, cid)
    assert (plan.dinner_time, plan.rest_min, plan.pull_temp_f) == (early, 25, 118)
    assert fields(items) == [(at(30), {"dinner_time": DINNER}), (at(90), {"rest_min": 45}), (at(200), {"pull_temp_f": 120})]
    assert [t for t, _ in items] == sorted(t for t, _ in items) and items[-1][0] == at(240)   # not the one days later


def test_a_replay_without_a_history_is_what_it_was(store):
    cid = save(store, readings=[(90, 60)])
    _, plan, items = replay_timeline(store, cid)
    assert plan == store.load_plan(cid) and len(items) == len(EVENTS) + 1 and not fields(items)
    empty = save(store, [line(5, "rest_min", 20, 30)], events=())
    assert replay_timeline(store, empty)[1:] == (store.load_plan(empty), [])


def test_a_replay_works_out_the_pull_until_one_was_typed(store):
    """The typed pull had no line, because it was the one the app had worked out."""
    cid = save(store, [line(10, "pull_temp_f", 118, 121, "app"), line(60, "serve_temp_f", 130, None)], pull_temp_f=121.4)
    _, plan, items = replay_timeline(store, cid)
    assert plan.serve_temp_f == 130 and fields(items) == [(at(60), {"serve_temp_f": None, "pull_temp_f": 121.4})]
    s = CookSession(store, save(store), CookEngine(BEEF, plan), clock=StepClock(at(0)))
    play(s, at(40), {"pull_temp_f": 150.0})
    assert s.eng.plan.pull_temp_f == plan.pull_temp_f != 150 and s.eng.pull_typed_at is None      # still the engine's own
    play(s, *fields(items)[0])
    assert (s.eng.plan.pull_temp_f, s.eng.plan.serve_temp_f, s.eng.pull_typed_at) == (121.4, None, at(60))


def test_the_replay_driver_shows_the_old_plan_until_the_change(store, tmp_path):
    cid = save(store, [line(100, "rest_min", 20, 45)], rest_min=45.0)
    roast, plan, items = replay_timeline(store, cid)
    seen = []

    class Hub:
        def add_session(self, s):
            pass

    d = TimelineDriver(Hub(), CookStore(tmp_path / "replay"), lambda: (roast, plan, items, at(-1)), 1.0, "replay")
    d.session.clock = StepClock(at(-1))
    steps = iter([at(50), at(99), at(100), at(150)])

    class Stop:
        def wait(self, _):
            seen.append(d.session.eng.plan.rest_min)
            d.session.clock.t = next(steps, None)
            return d.session.clock.t is None
    d._stop = Stop()
    d._run()
    assert seen == [20, 20, 20, 45, 45]


def test_the_replay_check_plays_the_changes_on_both_paths(tmp_path, store):
    roast, plan, items = demo_timeline(5, T0)
    first, dinner = items[0][0], plan.dinner_time
    items = [x for x in items if x[0] <= first + timedelta(minutes=100)]
    t = first + timedelta(minutes=50)
    items = sorted([*items, (t, {"dinner_time": dinner + timedelta(hours=2), "rest_min": 55.0})], key=lambda x: x[0])
    results, diffs = compare(roast, plan, items, 20.0, tmp_path / "check")
    alone, beside = results["replay"]
    assert diffs == [] and (plan.dinner_time, plan.rest_min) == (dinner, plan_for().rest_min)      # the caller's plan is not touched
    # the change reaches the forecast: without it the later predictions are different
    still = compare(roast, plan, [x for x in items if not isinstance(x[1], dict)], 20.0, tmp_path / "still")[0]["replay"][0]
    same = [a == b for a, b in zip(alone.predictions, still.predictions)]
    assert same[:2] == [True, True] and not same[-1]
