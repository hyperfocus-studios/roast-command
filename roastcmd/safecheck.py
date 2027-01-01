"""Has the meat reached the safe temperature? One rule for the live page and the debrief (#224, #235).

A typed-in line can hold readings from different spots, so its hand checks from the 10 minutes before the pull and
those in the rest are judged together, by the rule in `spikes.safe_peaks`: the lowest one counts unless a later one
rose slowly enough or the lowest is over 10 minutes old (#346, #424). So neither a low check just before the pull nor a
low one in the rest is hidden by a warmer spot.

A low check from before the pull is left out only if it was in line with a probe that reached the safe temperature in
the rest, and so was every other check on its line in those 10 minutes. One that read lower may have found a colder
spot, and a later check that was in line does not undo that. A probe that jumped before it got there may be in another
spot than it was at the check, even if a hand check agreed with it since.

A radio probe that was used and then went silent below the safe temperature, with no reading at the pull or in the rest,
is not confirmed (#579): see `silent_probes`.

A typed-in line that jumped is left out, but a hand check on it after the jump is a new look at the meat: a low one
keeps the result at NOT SAFE YET even when another check settled the jump (#679).

A probe position the cook confirmed (#455) does not count as a check: both callers pass `CookEngine.unchecked_moves`.
"""
from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta

from .models import Reading
from .spikes import AGREE_F, CHECK_FOR, HAND_OLD, SAME_SPOT_FOR, ProbeMove, safe_peaks

RECENT = timedelta(minutes=10)   # how old a reading may be and still say "at that moment"


def around_pull(rs: list[Reading], pull: datetime, end: datetime | None) -> tuple[list[Reading], list[Reading], Reading | None]:
    """One probe's readings: (up to the pull, in the rest, the one that says what it read at the pull).

    The rest ends at `end` (the sear, or done): what a probe reads after it is not carryover."""
    before = [r for r in rs if r.t <= pull]
    rest = [r for r in rs if r.t > pull and (end is None or r.t < end)]
    return before, rest, (before[-1] if before and pull - before[-1].t <= RECENT else None)


def safe_result(readings: Iterable[Reading], meat_ids: Iterable[str], trusted: list[Reading], moves: dict[str, ProbeMove],
                jumps: dict[str, datetime], pull: datetime, end: datetime | None, safe_f: float,
                held: dict[str, tuple[Reading, list[Reading]]] | None = None) -> tuple[dict[str, float], ProbeMove | None, list[Reading]]:
    """(highest temperature per probe that counts, the move that still needs a hand check, the hand checks left out).

    `readings`: all the meat readings logged so far; `trusted`, `moves`, `jumps`: from `spikes.moved_probes` and
    `CookEngine.first_jumps` for the same time. `held`: see `spikes.safe_peaks`."""
    readings = list(readings)
    ok = {id(r) for r in trusted if not ((m := moves.get(r.probe_id)) and m.began is not None and r.t > m.began)}
    counted: set[int] = set()   # ids of the readings at the pull and in the rest, and the hand checks judged with them
    in_rest: set[int] = set()
    early: dict[str, list[Reading]] = {}   # per typed-in line: its checks shortly before the pull
    for pid in meat_ids:
        rs = [r for r in readings if r.probe_id == pid]
        before, rest, at_pull = around_pull(rs, pull, end)
        by_hand = all(r.source == "manual" for r in rs)
        now = rest if by_hand and rest else [r for r in (at_pull, *rest) if r is not None]
        counted |= {id(r) for r in now}
        in_rest |= {id(r) for r in rest}
        # An earlier check only counts next to a later one that does: a safe one must not stand in for a line that has
        # moved since. One over HAND_OLD before the newest is replaced by any later one, so leave it out here: else it
        # would also hide the later ones that were judged against it.
        newest = next((r for r in reversed(now) if id(r) in ok), None)
        if by_hand and newest is not None:
            early[pid] = [r for r in before if pull - r.t <= RECENT]
            counted |= {id(r) for r in early[pid] if newest.t - r.t <= HAND_OLD}
    # two passes: the first finds the lines that a low check holds back, the one at the end judges without the checks left out
    lines: dict[str, tuple[Reading, list[Reading]]] = {}
    safe_peaks([r for r in trusted if id(r) in counted], moves, safe_f, lines)
    confirmed = {r.probe_id for r in trusted if id(r) in in_rest and r.temp_f >= safe_f
                 and not (r.probe_id in jumps and jumps[r.probe_id] <= r.t)
                 and r.probe_id in lines and lines[r.probe_id][0].temp_f >= safe_f}   # not a line that a low check holds back
    sure = [r for r in trusted if r.probe_id in confirmed]
    skipped = []
    for pid, checks in early.items():
        low = lines[pid][0] if pid in lines else None
        # one at the pull itself counts, as it does on the live page
        if (low is not None and low.temp_f < safe_f and low.t < pull and not any(c.t == pull for c in checks)
                and all(in_line(c, sure) for c in checks)):
            skipped.append(low)
            counted -= {id(c) for c in checks}
    # safe_peaks still counts one that disagreed with a probe that may have moved
    highest, doubt = safe_peaks([r for r in trusted if id(r) in counted], moves, safe_f, held)
    # A line that jumped is dropped, but a hand check on it after the jump is a new look, so a low one keeps it unsafe (#679)
    for pid, m in moves.items():
        later = [r for r in readings if r.probe_id == pid and r.source == "manual" and r.t > m.t and id(r) in counted]
        if not later:
            continue
        again: dict[str, tuple[Reading, list[Reading]]] = {}
        peak = safe_peaks(later, {}, safe_f, again)[0].get(pid)
        if peak is not None and peak < safe_f:
            highest[pid] = peak
            if held is not None:
                held[pid] = again[pid]
    return highest, doubt, skipped


def silent_probes(readings: Iterable[Reading], meat_ids: Iterable[str], pull: datetime, end: datetime | None,
                  safe_f: float, t_in: datetime | None) -> list[Reading]:
    """The last reading of each radio meat probe that went silent below `safe_f` before the pull (#579).

    A probe with no reading in the 10 minutes before the pull or in the rest says nothing about where it ended, and
    the others must not decide alone. A typed-in check in the rest settles it only if it read `safe_f` or more and was
    taken after the probe's last reading: it is the check the note asks for, at the spot `safe_spot` names. One from
    before that, or before the pull, does not. A probe whose readings all fall before roast in was never in the meat.
    Typed-in lines are not radio probes: they are judged by `safe_result`."""
    readings = list(readings)
    silent = []
    for pid in meat_ids:
        rs = [r for r in readings if r.probe_id == pid]
        if not rs or any(r.source == "manual" for r in rs):
            continue
        before, rest, at_pull = around_pull(rs, pull, end)
        if rest or at_pull is not None or not before:
            continue
        last = before[-1]
        if last.temp_f >= safe_f or (t_in is not None and last.t < t_in):
            continue
        settled = any(r.source == "manual" and pull < r.t and (end is None or r.t < end)
                      and r.t > last.t and r.temp_f >= safe_f for r in readings)
        if not settled:
            silent.append(last)
    return silent


def in_line(check: Reading, readings: list[Reading]) -> bool:
    """Did a hand check read no lower than one of these probes at that time?

    The probe's readings on both sides of the check are compared: one that was silent around it may have risen
    since its last reading. So is its warmest reading in the half hour before: one that slipped partly out for a
    few minutes reads low. No reading near then: not known, so no.
    """
    for pid in {r.probe_id for r in readings}:
        rs = [r for r in readings if r.probe_id == pid]
        sides = [*[r for r in rs if r.t <= check.t][-1:], *[r for r in rs if r.t >= check.t][:1]]
        same_spot = [r for r in rs if r.t <= check.t and check.t - r.t <= SAME_SPOT_FOR]
        if (min(abs(r.t - check.t) for r in sides) <= CHECK_FOR
                and check.temp_f >= max(r.temp_f for r in (*sides, *same_spot)) - AGREE_F):
            return True
    return False
