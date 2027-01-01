"""Post-cook debrief: the numbers from a saved cook, checked by hand, and the past-cooks endpoints."""
import json
import re
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from statistics import median

import pytest
from fastapi.testclient import TestClient

from roastcmd import debrief as db
from roastcmd.models import Phase, PhaseEvent, ProbeRole, Reading, Roast
from roastcmd.oven import door_recovery
from roastcmd.profiles import plan_for
from roastcmd.server.app import Hub, create_app, jsonable
from roastcmd.session import CookSession, RealClock
from roastcmd.store import CookStore

TZ = timezone(timedelta(hours=-8))
T0 = datetime(2026, 3, 1, 12, 0, tzinfo=TZ)   # roast in
KEY = "k3y"
H = {"X-Roast-Key": KEY}


def at(m):
    return T0 + timedelta(minutes=m)


def ev(m, phase, sp=None, note=""):
    return PhaseEvent(at(m), phase, sp, note)


def meat(m, f, pid="tp08s-1", source="rtl_433"):
    return Reading(at(m), pid, ProbeRole.MEAT, f, source)


def oven(m, f, source="rtl_433"):
    return Reading(at(m), "tp07s-1", ProbeRole.AMBIENT, f, source)


def forecast(m, pull_m, half=10, phase="low_roast", peak=None):
    """A predictions.jsonl record made at minute m that says the pull is at minute pull_m, +/- half."""
    return {"computed_at": at(m).isoformat(), "pull_time": at(pull_m).isoformat(),
            "pull_time_lo": at(pull_m - half).isoformat(), "pull_time_hi": at(pull_m + half).isoformat(),
            "fitted_params": {"phase": phase, "peak_temp_f": peak}}


# in at 0, pull at 200, sear preheat at 202, sear at 230, done at 240
EVENTS = [ev(0, Phase.LOW_ROAST, 250), ev(200, Phase.REST), ev(202, Phase.SEAR_PREHEAT, 550),
          ev(230, Phase.SEAR), ev(240, Phase.DONE)]
FORECASTS = [forecast(-5, 190, phase="setup"), forecast(0, 180), forecast(50, 230), forecast(95, 212, 15),
             forecast(105, 205), forecast(150, 198), forecast(199, 200, 0, peak=125.0),
             forecast(200, 200, 0, phase="rest"), forecast(210, 200, 0, phase="sear_preheat")]


def save(store, events=EVENTS, readings=(), predictions=FORECASTS, plan=None, roast=None, label="t", when=T0):
    cid = store.create(roast or Roast(9, 9, 19, ribs=4), plan or plan_for(), when, label)
    for e in events:
        store.append_event(cid, e)
    for r in readings:
        store.append_reading(cid, r)
    for p in predictions:
        store._append(cid, "predictions.jsonl", p)
    return cid


@pytest.fixture
def store(tmp_path):
    return CookStore(tmp_path / "cooks")


# ------------------------------------------------------------------ forecast against actual

def test_headline_is_the_last_forecast_at_or_before_halfway(store):
    a = db.debrief(store, save(store))["accuracy"]
    assert a["halfway"] == at(100)
    assert a["forecast"]["computed_at"] == at(95)         # not the one at 105
    assert a["error_min"] == 12.0                         # said 212, pulled at 200: too late
    assert a["in_window"] is True and a["why"] is None    # 197 to 227


def test_forecast_made_exactly_halfway_counts(store):
    a = db.debrief(store, save(store, predictions=[forecast(10, 150), forecast(100, 188)]))["accuracy"]
    assert a["error_min"] == -12.0 and a["in_window"] is False  # 178 to 198


def test_only_forecasts_between_in_and_pull_count(store):
    f = db.debrief(store, save(store))["forecast"]
    assert [p["computed_at"] for p in f["points"]] == [at(m) for m in (0, 50, 95, 105, 150, 199)]
    assert [(c["fraction"], c["computed_at"], c["error_min"]) for c in f["checkpoints"]] == [
        (0.0, at(0), -20.0), (0.25, at(50), 30.0), (0.5, at(95), 12.0), (0.75, at(150), -2.0), (1.0, at(199), 0.0)]


def test_backdated_pull_drops_the_forecasts_made_after_it(store):
    # pulled at 200, but the button was pressed at 212 and backdated: the app was still forecasting
    late = [forecast(m, m + 5) for m in (200, 205, 211)]
    f = db.debrief(store, save(store, predictions=FORECASTS[:7] + late))["forecast"]
    assert f["points"][-1]["computed_at"] == at(199)


def test_forecasts_made_while_a_wrong_button_was_in_effect_do_not_count(store):
    # pull pressed at 90 by mistake and undone at 97: those "forecasts" are just the logged time
    wrong = [forecast(m, 90, 0, phase="rest") for m in (90, 96)]
    # and an `in` pressed an hour early and undone: forecasts of a cook that had not started
    early = [forecast(-60, 130), forecast(-59, 131)]
    a = db.debrief(store, save(store, predictions=early + FORECASTS[:3] + wrong + FORECASTS[4:]))
    assert a["accuracy"]["forecast"]["computed_at"] == at(50) and a["accuracy"]["error_min"] == 30.0
    assert a["forecast"]["points"][0]["computed_at"] == at(0)


def test_session_undo_is_what_the_debrief_sees(store):
    cid = save(store, events=EVENTS[:1], predictions=FORECASTS[:3])
    s = CookSession(store, cid, store.load_engine(cid))
    s.add_event(Phase.REST, at(60))
    s.undo()
    s.add_event(Phase.REST, at(200))
    assert db.debrief(store, cid)["pull"]["t"] == at(200)


def test_chart_has_at_most_one_point_per_five_minutes_and_keeps_the_checkpoints(store):
    many = [forecast(m / 2, 200) for m in range(0, 400)]
    f = db.debrief(store, save(store, predictions=many))["forecast"]
    times = [p["computed_at"] for p in f["points"]]
    assert len(times) <= 200 / 5 + 5 and times == sorted(times)
    assert {c["computed_at"] for c in f["checkpoints"]} <= set(times)


def test_damaged_forecast_records_are_skipped(store):
    naive = {**forecast(90, 200), "computed_at": "2026-03-01T13:30:00"}
    bad = [7, {}, {"fitted_params": 3}, {**forecast(80, 1), "pull_time": None}, {**forecast(81, 1), "pull_time": "x"}, naive]
    cid = save(store, predictions=bad + FORECASTS)
    with open(store.path(cid) / "predictions.jsonl", "a", encoding="utf-8") as f:
        f.write('{"computed_at": "2026-')   # torn last line
    assert db.debrief(store, cid)["accuracy"]["error_min"] == 12.0
    (store.path(cid) / "predictions.jsonl").write_bytes(b"\xff\xfe\x00")
    d = db.debrief(store, cid)
    assert d["accuracy"]["error_min"] is None and d["problems"] and d["pull"]["t"] == at(200)


# ------------------------------------------------------------------ on time, phases

def test_pull_dinner_and_phases(store):
    plan = plan_for(dinner_time=at(270), buffer_min=20)  # rest 30, sear 10, buffer 20: planned pull at 210
    d = db.debrief(store, save(store, plan=plan))
    assert d["pull"]["target"] == at(210) and d["pull"]["late_min"] == -10.0
    assert d["dinner"]["t"] == at(240) and d["dinner"]["late_min"] == -30.0
    assert [(p["phase"], p["minutes"]) for p in d["phases"]] == [
        ("low_roast", 200.0), ("rest", 2.0), ("sear_preheat", 28.0), ("sear", 10.0)]
    assert d["rest"] == {"minutes": 30.0, "planned_min": 30.0}
    assert d["finished"] is True


def test_door_and_setpoint_events_are_not_phase_changes(store):
    extra = [ev(60, Phase.LOW_ROAST, 225, "setpoint"), ev(70, Phase.LOW_ROAST, note="door"),
             ev(205, Phase.SEAR_PREHEAT, note="door")]
    d = db.debrief(store, save(store, events=EVENTS + extra))
    assert [p["minutes"] for p in d["phases"]] == [200.0, 2.0, 28.0, 10.0]
    assert d["door_openings"] == 2 and d["start"] == at(0)


def test_probe_reaching_pull_temperature(store):
    # both probes must be there; the cooler one gets to 118 at 186
    rs = [meat(179, 109), meat(180, 119, "tp08s-2"), meat(181, 110), meat(183, 121, "tp08s-2"), meat(184, 117), meat(186, 118)]
    p = db.debrief(store, save(store, readings=rs))["pull"]
    assert p["reached"] == at(186) and p["reached_why"] is None
    # one typed-in reading from early on does not hold it back
    p = db.debrief(store, save(store, readings=[meat(20, 50, "manual-meat-1", "manual"), *rs]))["pull"]
    assert p["reached"] == at(186)
    # a cooler probe silent for more than 3 min is not waited for, as in the engine
    p = db.debrief(store, save(store, readings=[meat(180, 110), meat(183, 119, "tp08s-2"), meat(184, 120, "tp08s-2")]))["pull"]
    assert p["reached"] == at(184)
    p = db.debrief(store, save(store, readings=[meat(199, 112), meat(205, 119)]))["pull"]
    assert p["reached"] is None and "118" in p["reached_why"]


# ------------------------------------------------------------------ temperatures

def test_carryover_is_the_observed_rise_and_leaves_out_the_sear(store):
    rs = [meat(199, 118.5), meat(210, 123), meat(220, 125.5), meat(229, 124), meat(232, 140), meat(241, 70)]
    t = db.debrief(store, save(store, readings=rs))["temps"]
    (p,) = t["probes"]
    assert (p["at_pull_f"], p["peak_f"], p["peak_t"], p["carryover_f"]) == (118.5, 125.5, at(220), 7.0)
    assert p["still_rising"] is False
    assert t["forecast_peak_f"] == 125.0   # from the last forecast before the pull, kept apart


def test_peak_cut_short_by_the_sear_says_so(store):
    (p,) = db.debrief(store, save(store, readings=[meat(199, 118), meat(215, 121), meat(229, 124)]))["temps"]["probes"]
    assert p["peak_f"] == 124 and p["still_rising"] is True


def test_probe_without_readings_around_the_pull_or_in_the_rest(store):
    # typed in: radio readings this far apart and this different would be dropped as spikes (spikes.py)
    rs = [meat(150, 100, "manual-meat-1", "manual"), meat(210, 122, "manual-meat-1", "manual"),
          meat(199, 119, "manual-meat-2", "manual"), meat(235, 180, "manual-meat-2", "manual")]
    a, b = db.debrief(store, save(store, readings=rs))["temps"]["probes"]
    assert a["at_pull_f"] is None and a["carryover_f"] is None and a["peak_f"] == 122 and a["why"]
    assert b["at_pull_f"] == 119 and b["peak_f"] is None and b["carryover_f"] is None and b["why"]


def chicken(store, peak, **kw):
    events = [ev(0, Phase.LOW_ROAST, 425), ev(70, Phase.REST), ev(85, Phase.DONE)]
    return db.debrief(store, save(store, events=events, plan=plan_for("roast-chicken"),
                                  roast=Roast(4.5, 8, 17, bone_in=False, cut="chicken"),
                                  readings=[meat(69, 160), meat(80, peak), meat(90, 190)],
                                  predictions=[forecast(30, 75)], **kw))


def test_cook_without_a_sear(store):
    d = chicken(store, 166)
    assert [p["phase"] for p in d["phases"]] == ["low_roast", "rest"] and d["rest"]["minutes"] == 15.0
    assert d["accuracy"]["error_min"] == 5.0
    assert d["temps"]["probes"][0]["peak_f"] == 166     # the one after done does not count
    assert d["temps"]["forecast_peak_f"] is None
    assert d["temps"]["reached_safe"] is True and d["temps"]["safe_temp_f"] == 165
    assert d["oven"]["sear_setpoint_f"] is None
    assert chicken(store, 164)["temps"]["reached_safe"] is False


def typed(m, f):
    return meat(m, f, "manual-meat-1", "manual")


def oven_typed(m, f):
    return Reading(at(m), "manual-ambient", ProbeRole.AMBIENT, f, "manual")


def radio(m0, m1, f, pid="tp08s-1"):
    """A reading a minute from m0 to m1, rising 0.5 F a minute from f."""
    return [meat(m, f + (m - m0) / 2, pid) for m in range(m0, m1 + 1)]


def chicken_temps(store, readings):
    """In at 0, pulled at 70, done at 85. Safe is 165 F."""
    events = [ev(0, Phase.LOW_ROAST, 425), ev(70, Phase.REST), ev(85, Phase.DONE)]
    rs = sorted(readings, key=lambda r: r.t)
    return db.debrief(store, save(store, events=events, plan=plan_for("roast-chicken"), readings=rs,
                                  roast=Roast(4.5, 8, 17, bone_in=False, cut="chicken")))["temps"]


def test_hand_check_before_the_pull_need_not_be_repeated_in_the_rest(store):
    # the radio probe reads 160 at the pull and 167 in the rest (#224)
    t = chicken_temps(store, [*radio(60, 84, 155), typed(68, 161)])
    assert t["reached_safe"] is True and t["safe_why"] is None
    hand = next(p for p in t["probes"] if p["manual"])
    assert (hand["at_pull_f"], hand["peak_f"], hand["why"]) == (161, None, "No readings in the rest.")
    assert t["safe_skipped_f"] == [161]


@pytest.mark.parametrize("f,safe", [(140, False), (156.9, False), (157, True)])
def test_hand_check_that_read_lower_than_the_probe_still_counts(store, f, safe):
    # the probe reads 159 at that time: a lower check may have found a colder spot, such as the thigh
    t = chicken_temps(store, [*radio(60, 84, 155), typed(68, f)])
    assert (t["reached_safe"], t["safe_skipped_f"]) == (safe, [f] if safe else [])


@pytest.mark.parametrize("m,safe", [(69, True), (70, False)])
def test_hand_check_at_the_pull_itself_counts_as_on_the_live_page(store, m, safe):
    assert chicken_temps(store, [*radio(60, 84, 155), typed(m, 161)])["reached_safe"] is safe


@pytest.mark.parametrize("first,safe", [(140, False), (157, True)])
def test_a_low_hand_check_is_not_undone_by_a_later_one_in_line(store, first, safe):
    # the probe reads 157 at 64 and 159 at 68
    t = chicken_temps(store, [*radio(60, 84, 155), typed(64, first), typed(68, 158)])
    assert (t["reached_safe"], t["safe_skipped_f"]) == (safe, [158] if safe else [])


@pytest.mark.parametrize("f,safe", [(153, False), (163, True)])
def test_hand_check_while_the_probe_was_silent_is_compared_with_its_next_reading_too(store, f, safe):
    # 155 at 52, then nothing until 164.5 at 71: it was warmer than 155 at the check
    assert chicken_temps(store, [meat(52, 155), *radio(71, 84, 164.5), typed(61, f)])["reached_safe"] is safe


def test_hand_check_in_line_with_one_of_two_probes_is_enough(store):
    # 159 and 169 at the check, and both reach 165 in the rest
    t = chicken_temps(store, [*radio(60, 84, 155), *radio(60, 84, 165, "tp08s-2"), typed(68, 161)])
    assert (t["reached_safe"], t["safe_skipped_f"]) == (True, [161])


@pytest.mark.parametrize("f,safe", [(145, False), (156, True)])
def test_hand_check_while_the_probe_was_partly_out_is_compared_with_what_it_read_before(store, f, safe):
    # 154.5 at 61, 137 for three minutes, then back: a check during the dip that is only in line with the dip counts
    dip = [meat(m, 137) for m in (62, 63, 64)]
    t = chicken_temps(store, [*radio(40, 61, 144), *dip, *radio(65, 84, 156.5), typed(63, f)])
    assert (t["reached_safe"], t["safe_skipped_f"]) == (safe, [f] if safe else [])


@pytest.mark.parametrize("m,safe", [(37, True), (38, False)])
def test_what_the_probe_read_over_half_an_hour_before_the_check_does_not_matter(store, m, safe):
    assert chicken_temps(store, [meat(m, 168), *radio(50, 84, 150), typed(68, 161)])["reached_safe"] is safe


def test_probe_that_jumped_after_a_hand_check_does_not_confirm_its_spot(store):
    # 155 at the check, 170 a minute later; another thermometer agrees with where the probe is now
    t = chicken_temps(store, [*radio(60, 68, 151), *radio(69, 84, 170), typed(68, 156), meat(71, 171, "manual-meat-2", "manual")])
    assert (t["reached_safe"], t["safe_skipped_f"]) == (False, [])


def test_reading_from_partway_through_a_slip_does_not_confirm(store):
    # 160 at 74, then 165 and 172 as it slips out: the jump only shows at 172
    slip = [*radio(60, 74, 153), meat(75, 165), *radio(76, 84, 172)]
    t = chicken_temps(store, [*slip, typed(68, 156)])
    # the probe is found to have moved, so 165 F does not count and nothing says the meat is safe (#239)
    assert (t["reached_safe"], t["safe_skipped_f"]) == (None, [])
    assert "may have moved" in t["safe_why"]


def test_probe_that_jumped_only_after_it_reached_safe_still_confirms(store):
    t = chicken_temps(store, [*radio(60, 80, 157), *radio(81, 84, 190), typed(68, 160)])   # 167 at 80
    assert (t["reached_safe"], t["safe_skipped_f"]) == (True, [160])


@pytest.mark.parametrize("m,safe", [(59, True), (60, False)])
def test_only_hand_checks_in_the_ten_minutes_before_the_pull_matter(store, m, safe):
    assert chicken_temps(store, [*radio(50, 84, 150), typed(m, 140), typed(68, 161)])["reached_safe"] is safe


def test_nothing_is_said_about_a_check_that_was_safe_repeated_or_absent(store):
    assert chicken_temps(store, [*radio(60, 84, 155), typed(68, 166)])["safe_skipped_f"] == []
    assert chicken_temps(store, radio(60, 84, 155))["safe_skipped_f"] == []
    # repeated in the rest: nothing was left out
    t = chicken_temps(store, [*radio(60, 84, 155), typed(68, 161), typed(80, 166)])
    assert (t["reached_safe"], t["safe_skipped_f"]) == (True, [])


@pytest.mark.parametrize("readings", [
    pytest.param([*radio(60, 84, 155), typed(68, 161), typed(80, 162)], id="low hand check in the rest"),
    pytest.param([*radio(60, 84, 155), *radio(60, 69, 154, "tp08s-2"), typed(68, 161)], id="radio probe dropped out"),
    pytest.param([*radio(60, 84, 150), typed(68, 161)], id="other probe stays below in the rest"),
    pytest.param([*radio(60, 69, 162), typed(68, 161)], id="safe only at the pull, nothing in the rest"),
    pytest.param([typed(68, 161)], id="only the hand check"),
    pytest.param([*radio(60, 70, 161), *radio(71, 84, 150), typed(68, 164)], id="other probe safe at the pull, below it in the rest"),
    pytest.param([*radio(80, 84, 166), typed(68, 164)], id="no probe reading near the check"),
])
def test_hand_check_before_the_pull_does_not_hide_an_unsafe_cook(store, readings):
    assert chicken_temps(store, readings)["reached_safe"] is False


def test_probe_that_may_have_moved_still_needs_a_hand_check_that_agrees(store):
    good = radio(60, 84, 155)
    slipped = [*radio(60, 64, 140, "tp08s-2"), *radio(65, 84, 170, "tp08s-2")]
    # the only hand check is from before the slip: nothing has checked the probe since
    t = chicken_temps(store, [*good, *slipped, typed(62, 141)])
    assert t["reached_safe"] is None and "tp08s-2 jumped" in t["safe_why"] and re.search(r" F at \d{1,2}:\d\d [AP]M and may", t["safe_why"])
    # one after the slip, still before the pull, disagreed with it: go by the check
    assert chicken_temps(store, [*good, *slipped, typed(68, 145)])["reached_safe"] is False


# ------------------------------------------------------------------ oven

def test_oven_against_the_set_point(store):
    rs = [oven(m, 235) for m in range(0, 15)] + [oven(m, 260) for m in range(15, 100)]     # set to 250
    rs += [oven(m, 250) for m in range(100, 115)] + [oven(m, 233) for m in range(115, 200)]  # set to 225
    rs += [oven(m, 480 + m - 210) for m in range(210, 240)] + [oven(250, 600)]
    events = EVENTS + [ev(100, Phase.LOW_ROAST, 225, "setpoint")]
    o = db.debrief(store, save(store, events=events, readings=rs, plan=plan_for(cold_start=False)))["oven"]
    assert [(p["setpoint_f"], p["start"], p["end"], p["read_f"]) for p in o["periods"]] == [
        (250, at(0), at(100), 260), (225, at(100), at(200), 233)]
    assert o["offset_f"] == 9.0    # 85 readings 10 over, 85 readings 8 over
    assert o["cold_start"] is False and o["heatup_min"] is None and o["heatup_why"] is None
    assert o["sear_setpoint_f"] == 550 and o["sear_highest_f"] == 509


def door_dips(doors, dip, over, end=200):
    """An oven holding 250 F that falls by `dip` at each opening and climbs back in a straight line over `over` min."""
    rs = []
    for m in range(end):
        since = min((m - d for d in doors if d <= m), default=over)
        rs.append(oven(m, 250 - dip * max(0.0, 1 - since / over)))
    return rs


def oven_with(store, doors, readings, events=EVENTS, plan=None):
    marks = [ev(m, Phase.LOW_ROAST, note="door") for m in doors]
    return db.debrief(store, save(store, events=events + marks, readings=readings,
                                  plan=plan or plan_for(cold_start=False)))["oven"]


def test_door_openings_do_not_make_the_oven_look_cooler(store):
    doors = range(20, 200, 6)     # with the recoveries left in, the middle reading is well below 250
    o = oven_with(store, doors, door_dips(doors, 54, 4.5))
    assert [(p["read_f"], p["why"]) for p in o["periods"]] == [(250.0, None)]
    assert o["offset_f"] == 0.0


def test_without_door_events_every_settled_reading_counts(store):
    # the same dips with no door logged: nothing says why the oven was low
    readings = door_dips(range(20, 200, 6), 54, 4.5)
    o = oven_with(store, [], readings)
    middle = median(r.temp_f for r in readings if r.t >= at(15))
    assert middle < 240
    assert o["periods"][0]["read_f"] == round(middle, 1) and o["offset_f"] == round(middle - 250, 1)


def test_only_the_recovery_after_the_door_is_left_out(store):
    # 4.5 min at 250 F: the readings at 100 (the opening) to 104 are left out, 99 and 105 are not
    rs = [oven(99, 251)] + [oven(m, 230) for m in range(100, 105)] + [oven(105, 253)]
    o = oven_with(store, [100], rs)
    assert o["periods"][0]["read_f"] == 252.0 and o["offset_f"] == 2.0


def test_longest_hold_is_measured_from_the_ovens_own_reading_and_a_door_ends_it(store):
    # a oven that reads 20 F over its dial still holds it; the door at 120 ends the stretch, and its recovery is left out
    rs = [oven(m, 270) for m in range(0, 120)] + [oven(m, 235) for m in range(120, 125)] + [oven(m, 270) for m in range(125, 140)]
    o = oven_with(store, [120], rs)["longest_hold"]
    assert (o["start"], o["end"], o["minutes"], o["setpoint_f"], o["within_f"]) == (at(0), at(119), 119.0, 250, 10.0)


def test_longest_hold_stops_at_a_swing_a_silence_and_a_new_set_point(store):
    rs = [oven(m, 250) for m in range(15, 40)] + [oven(m, 275) for m in range(40, 45)]     # out of line for 5 min
    rs += [oven(m, 250) for m in range(45, 60) if m != 52] + [oven(m, 225) for m in range(100, 140)]
    o = db.debrief(store, save(store, events=EVENTS + [ev(100, Phase.LOW_ROAST, 225, "setpoint")], readings=rs,
                               plan=plan_for(cold_start=False)))["oven"]
    assert o["longest_hold"]["minutes"] == 39.0 and o["longest_hold"]["setpoint_f"] == 225   # 100 to 139 beats 15 to 39
    assert o["hold_why"] is None


def test_longest_hold_says_why_when_there_is_none(store):
    o = db.debrief(store, save(store, readings=[meat(m, 60) for m in range(0, 50)]))["oven"]
    assert o["longest_hold"] is None and o["hold_why"] == "No oven probe readings."


def test_readings_received_are_the_radio_ones(store):
    rs = [meat(m, 60) for m in range(0, 30)] + [oven(m, 250) for m in range(0, 30)] + [meat(10, 70, "manual-meat-1", "manual")]
    d = db.debrief(store, save(store, readings=rs))
    assert d["readings_received"] == 60 and d["manual_readings"] == 1


@pytest.mark.parametrize("sp, minutes", [(70, 0), (250, 4.5), (500, 10.75)])
def test_a_hotter_oven_takes_longer_to_recover_from_the_door(sp, minutes):
    assert door_recovery(sp) / timedelta(minutes=1) == pytest.approx(minutes)


def test_door_openings_with_no_settled_reading_between_them(store):
    doors = range(15, 200, 4)
    o = oven_with(store, doors, door_dips(doors, 54, 4.5))
    assert o["periods"][0]["read_f"] is None and o["offset_f"] is None
    assert o["periods"][0]["why"] == "Every settled oven reading was just after a door opening."


def test_door_openings_around_a_set_point_change(store):
    # one just before the change, one just before the oven counts as settled again (115)
    events = [EVENTS[0], ev(100, Phase.LOW_ROAST, 225, "setpoint"), *EVENTS[1:]]
    rs = [oven(m, 250) for m in range(15, 98)] + [oven(m, 200) for m in range(98, 118)] + [oven(118, 225)]
    o = oven_with(store, [98, 114], rs, events)
    assert [(p["read_f"], p["why"]) for p in o["periods"]] == [(250.0, None), (225.0, None)]


def test_door_openings_do_not_change_the_heat_up_time_or_the_sear(store):
    rs = [oven(-1, 70)] + [oven(m, min(250, 70 + 12 * m)) for m in range(0, 200)]
    rs += [oven(m, 480 + m - 210) for m in range(210, 240)]
    a = oven_with(store, [], rs, plan=plan_for())
    b = oven_with(store, [5, 14, 212, 235], rs, plan=plan_for())
    for x in (a, b):
        x.pop("longest_hold")      # a door ends a stretch, so the doors do change it
    assert a == b and a["heatup_min"] == 15.0 and a["sear_highest_f"] == 509


def test_cold_start_heat_up_time(store):
    rs = [oven(-1, 70)] + [oven(m, 70 + 12 * m) for m in range(0, 30)]
    o = db.debrief(store, save(store, readings=rs))["oven"]
    assert o["heatup_min"] == 15.0 and o["heatup_setpoint_f"] == 250     # 70 + 12 * 15 = 250; 14 gives 238


@pytest.mark.parametrize("rs, why", [
    ([], "No oven probe"), ([oven(m, 200) for m in range(0, 190)], "never read"),
    # the reading at 91 confirms the jump at 90, which spikes.py would otherwise drop
    ([oven(90, 250)], "while it heated"), ([oven(2, 80), oven(90, 250), oven(91, 251)], "while it heated"),
    ([oven(-1, 250), oven(0, 250)], "already hot")])
def test_cold_start_without_the_readings_to_tell(store, rs, why):
    o = db.debrief(store, save(store, readings=rs))["oven"]
    assert o["heatup_min"] is None and why in o["heatup_why"]


# ------------------------------------------------------------------ probes

def test_probe_gaps(store):
    rs = [meat(m, 60) for m in range(-2, 230) if not 50 < m < 60]         # silent 50 to 60
    rs += [oven(m, 250) for m in range(4, 241) if not (m in (101, 102) or m > 236)]   # 0-4, 100-103 (exactly 3), 236-240
    rs += [meat(30, 80, "manual-meat-1", "manual"), meat(120, 90, "manual-meat-1", "manual")]
    d = db.debrief(store, save(store, readings=rs))
    assert [(g["probe_id"], g["start"], g["end"], g["minutes"]) for g in d["gaps"]] == [
        ("tp07s-1", at(0), at(4), 4.0), ("tp08s-1", at(50), at(60), 10.0), ("tp07s-1", at(236), at(240), 4.0)]
    assert d["manual_readings"] == 2 and d["radio_probes"] == 2


def test_gap_after_a_jump_ends_at_the_first_good_reading(store):
    # CookStore.load drops radio spikes (spikes.py). After a silence the meat may really have moved on:
    # the first reading back is kept once the next one confirms it, so the gap still ends there.
    rs = [meat(m, 60 + m / 2) for m in range(0, 51)] + [meat(m, 90 + m / 2) for m in range(60, 100)]
    assert db.debrief(store, save(store, readings=rs))["gaps"][0]["end"] == at(60)
    # a bad packet as the first reading back is dropped: the silence lasted until the next good one
    rs = [meat(m, 60 + m / 2) for m in range(0, 51)] + [meat(60, 400)] + [meat(m, 60 + m / 2) for m in range(61, 100)]
    (g,) = db.debrief(store, save(store, readings=rs))["gaps"][:1]
    assert (g["start"], g["end"]) == (at(50), at(61))


# ------------------------------------------------------------------ incomplete cooks

def test_empty_cook(store):
    d = db.debrief(store, save(store, events=[], predictions=[forecast(0, 180, phase="setup")]))
    assert d["phase"] == "setup" and d["finished"] is False and d["start"] is None
    assert d["accuracy"]["error_min"] is None and d["accuracy"]["why"]
    assert d["forecast"]["points"] == [] and d["phases"] == [] and d["gaps"] == []
    json.dumps(jsonable(d))


def test_abandoned_cook(store):
    # opened again two days later: the server forecasts again, and that must not stretch the chart
    # the reading at 81 confirms the jump at 80, which spikes.py would otherwise drop
    cid = save(store, events=EVENTS[:1], readings=[meat(0, 40), meat(80, 70), meat(81, 70.2)],
               predictions=[forecast(0, 180), forecast(80, 190), forecast(2900, 3000)])
    d = db.debrief(store, cid)
    assert [p["computed_at"] for p in d["forecast"]["points"]] == [at(0), at(80)]
    assert d["forecast"]["points"][0]["error_min"] is None and d["forecast"]["checkpoints"] == []
    assert d["accuracy"]["error_min"] is None and "No pull" in d["accuracy"]["why"]
    assert d["phases"] == [{"phase": "low_roast", "start": at(0), "end": None, "minutes": None}]
    assert d["temps"]["why"] and d["dinner"]["late_min"] is None
    assert d["gaps"] == [{"probe_id": "tp08s-1", "start": at(0), "end": at(80), "minutes": 80.0}]


def test_abandoned_cook_ends_at_its_last_entry_of_any_kind(store):
    # the oven probe only reported before roast in; typed-in meat readings went on for two hours
    rs = [oven(-5, 250), oven(-1, 250)] + [meat(m, 40 + m / 4, "manual-meat-1", "manual") for m in (30, 60, 120)]
    d = db.debrief(store, save(store, events=EVENTS[:1], readings=rs, predictions=[]))
    assert d["gaps"] == [{"probe_id": "tp07s-1", "start": at(0), "end": at(120), "minutes": 120.0}]


def test_cook_with_nothing_after_roast_in(store):
    d = db.debrief(store, save(store, events=EVENTS[:1], predictions=[]))
    assert d["oven"]["why"] == "Nothing was recorded after the roast went in."
    assert d["phase"] == "low_roast" and d["gaps"] == []


def test_pull_logged_before_the_roast_went_in(store):
    d = db.debrief(store, save(store, events=[ev(0, Phase.LOW_ROAST, 250), ev(-10, Phase.REST)]))
    assert d["accuracy"]["error_min"] is None and "before" in d["accuracy"]["why"]
    json.dumps(jsonable(d))


def test_label_comes_from_the_cook_id():
    assert db.cook_label("20261224-1340-xmas-eve") == "xmas eve"
    assert db.cook_label("20261224-1340") is None
    assert db.cook_label("20261224-1340-2") is None   # the second unlabeled cook of that minute


def test_created_is_the_clock_time_in_the_id_as_utc():
    # the same on any server, whatever its time zone
    assert db._created("20261224-1340-xmas") == datetime(2026, 12, 24, 13, 40, tzinfo=timezone.utc)
    assert db._created("stray") is None


# ------------------------------------------------------------------ list

def test_list_is_newest_first_and_survives_damaged_cooks(store):
    old = save(store, label="old")
    new = save(store, events=[replace(e, t=e.t + timedelta(days=1)) for e in EVENTS[:1]], predictions=[],
               label="new", when=T0 + timedelta(days=1))
    for i, (name, text) in enumerate((("roast.json", "{"), ("plan.json", "[]"), ("events.jsonl", '{"t": 1}\n'))):
        cid = save(store, label=f"bad{i}", when=T0 - timedelta(days=i + 1))
        (store.path(cid) / name).write_text(text, encoding="utf-8")
    (store.root / "stray").mkdir()
    cooks = db.list_cooks(store)
    assert [c["id"] for c in cooks[:2]] == [new, old] and len(cooks) == 5
    assert cooks[1]["error_min"] == 12.0 and cooks[1]["finished"] is True and cooks[1]["problem"] is None
    assert cooks[0]["finished"] is False and cooks[0]["error_min"] is None
    assert all(c["problem"] for c in cooks[2:])


def test_list_reuses_entries_until_a_cook_changes(store, monkeypatch):
    # #138: the list is not rebuilt, or the forecasts re-read, for a cook whose files have not changed
    a, b = save(store, label="a"), save(store, label="b", when=T0 + timedelta(days=1))
    reads = []
    real = store.load_predictions
    monkeypatch.setattr(store, "load_predictions", lambda cid: reads.append(cid) or real(cid))
    first = db.list_cooks(store)
    assert sorted(reads) == sorted([a, b])
    reads.clear()
    assert db.list_cooks(store) == first and reads == []
    # changing one cook's files rebuilds that entry only
    path = store.path(a) / "predictions.jsonl"
    path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    again = db.list_cooks(store)
    assert reads == [a] and again == first
    # an entry handed out is a copy: changing it does not change the next list
    again[0]["label"] = "changed"
    assert db.list_cooks(store)[0]["label"] != "changed"


def test_list_does_not_keep_an_entry_whose_forecasts_could_not_be_read(store, monkeypatch):
    # #154: a file lock that lasts a moment left the forecast error blank until the server restarted
    save(store, label="a")
    real, calls = store.load_predictions, []

    def locked_once(cid):
        calls.append(cid)
        if len(calls) == 1:
            raise PermissionError("in use")
        return real(cid)
    monkeypatch.setattr(store, "load_predictions", locked_once)
    first = db.list_cooks(store)[0]
    assert first["error_min"] is None and first["problem"] is None and first["finished"] is True
    assert db.list_cooks(store)[0]["error_min"] == 12.0
    assert db.list_cooks(store)[0]["error_min"] == 12.0 and len(calls) == 2   # the good entry is kept


def test_list_follows_a_cook_that_is_damaged_and_then_removed(store):
    cid = save(store, label="x")
    assert db.list_cooks(store)[0]["problem"] is None
    (store.path(cid) / "plan.json").write_text("[]", encoding="utf-8")
    assert db.list_cooks(store)[0]["problem"]            # the cached good entry is not served for changed files
    import shutil
    shutil.rmtree(store.path(cid))
    assert db.list_cooks(store) == []


def test_setup_is_what_was_cooked_not_only_what_was_planned(store):
    plan = plan_for("prime-rib-cold-start", pull_temp_f=121, low_oven_f=240, rest_min=25)
    events = [ev(0, Phase.LOW_ROAST, 250), ev(60, Phase.LOW_ROAST, None, "door"), ev(90, Phase.LOW_ROAST, 275, "setpoint"),
              ev(150, Phase.LOW_ROAST, 225, "setpoint"), *EVENTS[1:]]
    cid = save(store, events=events, plan=plan, roast=Roast(9, 9, 19, bone_in=False))
    got = db.list_cooks(store)[0]["setup"]
    assert got == db.debrief(store, cid)["setup"]
    assert (got["profile"], got["pull_temp_f"], got["rest_min"], got["bone_in"]) == ("prime-rib-cold-start", 121, 25, False)
    assert got["low_oven_f"] == 250 and got["oven_changes_f"] == [275, 225]   # in at 250, though 240 was planned
    assert got["sear_oven_f"] == 550
    assert not {"dinner_time", "weight_lb", "start_temp_f"} & set(got)         # those belong to the new roast


def test_setup_has_the_serving_temperature_a_new_cook_can_be_planned_from(store):   # #407
    pork, bird = Roast(4, 10, 12.5, cut="pork_loin"), Roast(4.5, 8, 17, cut="chicken")
    cids = [save(store, plan=plan_for("pork-loin", pull_temp_f=143.4, serve_temp_f=150), roast=pork, label="serving"),
            save(store, plan=plan_for("pork-loin", pull_temp_f=143), roast=pork, label="pull"),
            save(store, plan=plan_for("roast-chicken", serve_temp_f=170), roast=bird, label="bird"),   # it can't have one
            save(store, plan=plan_for("pork-loin"), roast=pork, label="old")]
    path = store.path(cids[-1]) / "plan.json"
    old = json.loads(path.read_text(encoding="utf-8"))
    del old["serve_temp_f"]                                          # saved before the field existed
    path.write_text(json.dumps(old), encoding="utf-8")
    assert [db.debrief(store, c)["setup"]["serve_temp_f"] for c in cids] == [150, None, None, None]


def test_setup_is_missing_until_the_pull_and_without_a_profile(store):
    save(store, events=EVENTS[:1], label="cooking")
    save(store, plan=replace(plan_for(), profile=None), label="old", when=T0 + timedelta(days=1))
    assert [c["setup"] for c in db.list_cooks(store)] == [None, None]


def test_list_and_debrief_agree(store):
    cid = save(store)
    assert db.list_cooks(store)[0]["error_min"] == db.debrief(store, cid)["accuracy"]["error_min"]


# ------------------------------------------------------------------ endpoints

@pytest.fixture
def client(store, tmp_path):
    (tmp_path / "web").mkdir()
    hub = Hub(store, key=KEY, clock=RealClock())
    with TestClient(create_app(hub, web_dir=tmp_path / "web", assets_dir=tmp_path / "assets")) as c:
        yield c


def test_endpoints_read_without_a_key(client, store):
    cid = save(store)
    assert [c["id"] for c in client.get("/api/cooks").json()["cooks"]] == [cid]
    d = client.get(f"/api/cooks/{cid}/debrief").json()
    assert d["accuracy"]["error_min"] == 12.0 and d["can_control"] is False
    assert client.get(f"/api/cooks/{cid}/debrief", headers=H).json()["can_control"] is True


def test_notes_need_the_key_and_are_saved_with_the_cook(client, store):
    cid = save(store)
    url = f"/api/cooks/{cid}/notes"
    r = client.post(url, json={"text": "x"})
    assert r.status_code == 403 and r.json()["ok"] is False
    assert not (store.path(cid) / "notes.txt").exists()
    text = "oven runs hot <b>\r\npulled 2 °F early"
    r = client.post(url, json={"text": text}, headers=H)
    assert r.json() == {"ok": True, "message": "notes saved", "notes": "oven runs hot <b>\npulled 2 °F early"}
    assert client.get(f"/api/cooks/{cid}/debrief").json()["notes"] == "oven runs hot <b>\npulled 2 °F early"
    assert client.post(url, json={"text": ""}, headers=H).json()["ok"]
    assert client.get(f"/api/cooks/{cid}/debrief").json()["notes"] == ""
    assert sorted(p.name for p in store.path(cid).iterdir()) == [
        "events.jsonl", "notes.txt", "plan.json", "predictions.jsonl", "readings.jsonl", "roast.json"]


@pytest.mark.parametrize("content, status", [
    (b"", 400), (b"[]", 400), (b'{"text": 5}', 400), (b'{"text": "\\ud800"}', 400), (b"\xff", 400),
    (json.dumps({"text": "a" * 10_001}).encode(), 400), (b" " * 70_000, 413)])
def test_notes_that_cannot_be_saved(client, store, content, status):
    cid = save(store)
    (store.path(cid) / "notes.txt").write_text("keep me", encoding="utf-8")
    r = client.post(f"/api/cooks/{cid}/notes", content=content, headers=H)
    assert r.status_code == status and r.json()["ok"] is False and r.json()["message"]
    assert db.read_notes(store.path(cid)) == "keep me"


def test_failed_save_keeps_the_old_note(client, store, monkeypatch):
    cid = save(store)
    db.write_notes(store.path(cid), "keep me")

    def fail(*a):
        raise PermissionError(13, "in use")
    monkeypatch.setattr(db.os, "replace", fail)
    r = client.post(f"/api/cooks/{cid}/notes", json={"text": "new"}, headers=H)
    assert r.status_code == 500 and r.json()["ok"] is False
    assert db.read_notes(store.path(cid)) == "keep me"
    assert not list(store.path(cid).glob("*.tmp"))


def test_cook_id_cannot_leave_the_cooks_folder(client, store, tmp_path):
    cid = save(store)
    outside = tmp_path / "outside"
    store.path(cid).rename(outside)      # a whole, valid cook, next to the cooks folder
    for bad in ("..%5Coutside", "%2E%2E%2Foutside", "..", "%2E%2E", "C:%5C", "C:", str(outside).replace("\\", "%5C").replace("/", "%2F"),
                "nope", "%00", "."):
        r = client.get(f"/api/cooks/{bad}/debrief")
        assert r.status_code == 404, bad
        r = client.post(f"/api/cooks/{bad}/notes", json={"text": "x"}, headers=H)
        assert r.status_code in (404, 405), bad
    assert not (outside / "notes.txt").exists() and not (tmp_path / "notes.txt").exists()


def test_damaged_cook_is_an_error_message_not_a_crash(client, store):
    cid = save(store)
    (store.path(cid) / "plan.json").write_text("{", encoding="utf-8")
    r = client.get(f"/api/cooks/{cid}/debrief")
    assert r.status_code == 400 and r.json()["ok"] is False
    assert client.get("/api/cooks").json()["cooks"][0]["problem"]
    # a missing file is damage too, as the list says, not "no cook"
    (store.path(cid) / "plan.json").unlink()
    r = client.get(f"/api/cooks/{cid}/debrief")
    assert r.status_code == 400 and "plan.json is missing" in r.json()["message"]
    assert client.get("/api/cooks").json()["cooks"][0]["problem"]


# ------------------------------------------------------------------ the live page and the debrief agree (#235)

def reached_note(n):
    return n.startswith(("Reached", "One spot reached"))


def both_say(store, readings):
    """(live safety note at 84.5 min, the debrief's reached_safe) for the cook chicken_temps builds."""
    events = [ev(0, Phase.LOW_ROAST, 425), ev(70, Phase.REST), ev(85, Phase.DONE)]
    cid = save(store, events=events, plan=plan_for("roast-chicken"), readings=sorted(readings, key=lambda r: r.t),
               roast=Roast(4.5, 8, 17, bone_in=False, cut="chicken"))
    notes = store.load_engine(cid).predict(at(84.5)).notes
    return next(n for n in notes if "SAFE YET" in n or reached_note(n)), db.debrief(store, cid)["temps"]["reached_safe"]


@pytest.mark.parametrize("readings", [
    pytest.param([*radio(60, 84, 158), typed(68, 140)], id="the issue: low check before the pull, safe in the rest"),
    pytest.param([*radio(60, 84, 155), typed(68, 161), typed(80, 162)], id="low hand check in the rest"),
    pytest.param([*radio(60, 84, 150), typed(68, 161)], id="other probe stays below in the rest"),
    pytest.param([*radio(60, 69, 162), typed(68, 161)], id="safe only at the pull, nothing in the rest"),
    pytest.param([*radio(60, 70, 161), *radio(71, 84, 150), typed(68, 164)], id="other probe safe at the pull, below it in the rest"),
    pytest.param([*radio(80, 84, 166), typed(68, 164)], id="no probe reading near the check"),
    pytest.param([*radio(60, 84, 155), typed(68, 161)], id="check in line with the probe"),
    pytest.param([*radio(60, 84, 155), typed(68, 161), typed(80, 166)], id="check repeated in the rest"),
    pytest.param([*radio(60, 84, 155), typed(68, 166)], id="check that was safe"),
    pytest.param([*radio(60, 80, 157), *radio(81, 84, 190), typed(68, 160)], id="jumped only after it was safe"),
    pytest.param([*radio(60, 74, 153), meat(75, 165), *radio(76, 84, 172), typed(68, 156)], id="slip with a check before"),
])
def test_the_live_page_and_the_debrief_say_the_same(store, readings):
    note, reached = both_say(store, readings)
    assert reached_note(note) is bool(reached), (note, reached)


def test_a_low_check_before_the_pull_asks_for_that_spot_again(store):
    note, reached = both_say(store, [*radio(60, 84, 158), typed(68, 140)])
    assert (reached, note) == (False, "NOT SAFE YET: your hand check read 140 F at 1:08 PM, needs 165 F. "
                                      "Check the thickest breast and thigh again and enter it as Meat 1."), note


def live_notes(store, readings, minutes, events=None):
    """The safe note at each of these minutes, for one cook (chicken, safe at 165 F, pulled at 70 unless `events` says otherwise)."""
    events = events or [ev(0, Phase.LOW_ROAST, 425), ev(70, Phase.REST), ev(85, Phase.DONE)]
    cid = save(store, events=events, plan=plan_for("roast-chicken"), readings=sorted(readings, key=lambda r: r.t),
               roast=Roast(4.5, 8, 17, bone_in=False, cut="chicken"))
    eng = store.load_engine(cid)
    return [next(n for n in eng.predict(at(m)).notes if "SAFE YET" in n or reached_note(n)) for m in minutes], db.debrief(store, cid)["temps"]["reached_safe"]


def test_an_early_safe_check_does_not_hide_a_low_one_in_the_rest(store):
    """#247 review: m 166 two minutes before the pull, then m 141 in the rest. The last reading of that spot decides."""
    notes, reached = live_notes(store, [typed(68, 166), typed(75, 141)], [70.5, 74, 76, 80, 84.5])
    assert [reached_note(n) for n in notes] == [True, True, False, False, False], notes   # at the pull the early one counts
    assert reached is False
    assert "your hand check read 141 F at 1:15 PM" in notes[-1] and notes[-1].endswith("enter it as Meat 1.")


def test_a_safe_check_in_the_rest_clears_a_low_one_before_the_pull_and_stays_clear(store):
    notes, reached = live_notes(store, [typed(68, 160), typed(75, 166)], [70.5, 74, 76, 80, 84.5])
    assert [reached_note(n) for n in notes] == [False, False, True, True, True], notes
    assert reached is True


def reached_both(store, readings):
    """Is the safe temperature reached? Asserts that the live page and the debrief agree."""
    note, reached = both_say(store, readings)
    assert reached_note(note) is bool(reached), (note, reached)
    return bool(reached)


def test_a_low_check_just_before_the_pull_is_not_forgotten_for_a_warmer_spot(store):
    """#424: pork loin, safe at 145 F: 138 F a minute before the pull, 147 F a minute after it."""
    cid = save(store, events=[ev(0, Phase.LOW_ROAST, 300), ev(70, Phase.REST), ev(95, Phase.DONE)], plan=plan_for("pork-loin"),
               readings=[typed(69, 138), typed(71, 147)], roast=Roast(3.0, 9, 13, bone_in=False, cut="pork_loin"))
    note = next(n for n in store.load_engine(cid).predict(at(72)).notes if "SAFE YET" in n or reached_note(n))
    assert note.startswith("NOT SAFE YET: your hand check read 138 F at 1:09 PM, needs 145 F."), note
    assert "again after 1:19 PM and enter it as Meat 1. Your 147 F at 1:11 PM did not count" in note
    temps = db.debrief(store, cid)["temps"]
    assert temps["reached_safe"] is False and temps["safe_skipped_f"] == []
    assert temps["safe_why"].startswith("Meat 1 read 138 F at 1:09 PM, below 145 F.") and "147 F at 1:11 PM" in temps["safe_why"]


@pytest.mark.parametrize("checks,safe", [
    pytest.param([(69, 164), (72, 166)], True, id="slow rise across the pull"),
    pytest.param([(62, 159), (66, 162), (70, 164), (74, 167)], True, id="slow rise over several checks"),
    pytest.param([(69, 158), (79, 167)], True, id="rose 9 F in 10 min"),
    pytest.param([(69, 150), (79, 167)], False, id="17 F in 10 min"),
    pytest.param([(69, 150), (79.5, 167)], True, id="low check over 10 min old"),
    pytest.param([(70, 158), (72, 167)], False, id="low check at the pull itself"),
    pytest.param([(64, 150), (69, 167), (72, 168)], False, id="first of two checks before the pull was low"),
    pytest.param([(64, 167), (69, 150), (72, 168)], False, id="second of two checks before the pull was low"),
    pytest.param([(64, 150), (69, 167)], False, id="low, then a warmer spot, both before the pull"),
    pytest.param([(69, 167), (72, 158)], False, id="early safe check, low in the rest"),
    pytest.param([(69, 167), (71, 158), (73, 168)], False, id="early safe check, low then high in the rest"),
    # the 140 F is too old at 71.5, but 158 F at 70.5 was another reading since: 168 F a minute later is too fast from it
    pytest.param([(61, 140), (70.5, 158), (71.5, 168)], False, id="an expired check does not hide a low one in the rest"),
])
def test_hand_checks_on_both_sides_of_the_pull_are_judged_together(store, checks, safe):
    assert reached_both(store, [typed(m, f) for m, f in checks]) is safe


@pytest.mark.parametrize("first,safe,skipped", [(161, True, [161]), (150, False, [])])
def test_a_low_check_repeated_in_the_rest_next_to_a_radio_probe(store, first, safe, skipped):
    # the probe reads 159 at the check and reaches 165 in the rest: a check in line with it is left out, repeated or not
    rs = [*radio(60, 84, 155), typed(68, first), typed(71, 168)]
    assert reached_both(store, rs) is safe
    assert chicken_temps(store, rs)["safe_skipped_f"] == skipped


def test_a_check_at_the_pull_keeps_an_earlier_one_in_line_from_being_left_out(store):
    # the probe reads 158 at 66 and 160 at the pull: both checks are in line, but the one at the pull always counts
    assert reached_both(store, [*radio(60, 84, 155), typed(66, 157), typed(70, 162)]) is False


def test_a_check_after_the_time_the_note_names_counts(store):
    # the 150 F is too old after 1:19 PM, but the 158 F it kept from counting is not until 1:21 PM
    rs = [typed(69, 150), typed(71, 158)]
    (note,), _ = live_notes(store, rs, [72])
    assert "again after 1:21 PM" in note, note
    assert reached_both(store, [*rs, typed(79.5, 170)]) is False
    assert reached_both(store, [*rs, typed(81.5, 170)]) is True


def test_two_lines_with_a_low_check_do_not_clear_each_other(store):
    rs = [f(m, t) for m, t in [(69, 150), (71, 167)] for f in (typed, lambda m, t: meat(m, t, "manual-meat-2", "manual"))]
    assert reached_both(store, rs) is False


@pytest.mark.parametrize("checks", [
    pytest.param([(69, 166), (71, 195), (74, 150)], id="safe check, a jump, then low"),
    pytest.param([(69, 150), (71, 166), (73, 195)], id="low check, a warmer spot, then a jump"),
])
def test_a_typed_in_line_that_jumped_is_not_cleared_by_a_check_before_the_pull(store, checks):
    assert reached_both(store, [typed(m, f) for m, f in checks]) is False


def test_marked_done_without_a_pull_does_not_flip_back_after_ten_minutes(store):
    events = [ev(0, Phase.LOW_ROAST, 425), ev(85, Phase.DONE)]   # no rest event: nothing says when it was pulled
    notes, _ = live_notes(store, [typed(80, 166)], [85.5, 90, 100, 120], events)
    assert [reached_note(n) for n in notes] == [True, True, True, True], notes


def test_a_retaken_sear_ends_the_rest_at_the_real_sear():
    """#299: the rest and the sear time run from the sear that stuck, not the false start."""
    from datetime import datetime, timedelta, timezone
    from roastcmd.engine import CookEngine
    from roastcmd.models import CookPlan, Phase, PhaseEvent, Roast
    t0 = datetime(2026, 12, 25, 14, 0, tzinfo=timezone.utc)
    eng = CookEngine(Roast(2.4, 11, 13.5, bone_in=False, cut="tri_tip"), CookPlan(sear_min=8))
    for m, ph in [(-90, Phase.LOW_ROAST), (0, Phase.REST), (1, Phase.SEAR_PREHEAT), (3, Phase.SEAR),
                  (5, Phase.SEAR_PREHEAT), (12, Phase.SEAR), (20, Phase.DONE)]:
        eng.add_event(PhaseEvent(t0 + timedelta(minutes=m), ph))
    assert eng.phase_start(Phase.SEAR) == t0 + timedelta(minutes=12)
    assert eng.post_pull_times(t0, t0 + timedelta(minutes=13))[1] == t0 + timedelta(minutes=12)


def test_the_debrief_of_a_retaken_sear_counts_the_rest_to_the_real_sear(store):
    """#299: sear 230 was a false start (preheat marked again at 235), the real sear 250: the rest is 50 min."""
    events = [ev(0, Phase.LOW_ROAST, 250), ev(200, Phase.REST), ev(202, Phase.SEAR_PREHEAT, 550),
              ev(230, Phase.SEAR), ev(235, Phase.SEAR_PREHEAT), ev(250, Phase.SEAR), ev(258, Phase.DONE)]
    d = db.debrief(store, save(store, events=events))
    assert d["rest"]["minutes"] == 50.0
    assert d["dinner"]["t"] == at(258)


def test_the_debrief_of_a_sear_taken_back_to_the_rest_counts_to_the_real_sear(store):
    """#299: sear 230, the roast back to the rest (marked again 232), sear 250: the rest ends at 250."""
    events = [ev(0, Phase.LOW_ROAST, 250), ev(200, Phase.REST), ev(202, Phase.SEAR_PREHEAT, 550),
              ev(230, Phase.SEAR), ev(232, Phase.REST), ev(250, Phase.SEAR), ev(258, Phase.DONE)]
    d = db.debrief(store, save(store, events=events))
    assert d["rest"]["minutes"] == 50.0


@pytest.mark.parametrize("done", [True, False])
def test_the_debrief_keeps_the_sear_when_the_rest_is_marked_after_it(store, done):
    """#299: the cook marks the real rest after the sear, then done, or never marks it done (#361). The sear at 30 still
    ends the rest (30 min, not 48) and its heat (140 F at 35) is not carryover (7.5 F)."""
    events = [ev(0, Phase.LOW_ROAST, 250), ev(0, Phase.REST), ev(5, Phase.SEAR_PREHEAT, 550), ev(30, Phase.SEAR),
              ev(38, Phase.REST), *([ev(48, Phase.DONE)] if done else [])]
    rs = [meat(-1, 118.5), meat(15, 126), meat(29, 125.5), meat(35, 140), meat(45, 120)]
    d = db.debrief(store, save(store, events=events, readings=rs))
    assert d["rest"]["minutes"] == 30.0
    (p,) = d["temps"]["probes"]
    assert (p["at_pull_f"], p["peak_f"], p["carryover_f"]) == (118.5, 126, 7.5)


def test_a_higher_hand_check_that_rose_too_fast_says_what_clears_it_live_and_in_the_debrief(store):
    """#346: 140 F, then 150 F four minutes later (meat does not warm that fast): the note names the low spot."""
    cid = save(store, events=[ev(0, Phase.LOW_ROAST, 425), ev(70, Phase.REST), ev(95, Phase.DONE)], plan=plan_for("roast-chicken"),
               readings=[typed(72, 140), typed(76, 150)], roast=Roast(4.5, 8, 17, bone_in=False, cut="chicken"))
    eng = store.load_engine(cid)
    note = next(n for n in eng.predict(at(77)).notes if "SAFE YET" in n)
    assert note.startswith("NOT SAFE YET: your hand check read 140 F at 1:12 PM, needs 165 F.")
    assert "Your 150 F at 1:16 PM did not count" in note and "again after 1:22 PM and enter it as Meat 1." in note
    temps = db.debrief(store, cid)["temps"]
    assert temps["reached_safe"] is False
    assert temps["safe_why"].startswith("Meat 1 read 140 F at 1:12 PM, below 165 F.") and "150 F at 1:16 PM" in temps["safe_why"]


def test_checking_a_spot_every_four_minutes_clears_it(store):
    notes, reached = live_notes(store, [typed(71 + 4 * i, 150 + 4 * i) for i in range(5)], [72, 80, 88],
                                [ev(0, Phase.LOW_ROAST, 425), ev(70, Phase.REST), ev(95, Phase.DONE)])
    assert [reached_note(n) for n in notes] == [False, False, True], notes
    assert reached is True


def test_a_reading_after_done_does_not_undo_reached(store):
    notes, reached = live_notes(store, [typed(72, 166), typed(100, 140)], [90, 101])
    assert [reached_note(n) for n in notes] == [True, True], notes
    assert reached is True


def test_a_hand_check_after_done_clears_the_note(store):
    notes, _ = live_notes(store, [typed(80, 150), typed(98, 167)], [90, 99])
    assert [reached_note(n) for n in notes] == [False, True], notes


def test_a_hand_check_after_done_clears_the_note_with_no_pull_logged(store):
    notes, _ = live_notes(store, [typed(87, 167)], [86, 88], [ev(0, Phase.LOW_ROAST, 425), ev(85, Phase.DONE)])
    assert [reached_note(n) for n in notes] == [False, True], notes


def test_a_low_reading_after_done_does_not_undo_reached_when_a_radio_probe_jumped_earlier(store):
    """Chicken: the radio probe jumps to 185 F, a hand check of 168 F gives Reached, then done; 140 F as Meat 2 ten
    minutes after done must not bring NOT SAFE YET back, and the debrief says Yes."""
    rs = [*radio(60, 77, 150), *[meat(m, 185 + m - 78) for m in range(78, 100)], typed(79, 168), meat(90, 140, "manual-meat-2", "manual")]
    notes, reached = live_notes(store, rs, [80, 91], [ev(0, Phase.LOW_ROAST, 425), ev(70, Phase.REST), ev(81, Phase.DONE)])
    assert [reached_note(n) for n in notes] == [True, True], notes
    assert reached is True


def test_a_low_reading_after_done_undoes_reached_with_no_pull_logged(store):
    """No pull: done stands in for it, so a check 2 minutes later on the same line is a rest check (as on master)."""
    notes, _ = live_notes(store, [typed(80, 166), typed(87, 140)], [86, 88], [ev(0, Phase.LOW_ROAST, 425), ev(85, Phase.DONE)])
    assert [reached_note(n) for n in notes] == [True, False], notes


def test_a_low_rest_check_undoes_reached_when_the_pull_is_logged_after_done(store):
    """Done is tapped first and the pull at minute 86: the rest check at minute 88 is after the pull, so it counts."""
    notes, _ = live_notes(store, [typed(84, 166), typed(88, 140)], [86, 89], [ev(0, Phase.LOW_ROAST, 425), ev(85, Phase.DONE), ev(86, Phase.REST)])
    assert [reached_note(n) for n in notes] == [True, False], notes


def test_a_radio_probe_passing_the_safe_temperature_after_done_clears_the_note(store):
    notes, _ = live_notes(store, [*radio(60, 100, 148)], [90, 99], [ev(0, Phase.LOW_ROAST, 425), ev(70, Phase.REST), ev(85, Phase.DONE)])
    assert [reached_note(n) for n in notes] == [False, True], notes


# ------------------------------------------------------------------ the log (#212)

def keep_alerts(store, cid, *alerts):
    """Lines for the cook's notices.jsonl: (minute or a raw time, level, text, pull_alarm or None)."""
    with open(store.path(cid) / "notices.jsonl", "a", encoding="utf-8") as fh:
        for i, (t, level, text, alarm) in enumerate(alerts):
            fh.write(json.dumps({"id": str(i), "level": level, "text": text, "cook_id": cid, "cook_name": "x",
                                 "t": at(t).isoformat() if isinstance(t, (int, float)) else t,
                                 **({"pull_alarm": alarm} if alarm else {})}) + "\n")


def test_the_log_has_every_kind_of_entry_in_order_and_no_noise(store):
    radio_meat = [meat(m, 40 + m / 2) for m in range(0, 231, 2) if not 100 < m < 120]
    cid = save(store, events=[*EVENTS, ev(60, Phase.LOW_ROAST, note="door"), ev(90, Phase.LOW_ROAST, 225, "setpoint")],
               readings=[*radio_meat, meat(70, 75, "manual-meat-1", "manual")])
    keep_alerts(store, cid, (1, "info", "routine", None), (150, "warn", "careful", None), (199, "alarm", "PULL NOW", "pull-1"))
    write = db.write_notes(store.path(cid), "a note without a time")
    d = db.debrief(store, cid)
    assert [(x["t"], x["kind"]) for x in d["log"]] == [
        (at(0), "phase"), (at(0), "setpoint"), (at(60), "door"), (at(70), "reading"), (at(90), "setpoint"), (at(100), "gap"),
        (at(150), "alert"), (at(199), "alert"), (at(200), "phase"), (at(202), "phase"), (at(202), "setpoint"), (at(230), "phase"),
        (at(240), "phase")]
    by = {x["t"]: x for x in d["log"]}
    assert by[at(70)] == {"t": at(70), "kind": "reading", "probe_id": "manual-meat-1", "temp_f": 75}
    assert by[at(100)] == {"t": at(100), "kind": "gap", "probe_id": "tp08s-1", "end": at(120), "minutes": 20.0}
    assert by[at(200)] == {"t": at(200), "kind": "phase", "phase": "rest", "from": "low_roast"}
    assert by[at(150)]["level"] == "warn" and by[at(150)]["text"] == "careful"
    assert d["notes"] == write and len(d["alerts"]) == 3      # both are still there as before


def test_the_log_of_a_cook_with_no_saved_alerts_or_nothing_at_all(store):
    d = db.debrief(store, save(store))
    assert d["alerts"] == [] and {x["kind"] for x in d["log"]} == {"phase", "setpoint"}
    assert db.debrief(store, save(store, events=[], predictions=[], label="empty"))["log"] == []


def test_the_repeats_of_a_pull_alarm_are_one_log_entry(store):
    cid = save(store)
    keep_alerts(store, cid, (180, "alarm", "PULL NOW", "pull-1"), (183, "warn", "other", None), (185, "alarm", "Pull roast now", "pull-1"),
                (190, "alarm", "Pull roast now", "pull-1"), (195, "alarm", "PULL NOW", "pull-2"))
    alerts = [(x["t"], x["text"], x["count"], x["last_t"]) for x in db.debrief(store, cid)["log"] if x["kind"] == "alert"]
    assert alerts == [(at(180), "PULL NOW", 3, at(190)), (at(183), "other", 1, at(183)), (at(195), "PULL NOW", 1, at(195))]


def test_repeats_of_a_pull_alarm_saved_out_of_order_keep_the_first_and_last_time(store):
    cid = save(store)
    keep_alerts(store, cid, (None, "alarm", "PULL NOW", "p"), (190, "alarm", "again", "p"), (180, "alarm", "again", "p"))
    x = next(x for x in db.debrief(store, cid)["log"] if x["kind"] == "alert")
    assert (x["t"], x["last_t"], x["count"]) == (at(180), at(190), 3)


def test_damaged_alerts_do_not_stop_the_log(store):
    cid = save(store)
    (store.path(cid) / "notices.jsonl").write_text('{"level": "warn", "te\n[1]\n', encoding="utf-8")
    keep_alerts(store, cid, ("yesterday", "warn", "odd time", None), (None, "alarm", "no time", None), (100, "warn", "fine", None),
                ("2026-03-01T13:00:00", "warn", "no zone", None), ("0001-01-01T00:00:00", "warn", "year one", None))
    log = db.debrief(store, cid)["log"]
    texts = [x["text"] for x in log if x["kind"] == "alert"]
    assert sorted(texts) == ["fine", "no time", "no zone", "odd time", "year one"]
    late = [x for x in log if x["t"] is None]                 # last, and not given a time of ours
    assert log[-len(late):] == late and {"odd time", "no time"} <= {x["text"] for x in late}
    jsonable(log)


def test_log_entries_at_the_same_time_keep_the_order_they_were_logged_in(store):
    cid = save(store, events=[ev(0, Phase.LOW_ROAST, 250), ev(50, Phase.LOW_ROAST, note="door"), ev(50, Phase.LOW_ROAST, 275, "setpoint"),
                              ev(50, Phase.LOW_ROAST, note="door"), ev(200, Phase.REST), ev(200, Phase.SEAR_PREHEAT, 550)],
               readings=[meat(50, 80, "manual-meat-2", "manual"), meat(50, 81, "manual-meat-1", "manual")])
    keep_alerts(store, cid, (50, "warn", "same", None))
    log = db.debrief(store, cid)["log"]
    assert [x["kind"] for x in log if x["t"] == at(50)] == ["door", "setpoint", "door", "reading", "reading", "alert"]
    assert [x["probe_id"] for x in log if x["kind"] == "reading"] == ["manual-meat-2", "manual-meat-1"]
    assert [x["phase"] for x in log if x["t"] == at(200) and x["kind"] == "phase"] == ["rest", "sear_preheat"]


def test_the_log_shows_a_retaken_phase_and_not_an_undone_one(store):
    s = CookSession(store, store.create(Roast(9, 9, 19, ribs=4), plan_for(), T0), db.CookEngine(Roast(9, 9, 19, ribs=4), plan_for()))
    s.add_event(Phase.LOW_ROAST, at(0), 250)
    s.add_event(Phase.REST, at(90))
    s.undo()
    for m, phase, sp in ((200, Phase.REST, None), (202, Phase.SEAR_PREHEAT, 550), (210, Phase.SEAR_PREHEAT, 550), (230, Phase.SEAR, None),
                         (232, Phase.SEAR_PREHEAT, 550), (240, Phase.SEAR, None)):
        s.add_event(phase, at(m), sp)
    log = db.debrief(store, s.cid)["log"]
    assert [(x["t"], x["phase"], x["from"]) for x in log if x["kind"] == "phase"] == [
        (at(0), "low_roast", None), (at(200), "rest", "low_roast"), (at(202), "sear_preheat", "rest"),
        (at(210), "sear_preheat", "sear_preheat"), (at(230), "sear", "sear_preheat"), (at(232), "sear_preheat", "sear"),
        (at(240), "sear", "sear_preheat")]
    assert [(x["t"], x["setpoint_f"]) for x in log if x["kind"] == "setpoint"] == [(at(0), 250), (at(202), 550)]   # not the repeats


def silent_temps(store, extra=()):
    """Probe 2 stops at 112 F at minute 40; probe 1 reads 155 at the pull and peaks above 165 in the rest (#579)."""
    return chicken_temps(store, [*[meat(m, 80 + m, "tp08s-2") for m in range(10, 41, 5)], *radio(60, 84, 155), *extra])


def test_a_probe_that_went_silent_below_safe_leaves_reached_safe_unknown(store):
    t = silent_temps(store)
    assert t["reached_safe"] is None and "tp08s-2 last read 120 F" in t["safe_why"] and "went silent" in t["safe_why"]


@pytest.mark.parametrize("extra,settled", [
    ([typed(60, 170)], False),   # before the pull
    ([typed(72, 150)], False),   # in the rest, but too low
    ([typed(72, 166)], True)])   # after its last reading, in the rest, at the safe temperature
def test_only_a_safe_hand_check_in_the_rest_settles_a_silent_probe(store, extra, settled):
    t = silent_temps(store, extra)
    assert (t["reached_safe"] is True) is settled
    assert ("settled it" in (t["safe_why"] or "")) is settled   # a settled one says so (#606)


def test_a_typed_oven_temperature_does_not_settle_a_silent_meat_probe(store):
    """#604"""
    t = silent_temps(store, [oven_typed(72, 300)])
    assert t["reached_safe"] is None and "went silent" in t["safe_why"]


def test_a_settled_silent_probe_is_named_and_poultry_says_to_check_both_spots(store):
    """#605, #606"""
    t = silent_temps(store, [typed(72, 168)])
    assert t["reached_safe"] is True
    assert t["safe_why"].startswith("tp08s-2 went silent at 120 F. A hand check of 168 F at ")
    assert t["safe_why"].endswith(" settled it. A hand check does not say which spot it read, so check both before carving.")


def test_the_debrief_says_if_only_one_spot_of_a_bird_was_checked(store):
    """#647: the results page shows it, in the same words as the live pages"""
    probe2 = [replace(r, probe_id="tp08s-2") for r in radio(60, 84, 155)]
    assert chicken_temps(store, radio(60, 84, 155))["one_spot"] == "one"
    assert chicken_temps(store, [*radio(60, 84, 155), typed(68, 161)])["one_spot"] == "maybe"   # left out, but it was a check
    assert chicken_temps(store, [*radio(60, 84, 155), typed(95, 168)])["one_spot"] == "maybe"   # after Done
    assert silent_temps(store, [typed(72, 168)])["one_spot"] == "maybe"                         # settled by hand (#605)
    for readings, reached in (([*radio(60, 84, 155), *probe2], True), (radio(60, 84, 140), False)):
        t = chicken_temps(store, readings)
        assert (t["reached_safe"], t["one_spot"]) == (reached, None)
    assert silent_temps(store)["one_spot"] is None                                              # not confirmed


def test_a_settled_silent_probe_still_says_that_a_low_check_before_the_pull_was_not_counted(store):
    """#646: the page shows `safe_why` in place of its own line, so the left-out check is in it"""
    t = chicken_temps(store, [*[meat(m, 80 + m, "tp08s-2") for m in range(10, 41, 5)],
                              *[meat(m, 150 + (m - 68) * 1.2, "tp08s-1") for m in range(60, 85)],
                              typed(68, 150), meat(72, 168, "manual-meat-2", "manual")])
    assert t["reached_safe"] is True and t["safe_skipped_f"] == [150]
    assert "settled it." in t["safe_why"] and t["safe_why"].endswith(" The 150°F hand check before the pull was not counted.")


def test_the_unsettled_wording_says_the_check_has_to_be_in_the_rest(store):
    """#606: one typed after done is not in the rest"""
    t = silent_temps(store, [typed(90, 170)])
    assert t["reached_safe"] is None and "entered in the rest after that to settle it" in t["safe_why"]


def test_a_silent_probe_that_was_last_safe_does_not_hold_the_cook_back(store):
    t = chicken_temps(store, [*[meat(m, 166, "tp08s-2") for m in (10, 20)], *radio(60, 84, 155)])
    assert t["reached_safe"] is True
