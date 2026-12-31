"""The cuts page (cuts.html, spike #576): the beef drawing opens a card on click and from the keyboard, works at phone width,
lists the same cuts as the drawing, and shows a profile's own temperatures. Same setup as test_demo_scrub.py (fixture mode)."""
from __future__ import annotations

import http.server
import json
import os
import threading
from functools import partial
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
URL = "/cuts.html?fixture=1"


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
        b = pw.chromium.launch(channel=os.environ.get("PW_CHANNEL") or None, headless=True)
        yield b
        b.close()


def _open(browser, site, w=1280, h=900):
    page = browser.new_page(viewport={"width": w, "height": h})
    problems: list[str] = []
    page.on("pageerror", lambda e: problems.append(f"script error: {e}"))
    page.on("console", lambda m: problems.append(f"console error: {m.text}") if m.type == "error" else None)
    page.on("response", lambda r: problems.append(f"{r.status} {r.url}") if r.status >= 400 else None)
    page.goto(site + URL)
    page.wait_for_selector("body[data-ready='1']")
    return page, problems


def test_a_click_opens_the_card_for_that_section(browser, site):
    page, problems = _open(browser, site)
    assert page.get_attribute("#card", "data-open") == ""
    page.click("#chart .reg[data-id='rib']")
    assert page.get_attribute("#card", "data-open") == "rib"
    assert "Rib-eye steak" in page.inner_text("#card h2 + ul")
    assert page.get_attribute("#chart .reg[data-id='rib']", "aria-expanded") == "true"
    page.click("#chart .reg[data-id='rib']")   # a second click closes it
    assert page.get_attribute("#card", "data-open") == ""
    page.close()
    assert not problems, problems


def test_the_keyboard_opens_a_card_and_escape_closes_it_and_gives_focus_back(browser, site):
    page, _ = _open(browser, site)
    page.focus("#chart .reg[data-id='chuck']")
    assert page.get_attribute("#card", "data-open") == ""   # focus alone opens nothing
    page.keyboard.press("Enter")
    assert page.get_attribute("#card", "data-open") == "chuck"
    page.keyboard.press("Escape")
    assert page.get_attribute("#card", "data-open") == ""
    assert page.evaluate("document.activeElement.dataset.id") == "chuck"
    page.keyboard.press("Tab")
    page.keyboard.press("Space")
    assert page.get_attribute("#card", "data-open") == "rib"
    page.close()


def test_hover_with_a_mouse_shows_the_card_and_leaving_hides_it(browser, site):
    page, _ = _open(browser, site)
    page.hover("#chart .reg[data-id='flank']")
    assert page.get_attribute("#card", "data-open") == "flank"
    page.mouse.move(2, 2)
    assert page.get_attribute("#card", "data-open") == ""
    page.close()


def test_the_list_and_the_drawing_have_the_same_sections_and_cuts(browser, site):
    page, _ = _open(browser, site)
    drawn = page.eval_on_selector_all("#chart .reg", "els => els.map(e => e.dataset.id)")
    listed = page.eval_on_selector_all("#list section", "els => els.map(e => e.dataset.id)")
    assert drawn == listed and len(drawn) == 9
    for sid in drawn:
        in_list = page.eval_on_selector_all(f"#list section[data-id='{sid}'] li", "els => els.map(e => e.dataset.cut)")
        page.click(f"#list button[data-id='{sid}']")   # the list opens the same card
        in_card = page.eval_on_selector_all("#card li[data-cut]", "els => els.map(e => e.dataset.cut)")
        assert in_list == in_card, sid
    page.close()


def test_a_cut_with_a_profile_shows_the_profiles_own_temperatures_and_one_without_says_so(browser, site):
    page, _ = _open(browser, site)
    catalog = json.loads((ROOT / "web/fixtures/profiles.json").read_text())["profiles"]
    page.click("#chart .reg[data-id='rib']")
    prime = [p for p in catalog if p["cut"] == "prime_rib"]
    shown = page.eval_on_selector_all("#card [data-profile]", "els => els.map(e => [e.dataset.profile, e.innerText])")
    assert [s[0] for s in shown] == [p["id"] for p in prime]
    for (_, text), p in zip(shown, prime):
        assert f"Pull at {p['pull_temp_f']:g}°F" in text and p["name"] in text
    assert page.locator("#card [data-cut='Rib-eye steak'] .none").inner_text() == "Coming soon. No profile in the app yet."
    assert page.locator("#card [data-profile] a").first.get_attribute("href").startswith("/setup.html?profile=prime-rib")
    page.close()


def _group(page, name):
    page.click(f"#groups button[data-group='{name}']")


def test_every_cut_the_app_plans_sits_in_some_animal_and_pork_shows_its_profile(browser, site):
    page, _ = _open(browser, site)
    catalog = json.loads((ROOT / "web/fixtures/profiles.json").read_text())["profiles"]
    assert page.is_hidden("#other")   # nothing is left off every chart
    page.click("#animals button[data-animal='pork']")
    assert page.is_visible("#chart") and page.is_hidden("#noDrawing")
    page.click("#chart .reg[data-id='pork-loin']")
    loin = next(p for p in catalog if p["cut"] == "pork_loin")
    text = page.inner_text("#card [data-profile]")
    assert f"Pull at {loin['pull_temp_f']:g}°F" in text and f"Safe at {loin['safe_temp_f']:g}°F" in text
    _group(page, "poultry")
    assert page.get_attribute("#animals button[aria-pressed=true]", "data-animal") == "chicken"
    page.click("#list button[data-id='bird-whole']")
    assert page.locator("#card [data-profile]").count() >= 1
    page.close()


def test_groups_hold_their_animals_and_a_group_with_one_animal_has_no_animal_row(browser, site):
    page, _ = _open(browser, site)
    names = lambda sel: page.eval_on_selector_all(sel, "els => els.map(e => e.textContent)")   # noqa: E731
    assert names("#groups button") == ["Meat", "Poultry", "Game", "Seafood"]
    assert names("#animals button") == ["Beef", "Pork", "Lamb"]
    _group(page, "poultry")
    assert names("#animals button") == ["Chicken", "Turkey", "Duck and goose"]
    _group(page, "game")
    assert names("#animals button") == ["Venison", "Bison", "Rabbit"]
    assert page.is_hidden("#chart") and page.is_visible("#noDrawing")   # list only
    page.click("#list button[data-id='venison-loin']")
    assert page.locator("#card .none").first.get_attribute("title") == "Coming soon"
    _group(page, "seafood")
    assert page.is_hidden("#animals")
    assert "thick roasts, not quick-cook or raw seafood" in page.inner_text("#groupNote")
    page.close()


def test_seafood_has_only_roast_shaped_cuts_and_none_has_a_profile(browser, site):
    page, _ = _open(browser, site)
    _group(page, "seafood")
    cuts = page.eval_on_selector_all("#list li", "els => els.map(e => e.textContent)")
    assert cuts == ["Whole roasted fish", "Thick salmon side"]
    page.click("#list button[data-id='fish']")
    assert page.locator("#card [data-profile]").count() == 0
    assert page.locator("#card .none").count() == 2
    page.close()


def test_placeholder_drawings_say_so_and_birds_share_one_drawing(browser, site):
    page, problems = _open(browser, site)
    assert page.is_hidden("#placeholder")   # beef is the first drawing, not a placeholder
    drawn = {}
    for group, animals in (("meat", ["pork", "lamb"]), ("poultry", ["chicken", "turkey", "duck"])):
        _group(page, group)
        for a in animals:
            page.click(f"#animals button[data-animal='{a}']")
            assert page.is_visible("#placeholder") and "Placeholder drawing" in page.inner_text("#placeholder")
            ids = page.eval_on_selector_all("#chart .reg", "els => els.map(e => e.dataset.id)")
            listed = page.eval_on_selector_all("#list section", "els => els.map(e => e.dataset.id)")
            assert ids and set(ids) <= set(listed), a   # every polygon is a section of that animal
            drawn[a] = ids
            page.click("#chart .reg >> nth=0")
            assert page.get_attribute("#card", "data-open") == ids[0]
    assert drawn["chicken"] == drawn["turkey"] == drawn["duck"]
    page.close()
    assert not problems, problems


def test_the_page_fits_a_phone_and_a_tap_opens_the_card_in_view(browser, site):
    page, problems = _open(browser, site, 390, 844)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.click("#chart .reg[data-id='short-loin']")
    assert page.get_attribute("#card", "data-open") == "short-loin"
    box = page.locator("#card").bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= 390
    assert "Top loin roast" in page.inner_text("#card")
    assert page.locator("nav.rail a[data-section='cuts']").count() == 1
    page.close()
    assert not problems, problems


def test_the_group_row_fits_a_phone_in_every_group(browser, site):
    page, problems = _open(browser, site, 390, 844)
    for g in ("meat", "poultry", "game", "seafood"):
        _group(page, g)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), g
        assert page.evaluate("[...document.querySelectorAll('#groups button, #animals button')].every(b => b.getBoundingClientRect().right <= innerWidth)"), g
    page.close()
    assert not problems, problems


def test_every_cut_on_the_page_has_a_small_valid_picture_and_it_shows_in_the_card_and_the_list(browser, site):
    import re
    page, problems = _open(browser, site)
    ids = page.evaluate("import('/js/cuts.js').then(m => m.cutIds())")
    assert len(ids) == len(set(ids)) > 50
    for i in ids:
        f = ROOT / "web/img/cuts" / f"{i}.svg"
        assert f.exists(), f"missing picture for {i}"
        text = f.read_text()
        assert len(text.encode()) <= 4096, i
        assert re.search(r'<svg[^>]*viewBox="0 0 96 96"', text) and not re.search(r"<script|\son\w+=|href=|<image|<foreignObject| id=", text, re.I), i
    assert {f.stem for f in (ROOT / "web/img/cuts").glob("*.svg")} == set(ids)   # no file without a cut
    page.wait_for_function("document.querySelectorAll('#list .pic svg').length === document.querySelectorAll('#list .pic').length")
    page.click("#chart .reg[data-id='rib']")
    page.wait_for_function("document.querySelectorAll('#card .pic svg').length === 3")
    assert "Placeholder pictures" in page.inner_text("#card")
    assert page.get_attribute("#card [data-cut-id='beef-rib-eye-steak'] .pic", "aria-label") == "Placeholder picture of rib-eye steak"
    page.close()
    assert not problems, problems


def test_a_missing_picture_file_falls_back_to_a_generic_one_without_breaking_the_page(browser, site):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route("**/img/cuts/beef-back-ribs.svg", lambda r: r.fulfill(status=404, body=""))
    page.route("**/img/cuts/beef-rib-eye-steak.svg", lambda r: r.fulfill(status=200, content_type="image/svg+xml", body="<svg onload='window.hit=1'><script>window.hit=1</script></svg>"))
    page.goto(site + URL)
    page.wait_for_selector("body[data-ready='1']")
    page.click("#chart .reg[data-id='rib']")
    page.wait_for_function("document.querySelectorAll('#card .pic svg').length === 3")
    assert page.locator("#card [data-cut-id='beef-back-ribs'] .pic svg path").count() == 1   # the generic picture
    assert page.evaluate("window.hit") is None   # a file's script never runs
    assert not errors, errors
    page.close()
