"""scripts/mark_changes.py: it marks what changed on a screenshot, and not what only moved."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import mark_changes  # noqa: E402
from mark_changes import find_changes  # noqa: E402


def _words(seed: int, h: int = 12, w: int = 80) -> np.ndarray:
    """A block that looks like a line of text: no two seeds alike."""
    return np.random.default_rng(seed).integers(60, 256, (h, w, 3), dtype=np.uint8)


def _page(*blocks, height: int = 400, width: int = 300) -> np.ndarray:
    page = np.full((height, width, 3), 20, dtype=np.uint8)
    for top, left, block in blocks:
        page[top:top + block.shape[0], left:left + block.shape[1]] = block
    return page


def _covers(box, top, left, h=12, w=80):
    return tuple(box) == (top, left, top + h, left + w)


def test_the_same_picture_has_no_changes():
    page = _page((20, 20, _words(1)))
    assert find_changes(page, page.copy()) == ([], [])


def test_rendering_noise_is_not_a_change():
    page = _page((20, 20, _words(1)))
    noisy = page.copy()
    noisy[22, 25] -= 5
    assert find_changes(page, noisy)[0] == []


def test_a_change_in_place_is_boxed_in_both_pictures():
    before = _page((20, 20, _words(1)), (100, 20, _words(2)), (200, 20, _words(3)))
    after = _page((20, 20, _words(1)), (100, 20, _words(9)), (200, 20, _words(3)))
    [change], moved = find_changes(before, after)
    assert change.kind == "changed" and not moved
    assert _covers(change.before, 100, 20) and _covers(change.after, 100, 20)


def test_changes_far_apart_get_their_own_boxes_in_order():
    before = _page((20, 20, _words(1)), (100, 20, _words(2)), (300, 20, _words(3)))
    after = _page((20, 20, _words(7)), (100, 20, _words(2)), (300, 20, _words(8)))
    changes, _ = find_changes(before, after)
    assert [c.after.top for c in changes] == [20, 300]


@pytest.mark.parametrize("taller", [0, 30])      # a fixed window, and a full-page picture that grew
def test_a_new_line_is_marked_and_what_it_moved_down_is_not(taller):
    before = _page((20, 20, _words(1)), (100, 20, _words(2)), (200, 20, _words(3)))
    after = _page((20, 20, _words(1)), (60, 20, _words(9)), (130, 20, _words(2)), (230, 20, _words(3)), height=400 + taller)
    [change], _ = find_changes(before, after)
    assert change.kind == "added" and _covers(change.after, 60, 20)
    [change], _ = find_changes(after, before)
    assert change.kind == "removed" and _covers(change.before, 60, 20)


def test_a_texture_that_stays_in_place_does_not_mark_moved_content():
    before = _page((20, 20, _words(1)), (100, 20, _words(2)), (200, 20, _words(3)))
    after = _page((20, 20, _words(1)), (61, 20, _words(9)), (131, 20, _words(2)), (231, 20, _words(3)))
    texture = (np.indices((400, 300)).sum(axis=0) % 4)[..., None].astype(np.uint8)
    [change], _ = find_changes(np.minimum(before, 250) + texture, np.minimum(after, 250) + texture)
    assert change.kind == "added" and _covers(change.after, 61, 20)


def test_a_line_moved_past_the_bottom_edge_is_reported_not_boxed():
    before = _page((20, 20, _words(1)), (380, 20, _words(2)))
    after = _page((20, 20, _words(1)), (60, 20, _words(9)))
    after[90:] = before[60:370]
    after[60:72, 20:100] = _words(9)
    [change], moved = find_changes(before, after)
    assert _covers(change.after, 60, 20) and moved


@pytest.mark.parametrize("taller", [0, 30])
def test_a_column_that_grew_does_not_mark_the_one_next_to_it(taller):
    right = [(top, 180, _words(50 + top)) for top in range(20, 360, 40)]
    before = _page((20, 20, _words(1)), (100, 20, _words(2)), (200, 20, _words(3)), *right)
    after = _page((20, 20, _words(1)), (60, 20, _words(9)), (130, 20, _words(2)), (230, 20, _words(3)), *right,
                  height=400 + taller)
    [change], _ = find_changes(before, after)
    assert _covers(change.after, 60, 20)


def test_a_part_that_matches_in_one_direction_only_still_ends():
    """Rows that match nowhere next to columns that do, with as much left over either way."""
    a, b = _words(1, 6, 6), _words(2, 9, 6)
    b[:6, 3], b[6:, 3] = a[:, 0], a[5, 0]
    changes, _ = find_changes(a, b)
    assert changes


def test_a_line_pushed_under_the_bottom_menu_is_not_boxed():
    bar = np.full((55, 300, 3), 90, dtype=np.uint8)
    lines = [(top, 20, _words(top)) for top in range(20, 340, 30)]
    before = _page(*lines, (345, 0, bar))
    after = _page((20, 20, _words(9)), *[(top + 30, 20, block) for top, _, block in lines], (345, 0, bar))
    [change], moved = find_changes(before, after)
    assert _covers(change.after, 20, 20) and [m.before.top for m in moved] == [320]


def test_a_line_that_went_somewhere_else_is_marked_in_both_places():
    lines = [_words(seed) for seed in range(1, 7)]
    before = _page(*[(20 + 40 * i, 20, line) for i, line in enumerate(lines)])
    after = _page(*[(20 + 40 * i, 20, line) for i, line in enumerate(lines[1:] + lines[:1])])
    changes, _ = find_changes(before, after)
    assert [c.kind for c in changes] == ["removed", "added"]


def _card(height: int, border: int = 1) -> np.ndarray:
    card = np.full((height, 200, 3), 120, dtype=np.uint8)
    card[border:-border, border:-border] = 60
    card[10:22, 10:90] = _words(5)
    return card


def test_a_card_among_look_alikes_is_boxed_whole():
    cards = [_card(50) for _ in range(5)]
    for seed, card in enumerate(cards):
        card[20:32, 10:90] = _words(30 + seed)
        card[10:20, 10:90] = 60
    before = _page(*[(20 + 60 * i, 20, card) for i, card in enumerate(cards)])
    after = _page(*[(20 + 60 * i, 20, card) for i, card in enumerate(cards[:2] + cards[3:])])
    [change], _ = find_changes(before, after)
    assert change.kind == "removed" and _covers(change.before, 140, 20, 50, 200)
    [change], _ = find_changes(after, before)
    assert change.kind == "added" and _covers(change.after, 140, 20, 50, 200)


def test_words_on_one_line_share_a_box_but_lines_do_not():
    before = _page((20, 20, _words(1)), (20, 118, _words(2)), (60, 20, _words(3)))
    after = _page((20, 20, _words(4)), (20, 118, _words(5)), (60, 20, _words(6)))
    changes, _ = find_changes(before, after)
    assert [tuple(c.after) for c in changes] == [(20, 20, 32, 198), (60, 20, 72, 100)]


def test_layout_rounding_is_not_marked_next_to_a_real_change():
    before = _page((20, 20, _words(1)), (100, 20, _card(50)), (200, 20, _words(2)), (300, 20, _words(3)))
    after = _page((20, 20, _words(9)), (100, 20, _card(51)), (201, 20, _words(2)), (301, 20, _words(3)))
    [change], moved = find_changes(before, after)
    assert _covers(change.after, 20, 20) and moved


def test_a_nudge_is_marked_when_it_is_the_only_change():
    changes, _ = find_changes(_page((100, 20, _words(1))), _page((101, 22, _words(1))))
    assert changes


def test_a_thicker_border_and_a_new_divider_are_changes():
    before = _page((20, 20, _words(1)), (100, 20, _card(50)), (300, 20, _words(3)))
    divider = np.full((1, 200, 3), 120, dtype=np.uint8)
    after = _page((20, 20, _words(9)), (100, 20, _card(50, border=2)), (250, 20, divider), (300, 20, _words(3)))
    changes, _ = find_changes(before, after)
    assert [c.after.top for c in changes][-1] == 250 and any(98 <= c.after.top <= 102 for c in changes)


def test_pictures_of_different_widths_are_refused():
    with pytest.raises(ValueError, match="300 and 200"):
        find_changes(_page(), _page(width=200))


GLYPHS = {"0": "0110100110011001100101100000", "1": "0010011000100010001001110000", "7": "1111000100100010010001000000",
          "8": "0110100101101001100101100000", "9": "0110100101110001001001000000", "C": "0111100010001000100001110000"}


def _text(page: np.ndarray, top: float, left: int, words: str, color=(200, 220, 210), space: int = 2) -> None:
    """Draw digits 12 pixels high, softened when they start at a part of a pixel, as a browser does."""
    for n, char in enumerate(words):
        if char != " ":
            ink = np.array([int(bit) for bit in GLYPHS[char]], float).reshape(7, 4).repeat(2, 0).repeat(2, 1)
            part = top - int(top)
            ink = np.pad(ink, ((0, 1), (0, 0))) * (1 - part) + np.pad(ink, ((1, 0), (0, 0))) * part
            spot = page[int(top):int(top) + 15, left + n * (8 + space):left + n * (8 + space) + 8]
            spot[:] = np.round(spot + ink[..., None] * (np.array(color) - spot))


def _blank(color: int = 10) -> np.ndarray:
    return np.full((400, 300, 3), color, dtype=np.uint8)


def _scanlines(page: np.ndarray) -> np.ndarray:
    lined = page.copy()
    lined[::3] = (page[::3] * 0.8).astype(np.uint8)
    return lined


def _cards(top: float, code: str) -> np.ndarray:
    """Two cards with a bright swatch and dim text under it, as on the style guide page."""
    page = _blank().astype(float)
    first, part = int(top), top - int(top)
    for left in (20, 160):
        for high, inset, color in ((90, 0, 40), (88, 1, 12), (44, 1, (124, 255, 155))):
            spot = page[first + inset:first + inset + high + 1, left + inset:left + 120 - inset]
            cover = np.ones((high + 1, 1, 1))
            cover[0], cover[-1] = 1 - part, part        # an edge at a part of a pixel is a mix of both colors
            spot[:] = spot + cover * (np.array(color) - spot)
    page = np.round(page).astype(np.uint8)
    _text(page, top + 60, 30, code, (90, 130, 100))
    _text(page, top + 60, 170, "80C9", (90, 130, 100))
    return page


@pytest.mark.parametrize("lined", [False, True])
def test_a_digit_in_dim_text_is_marked_though_its_bright_card_moved(lined):
    before, after = _cards(40, "7C91"), _cards(63.4, "0C91")
    if lined:
        before, after = _scanlines(before), _scanlines(after)
    changes, _ = find_changes(before, after)
    assert any(c.before.top < 112 and c.before.bottom > 102 and c.before.left <= 30 < c.before.right for c in changes)
    assert any(c.after.top < 136 and c.after.bottom > 125 and c.after.left <= 30 < c.after.right for c in changes)


def test_text_drawn_again_at_part_of_a_pixel_under_scanlines_only_moved():
    before, after = _blank(), _blank()
    _text(before, 40, 20, "1079")
    _text(after, 40, 20, "1078")
    for row in range(4):
        _text(before, 100 + 40 * row, 20, "17 80 9C")
        _text(after, 107.4 + 40 * row, 20, "17 80 9C")
    [change], _ = find_changes(_scanlines(before), _scanlines(after))
    assert change.after.bottom < 60


def test_digits_that_changed_places_are_marked():
    before, after = _blank(), _blank()
    _text(before, 100, 20, "19", space=8)
    _text(after, 100, 20, "91", space=8)
    [change], _ = find_changes(before, after)
    assert change.before.left <= 24 and change.before.right >= 40


def test_a_panel_that_closed_at_the_bottom_is_a_change():
    page = _page((20, 20, _words(1)), (100, 20, _words(2)))
    [change], _ = find_changes(_page((20, 20, _words(1)), (100, 20, _words(2)), (370, 20, _words(3))), page)
    assert _covers(change.before, 370, 20)


def test_blank_space_gets_no_box():
    before = _page((20, 20, _words(1)), (100, 20, _words(2)))
    after = _page((20, 20, _words(1)), (100, 20, _words(2)), (200, 20, _words(3)))
    [change], _ = find_changes(before, after)
    assert change.kind == "added" and change.before.empty


@pytest.mark.parametrize("label", [False, True])     # a word in the picture that did not change
def test_a_large_drawing_that_was_repainted_is_boxed_with_the_words_on_it(label):
    ys, xs = np.indices((160, 200))
    roast = ((ys - 80) / 80) ** 2 + ((xs - 100) / 100) ** 2 < 1
    pages = []
    for color, seed in (((30, 180, 90), 2), ((190, 40, 30), 3)):
        drawing = np.full((160, 200, 3), 20, dtype=np.uint8)
        drawing[roast] = color
        page = _page((20, 20, _words(1)), (100, 40, drawing), (150, 60, _words(seed)))
        if label:
            page[200:212, 100:180] = _words(4)
        pages.append(page)
    [change], _ = find_changes(*pages)
    for box in change:
        assert box.top <= 102 and box.bottom >= 258 and box.left <= 42 and box.right >= 238


def test_a_large_drawing_that_moved_down_is_not_marked():
    ys, xs = np.indices((160, 200))
    drawing = np.full((160, 200, 3), 20, dtype=np.uint8)
    drawing[((ys - 80) / 80) ** 2 + ((xs - 100) / 100) ** 2 < 1] = (30, 180, 90)
    before = _page((20, 20, _words(1)), (100, 40, drawing), (150, 60, _words(2)))
    after = _page((20, 20, _words(1)), (60, 20, _words(9)), (130, 40, drawing), (180, 60, _words(2)))
    [change], _ = find_changes(before, after)
    assert change.kind == "added" and _covers(change.after, 60, 20)


def test_black_artwork_on_a_transparent_background_is_compared(tmp_path):
    Image = pytest.importorskip("PIL.Image")
    paths = [str(tmp_path / name) for name in ("before.png", "after.png", "marked.png")]
    for path, left in zip(paths, (40, 120)):
        art = np.zeros((200, 200, 4), dtype=np.uint8)
        art[60:90, left:left + 30, 3] = 255
        Image.fromarray(art).save(path)
    assert mark_changes.main(paths) == 0


@pytest.mark.parametrize("lined", [False, True])
@pytest.mark.parametrize("color, background", [((225, 225, 190), 245), ((120, 200, 140), 20), ((90, 100, 95), 20)])
@pytest.mark.parametrize("high, step", [(12, 25), (40, 18), (40, 40), (120, 25)])
def test_a_flat_fill_that_got_another_color_is_boxed_whole(lined, color, background, high, step):
    pages = []
    for fill in (color, [value - step for value in color]):
        page = np.full((400, 300, 3), background, dtype=np.uint8)
        page[20:32, 20:100] = _words(1)
        page[100:100 + high, 40:240] = fill
        pages.append(_scanlines(page) if lined else page)
    [change], _ = find_changes(*pages)
    for box in change:
        assert box.top <= 103 and box.bottom >= 97 + high and box.left <= 42 and box.right >= 238


def test_a_fill_that_moved_down_and_got_another_color_is_boxed():
    pages = []
    for top, color in ((100, (225, 225, 190)), (130, (180, 180, 145))):
        page = _page((20, 20, _words(1)))
        page[top:top + 40, 40:240] = color
        if top > 100:
            page[50:62, 20:100] = _words(2)
        pages.append(page)
    changes, _ = find_changes(*pages)
    assert any(c.after.top <= 132 and c.after.bottom >= 168 and c.after.right >= 238 for c in changes)


def test_what_was_removed_near_the_bottom_is_marked_when_its_neighbor_is_still_there():
    before = _page((20, 20, _words(1)), (340, 20, _words(2, w=60)), (340, 120, _words(3, w=150)), (362, 20, _words(4, w=60)))
    after = _page((20, 20, _words(1)), (340, 105, _words(3, w=150)), (362, 20, _words(5, w=140)))
    changes, _ = find_changes(before, after)
    assert min(c.before.top for c in changes if not c.before.empty) <= 341


def test_words_with_dots_between_them_share_a_box():
    pages = []
    for color in (200, 120):
        page = _blank()
        for left, wide in ((20, 60), (102, 4), (126, 60)):
            page[100 + (6 if wide == 4 else 0):110 if wide == 4 else 119, left:left + wide] = color
        pages.append(page)
    assert len(find_changes(*pages)[0]) == 1


def test_new_and_removed_boxes_over_one_spot_get_one_number():
    gone = mark_changes.Change(mark_changes.Box(100, 40, 120, 140), mark_changes.Box(190, 40, 190, 40))
    new = mark_changes.Change(mark_changes.Box(190, 40, 190, 40), mark_changes.Box(102, 40, 122, 140))
    [change] = mark_changes._merge([gone, new], mark_changes.GAP)
    assert change.kind == "changed"


def test_moved_text_in_another_color_is_marked():
    before, after = _blank(), _blank()
    _text(before, 100, 20, "17 80 9C", (200, 220, 210))
    _text(after, 130, 20, "17 80 9C", (140, 154, 147))
    gone, new = find_changes(before, after)[0]
    assert gone.before.left <= 22 and gone.before.right >= 90 and new.after.left <= 22 and new.after.right >= 90


def test_spaced_letters_are_one_word():
    page = _blank()
    _text(page, 100, 20, "8098", space=5)
    [word] = mark_changes._pieces(mark_changes._drawing(page), [mark_changes.Box(98, 18, 116, 80)])
    assert word.left <= 21 and word.right >= 66


def test_a_difference_is_never_called_the_same(monkeypatch):
    before = _page((100, 20, _words(1)))
    after = before.copy()
    after[104:107, 30:34] = 255 - after[104:107, 30:34]
    monkeypatch.setattr(mark_changes, "_pair_up", lambda *args: ([], []))
    [change], _ = find_changes(before, after)
    assert change.after.top <= 104 and change.after.bottom >= 107


def test_problems_with_the_files_are_told_in_one_line(tmp_path, capsys):
    Image = pytest.importorskip("PIL.Image")
    good, other, text = (str(tmp_path / name) for name in ("a.png", "b.png", "notes.png"))
    Image.fromarray(_page((100, 20, _words(1)))).save(good)
    Image.fromarray(_page((100, 20, _words(2)))).save(other)
    Path(text).write_text("not a picture")
    out = str(tmp_path / "marked.png")
    for args in ([good, str(tmp_path / "missing.png"), out], [good, text, out], [good, other, str(tmp_path / "none" / "m.png")],
                 [good, other, str(tmp_path / "marked")], [good, other, other]):
        assert mark_changes.main(args) == 2
        assert len(capsys.readouterr().err.splitlines()) == 1
    assert np.array_equal(np.asarray(Image.open(other)), _page((100, 20, _words(2))))      # not overwritten


def test_a_tall_picture_goes_side_by_side_and_the_number_stays_in_view():
    pytest.importorskip("PIL.Image")
    before = _page((0, 20, _words(1)), height=1500, width=800)
    after = _page((0, 20, _words(2)), height=1500, width=800)
    changes, _ = find_changes(before, after)
    picture = np.asarray(mark_changes.draw(before, after, changes))
    assert picture.shape[1] > 1600
    marks = np.nonzero((picture == mark_changes.MARK).all(axis=2))[0]
    assert picture.shape[0] >= 1500 and marks.max() - marks.min() > 20


@pytest.mark.parametrize("width, side_by_side", [(300, True), (1280, False)])
def test_the_command_writes_one_picture(tmp_path, width, side_by_side):
    Image = pytest.importorskip("PIL.Image")        # requirements-dev.txt
    paths = [str(tmp_path / name) for name in ("before.png", "after.png", "marked.png")]
    Image.fromarray(_page((100, 20, _words(1)), width=width)).save(paths[0])
    Image.fromarray(_page((100, 20, _words(2)), width=width)).save(paths[1])
    assert mark_changes.main(paths) == 0
    marked = Image.open(paths[2])
    assert (marked.width > width * 2) if side_by_side else (marked.width == width and marked.height > 800)
    assert mark_changes.MARK in {color for _, color in marked.getcolors(1 << 24)}
    line = np.asarray(marked)[:28, :, 0] > 128         # the line that says what the boxes mean, whole and on top
    assert line.any() and not line[:, -4:].any() and np.nonzero(line.any(axis=0))[0].max() > 350


@pytest.mark.parametrize("step, message", [(0, "The pictures are the same. Nothing written."),
                                           (3, "No color differs by more than 12 of 255 levels. Nothing written.")])
def test_nothing_to_mark_is_a_success_with_a_message(tmp_path, capsys, step, message):
    Image = pytest.importorskip("PIL.Image")
    before, after, out = (tmp_path / name for name in ("before.png", "after.png", "marked.png"))
    page = _page((100, 20, _words(1)))
    Image.fromarray(page).save(before)
    Image.fromarray(np.where(page > 128, page - step, page).astype(np.uint8)).save(after)
    assert mark_changes.main([str(before), str(after), str(out)]) == 0
    assert capsys.readouterr().out.strip() == message
    assert not out.exists()
