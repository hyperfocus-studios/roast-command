"""A probe that slips toward the outside must not make the meat look done or safe (#194)."""
import random
from datetime import datetime, timedelta, timezone

import pytest

from roastcmd import debrief as db, spikes
from roastcmd.engine import CookEngine
from roastcmd.models import Phase, PhaseEvent, ProbeRole, Reading, Roast
from roastcmd.profiles import plan_for
from roastcmd.session import CookSession
from roastcmd.spikes import SETTLE_FOR, confirm_note, moved_probes, still_settling
from roastcmd.store import CookStore

T0 = datetime(2026, 12, 20, 16, 0, tzinfo=timezone(timedelta(hours=-8)))


def rd(m, f, pid="tp08s-1", source="rtl_433"):
    return Reading(T0 + timedelta(minutes=m), pid, ProbeRole.MEAT, float(f), source)


def typed(m, f, pid="manual-meat-1"):
    return rd(m, f, pid, "manual")


def moves(*rs):
    return moved_probes(rs)[1]


@pytest.mark.scenario(168)
def test_a_jump_meat_cannot_make_is_a_move():
    m = moves(rd(0, 124), rd(1, 125), rd(2, 148), rd(3, 148))["tp08s-1"]
    assert (m.from_f, m.to_f, m.check) == (125, 148, None)
    # over several 12 s packets, each step small enough for the spike filter
    assert moves(rd(0, 125), rd(.2, 134), rd(.4, 142), rd(.6, 147))
    assert moves(typed(0, 118), typed(10, 149))
    assert moves(rd(0, 132), rd(1, 146.9))      # small, but enough to pass 145 F


@pytest.mark.parametrize("rs", [
    [rd(m, 40 + 2.4 * m) for m in range(50)],                       # a small bird in a very hot oven
    [rd(0, 100), rd(60, 145)],                                      # an hour of radio silence
    [typed(0, 60), typed(20, 105)],                                 # hand checks far apart
    [rd(0, 125), rd(.2, 90), rd(.4, 60)],                           # taken out: only rises count
    [rd(0, 140), rd(1, 80), rd(2, 72), rd(3, 110), rd(4, 142)],     # and put back where it was
])
def test_real_changes_are_not_moves(rs):
    assert moves(*rs) == {}
    assert moved_probes(rs)[0] == rs


def test_put_back_too_shallow_is_a_move():
    assert moves(rd(0, 140), rd(1, 80), rd(2, 72), rd(3, 149))


@pytest.mark.parametrize("after", [
    [127, 128],                       # put back
    [140, 134, 129, 135, 149],        # slipped: the outer meat cools, then heats again
    [250, 200, 150, 120, 80],         # fell out and cools on the counter
])
def test_reading_lower_again_clears_nothing(after):
    trusted, m = moved_probes([rd(0, 125), rd(1, 148), *[rd(2 + i, f) for i, f in enumerate(after)]])
    assert set(m) == {"tp08s-1"} and [r.temp_f for r in trusted] == [125]


def test_what_a_hand_check_does():
    slip = [rd(0, 125), rd(1, 148)]
    assert moves(*slip, typed(2, 147), rd(3, 148)) == {}
    assert moves(*slip, typed(2, 127))["tp08s-1"].check.temp_f == 127
    assert moves(*slip, rd(3, 129), typed(4, 128), rd(5, 129)) == {}     # put back, then checked
    assert moves(*slip, rd(2, 147, "tp08s-2"))["tp08s-1"].check is None   # another probe left in is no check
    assert moves(*slip, typed(30, 148))["tp08s-1"].check                 # too long after the probe's last reading
    # the same typed-in line is not a second thermometer; Meat 2 is
    assert moves(typed(0, 118), typed(10, 149), typed(12, 149))["manual-meat-1"].check is None
    assert moves(typed(0, 118), typed(10, 149), typed(12, 148, "manual-meat-2")) == {}


def test_two_typed_lines_that_both_jumped_settle_each_other():
    m2 = "manual-meat-2"
    assert moves(typed(0, 118), typed(0, 118, m2), typed(10, 149), typed(10, 149, m2)) == {}
    apart = [typed(0, 118), typed(0, 118, m2), typed(10, 149), typed(10, 170, m2)]
    assert set(moves(*apart)) == {"manual-meat-1", m2}
    assert moves(*apart, typed(12, 128), typed(13, 129, m2)) == {}


def pork(tmp_path):
    store, plan = CookStore(tmp_path / "cooks"), plan_for("pork-loin", pull_temp_f=140.0)
    roast = Roast(4.0, 10, 13, start_temp_f=40, bone_in=False, cut="pork_loin")
    cid = store.create(roast, plan, T0)
    s = CookSession(store, cid, CookEngine(roast, plan))
    s.add_event(Phase.LOW_ROAST, T0, 325.0)
    said = []
    s.add_listener(lambda e: said.append((e["level"], e["text"])) if e["type"] == "notice" else None)
    return store, cid, s, said


def slipped(tmp_path, level=125):
    store, cid, s, said = pork(tmp_path)
    for m in range(0, 90):
        s.ingest_reading(rd(m, 40 + m * (level - 40) / 89))
    for m in (90, 91):
        s.ingest_reading(rd(m, 148))
    return store, cid, s, said


def safety(s, m):
    return next(n for n in s.predict(T0 + timedelta(minutes=m)).notes if "NOT SAFE" in n or n.startswith("Reached"))


@pytest.mark.scenario(168)
def test_the_alarm_sounds_and_says_what_to_check(tmp_path):
    _, _, s, said = slipped(tmp_path)
    s.predict(T0 + timedelta(minutes=91))
    s.predict(T0 + timedelta(minutes=91.5))
    alarm, = [t for lv, t in said if lv == "alarm"]
    assert alarm == "Check center with another thermometer before you pull. Probe move suspected."
    assert len([t for lv, t in said if lv == "warn" and "Probe move suspected: " in t]) == 1


@pytest.mark.scenario(168)
def test_not_safe_until_checked(tmp_path):
    store, cid, s, _ = slipped(tmp_path)
    s.add_event(Phase.REST, T0 + timedelta(minutes=92))
    s.ingest_reading(rd(93, 149))
    assert safety(s, 94).startswith("NOT SAFE YET: probe 1 jumped") and "Meat 1" in safety(s, 94)
    # the same after a resume
    assert safety(CookSession(store, cid, store.load_engine(cid)), 94).startswith("NOT SAFE YET: probe 1 jumped")
    s.add_reading("m", 128, T0 + timedelta(minutes=95))
    assert "your hand check read 128 F" in safety(s, 96)
    s.add_reading("m", 146, T0 + timedelta(minutes=110))
    assert safety(s, 111) == "Reached 145 F at the probe."


def test_a_check_that_agrees_makes_it_safe_and_undo_takes_that_back(tmp_path):
    _, _, s, _ = slipped(tmp_path)
    s.add_event(Phase.REST, T0 + timedelta(minutes=92))
    s.ingest_reading(rd(93, 149))
    s.add_reading("m", 147, T0 + timedelta(minutes=94))
    s.ingest_reading(rd(95, 149))
    assert safety(s, 96).startswith("Reached 145 F")
    s.undo()
    assert safety(s, 96).startswith("NOT SAFE YET")


def outcome(tmp_path, readings, pull, slip=True, sear=None):
    """(live safety note, debrief's reached_safe, its safe_why) at the last reading."""
    store, cid, s, _ = slipped(tmp_path) if slip else pork(tmp_path)
    s.eng.plan.sear_min = 8.0 if sear else 0.0
    s.eng.events.append(PhaseEvent(T0 + timedelta(minutes=pull), Phase.REST))
    store.append_event(cid, s.eng.events[-1])
    if sear:
        s.add_event(Phase.SEAR, T0 + timedelta(minutes=sear), 500.0)
    for r in sorted(readings, key=lambda r: r.t):
        s.eng.add_reading(r)
        store.append_reading(cid, r)
    t = db.debrief(store, cid)["temps"]
    return safety(s, (r.t - T0).total_seconds() / 60 + .1), t["reached_safe"], t["safe_why"]


def test_debrief_does_not_count_a_moved_probe(tmp_path):
    note, reached, why = outcome(tmp_path, [rd(93, 149)], 92)
    assert note.startswith("NOT SAFE YET") and reached is None and "may have moved" in why


@pytest.mark.parametrize("fell", [
    [250 - 17 * i for i in range(10)],                    # fell out, cools past 145 F
    [148 - i for i in range(20)] + [129 + i for i in range(21)],     # slipped, cools, back in the oven
])
def test_a_probe_out_of_place_never_makes_it_safe(tmp_path, fell):
    note, reached, _ = outcome(tmp_path, [rd(92.5 + i, f) for i, f in enumerate(fell)], 92)
    assert note.startswith("NOT SAFE YET") and reached is None


def test_a_check_before_the_pull_still_counts_after_it(tmp_path):
    second = [rd(m, 142, "tp08s-2") for m in (91, 91.8)] + [rd(94, 144, "tp08s-2"), rd(97, 146, "tp08s-2")]
    note, reached, _ = outcome(tmp_path, [typed(91.5, 128), *second], 92)
    assert "your hand check read 128 F" in note and reached is False
    note, reached, _ = outcome(tmp_path / "b", [typed(91.5, 128), *second, typed(110, 146), rd(110.2, 146, "tp08s-2")], 92)
    assert note.startswith("Reached 145 F") and reached is True


def test_a_check_under_the_safe_temperature_does_not_clear_a_probe_over_it(tmp_path):
    note, reached, _ = outcome(tmp_path, [typed(91.5, 141), rd(93, 146)], 92)
    assert "your hand check read 141 F" in note and reached is False


@pytest.mark.parametrize("sear", [None, 110])
def test_a_probe_pulled_out_after_145_f_does_not_take_the_result_back(tmp_path, sear):
    rs = [rd(m, 40 + m) for m in range(102)] + [rd(102 + i, 141 + i) for i in range(7)] + [rd(112, 190), rd(113, 230)]
    note, reached, why = outcome(tmp_path, rs, 102, slip=False, sear=sear)
    assert note.startswith("Reached 145 F") and reached is True and why is None


# ------------------------------------------------------------------ slips in small steps (#239)

def run(steps, every, start=60.0, pid="tp08s-1"):
    """Readings `every` minutes apart: one hour near `start`, then `steps`."""
    base = [start] * 5
    return [rd(i * every, f, pid) for i, f in enumerate(base + list(steps))], 5 * every


@pytest.mark.parametrize("steps,every", [
    ([160, 165, 168, 176], 1), ([160, 165, 170, 178], 1), ([160, 165, 169, 180], .5),
    ([160, 165, 168, 174], .2), ([160, 163, 165.5, 168, 171, 180], 1),
    ([150 + 4.5 * i for i in range(6)], .2),
])
def test_a_slip_in_small_steps_is_found_and_dates_from_before_it(steps, every):
    rs, t_first = run(steps, every, start=steps[0])
    m, = moves(*rs).values()
    assert m.began == T0 + timedelta(minutes=t_first)          # the first of the steps, not the last before the jump
    trusted = moved_probes(rs)[0]
    assert max(r.temp_f for r in trusted) == steps[0]            # no reading partway through counts


def test_a_slip_over_uneven_packets_is_found():
    rs = [rd(0, 160), rd(.3, 165), rd(2.2, 172)]
    m, = moves(*rs).values()
    assert m.began == T0


def test_the_slip_in_the_issue_is_found():
    temps = [150.0] * 50 + [154.5, 159.0, 163.5, 168.0, 172.0] + [172.0] * 10
    rs = [Reading(T0 + timedelta(seconds=12 * i), "p", ProbeRole.MEAT, f, "rtl_433") for i, f in enumerate(temps)]
    m, = moved_probes(rs)[1].values()
    assert m.began == T0 + timedelta(seconds=12 * 49)


@pytest.mark.parametrize("rs", [
    [rd(m, 150 + 1.5 * m) for m in range(40)],                                   # warming steadily
    [rd(0, 140), rd(1, 80), rd(2, 72), rd(3, 141), rd(4, 143), rd(5, 146)],      # put back where it was, then warms
    [rd(m, 150 + (2.4 * m if m < 10 else 24)) for m in range(30)],               # warms, then levels off
])
def test_slow_warming_is_not_a_slip(rs):
    assert moves(*rs) == {}


def test_a_reading_partway_through_a_slip_does_not_count_as_safe():
    from roastcmd.spikes import safe_peaks
    rs = [rd(0, 160), rd(1, 165), rd(2, 168), rd(3, 176)]
    trusted, mv = moved_probes(rs)
    peaks, doubt = safe_peaks(rs[:3], mv, 165.0)        # even if 165 and 168 were handed in
    assert peaks == {} and doubt is not None and doubt.to_f == 176
    # a probe that had really reached it before it moved keeps that
    rs = [rd(0, 160), rd(1, 165), rd(2, 165), rd(3, 165), rd(4, 165), rd(5, 190)]
    trusted, mv = moved_probes(rs)
    assert safe_peaks(trusted, mv, 165.0)[0] == {"tp08s-1": 165.0}


@pytest.mark.parametrize("steps,every", [
    ([160, 165, 168, 176], 1), ([160, 165, 170, 178], 1), ([160, 165, 169, 180], .5),
    ([160, 165, 168, 174], .2), ([160, 163, 165.5, 168, 171, 180], 1),
])
def test_a_low_check_before_the_pull_and_a_slip_in_the_rest_is_not_safe(tmp_path, steps, every):
    store = CookStore(tmp_path / "cooks")
    plan = plan_for("roast-chicken", pull_temp_f=160.0)
    roast = Roast(4.0, 10, 13, start_temp_f=40, bone_in=True, cut="chicken")
    cid = store.create(roast, plan, T0)
    s = CookSession(store, cid, CookEngine(roast, plan))
    s.add_event(Phase.LOW_ROAST, T0, 400.0)
    for m in range(0, 60):
        s.ingest_reading(rd(m, 40 + m * 120 / 59))
    s.add_reading("m", 158, T0 + timedelta(minutes=60.5))
    s.add_event(Phase.REST, T0 + timedelta(minutes=61))
    for i, f in enumerate(steps):
        s.ingest_reading(rd(61.5 + i * every, f))
    end = (61.5 + (len(steps) - 1) * every) + .1
    note = next(n for n in s.predict(T0 + timedelta(minutes=end)).notes if "NOT SAFE" in n or n.startswith("Reached"))
    assert note.startswith("NOT SAFE YET"), note
    assert db.debrief(store, cid)["temps"]["reached_safe"] is not True


@pytest.mark.parametrize("temps", [(138, 147), (147, 138)])
def test_a_hand_check_that_rose_too_fast_does_not_replace_the_low_one(temps):
    from roastcmd.spikes import safe_peaks
    trusted, mv = moved_probes([typed(i, f) for i, f in enumerate(temps)])
    assert safe_peaks(trusted, mv, 145.0)[0] == {"manual-meat-1": 138.0}


def test_a_hand_check_that_is_old_enough_replaces_the_low_one():
    from roastcmd.spikes import safe_peaks
    trusted, mv = moved_probes([typed(0, 138), typed(11, 147)])
    assert safe_peaks(trusted, mv, 145.0)[0] == {"manual-meat-1": 147.0}
    trusted, mv = moved_probes([typed(0, 138), typed(8, 147)])
    assert safe_peaks(trusted, mv, 145.0)[0] == {"manual-meat-1": 138.0}


def test_checking_again_every_few_minutes_clears_when_the_meat_warms_that_slowly():
    from roastcmd.spikes import safe_peaks
    trusted, mv = moved_probes([typed(4 * i, 138 + 4 * i) for i in range(7)])   # 138 F up to 162 F, 1 F a minute
    assert safe_peaks(trusted, mv, 145.0)[0] == {"manual-meat-1": 162.0}


def test_a_cooling_roast_counts_the_lower_reading():
    from roastcmd.spikes import safe_peaks
    trusted, mv = moved_probes([typed(0, 147), typed(5, 141), typed(8, 146)])
    held = {}
    assert safe_peaks(trusted, mv, 145.0, held)[0] == {"manual-meat-1": 141.0}
    assert [r.temp_f for r in held["manual-meat-1"][1]] == [146.0]


# ------------------------------------------------------------------ the cook confirms the position (#455)

P1 = "tp08s-1"


def at(m):
    return T0 + timedelta(minutes=m)


class Clock:
    speed = 1.0

    def __init__(self, m=0.0):
        self.m = m

    def now(self):
        return at(self.m)


def test_a_confirmed_probe_is_trusted_from_then_on_only():
    rs = [rd(0, 125), rd(1, 148), rd(2, 147), rd(3, 146), rd(4, 146)]
    trusted, m = moved_probes(rs, [(at(2.5), P1)])
    assert m == {} and [r.temp_f for r in trusted] == [125, 146, 146]      # 148 and 147 stay out
    assert moved_probes(rs, [(at(0.5), P1)])[1] and moved_probes(rs, [(at(2.5), "tp08s-2")])[1]   # before the jump; another probe
    trusted, m = moved_probes(rs[:2], [(at(1), P1)])                       # no reading since
    assert m == {} and [r.temp_f for r in trusted] == [125]


def test_a_jump_after_the_confirmation_is_a_new_one_from_the_confirmed_level():
    ok = [(at(2.5), P1)]
    assert moved_probes([rd(0, 125), rd(1, 148), rd(2, 148), rd(3, 150)], ok)[1] == {}      # not compared with 125
    m = moved_probes([rd(0, 125), rd(1, 148), rd(2, 148), rd(3, 149), rd(4, 165)], ok)[1][P1]
    assert (m.from_f, m.to_f, m.t) == (149, 165, at(4))
    # back at 127 and confirmed, also when the falling readings come only after it: a slip up to the old jump counts
    for back in ([148, 127, 127], [148, 148, 140, 131, 127, 127]):
        rs = [rd(0, 125), *[rd(1 + i / 2, f) for i, f in enumerate(back)], rd(6, 128), rd(7, 147)]
        m = moved_probes(rs, [(at(1.7), P1)])[1][P1]
        assert (m.from_f, m.to_f) == (128, 147)
    # and it can be confirmed again
    assert moved_probes(rs, [(at(1.7), P1), (at(7.5), P1)])[1] == {}


def test_a_slip_in_small_steps_can_be_confirmed_and_found_again():
    steps, start = [160, 165, 168, 176], 5
    rs = [*[rd(i, 160) for i in range(start)], *[rd(start + i, f) for i, f in enumerate(steps)], rd(10, 176)]
    trusted, m = moved_probes(rs, [(at(9), P1)])
    assert m == {} and [r.temp_f for r in trusted if r.t > at(start)] == [176]    # 165 and 168 were partway: still out
    more = [rd(11, 176), rd(12, 181), rd(13, 185), rd(14, 193)]
    m = moved_probes([*rs, *more], [(at(9), P1)])[1][P1]
    assert m.began == at(11)


OUT = [rd(0, 101.5), rd(.5, 102), rd(1, 125), rd(1.5, 95), rd(2, 80)]      # jumped, then taken out
BACK = [(at(2.1), P1)]                                                     # put back and confirmed


def after_confirming(*temps, every=.5):
    return [*OUT, *[rd(2 + every * (i + 1), f) for i, f in enumerate(temps)]]


@pytest.mark.parametrize("climb", [[90, 98, 102, 103], [84, 102.5, 103], [76, 74, 95, 103, 103.5]])
def test_a_confirmed_probe_may_climb_back_to_where_it_was(climb):          # #467
    rs = after_confirming(*climb, *[103.5 + i / 5 for i in range(12)])     # and on past the settling time
    trusted, m = moved_probes(rs, BACK)
    assert m == {} and trusted == [*OUT[:2], *rs[len(OUT):]]
    assert moved_probes(rs)[1][P1].t == at(1)                              # unconfirmed: still in doubt


def test_a_climb_past_where_it_was_warns_also_while_it_settles():
    for climb in ([90, 98, 102, 125], [90, 109], [90, 98, 102, 107, 113]):
        rs = after_confirming(*climb)
        trusted, m = moved_probes(rs, BACK)
        assert m[P1].to_f == climb[-1] and trusted[-1].temp_f <= 107
    # no reading at the earlier level on the way: the slip is still one from there, not from the reading above it
    for climb, every in (([90, 106, 111, 111, 111], .5), ([90, 106.9, 112.3, 112.3, 112.4], .2)):
        trusted, m = moved_probes(after_confirming(*climb, every=every), BACK)
        assert (m[P1].from_f, m[P1].to_f) == (102, climb[2]) and trusted[-1].temp_f == 90
    assert moved_probes(after_confirming(90, 105, 105.5, 106, 106.5, 107, 107.5), BACK)[1] == {}


def test_a_slip_after_the_settling_time_warns_up_to_the_earlier_level_too():
    # it settled at 90, colder than before
    rs = after_confirming(85, 90, 90, 90, 90, 90, 102)
    m = moved_probes(rs, BACK)[1][P1]
    assert (m.from_f, m.to_f, m.t) == (90, 102, at(5.5))
    assert moved_probes(after_confirming(90, 98, 102, 102, 102, 125), BACK)[1][P1].from_f == 102


def test_the_settling_time_runs_from_the_confirmation():
    late = [rd(2 + i / 2, 80) for i in range(1, 5)]                        # still out until 4 min
    climb = [rd(4.5, 98), rd(5, 102)]
    assert moved_probes([*OUT, *late, *climb], BACK)[1]
    assert moved_probes([*OUT, *late, *climb], [(at(4.1), P1)])[1] == {}


def test_taken_out_again_while_it_settles_and_put_back_later():
    rs = after_confirming(98, 102, 85, 80, 102)                            # the last one is past the settling time
    assert rs[-1].t - BACK[0][0] > SETTLE_FOR and moved_probes(rs, BACK)[1] == {}


def test_a_jump_while_it_settles_can_be_confirmed_and_climb_back_too():
    rs = after_confirming(90, 125, 80, 98, 102)
    assert moved_probes(rs, BACK)[1]
    assert moved_probes(rs, [*BACK, (at(3.6), P1)])[1] == {}               # up to 102, not only to the 90 before this jump


@pytest.mark.parametrize("temps, settling", [
    ([], True), ([90], True), ([90, 98], True), ([90, 98, 102, 103], False),   # 1 F in half a minute is meat heating
    ([76], True), ([80.2, 76], True),                                      # a rise of noise first, then still cooling
    ([90, 98, 98.2], False), ([80, 80, 80, 80, 98], False),                # the last: past the settling time
])
def test_a_tip_that_still_changes_fast_is_still_settling(temps, settling):
    assert still_settling(after_confirming(*temps), P1, BACK) is settling


def test_only_the_named_probe_is_confirmed_and_typed_in_lines_too():
    rs = [rd(0, 125), rd(0, 125, "tp08s-2"), rd(1, 148), rd(1, 160, "tp08s-2")]
    assert set(moved_probes(rs, [(at(2), P1)])[1]) == {"tp08s-2"}
    typed_in = [typed(0, 118), typed(10, 149)]
    assert moved_probes(typed_in, [(at(11), "manual-meat-1")])[1] == {}
    assert moved_probes([*typed_in, typed(20, 190)], [(at(11), "manual-meat-1")])[1]


def test_reading_lower_after_a_second_jump_still_clears_nothing():
    rs = [rd(0, 125), rd(1, 148), rd(3, 149), rd(4, 175), rd(5, 149), rd(6, 149)]
    assert set(moved_probes(rs, [(at(2), P1)])[1]) == {P1}


def confirmed(tmp_path, pull=None):
    store, cid, s, said = slipped(tmp_path)
    s.clock = Clock(91)
    if pull:
        s.add_event(Phase.REST, at(pull))
        s.clock.m = pull + 1
    s.confirm_probe(P1)
    return store, cid, s, said


def test_after_the_confirmation_the_pull_alarm_is_the_normal_one(tmp_path):
    store, cid, s, said = slipped(tmp_path)
    s.clock = Clock(91)
    s.predict(at(91))
    s.silence_alarm(next(a.id for a in s.pull_alarms.values()))    # silencing "Time to pull?" must not silence the real one
    said.clear()
    assert s.confirm_probe(P1) == "Correct probe position confirmed: probe 1 at 5:31 PM. Recalculating forecast for this position."
    assert said == [("info", "Correct probe position confirmed: probe 1 at 5:31 PM. Recalculating forecast for this position.")]
    s.clock.m = 92
    s.ingest_reading(rd(92, 148))
    p = s.predict(at(92))
    alarm, = [t for lv, t in said if lv == "alarm"]
    assert alarm.startswith("Pull roast now") and "move" not in alarm
    assert p.fitted_params["pull_due"]["doubt"] is False and any(n.startswith("PULL NOW") for n in p.notes)
    assert store.load(cid)[3][-1].note == "probe_confirmed tp08s-1" and s.eng.phase_at(at(92)) == Phase.LOW_ROAST
    # a new jump warns again
    for m in (93, 94):
        s.ingest_reading(rd(m, 165))
    s.predict(at(94))
    assert len([t for lv, t in said if lv == "warn" and "Probe move suspected" in t]) == 1


def pull_doubt(s, m):
    s.clock.m = m
    due = s.predict(at(m)).fitted_params.get("pull_due")
    return due and due["doubt"]


@pytest.mark.parametrize("after", [
    [127, 127, 128],                     # put back: the spike filter holds the first low reading
    [147, 145, 143, 141, 138, 134],      # the tip cools slowly, and is over the 140 F pull temperature for a while
])
def test_a_reading_from_the_wrong_spot_never_says_pull_after_a_confirmation(tmp_path, after):
    _, _, s, said = slipped(tmp_path)
    s.clock = Clock(91)
    s.predict(at(91))
    said.clear()
    s.clock.m = 91.1
    s.confirm_probe(P1)
    assert pull_doubt(s, 91.1) is True      # no reading since
    for i, f in enumerate(after):
        s.ingest_reading(rd(91.2 + i / 5, f))
        assert pull_doubt(s, 91.2 + i / 5) is not False, f
    assert pull_doubt(s, 93) is None and not [t for lv, t in said if t.startswith("Pull roast now")]


def test_a_probe_still_climbing_back_does_not_say_pull_yet(tmp_path):    # #467
    _, _, s, said = slipped(tmp_path, level=139)
    s.clock = Clock(91)
    for m, f in ((91.2, 100), (91.4, 98)):      # out
        s.ingest_reading(rd(m, f))
    s.predict(at(91.4))
    said.clear()
    s.clock.m = 91.5
    s.confirm_probe(P1)
    for m, f in ((91.6, 125), (91.8, 136), (92, 141)):
        s.ingest_reading(rd(m, f))
        assert pull_doubt(s, m) is not False, f
    # the pull may be due, so its alarm asks for a check; the warning itself does not come back
    assert [(lv, t) for lv, t in said if lv in ("alarm", "warn")] == [
        ("alarm", "Check center with another thermometer before you pull. Probe move suspected.")]
    s.ingest_reading(rd(92.2, 141.2))
    assert pull_doubt(s, 92.2) is False         # it holds, over the 140 F pull temperature


def test_a_confirmed_probe_that_reads_steady_or_is_checked_by_hand_says_pull(tmp_path):
    _, _, s, _ = slipped(tmp_path)
    s.clock = Clock(91.1)
    s.confirm_probe(P1)
    assert pull_doubt(s, 91.1) is True
    s.add_reading("m", 148, at(91.15))
    assert pull_doubt(s, 91.15) is False
    s.undo()
    s.ingest_reading(rd(91.3, 147.6))
    assert pull_doubt(s, 91.3) is False


def test_the_real_alarm_sounds_when_a_cooler_probe_in_doubt_has_gone_silent(tmp_path):
    _, _, s, said = pork(tmp_path)
    for m in range(90):
        s.ingest_reading(rd(m, 40 + m * 85 / 89))
        s.ingest_reading(rd(m, 40 + m * 85 / 89, "tp08s-2"))
    for m in (90, 91):
        s.ingest_reading(rd(m, 148))
        s.ingest_reading(rd(m, 146, "tp08s-2"))
    for m in range(92, 115):
        s.ingest_reading(rd(m, 148 + (m - 91) / 2))
    s.clock = Clock(114)
    s.predict(at(114))
    assert s.prediction.fitted_params["pull_due"]["doubt"]
    for a in list(s.pull_alarms.values()):
        s.silence_alarm(a.id)
    said.clear()
    s.confirm_probe(P1)
    s.ingest_reading(rd(115, 160))
    assert pull_doubt(s, 115) is False
    assert [t for lv, t in said if lv == "alarm" and t.startswith("Pull roast now")]


def test_a_confirmed_probe_never_says_carve_now_for_pork(tmp_path):
    _, _, s, _ = pork(tmp_path)
    s.eng.plan.serve_temp_f, s.eng.plan.sear_min = 146.0, 0.0      # "carve now" is only for a cook with no sear
    for m in range(102):
        s.ingest_reading(rd(m, 40 + m))
    s.add_event(Phase.REST, at(102))
    for m in range(102, 109):       # safe before the jump, so the safe note does not hold it back
        s.ingest_reading(rd(m, 141 + m - 102))
    assert s.predict(at(108)).fitted_params["at_serve_temp"] is False     # not at it for long enough yet
    for m in range(109, 125):
        s.ingest_reading(rd(m, 170))
        if m == 110:
            s.clock = Clock(110)
            s.confirm_probe(P1)
    p = s.predict(at(124))
    assert any(n.startswith("Reached 145 F") for n in p.notes)
    assert not p.fitted_params["at_serve_temp"] and not any("carve now" in n for n in p.notes)


def test_undo_takes_the_confirmation_back_and_a_resume_keeps_it(tmp_path):
    store, cid, s, _ = confirmed(tmp_path)
    assert store.load_engine(cid).probe_moves()[1] == {}
    assert "confirmed position of probe 1" in s.undo()
    assert set(s.eng.probe_moves()[1]) == set(store.load_engine(cid).probe_moves()[1]) == {P1}
    s.confirm_probe(P1)
    with pytest.raises(ValueError, match="not in doubt"):
        s.confirm_probe(P1)
    with pytest.raises(ValueError, match="not in doubt"):
        s.confirm_probe("tp08s-2")


def test_it_survives_an_export_and_import(tmp_path):
    from roastcmd.archive import export_cook, import_cook
    store, cid, _, _ = confirmed(tmp_path)
    other = CookStore(tmp_path / "other")
    new = import_cook(other, export_cook(store, cid)).cook_id
    assert other.load_engine(new).probe_moves()[1] == {} and other.load_engine(new).unchecked_moves()[1]


@pytest.mark.parametrize("pull", [None, 92])      # confirmed in the oven, and in the rest
def test_a_confirmation_never_makes_it_safe(tmp_path, pull):
    store, cid, s, _ = confirmed(tmp_path, pull)
    if not pull:
        s.add_event(Phase.REST, at(92))
    for m in range(94, 110):
        s.ingest_reading(rd(m, 150))
    note = safety(s, 110)
    assert note.startswith("NOT SAFE YET: probe 1 jumped") and "position confirmed" in note and "Meat 1" in note
    assert "may have moved" not in note
    t = db.debrief(store, cid)["temps"]
    assert t["reached_safe"] is None and "position was confirmed" in t["safe_why"]
    # another thermometer that disagrees decides; one that agrees makes the probe count
    s.add_reading("m", 128, at(111))
    assert "your hand check read 128 F" in safety(s, 112) and db.debrief(store, cid)["temps"]["reached_safe"] is False
    s.undo()
    s.add_reading("m", 149, at(110.5))
    s.ingest_reading(rd(111, 150))
    assert safety(s, 112).startswith("Reached 145 F") and db.debrief(store, cid)["temps"]["reached_safe"] is True


def test_safe_before_the_jump_stays_safe_with_a_confirmation(tmp_path):
    store, cid, s, _ = pork(tmp_path)
    for m in range(102):
        s.ingest_reading(rd(m, 40 + m))
    s.add_event(Phase.REST, at(102))
    for m, f in [(102 + i, 141 + i) for i in range(7)] + [(112, 190), (113, 190)]:
        s.ingest_reading(rd(m, f))
    s.clock = Clock(113)
    s.confirm_probe(P1)
    assert safety(s, 114).startswith("Reached 145 F") and db.debrief(store, cid)["temps"]["reached_safe"] is True


def test_a_confirmation_starts_no_phase(tmp_path):
    store, cid, s, _ = slipped(tmp_path)
    s.clock = Clock(91)
    s.confirm_probe(P1)
    s.add_event(Phase.REST, at(92))
    s.ingest_reading(rd(93, 149))
    s.ingest_reading(rd(94, 175))
    s.ingest_reading(rd(94.2, 175))
    s.clock.m = 95
    s.confirm_probe(P1)
    assert s.eng.phase_start(Phase.REST) == at(92) and s.eng.phase_start(Phase.LOW_ROAST) == T0
    s.add_event(Phase.DONE, at(120))
    s.clock.m = 121
    assert s.probes_in_doubt() == {}


# ------------------------------------------------------------------ the forecast leaves out a confirmed slip (#466)

P2 = "tp08s-2"


def meat_at(m):
    return 40 + 60 * m / 90


def cooking(tmp_path, *slips, until=100, pids=(P1,), every=1.0, back=lambda m: 0.0):
    """A session read up to `until`; P1 reads 22 F too high for start < m <= end of each slip. `back`: added after it."""
    store, cid, s, _ = pork(tmp_path)
    for m in (i * every for i in range(int(until / every) + 1)):
        for pid in pids:
            off = 0.0
            if pid == P1:
                off = 22 if any(a < m <= b for a, b in slips) else back(m)
            s.eng.add_reading(rd(m, meat_at(m) + off, pid))
    return store, cid, s


def confirm(s, m, pid=P1):
    s.add_event(Phase.LOW_ROAST, at(m), note=confirm_note(pid))


def skipped(s, m, pid=P1):
    """Minutes of the readings that the forecast leaves out."""
    rs = [r for r in s.eng.readings if r.t <= at(m)]
    kept = s.eng._without_slips(rs, at(m))
    assert all(r in kept for r in rs if r.probe_id != pid)
    return [(r.t - T0).total_seconds() / 60 for r in rs if r not in kept]


def fit(eng, m):
    p = eng.predict(at(m))
    return p.pull_time, p.fitted_params["radius_mult"], p.fitted_params["n_points"], p.fitted_params["chi2_red"]


def test_a_confirmed_slip_is_left_out_of_the_forecast_only(tmp_path):
    _, _, s = cooking(tmp_path, (60, 70), pids=(P1, P2))
    readings, unchecked = list(s.eng.readings), s.eng.unchecked_moves(at(100))
    assert skipped(s, 100) == []                              # in doubt, but not confirmed
    confirm(s, 70.5)
    assert skipped(s, 100) == [*range(61, 71), 71, 72]        # the slip and the two minutes of settling
    assert s.eng.readings == readings and s.eng.unchecked_moves(at(100)) == unchecked and unchecked[1]


def test_the_forecast_after_a_confirmed_slip_is_the_one_without_it(tmp_path):
    _, _, clean = cooking(tmp_path / "clean", until=74, every=.25)
    _, _, s = cooking(tmp_path / "slip", (60, 70), until=74, every=.25)
    want = clean.eng.predict(at(74)).pull_time

    def off(s):
        return abs((s.eng.predict(at(74)).pull_time - want).total_seconds()) / 60
    before = off(s)
    confirm(s, 70.1)
    assert off(s) < 2 < 4 < before


def test_the_straight_line_near_the_pull_leaves_the_slip_out_too(tmp_path, monkeypatch):
    _, _, s = cooking(tmp_path, (125, 130), until=134, every=.25)     # reads 129 F of 140 F at the end
    confirm(s, 130.1)
    seen = []
    for name in ("_nowcast_shift", "_near_shift"):
        monkeypatch.setattr(s.eng, name, lambda rs, *a: seen.append(rs) or 0.0)
    s.eng.predict(at(134))
    assert len(seen) == 2
    for rs in seen:
        assert max(r.temp_f for r in rs) <= meat_at(134) and not [r for r in rs if at(125) < r.t <= at(132.1)]


def test_a_tip_put_back_cold_does_not_pull_the_forecast_off(tmp_path):
    _, _, clean = cooking(tmp_path / "clean", until=74, every=.25)
    _, _, s = cooking(tmp_path / "cold", (60, 70), until=74, every=.25,
                      back=lambda m: -30 * 2.72 ** ((70 - m) / .5) if m > 70 else 0.0)
    confirm(s, 70.1)
    for m in (71, 72, 74):
        a, b = s.eng.predict(at(m)).pull_time, clean.eng.predict(at(m)).pull_time
        assert abs((a - b).total_seconds()) < 180, m   # 520 to 1170 with the settling readings left in


def test_a_typed_in_reading_just_after_the_confirmation_counts(tmp_path):
    _, _, s, _ = pork(tmp_path)
    for m, f in ((0, 40), (30, 60), (60, 80), (75, 125), (77, 91), (90, 100)):
        s.eng.add_reading(typed(m, f))
    confirm(s, 76, "manual-meat-1")
    assert skipped(s, 90, "manual-meat-1") == [75]


def test_undo_puts_the_slip_back_and_a_resume_gives_the_same_forecast(tmp_path):
    store, cid, s, _ = pork(tmp_path)
    for m in range(0, 81):
        s.ingest_reading(rd(m, meat_at(m) + (22 if 60 < m <= 70 else 0)))
        if m % 20 == 0:
            s.predict(at(m))
    before = fit(store.load_engine(cid), 80)
    s.clock = Clock(80)
    s.confirm_probe(P1)
    live, resumed = fit(s.eng, 80), fit(store.load_engine(cid), 80)
    assert abs((live[0] - resumed[0]).total_seconds()) < 6 and live[1:] == pytest.approx(resumed[1:], abs=.01)
    assert live[2] < before[2]
    s.undo()
    undone = fit(s.eng, 80)
    assert skipped(s, 80) == [] and undone == fit(store.load_engine(cid), 80) == before


def test_two_confirmed_slips_are_both_left_out(tmp_path):
    _, _, s = cooking(tmp_path, (40, 45), (60, 70))
    confirm(s, 45.5)
    assert skipped(s, 100) == [*range(41, 48)]                # the second one is not confirmed yet
    assert set(s.eng.probe_moves(at(100))[1]) == {P1}
    confirm(s, 70.5)
    assert skipped(s, 100) == [*range(41, 48), *range(61, 73)]
    assert skipped(s, 65) == [*range(41, 48)]                 # as it was then


def test_a_probe_confirmed_where_it_now_sits_keeps_its_readings(tmp_path):
    _, _, s = cooking(tmp_path, (60, 100))                    # it stays 22 F higher
    before = s.eng.predict(at(85)).pull_time
    confirm(s, 80)
    assert skipped(s, 100) == [81, 82]                        # only the two minutes of settling
    assert abs((s.eng.predict(at(85)).pull_time - before).total_seconds()) < 180


@pytest.mark.parametrize("left, out", [(6, True), (16, False)])
def test_a_probe_that_goes_part_of_the_way_back_counts_as_where_it_is_closest_to(tmp_path, left, out):
    _, _, s = cooking(tmp_path, (60, 70), back=lambda m: left if m > 70 else 0.0)
    confirm(s, 70.5)
    assert (61 in skipped(s, 100)) is out


def test_a_long_slip_is_left_out_though_the_meat_is_hotter_when_the_probe_goes_back(tmp_path):
    _, _, s = cooking(tmp_path, (20, 75))                     # back at 91 F, from 53 F when it slipped
    confirm(s, 75.5)
    assert skipped(s, 100) == [*range(21, 78)]


def test_a_confirmation_with_no_slip_before_it_leaves_nothing_out(tmp_path):
    _, _, s = cooking(tmp_path, (60, 70))
    confirm(s, 50)
    assert skipped(s, 100) == []
    confirm(s, 70.5, P2)                                      # another probe's
    assert skipped(s, 100) == []


def test_a_slip_that_a_hand_check_cleared_stays_in_the_forecast(tmp_path):
    _, _, s = cooking(tmp_path, (60, 100))
    s.eng.add_reading(typed(65, meat_at(65) + 22))
    confirm(s, 80)
    assert skipped(s, 100) == []


def test_a_probe_with_almost_or_no_readings_left_does_not_break_the_forecast(tmp_path, monkeypatch):
    _, _, s = cooking(tmp_path, (0, 10), until=11)            # slipped straight after the first reading
    confirm(s, 10.5)
    assert skipped(s, 11) == [*range(1, 12)]
    p = s.eng.predict(at(11))
    assert p.pull_time and p.fitted_params["n_points"] == 1
    # a slip always starts after a good reading, so none left cannot come from the filter; the fit takes it anyway
    monkeypatch.setattr(s.eng, "_without_slips", lambda rs, now: [])
    p = s.eng.predict(at(11))
    assert p.pull_time and p.fitted_params["n_points"] == 0


def test_the_rest_forecast_leaves_the_slip_out(tmp_path):
    _, _, clean = cooking(tmp_path / "clean")
    _, _, s = cooking(tmp_path / "slip", (60, 70))

    def off():      # the fitted temperature at the pull, against the same cook without the slip
        return abs(s.eng._rest_model(at(100))[1] - clean.eng._rest_model(at(100))[1])
    before = off()
    confirm(s, 70.5)
    assert off() < before / 2


# ------------------------------------------------------------------ the quick search gives the slow rule's answer (#614)

COOKS = 150


def slow_move(seen, r):
    """The rule of `spikes._move` written out plainly: for each reading, search for the warmest one up to it."""
    old = [x for x in seen if r.t - x.t <= spikes.SAME_SPOT_FOR] or seen[-1:]
    for x in reversed([x for x in old if r.t - x.t <= spikes.MOVED_WINDOW] or old[-1:]):
        where_it_was = max(y.temp_f for y in old if y.t <= x.t)
        if r.temp_f <= where_it_was + spikes.SAME_SPOT_F:
            continue
        gap = max((r.t - x.t).total_seconds() / 60.0, 0.0)
        if r.source == "manual":
            limit = max(spikes.MOVED_F[True], spikes.MEAT_F_PER_MIN * gap)
        else:
            limit = spikes.MOVED_F[False] + spikes.MEAT_F_PER_MIN * gap
        if r.temp_f - x.temp_f > limit:
            return spikes.ProbeMove(r.probe_id, r.t, x.temp_f, r.temp_f, gap, spikes._began(old, x))
    return None


def random_cook(rng):
    """(readings, confirmations): several lines that warm up, slip at once or slowly, come out and go back, with hand
    checks, equal times, gaps and sometimes a few readings out of order."""
    rs, confirmed = [], []
    end = rng.uniform(20, 90)
    for pid in ["tp08s-1", "tp08s-2", "manual-meat-1", "manual-meat-2"][rng.randrange(3):]:
        by_hand = pid.startswith("manual")
        every = rng.choice([3, 8, 20] if by_hand else [.2, .2, .5, 1, 4])
        m, level, off, drift = rng.uniform(0, 5), rng.uniform(40, 130), 0.0, 0.0
        while m < end:
            if rng.random() < .04:      # a jump, out of the meat, a slow slip, or back where it was
                off, drift = rng.choice([(rng.uniform(4, 40), 0.0), (-rng.uniform(5, 50), 0.0),
                                         (off, rng.uniform(.3, 6)), (0.0, 0.0)])
            off += drift
            drift = 0.0 if off > 30 else drift
            rs.append(rd(m, round(level + m * .4 + off + rng.uniform(-.5, .5), 1), pid, "manual" if by_hand else "rtl_433"))
            if rng.random() < .03:
                confirmed.append((rs[-1].t + timedelta(minutes=rng.choice([0, .1, 1])), pid))
            m += rng.choice([0, every, every, every, every, 1.5 * every, 40 if rng.random() < .03 else every])
    rs.sort(key=lambda r: r.t)
    if rng.random() < .3:
        for _ in range(5):
            i, j = rng.randrange(len(rs)), rng.randrange(len(rs))
            rs[i], rs[j] = rs[j], rs[i]
    return rs, sorted(confirmed)


def test_the_quick_search_finds_the_same_moves_as_the_slow_rule(monkeypatch):
    rng = random.Random(614)
    quick_move, found, confirmed_slips = spikes._move, 0, 0

    def answer(move, rs, confirmed):
        monkeypatch.setattr(spikes, "_move", move)
        slips = []
        return *moved_probes(rs, confirmed, slips), slips

    for n in range(COOKS):
        rs, confirmed = random_cook(rng)
        for c in (confirmed, []):
            want = answer(slow_move, rs, c)
            assert answer(quick_move, rs, c) == want, f"cook {n}"
            found += len(want[1])
            confirmed_slips += len(want[2])
    assert found > COOKS / 2 and confirmed_slips > COOKS / 4        # the cooks do hold what this is about


@pytest.mark.parametrize("rs", [
    [rd(0, 125), rd(1, 140), rd(1, 120), rd(1.2, 143)],         # equal times: the 140 counts for the 120 too
    [rd(0, 125), rd(1, 120), rd(1, 140), rd(1.2, 143)],
    [rd(0, 125), rd(2, 140), rd(1, 120), rd(2.2, 143)],         # out of order: a later 140 does not count for the 120
    [rd(0, 140), rd(45, 100), rd(90, 148)],                     # nothing recent: only the last reading is compared with
    [rd(0, 60), rd(31, 160)],                                   # too fast even for a gap that long
    [typed(0, 140), typed(1, 100), typed(12, 143), typed(13, 170)],
    [rd(0, float("nan")), rd(1, 100), rd(1.2, 130)],            # a value that is not a number changes nothing
])
def test_the_quick_search_with_ties_order_and_gaps(rs):
    for i in range(1, len(rs)):
        assert spikes._move(rs[:i], rs[i]) == slow_move(rs[:i], rs[i])


# #679: a low hand check after a line jumped must not be dropped with the jump
JUMP_COOKS = {"chicken": ("roast-chicken", 165, 140, 175), "pork": ("pork-loin", 145, 120, 155)}


def jumped_line(tmp_path, cut, extra=(), check=True, early=True, pull=70):
    """A radio probe at the safe temperature, typed Meat 1 jumping 35 F, Meat 2 at the safe temperature, then `extra`."""
    prof, safe, low, high = JUMP_COOKS[cut]
    store, cid, s, _ = cook_for(tmp_path, prof, "chicken" if cut == "chicken" else "pork_loin")
    s.eng.events.append(PhaseEvent(T0 + timedelta(minutes=pull), Phase.REST))
    store.append_event(cid, s.eng.events[-1])
    rs = [rd(m, 40 + m * (safe - 10 - 40) / 60) for m in range(60)]
    rs += [rd(m, safe - 10 + .5 * (m - 60)) for m in range(60, 85)]
    rs += ([typed(63, low)] if early else []) + [typed(68, high)]
    rs += [typed(78, safe, "manual-meat-2")] if check else []
    for r in sorted([*rs, *extra], key=lambda r: r.t):
        s.eng.add_reading(r)
        store.append_reading(cid, r)
    last = max(r.t for r in (*rs, *extra))
    note = next(n for n in s.predict(last + timedelta(minutes=.1)).notes if "NOT SAFE" in n or n.startswith("Reached"))
    t = db.debrief(store, cid)["temps"]
    return note, t["reached_safe"], t["safe_why"]


def cook_for(tmp_path, profile, cut):
    store, plan = CookStore(tmp_path / "cooks"), plan_for(profile)
    roast = Roast(4.0, 10, 13, start_temp_f=40, bone_in=False, cut=cut)
    cid = store.create(roast, plan, T0)
    s = CookSession(store, cid, CookEngine(roast, plan))
    s.add_event(Phase.LOW_ROAST, T0, 325.0)
    return store, cid, s, []


@pytest.mark.parametrize("cut", ["chicken", "pork"])
def test_a_low_check_after_the_jump_keeps_it_not_safe(tmp_path, cut):       # #679
    _, safe, low, _ = JUMP_COOKS[cut]
    note, reached, why = jumped_line(tmp_path, cut, [typed(79, low)])
    assert note.startswith(f"NOT SAFE YET: your hand check read {low} F") and "Meat 1" in note
    assert reached is False and f"Meat 1 read {low} F" in why


@pytest.mark.parametrize("cut", ["chicken", "pork"])
def test_a_low_check_after_the_jump_counts_without_the_check_before_it(tmp_path, cut):
    _, _, low, _ = JUMP_COOKS[cut]
    note, reached, _ = jumped_line(tmp_path, cut, [typed(79, low)], early=False)
    assert note.startswith("NOT SAFE YET: your hand check read") and reached is False


@pytest.mark.parametrize("cut", ["chicken", "pork"])
def test_the_low_check_before_the_jump_alone_stays_dropped(tmp_path, cut):
    note, reached, _ = jumped_line(tmp_path, cut)
    assert note.startswith("Reached") and reached is True


@pytest.mark.parametrize("cut", ["chicken", "pork"])
def test_a_later_check_at_the_safe_temperature_after_the_low_one_clears_it(tmp_path, cut):
    _, safe, low, _ = JUMP_COOKS[cut]
    note, reached, _ = jumped_line(tmp_path, cut, [typed(79, low), typed(115, safe + 1)])   # well over HAND_OLD later
    assert note.startswith("Reached") and reached is True
    note, reached, _ = jumped_line(tmp_path / "b", cut, [typed(79, low), typed(82, safe + 1)])   # too fast a rise to trust
    assert note.startswith("NOT SAFE YET") and reached is False
