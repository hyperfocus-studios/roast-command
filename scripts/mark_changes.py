"""Outline what changed between a before and an after screenshot, and join them into one picture for the PR.

    python scripts/mark_changes.py before.png after.png marked.png

Each change gets a numbered box, with the same number in both pictures, and a line on top says so.
Content that only moved, because something above it grew or went away, is not marked.
Narrow and tall pictures (a phone) go side by side, wide ones one above the other.

Take both screenshots at the same width and scale, and from the same moment of the cook (a fixture, or the demo stopped
at one time): a clock or a live reading that moved on is a change too. On the phone page, take the visible part, not the
full page: its menu bar ends up in the middle of a full-page picture and covers other content in each.

Using this script is optional, and so is Pillow, which it needs: python -m pip install -r requirements-dev.txt.
Exit code: 0 when it wrote the picture, or when there is nothing to mark (it says so and writes no picture); 2 for a
problem, such as a missing file.
"""
from __future__ import annotations

import argparse
import itertools
import sys
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import numpy as np
from scipy import ndimage

TOLERANCE = 12          # a color step (0 to 255) this small is rendering noise
SCANLINE = 0.21         # and the app's scanlines, which stay in place when the content moves, darken a row by 20%
BRIGHT = 4              # of this many rows, at least one has no scanline over it, up to triple scale
NUDGE = 2               # content that shifted this many pixels against its surroundings only moved
REFLOW = 80             # text on a line that got longer or shorter moved at most this far sideways
WORD = (100, 900)       # a piece higher or wider than this is a border or a drawing, not text
LETTERS = 3             # letters this close, in pixels, are one word
STILL = (0, None)       # how far a word moved that is the same in both pictures
FRAME = 6               # what is this far inside a piece, and apart from it, is in a card and not part of a word
SPACED = 0.45           # and so are single letters this close, as a share of their height
STROKE = 9              # the contrast of text is measured this many pixels around
REDRAWN = 0.55          # share of the contrast: text drawn again at part of a pixel stays below 0.5, a new character is over 0.7
INK = 0.04              # and its total ink stays within 3%, where a new color changes it by 6% or more
BAR = 0.15              # a fixed bar at the bottom is at most this much of the height
SOLID = 7               # a part of a drawing at least this many pixels thick is not a border
PROBES = 48             # points per line in the first, rough match
SHIFTS = 40             # distances the content may have moved that are compared in full
GAP = 14                # changes closer than this many pixels share a box
SIDE_BY_SIDE = 700      # widest picture, in pixels, that still reads well next to its pair
TALL = 1.6              # and any picture this much taller than wide goes side by side: a phone at double scale
MARK = (255, 0, 200)    # not a color the app uses
LEGEND = "Pink numbered boxes mark what changed. The same number is the same change."


class Box(NamedTuple):
    top: int
    left: int
    bottom: int
    right: int

    @property
    def empty(self) -> bool:
        return self.bottom <= self.top or self.right <= self.left


class Change(NamedTuple):
    before: Box         # empty when the content is new
    after: Box          # empty when the content was removed

    @property
    def kind(self) -> str:
        return "added" if self.before.empty else "removed" if self.after.empty else "changed"


class Drawing(NamedTuple):
    """A picture, where its edges are, and the number and the box of each group of edges that are close together."""
    picture: np.ndarray
    edges: np.ndarray
    groups: np.ndarray
    boxes: np.ndarray


def find_changes(before: np.ndarray, after: np.ndarray, gap: int = GAP) -> tuple[list[Change], list[Change]]:
    """The changes between two (height, width, 3) pictures of the same width, top to bottom.

    Then what else only moved: past the bottom edge, or by a pixel or two when the layout was rounded. If that is all
    there is, it is listed as the change."""
    if before.shape[1] != after.shape[1]:
        raise ValueError(f"the pictures are {before.shape[1]} and {after.shape[1]} pixels wide; take both at one width")
    found: list[Change] = []
    moved: list[Change] = []
    levels = {0}        # how far up or down the content around the changes moved
    edge = None
    if before.shape[0] == after.shape[0]:
        # Content also moves out of view under a menu bar that stays at the bottom
        rest = _between_equal_ends(before, after, 0, 0)
        edge = max(rest[0][1] if rest else 0, round(before.shape[0] * (1 - BAR)))

    def add(change: Change, only_moved: bool) -> None:
        if only_moved or (_nudged(before, change.before, after, change.after)
                          and _nudged(after, change.after, before, change.before)):
            moved.append(change)
        else:
            found.append(change)

    def leaf(a: Box, b: Box) -> None:
        levels.update((b.top - a.top, b.bottom - a.bottom))
        part_a, part_b = before[a.top:a.bottom, a.left:a.right], after[b.top:b.bottom, b.left:b.right]
        if part_a.shape == part_b.shape:
            differs = _differs(part_a, part_b, a.top != b.top, 0).any(axis=2)
            near, count = ndimage.label(ndimage.binary_dilation(differs, np.ones((3, 3)), iterations=2))
            for number in range(1, count + 1):
                ys, xs = np.nonzero(differs & (near == number))
                box = (int(ys.min()), int(xs.min()), int(ys.max()) + 1, int(xs.max()) + 1)
                add(Change(_moved(box, a[:2]), _moved(box, b[:2])), False)
            return
        if not part_a.size and not part_b.size:
            return
        if not part_a.size or not part_b.size:
            a, b = _settle(before, a, b) if part_a.size else _settle(after, b, a)[::-1]
        change = Change(_content(before, a), _content(after, b))
        if change.before.empty and change.after.empty:      # only blank space grew or shrank
            return
        # Where it would have landed in the other picture: past the bottom edge means it only moved out of view.
        shift = b.top - a.top
        gone = edge is not None and (change.kind == "removed" and change.before.bottom + shift > edge
                                     or change.kind == "added" and change.after.bottom - shift > edge)
        add(change, gone or _stretched(before, change.before) and _stretched(after, change.after))

    _compare(before, after, (0, 0), (0, 0), leaf)
    changes, only_moved = _pair_up(before, after, found, moved, levels)
    changes, moved = _merge(changes, gap), _merge(moved + only_moved, gap)
    if not changes and not moved and before.shape == after.shape:
        # Nothing was found, but if the pictures differ the reader must see where
        near, _ = ndimage.label(ndimage.binary_dilation((_differs(before, after, False)).any(axis=2), np.ones((3, 3))))
        boxes = [Box(y.start, x.start, y.stop, x.stop) for y, x in ndimage.find_objects(near)]
        changes = _merge([Change(box, box) for box in boxes], gap)
    return (changes, moved) if changes else (moved, [])


def _compare(a: np.ndarray, b: np.ndarray, at_a: tuple[int, int], at_b: tuple[int, int],
             leaf: Callable[[Box, Box], None]) -> None:
    """Take away the rows or columns that match, then do the same inside each part that is left, until nothing matches.
    ``leaf`` gets each pair of parts that remains."""
    if a.size and b.size:
        # Equal edges first: a header that did not change must not decide how the columns below it are matched.
        # Then the direction that explains more, so a column that grew does not disturb the one next to it.
        for search in (_between_equal_ends, _unmatched):
            splits = {}
            for axis in (0, 1):
                size_a, size_b = a.shape[axis], b.shape[axis]
                parts = search(a, b, axis, at_b[0] - at_a[0])
                if parts != [(0, size_a, 0, size_b)]:
                    left = sum(max(a1 - a0, b1 - b0) for a0, a1, b0, b1 in parts) / max(size_a, size_b)
                    splits[axis] = (left, parts)
            if not splits:
                continue
            axis = min(splits, key=lambda axis: splits[axis][0])
            for a0, a1, b0, b1 in splits[axis][1]:
                if axis == 0:
                    _compare(a[a0:a1], b[b0:b1], (at_a[0] + a0, at_a[1]), (at_b[0] + b0, at_b[1]), leaf)
                else:
                    _compare(a[:, a0:a1], b[:, b0:b1], (at_a[0], at_a[1] + a0), (at_b[0], at_b[1] + b0), leaf)
            return
    leaf(_moved((0, 0, *a.shape[:2]), at_a), _moved((0, 0, *b.shape[:2]), at_b))


def _between_equal_ends(a: np.ndarray, b: np.ndarray, axis: int, down: int) -> list[tuple[int, int, int, int]]:
    """What is left of the rows (axis 0) or columns (axis 1) without the equal ones at both ends, as (a0, a1, b0, b1).
    ``down`` is how far below ``a`` the part ``b`` starts in its picture."""
    a, b = _lines(a, b, axis)
    shortest = min(len(a), len(b))
    head = _run(_same(a[:shortest], b[:shortest], down != 0, axis))
    below = down + len(b) - len(a) if axis == 0 else down
    tail = min(shortest - head, _run(_same(a[len(a) - shortest:], b[len(b) - shortest:], below != 0, axis)[::-1]))
    part = (head, len(a) - tail, head, len(b) - tail)
    return [part] if part[1] > head or part[3] > head else []


def _unmatched(a: np.ndarray, b: np.ndarray, axis: int, down: int) -> list[tuple[int, int, int, int]]:
    """The ranges of rows (axis 0) or columns (axis 1) that have no equal partner, as (a0, a1, b0, b1).

    Like difflib, but two lines are equal within TOLERANCE: the pages have a faint texture that stays in place when the
    content moves, so moved lines are never quite the same."""
    a, b = _lines(a, b, axis)
    # Blank lines match everywhere, so they count for little
    worth = np.where((np.ptp(a, axis=1) > 2 * TOLERANCE).any(axis=1), 1.0, 0.01)
    # A few busy points per line show how far the content moved; only those distances are compared in full
    busy = np.argsort(a.std(axis=0).sum(axis=1) + b.std(axis=0).sum(axis=1), kind="stable")[::-1]
    points = busy[np.linspace(0, max(0, len(busy) // 2 - 1), min(PROBES, len(busy))).astype(int)]
    few_a, few_b = (lines[:, points].reshape(len(lines), -1) for lines in (a, b))
    score = np.zeros(len(a) + len(b) - 1)
    # The same test as in _differs, as a range for each point: this loop is most of the work
    least = np.minimum(few_a - float(TOLERANCE), few_a * (1 - SCANLINE)).clip(0, 255)
    most = np.maximum(few_a + float(TOLERANCE), few_a / (1 - SCANLINE)).clip(0, 255)
    least, most = np.ceil(least).astype(np.uint8), np.floor(most).astype(np.uint8)
    for row in range(len(a)):
        alike = np.flatnonzero(((few_b >= least[row]) & (few_b <= most[row])).all(axis=1))
        score[alike - row + len(a) - 1] += worth[row]
    shifts = [int(i) - len(a) + 1 for i in np.argsort(score, kind="stable")[::-1][:SHIFTS] if score[i] > 0]
    same = {}
    for shift in shifts:
        a0, a1 = max(0, -shift), min(len(a), len(b) - shift)
        same[shift] = np.zeros(len(a), dtype=bool)
        same[shift][a0:a1] = _same(a[a0:a1], b[a0 + shift:a1 + shift], (down + shift if axis == 0 else down) != 0, axis)

    left = []
    todo = [(0, len(a), 0, len(b))]
    while todo:
        a0, a1, b0, b1 = part = todo.pop()
        best = (0.0, 0, 0, 0)       # worth, first row in a, end row in a, shift
        for shift, equal in same.items():
            lo, hi = max(a0, b0 - shift), min(a1, b1 - shift)
            if lo >= hi:
                continue
            edges = np.flatnonzero(np.diff(equal[lo:hi].astype(np.int8), prepend=0, append=0)) + lo
            for start, end in edges.reshape(-1, 2):
                value = float(worth[start:end].sum())
                if value > best[0]:
                    best = (value, int(start), int(end), shift)
        if not best[0]:
            left.append(part)
            continue
        _, start, end, shift = best
        todo += [p for p in ((a0, start, b0, start + shift), (end, a1, end + shift, b1)) if p[1] > p[0] or p[3] > p[2]]
    return sorted(left)


def _settle(picture: np.ndarray, part: Box, place: Box) -> tuple[Box, Box]:
    """A new or removed part of a picture, and its place in the other one, moved to the spaces around it."""
    if place.bottom <= place.top:
        by = (_slide(picture[:, part.left:part.right], part.top, part.bottom), 0)
    else:
        by = (0, _slide(picture[part.top:part.bottom].swapaxes(0, 1), part.left, part.right))
    return _moved(part, by), _moved(place, by)


def _slide(lines: np.ndarray, start: int, end: int) -> int:
    """How far to move a new or removed part so that it starts and ends in the space between things.

    With look-alike cards in a row, "the end of one and the start of the next" is as good a match as one whole card."""
    size = end - start
    if size <= NUDGE:
        return 0

    def alike(one: int, two: int) -> bool:      # or the line next to it: cards are seldom a whole number of pixels apart
        near = lines[max(0, two - 1):two + 2]
        return bool(_same(near, np.broadcast_to(lines[one], near.shape), True).any())

    up = down = 0
    while up < size and start - up > 0 and alike(start - up - 1, end - up - 1):
        up += 1
    while down < size and end + down < len(lines) and alike(start + down, end + down):
        down += 1
    if not up and not down:
        return 0
    part = lines[max(0, start - up - 1):end + down + 1].astype(np.int16)
    busy = (np.abs(np.diff(part, axis=1)) > TOLERANCE).any(axis=2).sum(axis=1)     # edges along each line
    offset = max(0, start - up - 1)

    def cost(by: int) -> tuple[int, int]:
        cuts = [line - offset for line in (start + by - 1, start + by, start + by + size - 1, start + by + size)]
        return sum(int(busy[line]) for line in cuts if 0 <= line < len(busy)), abs(by)

    return min(range(-up, down + 1), key=cost)


def _same(a: np.ndarray, b: np.ndarray, moved: bool, rows: int | None = None) -> np.ndarray:
    """Which lines are equal, but for noise and, if the content moved up or down, for the scanlines over it."""
    same = ~_differs(a, b, moved).any(axis=(1, 2))
    if not moved or rows is None or not same.any():
        return same
    # The slow test, only for the points where a scanline would have to explain the difference
    doubt = (np.abs(a.astype(np.int16) - b) > TOLERANCE).any(axis=2) & same[:, None]
    if rows == 1:
        lines = np.flatnonzero(doubt.any(axis=1))
        if len(lines):
            same[lines] = ~_differs(a[lines], b[lines], True, 1).any(axis=(1, 2))
    elif len(points := np.flatnonzero(doubt.any(axis=0))[::NUDGE + 1]):      # some of them are enough for a fill
        same &= ~_differs(a[:, points], b[:, points], True, 0).any(axis=(1, 2))
    return same


def _differs(a: np.ndarray, b: np.ndarray, moved: bool, rows: int | None = None) -> np.ndarray:
    """Where two parts differ. ``rows`` is the axis that goes down the picture, if the lines are next to each other."""
    apart = np.abs(a.astype(np.int16) - b)
    if not moved:
        return apart > TOLERANCE
    differs = apart > np.maximum(TOLERANCE, np.maximum(a, b) * np.float32(SCANLINE))
    unsure = (apart > TOLERANCE) & ~differs
    if rows is None or a.shape[rows] < BRIGHT or not unsure.any():
        return differs
    # A scanline, or another color? In a flat fill the brightest of a few rows has no scanline over it, so it tells
    size = [1, 1, 1]
    size[rows] = BRIGHT
    high_a, high_b = (ndimage.maximum_filter(p, size).astype(np.int16) for p in (a, b))
    flat = np.ones(a.shape, dtype=bool)
    for p, high in ((a, high_a), (b, high_b)):
        flat &= high - ndimage.minimum_filter(p, size) <= np.maximum(TOLERANCE, high * np.float32(SCANLINE))
    return differs | ndimage.maximum_filter(flat & (np.abs(high_a - high_b) > TOLERANCE), size)


def _run(equal: np.ndarray) -> int:
    """How many lines are equal from the start."""
    return len(equal) if equal.all() else int(np.argmin(equal))


def _lines(a: np.ndarray, b: np.ndarray, axis: int) -> tuple[np.ndarray, np.ndarray]:
    """Both pictures with the rows or columns to compare first. The shorter one is filled out with its last line, so an
    unchanged column still matches when the one next to it grew."""
    if axis == 1:
        a, b = a.swapaxes(0, 1), b.swapaxes(0, 1)
    length = max(a.shape[1], b.shape[1])
    a, b = (np.pad(p, ((0, 0), (0, length - p.shape[1]), (0, 0)), mode="edge") if p.shape[1] < length else p
            for p in (a, b))
    return a, b


def _content(picture: np.ndarray, box: Box) -> Box:
    """The part of a box that is not background, taken as the colors just outside it. Empty if it is all background."""
    if box.empty:
        return box
    around = [(box.top - 1, box.left), (box.bottom, box.left), (box.top, box.left - 1), (box.top, box.right)]
    part = picture[box.top:box.bottom, box.left:box.right].astype(np.int16)
    drawn = np.ones(part.shape[:2], dtype=bool)
    for y, x in around:
        if 0 <= y < picture.shape[0] and 0 <= x < picture.shape[1]:
            drawn &= (np.abs(part - picture[y, x]) > TOLERANCE).any(axis=2)
    ys, xs = np.nonzero(drawn)
    if not len(ys):
        return Box(box.top, box.left, box.top, box.left)    # empty, but its place still counts
    return _moved((int(ys.min()), int(xs.min()), int(ys.max()) + 1, int(xs.max()) + 1), (box.top, box.left))


def _stretched(picture: np.ndarray, box: Box) -> bool:
    """Whether a box is only more of the same: a slice of the empty inside of a card that got a pixel taller or wider."""
    if box.empty:
        return True
    for lines, start, end in ((picture[:, box.left:box.right], box.top, box.bottom),
                              (picture[box.top:box.bottom].swapaxes(0, 1), box.left, box.right)):
        near = lines[max(0, start - NUDGE - 1):end + NUDGE + 1]
        alike = _same(near, np.broadcast_to(lines[start], near.shape), True)
        first = min(start, NUDGE + 1)
        # A border that got thicker is also more of the same, but has only a line or two of it
        if alike[first:first + end - start].all() and _run(alike[first:]) + _run(alike[:first][::-1]) > end - start + NUDGE:
            return True
    return False


def _nudged(picture: np.ndarray, box: Box, other: np.ndarray, near: Box) -> bool:
    """Whether what is in the box is also in the other picture, within a pixel or two of where it is expected."""
    if box.empty:
        return True
    part = picture[box.top:box.bottom, box.left:box.right]
    height, width = part.shape[:2]
    for top in range(max(0, near.top - NUDGE), near.top + NUDGE + 1):
        for left in range(max(0, near.left - NUDGE), near.left + NUDGE + 1):
            twin = other[top:top + height, left:left + width]
            if twin.shape == part.shape and _same(twin, part, top != box.top, 0).all():
                return True
    return False


def _pair_up(before: np.ndarray, after: np.ndarray, found: list[Change],
             nudged: list[Change], levels: set[int]) -> tuple[list[Change], list[Change]]:
    """Take out the words that are in both pictures and only moved with the text around them: the changes, then the moves.

    Matching whole rows and columns cannot tell that when two columns moved by different distances, or when a line got
    longer. Only words inside the marked parts are paired, each one once, so one that was added next to a like one stays."""
    old, late = _drawing(before), _drawing(after)
    was, now = (_pieces(drawing, [c[side] for c in found + nudged]) for side, drawing in enumerate((old, late)))
    gone = _partners(old, was, late, now, levels)
    new = _partners(late, now, old, was, {-level for level in levels})
    # A word that is exactly the same in the same place is not a change either
    for paired, pieces in ((gone, was), (new, now)):
        for n, (top, left, bottom, right) in enumerate(pieces):
            one, two = (picture[top:bottom, left:right] for picture in (before, after))
            if paired.get(n) == (0, 0) and one.shape == two.shape and not _differs(one, two, False).any():
                paired[n] = STILL
    # Something that slid out of view took all its words along. If some are still there, the others are really gone
    for change in [c for c in nudged if c.before.empty != c.after.empty]:
        box, pieces, paired = (change.before, was, gone) if change.after.empty else (change.after, now, new)
        inside = [n for n, piece in enumerate(pieces) if _overlap(piece, box)]
        if sum(_area(pieces[n]) for n in inside if n in paired) > sum(_area(pieces[n]) for n in inside) / 3:
            found = found + [change]
            nudged.remove(change)
    changes, moved = [], []
    for change in found:
        sides, moves, left = [], 0, 0
        for box, pieces, paired, here, there, sign in ((change.before, was, gone, before, after, 1),
                                                       (change.after, now, new, after, before, -1)):
            inside = [n for n, piece in enumerate(pieces) if _overlap(piece, box)]
            # A word that stayed in its place says nothing about what differs around it
            moves += sum(paired.get(n, (0, 0)) != (0, 0) for n in inside)
            alone = [pieces[n] for n in inside if n not in paired]
            ways = {(sign * level, 0) for level in levels} | {paired[n] for n in inside if paired.get(n, STILL) != STILL}
            alone += _repainted(here, box, [pieces[n] for n in inside], there, ways)
            left += len(alone)
            sides.append(Box(min(p.top for p in alone), min(p.left for p in alone), max(p.bottom for p in alone),
                             max(p.right for p in alone)) if alone else Box(box.top, box.left, box.top, box.left))
        if left:
            # Without a move, a side with no words of its own keeps its box
            changes.append(Change(*(_content(picture, box) if side.empty and not moves else side
                                    for picture, side, box in zip((before, after), sides, change))))
        else:
            (moved if moves else changes).append(change)
    # A fill that got another color can be close enough to the background for its rows to match that instead. It has the
    # same shape in both pictures, unlike what is left around cards that moved
    fills = []
    for here, there, pieces, sign in ((before, after, was, 1), (after, before, now, -1)):
        ways = {(sign * level, 0) for level in levels}
        fills.append(_repainted(here, Box(0, 0, *here.shape[:2]), pieces, there, ways, _flat(here)))
    for one in fills[0]:
        for two in fills[1]:
            if (min(abs(two.top - one.top - level) for level in levels) <= NUDGE
                    and all(abs(p - q) <= NUDGE for p, q in zip(_moved(one, (two.top - one.top, 0)), two))
                    and not any(_overlap(c.before, one) or _overlap(c.after, two) for c in changes)):
                changes.append(Change(one, two))
                break
    return changes, moved


def _repainted(here: np.ndarray, box: Box, words: list[Box], there: np.ndarray, ways: set[tuple[int, int]],
               only: np.ndarray | None = None) -> list[Box]:
    """The parts of a box, other than its words, that are not in the other picture: a photo, a 3D view, a filled shape.

    Only what is solid counts. The borders of a card that grew are thin, and its words say what changed in it."""
    if min(box.bottom - box.top, box.right - box.left) < SOLID:
        return []
    left = np.ones((box.bottom - box.top, box.right - box.left), dtype=bool)
    for word in words:
        left[max(0, word.top - NUDGE - box.top):max(0, word.bottom + NUDGE - box.top),
             max(0, word.left - NUDGE - box.left):max(0, word.right + NUDGE - box.left)] = False
    if only is not None:
        left &= only
    for down, aside in sorted({(down + near, aside) for down, aside in ways for near in (-1, 0, 1)},
                              key=lambda way: abs(way[0]) + abs(way[1])):
        # What is thin by now cannot count in the end, so it need not be compared again
        rows, columns = np.flatnonzero(left.any(axis=1)), np.flatnonzero(left.any(axis=0))
        if not len(rows):
            return []
        part = (slice(rows[0], rows[-1] + 1), slice(columns[0], columns[-1] + 1))
        left[part] = _solid(left[part])
        ys, xs = np.flatnonzero(left.any(axis=1)), np.flatnonzero(left.any(axis=0))
        if not len(ys):
            return []
        # The part of the other picture that lies under what is left, as far as there is one
        top, bottom = max(ys[0], -box.top - down), min(ys[-1] + 1, len(there) - box.top - down)
        start, end = max(xs[0], -box.left - aside), min(xs[-1] + 1, there.shape[1] - box.left - aside)
        if top >= bottom or start >= end:
            continue
        one = here[box.top + top:box.top + bottom, box.left + start:box.left + end]
        two = there[box.top + top + down:box.top + bottom + down, box.left + start + aside:box.left + end + aside]
        same = ~_differs(one, two, down != 0, 0).any(axis=2)
        # Single pixels match by chance, a patch does not
        left[top:bottom, start:end] &= ~_solid(same)
    left = _solid(left)
    parts, _ = ndimage.label(left, np.ones((3, 3)))
    found = [_moved((y.start, x.start, y.stop, x.stop), (box.top, box.left)) for y, x in ndimage.find_objects(parts)]
    return [part for part in found if not _content(here, part).empty]      # not blank space


def _solid(mask: np.ndarray) -> np.ndarray:
    """The parts of a mask that are at least SOLID pixels thick. Like ndimage.binary_opening, but many times faster."""
    thick = ndimage.minimum_filter(mask.astype(np.uint8), SOLID, mode="constant")
    return ndimage.maximum_filter(thick, SOLID, mode="constant") > 0


def _flat(picture: np.ndarray) -> np.ndarray:
    """The pixels in a patch of one color, but for scanlines."""
    size = (SOLID, SOLID, 1)
    high = ndimage.maximum_filter(picture, size).astype(np.int16)
    even = (high - ndimage.minimum_filter(picture, size) <= np.maximum(TOLERANCE, high * np.float32(SCANLINE))).all(axis=2)
    return ndimage.binary_dilation(even, np.ones((SOLID, SOLID)))


def _drawing(picture: np.ndarray) -> Drawing:
    p = picture.astype(np.int16)
    edges = np.zeros(p.shape[:2], dtype=bool)
    down = (np.abs(np.diff(p, axis=0)) > 2 * TOLERANCE).any(axis=2)
    aside = (np.abs(np.diff(p, axis=1)) > 2 * TOLERANCE).any(axis=2)
    edges[1:] |= down
    edges[:-1] |= down
    edges[:, 1:] |= aside
    edges[:, :-1] |= aside
    groups, _ = ndimage.label(ndimage.binary_dilation(edges, np.ones((3, LETTERS))), np.ones((3, 3)))
    boxes = np.array([(0, 0, 0, 0)] + [(y.start, x.start, y.stop, x.stop) for y, x in ndimage.find_objects(groups)])
    return Drawing(picture, edges, groups, boxes)


def _pieces(drawing: Drawing, boxes: list[Box]) -> list[Box]:
    """The words, and other small things, that the boxes cover or touch: groups of edges with little space between."""
    _, edges, groups, boxes_of = drawing
    top, left, bottom, right = boxes_of.T
    high, broad = bottom - top, right - left
    small = (high <= WORD[0]) & (broad <= WORD[1])
    small[0] = False
    todo, pieces = set(), []
    for b in boxes:
        words = {int(n) for n in np.unique(groups[b.top:b.bottom, b.left:b.right]) if small[n]} if not b.empty else set()
        todo |= words
        if (not words and not b.empty and b.bottom - b.top <= WORD[0] and b.right - b.left <= WORD[1]
                and groups[b.top:b.bottom, b.left:b.right].any()):
            # A bit of a border or a drawing: with a little around it, it can be found again like a word
            pieces.append(Box(max(0, b.top - LETTERS), max(0, b.left - LETTERS), b.bottom + LETTERS, b.right + LETTERS))
    while todo:
        word, new = set(), {todo.pop()}
        while new:
            n = new.pop()
            word.add(n)
            # Spaced letters are one word: each about as wide as high, at most, and closer than words are
            tall = np.maximum(high, high[n])
            joins = (small & (np.maximum(broad, broad[n]) <= 1.3 * tall)
                     & (np.minimum(bottom, bottom[n]) - np.maximum(top, top[n]) > np.minimum(high, high[n]) / 2)
                     & (np.maximum(left, left[n]) - np.minimum(right, right[n]) < SPACED * tall))
            new |= {int(m) for m in np.flatnonzero(joins)} - word
        todo -= word
        rows = slice(min(top[n] for n in word), max(bottom[n] for n in word))
        columns = slice(min(left[n] for n in word), max(right[n] for n in word))
        ys, xs = np.nonzero(edges[rows, columns] & np.isin(groups[rows, columns], list(word)))
        # An edge is the last pixel of the background and the first of the word
        box = Box(int(rows.start + ys.min()) + 1, int(columns.start + xs.min()) + 1,
                  int(rows.start + ys.max()), int(columns.start + xs.max()))
        if not box.empty:
            pieces.append(box)
    return pieces


def _partners(here: Drawing, pieces: list[Box], there: Drawing, others: list[Box],
              levels: set[int]) -> dict[int, tuple[int, int]]:
    """Which pieces are also in the other picture, by number, and how far away."""
    reflow = max(REFLOW, here.picture.shape[1] // 10)
    tries = []
    for n, piece in enumerate(pieces):
        ways: set[tuple[int, int]] = set()
        high = piece.bottom - piece.top
        for other in others:
            if not high / 2 <= other.bottom - other.top <= 2 * high:
                continue
            # From either end: letters that are close in one picture can be just apart in the other
            for down in (other.top - piece.top, other.bottom - piece.bottom):
                if min(abs(down - level) for level in levels) <= NUDGE:
                    # _drawn_at also looks one pixel around, so a neighbor of a known way adds nothing
                    ways |= {(down, aside) for aside in (other.left - piece.left, other.right - piece.right)
                             if abs(aside) <= reflow and not {(down + y, aside + x) for y in (-1, 0, 1)
                                                              for x in (-1, 0, 1)} & ways}
        tries += [(abs(way[1]), n, way) for way in ways]
    paired: dict[int, tuple[int, int]] = {}
    taken: list[tuple[Box, Box]] = []
    for _, n, way in sorted(tries):
        spot = _moved(pieces[n], way)
        # Each spot is for one piece, but bits that overlap here may do so there
        if n in paired or any(_overlap(spot, t) > _overlap(pieces[n], own) + min(_area(spot), _area(t)) / 4
                              for t, own in taken):
            continue
        if sum(_overlap(spot, other) for other in others) < _area(spot) / 2:
            continue
        if way := _drawn_at(here, pieces[n], there, way):
            paired[n] = way
            taken.append((spot, pieces[n]))

    def swapped(p: int, q: int) -> bool:
        """Two that changed places, such as the digits of a number, did not only move."""
        one, two = pieces[p], pieces[q]
        one_there, two_there = _moved(one, paired[p]), _moved(two, paired[q])
        for start, end, across, over in ((1, 3, 0, 2), (0, 2, 1, 3)):
            if (max(one[across], two[across]) < min(one[over], two[over])
                    and max(one_there[across], two_there[across]) < min(one_there[over], two_there[over])
                    and one[end] <= two[start] and two_there[end] <= one_there[start]):
                return True
        return False

    crossed: dict[int, set[int]] = {n: set() for n in paired}
    for p, q in itertools.combinations(paired, 2):
        if swapped(p, q):
            crossed[p].add(q)
            crossed[q].add(p)
    # One wrong pair can cross many right ones, so the worst goes first; two that only cross each other both go
    while worst := max((len(others) for others in crossed.values()), default=0):
        for n in [n for n, others in crossed.items() if len(others) == worst]:
            del paired[n], crossed[n]
        for others in crossed.values():
            others &= crossed.keys()
    return paired


def _overlap(p: Box, q: Box) -> int:
    return max(0, min(p.bottom, q.bottom) - max(p.top, q.top)) * max(0, min(p.right, q.right) - max(p.left, q.left))


def _area(box: Box) -> int:
    return (box.bottom - box.top) * (box.right - box.left)


def _drawn_at(here: Drawing, piece: Box, there: Drawing, way: tuple[int, int]) -> tuple[int, int] | None:
    """Where the piece is in the other picture, if it is within a pixel of ``way`` from here.

    Text is drawn a little differently at each part of a pixel, so this allows more than ``_same``."""
    top, left, bottom, right = piece.top - 1, piece.left - 1, piece.bottom + 1, piece.right + 1
    own = None
    if min(piece.bottom - piece.top, piece.right - piece.left) > 2 * FRAME:
        # A card can move a pixel more than the words in it, which are pieces themselves
        own = ~_inside(here, Box(top, left, bottom, right))
    tries = []
    for down in range(way[0] - 1, way[0] + 2):
        for aside in range(way[1] - 1, way[1] + 2):
            spot = Box(top + down, left + aside, bottom + down, right + aside)
            if min(top, left, spot.top, spot.left) < 0 or max(bottom, spot.bottom) > min(len(here.picture), len(there.picture)) \
                    or max(right, spot.right) > here.picture.shape[1]:
                continue
            a = here.picture[top:bottom, left:right].astype(np.float32)
            b = there.picture[spot.top:spot.bottom, spot.left:spot.right].astype(np.float32)
            if own is not None and not (rest := own & ~_inside(there, spot)).all():
                a[~rest] = b[~rest] = np.median(a[rest], axis=0)
            tries.append((float(np.abs(a - b).mean()), abs(down) + abs(aside), (down, aside), a, b))
    for _, _, by, a, b in sorted(tries, key=lambda t: t[:2])[:2]:
        if _like(a, b, by[0] != 0):
            return by
    return None


def _inside(drawing: Drawing, box: Box) -> np.ndarray:
    """The pixels of a box that belong to separate things well inside it, with a little around them."""
    top, left, bottom, right = drawing.boxes.T
    inside = (top >= box.top + FRAME) & (left >= box.left + FRAME) & (bottom <= box.bottom - FRAME) & (right <= box.right - FRAME)
    mask = inside[drawing.groups[box.top:box.bottom, box.left:box.right]]
    return ndimage.binary_dilation(mask, np.ones((3, 3)), iterations=NUDGE) if mask.any() else mask


def _like(a: np.ndarray, b: np.ndarray, moved: bool) -> bool:
    """Whether two pieces are the same drawing, one of them perhaps shifted by a part of a pixel."""
    scan = SCANLINE * np.maximum(a, b) if moved else np.zeros_like(a)
    if (np.abs(np.median(a - b, axis=(0, 1))) > np.maximum(TOLERANCE, np.median(scan, axis=(0, 1)))).any():
        return False
    # A row of the piece has a scanline more or less over it after a move
    ink = max(np.abs(p - np.median(p, axis=(0, 1))).sum() for p in (a, b))
    if np.abs((a - b).sum(axis=(0, 1))).sum() > INK * ink + scan.sum(axis=(1, 2)).max():
        return False
    # Against what is near each pixel: next to a bright picture, a changed digit in dim text is still a change
    contrast = np.maximum(*(ndimage.maximum_filter(p, near) - ndimage.minimum_filter(p, near)
                            for p in (a, b) for near in [(STROKE, STROKE, 1)])).max(axis=2, keepdims=True)
    limit = (REDRAWN * np.maximum(contrast, 2 * TOLERANCE) + scan)[1:-1, 1:-1]     # a shift cannot fill the outer edge
    if (np.abs(a - b)[1:-1, 1:-1] <= limit).all():
        return True
    return any(bool((np.abs(p + part * (np.roll(p, by, axis) - p) - q)[1:-1, 1:-1] <= limit).all())
               for part in (0.25, 0.5, 0.75) for axis in (0, 1) for by in (1, -1) for p, q in ((a, b), (b, a)))


def _moved(box: tuple[int, int, int, int], by: tuple[int, int]) -> Box:
    return Box(box[0] + by[0], box[1] + by[1], box[2] + by[0], box[3] + by[1])


def _near(place: Box, box: Box, gap: int) -> bool:
    return (box.top - gap <= place.top <= box.bottom + gap) and (box.left - gap <= place.left <= box.right + gap)


def _merge(changes: list[Change], gap: int) -> list[Change]:
    """Join changes that are close together in either picture."""
    def close(p: Box, q: Box) -> bool:
        if p.empty or q.empty:
            return False
        # Words on one line belong together, and the space between them grows with the text
        low, high = sorted((p.bottom - p.top, q.bottom - q.top))
        one_line = min(p.bottom, q.bottom) - max(p.top, q.top) > low / 2
        # A dot between two words is as close to them as they would be to each other
        aside = max(gap, min(5 * gap, 2 * (high if high <= 2 * GAP else low))) if one_line else gap
        return (p.top - gap < q.bottom and q.top - gap < p.bottom
                and p.left - aside < q.right and q.left - aside < p.right)

    def swap(one: Change, two: Change) -> bool:
        """Something new where something else was removed is one change."""
        if {one.kind, two.kind} != {"added", "removed"}:
            return False
        gone, new = (one, two) if one.kind == "removed" else (two, one)
        # Or drawn over the same spot, where it was or where that place moved to
        places = [_moved(gone.before, (by, 0)) for by in (0, gone.after.top - gone.before.top, new.after.top - new.before.top)]
        return (_near(gone.after, new.after, gap) and _near(new.before, gone.before, gap)
                or any(_overlap(place, new.after) > min(_area(place), _area(new.after)) / 2 for place in places))

    def join(p: Box, q: Box) -> Box:
        if p.empty or q.empty:
            return q if p.empty else p
        return Box(min(p.top, q.top), min(p.left, q.left), max(p.bottom, q.bottom), max(p.right, q.right))

    merged: list[Change] = []
    for change in changes:
        while near := next((m for m in merged if close(m.before, change.before)
                          or close(m.after, change.after) or swap(m, change)), None):
            merged.remove(near)
            change = Change(join(near.before, change.before), join(near.after, change.after))
        merged.append(change)
    return sorted(merged, key=lambda c: c.before[:2] if c.after.empty else c.after[:2])


def draw(before: np.ndarray, after: np.ndarray, changes: list[Change]):
    """Both pictures with their boxes, joined into one Pillow image."""
    from PIL import Image, ImageDraw, ImageFont

    width = before.shape[1]
    line = max(3, round(width / 400))
    pad = line * 2
    font = ImageFont.load_default(size=max(16, round(width / 55)))
    bar = round(font.size * 1.8)
    sides = []
    for title, picture, boxes in (("Before", before, [c.before for c in changes]),
                                  ("After", after, [c.after for c in changes])):
        image = Image.fromarray(picture)
        pen = ImageDraw.Draw(image)
        for number, box in enumerate(boxes, 1):
            if box.empty:
                continue
            left, top = max(0, box.left - pad), max(0, box.top - pad)
            right, bottom = min(image.width - 1, box.right + pad), min(image.height - 1, box.bottom + pad)
            pen.rectangle((left, top, right, bottom), outline=MARK, width=line)
            label = str(number)
            tag_w, tag_h = round(pen.textlength(label, font)) + pad * 2, round(font.size * 1.25)
            # The tag sits outside the box, so it never covers what changed, unless there is no room above it
            tag_y = top - tag_h if top >= tag_h else min(bottom, image.height - tag_h)
            tag_x = min(left, image.width - tag_w)
            pen.rectangle((tag_x, tag_y, tag_x + tag_w, tag_y + tag_h), fill=MARK)
            pen.text((tag_x + tag_w / 2, tag_y + tag_h / 2), label, fill="white", font=font, anchor="mm")
        titled = Image.new("RGB", (image.width, image.height + bar), (32, 32, 32))
        ImageDraw.Draw(titled).text((pad * 2, bar / 2), title, fill="white", font=font, anchor="lm")
        titled.paste(image, (0, bar))
        sides.append(titled)
    one, two = sides
    if width <= SIDE_BY_SIDE or before.shape[0] > TALL * width:
        joined = Image.new("RGB", (width * 2 + bar, max(one.height, two.height)), (128, 128, 128))
        joined.paste(one, (0, 0))
        joined.paste(two, (width + bar, 0))
    else:
        joined = Image.new("RGB", (width, one.height + two.height), (128, 128, 128))
        joined.paste(one, (0, 0))
        joined.paste(two, (0, one.height))
    # One line on top says how to read it: whoever opens the picture may not have the PR text next to it
    explained = Image.new("RGB", (joined.width, joined.height + bar), (32, 32, 32))
    pen = ImageDraw.Draw(explained)
    small = ImageFont.load_default(size=min(font.size, font.size * (joined.width - pad * 4) / pen.textlength(LEGEND, font)))
    pen.text((pad * 2, bar / 2), LEGEND, fill="white", font=small, anchor="lm")
    explained.paste(joined, (0, bar))
    return explained


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Outline what changed between two screenshots, in one picture for the PR. "
                                     "A numbered box is where the two differ.",
                                     epilog="With nothing to mark, it says so, writes no picture and exits 0. "
                                     "A problem, such as a missing file, exits 2. Needs Pillow, which is "
                                     "optional: python -m pip install -r requirements-dev.txt")
    parser.add_argument("before")
    parser.add_argument("after")
    parser.add_argument("out", help="the picture to write, such as marked.png")
    parser.add_argument("--gap", type=int, default=GAP, help="changes closer than this many pixels share a box (%(default)s)")
    args = parser.parse_args(argv)
    try:
        from PIL import Image
    except ImportError:
        print("Pillow is missing: python -m pip install -r requirements-dev.txt", file=sys.stderr)
        return 2

    def read(path: str) -> np.ndarray:
        picture = Image.open(path).convert("RGBA")      # what is transparent becomes gray: black would hide black artwork
        return np.asarray(Image.alpha_composite(Image.new("RGBA", picture.size, (128, 128, 128)), picture).convert("RGB"))

    out = Path(args.out)
    if not out.parent.is_dir() or out.suffix.lower() not in Image.registered_extensions():
        print(f"cannot write {out}: use an existing folder and a name such as marked.png", file=sys.stderr)
        return 2
    if out.resolve() in (Path(args.before).resolve(), Path(args.after).resolve()):
        print(f"{out} is one of the screenshots; give the marked picture its own name", file=sys.stderr)
        return 2
    try:
        before, after = read(args.before), read(args.after)
    except OSError as problem:      # also what Pillow raises for a file that is not a picture
        print(f"cannot read a screenshot: {problem}", file=sys.stderr)
        return 2
    try:
        changes, moved = find_changes(before, after, args.gap)
    except ValueError as problem:
        print(problem, file=sys.stderr)
        return 2
    if not changes:
        print("The pictures are the same. Nothing written." if np.array_equal(before, after) else
              f"No color differs by more than {TOLERANCE} of 255 levels. Nothing written.")
        return 0
    draw(before, after, changes).save(args.out)
    for number, change in enumerate(changes, 1):
        box = change.before if change.after.empty else change.after
        print(f"{number}. {change.kind}: {box.right - box.left} x {box.bottom - box.top} px at x {box.left}, y {box.top}")
    for change in moved:
        side, box = ("after", change.after) if change.before.empty else ("before", change.before)
        if min(box.right - box.left, box.bottom - box.top) > NUDGE:     # not every line that a rounded layout shifted
            print(f"Not marked, it only moved: {box.right - box.left} x {box.bottom - box.top} px at x {box.left}, "
                  f"y {box.top} ({side})")
    print(f"Wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
