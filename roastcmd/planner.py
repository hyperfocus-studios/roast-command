"""Dinner-time planning on top of the heat model.

Timeline (Alton Brown style reverse sear):
    low oven (~200 F) until the core reaches pull temp (~118 F)
    -> rest (tented, carryover is small at low oven temps)
       while the oven heats to the sear temp (~500 F) -> short sear -> dinner.

dinner_ready = pull + max(rest, sear_preheat) + sear: the oven preheats during the rest. We aim for the low roast to finish
``buffer_min`` before it strictly needs to, so the target pull time is
dinner_time - buffer - max(rest, preheat) - sear. The buffer only guides the oven: the status and every number shown are
measured against the dinner time itself (#262).

A plan with ``sear_min`` 0 has no sear: pull, rest, serve.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Callable

import numpy as np

from .models import CookPlan, Recommendation, Roast, Status
from .physics import (H_REST_TENTED, H_REST_UNCOVERED, H_SEAR, c2f, default_params, end_map, f2c, first_crossing, simulate,
                      temp_at)
from .fit import PRIOR_SD_LOG_H, PRIOR_SD_LOG_R, structural_sd_min
from .physics import with_fit
from .oven import OvenSchedule, nominal_air
from .limits import PULL_TEMP_F
from .profiles import CUTS, fixed_carryover_f, safe_temp_f, serve_min_pull_f, serve_rise_share, timing_checked

GRAY_BAND_THRESHOLD_F = 145.0
MIN_CHANGE_F = 10.0
HYSTERESIS_F = 10.0
MIN_GAIN_MIN = 2.0          # an oven change, or a new one in place of the one advised, gets this much closer to dinner
KEEP_GAIN_MIN = 1.0         # advice already given stands while it gets at least this much closer
MIN_REMAINING_FOR_CHANGE_MIN = 40.0
AHEAD_SLACK_MIN = 10.0      # finishing early is cheap: the roast can rest/hold longer
# The range shown before the cook (setup_range_minutes). With the fitter's priors at full size, a range that says 80%
# held 90-98% of simulated prime ribs. At this share it holds about 80% with the oven left alone (somewhat more if the
# cook follows the oven advice), and all five roasts logged so far.
SETUP_SD_SHARE = 0.55
ADVICE_AT = 0.4             # share of the roast gone at the first oven change; median 0.39 in those simulations
# A late start has almost no margin while the median beats dinner by less than this share of the slow side shown (p90 -
# median). Over eight cooks of six cuts, dinner is then late in 40-53% of simulated roasts with the oven left alone. A
# share of the buffer would not do: many plans have none, and with 15 min left a big rib roast is late in 42% but a
# chicken in 26%.
NO_MARGIN_SHARE = 0.15
PRIOR_STEPS = 16 * 60       # minutes the uncalibrated model runs


def has_sear(plan: CookPlan) -> bool:
    return plan.sear_min > 0


def shows_gray_band(plan: CookPlan, cut: str) -> bool:
    """The gray (overcooked) band is a beef idea: it only means something when the center is pulled below it.
    A cut with a safe temperature (pork, poultry) has to get about that hot all through. Decided by the roast's
    cut, as the pages do (`profile.safe_temp_f`), so that a cook saved without a profile id gets the same answer."""
    return plan.pull_temp_f < GRAY_BAND_THRESHOLD_F and safe_temp_f(cut) is None


def rest_minutes(plan: CookPlan) -> float:
    """How long the roast really rests. The oven preheats for the sear during the rest, so the longer one counts."""
    return max(plan.rest_min, plan.sear_preheat_min) if has_sear(plan) else plan.rest_min


# How long after the pull a rest may be stretched to wait for dinner before the sear (CookEngine.rest_end, #398), for every cut.
# A longer planned rest wins. A food-safety choice: do not raise it toward 2 hours, and never show it as a safe time. No source
# covers a rest between oven and sear, so none of these settles it:
# - USDA: no more than 2 hours between 40 and 140 F, 1 hour if the air is above 90 F. The sear, the final rest and the meal use
#   the other 30 min. It does not say when the clock starts.
#   https://www.fsis.usda.gov/food-safety/safe-food-handling-and-preparation/food-safety-basics/danger-zone-40f-140f
# - FSIS Stabilization Guideline (2021), Table 1, for processors cooling fully cooked meat and poultry, pork included: 130 to
#   80 F in 1.5 hours at most. Beef pulled below 130 F is not fully cooked in its terms, and for meat held hot it is stricter.
#   https://ncagr.gov/meat-poultry-inspection/Appendix-B12-2021/download
# - A reverse-sear recipe (Lynne Curry, Fine Cooking) rests a beef roast under foil for up to 2 hours before the sear. Beef only.
#   https://www.ajc.com/lifestyles/food--cooking/reverse-sear-your-prime-rib-with-this-genius-trick/VnI3cdpBFVjdoVhFuUaFKI/
# A shorter limit would not get the roast eaten sooner: it would wait after the sear instead, until the same dinner time.
MAX_STRETCHED_REST_MIN = 90.0

# A stretched rest that leaves the center this far (F) below where it was at the pull is one to warn about: the roast will be cool at
# dinner (CookEngine.rest_oven, `cool`). It is about how the roast eats, not about food safety. By the model, small roasts pass it (tri-tip, a
# 4 lb pork loin) and large ones do not.
COOL_BELOW_PULL_F = 10.0

# Minutes a seared roast stands before it is carved: its center goes on rising for that long at least.
STAND_MIN = 10


def post_pull_minutes(plan: CookPlan) -> float:
    """Pull to dinner."""
    return rest_minutes(plan) + (plan.sear_min if has_sear(plan) else 0.0)


def target_pull_time(plan: CookPlan) -> datetime | None:
    if plan.dinner_time is None:
        return None
    return plan.dinner_time - timedelta(minutes=plan.buffer_min + post_pull_minutes(plan))


def dinner_ready_from_pull(plan: CookPlan, pull: datetime | None) -> datetime | None:
    return None if pull is None else pull + timedelta(minutes=post_pull_minutes(plan))


def status_tolerance_min(remaining_min: float) -> float:
    """On-track band: +/-10 min near the end, up to +/-20 min with hours to go."""
    return float(np.clip(0.1 * max(remaining_min, 0.0), 10.0, 20.0))


def classify(minutes_vs_target: float | None, remaining_min: float, enough_data: bool, buffer_min: float = 0.0) -> Status:
    """``minutes_vs_target`` is against the dinner time. Ahead is earlier than the plan's own buffer, behind is late for
    dinner itself, each by more than the band: a cook that goes to plan is on track, before and after the pull (#262)."""
    if not enough_data:
        return Status.INSUFFICIENT_DATA
    if minutes_vs_target is None:
        return Status.ON_TRACK
    tol = status_tolerance_min(remaining_min)
    if minutes_vs_target > tol + buffer_min:
        return Status.AHEAD
    if minutes_vs_target < -tol:
        return Status.BEHIND
    return Status.ON_TRACK


def round5(x: float) -> float:
    return float(5 * round(x / 5))


def gray_band_note(sp_now: float, sp_new: float) -> str:
    return f"Expect a {'thinner' if sp_new < sp_now else 'thicker'} overcooked edge."


@dataclass
class SetpointOutcome:
    setpoint_f: float
    pull: datetime | None
    gray_band_in: float


def recommend(plan: CookPlan, now: datetime, current_sp: float, pull_median: datetime | None,
              remaining_min: float, outcome_for: Callable[[float], SetpointOutcome],
              last_rec_sp: float | None, enough_data: bool, cut: str = "prime_rib",
              pull_due: bool = False) -> Recommendation | None:
    """Recommend an oven set point (or holding) to hit dinner_time - buffer. The reason counts from dinner_time, like the
    status beside it, and names the buffer when that is all a hotter oven would win back (#262).

    Changes < MIN_CHANGE_F, or that gain less than MIN_GAIN_MIN, are not recommended, and set points are rounded to 5 F.
    A previously recommended (not yet applied) set point is kept until one HYSTERESIS_F away gets MIN_GAIN_MIN closer:
    late in a roast the oven hardly moves the pull, and the advice must not fade while the cook gets to it (#198). Once
    it gains less than KEEP_GAIN_MIN, the reason says that it is too late.

    ``pull_due``: the model says the roast is already at its pull temp, so nothing may tell the cook to wait (#195).
    """
    target = target_pull_time(plan)
    if target is None or pull_median is None or not enough_data:
        return None
    diff = (target - pull_median).total_seconds() / 60.0   # + = ahead of the plan, buffer included: picks the oven
    vs_dinner = diff + plan.buffer_min                     # + = ahead of dinner: what the cook reads
    tol = status_tolerance_min(remaining_min)
    hold = Recommendation(oven_setpoint_f=current_sp, action=f"Keep oven at {current_sp:.0f} F",
                          reason=_diff_text(vs_dinner) + ".")
    sear = has_sear(plan)
    # food safety: without a sear to finish the cooking, a roast late for its plan always gets this, also when dinner is on track
    care = "" if sear else " The pull is about due, so go by the thermometer." if pull_due else " Don't pull early."
    catch_up = "When you pull, start the sear preheat and shorten the rest." if sear else f"Dinner will be a little late.{care}"
    ahead_tol = tol + AHEAD_SLACK_MIN
    if -tol <= diff <= ahead_tol:
        return hold
    said = _diff_text(vs_dinner)
    if diff < 0 and vs_dinner > -1:
        said += f", short of your {plan.buffer_min:.0f} min buffer"
    dinner_late = vs_dinner < -tol      # as `classify` has it; else only the buffer is at stake, and dinner is on track
    todo = (f"Rest roast longer after the pull, up to {90 if sear else 30} min. Roast is {vs_dinner:.0f} min early." if diff > 0
            else catch_up if dinner_late else f"{said}.{care}")
    too_late = replace(hold, reason=f"{todo} Too late for an oven change to help.")
    if remaining_min < MIN_REMAINING_FOR_CHANGE_MIN:
        return too_late
    lo, hi = plan.oven_min_f, plan.oven_max_f
    if diff < 0 and current_sp >= hi:
        hold.reason = f"{said}. The oven is already as hot as the plan allows." + (f" {catch_up}" if dinner_late else care)
        return hold
    # The oven can be set outside the plan's limits, so the limits alone could lower it for a late cook
    # or raise it for an early one.
    cands = [float(s) for s in np.arange(round5(lo), round5(hi) + 0.1, 5.0)
             if lo <= s <= hi and (s >= current_sp if diff < 0 else s <= current_sp)]
    if not cands:
        return hold

    def miss(s: float) -> float:
        pull = outcome_for(s).pull
        return 1e9 if pull is None else abs((target - pull).total_seconds() / 60.0)
    sp = min(cands, key=lambda s: miss(s) + 0.02 * abs(s - current_sp))  # tie-break toward the smaller change
    stay = miss(current_sp)
    if (last_rec_sp in cands and abs(last_rec_sp - current_sp) >= MIN_CHANGE_F and stay - miss(last_rec_sp) >= KEEP_GAIN_MIN
            and (abs(sp - last_rec_sp) < HYSTERESIS_F or miss(last_rec_sp) - miss(sp) < MIN_GAIN_MIN)):
        sp = last_rec_sp
    elif stay < 1e9 and stay - miss(sp) < MIN_GAIN_MIN and any(abs(s - current_sp) >= MIN_CHANGE_F for s in cands):
        return too_late
    if abs(sp - current_sp) < MIN_CHANGE_F:
        return hold
    best = outcome_for(sp)
    verb = "Raise" if sp > current_sp else "Lower"
    new_diff = (target - best.pull).total_seconds() / 60.0 if best.pull else None
    reason = said
    if new_diff is not None:
        reason += f"; at {sp:.0f} F: {_diff_text(new_diff + plan.buffer_min).lower().replace('projected ', '')}"
    reason += "."
    if sp >= hi and diff < 0 and new_diff is not None and new_diff < -tol:   # the hottest oven is still late for the plan
        reason += f" {catch_up}" if new_diff + plan.buffer_min < -tol else care
    if sp <= lo and diff > 0 and (new_diff or 0) > tol:
        reason += " Still early at the minimum: plan a longer rest."
    return Recommendation(oven_setpoint_f=sp, action=f"{verb} oven to {sp:.0f} F now",
                          reason=reason,
                          gray_band_note=gray_band_note(current_sp, sp)
                          if shows_gray_band(plan, cut) else "")


def _diff_text(diff: float) -> str:
    if abs(diff) < 1:
        return "Projected right on the dinner target"
    return f"Projected {abs(diff):.0f} min {'ahead of' if diff > 0 else 'behind'} the dinner target"


# ---------------------------------------------------------------- serving temperature

def serve_target_f(plan: CookPlan, cut: str) -> float | None:
    """The serving temperature the pull is worked out from. None = pull at plan.pull_temp_f as entered."""
    return plan.serve_temp_f if serve_rise_share(cut) is not None else None


def counted_rise_f(cut: str, model_rise_f):
    """The rise after the pull (F) a serving temperature counts on, from the model's rise.

    The cut's share of it, or its rule-of-thumb carryover if that is more, but never more than the model's own rise
    (a short rest, or one that ends after the roast has cooled). Never negative: a rest long enough to cool the
    roast must not make it cook past the serving temperature.
    """
    rise = np.maximum(0.0, np.asarray(model_rise_f, float))
    return np.minimum(rise, np.maximum(fixed_carryover_f(cut) or 0.0, (serve_rise_share(cut) or 0.0) * rise))


def min_pull_f(cut: str) -> float:
    """The lowest pull temp a serving temperature may lead to."""
    return max(PULL_TEMP_F[0], serve_min_pull_f(cut) or 0.0)


def low_pull_note(cut: str, pull_f: float) -> str:
    """What to say about a pull worked out from a serving temperature that is below what a typed pull temp may be ("" if
    it isn't): when it is safe to eat."""
    safe, fixed = safe_temp_f(cut), fixed_carryover_f(cut)
    if safe is None or fixed is None or pull_f + fixed >= safe:
        return ""
    return (f"That pull is under {safe - fixed:.0f} F, so don't carve until the coolest probe has read {safe:.0f} F "
            "after the pull.")


# ---------------------------------------------------------------- a tapered cut in a hotter oven (#158)
# The thin end of a tapered cut (Cut.taper) is ahead of the thick part when the probe there reaches the pull, and more so
# the hotter the oven. Simulated with profile_check's solver as a 1.9 in and a 1.2 in piece of tri-tip, the gap grew at
# every step from 220 to 300 F. No logged cook has measured a thin end, so no text gives a number of degrees.

def _tapered(cut: str) -> bool:
    c = CUTS.get(cut)
    return c is not None and c.taper > 1


def uneven_setup_note(cut: str, oven_f: float, usual_oven_f: float) -> str:
    """For setup: a tapered cut in an oven hotter than its profile's own ("" otherwise). There is no measured limit to
    warn from, and a warning at the profile's own oven would be on every cook."""
    if not _tapered(cut) or oven_f <= usual_oven_f:
        return ""
    return (f"For a more even roast, set the oven to {usual_oven_f:.0f} F. "
            "The hotter the oven, the more done the thin end.")


def with_uneven_note(rec: Recommendation, from_f: float, cut: str) -> Recommendation:
    """The advice, with what a hotter oven costs a tapered cut added to its trade-off. `from_f`: the oven it would replace."""
    if not _tapered(cut) or rec.oven_setpoint_f <= from_f:
        return rec
    note = "Thin end will be more done."       # short: the cook page shows two lines
    return replace(rec, gray_band_note=f"{rec.gray_band_note} {note}".strip())


def serve_rises_f(params, fld_c: np.ndarray, rho: float, plan: CookPlan) -> tuple[np.ndarray, np.ndarray]:
    """For each row of a simulated field, the model's rise (F) at rho of a roast pulled then: (by the end of the rest, by
    the time it is carved). With a sear it is carved STAND_MIN after it, else at the end of the rest.

    A sear never counts as less than none: for a thin roast resting bare the model has it cool through the sear and the
    stand (tri-tip: 4 F), which no cook has shown, and believing it would pull the roast hotter."""
    rest = _rest_params(params, plan.rest_uncovered)
    start, room = temp_at(fld_c, rho), f2c(REST_ROOM_F)

    def rise(M: np.ndarray, c: np.ndarray) -> np.ndarray:
        return (fld_c @ temp_at(M.T, rho) + temp_at(c[None, :], rho)[0] - start) * 9 / 5
    M, c = end_map(rest, np.full(max(0, round(rest_minutes(plan))), room))
    in_rest = rise(M, c)
    if not has_sear(plan):
        return in_rest, in_rest
    sear = replace(with_fit(params, 1.0, H_SEAR / params.h), evap_frac=0.0, evap_wm2=0.0)
    for p, air, minutes in ((sear, f2c(plan.sear_oven_f), plan.sear_min), (rest, room, STAND_MIN)):
        M2, c2 = end_map(p, np.full(max(0, round(minutes)), air))
        M, c = M2 @ M, M2 @ c + c2
    return in_rest, np.maximum(in_rest, rise(M, c))


def pull_temps_f(params, fld_c: np.ndarray, rho: float, plan: CookPlan, cut: str) -> np.ndarray:
    """For each row of a simulated field: the temperature at rho from which a roast pulled then is served at
    the serving temperature. The hotter the oven has been, the bigger the rise and the lower this is.

    The probe comes out for the sear, so a cut with a safe temperature must get there in the rest already: the sear's
    rise never lowers the pull below that."""
    in_rest, at_carving = serve_rises_f(params, fld_c, rho, plan)
    pulls = np.maximum(min_pull_f(cut), serve_target_f(plan, cut) - counted_rise_f(cut, at_carving))
    safe = safe_temp_f(cut)
    return pulls if safe is None else np.maximum(pulls, safe - counted_rise_f(cut, in_rest))


def pull_step(params, fld_c: np.ndarray, rho: float, plan: CookPlan, cut: str, i0: int = 0
              ) -> tuple[float | None, float]:
    """(step, pull temp F): the first step from i0 on at which the roast can be pulled, None if there is none."""
    s = temp_at(fld_c, rho)[i0:]
    grid = np.arange(i0, i0 + len(s), dtype=float)
    if serve_target_f(plan, cut) is None:
        return first_crossing(grid, s, f2c(plan.pull_temp_f)), plan.pull_temp_f
    pulls = pull_temps_f(params, fld_c[i0:], rho, plan, cut)
    step = first_crossing(grid, c2f(s) - pulls, 0.0)
    return step, float(pulls[-1] if step is None else np.interp(step, grid, pulls))


# ---------------------------------------------------------------- pre-cook planning

def _prior_inputs(roast: Roast, plan: CookPlan, oven_f: float, start_f: float | None, steps: int):
    """(params, start temp C, air C) of the uncalibrated model."""
    start = start_f if start_f is not None else (roast.start_temp_f if roast.start_temp_f is not None else 38.0)
    sched = OvenSchedule(t_in=datetime(2000, 1, 1), setpoints=[(datetime(2000, 1, 1), oven_f)],
                         preheated=not plan.cold_start)
    return default_params(roast, plan.convection), f2c(start), f2c(nominal_air(sched, steps, walls=True))


def prior_pull_temp_f(roast: Roast, plan: CookPlan, oven_f: float, start_f: float | None = None) -> float:
    """The pull temp to expect before the cook: plan.pull_temp_f, or worked out from the serving temperature."""
    if serve_target_f(plan, roast.cut) is None:
        return plan.pull_temp_f
    p, start, air = _prior_inputs(roast, plan, oven_f, start_f, PRIOR_STEPS)
    return pull_step(p, simulate(p, start, air), 0.0, plan, roast.cut)[1]


def _prior_draws(roast: Roast, plan: CookPlan, oven_f: float, start_f: float | None, k: int, seed: int,
                 sd_share: float = 1.0):
    """k possible roasts from the prior, the first one the model's best guess: (their thermal params, minutes to
    the pull with the oven left at oven_f, a standard normal for each to scale the model-form error with)."""
    base, start, air = _prior_inputs(roast, plan, oven_f, start_f, PRIOR_STEPS)
    rng = np.random.default_rng(seed)
    params, times = [], []
    for i in range(k):
        zr, zh = (0.0, 0.0) if i == 0 else rng.standard_normal(2) * sd_share
        p = with_fit(base, float(np.exp(zr * PRIOR_SD_LOG_R)), float(np.exp(zh * PRIOR_SD_LOG_H)))
        tc, _ = pull_step(p, simulate(p, start, air), 0.0, plan, roast.cut)
        params.append(p)
        times.append(tc if tc is not None else PRIOR_STEPS)
    return params, np.array(times, float), rng.standard_normal(k)


def prior_cook_minutes(roast: Roast, plan: CookPlan, oven_f: float, start_f: float | None = None,
                       k: int = 60, seed: int = 3) -> tuple[float, float, float] | None:
    """(p10, p50, p90) minutes from roast-in to pull, from the prior.

    Preheated oven by default; plan.cold_start = roast in a cold oven that is then turned on
    (time counted from switching the oven on). The range is cautious (see SETUP_SD_SHARE): the put-in time is
    planned from it.
    """
    _, t, z = _prior_draws(roast, plan, oven_f, start_f, k, seed)
    t = t + z * structural_sd_min(float(np.median(t)))
    p10, p50, p90 = np.percentile(t, [10, 50, 90])
    return float(p10), float(p50), float(p90)


def slow_side_minutes(p50: float, p90: float) -> float:
    """Minutes to allow for the roast: on the slow side (p75-ish), so we finish early rather than late."""
    return p50 + 0.5 * (p90 - p50)


def setup_range_minutes(roast: Roast, plan: CookPlan, oven_f: float, prior: tuple[float, float, float],
                        steered: bool, start_f: float | None = None, k: int = 60, seed: int = 3) -> tuple[float, float]:
    """(p10, p90) minutes from roast-in to pull to show before the cook. ``prior`` is prior_cook_minutes for the same
    cook; the put-in time is planned from it, not from this.

    steered: the roast goes in at the planned time and the cook follows the oven advice. Once the probes have shown
    how fast this roast cooks, one that would miss the planned pull by more than `recommend` tolerates gets one oven
    change, as far as the plan's oven limits allow, unless too little time is left for `recommend` to advise one. A
    changed roast keeps only the model-form error of the time after the change; the others keep all of it.
    False = the oven is left at oven_f: no dinner time, so no advice, or the planned put-in time has passed.
    """
    _, p50, p90 = prior
    share = SETUP_SD_SHARE if timing_checked(roast.cut) else 1.0
    params, t, z = _prior_draws(roast, plan, oven_f, start_f, k, seed, share)
    out = t + z * structural_sd_min(float(np.median(t)))
    if steered:
        change = round(ADVICE_AT * p50)
        target, tol = slow_side_minutes(p50, p90), status_tolerance_min(p50 - change)
        _, start, _ = _prior_inputs(roast, plan, oven_f, start_f, 1)
        t0 = datetime(2000, 1, 1)

        def air_to(sp: float) -> np.ndarray:
            sched = OvenSchedule(t_in=t0, setpoints=[(t0, oven_f), (t0 + timedelta(minutes=change), sp)],
                                 preheated=not plan.cold_start)
            return f2c(nominal_air(sched, PRIOR_STEPS, walls=True))
        hottest, coolest = max(oven_f, plan.oven_max_f), min(oven_f, plan.oven_min_f)
        hot, cool = air_to(hottest), air_to(coolest)
        for i, p in enumerate(params):
            late = out[i] > target + tol
            left = out[i] - change
            room = hottest - oven_f if late else oven_f - coolest
            if (room < MIN_CHANGE_F or left < MIN_REMAINING_FOR_CHANGE_MIN
                    or not (late or out[i] < target - tol - AHEAD_SLACK_MIN)):
                continue
            tc, _ = pull_step(p, simulate(p, start, hot if late else cool), 0.0, plan, roast.cut)
            limit = tc if tc is not None else PRIOR_STEPS   # the pull with the oven at its limit from now on
            limit += out[i] - t[i]                          # the model-form error is there at any oven temperature
            steered_to = target + z[i] * structural_sd_min(left)
            out[i] = max(steered_to, limit) if late else min(steered_to, limit)
    lo, hi = np.percentile(out, [10, 90])
    return min(float(lo), p50), max(float(hi), p50)


def put_in_time(roast: Roast, plan: CookPlan, oven_f: float | None = None) -> dict | None:
    """When to put the roast in at oven_f to hit dinner_time - buffer (median plan)."""
    oven_f = oven_f or plan.low_oven_f
    tgt = target_pull_time(plan)
    q = prior_cook_minutes(roast, plan, oven_f)
    if tgt is None or q is None:
        return None
    p10, p50, p90 = q
    plan_min = slow_side_minutes(p50, p90)
    return {"oven_f": oven_f, "cook_min_p10": p10, "cook_min_p50": p50, "cook_min_p90": p90,
            "put_in_at": tgt - timedelta(minutes=plan_min), "target_pull": tgt}


def oven_for_start(roast: Roast, plan: CookPlan, start: datetime, start_f: float | None = None) -> dict | None:
    """The oven for a roast put in at `start`, after the planned put-in time (`put_in_time`): the planned oven while its
    median still makes dinner, else the coolest hotter one (5 F steps within the plan's limits) whose median does.

    It goes by the median: the slow side would ask for a much hotter oven one minute after the planned one was still
    fine. ``late``: the planned oven would miss dinner. ``feasible``: the oven returned would not. Both are about dinner
    itself, so a late start may use up the buffer (``buffer_used_min``, at the planned oven). `recommend` aims at dinner
    minus the buffer, so once the roast is in it can ask for a hotter oven to win that back, with the status on track. ``no_margin``: not late, but
    about an even chance of it if the oven stays as planned (`NO_MARGIN_SHARE`).
    """
    tgt = target_pull_time(plan)
    if tgt is None:
        return None
    avail = (tgt - start).total_seconds() / 60.0 + plan.buffer_min
    planned = float(plan.low_oven_f)

    def median(oven_f: float) -> float:
        return prior_cook_minutes(roast, plan, oven_f, start_f)[1]
    prior = prior_cook_minutes(roast, plan, planned, start_f)
    at_planned = p50 = prior[1]
    oven_f, late, no_margin = planned, at_planned > avail, False
    if not late and avail - at_planned < NO_MARGIN_SHARE * (prior[2] - at_planned):    # the range shown is no wider
        slow = setup_range_minutes(roast, plan, planned, prior, False, start_f)[1]
        no_margin = avail - at_planned < NO_MARGIN_SHARE * (slow - at_planned)
    hotter = [s for s in np.arange(round5(planned), plan.oven_max_f + 0.1, 5.0).tolist() if s > planned]
    if late and hotter:
        oven_f, p50 = hotter[-1], median(hotter[-1])
        lo, hi = 0, len(hotter) - 1
        while p50 <= avail and lo < hi:     # every oven tried costs a full set of simulations, so halve the range
            mid = (lo + hi) // 2
            m = median(hotter[mid])
            if m <= avail:
                hi, oven_f, p50 = mid, hotter[mid], m
            else:
                lo = mid + 1
    return {"oven_f": oven_f, "available_min": avail, "cook_min_p50": p50, "late": late, "feasible": p50 <= avail,
            "no_margin": no_margin,
            "buffer_used_min": min(plan.buffer_min, max(0.0, at_planned - (avail - plan.buffer_min))),
            "latest_start": start + timedelta(minutes=avail - at_planned)}


def oven_start_text(plan: CookPlan) -> str:
    return "cold oven, then turn it on" if plan.cold_start else "preheated"


REST_ROOM_F = 70.0
REST_CURVE_EXTRA_MIN = 45   # the rest curve runs this long past rest_min, for a peak after the planned rest


def _rest_params(params, uncovered: bool):
    """The roast resting at room temperature. The wet surface keeps evaporating during the rest, which is
    included as a steady surface loss."""
    h_rest = H_REST_UNCOVERED if uncovered else H_REST_TENTED
    return replace(with_fit(params, 1.0, h_rest / params.h), evap_frac=0.7 if uncovered else 0.5,
                   t_wb_c=18.0, evap_wm2=0.0)


def rest_rise_f(params, field_at_pull_c: np.ndarray, rho: float, rest_min: float,
                room_f: float = REST_ROOM_F, uncovered: bool = False) -> np.ndarray:
    """Model rise (F) at radial position rho during the rest, one value a minute from the pull.

    Runs REST_CURVE_EXTRA_MIN past rest_min, so a peak after the planned rest is still in it.
    """
    p = _rest_params(params, uncovered)
    steps = int(max(rest_min, 1) + REST_CURVE_EXTRA_MIN)
    fld = simulate(p, field_at_pull_c, np.full(steps, f2c(room_f)), evap=True)
    s = c2f(temp_at(fld, rho))
    return s - s[0]


def wait_change_f(params, field_at_pull_c: np.ndarray, rho: float, plan: CookPlan) -> np.ndarray:
    """Model change (F) at radial position rho in a rest stretched for a later dinner, one value a minute from the pull to
    MAX_STRETCHED_REST_MIN: as the plan rests the roast until the planned rest is over, then under foil, as the cook is told."""
    planned = min(max(0, round(plan.rest_min)), round(MAX_STRETCHED_REST_MIN))
    room = f2c(REST_ROOM_F)
    first = simulate(_rest_params(params, plan.rest_uncovered), field_at_pull_c, np.full(planned, room))
    then = simulate(_rest_params(params, False), first[-1], np.full(round(MAX_STRETCHED_REST_MIN) - planned, room))
    s = c2f(temp_at(np.vstack([first, then[1:]]), rho))
    return s - s[0]


def carryover_f(params, field_at_pull_c: np.ndarray, rho: float, rest_min: float,
                room_f: float = REST_ROOM_F, uncovered: bool = False) -> tuple[float, float, float]:
    """Carryover during a tented rest at radial position rho.

    Returns (rise at end of rest F, peak rise F, minutes to peak).
    """
    s = rest_rise_f(params, field_at_pull_c, rho, rest_min, room_f, uncovered)
    i = int(np.argmax(s))
    j = int(min(len(s) - 1, round(rest_min)))
    return float(s[j]), float(s[i]), float(i)
