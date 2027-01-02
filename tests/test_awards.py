"""Ranks and trophies: the rules in roastcmd/awards.py and GET /api/awards."""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from fastapi.testclient import TestClient

from roastcmd import awards, timed_notes
from roastcmd.server.app import Hub, create_app
from roastcmd.store import CookStore

TODAY = date(2026, 12, 22)


def cook(i: int, day: str = "2026-12-01", **kw) -> dict:
    y, m, d = map(int, day.split("-"))
    start = datetime(y, m, d, 11, 0, tzinfo=timezone.utc)
    f = {"id": f"c{i:03d}", "label": f"cook {i}", "cut": "prime_rib", "start": start, "done": start + timedelta(hours=6),
         "done_on": day, "counted": True, "full_method": True, "why_not": None, "safe_cut": False, "reached_safe": None,
         "error_min": 4.0, "in_window": True, "window_min": 40.0, "pull_after_reached_min": 2.0, "cp25_err": 9.0, "cp75_err": 3.0,
         "dinner_late_min": 3.0, "cold_start": True, "start_hour": 11, "start_on": day, "weight_lb": 8.0, "roast_min": 300.0, "rest_min": 25.0,
         "n_probes": 2, "budget_cut": False, "all_probes_safe": False, "rest_safe_all": None, "notes_len": 0, "complete_record": True,
         "wireless": False, "hand_off_f": None, "sear_off_min": None, "rest_off_min": 0.0, "doors": 0, "custom_pull": False}
    f.update(kw)
    return f


def trophy(res: dict, tid: str) -> dict:
    return next(t for t in res["trophies"] if t["id"] == tid)


def levels(res: dict, tid: str) -> int:
    return len(trophy(res, tid)["earned"])


def test_no_cooks_is_a_cadet_with_nothing_earned():
    r = awards.evaluate([], TODAY)
    assert r["rank"]["id"] == "cadet" and r["counted_cooks"] == 0 and r["latest"] == []
    assert all(not t["earned"] for t in r["trophies"])
    assert r["rank"]["next"]["left"] == 3


def test_rank_follows_counted_cooks_only():
    facts = [cook(i) for i in range(3)] + [cook(9, counted=False, why_not="x")]
    r = awards.evaluate(facts, TODAY)
    assert r["counted_cooks"] == 3 and r["rank"]["id"] == "cook"
    assert r["skipped"] == [{"cook_id": "c009", "label": "cook 9", "why": "x"}]
    big = awards.evaluate([cook(i) for i in range(60)], TODAY)
    assert big["rank"]["id"] == "fleet-commander" and big["rank"]["next"] is None


def test_service_medal_levels_at_5_10_25_50():
    for n, want in [(4, 0), (5, 1), (10, 2), (25, 3), (50, 4)]:
        assert levels(awards.evaluate([cook(i) for i in range(n)], TODAY), "service-medal") == want


def test_a_cook_that_is_not_full_method_earns_no_accuracy_trophy():
    r = awards.evaluate([cook(1, full_method=False)], TODAY)
    for tid in ("forecast-commendation", "inside-the-window", "prompt-pull", "full-rest", "campaign-prime-rib"):
        assert levels(r, tid) == 0
    assert levels(r, "first-service") == 1


def test_accuracy_thresholds():
    assert levels(awards.evaluate([cook(1, error_min=10.0)], TODAY), "forecast-commendation") == 1
    assert levels(awards.evaluate([cook(1, error_min=-10.5)], TODAY), "forecast-commendation") == 0
    assert levels(awards.evaluate([cook(1, window_min=61.0)], TODAY), "inside-the-window") == 0
    assert levels(awards.evaluate([cook(1, in_window=False)], TODAY), "inside-the-window") == 0
    assert levels(awards.evaluate([cook(1, pull_after_reached_min=5.0)], TODAY), "prompt-pull") == 1
    assert levels(awards.evaluate([cook(1, pull_after_reached_min=5.1)], TODAY), "prompt-pull") == 0
    assert levels(awards.evaluate([cook(1, pull_after_reached_min=-1.0)], TODAY), "prompt-pull") == 0   # early is never rewarded


def test_safe_trophy_needs_a_safe_cut_with_the_temperature_confirmed():
    assert levels(awards.evaluate([cook(1, safe_cut=True, reached_safe=True, rest_safe_all=True)], TODAY), "safe-confirmed") == 1
    assert levels(awards.evaluate([cook(1, safe_cut=True, reached_safe=True, rest_safe_all=False)], TODAY), "safe-confirmed") == 0   # a probe that stayed cold
    assert levels(awards.evaluate([cook(1, safe_cut=False)], TODAY), "safe-confirmed") == 0


def test_field_notes_need_ten_characters():
    assert levels(awards.evaluate([cook(1, notes_len=9)], TODAY), "field-notes") == 0
    assert levels(awards.evaluate([cook(1, notes_len=10)], TODAY), "field-notes") == 1


def test_earned_levels_are_dated_by_the_cook_that_reached_them_and_progress_points_at_the_next():
    facts = [cook(i, day=f"2026-12-{i + 1:02d}") for i in range(6)]
    t = trophy(awards.evaluate(facts, TODAY), "service-medal")
    assert t["earned"] == [{"level": 1, "earned_on": "2026-12-05", "cook_id": "c004"}]
    assert t["progress"] == {"level": 2, "have": 6, "need": 10, "unit": "cooks", "detail": "6 of 10 cooks"}


def test_recurring_awards_come_back_each_period_and_missing_one_costs_nothing():
    facts = [cook(i, day=d) for i, d in enumerate(["2026-09-02", "2026-09-10", "2026-09-20", "2026-12-03", "2026-12-04", "2026-12-05"])]
    r = awards.evaluate(facts, TODAY)
    steady = next(x for x in r["recurring"] if x["id"] == "steady-month")
    assert [h["key"] for h in steady["history"]] == ["2026-09", "2026-12"]
    assert steady["this_period"]["earned"] is True and steady["this_period"]["detail"] == "Earned"
    muster = next(x for x in r["recurring"] if x["id"] == "quarterly-muster")
    assert [h["key"] for h in muster["history"]] == ["2026-Q3", "2026-Q4"]   # no cook in between needed
    assert r["counted_cooks"] == 6 and r["rank"]["id"] == "cook"


def test_steady_month_needs_a_majority_of_accurate_cooks():
    facts = [cook(1, error_min=3.0), cook(2, error_min=30.0), cook(3, error_min=40.0)]
    steady = next(x for x in awards.evaluate(facts, TODAY)["recurring"] if x["id"] == "steady-month")
    assert steady["this_period"]["earned"] is False and steady["history"] == []


def test_annual_ribbon_has_two_levels():
    facts = [cook(i, day=f"2026-{i // 4 + 1:02d}-{i % 4 + 1:02d}") for i in range(12)]
    ribbon = next(x for x in awards.evaluate(facts, TODAY)["recurring"] if x["id"] == "annual-service")
    assert [h["level"] for h in ribbon["history"]] == [1, 2] and ribbon["this_period"]["level"] == 2


def test_latest_is_newest_first_and_capped_at_five():
    facts = [cook(i, day=f"2026-12-{i + 1:02d}") for i in range(12)]
    latest = awards.evaluate(facts, TODAY)["latest"]
    assert len(latest) == 5 and [e["earned_on"] for e in latest] == sorted((e["earned_on"] for e in latest), reverse=True)


def test_the_page_fixture_is_what_evaluate_returns_shape_wise():
    import json
    from pathlib import Path
    fx = json.loads((Path(__file__).resolve().parents[1] / "web" / "fixtures" / "awards.json").read_text(encoding="utf-8"))
    assert fx["rules_version"] == awards.RULES_VERSION
    assert set(fx) == set(awards.evaluate([], TODAY, cook="x"))   # the fixture also holds an example of ?cook=
    assert set(awards.evaluate([], TODAY)) == set(fx) - {"this_cook"}
    shown = {t["id"] for t in fx["trophies"] if not t["veiled"]}      # a veiled one has a number for an id, as the server sends it
    assert shown < {t.id for t in awards.TROPHIES} and len(fx["trophies"]) == len(awards.TROPHIES)
    assert [t["id"] for t in fx["trophies"] if t["veiled"]] == [f"hidden-{n}" for n in range(1, len(awards.TROPHIES) - len(shown) + 1)]
    assert {t["id"] for t in fx["recurring"]} == {t.id for t in awards.RECURRING}
    assert [g["id"] for g in fx["groups"]] == [g for g, _ in awards.GROUPS] and set(fx["platinum"]) == set(awards.evaluate([], TODAY)["platinum"])
    assert [set(g) for g in fx["groups"]] == [set(g) for g in awards.evaluate([], TODAY)["groups"]]
    assert {t["id"] for t in fx["seasonal"]} == {t.id for t in awards.SEASONAL} | {t.id for t in awards.LIMITED}


def test_this_cook_lists_what_it_earned_and_the_rank_around_it():
    facts = [cook(i, f"2026-12-{i + 1:02d}") for i in range(3)]       # the third counted cook makes a Cook
    me = awards.evaluate(facts, TODAY, cook="c002")["this_cook"]
    assert me["counted"] and me["why"] is None and me["rank_up"]
    assert (me["rank_before"]["id"], me["rank"]["id"]) == ("cadet", "cook") and me["rank"]["next"]["have"] == 3
    assert me["earned"] and all(r["cook_id"] == "c002" for r in me["earned"])
    assert awards.evaluate(facts, TODAY)["latest"]          # the page without ?cook= is unchanged
    assert "this_cook" not in awards.evaluate(facts, TODAY)
    older = awards.evaluate(facts, TODAY, cook="c000")["this_cook"]    # an older cook is shown with the rank it had then
    assert older["rank"]["id"] == "cadet" and not older["rank_up"]


def test_a_cook_that_did_not_count_earns_nothing_and_says_why():
    facts = [cook(0), cook(1, counted=False, why_not="Under 30 minutes from roast in to pull.")]
    me = awards.evaluate(facts, TODAY, cook="c001")["this_cook"]
    assert not me["counted"] and me["earned"] == [] and "30 minutes" in me["why"] and not me["rank_up"]
    gone = awards.evaluate(facts, TODAY, cook="nope")["this_cook"]
    assert not gone["counted"] and gone["earned"] == [] and gone["why"]


def test_the_endpoint_takes_a_cook(tmp_path):
    hub = Hub(CookStore(tmp_path / "cooks"), mode="live", key="k")
    with TestClient(create_app(hub, web_dir=tmp_path / "web")) as c:
        assert "this_cook" not in c.get("/api/awards").json()
        me = c.get("/api/awards?cook=20261229-1619-ble-cook").json()["this_cook"]
        assert me["counted"] is False and me["earned"] == []


def test_no_trophy_rewards_speed_or_a_low_pull():
    """Guard the design rule: nothing in a rule's words may praise being fast, early, short or cooler."""
    text = " ".join(t.rule.lower() for t in awards.TROPHIES) + " ".join(r.rule.lower() for r in awards.RECURRING)
    text += " ".join(t.rule.lower() for t in awards.SEASONAL) + " ".join(t.rule.lower() for t in awards.LIMITED)
    for word in ("fastest", "quickest", "shortest", "lowest", "earliest", "speed", "streak", "leaderboard"):
        assert word not in text


def test_endpoint_on_an_empty_kitchen(tmp_path):
    hub = Hub(CookStore(tmp_path / "cooks"), mode="live", key="k")
    with TestClient(create_app(hub, web_dir=tmp_path / "web")) as c:
        r = c.get("/api/awards")
        assert r.status_code == 200
        body = r.json()
        assert body["rank"]["id"] == "cadet" and body["counted_cooks"] == 0 and len(body["trophies"]) == len(awards.TROPHIES)


# ---- the larger catalog

def test_ids_are_unique_and_every_trophy_has_a_group_and_levels():
    ids = [t.id for t in awards.TROPHIES] + [t.id for t in awards.RECURRING] + [t.id for t in awards.SEASONAL] + [t.id for t in awards.LIMITED]
    assert len(ids) == len(set(ids))
    for t in awards.TROPHIES:
        assert t.group in {"service", "accuracy", "completion", "craft", "discipline"}
        assert list(t.levels) == sorted(set(t.levels)) and t.levels[0] >= 1


def test_holidays_fall_on_the_right_days():
    w = {s.id: s.window for s in awards.SEASONAL}
    assert w["thanksgiving-table"](2026) == (date(2026, 11, 26),) * 2
    assert w["thanksgiving-table"](2027)[0] == date(2027, 11, 25)
    assert w["mothers-day-table"](2026)[0] == date(2026, 5, 10)
    assert w["fathers-day-table"](2026)[0] == date(2026, 6, 21)
    assert w["memorial-day-table"](2026) == (date(2026, 5, 23), date(2026, 5, 25))
    assert w["labor-day-table"](2026) == (date(2026, 9, 5), date(2026, 9, 7))
    assert w["easter-table"](2026)[1] == date(2026, 4, 5) and w["easter-table"](2027)[1] == date(2027, 3, 28)
    assert w["new-years-table"](2027) == (date(2026, 12, 31), date(2027, 1, 1))


def season(res: dict, sid: str) -> dict:
    return next(s for s in res["seasonal"] if s["id"] == sid)


def test_a_holiday_edition_is_earned_once_a_year_and_kept():
    facts = [cook(1, "2026-11-26"), cook(2, "2027-11-25"), cook(3, "2027-11-25", counted=False, why_not="x")]
    r = awards.evaluate(facts, date(2027, 12, 1))
    t = season(r, "thanksgiving-table")
    assert [e["label"] for e in t["editions"]] == ["2026", "2027"]
    assert t["current"]["label"] == "2028" and t["current"]["state"] == "upcoming"
    assert season(r, "christmas-table")["editions"] == []


def test_a_holiday_cook_that_does_not_count_earns_no_edition():
    r = awards.evaluate([cook(1, "2026-11-26", counted=False, why_not="x")], date(2026, 11, 27))
    assert season(r, "thanksgiving-table")["editions"] == []


def test_new_years_edition_can_come_from_either_side_of_the_year():
    assert [e["label"] for e in season(awards.evaluate([cook(1, "2026-12-31")], TODAY), "new-years-table")["editions"]] == ["2027"]
    assert [e["label"] for e in season(awards.evaluate([cook(1, "2027-01-01")], TODAY), "new-years-table")["editions"]] == ["2027"]


def test_the_edition_that_is_open_today_says_so():
    assert season(awards.evaluate([], date(2026, 11, 26)), "thanksgiving-table")["current"]["state"] == "open"


def test_the_limited_edition_closes_and_is_never_shown_as_a_loss():
    early = season(awards.evaluate([cook(1, "2026-12-01")], TODAY), "founding-table")
    assert early["kind"] == "limited" and early["current"]["state"] == "earned" and len(early["editions"]) == 1
    kept = season(awards.evaluate([cook(1, "2027-06-30")], date(2027, 7, 2)), "founding-table")
    assert kept["current"]["state"] == "earned"                          # earned, so it stays on the page
    gone = awards.evaluate([cook(1, "2027-08-01")], date(2027, 8, 2))
    assert "founding-table" not in {x["id"] for x in gone["seasonal"]}    # closed and not earned: not listed at all
    assert season(awards.evaluate([], TODAY), "founding-table")["current"]["state"] == "open"


def test_a_hidden_trophy_is_veiled_until_it_is_earned():
    r = awards.evaluate([cook(1)], TODAY)
    veiled = trophy(r, "on-the-minute")
    assert veiled["name"] == "Hidden trophy" and veiled["progress"] is None and "minute" not in veiled["rule_text"].lower()
    r = awards.evaluate([cook(1, error_min=1.0)], TODAY)
    assert trophy(r, "on-the-minute")["name"] == "On the Minute" and levels(r, "on-the-minute") == 1


def test_a_hidden_trophy_never_appears_in_closest_to_earning():
    r = awards.evaluate([cook(i, error_min=1.0) for i in range(2)], TODAY)
    assert all(not t["hidden"] or t["earned"] for t in r["in_progress"])


def test_personal_best_needs_five_earlier_cooks_and_a_closer_forecast():
    errs = [9.0, 8.0, 7.0, 6.0, 5.0, 3.0, 3.0, 2.5]
    facts = [cook(i, day=f"2026-12-{i + 1:02d}", error_min=e) for i, e in enumerate(errs)]
    t = trophy(awards.evaluate(facts, TODAY), "personal-best")
    assert [r["cook_id"] for r in t["earned"]] == ["c005"]          # 3.0 beats 5.0; the second 3.0 does not; 2.5 is the 2nd best
    assert t["progress"]["have"] == 2


def test_steady_hand_is_the_best_run_and_a_miss_does_not_take_it_back():
    errs = [3, 4, 5, 6, 30, 2, 3]
    facts = [cook(i, day=f"2026-12-{i + 1:02d}", error_min=float(e)) for i, e in enumerate(errs)]
    t = trophy(awards.evaluate(facts, TODAY), "steady-hand")
    assert len(t["earned"]) == 1 and t["progress"]["have"] == 4


def test_back_at_the_grill_counts_a_break_of_60_days():
    facts = [cook(1, "2026-01-01"), cook(2, "2026-03-02"), cook(3, "2026-03-12"), cook(4, "2026-05-12")]
    assert trophy(awards.evaluate(facts, TODAY), "back-at-the-grill")["progress"]["have"] == 2


def test_months_aboard_counts_different_months_not_cooks():
    facts = [cook(i, day=f"2026-0{m}-0{d}") for i, (m, d) in enumerate([(1, 1), (1, 2), (3, 1), (3, 2), (5, 1)])]
    t = trophy(awards.evaluate(facts, TODAY), "months-aboard")
    assert t["progress"]["have"] == 3 and levels(awards.evaluate(facts, TODAY), "months-aboard") == 1


def test_dual_operations_needs_two_cooks_in_the_oven_at_once():
    a = cook(1, "2026-12-01")
    b = cook(2, "2026-12-01", start=a["start"] + timedelta(hours=2), done=a["done"] + timedelta(hours=2))
    c = cook(3, "2026-12-09")
    assert levels(awards.evaluate([a, b, c], TODAY), "dual-operations") == 1
    assert levels(awards.evaluate([a, c], TODAY), "dual-operations") == 0


def test_full_muster_needs_every_cut_full_method(monkeypatch):
    monkeypatch.setattr(awards, "CUT_ADDED", {})       # as if every cut had been there from the start
    cuts = [c for c, _, _ in awards.CUTS]
    facts = [cook(i, day=f"2026-11-{i + 1:02d}", cut=c) for i, c in enumerate(cuts)]
    assert levels(awards.evaluate(facts, TODAY), "full-muster") == 1
    assert levels(awards.evaluate(facts[:-1], TODAY), "full-muster") == 0


def test_experimental_cuts_are_marked_provisional():
    r = awards.evaluate([], TODAY)
    assert trophy(r, "campaign-prime-rib")["provisional"] is False
    assert trophy(r, "campaign-chicken")["provisional"] is True


def test_every_probe_confirmed_needs_two_probes_all_safe():
    ok = cook(1, cut="chicken", safe_cut=True, reached_safe=True, all_probes_safe=True)
    one = cook(2, cut="chicken", safe_cut=True, reached_safe=True, all_probes_safe=True, n_probes=1)
    assert levels(awards.evaluate([ok], TODAY), "every-probe-confirmed") == 1
    assert levels(awards.evaluate([one], TODAY), "every-probe-confirmed") == 0


def test_record_keepers_month_and_four_quarters():
    r = awards.evaluate([cook(1, "2026-12-01", notes_len=12), cook(2, "2026-12-02", notes_len=11)], TODAY)
    assert next(x for x in r["recurring"] if x["id"] == "record-keepers-month")["this_period"]["earned"] is True
    q = [cook(i, day=d) for i, d in enumerate(["2026-01-05", "2026-04-05", "2026-07-05", "2026-10-05"])]
    four = next(x for x in awards.evaluate(q, TODAY)["recurring"] if x["id"] == "four-quarters")
    assert four["this_period"]["earned"] is True
    three = next(x for x in awards.evaluate(q[:3], TODAY)["recurring"] if x["id"] == "four-quarters")
    assert three["this_period"]["earned"] is False and "3 of 4" in three["this_period"]["detail"]


def test_the_limited_editions_dates_read_in_plain_words_on_every_platform():
    assert season(awards.evaluate([], TODAY), "founding-table")["when"] == "January 1, 2026 to June 30, 2027"


# ---- review round (#211): the rules that read a cook folder, and the wording of the rules

def test_dual_operations_does_not_count_a_roast_that_went_in_after_the_first_came_out():
    a = cook(1, "2026-12-01", pull=datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc))   # out of the oven at 3 pm, done at 5 pm
    b = cook(2, "2026-12-01", start=datetime(2026, 12, 1, 15, 30, tzinfo=timezone.utc),
             done=datetime(2026, 12, 1, 20, 0, tzinfo=timezone.utc))
    assert levels(awards.evaluate([a, b], TODAY), "dual-operations") == 0


def test_steady_month_and_record_keepers_month_stay_earned_when_a_later_cook_misses():
    steady = [cook(i, f"2026-11-0{i}", error_min=3.0) for i in (1, 2, 3)] + [cook(4, "2026-11-09", error_min=40.0),
                                                                          cook(5, "2026-11-10", error_min=40.0), cook(6, "2026-11-11", error_min=40.0)]
    r = awards.evaluate(steady, date(2026, 11, 20))
    s = next(x for x in r["recurring"] if x["id"] == "steady-month")
    assert s["this_period"]["earned"] is True and s["periods_earned"] == 1
    keep = [cook(1, "2026-11-01", notes_len=12), cook(2, "2026-11-02", notes_len=12), cook(3, "2026-11-03", notes_len=0)]
    k = next(x for x in awards.evaluate(keep, date(2026, 11, 20))["recurring"] if x["id"] == "record-keepers-month")
    assert k["this_period"]["earned"] is True


def test_a_holiday_dinner_done_before_3_am_belongs_to_the_evening_before():
    late = cook(1, "2026-12-26", done=datetime(2026, 12, 26, 1, 30, tzinfo=timezone.utc))
    assert [e["label"] for e in season(awards.evaluate([late], TODAY), "christmas-table")["editions"]] == ["2026"]
    after = cook(2, "2026-12-26", done=datetime(2026, 12, 26, 3, 30, tzinfo=timezone.utc))
    assert season(awards.evaluate([after], TODAY), "christmas-table")["editions"] == []


def test_dawn_watch_is_gone():
    assert "dawn-watch" not in {t.id for t in awards.TROPHIES}     # it rewarded cooking through the night


# A real cook folder, built the way the debrief tests build one, so the rules that read it are run for real.

from roastcmd.models import Phase, PhaseEvent, ProbeRole, Reading, Roast   # noqa: E402
from roastcmd.profiles import plan_for   # noqa: E402

T0 = datetime(2026, 3, 1, 12, 0, tzinfo=timezone.utc)


def _at(m):
    return T0 + timedelta(minutes=m)


def save_cook(store, profile="prime-rib-cold-start", cut="prime_rib", pull_m=200, rest_m=40, probes=(("tp08s-1", 118.0, 126.0),), source="rtl_433",
              plan_changes=None, extra_readings=(), pull_temp=None, dropped=(), cut_quality="unstated", door_m=None, sear_len=None):
    """probes: (id, temperature at the pull, highest in the rest). The pull is at minute `pull_m`, done `rest_m` after it."""
    plan = plan_for(profile, **(plan_changes or {}))
    cid = store.create(Roast(9, 9, 19, ribs=4, cut=cut, cut_quality=cut_quality), plan, T0, "t")
    marks = [(0, Phase.LOW_ROAST, 250), (pull_m, Phase.REST, None), (pull_m + rest_m, Phase.DONE, None)]
    if sear_len is not None:                  # the rest runs into a preheat, then the sear for `sear_len` minutes, then the last rest
        end = pull_m + rest_m
        marks = marks[:2] + [(end, Phase.SEAR_PREHEAT, 500), (end + 10, Phase.SEAR, 500), (end + 10 + sear_len, Phase.REST, None),
                             (end + 12 + sear_len, Phase.DONE, None)]
    for m, ph, sp in marks:
        store.append_event(cid, PhaseEvent(_at(m), ph, sp, ""))
    if door_m is not None:
        store.append_event(cid, PhaseEvent(_at(door_m), Phase.LOW_ROAST, None, "door"))
    target = plan.pull_temp_f if pull_temp is None else pull_temp
    for pid, at_pull, peak in probes:
        for m in range(0, pull_m - 4, 5):                                   # a steady rise to the pull
            store.append_reading(cid, Reading(_at(m), pid, ProbeRole.MEAT, 60.0 + (at_pull - 60.0) * m / pull_m, source))
        if pid in dropped:                                                   # this probe's signal was lost before the pull
            continue
        store.append_reading(cid, Reading(_at(pull_m - 1), pid, ProbeRole.MEAT, max(at_pull, target), source))
        for k, m in enumerate(range(pull_m + 5, pull_m + rest_m, 5)):        # then up to its peak in the rest
            store.append_reading(cid, Reading(_at(m), pid, ProbeRole.MEAT, min(peak, at_pull + (k + 1) * 3.0), source))
        if peak > at_pull:
            store.append_reading(cid, Reading(_at(pull_m + rest_m - 2), pid, ProbeRole.MEAT, peak, source))
    for r in extra_readings:
        store.append_reading(cid, r)
    return cid


@pytest.fixture
def store(tmp_path):
    return CookStore(tmp_path / "cooks")


def _f(store, cid, **kw):
    awards._cache.clear()
    return awards.facts_for(store, cid, **kw)


def test_a_plain_prime_rib_cook_is_counted_and_full_method(store):
    f = _f(store, save_cook(store))
    assert f["counted"] and f["full_method"], f["why_not"]


def test_a_cook_with_no_rest_planned_or_held_is_not_full_method(store):
    f = _f(store, save_cook(store, plan_changes={"rest_min": 0.0}, rest_m=0))
    assert f["counted"] and not f["full_method"]            # the rest the profile asks for was not held, whatever the plan said


def test_a_rest_shorter_than_the_profiles_is_not_full_method_even_if_planned_short(store):
    f = _f(store, save_cook(store, plan_changes={"rest_min": 10.0}, rest_m=10))
    assert f["counted"] and not f["full_method"]


def test_pork_pulled_at_146_with_no_rest_earns_no_safe_trophy(store):
    cid = save_cook(store, profile="pork-loin", cut="pork_loin", probes=(("tp08s-1", 146.0, 148.0),), rest_m=1, plan_changes={"rest_min": 0.0},
                    pull_temp=140.0)
    f = _f(store, cid)
    assert not f["full_method"]
    r = awards.evaluate([f], TODAY)
    assert levels(r, "safe-confirmed") == 0 and levels(r, "full-rest") == 0


def test_two_probes_where_the_colder_one_never_got_safe_is_not_counted(store):
    cid = save_cook(store, profile="roast-chicken", cut="chicken", pull_m=120, rest_m=30,
                    probes=(("tp08s-1", 160.0, 168.0), ("tp08s-2", 120.0, 127.0)))
    f = _f(store, cid)
    assert not f["counted"] and "every probe" in f["why_not"]


def test_a_safe_cook_that_fails_only_the_rest_check_names_the_rest(store, monkeypatch):
    real = awards.debrief.debrief
    monkeypatch.setattr(awards.debrief, "debrief", lambda st, cid: {**real(st, cid), "temps": {**real(st, cid)["temps"], "reached_safe": True}})
    cid = save_cook(store, profile="roast-chicken", cut="chicken", pull_m=120, rest_m=30, dropped=("tp08s-2",),
                    probes=(("tp08s-1", 160.0, 168.0), ("tp08s-2", 120.0, 127.0)))
    f = _f(store, cid)
    assert f["reached_safe"] is True and f["rest_safe_all"] is False
    assert f["why_not"] == "Not every probe read the safe temperature in the rest. This cook earns nothing."


def test_a_probe_that_dropped_out_cold_is_not_ignored_because_the_other_was_fine(store, monkeypatch):
    """The debrief's own check can come out True when the cold probe's readings were set aside as untrusted (#211 review),
    so the rule looks at every probe itself."""
    real = awards.debrief.debrief

    def lenient(st, cid):
        d = real(st, cid)
        d["temps"]["reached_safe"] = True
        return d
    monkeypatch.setattr(awards.debrief, "debrief", lenient)
    cid = save_cook(store, profile="roast-chicken", cut="chicken", pull_m=120, rest_m=30, dropped=("tp08s-2",),
                    probes=(("tp08s-1", 160.0, 168.0), ("tp08s-2", 120.0, 127.0)))
    f = _f(store, cid)
    assert f["rest_safe_all"] is False and not f["counted"]


def test_a_hand_check_before_the_pull_does_not_stop_a_safe_cook_counting(store):
    """The app asks for a hand check before the pull; typed readings are their own probe with nothing in the rest."""
    typed = Reading(_at(60), "manual-meat-1", ProbeRole.MEAT, 110.0, "manual")
    cid = save_cook(store, profile="roast-chicken", cut="chicken", pull_m=120, rest_m=30,
                    probes=(("tp08s-1", 160.0, 168.0),), extra_readings=[typed])
    f = _f(store, cid)
    assert f["rest_safe_all"] is True and f["counted"], f["why_not"]


def test_a_radio_probe_that_dropped_out_still_fails_next_to_a_hand_check(store, monkeypatch):
    typed = Reading(_at(60), "manual-meat-1", ProbeRole.MEAT, 110.0, "manual")
    real = awards.debrief.debrief
    monkeypatch.setattr(awards.debrief, "debrief", lambda st, cid: {**real(st, cid), "temps": {**real(st, cid)["temps"], "reached_safe": True}})
    cid = save_cook(store, profile="roast-chicken", cut="chicken", pull_m=120, rest_m=30, dropped=("tp08s-2",),
                    probes=(("tp08s-1", 160.0, 168.0), ("tp08s-2", 120.0, 127.0)), extra_readings=[typed])
    assert _f(store, cid)["rest_safe_all"] is False


def test_a_cook_whose_only_probes_are_hand_checks_with_no_rest_reading_has_nothing_confirming_it(store):
    typed = Reading(_at(100), "manual-meat-1", ProbeRole.MEAT, 150.0, "manual")
    cid = save_cook(store, profile="roast-chicken", cut="chicken", pull_m=120, rest_m=30, probes=(), extra_readings=[typed])
    f = _f(store, cid)
    assert f["rest_safe_all"] is False and not f["counted"]


def test_the_debriefs_own_safe_check_must_pass_too(store, monkeypatch):
    """Every probe reads above the safe temperature, but the debrief says it is in doubt (a probe that jumped and may
    have moved): the cook earns nothing."""
    real = awards.debrief.debrief

    def doubtful(st, cid):
        d = real(st, cid)
        d["temps"]["reached_safe"] = None
        d["temps"]["safe_why"] = "tp08s-1 jumped 40 F and may have moved."
        return d
    monkeypatch.setattr(awards.debrief, "debrief", doubtful)
    cid = save_cook(store, profile="roast-chicken", cut="chicken", pull_m=120, rest_m=30, probes=(("tp08s-1", 160.0, 168.0),))
    f = _f(store, cid)
    assert f["rest_safe_all"] is True and not f["counted"]


def test_every_probe_safe_in_the_rest_is_counted(store):
    cid = save_cook(store, profile="roast-chicken", cut="chicken", pull_m=120, rest_m=30,
                    probes=(("tp08s-1", 160.0, 168.0), ("tp08s-2", 160.0, 166.0)))
    f = _f(store, cid)
    assert f["counted"] and f["rest_safe_all"] is True, f["why_not"]


def test_a_roast_left_in_long_after_the_pull_temperature_is_not_full_method(store):
    held = Reading(_at(150), "tp08s-1", ProbeRole.MEAT, 119.0, "rtl_433")      # at the pull temperature from minute 150; pulled at 200
    f = _f(store, save_cook(store, extra_readings=[held]))
    assert f["counted"] and f["pull_after_reached_min"] > awards.LATE_PULL_MIN and not f["full_method"]


def test_a_pull_temperature_the_profile_does_not_offer_is_not_full_method(store):
    f = _f(store, save_cook(store, plan_changes={"pull_temp_f": 109.0}, pull_temp=109.0, probes=(("tp08s-1", 109.0, 120.0),)))
    assert f["counted"] and not f["full_method"]


def test_a_cook_under_30_minutes_from_roast_in_to_pull_is_not_counted(store):
    assert "30 minutes" in (_f(store, save_cook(store, pull_m=20, rest_m=5))["why_not"] or "")


def test_a_pull_worked_out_from_a_serving_temperature_is_accepted():
    prof = next(p for p in awards.profiles.PROFILES if p.id == "pork-loin")
    assert awards._pull_temp_allowed({"serve_temp_f": 150.0, "pull_temp_f": 136.0}, prof) is True
    assert awards._pull_temp_allowed({"serve_temp_f": None, "pull_temp_f": 136.0}, prof) is False
    assert awards._pull_temp_allowed({"serve_temp_f": None, "pull_temp_f": 140.0}, prof) is True


def test_every_profile_defaults_to_a_pull_temperature_it_offers():
    for p in awards.profiles.PROFILES:
        assert any(abs(p.pull_temp_f - o) < 0.5 for o, _ in p.pull_options), p.id


def test_a_cook_that_is_only_simulated_is_not_counted_even_with_a_torn_or_typed_line(store):
    cid = save_cook(store, source="sim")
    with open(store.path(cid) / "readings.jsonl", "a", encoding="utf-8") as fh:
        fh.write('{"t": "2026-03-01T15:00:00+00:00", "probe_id": "tp08s-1", "role": "meat", "te')     # torn
        fh.write("\n" + json.dumps({"t": _at(150).isoformat(), "probe_id": "tp08s-1", "role": "meat", "temp_f": 100.0, "source": "manual"}) + "\n")
    assert "Simulated" in (_f(store, cid)["why_not"] or "")
    assert _f(store, cid, allow_sim=True)["counted"]


def test_an_imported_cook_is_not_counted(store):
    cid = save_cook(store)
    (store.path(cid) / "imported.json").write_text("{}", encoding="utf-8")
    assert "Imported" in (_f(store, cid)["why_not"] or "")


def test_a_new_note_or_a_corrected_reading_shows_without_a_restart(store):
    cid = save_cook(store)
    awards._cache.clear()
    assert awards.facts_for(store, cid)["notes_len"] == 0
    (store.path(cid) / "notes.txt").write_text("a careful note about this roast", encoding="utf-8")
    assert awards.facts_for(store, cid)["notes_len"] > 10                         # the cache is not cleared: the stamp changed
    before = awards.facts_for(store, cid)
    assert awards.facts_for(store, cid) is before                                  # unchanged files: the same facts
    store.append_reading(cid, Reading(_at(205), "tp08s-1", ProbeRole.MEAT, 140.0, "manual"))
    assert awards.facts_for(store, cid) is not before                              # the readings file changed


def _timed(text: str, nid: str = "n-1") -> dict:
    return {"id": nid, "t": _at(100).isoformat(), "text": text}


def _note_awards(store) -> tuple[int, bool]:
    """(Field Notes levels earned, whether this month's Record Keeper's Month is) from the saved cooks. The cache is left alone."""
    r = awards.evaluate(awards.all_facts(store), T0.date())
    month = next(x for x in r["recurring"] if x["id"] == "record-keepers-month")
    return levels(r, "field-notes"), month["this_period"]["earned"]


def test_a_timed_note_counts_for_both_note_awards(store):
    cids = [save_cook(store), save_cook(store)]
    awards._cache.clear()
    assert _note_awards(store) == (0, False)
    for cid in cids:
        timed_notes.save(store.path(cid), _timed("x" * 9), None, _at(300))
    assert _note_awards(store) == (0, False)                                       # one character short
    for cid in cids:
        timed_notes.save(store.path(cid), _timed("x" * 9, "n-2"), None, _at(300))
    assert _note_awards(store) == (0, False)                                       # two short notes are not one long one
    timed_notes.save(store.path(cids[0]), _timed("x" * 10, "n-3"), None, _at(300))
    assert _note_awards(store) == (1, False)                                       # the month needs a note on every cook
    (store.path(cids[1]) / "notes.txt").write_text("free text note", encoding="utf-8")
    assert _note_awards(store) == (1, True)                                        # either kind will do


def test_correcting_or_deleting_a_timed_note_refreshes_the_facts(store):
    cid = save_cook(store)
    folder = store.path(cid)
    awards._cache.clear()
    assert awards.facts_for(store, cid)["notes_len"] == 0
    timed_notes.save(folder, _timed("too short"), None, _at(300))
    assert awards.facts_for(store, cid)["notes_len"] == 9
    timed_notes.save(folder, _timed("long enough now"), _timed("too short"), _at(300))
    assert awards.facts_for(store, cid)["notes_len"] == 15
    timed_notes.delete(folder, "n-1", _timed("long enough now"))
    assert awards.facts_for(store, cid)["notes_len"] == 0


def test_a_damaged_timed_note_does_not_break_the_record(store):
    cid = save_cook(store)
    good = json.dumps(_timed("added water to the pan")).encode()
    (store.path(cid) / timed_notes.TIMED_NOTES_FILE).write_bytes(
        b'{"id": "n-0", "text": "a long note that is torn\n\xff\xfe not text at all\n[1, 2]\n' + good + b"\n")
    f = _f(store, cid)
    assert f["counted"] and f["notes_len"] == len("added water to the pan"), f["why_not"]
    r = TestClient(create_app(Hub(store, mode="live"))).get("/api/awards")
    assert r.status_code == 200 and r.json()["skipped"] == [] and levels(r.json(), "field-notes") == 1


# ------------------------------------------------------------------ stats and personal records (#268)

def records(res: dict) -> dict:
    return {r["id"]: r for r in res["stats"]["records"]}


def test_no_cooks_has_empty_stats_and_no_records():
    st = awards.evaluate([], TODAY)["stats"]
    assert st == {"totals": {"cooks": 0, "hours": 0.0, "pounds": 0.0}, "by_cut": [], "by_month": [], "records": [],
                  "streak": {"best": 0, "current": 0}}


def test_stats_total_only_counted_cooks():
    facts = [cook(1, weight_lb=10.0, roast_min=180.0), cook(2, "2026-12-02", weight_lb=6.0, roast_min=120.0),
             cook(3, "2026-12-03", counted=False, why_not="Simulated readings only.", weight_lb=50.0, roast_min=900.0)]
    st = awards.evaluate(facts, TODAY)["stats"]
    assert st["totals"] == {"cooks": 2, "hours": 5.0, "pounds": 16.0}


def test_stats_by_cut_and_month():
    facts = [cook(1, "2026-10-05", weight_lb=8.0), cook(2, "2026-11-05", cut="chicken", weight_lb=4.5),
             cook(3, "2026-11-20", weight_lb=9.0), cook(4, "2026-12-01", weight_lb=7.0)]
    st = awards.evaluate(facts, TODAY)["stats"]
    assert [(c["cut"], c["name"], c["cooks"], c["pounds"]) for c in st["by_cut"]] == [
        ("prime_rib", "Prime rib", 3, 24.0), ("chicken", "Whole chicken", 1, 4.5)]
    assert [(m["key"], m["label"], m["cooks"]) for m in st["by_month"]] == [
        ("2026-10", "October 2026", 1), ("2026-11", "November 2026", 2), ("2026-12", "December 2026", 1)]


def test_by_month_shows_only_the_latest_twelve():
    facts = [cook(i, f"{2025 + (i - 1) // 12}-{(i - 1) % 12 + 1:02d}-10") for i in range(1, 17)]
    months = awards.evaluate(facts, TODAY)["stats"]["by_month"]
    assert len(months) == 12 and months[0]["key"] == "2025-05" and months[-1]["key"] == "2026-04"


def test_records_point_at_the_cook_and_its_date():
    facts = [cook(1, "2026-10-05", weight_lb=8.0, rest_min=20.0, roast_min=250.0, error_min=-6.0),
             cook(2, "2026-11-05", weight_lb=12.5, rest_min=45.0, roast_min=400.0, error_min=1.0),
             cook(3, "2026-11-20", weight_lb=9.0, rest_min=30.0, roast_min=300.0, error_min=-3.0)]
    r = records(awards.evaluate(facts, TODAY))
    assert (r["heaviest-roast"]["cook_id"], r["heaviest-roast"]["value"], r["heaviest-roast"]["text"]) == ("c002", 12.5, "12 lb 8 oz")
    assert (r["closest-forecast"]["cook_id"], r["closest-forecast"]["text"]) == ("c002", "1 min off the forecast")
    assert (r["longest-rest"]["cook_id"], r["longest-rest"]["text"]) == ("c002", "45 min")
    assert "longest-cook" not in r
    assert r["heaviest-roast"]["earned_on"] == "2026-11-05"
    assert r["busiest-month"]["text"] == "2 cooks in November 2026" and r["busiest-month"]["cook_id"] == "c002"


def test_a_tie_goes_to_the_earlier_cook():
    facts = [cook(1, "2026-10-05", weight_lb=10.0), cook(2, "2026-11-05", weight_lb=10.0)]
    assert records(awards.evaluate(facts, TODAY))["heaviest-roast"]["cook_id"] == "c001"


def test_the_forecast_record_needs_a_full_method_cook():
    facts = [cook(1, "2026-10-05", error_min=0.2, full_method=False), cook(2, "2026-11-05", error_min=-5.0)]
    r = records(awards.evaluate(facts, TODAY))["closest-forecast"]
    assert r["cook_id"] == "c002" and r["value"] == 5.0
    assert "closest-forecast" not in records(awards.evaluate([cook(1, error_min=0.2, full_method=False)], TODAY))


def test_a_cook_with_no_rest_or_weight_leaves_those_records_out():
    r = records(awards.evaluate([cook(1, rest_min=None, weight_lb=None, error_min=None)], TODAY))
    assert not set(r) & {"heaviest-roast", "closest-forecast", "longest-rest"}


def test_spot_on_forecast_is_worded_without_a_zero():
    r = records(awards.evaluate([cook(1, error_min=0.1)], TODAY))["closest-forecast"]
    assert r["text"] == "Spot on"


def test_records_never_use_loss_words():
    facts = [cook(i, f"2026-{i:02d}-05", error_min=float(i)) for i in range(1, 9)]
    text = json.dumps(awards.evaluate(facts, TODAY)["stats"]).lower()
    for bad in ("missed", "lost", "broken", "worst", "fell behind", "fail"):
        assert bad not in text


# ------------------------------------------------------------------ the weekly streak (#268)

def weekly(*days: str) -> list[dict]:
    return [cook(i, d) for i, d in enumerate(days, 1)]


def streak_weeks(facts: list[dict]) -> int:
    return levels_run(awards.evaluate(facts, TODAY))


def levels_run(res: dict) -> int:
    return res["stats"]["streak"]["best"]


def test_cooks_in_consecutive_weeks_make_a_streak():
    res = awards.evaluate(weekly("2026-11-02", "2026-11-09", "2026-11-17", "2026-11-24"), TODAY)
    assert res["stats"]["streak"]["best"] == 4 and levels(res, "weekly-streak") == 2     # levels at 2 and 4 weeks


def test_two_cooks_in_one_week_are_one_week():
    assert streak_weeks(weekly("2026-11-02", "2026-11-04", "2026-11-06")) == 1


def test_weeks_run_monday_to_sunday():
    assert streak_weeks(weekly("2026-11-01", "2026-11-02")) == 2          # a Sunday, then the Monday after


def test_one_skipped_week_a_quarter_is_forgiven_and_does_not_count_as_a_week():
    # weeks of Oct 5, Oct 19 (Oct 12 skipped), Oct 26: 3 cooked weeks in a run
    assert streak_weeks(weekly("2026-10-06", "2026-10-20", "2026-10-27")) == 3


def test_a_second_skipped_week_in_the_same_quarter_ends_the_run():
    # skips Oct 12 and Nov 2, both in Q4: the second one ends it
    res = awards.evaluate(weekly("2026-10-06", "2026-10-20", "2026-10-27", "2026-11-10"), TODAY)
    assert res["stats"]["streak"]["best"] == 3


def test_forgiveness_comes_back_in_a_new_quarter():
    # skips Sep 21 (Q3) and Oct 12 (Q4): one in each quarter
    assert streak_weeks(weekly("2026-09-15", "2026-09-29", "2026-10-06", "2026-10-20")) == 4


def test_two_skipped_weeks_in_a_row_end_the_run_and_the_best_run_is_kept():
    facts = weekly("2026-09-01", "2026-09-08", "2026-09-15", "2026-10-13", "2026-10-20")
    res = awards.evaluate(facts, TODAY)
    assert res["stats"]["streak"]["best"] == 3 and levels(res, "weekly-streak") == 1


def test_the_streak_trophy_is_dated_by_the_cook_that_made_the_week():
    res = awards.evaluate(weekly("2026-11-02", "2026-11-09"), TODAY)
    row = trophy(res, "weekly-streak")["earned"][0]
    assert row["level"] == 1 and row["cook_id"] == "c002" and row["earned_on"] == "2026-11-09"


def test_a_cook_that_does_not_count_adds_no_week():
    facts = weekly("2026-11-02", "2026-11-16")
    facts[1]["counted"] = False
    assert streak_weeks(facts) == 1


def test_the_current_run_is_shown_only_while_it_is_going_and_never_as_a_loss():
    live = awards.evaluate(weekly("2026-12-07", "2026-12-14"), TODAY)["stats"]["streak"]      # TODAY is 2026-12-22
    assert live == {"best": 2, "current": 2}
    quiet = awards.evaluate(weekly("2026-11-02", "2026-11-09"), TODAY)["stats"]["streak"]
    assert quiet == {"best": 2, "current": 0}


# ------------------------------------------------------------------ more hidden trophies, and revealing them (#268)

def veiled(res: dict) -> dict:
    return {t["id"]: t for t in res["trophies"] if t["veiled"]}


def test_the_new_hidden_trophies_are_veiled_until_earned_and_never_in_closest_to_earning():
    res = awards.evaluate([cook(1)], TODAY)
    for tid in ("operation-whole-hog", "heavy-ordnance", "light-duty", "second-helping", "bullseye", "intercalary-service",
                "ill-omened-service", "long-weekend-campaign"):
        t = trophy(res, tid)
        assert t["hidden"] and t["veiled"] and t["name"] == "Hidden trophy" and t["progress"] is None and not t["earned"]
    assert not [t for t in res["in_progress"] if t["hidden"]]


def test_whole_hog_needs_50_lb_and_a_counted_cook_only():
    assert levels(awards.evaluate([cook(1, weight_lb=49.9)], TODAY), "operation-whole-hog") == 0
    assert levels(awards.evaluate([cook(1, weight_lb=50.0, full_method=False)], TODAY), "operation-whole-hog") == 1
    assert levels(awards.evaluate([cook(1, weight_lb=60.0, counted=False, why_not="x")], TODAY), "operation-whole-hog") == 0


def test_heavy_ordnance_and_light_duty_need_a_full_method_cook():
    assert levels(awards.evaluate([cook(1, weight_lb=20.0)], TODAY), "heavy-ordnance") == 1
    assert levels(awards.evaluate([cook(1, weight_lb=20.0, full_method=False)], TODAY), "heavy-ordnance") == 0
    assert levels(awards.evaluate([cook(1, weight_lb=1.5)], TODAY), "light-duty") == 1
    assert levels(awards.evaluate([cook(1, weight_lb=2.0)], TODAY), "light-duty") == 0
    assert levels(awards.evaluate([cook(1, weight_lb=None)], TODAY), "light-duty") == 0


def test_bullseye_needs_all_three_checks_within_two_minutes():
    ok = cook(1, cp25_err=-1.5, error_min=0.5, cp75_err=2.0)
    assert levels(awards.evaluate([ok], TODAY), "bullseye") == 1
    assert levels(awards.evaluate([cook(1, cp25_err=-1.5, error_min=0.5, cp75_err=2.5)], TODAY), "bullseye") == 0
    assert levels(awards.evaluate([cook(1, cp25_err=None, error_min=0.5, cp75_err=1.0)], TODAY), "bullseye") == 0


def test_calendar_trophies():
    assert levels(awards.evaluate([cook(1, "2028-02-29")], TODAY), "intercalary-service") == 1
    assert levels(awards.evaluate([cook(1, "2028-02-28")], TODAY), "intercalary-service") == 0
    assert levels(awards.evaluate([cook(1, "2026-11-13")], TODAY), "ill-omened-service") == 1      # a Friday
    assert levels(awards.evaluate([cook(1, "2026-12-13")], TODAY), "ill-omened-service") == 0      # a Sunday


def test_long_weekend_needs_three_days_in_a_row_and_counts_each_run_once():
    assert levels(awards.evaluate(weekly("2026-11-06", "2026-11-07"), TODAY), "long-weekend-campaign") == 0
    run = weekly("2026-11-06", "2026-11-07", "2026-11-08", "2026-11-09")        # four days in a row is still one run
    assert levels(awards.evaluate(run, TODAY), "long-weekend-campaign") == 1
    two = weekly("2026-10-01", "2026-10-02", "2026-10-03", "2026-11-06", "2026-11-07", "2026-11-08")
    assert len(trophy(awards.evaluate(two, TODAY), "long-weekend-campaign")["earned"]) == 1     # level 2 needs three runs


def test_second_helping_needs_two_different_days_not_two_roasts_in_the_oven_together():
    assert levels(awards.evaluate([cook(1, "2026-11-03"), cook(2, "2026-11-03")], TODAY), "second-helping") == 0
    assert levels(awards.evaluate([cook(1, "2026-11-03"), cook(2, "2026-11-03"), cook(3, "2026-11-04")], TODAY), "second-helping") == 1


def test_second_helping_is_the_same_cut_twice_in_one_week():
    same = [cook(1, "2026-11-02"), cook(2, "2026-11-05")]
    assert levels(awards.evaluate(same, TODAY), "second-helping") == 1
    assert levels(awards.evaluate([cook(1, "2026-11-02"), cook(2, "2026-11-05", cut="chicken")], TODAY), "second-helping") == 0
    assert levels(awards.evaluate([cook(1, "2026-11-08"), cook(2, "2026-11-09")], TODAY), "second-helping") == 0     # Sunday and Monday


def test_revealing_shows_the_name_and_rule_but_not_a_progress_row_in_closest_to_earning():
    res = awards.evaluate([cook(1, weight_lb=40.0)], TODAY, reveal=True)
    t = trophy(res, "operation-whole-hog")
    assert t["name"] == "Operation Whole Hog" and "50 lb" in t["rule_text"] and t["hidden"] and not t["veiled"]
    assert t["progress"] and t["progress"]["have"] == 0
    assert not veiled(res) and not [x for x in res["in_progress"] if x["hidden"]]
    assert len(veiled(awards.evaluate([cook(1)], TODAY))) == sum(1 for x in awards.TROPHIES if x.hidden)


def test_an_earned_hidden_trophy_shows_without_reveal():
    res = awards.evaluate([cook(1, weight_lb=55.0)], TODAY)
    t = trophy(res, "operation-whole-hog")
    assert t["name"] == "Operation Whole Hog" and not t["veiled"] and len(t["earned"]) == 1


def test_the_awards_endpoint_reveals_only_when_asked(tmp_path):
    hub = Hub(CookStore(tmp_path / "cooks"), mode="live")
    c = TestClient(create_app(hub))
    answer = c.get("/api/awards")
    plain = {t["id"]: t for t in answer.json()["trophies"]}
    shown = {t["id"]: t for t in c.get("/api/awards?reveal=hidden").json()["trophies"]}
    secret = [t.id for t in awards.TROPHIES if t.hidden]
    assert plain["hidden-1"]["name"] == "Hidden trophy" and shown["operation-whole-hog"]["name"] == "Operation Whole Hog"
    assert not [i for i in secret if i in answer.text] and f"hidden-{len(secret)}" in plain      # an id would give the name away
    ignored = {t["id"]: t for t in c.get("/api/awards?reveal=yes").json()["trophies"]}
    assert ignored["hidden-1"]["veiled"] and "operation-whole-hog" not in ignored          # anything but "hidden" is ignored


def _mission(client) -> dict:
    return next(t for t in client.get("/api/awards").json()["themes"] if t["id"] == "mission")


def test_an_unlocked_look_stays_unlocked_when_a_cook_is_removed(tmp_path):
    import shutil
    store = CookStore(tmp_path / "cooks")
    cids = [save_cook(store) for _ in range(8)]
    c = TestClient(create_app(Hub(store, mode="live")))
    assert _mission(c)["unlocked"]
    assert (store.root / awards.UNLOCKS_FILE).exists()                        # saved the first time it was earned
    shutil.rmtree(store.path(cids[0]))                                        # now only 7 counted cooks
    awards._cache.clear()
    res = c.get("/api/awards").json()
    assert res["counted_cooks"] == 7 and next(t for t in res["themes"] if t["id"] == "mission")["unlocked"]
    # a new server process reads it back too
    c2 = TestClient(create_app(Hub(store, mode="live")))
    assert _mission(c2)["unlocked"]


def test_a_look_is_not_unlocked_before_it_is_earned_and_a_broken_file_means_none(tmp_path):
    store = CookStore(tmp_path / "cooks")
    save_cook(store)
    c = TestClient(create_app(Hub(store, mode="live")))
    assert not _mission(c)["unlocked"] and not (store.root / awards.UNLOCKS_FILE).exists()
    (store.root / awards.UNLOCKS_FILE).write_text("{not json", encoding="utf-8")
    assert not _mission(c)["unlocked"]
    (store.root / awards.UNLOCKS_FILE).write_text('{"themes": ["no-such-look", 7]}', encoding="utf-8")
    assert not _mission(c)["unlocked"]


def test_a_file_with_the_wrong_shape_counts_as_no_unlocks_not_an_error(tmp_path):
    store = CookStore(tmp_path / "cooks")
    save_cook(store)
    c = TestClient(create_app(Hub(store, mode="live")))
    for text in ('{"themes": null}', '{"themes": 5}', '{"themes": {"mission": true}}', "[1, 2]", "5"):
        (store.root / awards.UNLOCKS_FILE).write_text(text, encoding="utf-8")
        awards._cache.clear()
        r = c.get("/api/awards")
        assert r.status_code == 200 and not next(t for t in r.json()["themes"] if t["id"] == "mission")["unlocked"], text


def test_earning_a_look_keeps_unknown_entries_and_sets_a_damaged_file_aside(tmp_path):
    import json
    store = CookStore(tmp_path / "cooks")
    for _ in range(8):
        save_cook(store)
    path = store.root / awards.UNLOCKS_FILE
    path.write_text('{"themes": ["a-later-look"]}', encoding="utf-8")        # written by a newer version
    c = TestClient(create_app(Hub(store, mode="live")))
    assert _mission(c)["unlocked"]
    assert json.loads(path.read_text(encoding="utf-8"))["themes"] == ["mission", "a-later-look"]
    path.unlink()
    path.write_text("{not json", encoding="utf-8")
    awards._cache.clear()
    assert _mission(c)["unlocked"]
    assert (store.root / (awards.UNLOCKS_FILE + ".bad")).read_text(encoding="utf-8") == "{not json"
    assert json.loads(path.read_text(encoding="utf-8")) == {"themes": ["mission"]}


def test_a_demo_server_neither_reads_nor_writes_the_saved_unlocks(tmp_path):
    store = CookStore(tmp_path / "cooks")
    for _ in range(8):
        save_cook(store)
    c = TestClient(create_app(Hub(store, mode="demo")))
    assert _mission(c)["unlocked"]                                            # the 8 cooks are counted there...
    assert not (store.root / awards.UNLOCKS_FILE).exists()                    # ...but nothing is saved
    (store.root / awards.UNLOCKS_FILE).write_text('{"themes": ["mission"]}', encoding="utf-8")
    empty = CookStore(tmp_path / "empty")
    (empty.root / awards.UNLOCKS_FILE).write_text('{"themes": ["mission"]}', encoding="utf-8")
    c2 = TestClient(create_app(Hub(empty, mode="demo")))
    assert not _mission(c2)["unlocked"]                                       # a saved unlock is not read


def at(*days: str, **kw) -> list[dict]:
    return [cook(i, d, **kw) for i, d in enumerate(days, 1)]


def monday(k: int) -> str:
    """Monday of week k, counted from 2026-10-05 (every week from 0 to 12 is in the fourth quarter)."""
    return (date(2026, 10, 5) + timedelta(days=7 * k)).isoformat()


def weeks(*ks: int) -> list[dict]:
    return at(*(monday(k) for k in ks))


def test_exactly_two_skipped_weeks_in_a_row_end_the_run_across_a_quarter_end():
    # Sep 14 and Sep 21 cooked; Sep 28 (third quarter) and Oct 5 (fourth quarter) skipped; Oct 12 and Oct 19 cooked
    res = awards.evaluate(at("2026-09-15", "2026-09-22", "2026-10-13", "2026-10-20"), TODAY)
    assert res["stats"]["streak"]["best"] == 2
    # the same two skips inside one quarter
    assert streak_weeks(weeks(0, 1, 4, 5)) == 2


def test_an_extra_earlier_cook_never_shortens_the_streak():
    assert streak_weeks(weeks(2, 3, 4, 5, 7, 8, 9)) == 7                 # week 6 is the one forgiven skip
    # week 0 added: weeks 1 and 6 are both skipped in one quarter, so the run through week 5 ends and the next one
    # restarts just after the first skip, weeks 2-5 and 7-9
    res = awards.evaluate(weeks(0, 2, 3, 4, 5, 7, 8, 9), date(2026, 12, 10))
    assert res["stats"]["streak"] == {"best": 7, "current": 7}
    assert streak_weeks(weeks(0, 2, 3, 4, 5, 7, 8, 9)) >= streak_weeks(weeks(2, 3, 4, 5, 7, 8, 9))


def test_the_current_run_shows_one_and_two_weeks_after_its_last_cook():
    facts = weeks(0, 1, 2, 3, 4, 5)                                      # last cook in the week of Nov 9
    now = lambda today: awards.evaluate(facts, today)["stats"]["streak"]["current"]      # noqa: E731
    assert now(date(2026, 11, 10)) == 6                                  # the same week
    assert now(date(2026, 11, 17)) == 6                                  # one week after: still going
    assert now(date(2026, 11, 23)) == 6                                  # two weeks after: the skipped week is still forgivable
    assert now(date(2026, 11, 30)) == 0                                  # three weeks after: the run is only in best


def test_the_current_run_starts_after_the_used_skip_when_the_missed_week_cannot_be_forgiven():
    facts = weeks(0, 2, 3, 4, 5)                                         # week 1 is already this quarter's forgiven skip
    plain = weeks(2, 3, 4, 5)
    now = lambda f, today: awards.evaluate(f, today)["stats"]["streak"]      # noqa: E731
    # week 7: the next cook would restart the run just after the skip, so it shows 4, as it does without week 0
    assert now(facts, date(2026, 11, 23)) == {"best": 5, "current": 4} == {**now(plain, date(2026, 11, 23)), "best": 5}
    assert now(facts, date(2026, 11, 17))["current"] == 5                # week 6: still the whole run
    assert now(facts, date(2026, 11, 30))["current"] == 0                # week 8: too late
    # and the cook that follows continues from there
    assert now(weeks(0, 2, 3, 4, 5, 7), date(2026, 11, 24))["current"] == 5


def test_a_dinner_finished_before_3_am_belongs_to_the_evening_before_for_the_week():
    late = at("2026-11-03", "2026-11-09")                                # Sunday dinner finished at 00:30 on Monday
    late[1]["done"] = datetime(2026, 11, 9, 0, 30, tzinfo=timezone.utc)
    assert streak_weeks(late) == 1
    normal = at("2026-11-03", "2026-11-09")
    normal[1]["done"] = datetime(2026, 11, 9, 3, 30, tzinfo=timezone.utc)
    assert streak_weeks(normal) == 2


# ------------------------------------------------------------------ looks the Record unlocks (#258)

def themes(res: dict) -> dict:
    return {t["id"]: t for t in res["themes"]}


def test_mission_ops_unlocks_at_senior_cook_and_a_later_rank_keeps_it_open():
    need = next(r[2] for r in awards.RANKS if r[0] == "senior-cook")
    assert need == 8
    below = awards.evaluate([cook(i, f"2026-01-{i:02d}") for i in range(1, need)], TODAY)
    t = themes(below)["mission"]
    assert not t["unlocked"] and t["left"] == 1 and t["rank_name"] == "Senior Cook" and "Senior Cook" in t["how"]
    at = awards.evaluate([cook(i, f"2026-01-{i:02d}") for i in range(1, need + 1)], TODAY)
    assert themes(at)["mission"]["unlocked"] and themes(at)["mission"]["left"] == 0
    more = awards.evaluate([cook(i, f"2026-02-{i:02d}") for i in range(1, need + 6)], TODAY)
    assert themes(more)["mission"]["unlocked"]


def test_ember_unlocks_at_roast_officer_and_is_not_open_at_senior_cook():
    need = next(r[2] for r in awards.RANKS if r[0] == "roast-officer")
    senior = awards.evaluate([cook(i, f"2026-01-{i:02d}") for i in range(1, 9)], TODAY)
    t = themes(senior)["ember"]
    assert not t["unlocked"] and t["left"] == need - 8 and "Roast Officer" in t["how"] and themes(senior)["mission"]["unlocked"]
    at = awards.evaluate([cook(i, f"2026-01-{i:02d}") for i in range(1, need + 1)], TODAY)
    assert themes(at)["ember"]["unlocked"] and themes(at)["ember"]["left"] == 0


def test_cooks_that_do_not_count_do_not_unlock_a_look():
    facts = [cook(i, f"2026-01-{i:02d}", counted=False, why_not="x") for i in range(1, 30)]
    assert not themes(awards.evaluate(facts, TODAY))["mission"]["unlocked"]


def test_the_core_looks_are_never_locked_and_every_unlock_names_a_real_look_and_rank():
    import json
    from pathlib import Path
    tokens = json.loads((Path(__file__).resolve().parents[1] / "web" / "tokens" / "tokens.json").read_text(encoding="utf-8"))["themes"]
    ids = {r[0] for r in awards.RANKS}
    for tid, _name, rank in awards.THEME_UNLOCKS:
        assert tid in tokens and tid not in ("night", "day", "contrast") and rank in ids


def test_by_cut_has_the_average_forecast_error_of_full_method_cooks_only():
    facts = [cook(1, "2026-10-05", error_min=-6.0), cook(2, "2026-11-05", error_min=2.0),
             cook(3, "2026-11-20", error_min=0.1, full_method=False),            # pulled early or rest cut short: not a forecast result
             cook(4, "2026-12-01", cut="chicken", error_min=None)]
    cuts = {c["cut"]: c for c in awards.evaluate(facts, TODAY)["stats"]["by_cut"]}
    assert (cuts["prime_rib"]["avg_error_min"], cuts["prime_rib"]["forecast_cooks"], cuts["prime_rib"]["cooks"]) == (4.0, 2, 3)
    assert (cuts["chicken"]["avg_error_min"], cuts["chicken"]["forecast_cooks"]) == (None, 0)


def test_longest_rest_is_full_method_only_and_ignores_rests_over_two_hours():
    facts = [cook(1, "2026-10-05", rest_min=30.0), cook(2, "2026-11-05", rest_min=45.0, full_method=False),
             cook(3, "2026-11-20", rest_min=9 * 60.0)]            # Done pressed 9 hours late
    r = records(awards.evaluate(facts, TODAY))["longest-rest"]
    assert (r["cook_id"], r["text"]) == ("c001", "30 min")
    assert "longest-rest" not in records(awards.evaluate([cook(1, rest_min=121.0)], TODAY))
    assert records(awards.evaluate([cook(1, rest_min=120.0)], TODAY))["longest-rest"]["text"] == "2 h 0 min"


def test_busiest_month_needs_two_cooks_and_a_tie_goes_to_the_later_month():
    one = [cook(1, "2026-10-05"), cook(2, "2026-11-05")]
    assert "busiest-month" not in records(awards.evaluate(one, TODAY))
    tie = [cook(1, "2026-10-05"), cook(2, "2026-10-06"), cook(3, "2026-11-05"), cook(4, "2026-11-06")]
    r = records(awards.evaluate(tie, TODAY))["busiest-month"]
    assert (r["text"], r["cook_id"]) == ("2 cooks in November 2026", "c003")


def test_forecast_and_weight_wording_at_the_edges():
    def text(**kw):
        return records(awards.evaluate([cook(1, **kw)], TODAY))
    assert text(error_min=0.49)["closest-forecast"]["text"] == "Spot on"
    assert text(error_min=0.5)["closest-forecast"]["text"] == "1 min off the forecast"
    assert text(error_min=-1.5)["closest-forecast"]["text"] == "2 min off the forecast"
    assert text(weight_lb=10.1875)["heaviest-roast"]["text"] == "10 lb 3 oz"
    assert text(weight_lb=12.0)["heaviest-roast"]["text"] == "12 lb"
    assert text(weight_lb=12.5)["heaviest-roast"]["text"] == "12 lb 8 oz"


# ------------------------------------------------------------------ Made It Work: a full-method budget or tough cut, pulled on time

def _mw(**kw) -> int:
    return levels(awards.evaluate([cook(1, **kw)], TODAY), "made-it-work")


def test_made_it_work_is_hidden_craft_with_one_level():
    t = next(x for x in awards.TROPHIES if x.id == "made-it-work")
    assert t.hidden and t.group == "craft" and t.levels == (1,)
    assert t.rule == "A full-method cook of a budget or tough cut, pulled on time."
    assert levels(awards.evaluate([cook(1)], TODAY), "made-it-work") == 0
    assert trophy(awards.evaluate([cook(1)], TODAY), "made-it-work")["veiled"]


def test_made_it_work_needs_a_budget_cut_pulled_on_time_with_the_full_method():
    assert _mw(budget_cut=True) == 1
    assert _mw(budget_cut=True, error_min=40.0) == 1 and _mw(budget_cut=True, error_min=-40.0) == 1   # the halfway forecast is not part of it
    assert _mw(budget_cut=True, error_min=None) == 1
    assert _mw(budget_cut=True, pull_after_reached_min=5.0) == 1
    assert _mw(budget_cut=True, pull_after_reached_min=5.1) == 0
    assert _mw(budget_cut=True, pull_after_reached_min=-0.5) == 0                                      # never before the pull temperature
    assert _mw(budget_cut=True, pull_after_reached_min=None) == 0
    assert _mw(budget_cut=False) == 0                                                                   # a typical, premium or unstated cut that otherwise qualifies
    assert _mw(budget_cut=True, full_method=False) == 0


def test_the_budget_flag_adds_nothing_anywhere_else():
    plain = [cook(i, day=f"2026-12-{i + 1:02d}") for i in range(12)]
    flagged = [dict(f, budget_cut=True) for f in plain]
    a, b = awards.evaluate(plain, TODAY), awards.evaluate(flagged, TODAY)
    drop = lambda r: {**r, "trophies": [t for t in r["trophies"] if t["id"] != "made-it-work"]}   # noqa: E731
    assert drop(a)["rank"] == drop(b)["rank"] and a["counted_cooks"] == b["counted_cooks"]
    strip = lambda r: json.loads(json.dumps({k: v for k, v in drop(r).items() if k not in ("latest", "in_progress")}))   # noqa: E731
    assert strip(a) == strip(b)
    only = awards.evaluate([cook(1, budget_cut=True, counted=False, why_not="x")], TODAY)
    assert levels(only, "made-it-work") == 0 and only["rank"]["id"] == "cadet"                       # a cook that does not count earns nothing


def test_the_facts_of_a_real_cook_carry_the_flag(store):
    assert _f(store, save_cook(store, cut_quality="budget"))["budget_cut"] is True
    assert _f(store, save_cook(store, cut_quality="typical"))["budget_cut"] is False
    assert _f(store, save_cook(store, cut_quality="premium"))["budget_cut"] is False
    assert _f(store, save_cook(store))["budget_cut"] is False
    cid = save_cook(store)
    path = store.path(cid) / "roast.json"
    path.write_text(path.read_text(encoding="utf-8").replace('"cut_quality": "unstated"', '"cut_quality": "bogus"'), encoding="utf-8")
    assert _f(store, cid)["budget_cut"] is False                                                       # a damaged value is simply not budget


def test_a_trophy_added_later_is_earned_from_cooks_already_logged(store, monkeypatch):
    """Nothing is stored per cook: the Record is worked out from the cook folders each time, so a new rule reaches the past."""
    cids = [save_cook(store), save_cook(store, cut_quality="budget")]
    awards._cache.clear()
    before = {p.name for p in store.root.rglob("*")}
    new = awards.Trophy("added-later", "Added Later", "craft", "A counted cook with a budget cut.", (1,),
                        awards.per_cook(lambda f: f["budget_cut"]))
    assert "added-later" not in {t["id"] for t in awards.evaluate(awards.all_facts(store), T0.date())["trophies"]}
    monkeypatch.setattr(awards, "TROPHIES", (*awards.TROPHIES, new))
    res = awards.evaluate(awards.all_facts(store), T0.date())
    assert trophy(res, "added-later")["earned"] == [{"level": 1, "earned_on": trophy(res, "added-later")["earned"][0]["earned_on"], "cook_id": cids[1]}]
    assert {p.name for p in store.root.rglob("*")} == before                                            # no file was written to remember it


def test_setting_the_flag_by_hand_on_a_finished_cook_reaches_the_record_without_a_restart(store):
    cid = save_cook(store)
    assert awards.facts_for(store, cid)["budget_cut"] is False
    path = store.path(cid) / "roast.json"
    path.write_text(path.read_text(encoding="utf-8").replace('"cut_quality": "unstated"', '"cut_quality": "budget"'), encoding="utf-8")
    assert awards.facts_for(store, cid)["budget_cut"] is True                                          # the cache stamp covers roast.json


# ------------------------------------------------------------------ rules version 8: the date rule, the custom pull, six new trophies

def at_time(i: int, done: datetime, **kw) -> dict:
    """A cook finished at `done` (its own clock), with done_on taken from it the way _facts does."""
    return cook(i, done.date().isoformat(), done=done, start=done - timedelta(hours=6), **kw)


def test_a_12_30_am_dinner_is_the_evening_before_for_every_rule_that_uses_a_day():
    late = at_time(1, datetime(2026, 12, 1, 0, 30, tzinfo=timezone.utc))          # done 12:30 am on Dec 1: Nov 30 dinner
    r = awards.evaluate([late], TODAY)
    # month: the dinner belongs to November, so the monthly award is filed under it and so is the by-month total
    assert [m["key"] for m in r["stats"]["by_month"]] == ["2026-11"]
    muster = next(x for x in r["recurring"] if x["id"] == "quarterly-muster")
    assert muster["history"][0]["key"] == "2026-Q4"
    # a quarter edge: 12:30 am on Oct 1 belongs to Q3
    q = at_time(2, datetime(2026, 10, 1, 0, 30, tzinfo=timezone.utc))
    assert next(x for x in awards.evaluate([q], TODAY)["recurring"] if x["id"] == "quarterly-muster")["history"][0]["key"] == "2026-Q3"
    # earlier cooks in the day before: Nov 30 and the 12:30 am cook are one 'month' and two different days for nothing else
    early = at_time(3, datetime(2026, 11, 5, 18, 0, tzinfo=timezone.utc))
    assert levels(awards.evaluate([early, late], TODAY), "months-aboard") == 0 and trophy(awards.evaluate([early, late], TODAY), "months-aboard")["progress"]["have"] == 1


def test_the_date_rules_agree_on_a_12_30_am_cook():
    def run(rule, facts):
        return rule(sorted(facts, key=lambda f: f["done"]))
    # Long Weekend: Fri, Sat evening and a Sunday 12:30 am dinner (Saturday's second one) are two days, not three
    fri = at_time(1, datetime(2026, 11, 6, 18, 0, tzinfo=timezone.utc))
    sat = at_time(2, datetime(2026, 11, 7, 18, 0, tzinfo=timezone.utc))
    late = at_time(3, datetime(2026, 11, 8, 0, 30, tzinfo=timezone.utc))
    sun = at_time(4, datetime(2026, 11, 8, 18, 0, tzinfo=timezone.utc))
    assert run(awards._long_weekend, [fri, sat, late]) == []
    assert run(awards._long_weekend, [fri, sat, sun]) == ["c004"]
    # Returns: 60 days counted by dinner day
    a = at_time(5, datetime(2026, 9, 1, 18, 0, tzinfo=timezone.utc))
    b = at_time(6, datetime(2026, 10, 31, 0, 30, tzinfo=timezone.utc))            # dinner on Oct 30: 59 days
    c = at_time(7, datetime(2026, 11, 1, 0, 30, tzinfo=timezone.utc))             # dinner on Oct 31: 60 days
    assert run(awards._returns, [a, b]) == [] and run(awards._returns, [a, c]) == ["c007"]
    # Friday the 13th and February 29 look at the dinner day, not the clock date
    fri13 = at_time(8, datetime(2026, 11, 14, 0, 30, tzinfo=timezone.utc))        # Nov 13, 2026 is a Friday
    assert levels(awards.evaluate([fri13], TODAY), "ill-omened-service") == 1
    sat13 = at_time(9, datetime(2026, 11, 13, 0, 30, tzinfo=timezone.utc))         # dinner on Thursday the 12th
    assert levels(awards.evaluate([sat13], TODAY), "ill-omened-service") == 0
    leap = at_time(10, datetime(2028, 3, 1, 0, 30, tzinfo=timezone.utc))
    assert levels(awards.evaluate([leap], date(2028, 3, 5)), "intercalary-service") == 1
    # 3 am sharp is the next day
    assert awards._dinner_day(at_time(11, datetime(2026, 11, 8, 3, 0, tzinfo=timezone.utc))) == date(2026, 11, 8)
    assert awards._dinner_day(at_time(12, datetime(2026, 11, 8, 2, 59, tzinfo=timezone.utc))) == date(2026, 11, 7)


def test_the_limited_edition_uses_the_dinner_day_at_its_edge():
    on_edge = at_time(1, datetime(2027, 7, 1, 0, 30, tzinfo=timezone.utc))        # dinner on June 30, 2027: the last day
    r = awards.evaluate([on_edge], date(2027, 7, 2))
    assert season(r, "founding-table")["editions"]


def test_wireless_duty_needs_a_counted_cook_with_a_bluetooth_probe():
    assert levels(awards.evaluate([cook(1, wireless=True)], TODAY), "wireless-duty") == 1
    assert levels(awards.evaluate([cook(1)], TODAY), "wireless-duty") == 0
    assert levels(awards.evaluate([cook(1, wireless=True, counted=False, why_not="x")], TODAY), "wireless-duty") == 0
    assert levels(awards.evaluate([cook(i, wireless=True) for i in range(5)], TODAY), "wireless-duty") == 2


def test_two_ways_agree_is_within_3_degrees_in_a_full_method_cook():
    assert levels(awards.evaluate([cook(1, hand_off_f=3.0)], TODAY), "two-ways-agree") == 1
    assert levels(awards.evaluate([cook(1, hand_off_f=3.1)], TODAY), "two-ways-agree") == 0
    assert levels(awards.evaluate([cook(1, hand_off_f=0.0)], TODAY), "two-ways-agree") == 1
    assert levels(awards.evaluate([cook(1, hand_off_f=None)], TODAY), "two-ways-agree") == 0
    assert levels(awards.evaluate([cook(1, hand_off_f=1.0, full_method=False)], TODAY), "two-ways-agree") == 0


def test_sear_discipline_is_within_a_minute_of_the_plan_either_way_and_full_method():
    for off, want in [(0.0, 1), (1.0, 1), (-1.0, 1), (1.1, 0), (-1.1, 0), (None, 0)]:
        assert levels(awards.evaluate([cook(1, sear_off_min=off)], TODAY), "sear-discipline") == want, off
    assert levels(awards.evaluate([cook(1, sear_off_min=0.0, full_method=False)], TODAY), "sear-discipline") == 0


def test_rest_as_planned_is_within_2_minutes_either_way_and_full_method():
    for off, want in [(0.0, 1), (2.0, 1), (-2.0, 1), (2.1, 0), (-2.1, 0), (None, 0)]:
        assert levels(awards.evaluate([cook(1, rest_off_min=off)], TODAY), "rest-as-planned") == want, off
    assert levels(awards.evaluate([cook(1, rest_off_min=0.0, full_method=False)], TODAY), "rest-as-planned") == 0


def test_rest_as_planned_and_full_rest_do_not_conflict():
    """Full Rest asks for at least the rest; Rest as Planned asks for the plan to the minute. A long rest earns one, not the other."""
    long_rest = awards.evaluate([cook(1, rest_off_min=30.0)], TODAY)
    assert levels(long_rest, "full-rest") == 1 and levels(long_rest, "rest-as-planned") == 0
    exact = awards.evaluate([cook(1, rest_off_min=0.0)], TODAY)
    assert levels(exact, "full-rest") == 1 and levels(exact, "rest-as-planned") == 1


def test_quiet_door_is_a_full_method_cook_with_no_door_logged():
    assert levels(awards.evaluate([cook(1, doors=0)], TODAY), "quiet-door") == 1
    assert levels(awards.evaluate([cook(1, doors=1)], TODAY), "quiet-door") == 0
    assert levels(awards.evaluate([cook(1, doors=0, full_method=False)], TODAY), "quiet-door") == 0
    # the words say what was logged and never ask anyone to open less
    rule = next(t.rule for t in awards.TROPHIES if t.id == "quiet-door").lower()
    assert "logged" in rule and "never" not in rule and "fewer" not in rule and "less" not in rule


def test_double_header_is_two_counted_cooks_finished_on_one_day():
    a, b, c = cook(1, "2026-12-01"), cook(2, "2026-12-01"), cook(3, "2026-12-01")
    assert levels(awards.evaluate([a, b], TODAY), "double-header") == 1
    assert levels(awards.evaluate([a], TODAY), "double-header") == 0
    assert trophy(awards.evaluate([a, b, c], TODAY), "double-header")["progress"]["have"] == 1         # a third cook adds nothing
    assert levels(awards.evaluate([a, cook(2, "2026-12-02")], TODAY), "double-header") == 0
    assert levels(awards.evaluate([a, cook(2, "2026-12-01", counted=False, why_not="x")], TODAY), "double-header") == 0
    days = [cook(i, f"2026-12-{1 + i // 2:02d}") for i in range(6)]
    assert levels(awards.evaluate(days, TODAY), "double-header") == 2                                 # three days with two cooks
    # a 12:30 am dinner is the evening before's second cook
    late = at_time(9, datetime(2026, 12, 11, 0, 30, tzinfo=timezone.utc))
    assert levels(awards.evaluate([cook(8, "2026-12-10"), late], TODAY), "double-header") == 1


def test_the_new_trophies_have_unique_names_and_none_rewards_speed():
    new = {"wireless-duty", "two-ways-agree", "sear-discipline", "quiet-door", "double-header", "rest-as-planned"}
    names = [t.name for t in awards.TROPHIES] + [t.name for t in awards.RECURRING] + [t.name for t in awards.SEASONAL]
    assert len(names) == len(set(names))
    for t in awards.TROPHIES:
        if t.id in new:
            text = (t.name + " " + t.rule).lower()
            for word in ("safe", "certified", "approved", "!", "fast", "quick", "early", "lower", "shorter"):
                assert word not in text, (t.id, word)


def test_every_cut_the_app_plans_has_a_campaign_medal_so_full_muster_stays_in_step():
    """A new cut must be added to awards.CUTS on purpose. Full Muster needs every cut in CUTS, so adding one makes it need one more cook:
    it must also be given a date in CUT_ADDED, so an earned Full Muster is not lost (#542)."""
    assert {c for c, _, _ in awards.CUTS} == set(awards.profiles.CUTS)
    first = {"prime_rib", "chicken", "top_loin", "pork_rib_roast", "pork_loin", "tri_tip"}  # there when Full Muster was added
    assert {c for c, _, _ in awards.CUTS} - first == set(awards.CUT_ADDED)


def test_adding_a_cut_keeps_an_earned_full_muster(monkeypatch):
    monkeypatch.setattr(awards, "CUT_ADDED", {})
    cuts = [c for c, _, _ in awards.CUTS]
    facts = [cook(i, day=f"2026-11-{i + 1:02d}", cut=c) for i, c in enumerate(cuts)]
    monkeypatch.setattr(awards, "CUTS", awards.CUTS + (("brisket", "Brisket", True),))
    monkeypatch.setitem(awards.CUT_ADDED, "brisket", date(2026, 12, 1))
    assert levels(awards.evaluate(facts, TODAY), "full-muster") == 1
    # not yet earned: the new cut is needed too, once it exists on the dinner day
    late = facts[:-1] + [cook(9, "2026-12-05", cut=cuts[-1])]
    assert levels(awards.evaluate(late, TODAY), "full-muster") == 0
    assert levels(awards.evaluate(late + [cook(10, "2026-12-06", cut="brisket")], TODAY), "full-muster") == 1


# real cook folders, written only with the files a cook already had before these trophies existed

def test_a_cook_logged_before_a_trophy_existed_earns_it_from_its_old_files(store, monkeypatch):
    cid = save_cook(store, plan_changes={"rest_min": 40.0}, rest_m=40)
    files_before = sorted(p.name for p in store.path(cid).iterdir())
    f = _f(store, cid)
    assert f["full_method"], f["why_not"]
    new = {"wireless-duty", "two-ways-agree", "sear-discipline", "quiet-door", "double-header", "rest-as-planned"}
    # the same facts, judged by the rules as they were before the new trophies: they do not exist
    monkeypatch.setattr(awards, "TROPHIES", tuple(t for t in awards.TROPHIES if t.id not in new))
    assert not new & {t["id"] for t in awards.evaluate([f], TODAY)["trophies"]}
    monkeypatch.undo()
    r = awards.evaluate([f], TODAY)
    assert levels(r, "quiet-door") == 1 and levels(r, "rest-as-planned") == 1        # earned now, from files that were already there
    assert levels(r, "wireless-duty") == 0 and levels(r, "sear-discipline") == 0       # the old files lack what these read: nothing is rewritten
    # and reading the Record stores nothing in the cook
    awards.awards(store, today=TODAY)
    assert sorted(p.name for p in store.path(cid).iterdir()) == files_before
    assert sorted(p.name for p in store.root.iterdir() if p.is_file()) == []


def test_facts_read_from_a_real_cook_for_the_new_trophies(store):
    base = dict(plan_changes={"rest_min": 40.0}, rest_m=40)
    f = _f(store, save_cook(store, **base))
    assert (f["doors"], f["wireless"], f["hand_off_f"], f["sear_off_min"], f["rest_off_min"], f["custom_pull"]) == (0, False, None, None, 0.0, False)
    assert _f(store, save_cook(store, door_m=60, **base))["doors"] == 1
    # a rest 2 minutes over the plan is as planned, 3 is not
    assert _f(store, save_cook(store, plan_changes={"rest_min": 40.0}, rest_m=42))["rest_off_min"] == 2.0
    assert _f(store, save_cook(store, plan_changes={"rest_min": 40.0}, rest_m=43))["rest_off_min"] == 3.0
    # a Bluetooth probe is told apart by its dBm signal; the source of its readings is rtl_433
    from roastcmd.models import Signal
    ble = Reading(_at(100), "tp930-1", ProbeRole.MEAT, 100.0, "rtl_433", Signal("dbm", -70.0))
    radio = Reading(_at(100), "tp08s-9", ProbeRole.MEAT, 100.0, "rtl_433", Signal("dbfs", -20.0))
    assert _f(store, save_cook(store, extra_readings=[ble], **base))["wireless"] is True
    assert _f(store, save_cook(store, extra_readings=[radio], **base))["wireless"] is False
    after = Reading(_at(210), "tp930-1", ProbeRole.MEAT, 100.0, "rtl_433", Signal("dbm", -70.0))     # after the pull: not used
    assert _f(store, save_cook(store, extra_readings=[after], **base))["wireless"] is False
    # a hand check against the coolest meat probe, read where the probe was read closest in time to it (the probe read
    # 60 + 58 * 195 / 200 = 116.55 F at minute 195): 3 F apart agrees, 3.1 does not
    for hand, want in [(119.55, 3.0), (119.65, 3.1)]:
        typed = Reading(_at(195), "manual-meat-1", ProbeRole.MEAT, hand, "manual")
        assert round(_f(store, save_cook(store, extra_readings=[typed], **base))["hand_off_f"], 1) == want
    # the sear: planned 3 min, held 3 or 4 is within a minute, 5 is not
    for held, want in [(3, 0.0), (4, 1.0), (5, 2.0)]:
        f = _f(store, save_cook(store, plan_changes={"rest_min": 40.0, "sear_min": 3.0}, rest_m=40, sear_len=held))
        assert f["sear_off_min"] == want, f["why_not"]
    # a cook with no sear has nothing to judge
    assert _f(store, save_cook(store, **base))["sear_off_min"] is None


def test_two_ways_agree_compares_the_hand_check_with_the_probe_at_the_same_time(store):
    # a probe climbing 0.45 F a minute: 145.5 F at minute 190, 150 F at the pull (minute 200)
    base = dict(plan_changes={"rest_min": 40.0}, rest_m=40, probes=(("tp08s-1", 150.0, 155.0),))
    # a check that matches the probe when taken agrees, though it is 4.5 F below what the probe read at the pull
    same = Reading(_at(190), "manual-meat-1", ProbeRole.MEAT, 145.5, "manual")
    assert round(_f(store, save_cook(store, extra_readings=[same], **base))["hand_off_f"], 1) == 0.0
    # one 3.5 F above the probe at that moment does not agree, though it is only 1 F off the probe at the pull
    high = Reading(_at(190), "manual-meat-1", ProbeRole.MEAT, 149.0, "manual")
    assert round(_f(store, save_cook(store, extra_readings=[high], **base))["hand_off_f"], 1) == 3.5


def test_two_ways_agree_uses_the_coolest_meat_probe_and_the_last_hand_check(store):
    base = dict(plan_changes={"rest_min": 40.0}, rest_m=40, probes=(("tp08s-1", 118.0, 126.0), ("tp08s-2", 130.0, 138.0)))
    # 129.5 F is near the 130 F probe but 11 F from the 118 F one that decides the pull
    near_warm = Reading(_at(195), "manual-meat-1", ProbeRole.MEAT, 129.5, "manual")
    assert _f(store, save_cook(store, extra_readings=[near_warm], **base))["hand_off_f"] > awards.HAND_AGREE_F
    # two checks: the earlier one agrees, the last one does not, so the last decides
    early = Reading(_at(190), "manual-meat-1", ProbeRole.MEAT, 115.1, "manual")
    late = Reading(_at(197), "manual-meat-2", ProbeRole.MEAT, 125.0, "manual")
    assert _f(store, save_cook(store, extra_readings=[early, late], **base))["hand_off_f"] > awards.HAND_AGREE_F
    # a check that is older than the 10 minutes before the pull is not about the pull
    old = Reading(_at(150), "manual-meat-1", ProbeRole.MEAT, 103.5, "manual")
    assert _f(store, save_cook(store, extra_readings=[old], **base))["hand_off_f"] is None


def test_earned_on_is_the_day_of_the_dinner(store):
    late = cook(1, "2026-03-01", done=datetime(2026, 3, 1, 0, 30, tzinfo=timezone.utc))
    r = awards.evaluate([late], TODAY)
    dates = {e["earned_on"] for t in r["trophies"] for e in t["earned"]} | {e["earned_on"] for e in r["latest"]}
    assert dates == {"2026-02-28"}


def test_a_custom_pull_temperature_is_said_on_the_record_and_never_full_method(store):
    plain = _f(store, save_cook(store))
    custom = _f(store, save_cook(store, plan_changes={"pull_temp_f": 109.0}, pull_temp=109.0, probes=(("tp08s-1", 109.0, 120.0),)))
    assert plain["custom_pull"] is False and custom["counted"] and custom["custom_pull"] is True and not custom["full_method"]
    r = awards.evaluate([plain, custom], TODAY)
    assert [c["cook_id"] for c in r["custom_pull"]] == [custom["id"]]
    assert "typed in" in r["custom_pull"][0]["why"] and "safe" not in r["custom_pull"][0]["why"].lower()
    assert awards.evaluate([plain], TODAY)["custom_pull"] == []
    # a cook that does not count is not listed here: it is already in `skipped`
    assert awards.evaluate([{**custom, "counted": False, "why_not": "x"}], TODAY)["custom_pull"] == []


# ---- group tiers and Platinum (#268, rules version 9)

def _group(res: dict, gid: str) -> dict:
    return next(g for g in res["groups"] if g["id"] == gid)


def _many(n: int) -> list[dict]:
    return [cook(i, day=f"2026-{i // 28 + 1:02d}-{i % 28 + 1:02d}") for i in range(n)]


def test_the_rules_version_moved_with_the_made_it_work_trophy():   # 9 came with the group tiers
    assert awards.RULES_VERSION == 10
    assert awards.evaluate([], TODAY)["rules_version"] == 10


def test_every_group_has_its_levels_counted_from_trophies_that_are_not_hidden():
    res = awards.evaluate(_many(30), TODAY)
    assert [g["id"] for g in res["groups"]] == ["service", "accuracy", "completion", "craft", "discipline"]
    for g in res["groups"]:
        mine = [t for t in res["trophies"] if t["group"] == g["id"] and not t["hidden"] and t["id"] != "wireless-duty"]
        assert g["levels_total"] == sum(len(t["levels"]) for t in mine) > 0
        assert g["levels_earned"] == sum(len(t["earned"]) for t in mine)
        assert g["percent"] == round(100 * g["levels_earned"] / g["levels_total"])


def test_bronze_silver_and_gold_are_a_quarter_half_and_three_quarters_of_a_groups_levels():
    res = awards.evaluate([], TODAY)
    # the levels needed are fixed by the catalog: pin them so a new trophy has to move them on purpose
    assert {g["id"]: [t["need"] for t in g["tiers"]] for g in res["groups"]} == {
        "service": [5, 9, 14], "accuracy": [7, 14, 21], "completion": [2, 4, 6], "craft": [9, 17, 25], "discipline": [3, 6, 9]}
    assert [(t["name"], t["percent"]) for t in res["groups"][0]["tiers"]] == [("Bronze", 25), ("Silver", 50), ("Gold", 75)]
    assert all(g["tier"] is None and not any(t["earned"] for t in g["tiers"]) for g in res["groups"])
    # one real cook earns 7 accuracy levels, exactly Bronze there, and nothing yet elsewhere
    one = awards.evaluate([cook(1)], TODAY)
    acc = _group(one, "accuracy")
    assert acc["levels_earned"] == 7 and acc["tier"] == {"id": "bronze", "name": "Bronze"}
    assert acc["next"] == {"id": "silver", "name": "Silver", "need": 14, "left": 7}
    assert _group(one, "service")["tier"] is None and _group(one, "service")["next"]["name"] == "Bronze"


def test_wireless_duty_is_a_trophy_but_is_in_no_group_total():
    res = awards.evaluate([{**cook(i), "wireless": True} for i in range(1, 6)], TODAY)
    assert levels(res, "wireless-duty") == 2
    comp = _group(res, "completion")
    assert comp["levels_total"] == 7 and comp["levels_earned"] == sum(len(t["earned"]) for t in res["trophies"] if t["group"] == "completion" and t["id"] != "wireless-duty" and not t["hidden"])
    # a cook with no Bluetooth probe can reach Gold in Completion: 6 of the 7 levels
    assert [t["need"] for t in comp["tiers"]][-1] == 6


def test_a_tier_is_dated_by_the_cook_that_reached_it():
    res = awards.evaluate(_many(40), TODAY)
    srv = _group(res, "service")
    rows = sorted((e["earned_on"], e["cook_id"]) for t in res["trophies"] if t["group"] == "service" and not t["hidden"] for e in t["earned"])
    bronze = srv["tiers"][0]
    assert bronze["earned"] and (bronze["earned_on"], bronze["cook_id"]) == rows[bronze["need"] - 1]
    assert srv["tiers"][2]["earned_on"] is None and srv["tiers"][2]["cook_id"] is None


def test_a_hidden_trophy_is_never_needed_for_a_tier_and_never_adds_to_one():
    plain = awards.evaluate([cook(1)], TODAY)
    hog = awards.evaluate([cook(1, weight_lb=60.0)], TODAY)     # Operation Whole Hog (craft, hidden) and Heavy Lift
    assert levels(hog, "operation-whole-hog") == 1
    assert _group(hog, "craft")["levels_total"] == _group(plain, "craft")["levels_total"]
    hidden_levels = sum(len(t["levels"]) for t in hog["trophies"] if t["group"] == "craft" and t["hidden"])
    assert hidden_levels > 0
    assert _group(hog, "craft")["levels_earned"] == sum(len(t["earned"]) for t in hog["trophies"] if t["group"] == "craft" and not t["hidden"])


def test_a_recurring_award_or_an_edition_does_not_count_toward_a_group():
    res = awards.evaluate([cook(1, "2026-11-26")], date(2026, 11, 27))      # Thanksgiving, a monthly and a quarterly award as well
    assert season(res, "thanksgiving-table")["editions"]
    for g in res["groups"]:
        assert g["levels_earned"] == sum(len(t["earned"]) for t in res["trophies"] if t["group"] == g["id"] and not t["hidden"])


def _one_per_group(monkeypatch, skip: str = "", levels_in: tuple[int, ...] = (1,)):
    cat = tuple(awards.Trophy(f"t-{gid}", f"T {gid}", gid, "x", levels_in, awards.per_cook(lambda f: True))
                for gid, _ in awards.GROUPS if gid != skip)
    monkeypatch.setattr(awards, "TROPHIES", cat)


def test_platinum_is_gold_in_all_five_groups_and_is_dated_by_the_last_one(monkeypatch):
    _one_per_group(monkeypatch, levels_in=(1, 3))
    # 3 cooks: every group at level 2 of 2 is gold
    res = awards.evaluate([cook(1, "2026-12-01"), cook(2, "2026-12-02"), cook(3, "2026-12-03")], TODAY)
    assert all(g["tier"]["id"] == "gold" for g in res["groups"])
    p = res["platinum"]
    assert p["earned"] and p["groups_gold"] == 5 and p["earned_on"] == "2026-12-03" and p["cook_id"] == "c003"
    # 1 cook: level 1 of 2 is Silver (half), not Gold: no Platinum, and it says how far
    part = awards.evaluate([cook(1, "2026-12-01")], TODAY)
    assert part["platinum"]["earned"] is False and part["platinum"]["groups_gold"] == 0
    assert part["platinum"]["earned_on"] is None and part["platinum"]["cook_id"] is None


def test_platinum_needs_every_group(monkeypatch):
    _one_per_group(monkeypatch, skip="craft")
    res = awards.evaluate([cook(1)], TODAY)
    craft = _group(res, "craft")
    assert craft["levels_total"] == 0 and craft["tier"] is None and not any(t["earned"] for t in craft["tiers"])   # an empty group is not Gold
    assert res["platinum"]["earned"] is False and res["platinum"]["groups_gold"] == 4


def test_tiers_only_ever_grow_with_more_cooks():
    prev = {}
    for n in (1, 5, 12, 25, 40):
        res = awards.evaluate(_many(n), TODAY)
        for g in res["groups"]:
            assert g["levels_earned"] >= prev.get(g["id"], 0)
            prev[g["id"]] = g["levels_earned"]
        done = {g["id"]: [t["id"] for t in g["tiers"] if t["earned"]] for g in res["groups"]}
        again = awards.evaluate(_many(n) + [cook(99, "2026-12-30", full_method=False)], TODAY)
        for g in again["groups"]:
            assert [t["id"] for t in g["tiers"] if t["earned"]] >= done[g["id"]]       # a later cook never takes a tier back


def test_a_cook_that_is_not_full_method_adds_no_accuracy_level_so_no_tier_for_pulling_early():
    res = awards.evaluate([cook(1, full_method=False, error_min=0.0, pull_after_reached_min=-30.0)], TODAY)
    assert _group(res, "accuracy")["levels_earned"] == 0 and _group(res, "accuracy")["tier"] is None
    assert _group(res, "discipline")["tier"] is None


def test_group_text_has_no_loss_language_and_no_safety_wording():
    res = awards.evaluate(_many(12), TODAY)
    text = json.dumps({"groups": res["groups"], "platinum": res["platinum"]}).lower()
    for word in ("safe", "certified", "approved", "lost", "missed", "broken", "fell", "behind", "fast", "quick", "early", "lower"):
        assert word not in text, word


def test_group_tiers_apply_to_cooks_logged_before_they_existed(store):
    """Nothing is stored per cook: cooks already on disk earn a tier from the files they have, and reading the Record writes nothing."""
    ids = [save_cook(store, plan_changes={"rest_min": 40.0}, rest_m=40) for _ in range(5)]
    before = {c: sorted(p.name for p in store.path(c).iterdir()) for c in ids}
    assert all(_f(store, c)["full_method"] for c in ids)
    res = awards.awards(store, today=TODAY)
    disc = _group(res, "discipline")       # Full Rest and Rest as Planned reach level 2 on the fifth cook: 4 of 11 levels, past a quarter
    assert (disc["levels_earned"], disc["tier"]) == (4, {"id": "bronze", "name": "Bronze"})
    assert disc["tiers"][0]["cook_id"] in ids and disc["tiers"][0]["earned_on"]
    assert {c: sorted(p.name for p in store.path(c).iterdir()) for c in ids} == before
    assert sorted(p.name for p in store.root.iterdir() if p.is_file()) == []


def test_every_award_has_its_pictures_and_no_picture_is_left_over():
    """One picture per level: a medal by its number, a coin by its metal (gold is the top level). web/js/badges.js picks them the same way."""
    web = Path(__file__).resolve().parents[1] / "web"
    medals = set(re.findall(r"'([a-z0-9-]+)'", (web / "js" / "badges.js").read_text(encoding="utf-8").split("new Set([")[1].split("])")[0]))
    levels = {t.id: len(t.levels) for t in awards.TROPHIES} | {c.id: 1 for c in (*awards.SEASONAL, *awards.LIMITED)}
    levels |= {c["id"]: c["top"] for c in awards.evaluate([], TODAY)["recurring"]}
    want = {"platinum.webp"}
    for aid, top in levels.items():
        metals = ["gold", "silver", "bronze"][:top]
        want |= {f"{aid}-{n}.webp" for n in range(1, top + 1)} if aid in medals else {f"{aid}-{m}.webp" for m in metals}
    assert medals <= set(levels)
    assert {p.name for p in (web / "trophies").glob("*.webp")} == want
