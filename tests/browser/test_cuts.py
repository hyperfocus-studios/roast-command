"""The cuts page (cuts.html, spike #576): the beef drawing opens a card on click and from the keyboard, works at phone width,
lists the same cuts as the drawing, and shows a profile's own temperatures. Same setup as test_demo_scrub.py (fixture mode)."""
from __future__ import annotations

import http.server
import json
import os
import threading
import time
from functools import partial
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
URL = "/cuts.html?fixture=1&3d=0"   # the drawing; the 3D tests below use URL3D
URL3D = "/cuts.html?fixture=1"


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
    assert page.locator("#card [data-cut='Rib-eye steak'] .none").inner_text() == "No profile yet."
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
    assert f"Pull at {loin['pull_temp_f']:g}°F" in text
    assert f"Before carving, check the thickest part with a thermometer you trust. It must read {loin['safe_temp_f']:g}°F or higher." in text
    assert "Safe at" not in text and "safe" not in text.lower().replace("food safety", "")   # the page never says a cut is safe (COPY_STYLE rule 5)
    _group(page, "poultry")
    assert page.get_attribute("#animals button[aria-pressed=true]", "data-animal") == "chicken"
    page.click("#list button[data-id='bird-body']")
    assert page.locator("#card [data-profile]").count() >= 1
    page.close()


def _tabs(page):
    """Every (group id, animal id) pair on the page, in order."""
    out = []
    for g in page.eval_on_selector_all("#groups button", "els => els.map(e => e.dataset.group)"):
        _group(page, g)
        shown = page.eval_on_selector_all("#animals button", "els => els.map(e => e.dataset.animal)")
        out += [(g, a) for a in shown] if shown else [(g, page.evaluate("document.querySelector('#list section').dataset.id"))]
    return out


def _go(page, g, a):
    _group(page, g)
    if page.is_visible("#animals"):
        page.click(f"#animals button[data-animal='{a}']")


def test_groups_hold_their_animals_and_a_group_with_one_animal_has_no_animal_row(browser, site):
    page, _ = _open(browser, site)
    names = lambda sel: page.eval_on_selector_all(sel, "els => els.map(e => e.textContent)")   # noqa: E731
    assert names("#groups button") == ["Meat", "Poultry", "Game", "Exotic", "Variety meats", "Seafood"]
    assert names("#animals button") == ["Beef", "Veal", "Pork", "Lamb", "Mutton", "Goat"]
    _group(page, "poultry")
    assert names("#animals button")[:4] == ["Chicken", "Turkey", "Duck", "Goose"]
    _group(page, "game")
    assert names("#animals button")[:3] == ["Venison", "Elk", "Moose"] and "Bison" in names("#animals button")
    _group(page, "exotic")
    assert {"Alligator", "Kangaroo", "Ostrich", "Emu", "Frog"} <= set(names("#animals button"))
    _group(page, "variety")
    assert page.is_hidden("#chart") and page.is_visible("#noDrawing")   # lists only
    assert "Oxtail" in page.inner_text("#list")
    _group(page, "seafood")
    assert names("#animals button") == ["Whole fish", "Sides and loins"]
    assert "thick roasts, not quick-cook or raw seafood" in page.inner_text("#groupNote")
    page.close()


def test_seafood_is_whole_fish_and_thick_sides_only_and_none_has_a_profile(browser, site):
    page, _ = _open(browser, site)
    _group(page, "seafood")
    assert page.is_visible("#animals") and "thick roasts, not quick-cook or raw seafood" in page.inner_text("#groupNote")
    cuts = page.eval_on_selector_all("#list li", "els => els.map(e => e.dataset.cut)")
    assert {"Whole sea bass", "Whole branzino", "Whole trout", "Whole red snapper", "Whole salmon", "Whole black cod", "Whole turbot",
            "Whole grouper", "Whole sturgeon", "Whole roasted fish"} <= set(cuts)
    page.click("#list button[data-id='fish-fillet']")
    assert page.locator("#card [data-profile]").count() == 0 and page.locator("#card .none").count() == 10
    page.click("#animals button[data-animal='fishside']")
    cuts = page.eval_on_selector_all("#list li", "els => els.map(e => e.dataset.cut)")
    assert {"Thick salmon side", "Halibut", "Thick cod loin", "Swordfish loin roast"} <= set(cuts)
    assert page.is_visible("#chart") and page.locator("#chart .reg").count() == 2
    page.close()


def test_every_animal_has_a_drawing_or_a_list_and_every_region_and_cut_lines_up(browser, site):
    page, problems = _open(browser, site)
    seen = set()
    for g, a in _tabs(page):
        _go(page, g, a)
        listed = page.eval_on_selector_all("#list section", "els => els.map(e => e.dataset.id)")
        assert listed and page.locator("#list li").count() > 0, a
        if g == "variety":
            assert page.is_hidden("#chart"), a
            continue
        assert page.is_visible("#chart") and page.is_visible("#placeholder") == (a != "beef"), a
        ids = page.eval_on_selector_all("#chart .reg", "els => els.map(e => e.dataset.id)")
        assert set(ids) == set(listed), (a, ids, listed)   # a polygon for every section, a section for every polygon
        for sid in ids:   # every cut is in a section that opens a card
            page.click(f"#list button[data-id='{sid}']")
            assert page.locator("#card li[data-cut]").count() == page.locator(f"#list section[data-id='{sid}'] li").count(), sid
        seen.add(a)
    assert {"venison", "bison", "rabbit", "seafood", "alligator", "hare", "kangaroo", "frog", "quail", "ostrich", "fishside"} <= seen
    page.close()
    assert not problems, problems


def test_the_birds_have_their_own_silhouettes(browser, site):
    page, _ = _open(browser, site)
    _group(page, "poultry")
    marks = {}
    for a in ("chicken", "turkey", "duck", "goose"):
        page.click(f"#animals button[data-animal='{a}']")
        marks[a] = page.inner_html("#regions")
    assert len(set(marks.values())) == 4
    page.close()


def test_whole_animals_are_a_control_and_a_list_entry_with_a_card_and_no_facts(browser, site):
    page, _ = _open(browser, site)
    for a, sid, name in (("pork", "pork-whole", "Whole pig"), ("lamb", "lamb-whole", "Whole lamb"), ("goat", "goat-whole", "Whole goat")):
        _go(page, "meat", a)
        assert page.locator(f"#list section[data-id='{sid}'] li").inner_text().strip() == name
        reg = page.locator(f"#chart .reg[data-id='{sid}']")
        assert reg.get_attribute("tabindex") == "0" and reg.get_attribute("role") == "button"
        reg.focus()
        page.keyboard.press("Enter")
        assert page.get_attribute("#card", "data-open") == sid
        card = page.inner_text("#card")
        assert name in card and "No profile yet" in card and "°" not in card and page.locator("#card [data-profile]").count() == 0
        page.wait_for_function("document.querySelectorAll('#card .pic svg').length === 1")
        page.keyboard.press("Escape")
    page.close()


def test_the_search_finds_cuts_across_animals_and_a_click_opens_its_section(browser, site):
    page, problems = _open(browser, site)
    page.fill("#search", "oxtail")
    assert page.locator("#found button").count() == 1
    page.click("#found button")
    assert page.get_attribute("#card", "data-open") == "beef-variety-all"
    page.fill("#search", "rack")
    assert page.locator("#found button").count() > 3
    page.fill("#search", "zzzz")
    assert "No cut matches" in page.inner_text("#found")
    page.fill("#search", "")
    assert page.is_hidden("#found")
    page.fill("#search", "tomahawk")
    page.click("#found button")
    assert page.get_attribute("#card", "data-open") == "rib" and "Tomahawk steak" in page.inner_text("#card")
    page.close()
    assert not problems, problems


def test_the_typed_names_hold_no_temperature_time_or_unwanted_seafood(browser, site):
    page, _ = _open(browser, site)
    ids = page.evaluate("import('/js/cuts.js').then(m => m.cutIds())")
    assert not [i for i in ids if any(w in i for w in ("tuna", "lobster", "crab", "shrimp", "scallop", "oyster", "mussel", "clam", "sushi", "dog", "horse", "whale"))]
    src = (ROOT / "web/js/cuts-data.js").read_text()
    assert "°" not in src and "minutes" not in src and "internal temp" not in src
    page.close()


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


def test_the_page_fits_a_phone_in_every_group_and_animal(browser, site):
    page, problems = _open(browser, site, 390, 844)
    for g, a in _tabs(page):
        _go(page, g, a)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (g, a)
        assert page.evaluate("[...document.querySelectorAll('#groups button, #animals button')].every(b => b.getBoundingClientRect().right <= innerWidth)"), (g, a)
        assert page.evaluate("(() => { const r = document.querySelector('#chart').getBoundingClientRect(); return r.width === 0 || r.right <= innerWidth })()"), (g, a)
    page.close()
    assert not problems, problems


def test_every_cut_on_the_page_has_a_small_valid_picture_and_it_shows_in_the_card_and_the_list(browser, site):
    import re
    page, problems = _open(browser, site)
    ids = page.evaluate("import('/js/cuts.js').then(m => m.cutIds())")
    assert len(ids) == len(set(ids)) > 300
    for i in ids:
        f = ROOT / "web/img/cuts" / f"{i}.svg"
        assert f.exists(), f"missing picture for {i}"
        text = f.read_text()
        assert len(text.encode()) <= 4096, i
        assert re.search(r'<svg[^>]*viewBox="0 0 96 96"', text) and not re.search(r"<script|\son\w+=|href=|<image|<foreignObject| id=", text, re.I), i
    assert {f.stem for f in (ROOT / "web/img/cuts").glob("*.svg")} == set(ids)   # no file without a cut
    page.wait_for_function("document.querySelectorAll('#list .pic svg').length === document.querySelectorAll('#list .pic').length")
    page.click("#chart .reg[data-id='rib']")
    page.wait_for_function("document.querySelectorAll('#card .pic svg').length === 5")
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
    page.wait_for_function("document.querySelectorAll('#card .pic svg').length === 5")
    assert page.locator("#card [data-cut-id='beef-back-ribs'] .pic svg path").count() == 1   # the generic picture
    assert page.evaluate("window.hit") is None   # a file's script never runs
    assert not errors, errors
    page.close()


# --- the 3D model on the page (spike, roast3d/cuts3d.js from #585) ---
def _wait3d(page):
    page.wait_for_function("document.querySelector('#model3d') && !document.querySelector('#model3d').hidden && window.__cuts3d !== undefined || document.querySelector('#view3d canvas')", timeout=20000)


def _open3d(browser, site, w=1280, h=900, **ctx):
    page = browser.new_page(viewport={"width": w, "height": h}, **ctx)
    page.goto(site + URL3D)
    page.wait_for_selector("body[data-ready='1']")
    return page


def test_beef_shows_the_3d_model_in_place_of_the_drawing_and_a_click_opens_the_card(browser, site):
    page = _open3d(browser, site)
    page.wait_for_selector("#view3d canvas", timeout=20000)
    assert page.is_visible("#model3d") and page.is_hidden("#chart")
    assert page.locator("#view3d button").count() > 0   # the 3D labels are buttons
    page.locator("#view3d button:visible", has_text="Sirloin").first.click()   # the whole animal names its sections
    assert page.get_attribute("#card", "data-open") == "sirloin"
    page.locator("#view3d button:visible", has_text="Tri-tip").first.click()   # then its cuts
    assert page.get_attribute("#card", "data-open") == "sirloin"
    assert page.locator("#card li[data-cut-id='beef-tri-tip-roast'].picked").count() == 1
    page.close()


def test_a_slow_tap_on_a_cut_in_the_3d_view_keeps_the_card_open_and_switches_cut(browser, site):
    """Mike's #577 review: a press in the model closed the card, because the press-outside rule did not know the model. A real
    tap holds the button down for a moment, so click(delay=100) is the test; the instant click of Playwright hid it."""
    page = _open3d(browser, site)
    page.wait_for_selector("#view3d canvas", timeout=20000)
    page.locator("#view3d button:visible", has_text="Sirloin").first.click(delay=100)
    assert page.get_attribute("#card", "data-open") == "sirloin"
    page.locator("#view3d button:visible", has_text="Tri-tip").first.click(delay=100)
    assert page.get_attribute("#card", "data-open") == "sirloin"
    assert page.locator("#card li[data-cut-id='beef-tri-tip-roast'].picked").count() == 1
    page.close()


def test_a_drag_to_turn_the_3d_model_does_not_close_the_card(browser, site):
    page = _open3d(browser, site)
    page.wait_for_selector("#view3d canvas", timeout=20000)
    page.locator("#view3d button:visible", has_text="Sirloin").first.click(delay=100)
    box = page.locator("#view3d canvas").bounding_box()
    x, y = box["x"] + 20, box["y"] + 20   # an empty corner on screen: a press there picks no cut
    assert page.evaluate("([x, y]) => document.elementFromPoint(x, y).tagName", [x, y]) == "CANVAS"
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 120, y + 10, steps=8)
    page.mouse.up()
    assert page.get_attribute("#card", "data-open") == "sirloin"
    page.close()


CARD_TOP = "() => Math.round(document.getElementById('card').getBoundingClientRect().top)"


def test_on_a_phone_a_tap_on_the_model_brings_the_card_into_view_under_it(browser, site):
    """#577 review: the card opened about 950 px down, under the screen. Now enough of it is on screen to read, with the model above it."""
    page = _open3d(browser, site, 390, 844, has_touch=True, is_mobile=True)
    page.wait_for_selector("#view3d canvas", timeout=20000)
    page.wait_for_timeout(3500)   # the clip ends with the sections named
    page.locator("#view3d button:visible", has_text="Sirloin").first.click(delay=100)
    assert page.get_attribute("#card", "data-open") == "sirloin"
    page.wait_for_function(f"({CARD_TOP})() < innerHeight - 200")
    assert page.evaluate("document.getElementById('view3d').getBoundingClientRect().bottom") > 100   # the model is still on screen
    page.close()


def test_on_a_phone_a_tap_in_the_list_or_the_search_brings_the_card_to_the_top(browser, site):
    page = _open3d(browser, site, 390, 844, has_touch=True, is_mobile=True)
    page.wait_for_selector("#view3d canvas", timeout=20000)
    page.click("#list button[data-id='rib']")
    assert page.get_attribute("#card", "data-open") == "rib"
    page.wait_for_function(f"(t => t >= 0 && t < 300)(({CARD_TOP})())")
    page.fill("#search", "picanha")
    page.click("#found button")
    assert page.get_attribute("#card", "data-open") == "sirloin"
    page.wait_for_function(f"(t => t >= 0 && t < 300)(({CARD_TOP})())")
    page.close()


def test_a_cut_found_in_the_search_lights_up_in_the_card_the_list_and_the_model(browser, site):
    """#577 review: search opened the section and lit nothing in the model."""
    page = _open3d(browser, site)
    page.wait_for_selector("#view3d canvas", timeout=20000)
    page.fill("#search", "tri-tip")
    page.click("#found button")
    assert page.get_attribute("#card", "data-open") == "sirloin"
    assert page.locator("#card li[data-cut-id='beef-tri-tip-roast'].picked").count() == 1
    assert page.locator("#list li[data-cut-id='beef-tri-tip-roast'].picked").count() == 1
    assert page.locator("#view3d button[aria-pressed='true']").evaluate_all("bs => bs.map(b => b.dataset.id)") == ["tri-tip"]
    page.fill("#search", "turkey drumsticks")   # another animal: its model arrives after the pick
    page.click("#found button")
    page.wait_for_selector("#model3d[data-animal='turkey'] #view3d canvas", timeout=20000)
    page.wait_for_function("document.querySelector(\"#view3d button[aria-pressed='true']\")?.dataset.id === 'drumstick'")
    assert page.locator("#card li[data-cut-id='turkey-turkey-drumsticks'].picked").count() == 1
    page.close()


def test_a_cut_without_a_safe_temperature_still_names_the_check_and_never_a_number(browser, site):
    page, _ = _open(browser, site)
    page.click("#chart .reg[data-id='rib']")
    text = page.inner_text("#card [data-profile]")
    assert "Before carving, check the thickest part with a thermometer you trust." in text and "must read" not in text and "Safe" not in text
    page.close()


def test_plan_this_cut_opens_that_cuts_profile_on_the_setup_page(browser, site):
    """#577 review: the link carried ?profile= but the setup page did not read it, so every cut opened the default profile."""
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.goto(site + "/setup.html?fixture=1&profile=pork-loin")
    page.wait_for_function("document.querySelector('#profile') && !document.querySelector('#profile').disabled")
    assert page.input_value("#profile") == "pork-loin"
    page.goto(site + "/setup.html?fixture=1&profile=no-such-profile")   # an unknown one falls back to the default
    page.wait_for_function("document.querySelector('#profile') && !document.querySelector('#profile').disabled")
    assert page.input_value("#profile") != "no-such-profile"
    page.close()


def test_the_drawing_is_named_for_its_animal_and_the_page_asks_for_planner_times_only_for_the_open_card(browser, site):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.goto(site + URL)
    page.wait_for_selector("body[data-ready='1']")
    assert page.get_attribute("#chart", "aria-label") == "Beef sections"
    page.click("#animals button[data-animal='lamb']")
    assert page.get_attribute("#chart", "aria-label") == "Lamb sections" and page.evaluate("document.querySelector('#chart title').textContent") == "Lamb sections"
    page.close()
    # live mode asks the planner: nothing on load, then only the profiles of the card that is opened
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    asked = []
    page.route("**/api/plan_preview**", lambda r: (asked.append(r.request.url), r.fulfill(status=200, content_type="application/json", body='{"prior_minutes":{"p50":200}}'))[1])
    with open(ROOT / "web/fixtures/profiles.json") as f:
        profiles = f.read()
    page.route("**/api/profiles", lambda r: r.fulfill(status=200, content_type="application/json", body=profiles))
    page.goto(site + "/cuts.html?3d=0")
    page.wait_for_selector("body[data-ready='1']")
    page.wait_for_timeout(500)
    assert asked == []
    page.click("#chart .reg[data-id='rib']")
    page.wait_for_function("document.querySelector('#card').textContent.includes('Estimated 3h 20m to the pull, for a')")
    rib = [p["id"] for p in json.loads(profiles)["profiles"] if p["cut"] == "prime_rib"]
    assert len(asked) == len(rib) and all(any(f"profile={i}" in u for u in asked) for i in rib)   # only that card's profiles, once each
    page.click("#chart .reg[data-id='rib']")   # closing and opening again asks for nothing more
    page.click("#chart .reg[data-id='rib']")
    page.wait_for_timeout(300)
    assert len(asked) == len(rib)
    page.close()


def test_the_planners_time_arriving_keeps_the_marked_cut_and_the_focus(browser, site):   # #577 third review
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.route("**/api/plan_preview**", lambda r: (time.sleep(0.4), r.fulfill(status=200, content_type="application/json", body='{"prior_minutes":{"p50":200}}'))[1])
    with open(ROOT / "web/fixtures/profiles.json") as f:
        profiles = f.read()
    page.route("**/api/profiles", lambda r: r.fulfill(status=200, content_type="application/json", body=profiles))
    page.goto(site + "/cuts.html?3d=0")
    page.wait_for_selector("body[data-ready='1']")
    page.fill("#search", "tri-tip")
    page.click("#found button")
    page.wait_for_selector("#card [data-profile] a")
    page.focus("#card [data-profile] a")
    page.wait_for_function("document.querySelector('#card').textContent.includes('Estimated 3h 20m to the pull')")
    assert page.locator("#card li[data-cut-id='beef-tri-tip-roast'].picked").count() == 1
    assert page.evaluate("document.activeElement.textContent") == "Plan this cut"
    page.close()


def test_escape_in_the_3d_view_gives_focus_to_a_name_in_the_model_not_the_top_of_the_page(browser, site):
    page = _open3d(browser, site)
    page.wait_for_selector("#view3d canvas", timeout=20000)
    page.locator("#view3d button:visible", has_text="Sirloin").first.click(delay=100)
    page.keyboard.press("Escape")
    assert page.get_attribute("#card", "data-open") == ""
    page.wait_for_function("document.activeElement && document.activeElement.closest('#view3d') && document.activeElement.tagName === 'BUTTON'")
    page.close()


def test_the_list_still_has_every_cut_and_the_drawing_comes_back_on_request(browser, site):
    page = _open3d(browser, site)
    page.wait_for_selector("#view3d canvas", timeout=20000)
    assert page.locator("#list li").count() > 25
    page.click("#to2d")
    assert page.is_visible("#chart") and page.is_hidden("#model3d") and page.locator("#view3d canvas").count() == 0
    page.click("#to3d")
    page.wait_for_selector("#view3d canvas", timeout=20000)
    page.close()


def test_an_animal_with_no_model_keeps_the_drawing_and_a_modelled_one_gets_the_viewer(browser, site):
    page = _open3d(browser, site)
    page.wait_for_selector("#view3d canvas", timeout=20000)
    page.click("#animals button[data-animal='veal']")
    assert page.is_visible("#chart") and page.is_hidden("#model3d") and page.locator("#view3d canvas").count() == 0
    page.click("#animals button[data-animal='pork']")
    page.wait_for_selector("#view3d canvas", timeout=20000)
    assert page.get_attribute("#model3d", "data-animal") == "pork"
    page.close()


def test_reduced_motion_gets_the_still_model_not_the_drawing(browser, site):
    """#577 review: reduced motion hid the model with no way back to it, but the viewer has a still version of its own."""
    page = _open3d(browser, site, reduced_motion="reduce")
    page.wait_for_selector("#view3d canvas", timeout=20000)
    assert page.is_visible("#model3d") and page.is_hidden("#chart")
    page.locator("#view3d button:visible", has_text="Sirloin").first.click(delay=100)   # and it still works
    assert page.get_attribute("#card", "data-open") == "sirloin"
    page.close()


def test_the_apps_own_reduced_motion_setting_gets_the_still_model_too(browser, site):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.add_init_script("try { localStorage.setItem('rc-motion', 'reduce'); } catch (e) {}")
    page.goto(site + URL3D)
    page.wait_for_selector("body[data-ready='1']")
    page.wait_for_selector("#view3d canvas", timeout=20000)
    assert page.evaluate("document.documentElement.getAttribute('data-motion')") == "reduce"
    assert page.is_visible("#model3d") and page.is_hidden("#chart")
    page.close()


def test_with_no_webgl_the_drawing_stays_and_the_page_does_not_offer_the_model(browser, site):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.add_init_script("""const g = HTMLCanvasElement.prototype.getContext;
      HTMLCanvasElement.prototype.getContext = function (t, ...a) { return /webgl/.test(t) ? null : g.call(this, t, ...a); };""")
    page.goto(site + URL3D)
    page.wait_for_selector("body[data-ready='1']")
    assert page.is_visible("#chart") and page.is_hidden("#model3d") and page.is_hidden("#to3d")
    page.click("#animals button[data-animal='pork']")   # nor on another animal
    assert page.is_visible("#chart") and page.is_hidden("#to3d")
    page.click("#groups button[data-group='poultry']")
    assert page.is_visible("#chart") and page.is_hidden("#to3d")
    page.close()


def test_a_lost_3d_context_returns_to_the_drawing_and_the_button_tries_again(browser, site):
    page = _open3d(browser, site)
    page.wait_for_selector("#view3d canvas", timeout=20000)
    page.locator("#view3d button:visible", has_text="Sirloin").first.click(delay=100)
    page.evaluate("document.querySelector('#view3d canvas').dispatchEvent(new Event('webglcontextlost', { cancelable: true }))")
    assert page.is_visible("#chart") and page.is_hidden("#model3d") and page.locator("#view3d canvas").count() == 0
    assert page.is_visible("#to3d")
    page.click("#to3d")
    page.wait_for_selector("#view3d canvas", timeout=20000)
    assert page.is_visible("#model3d") and page.is_hidden("#chart")
    page.close()


def test_the_3d_lookup_points_at_real_cuts_and_real_3d_ids(browser, site):
    page = _open3d(browser, site)
    bad = page.evaluate("""async () => {
      const { MODEL_3D } = await import('/js/cuts-data.js'), { ANIMALS_3D } = await import('/roast3d/animals/index.js');
      const { ANIMALS } = await import('/js/cuts-data.js'), slug = t => t.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
      const bad = [];
      for (const [k, map] of Object.entries(MODEL_3D)) {
        const ids = new Set(ANIMALS_3D[k].cuts.map(c => c.id)), names = new Set(ANIMALS[k].regions.flatMap(r => r.cuts.map(c => slug(c.name))));
        for (const [a, b] of Object.entries(map)) { if (!ids.has(a)) bad.push(k + ':3d:' + a); if (!names.has(b)) bad.push(k + ':page:' + b); }
        if (!ANIMALS[k]) bad.push(k);
      }
      // one list (#577): every piece of every model is a cut of the page, in the section the model puts it in
      for (const k of Object.keys(MODEL_3D)) for (const c of ANIMALS_3D[k].cuts) {   // the five the page names; the novelty models (#636) are not on it
        const page = (MODEL_3D[k] || {})[c.id], sec = ANIMALS[k].regions.find(r => r.id === c.in);
        if (!page || !sec || !sec.cuts.some(x => slug(x.name) === page)) bad.push(k + ':unlisted:' + c.id);
      }
      return bad;
    }""")
    assert bad == []
    page.close()
