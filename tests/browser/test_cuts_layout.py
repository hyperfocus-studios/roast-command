"""The layout of the cuts page (cuts.html): the search results open over the page, and nothing that opens moves the model.
Same setup as test_cuts.py (fixture mode)."""
from __future__ import annotations

import http.server
import os
import threading
from functools import partial
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SIZES = [(1920, 1000), (1366, 768), (390, 844)]
PC = [*SIZES[:2], (1100, 768), (1024, 768), (901, 768)]   # the last three: the buttons take a second row


class _Handler(http.server.SimpleHTTPRequestHandler):
    def translate_path(self, path: str) -> str:
        p = super().translate_path(path)
        rel = Path(p).relative_to(Path(self.directory).resolve())
        return str(ROOT / rel) if rel.parts[:1] == ("assets",) else p

    def log_message(self, *args) -> None:
        pass


class _Server(http.server.ThreadingHTTPServer):
    request_queue_size = 128


@pytest.fixture(scope="module")
def site():
    srv = _Server(("127.0.0.1", 0), partial(_Handler, directory=str(ROOT / "web")))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        b = pw.chromium.launch(channel=os.environ.get("PW_CHANNEL") or None, headless=True, args=["--enable-unsafe-swiftshader"])
        yield b
        b.close()


@pytest.fixture(autouse=True)
def _no_page_left_open(browser):
    """A failed test never reaches its page.close(). Its 3D model would go on drawing and slow down every test after it (#684)."""
    yield
    for context in browser.contexts:
        context.close()


def _open(browser, site, w=1366, h=768, **ctx):
    """The page with the model on it, still (reduced motion), as its box is measured."""
    page = browser.new_page(viewport={"width": w, "height": h}, reduced_motion="reduce", **ctx)
    page.goto(site + "/cuts.html?fixture=1")
    page.wait_for_selector("body[data-ready='1']")
    page.wait_for_selector("#model3d[data-animal='beef'] #view3d canvas", timeout=60000)
    return page


def _places(page):
    """Where the boxes of the page are, from the top of the page, and how tall the page is."""
    return page.evaluate("""() => [...['#view3d', '#groups', '#animals', '#search', '#list'].map(s => { const r = document.querySelector(s).getBoundingClientRect();
        return [s, r.left, r.top + scrollY, r.width, r.height]; }), document.documentElement.scrollHeight]""")


def _focus(page):
    return page.evaluate("document.activeElement.id")


@pytest.mark.parametrize("w,h", [*SIZES, (1024, 768)])
def test_typing_clearing_or_no_match_moves_nothing(browser, site, w, h):
    page = _open(browser, site, w, h)
    was = _places(page)
    for text in ("r", "roast", "zzzz", ""):
        page.fill("#search", text)
        assert page.is_visible("#found") == bool(text), text
        assert _places(page) == was, text
    page.close()


@pytest.mark.parametrize("w,h", SIZES)
def test_the_results_are_a_panel_of_limited_height_under_the_box_and_on_top(browser, site, w, h):
    page = _open(browser, site, w, h)
    page.fill("#search", "r")
    box, found = page.locator("#search").bounding_box(), page.locator("#found").bounding_box()
    assert 0 <= found["y"] - (box["y"] + box["height"]) <= 8
    assert found["height"] <= h / 2 + 2 and found["x"] >= 0 and found["x"] + found["width"] <= w
    assert page.evaluate("document.querySelector('#found').scrollHeight > document.querySelector('#found').clientHeight")   # its own scroll
    assert page.evaluate("([x, y]) => !!document.elementFromPoint(x, y).closest('#found')", [found["x"] + 30, found["y"] + found["height"] - 20])
    gap = page.evaluate("(() => { const b = document.querySelector('#found button'); return b.querySelector('small').getBoundingClientRect().left - b.querySelector('span').getBoundingClientRect().right })()")
    assert gap >= 8   # the cut and its section do not run together
    page.close()


def test_the_results_close_on_a_press_outside_and_open_again_on_a_press_in_the_box(browser, site):
    page = _open(browser, site)
    page.fill("#search", "rack")
    page.click("h1.pageh")
    assert page.is_hidden("#found") and page.input_value("#search") == "rack"
    page.click("#search")
    assert page.is_visible("#found")
    page.close()


def test_the_keyboard_reaches_the_results_and_enter_picks_one(browser, site):
    page = _open(browser, site)
    page.focus("#search")
    page.keyboard.type("picanha")
    page.keyboard.press("Tab")
    assert page.evaluate("document.activeElement.closest('#found') !== null")
    page.keyboard.press("Enter")
    assert page.is_hidden("#found") and page.get_attribute("#card", "data-open") == "sirloin"
    assert _focus(page) == "card"   # not lost with the button that went
    page.close()


def test_the_keyboard_reaches_a_card_with_no_link_and_scrolls_it(browser, site):
    page = _open(browser, site)
    page.focus("#list button[data-id='chuck']")
    page.keyboard.press("Enter")
    assert page.locator("#card a").count() == 0
    page.keyboard.press("Shift+Tab")
    assert _focus(page) == "card"
    for _ in range(30):   # a busy machine drops a scroll key now and then, and the next press works: press again, as a person would
        page.keyboard.press("End")
        page.wait_for_timeout(500)
        if page.evaluate("document.querySelector('#card').scrollTop > 0"):
            break
    else:
        pytest.fail("the End key never scrolled the card")
    page.close()


def test_the_down_arrow_brings_closed_results_back(browser, site):
    page = _open(browser, site)
    page.fill("#search", "rack")
    page.keyboard.press("Escape")
    assert page.is_hidden("#found")
    page.keyboard.press("ArrowDown")
    assert page.is_visible("#found") and _focus(page) == "search"
    page.close()


def test_tab_past_the_results_closes_them(browser, site):
    page = _open(browser, site)
    page.fill("#search", "picanha")
    page.keyboard.press("Tab")
    page.keyboard.press("Tab")
    assert page.is_hidden("#found") and page.evaluate("document.activeElement.dataset.group") == "meat"
    page.close()


def test_escape_closes_the_results_first_and_the_card_second(browser, site):
    page = _open(browser, site)
    page.click("#list button[data-id='rib']")
    page.focus("#search")   # from the keyboard: a press in the box would close the card
    page.keyboard.type("loin")
    page.keyboard.press("Tab")   # on a result
    page.keyboard.press("Escape")
    assert page.is_hidden("#found") and page.get_attribute("#card", "data-open") == "rib"
    assert _focus(page) == "search" and page.input_value("#search") == "loin"
    page.keyboard.press("Escape")
    assert page.get_attribute("#card", "data-open") == ""
    page.close()


def test_a_press_in_the_search_box_keeps_the_focus_there_when_it_closes_a_card(browser, site):
    page = _open(browser, site)
    page.click("#list button[data-id='rib']")
    page.click("#search")
    assert page.get_attribute("#card", "data-open") == ""   # a press outside the card closes it, as before
    page.evaluate("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    page.keyboard.type("loin")
    assert page.input_value("#search") == "loin" and page.is_visible("#found")
    page.close()


@pytest.mark.parametrize("w,h", PC)
def test_on_a_pc_the_model_is_on_screen_and_a_card_opens_beside_it_without_moving_it(browser, site, w, h):
    page = _open(browser, site, w, h)
    was = page.locator("#view3d").bounding_box()
    assert was["y"] + was["height"] <= h and was["width"] * was["height"] > (0.35 if w > 1230 else 0.2) * w * h and was["height"] <= 1.2 * was["width"]
    last = page.locator("#list button").last.get_attribute("data-id")
    for sid in ("rib", last):
        page.click(f"#list button[data-id='{sid}']")
        page.evaluate("window.scrollTo(0, 0)")   # the press may have scrolled to its button; what counts is where the boxes are
        assert page.locator("#view3d").bounding_box() == was, sid
        card, name = page.locator("#card").bounding_box(), page.locator(f"#list button[data-id='{sid}']").bounding_box()
        assert card["x"] >= was["x"] + was["width"] and card["y"] >= was["y"] and card["y"] + card["height"] <= was["y"] + was["height"] + 1, sid
        side = page.locator("#list").bounding_box()
        assert side["y"] <= name["y"] and name["y"] + name["height"] <= side["y"] + side["height"], sid   # its section stays in the list's view
    page.close()


def test_on_a_pc_a_cut_found_in_the_search_shows_in_the_card_without_scrolling_the_page(browser, site):
    page = _open(browser, site)
    page.fill("#search", "rib cap")
    page.click("#found button")
    assert page.evaluate("scrollY") == 0
    card, cut = page.locator("#card").bounding_box(), page.locator("#card li.picked").bounding_box()
    assert card["y"] <= cut["y"] and cut["y"] + cut["height"] <= card["y"] + card["height"]
    page.close()


def test_on_a_pc_with_no_picture_the_list_and_the_card_take_the_whole_width(browser, site):
    page = _open(browser, site)
    page.evaluate("for (const e of document.querySelector('.cuts-draw').children) e.hidden = true")
    page.click("#list button[data-id='rib']")
    all_, card, names = (page.locator(s).bounding_box() for s in (".cuts", "#card", "#list"))
    assert names["x"] == all_["x"] and card["x"] + card["width"] == pytest.approx(all_["x"] + all_["width"], abs=1)
    assert card["y"] == names["y"] and card["x"] >= names["x"] + names["width"]
    page.close()


def test_on_a_phone_the_order_stays_controls_model_card_list(browser, site):
    page = _open(browser, site, 390, 844)
    tops = [page.locator(s).bounding_box()["y"] for s in ("#search", "#groups", "#animals", "#view3d", "#card", "#list")]
    assert tops == sorted(tops) and len(set(tops)) == 6
    page.close()
