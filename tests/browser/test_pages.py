"""Browser smoke test for the dashboard pages (#68).

Opens each page in fixture mode (``?fixture=1``, no server needed) in a real browser and checks that it
loads without script errors and shows real content rather than placeholders. It cannot hear sound or
see a wake lock, so those stay manual; it exists to catch a page that no longer loads or renders.

Skipped where Playwright is not installed. To run it::

    python -m pip install -r requirements-browser.txt
    python -m playwright install chromium
    python -m pytest tests/browser

Set ``PW_CHANNEL=chrome`` to use an installed Google Chrome instead of Playwright's Chromium, and
``BROWSER_SHOTS=<dir>`` to save a screenshot of each page there (CI uploads them).
"""
from __future__ import annotations

import http.server
import json
import os
import re
import threading
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from functools import partial
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import TimeoutError as PWTimeout  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


class _Handler(http.server.SimpleHTTPRequestHandler):
    """Serves web/ and, like the real server, assets/ under /assets/."""

    def translate_path(self, path: str) -> str:
        p = super().translate_path(path)
        rel = Path(p).relative_to(Path(self.directory).resolve())
        if rel.parts[:1] == ("assets",):
            return str(ROOT / rel)
        return p

    def log_message(self, *args) -> None:  # keep test output quiet
        pass


class _Server(http.server.ThreadingHTTPServer):
    request_queue_size = 128   # the default 5 is too short: Windows then refuses some of the page's files (#237)


@pytest.fixture(scope="module")
def site():
    handler = partial(_Handler, directory=str(ROOT / "web"))
    srv = _Server(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        channel = os.environ.get("PW_CHANNEL") or None
        b = pw.chromium.launch(channel=channel, headless=True)
        yield b
        b.close()


# (page, width, height): the TV and a laptop for the dashboard, a phone for the phone page
CASES = [
    ("index.html", 1920, 1080),
    ("index.html", 1512, 860),
    ("phone.html", 390, 844),
    ("setup.html", 1280, 900),
    ("debrief.html", 1440, 900),
    ("debrief.html", 390, 844),
    ("done.html", 1280, 900),
    ("done.html", 390, 844),
    ("sounds.html", 1280, 900),
    ("probes.html", 1280, 900),
    ("probes.html", 390, 844),
    ("cookers.html", 1280, 900),
    ("cookers.html", 390, 844),
    ("faq.html", 1280, 900),
    ("faq.html", 390, 844),
    ("settings.html", 1280, 900),
    ("settings.html", 390, 844),
    ("styleguide.html", 1280, 900),
    ("styleguide.html", 390, 844),
]


# What each page does on its first draw, once the fixture has loaded: a placeholder gives way to the real value, or the
# page fills an empty box. Each is a signal the page already sets, so the tests wait for it instead of a fixed pause.
_FIRST_DRAW = {
    "index.html": "document.querySelector('#count').textContent !== '-:--:--'",
    "phone.html": "document.querySelector('#count').textContent !== '-:--:--'",
    "setup.html": "!document.querySelector('#profile').disabled",
    "cooks.html": "document.querySelector('#hdr').textContent.startsWith('Home ·')",
    "debrief.html": "!document.querySelector('#list').hidden",
    "done.html": "(a => !!a && !a.textContent.includes('Loading'))(document.querySelector('#doneAcc'))",
    "record.html": "!document.querySelector('#rankSec').hidden",
    "notifications.html": "!document.querySelector('#infoWrap').hidden",
    "probes.html": "document.querySelector('#ours').childElementCount > 0",
    "cookers.html": "document.querySelector('#wait').hidden",
    "settings.html": "document.querySelector('#settings').childElementCount > 0",
    "styleguide.html": "document.querySelector('#cutList').childElementCount > 0",
    "sounds.html": "document.querySelector('#sets').childElementCount > 0",
    "faq.html": "document.readyState === 'complete'",   # static text: the page script has run once it has loaded
}


def _ready(page, settle=True):
    """Wait for the page that is open to make its first draw. `settle` then waits for the network to go quiet, so a
    script error or a failed file that follows the first draw still lands in the page's error list."""
    name = page.url.split("?")[0].split("#")[0].rsplit("/", 1)[-1] or "index.html"
    page.wait_for_function(_FIRST_DRAW[name], timeout=15000)
    if settle:
        page.wait_for_load_state("networkidle")


def _url(site, name):
    """`settings.html#sound` is the page with its section: the fixture parameter goes before the #."""
    base, _, section = name.partition("#")
    return f"{site}/{base}?fixture=1" + ("#" + section if section else "")


def _section(page, name):
    """Open a section of the Settings page from its list, the way a person does (the list is the page on a phone)."""
    page.wait_for_selector(".set-nav", state="attached")   # settings.js adds the list and opens the section in one step (#554)
    if not page.locator(".set-nav").is_visible():   # a phone is inside a section: back to its list first
        page.locator(".set-panel:not([hidden]) .set-back").click()
    page.locator(f".set-nav a[href='#{name}']").click()
    page.wait_for_selector(f"#sec-{name}", state="visible")


def _open(browser, site, page_name, w, h):
    page = browser.new_page(viewport={"width": w, "height": h})
    problems: list[str] = []
    page.on("pageerror", lambda e: problems.append(f"script error: {e}"))
    page.on("console", lambda m: problems.append(f"console error: {m.text}") if m.type == "error" else None)
    page.on("response", lambda r: problems.append(f"{r.status} {r.url}") if r.status >= 400 else None)
    page.goto(_url(site, page_name))
    try:
        _ready(page)
    except PWTimeout:
        raise AssertionError(f"{page_name} did not draw and settle in time\n" + "\n".join(problems)) from None
    return page, problems


@pytest.mark.parametrize("page_name,w,h", CASES)
def test_page_loads_without_errors(browser, site, page_name, w, h):
    page, problems = _open(browser, site, page_name, w, h)
    page.wait_for_timeout(1200)   # the page's own 1 s timers first run after the first draw, and an error in one must still count
    if page_name == "index.html":   # the 3D view loads after the first draw, and can still fail then
        try:
            page.wait_for_function("(t => !t.hidden && !t.textContent.includes('LOADING'))(document.querySelector('#tag3d'))", timeout=8000)
        except PWTimeout:
            pass   # a slow machine: what arrived so far is checked
    shots = os.environ.get("BROWSER_SHOTS")
    if shots:
        Path(shots).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(Path(shots) / f"{Path(page_name).stem}-{w}x{h}.png"))
    page.close()
    assert not problems, "\n".join(problems)


def test_style_guide_draws_every_icon_and_cut(browser, site):
    page, _ = _open(browser, site, "styleguide.html", 1280, 900)
    got = page.evaluate("""async () => {
      const m = await import('./js/icons.js');
      const drawn = id => [...document.querySelectorAll(`#${id} svg`)].filter(s => { const b = s.getBBox(); return b.width + b.height > 0; }).length;
      return { icons: [drawn('iconList'), Object.keys(m.ICONS).length], cuts: [drawn('cutList'), Object.keys(m.CUTS).length], unknown: m.icon('nope') + m.cut('nope') };
    }""")
    page.close()
    assert got["icons"][0] == got["icons"][1] > 0
    assert got["cuts"][0] == got["cuts"][1] > 0
    assert got["unknown"] == ""


def test_style_guide_shows_each_color_once(browser, site):
    """Every theme sets the same token names, so a name was drawn once per theme that sets it (#476)."""
    css = (ROOT / "web/css/tokens.css").read_text(encoding="utf-8")
    first_seen = list(dict.fromkeys(re.findall(r"--rc-([\w-]+)\s*:", css)))
    page, _ = _open(browser, site, "styleguide.html", 1280, 900)
    labels = lambda id_: page.locator(f"#{id_} b").all_inner_texts()   # noqa: E731
    semantic = labels("semantic")
    for shown, kinds in ((semantic, r"bg|line|grid|text|accent|status|series"), (labels("prims"), "color-")):
        assert shown == [n for n in first_seen if re.match(kinds, n)] != [], "each name once, in the order of tokens.css"
    # the swatches still follow the theme
    card = page.locator("#semantic div", has=page.get_by_text("bg-card", exact=True)).locator("span")
    drawn = set()
    for theme in ("day", "contrast", "mission", "ember", "night"):
        page.select_option("#theme", theme)
        page.wait_for_timeout(100)   # the page redraws them in a timer
        now = page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--rc-bg-card').trim()")
        assert card.inner_text() == now, theme
        assert labels("semantic") == semantic, theme
        drawn.add(now)
    assert len(drawn) == 5, "the theme did not change"
    page.close()


def test_dashboard_shows_the_cook(browser, site):
    page, _ = _open(browser, site, "index.html", 1512, 860)
    text = lambda sel: page.inner_text(sel).strip()   # noqa: E731
    assert text("#mission") not in ("", "--")
    assert text("#count") not in ("", "-:--:--"), "countdown never left its placeholder"
    assert text("#pullat") not in ("", "--")
    assert text("#phaseChip") not in ("", "--")
    page.close()


def test_phone_shows_the_cook(browser, site):
    page, _ = _open(browser, site, "phone.html", 390, 844)
    assert page.inner_text("#chip").strip() not in ("", "--")
    # nothing may push the page wider than the phone
    assert page.evaluate("document.documentElement.scrollWidth") <= 390 + 1
    page.close()


@pytest.mark.parametrize("w,h", [(1440, 900), (390, 844)])
def test_past_cooks_opens_a_debrief(browser, site, w, h):
    page, problems = _open(browser, site, "debrief.html", w, h)
    assert page.locator("#cooks li").count() >= 2
    page.locator("#cooks a").first.click()
    page.wait_for_selector("#debrief:not([hidden])")
    page.wait_for_timeout(300)   # the chart draws once its size is known
    assert "fixture=1" in page.url and "cook=" in page.url
    assert page.inner_text("#acc").strip() not in ("", "--")
    assert page.locator("#chart svg path").count() >= 2, "no forecast line and window"
    assert page.locator("#points tbody tr").count() == 5
    assert page.evaluate("document.documentElement.scrollWidth") <= w + 1
    shots = os.environ.get("BROWSER_SHOTS")
    if shots:
        page.screenshot(path=str(Path(shots) / f"debrief-cook-{w}x{h}.png"), full_page=True)
    page.close()
    assert not problems, "\n".join(problems)


def test_unfinished_cooks_open_too(browser, site):
    page, problems = _open(browser, site, "debrief.html", 1440, 900)
    unfinished = [c["id"] for c in json.loads((ROOT / "web" / "fixtures" / "debrief.json").read_text(encoding="utf-8"))["cooks"] if not c["finished"]]
    links = page.eval_on_selector_all("#cooks a", "as => as.map(a => a.href)")
    links = [u for u in links if any(i in u for i in unfinished)]
    assert len(links) == len(unfinished) == 2
    for url in links:
        page.goto(url)
        page.wait_for_selector("#debrief:not([hidden])")
        assert page.inner_text("#acc").strip() == "--" and page.inner_text("#accP").strip()
    page.close()
    assert not problems, "\n".join(problems)


# ---------------------------------------------------------------- read-only plan (#61)
# (page, width, height, summary button): beside the countdown on the dashboard, a sheet on narrow screens
PLAN_CASES = [
    ("index.html", 1920, 1080, "#planLine"),
    ("index.html", 1280, 720, "#planLine"),
    ("index.html", 800, 1100, "#planLine"),
    ("phone.html", 390, 844, "#plan"),
    ("phone.html", 360, 640, "#plan"),
]
PULL_NOW = "PULL NOW: the core is at 118 F"
NOT_SAFE = "NOT SAFE to serve yet: the coolest probe reads 150 F"


def _note(text, level="warn", unsafe=False, code="test") -> dict:
    """A note as the server sends it (docs/VIEW_STATE.md)."""
    return {"code": code, "level": level, "unsafe": unsafe, "text": text}


NOTE = {PULL_NOW: _note(PULL_NOW, "alarm", code="pull-now"), NOT_SAFE: _note(NOT_SAFE, unsafe=True, code="not-safe-yet")}


def _state(**changes) -> dict:
    """The fixture state with top-level fields replaced; dict values are merged into the fixture's."""
    st = json.loads((ROOT / "web/fixtures/state.json").read_text(encoding="utf-8"))
    for k, v in changes.items():
        st[k] = {**st[k], **v} if isinstance(v, dict) and isinstance(st[k], dict) else v
    return st


def _chicken() -> dict:
    return _state(roast={"cut": "chicken", "weight_lb": 4.5, "length_in": 8.0, "girth_in": 17.0, "ribs": None, "bone_in": False},
                  plan={"profile": "roast-chicken", "pull_temp_f": 160.0, "low_oven_f": 425.0, "rest_min": 15.0, "sear_min": 0.0,
                        "sear_preheat_min": 0.0, "sear_oven_f": 425.0, "cold_start": False},
                  profile={"id": "roast-chicken", "name": "Roast chicken", "cut": "chicken", "cut_name": "whole chicken",
                           "safe_temp_f": 165.0, "safe_spot": "the thickest breast and thigh",
                           "safe_two_spots": True, "visual": "chicken"},
                  oven_setpoint_f=425.0)


def _open_state(browser, site, page_name, w, h, state, button):
    page = browser.new_page(viewport={"width": w, "height": h}, timezone_id="America/Los_Angeles")
    page.route("**/fixtures/state.json", lambda r: r.fulfill(json=state))
    page.goto(f"{site}/{page_name}?fixture=1")
    page.wait_for_function("document.querySelector('#count').textContent !== '-:--:--'")
    page.wait_for_selector(button)
    return page


def _change(page, js: str) -> None:
    """Change the state in the page (`st`) and tell the subscribers, as a pushed state update does. Returns once the page
    has drawn it: the pages draw in the next animation frame, which can take longer than a fixed pause while the 3D
    model loads (#311). A frame's callbacks run in the order they were asked for, so the one here runs after the page's."""
    page.evaluate("""async js => {
        const { store, localNotice } = await import('/js/state.js');
        new Function('st', js)(store.view.state);
        localNotice('info', 'changed');
        await new Promise(drawn => requestAnimationFrame(drawn));
    }""", js)
    page.wait_for_timeout(150)   # for what follows the drawing, such as a dialog that closes


def _rows(page) -> dict[str, str]:
    return dict(page.evaluate("[...document.querySelectorAll('.planrows dt')].map(d => [d.textContent, d.nextSibling.textContent])"))


_SIGHT_JS = """s => [...document.querySelectorAll(s)].some(e => {
    const r = e.getBoundingClientRect(), hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
    return r.width > 0 && !!hit && (e.contains(hit) || hit.contains(e) && hit.closest('section, dialog') === e.closest('section, dialog'));
})"""


def _in_sight(page, selector: str, wait_ms: int = 10000) -> bool:
    """The middle of the element is on screen and nothing else is drawn over it. It may take a moment to settle on a
    busy machine, so this waits up to `wait_ms` for it; an alarm that stays covered still fails (#150)."""
    try:
        page.wait_for_function(f"({_SIGHT_JS})({selector!r})", timeout=wait_ms)
        return True
    except PWTimeout:
        return False


def _why_hidden(page, selector: str) -> str:
    """What to print when `_in_sight` fails: the box of each match and the element drawn on top of its middle."""
    return str(page.evaluate("""s => [...document.querySelectorAll(s)].map(e => {
        const r = e.getBoundingClientRect(), hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
        return {text: e.textContent.slice(0, 40), box: [r.x, r.y, r.width, r.height].map(Math.round),
                on_top: hit ? hit.tagName + '.' + hit.className + ' ' + (hit.textContent || '').slice(0, 30) : null};
    })""", selector))


@pytest.mark.parametrize("buffer,said", [(20, "20 min ahead of the latest pull"), (0, "the latest pull for dinner on time")])
def test_debrief_planned_pull_with_and_without_a_buffer(browser, site, buffer, said):   # #243
    page, problems = _open(browser, site, "debrief.html", 1440, 900)

    def planned(fixture):
        for d in fixture["debriefs"].values():
            d["plan"]["buffer_min"] = buffer
            d["pull"].update(t=d["start"], target=d["start"], why=None)
        return fixture
    page.route("**/fixtures/debrief.json", lambda r: r.fulfill(json=planned(r.fetch().json())))
    page.reload()
    page.locator("#list a").first.click()
    page.wait_for_selector("#debrief:not([hidden])")
    text = page.inner_text("#times")
    assert "Planned for" in text and said in text and "0 min ahead" not in text.replace("20 min ahead", "")
    page.close()
    assert not problems, "\n".join(problems)


def test_debrief_shows_who_was_on_the_cook_as_text(browser, site):   # #221
    page, problems = _open(browser, site, "debrief.html", 1440, 900)

    def crewed(fixture):
        for d in fixture["debriefs"].values():
            d["roast"]["crew"] = [{"name": "Mike"}, {"name": "<img src=x onerror=alert(1)>"}]
        return fixture
    page.route("**/fixtures/debrief.json", lambda r: r.fulfill(json=crewed(r.fetch().json())))
    page.reload()
    page.locator("#list a").first.click()
    page.wait_for_selector("#debrief:not([hidden])")
    assert page.inner_text("#crewText") == "Mike, <img src=x onerror=alert(1)>"
    assert page.locator("#crewText img").count() == 0 and page.locator("#crewRows img").count() == 0
    assert page.locator("#crewRows input").evaluate_all("els => els.map(e => e.value)") == ["Mike", "<img src=x onerror=alert(1)>"]
    assert page.locator("#crewRows select").count() == 0   # names only
    page.close()
    assert not problems, "\n".join(problems)


def test_debrief_shows_no_crew_form_for_a_cook_that_was_not_served(browser, site):   # #221
    page, problems = _open(browser, site, "debrief.html", 1440, 900)

    def unserved(fixture):
        for d in fixture["debriefs"].values():
            d["finished"] = False
        return fixture
    page.route("**/fixtures/debrief.json", lambda r: r.fulfill(json=unserved(r.fetch().json())))
    page.reload()
    page.locator("#list a").first.click()
    page.wait_for_selector("#debrief:not([hidden])")
    assert page.locator("#crewForm").is_hidden() and page.locator("#crewText").is_visible()
    page.close()
    assert not problems, "\n".join(problems)


def test_debrief_says_why_a_moved_probe_does_not_count(browser, site):
    page, problems = _open(browser, site, "debrief.html", 1440, 900)
    page.route("**/fixtures/debrief.json", lambda r: r.fulfill(json=_moved_probe(r.fetch().json())))
    page.reload()
    page.locator("#list a").first.click()
    page.wait_for_selector("#debrief:not([hidden])")
    text = page.inner_text("#temps")
    assert "tp08s-1 jumped 23 F" in text and "At every meat probe" not in text
    page.close()
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("skipped,said", [([], ""), ([161], ". The 161°F hand check before the pull was not counted."),
                                          ([161, 160], ". The 161°F and 160°F hand checks before the pull were not counted.")])
def test_debrief_names_a_hand_check_only_when_it_was_not_counted(browser, site, skipped, said):   # #224
    page, problems = _open(browser, site, "debrief.html", 1440, 900)

    def safe(fixture):
        for d in fixture["debriefs"].values():
            d["temps"].update(safe_temp_f=165, reached_safe=True, safe_skipped_f=skipped)
        return fixture
    page.route("**/fixtures/debrief.json", lambda r: r.fulfill(json=safe(r.fetch().json())))
    page.reload()
    page.locator("#list a").first.click()
    page.wait_for_selector("#debrief:not([hidden])")
    text = page.inner_text("#temps")
    assert "At every meat probe, at the pull or in the rest" + said in text and ("hand check" in text) == bool(skipped)
    page.close()
    assert not problems, "\n".join(problems)


def test_debrief_with_no_settled_oven_reading_shows_the_reason_not_a_number(browser, site):   # #136
    page, problems = _open(browser, site, "debrief.html", 1440, 900)
    why = "Every settled oven reading was just after a door opening."

    def doors(fixture):
        for d in fixture["debriefs"].values():
            d["oven"]["offset_f"] = None
            for p in d["oven"]["periods"]:
                p.update(read_f=None, why=why)
        return fixture
    page.route("**/fixtures/debrief.json", lambda r: r.fulfill(json=doors(r.fetch().json())))
    page.reload()
    page.locator("#list a").first.click()
    page.wait_for_selector("#debrief:not([hidden])")
    text = page.inner_text("#oven")
    assert why in text and "--" in text and "Against the dial" not in text and "read " not in text
    page.close()
    assert not problems, "\n".join(problems)


def _moved_probe(fixture):
    for d in fixture["debriefs"].values():
        d["temps"].update(safe_temp_f=145, reached_safe=None, safe_why="tp08s-1 jumped 23 F at 5:30 PM and may have moved.")
    return fixture


@pytest.mark.parametrize("page_name,w,h,button", PLAN_CASES)
def test_plan_opens_and_closes(browser, site, page_name, w, h, button):
    page = _open_state(browser, site, page_name, w, h, _state(can_control=False), button)
    if w <= 900:
        assert page.locator(button).bounding_box()["height"] >= 44
    # with a wide fallback font the dashboard header alone is wider than 1280px; the plan must not add to that
    width = page.evaluate("document.documentElement.scrollWidth")
    assert w > 900 or width <= w
    page.focus(button)
    page.keyboard.press("Enter")
    page.wait_for_function("[...document.querySelectorAll('.planrows dt')].some(d => d.textContent === 'Doneness')")
    assert _rows(page) == {
        "Profile": "Prime rib, medium-rare", "Cut": "Prime rib, 4 ribs, bone-in", "Weight": "9.6 lb",
        "Size": "9.5 in long, 23 in around", "Start temperature": "38°F", "Oven start": "Cold oven",
        "Method": "Low roast, rest, then sear", "Oven temperature": "250°F", "Pull at": "118°F",
        "Doneness": "Medium-rare at carving", "Rest": "30 min, uncovered", "Sear": "550°F, for 10 min",
        "Sear preheat": "15 min, during the rest", "Dinner": "7:00 PM"}
    # read-only: closing is the only thing to press
    assert page.locator("dialog.plan").locator("button, input, select, a").count() == 1
    assert page.evaluate("document.documentElement.scrollWidth") <= max(w, width)
    box = page.locator("dialog.plan").bounding_box()
    assert box["x"] >= 0 and box["y"] >= 0 and box["x"] + box["width"] <= w + 1 and box["y"] + box["height"] <= h + 1
    assert page.evaluate("(e => e.scrollWidth <= e.clientWidth)(document.querySelector('.planrows'))")
    # the last row can be reached
    page.evaluate("document.querySelector('.planrows').scrollTop = 9999")
    assert _in_sight(page, ".planrows dd:last-of-type")
    # countdown and temperatures stay in view
    assert _in_sight(page, "#count" if w > 900 else ".plancd b")
    assert "85.7°" in page.inner_text(".plantemps") and _in_sight(page, ".plantemps")

    focused = lambda: page.evaluate("'#' + document.activeElement.id")   # noqa: E731
    for close in (lambda: page.keyboard.press("Escape"), lambda: page.click("dialog.plan button")):
        assert page.is_visible("dialog.plan") and page.get_attribute(button, "aria-expanded") == "true"
        close()
        assert not page.is_visible("dialog.plan") and page.get_attribute(button, "aria-expanded") == "false"
        assert focused() == button
        page.keyboard.press("Enter")
    page.close()


def test_plan_says_nothing_for_typed_readings_but_says_old(browser, site):
    page = _open_state(browser, site, "phone.html", 390, 844, _state(), "#plan")
    page.click("#plan")
    temps = lambda: page.inner_text(".plantemps")   # noqa: E731
    _change(page, "const p = st.probes[0]; p.source = 'manual'; p.stale = true; p.last_seen = st.now")
    first = page.locator(".plantemps span").first.inner_text()
    assert "typed" not in first and "weak" not in first, first
    # the readings count too: drop this probe's series so only last_seen is left
    _change(page, "const p = st.probes[0]; p.last_seen = new Date(Date.parse(st.now) - 7200e3).toISOString()")
    page.evaluate("async () => { const { store } = await import('/js/state.js'); store.view.series[store.view.state.probes[0].probe_id] = []; }")
    _change(page, "")
    assert "typed in · old" in page.locator(".plantemps span").first.inner_text(), temps()
    page.close()


@pytest.mark.parametrize("page_name,w,h,button", PLAN_CASES)
@pytest.mark.parametrize("note", [PULL_NOW, NOT_SAFE])
def test_plan_never_hides_an_alarm(browser, site, page_name, w, h, button, note):
    shown = (".alarmcard b" if note == PULL_NOW else "#notes .note span") if w > 900 else ".planalarms div"
    # it starts while the plan is open
    page = _open_state(browser, site, page_name, w, h, _state(), button)
    page.click(button)
    page.evaluate("document.querySelector('.planrows').scrollTop = 9999")
    _change(page, f"st.prediction.notes = [{json.dumps(NOTE[note])}]")
    assert page.is_visible("dialog.plan")
    assert note in page.locator(shown).all_inner_texts() and _in_sight(page, shown), _why_hidden(page, shown)
    page.close()
    # it was already on when the plan was opened
    page = _open_state(browser, site, page_name, w, h, _state(prediction={"notes": [NOTE[note]]}), button)
    page.click(button)
    assert note in page.locator(shown).all_inner_texts() and _in_sight(page, shown), _why_hidden(page, shown)
    page.close()


def test_plan_for_a_chicken_has_no_sear(browser, site):
    page = _open_state(browser, site, "phone.html", 360, 640, _chicken(), "#plan")
    page.click("#plan")
    page.wait_for_function("[...document.querySelectorAll('.planrows dt')].some(d => d.textContent === 'Doneness')")
    rows = _rows(page)
    assert rows["Cut"] == "Whole chicken" and rows["Oven start"] == "Preheated" and rows["Method"] == "Roast, then rest"
    assert rows["Sear"] == "No sear" and "Sear preheat" not in rows
    assert rows["Safe temperature"] == "165°F before serving"
    assert rows["Doneness"] == "Must reach 165 in the rest. Check for 165 before carving"
    assert page.evaluate("document.documentElement.scrollWidth") <= 360
    page.close()


def test_open_plan_follows_changes(browser, site):
    page = _open_state(browser, site, "phone.html", 390, 844, _state(), "#plan")
    page.click("#plan")
    page.wait_for_function("[...document.querySelectorAll('.planrows dt')].some(d => d.textContent === 'Doneness')")
    _change(page, "st.oven_setpoint_f = 275; st.plan.pull_temp_f = 121; st.plan.dinner_time = null; st.roast.start_temp_f = null; "
                  "st.roast.girth_in = null; st.profile.name = '<i>x</i>'")
    rows = _rows(page)
    assert rows["Oven temperature"] == "250°F planned, set to 275°F now"
    assert rows["Pull at"] == "121°F" and "Doneness" not in rows   # the profile has no words for 121
    assert rows["Dinner"] == "Not set" and rows["Size"] == "9.5 in long, -- around" and "Start temperature" not in rows
    assert rows["Profile"] == "<i>x</i>"   # shown as text
    # during the rest the last set point is not the roast's any more
    _change(page, "st.phase = 'rest'")
    assert _rows(page)["Oven temperature"] == "250°F"
    # the cook ends: nothing to show
    _change(page, "st.cook_id = null")
    assert not page.is_visible("dialog.plan") and not page.is_visible("#plan")


@pytest.mark.parametrize("page_name,w,h,shown", [("index.html", 1512, 860, "#pullat"), ("phone.html", 390, 844, "#coreS")])
def test_a_change_is_read_after_a_slow_frame(browser, site, page_name, w, h, shown):
    """The helper `_change`: a page that takes 600 ms to draw a change is not read before it has (#311)."""
    page = _open_state(browser, site, page_name, w, h, _state(), shown)
    page.evaluate("""() => {
        const frame = window.requestAnimationFrame.bind(window);
        window.requestAnimationFrame = f => frame(() => setTimeout(() => f(performance.now()), 600));
    }""")
    _change(page, "st.phase = 'rest'; st.peak_temp_f = 167.2; "
                  "st.events.push({t: new Date(Date.now() - 6 * 60000).toISOString(), phase: 'rest', oven_setpoint_f: null, note: ''})")
    assert "expected peak 167" in page.inner_text(shown)
    page.close()


def test_main_page_shows_the_expected_peak_in_the_rest_and_after_done(browser, site):
    page = _open_state(browser, site, "index.html", 1512, 860, _state(), "#pullat")
    sub = lambda: page.inner_text("#pullat")
    assert "expected peak" not in sub()
    _change(page, "st.phase = 'rest'; st.peak_temp_f = 167.2; "
                  "st.events.push({t: new Date(Date.now() - 6 * 60000).toISOString(), phase: 'rest', oven_setpoint_f: null, note: ''})")
    assert "expected peak 167°F" in sub()
    _change(page, "st.phase = 'done'; st.events.push({t: new Date().toISOString(), phase: 'done', oven_setpoint_f: null, note: ''})")
    assert "Carve and enjoy" in sub() and "expected peak 167°F" in sub()   # marked done early: still resting
    _change(page, "st.events.splice(-1, 0, {t: new Date(Date.now() - 60000).toISOString(), phase: 'sear', oven_setpoint_f: null, note: ''});"
                  " st.schedule.find(s => s.phase === 'sear').estimated = false")   # the server's schedule says the sear was marked (#299)
    assert "expected peak" not in sub()                                       # seared: the rest peak no longer applies
    _change(page, "st.phase = 'rest'; st.peak_temp_f = null; st.events = st.events.filter(e => !['sear', 'done'].includes(e.phase))")
    assert "expected peak" not in sub()
    page.close()


@pytest.mark.parametrize("page_name,w,h", [("index.html", 1512, 860), ("phone.html", 390, 844)])
def test_an_expected_peak_says_when_it_leaves_out_the_sear(browser, site, page_name, w, h):   # #302
    page = _open_state(browser, site, page_name, w, h, _state(), "#count")
    phone = page_name == "phone.html"
    text = lambda: page.inner_text("body")
    mark = "st.events.push({t: new Date(new Date(st.now) - %d * 60000).toISOString(), phase: '%s', oven_setpoint_f: null, note: ''}); st.phase = '%s'; "
    _change(page, "st.peak_temp_f = 128.2; " + mark % (20, "rest", "rest"))
    peak = "expected peak 128.2°F" if phone else "expected peak 128°F"
    assert text().count(peak + " without the sear") == text().count(peak) == (2 if phone else 1)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    _change(page, mark % (5, "sear_preheat", "sear_preheat"))
    assert text().count(peak + " without the sear") == text().count(peak) > 0
    _change(page, mark % (0, "done", "done"))                      # served with no sear: nothing is left out
    assert peak in text() and "without the sear" not in text()
    if phone:
        assert "Expected peak if left to rest: 128.2°F." in text()
        _change(page, "st.schedule.find(s => s.phase === 'sear').estimated = false")   # served after the sear
        assert "Expected peak if left to rest: 128.2°F without the sear." in text()
    _change(page, "st.phase = 'rest'; st.plan.sear_min = 0; st.events = st.events.filter(e => e.phase !== 'done')")
    assert peak in text() and "without the sear" not in text()
    page.close()


@pytest.mark.parametrize("sear_min,logged", [(10.0, True), (10.0, False), (0.0, False)])
def test_a_debrief_forecast_peak_says_when_it_leaves_out_the_sear(browser, site, sear_min, logged):   # #302
    page, problems = _open(browser, site, "debrief.html", 390, 844)

    def planned(fixture):
        for d in fixture["debriefs"].values():
            d["plan"]["sear_min"] = sear_min
            d["temps"]["forecast_peak_f"] = 128.2
            d["phases"] = [p for p in d["phases"] if p["phase"] != "sear"]
            if logged:
                d["phases"].append({"phase": "sear", "start": d["start"], "end": None, "minutes": None})
        return fixture
    page.route("**/fixtures/debrief.json", lambda r: r.fulfill(json=planned(r.fetch().json())))
    page.reload()
    page.locator("#list a").first.click()
    page.wait_for_selector("#debrief:not([hidden])")
    text = page.inner_text("#temps")
    assert "Forecast peak" in text and ("Forecast peak without the sear" in text) is logged
    page.close()
    assert not problems, "\n".join(problems)


def test_an_expected_peak_never_hides_the_safe_temperature(browser, site):
    # pork 5 min into the rest: the peak is predicted past 145, the readings are not there yet
    pork = _state(profile={"safe_temp_f": 145.0, "safe_spot": "the thickest part"})
    unsafe = ("st.peak_temp_f = 152.2; st.prediction.safety = 'not_yet'; "
              f"st.prediction.notes = [{json.dumps(_note('NOT SAFE YET: peak so far 142 F, needs 145 F.', unsafe=True))}]; "
              "st.events.push({t: new Date(Date.now() - 5 * 60000).toISOString(), phase: 'rest', oven_setpoint_f: null, note: ''})")
    page = _open_state(browser, site, "phone.html", 390, 844, pork, "#coreS")
    _change(page, "st.phase = 'rest'; " + unsafe)
    assert page.inner_text("#coreS").startswith("must reach 145°F") and "152.2" in page.inner_text("#coreS")
    _change(page, "st.phase = 'done'; st.events.push({t: new Date().toISOString(), phase: 'done', oven_setpoint_f: null, note: ''})")
    assert "Check for 145°F before carving" in page.inner_text("body") and "Carve and serve" not in page.inner_text("body")
    _change(page, f"st.prediction.safety = 'reached'; st.prediction.notes = [{json.dumps(_note('Reached 145 F at the probe.', 'info'))}]")   # safe now: the peak may lead
    assert page.inner_text("#coreS") == "expected peak 152.2°F"
    page.close()
    page = _open_state(browser, site, "index.html", 1512, 860, pork, "#pullat")
    _change(page, "st.phase = 'rest'; " + unsafe)
    assert "expected peak 152°F" in page.inner_text("#pullat") and "must reach 145°F first" in page.inner_text("#pullat")
    _change(page, "st.phase = 'done'; st.events.push({t: new Date().toISOString(), phase: 'done', oven_setpoint_f: null, note: ''})")
    assert page.inner_text("#pullat").startswith("Check for 145°F before carving")
    page.close()


@pytest.mark.parametrize("page_name,w,h", [("index.html", 1512, 860), ("index.html", 1280, 800), ("phone.html", 390, 844)])
def test_the_cog_opens_the_settings_page_and_a_choice_is_saved(browser, site, page_name, w, h):
    page, problems = _open(browser, site, page_name, w, h)
    # the cog is on screen, and it is a link: no dialog, nothing over the cook
    assert page.locator(".cog").bounding_box()["x"] + page.locator(".cog").bounding_box()["width"] <= w
    assert page.locator(".set-wrap").count() == 0
    page.click(".cog")
    page.wait_for_url("**/settings.html*")
    assert page.text_content("h1") == "Settings" and page.locator("[role=dialog]").count() == 0
    _section(page, "alerts")
    # a choice is saved in this browser and survives a reload
    page.locator("input[aria-label='Info makes a sound']").check()
    _section(page, "sound")
    page.locator("input[aria-label='Volume']").fill("40")
    saved = page.evaluate("JSON.parse(localStorage.getItem('rc-settings'))")
    assert saved["levels"]["info"] is True and saved["volume"] == 40
    page.reload()
    _ready(page, settle=False)
    assert page.locator("input[aria-label='Info makes a sound']").is_checked()
    if w == 390:
        assert page.evaluate("document.documentElement.scrollWidth") <= w + 1
    page.close()
    assert not problems, "\n".join(problems)


def test_settings_ignore_a_hand_edited_value(browser, site):
    page = browser.new_page(viewport={"width": 1512, "height": 860})
    problems: list[str] = []
    page.on("pageerror", lambda e: problems.append(str(e)))
    page.add_init_script("localStorage.setItem('rc-settings', '{\"volume\":\"loud\",\"levels\":5,\"vibrate\":\"yes\"}')")
    page.goto(f"{site}/index.html?fixture=1")
    _ready(page, settle=False)
    page.click(".cog")
    page.wait_for_url("**/settings.html*")
    _section(page, "sound")
    assert page.locator("input[aria-label='Volume']").input_value() == "80"   # the default
    page.close()
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("page_name,w,h", [("index.html", 1512, 860), ("phone.html", 390, 844)])
def test_banners_stack_dismiss_and_stay_on_screen(browser, site, page_name, w, h):
    page, problems = _open(browser, site, page_name, w, h)
    page.evaluate("""async () => {
      const b = await import('/js/banners.js');
      b.showBanner({ id: 'a', level: 'info', text: 'Rest has started' });
      b.showBanner({ id: 'b', level: 'warn', text: 'About 15 min to the pull' });
      b.showBanner({ id: 'c', level: 'alarm', text: 'Pull roast now' });
    }""")
    # never more than two on screen, the alarm first, the rest counted
    assert page.locator(".banner").count() == 2
    assert "ALARM" in page.locator(".banner").first.inner_text()
    assert "+1 more" in page.inner_text(".banner-more")
    # each level carries a word, not only a color
    assert "WARNING" in page.locator(".banner").nth(1).inner_text()
    assert page.evaluate("document.documentElement.scrollWidth") <= w + 1
    page.locator(".banner button").first.click()   # acknowledge the alarm
    assert page.locator(".banner-alarm").count() == 0
    assert page.locator(".banner").count() == 2    # the others take its place
    page.close()
    assert not problems, "\n".join(problems)


def test_complete_banner_facts_come_only_from_the_cook(browser, site):
    # times show in the browser's zone, and CI runs in UTC, so pin the zone the test data is written in
    ctx = browser.new_context(viewport={"width": 1512, "height": 860}, timezone_id="America/Los_Angeles")
    page = ctx.new_page()
    page.goto(f"{site}/index.html?fixture=1")
    _ready(page, settle=False)
    facts = page.evaluate("""async () => {
      const { completeFacts } = await import('/js/banners.js');
      const t = (h, m) => `2026-12-24T${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:00-08:00`;
      const st = { plan: { dinner_time: t(19, 0), pull_temp_f: 118 }, events: [
        { t: t(13, 40), phase: 'low_roast', note: 'In the cold oven' }, { t: t(14, 55), phase: 'low_roast', note: 'door' },
        { t: t(16, 4), phase: 'rest', note: '' }, { t: t(18, 52), phase: 'done', note: '' }] };
      return [completeFacts(st), completeFacts({ plan: {}, events: [{ t: t(18, 52), phase: 'done', note: '' }] })];
    }""")
    full, sparse = facts
    assert full[0].startswith("In the oven at 1:40") and "Pulled at 4:04" in full[1] and "target 118" in full[1]
    assert "8 min before the 7:00" in full[2]
    assert len(sparse) == 1 and sparse[0].startswith("Served at 6:52")   # no pull or start event: nothing is invented
    ctx.close()


def test_header_keys_stay_on_screen_with_a_wider_font(browser, site):
    """CI has no Bahnschrift, so its header text is wider than on the developer machines."""
    page = browser.new_page(viewport={"width": 1512, "height": 860})
    page.goto(f"{site}/index.html?fixture=1")
    page.add_style_tag(content="*{font-family:'DejaVu Sans',Verdana,sans-serif !important}")
    _ready(page, settle=False)
    box = page.locator(".cog").bounding_box()
    assert box["x"] + box["width"] <= 1512
    assert page.evaluate("document.querySelector('header.top').scrollWidth <= document.querySelector('header.top').clientWidth")
    page.close()


def _with_settings(browser, site, raw, w=1512, h=860):
    page = browser.new_page(viewport={"width": w, "height": h})
    page.add_init_script(f"localStorage.setItem('rc-settings', {json.dumps(raw)})")
    page.goto(f"{site}/index.html?fixture=1")
    _ready(page, settle=False)
    return page


def test_a_setting_never_silences_the_alarm(browser, site):
    page = _with_settings(browser, site, '{"volume":0,"levels":{"alarm":false}}')
    # the alarm has a floor and no switch; the other levels still follow the volume
    assert page.evaluate("import('/js/prefs.js').then(m => [m.gain('alarm'), m.gain('warn'), m.prefs.levels.alarm])") == [0.09, 0, None]
    page.click(".cog")
    _section(page, "alerts")
    page.wait_for_selector("input[aria-label='Warning makes a sound']")
    assert page.locator("input[aria-label='Alarm makes a sound']").count() == 0
    page.close()


@pytest.mark.parametrize("raw,volume,warn", [
    ('{"volume":null}', 80, True), ('{"volume":0}', 0, True), ('{"volume":""}', 80, True), ('{"volume":false}', 80, True),
    ('{"levels":{"warn":null}}', 80, True), ('{"levels":{"warn":0}}', 80, True), ('{"levels":{"warn":"no"}}', 80, True),
    ('{"levels":{"warn":false}}', 80, False),
])
def test_prefs_keep_only_values_of_the_right_type(browser, site, raw, volume, warn):
    page = _with_settings(browser, site, raw)
    assert page.evaluate("import('/js/prefs.js').then(m => [m.prefs.volume, m.prefs.levels.warn])") == [volume, warn]
    page.close()


@pytest.mark.parametrize("w", [1280, 1512])
@pytest.mark.parametrize("wide_font", [False, True])
def test_header_keeps_warning_chips_whole(browser, site, w, wide_font):
    page, _ = _open(browser, site, "index.html", w, 800)
    if wide_font:   # CI has no Bahnschrift: the fallback font is wider
        page.add_style_tag(content="*{font-family:'DejaVu Sans',Verdana,sans-serif !important}")
        page.wait_for_timeout(300)
    # added and measured in one step: the page redraws the header at least every 10 s, which takes the added chips away
    got = page.evaluate("""() => {
      const ann = document.getElementById('ann');
      ann.insertAdjacentHTML('beforeend', '<span class="a">RADIO STOP</span><span class="w">PROBE STALE ×1</span><span class="w">DATA STALE</span>');
      const box = e => e.getBoundingClientRect(), a = box(ann), cog = box(document.querySelector('.cog'));
      const chips = [...ann.querySelectorAll('span.w, span.a')].map(e => { const r = box(e); return { text: e.innerText,
        visible: r.width > 0 && r.height > 0 && getComputedStyle(e).visibility === 'visible', whole: e.scrollWidth <= e.clientWidth,
        inside: r.left >= a.left - 1 && r.right <= a.right + 1 && r.top >= a.top - 1 && r.bottom <= a.bottom + 1 }; });
      return { chips, mission: box(document.getElementById('mission')).width, page: document.documentElement.scrollWidth, cog: cog.right }; }""")
    assert len(got["chips"]) == 4, got          # the fixture's own weak probe (PROBE WEAK ×1, #110) and the three above
    for chip in got["chips"]:
        assert chip["visible"] and chip["whole"] and chip["inside"], chip
    # the cook name keeps some width: with two cooks it is how you tell the dashboards apart
    assert got["mission"] >= 100
    # nothing is pushed off the screen: the keys and the page both still fit
    assert got["page"] <= w
    assert got["cog"] <= w
    page.close()


def _fake_fullscreen(page):
    """The sound key shows in the header only in full screen; the test browser cannot really enter it."""
    page.evaluate("""() => { Object.defineProperty(document, 'fullscreenElement', {configurable: true, get: () => document.documentElement});
      document.dispatchEvent(new Event('fullscreenchange')); }""")


def test_speaker_key_says_when_only_the_alarm_sounds(browser, site):
    for saved, why in (('{"volume":0}', "volume is 0"), ('{"levels":{"warn":false}}', "warnings are switched off")):
        page = _with_settings(browser, site, saved)
        _fake_fullscreen(page)
        page.click("header.top .snd")   # first tap: the page may now play sound
        page.wait_for_timeout(500)
        if page.evaluate("document.querySelector('header.top .snd').classList.contains('snd-ask')"):
            page.close()
            pytest.skip("this browser would not start audio")
        label = page.get_attribute("header.top .snd", "aria-label")
        assert "only the alarm sounds" in label and why in label, label
        assert page.get_attribute("header.top .snd", "title") == label
        # amber like the "tap to enable" key, not the green of a key that plays everything
        amber = page.evaluate("""() => { const t = document.createElement('i'); t.style.color = 'var(--warn)'; document.body.append(t);
          const c = getComputedStyle(t).color; t.remove(); return [c, getComputedStyle(document.querySelector('header.top .snd')).color]; }""")
        assert amber[0] == amber[1], amber
        page.close()


def test_sound_switch_agrees_with_the_key_before_the_first_tap(browser, site):
    """The key asks for a tap; Settings shows the saved choice (on) and says sound still needs a tap."""
    page = _locked(browser, site, "index.html", 1512, 860, "header.top .snd.snd-ask")
    _fake_fullscreen(page)
    page.wait_for_selector(".cog", state="attached")   # the menu can arrive after the speaker key
    assert "not enabled" in page.get_attribute("header.top .snd", "aria-label")
    page.evaluate("document.querySelector('.cog').click()")   # opened without a tap: a real one would unlock the audio
    page.wait_for_selector("#settings .set-nav")
    page.evaluate("location.hash = '#sound'")                 # and the section is chosen by its address, not by a click
    page.wait_for_selector("input[aria-label='Sound on']")
    assert page.locator("input[aria-label='Sound on']").is_checked()
    assert page.locator(".set-tap").is_visible()
    page.close()


def test_alarm_note_says_the_sound_switch_applies(browser, site):
    page = _with_settings(browser, site, "{}")
    page.click(".cog")
    _section(page, "alerts")
    note = page.locator(".set-note:visible", has_text="alarm").inner_text()   # the note is also in Sound, which is hidden here
    assert note == "An alarm always shows its banner. It sounds unless Sound is off."
    page.close()


@pytest.mark.scenario(173)
def test_turning_sound_off_keeps_the_alarm_banner_until_silence(browser, site):
    # #131: the speaker key mutes sound only; SILENCE (or the alarm's 3 minutes) takes the banner away
    page, problems = _open(browser, site, "index.html", 1512, 860)
    page.evaluate("""Promise.all([import('/js/banners.js'), import('/js/alerts.js')]).then(([b, a]) => {
      b.showBanner({ id: 'alarm', level: 'alarm', text: 'Pull roast now', actions: [{ label: 'SILENCE', run: a.silence }] });
      window.__alerts = a;
    })""")
    page.wait_for_selector(".banner-alarm")
    page.evaluate("window.__alerts.soundApi.set(false)")   # what a press on the key does when sound is on
    page.wait_for_timeout(200)
    assert page.locator(".banner-alarm").count() == 1
    _fake_fullscreen(page)
    assert page.locator(".snd").get_attribute("aria-pressed") == "false"
    page.locator(".banner-alarm button", has_text="SILENCE").click()
    assert page.locator(".banner-alarm").count() == 0
    assert not problems, problems
    page.close()


@pytest.mark.parametrize("page_name,w,h", [("index.html", 1280, 720), ("phone.html", 390, 844)])
def test_two_cooks_due_together_both_keep_their_alarm(browser, site, page_name, w, h):
    # two roasts in one oven come out of the sear together (#51): the second alarm must not replace the first
    page, problems = _open(browser, site, page_name, w, h)
    page.evaluate("""async () => {
      const s = await import('/js/state.js'), mine = s.store.view.state.cook_id;
      for (const [id, other, text] of [[mine, false, '2.4 lb roast: Sear time is up'], ['cook-b', true, '2.1 lb roast: Sear time is up']]) {
        s.store.view.notices.push({ id, level: 'alarm', text, t: new Date().toISOString(), cook_id: id, cook_name: 'Tri-tip', rx: Date.now(), other });
        s.localNotice('info', 'poke');
      }
    }""")
    page.wait_for_selector(".banner-alarm")
    alarms = page.locator(".banner-alarm .banner-text")
    assert sorted(alarms.all_inner_texts()) == ["2.4 lb roast: Sear time is up", "Tri-tip: 2.1 lb roast: Sear time is up"]
    page.locator(".banner-alarm", has_text="2.1 lb").locator("button").click()
    assert alarms.all_inner_texts() == ["2.4 lb roast: Sear time is up"]   # silencing one leaves the other
    page.evaluate("import('/js/alerts.js').then(a => a.silence())")
    assert alarms.count() == 0
    assert page.evaluate("document.documentElement.scrollWidth") <= w
    assert not problems, problems
    page.close()


PUSH_PULL_ALARM = """async ([id, alarm, text]) => {
  const s = await import('/js/state.js'), v = s.store.view, cook = v.state.cook_id;
  v.notices = v.notices.filter(n => !(n.pull_alarm && n.cook_id === cook));   // as state.js does for a repeat
  v.notices.push({ id, level: 'alarm', text, pull_alarm: alarm, t: new Date().toISOString(), cook_id: cook, cook_name: 'Rib', rx: Date.now() });
  s.localNotice('info', 'poke');
}"""


@pytest.mark.scenario(173)
def test_a_repeated_pull_alarm_comes_back_until_it_is_silenced(browser, site):   # #196
    page, problems = _open(browser, site, "phone.html", 390, 844)
    alarm = page.locator(".banner-alarm")
    page.evaluate(PUSH_PULL_ALARM, ["n1", "pull-now-1", "Now 161 F"])
    page.wait_for_selector(".banner-alarm")
    page.evaluate(PUSH_PULL_ALARM, ["n2", "pull-now-1", "Now 167 F"])   # missed: again, with the newer reading
    assert alarm.locator(".banner-text").all_inner_texts() == ["Now 167 F"]
    alarm.locator("button", has_text="SILENCE").click()
    page.evaluate(PUSH_PULL_ALARM, ["n3", "pull-now-1", "Now 173 F"])
    assert alarm.count() == 0
    page.reload()                                                      # silenced for a reload and the other pages too
    _ready(page, settle=False)
    page.evaluate(PUSH_PULL_ALARM, ["n4", "pull-now-1", "Now 178 F"])
    assert alarm.count() == 0
    page.evaluate(PUSH_PULL_ALARM, ["n5", "pull-now-2", "Now 126 F"])   # another alarm is not
    assert alarm.count() == 1
    assert not problems, problems
    page.close()


@pytest.mark.parametrize("page_name,status,sub", [("index.html", "#status", "#pullat"), ("phone.html", "#st", "#pa")])
def test_an_overdue_pull_says_so_and_never_on_track(browser, site, page_name, status, sub):   # #195, #196
    page, problems = _open(browser, site, page_name, 1280 if page_name == "index.html" else 390, 844)
    page.evaluate("""async () => {
      const s = await import('/js/state.js'), P = s.store.view.state.prediction;
      Object.assign(P, { status: 'behind', minutes_vs_target: null, recommendation: null, notes: [{ code: 'pull-estimate', level: 'alarm', unsafe: false, text: 'CHECK NOW: no meat reading for 20 min.' }] });
      P.fitted_params.pull_due = { reading: false, estimated: true, past_f: 7.6, estimate_f: 125.6, read_f: 112, read_min: 20, since: P.computed_at, well_past: true };
      s.localNotice('info', 'poke');
    }""")
    page.wait_for_function("s => document.querySelector(s).textContent.includes('Past the pull by an estimated 8°F')", arg=status)
    assert "Due since" in page.inner_text(sub) and "(estimated)" in page.inner_text(sub)
    assert "Pull is due" in page.locator("#countL").text_content()
    assert "CHECK NOW" in page.inner_text("#alarm")
    # the server decides what is well past, so that a wobble around 5 F does not flip the words
    page.evaluate("""async () => {
      const s = await import('/js/state.js'), P = s.store.view.state.prediction;
      Object.assign(P.fitted_params.pull_due, { reading: true, estimated: false, past_f: 3.4, read_f: 121.4, read_min: 0, since: null });
      s.localNotice('info', 'poke');
    }""")
    page.wait_for_function("s => document.querySelector(s).textContent.includes('Past the pull by 3°F')", arg=status)
    assert not problems, problems
    page.close()


@pytest.mark.parametrize("page_name,w", [("index.html", 1280), ("phone.html", 390), ("phone.html", 320)])
def test_the_countdown_reaches_zero_with_the_pull_alarm(browser, site, page_name, w):
    """The clock ran out before the alarm, then jumped back to 10 or 20 seconds with the next forecast."""
    page, problems = _open(browser, site, page_name, w, 844)

    def forecast(left_s, due=None):
        """A new forecast, then what the clock says after the next second."""
        page.evaluate("""async ([left, due]) => {
          const s = await import('/js/state.js'), v = s.store.view, P = v.state.prediction;
          P.pull_time = new Date(v.now() + left * 1000).toISOString();
          P.fitted_params.pull_due = due;
          s.localNotice('info', 'poke');
        }""", [left_s, due])
        page.wait_for_timeout(1300)
        h, m, s = page.locator("#count").text_content().split(":")
        return int(h) * 3600 + int(m) * 60 + int(s)

    now = {"reading": True, "estimated": False, "doubt": False, "past_f": 0.1, "estimate_f": 119, "read_f": 118.1, "read_min": 0, "since": None}
    first = forecast(12)
    assert 8 <= first <= 12
    late = forecast(-20)   # the forecast has run out, and no reading is there yet
    assert 1 <= late <= first
    assert 1 <= forecast(25) <= late   # it moves out again: no jump back up
    assert forecast(0, now) == 0   # the alarm takes it to zero
    assert page.locator("#countL").text_content() == "Pull from oven now"
    assert forecast(0, {**now, "doubt": True}) == 0   # a probe that may have moved never says to pull
    assert page.locator("#countL").text_content() != "Pull from oven now"
    assert 290 <= forecast(300) <= 300
    assert 395 <= forecast(400) <= 400   # a forecast that really moved is shown at once
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert not problems, problems
    page.close()


@pytest.mark.parametrize("page_name,status,w", [("index.html", "#status", 1512), ("phone.html", "#st", 390)])
def test_status_line_gives_the_dinner_time_and_the_buffer_until_the_pull(browser, site, page_name, status, w):
    page, problems = _open(browser, site, page_name, w, 860)
    page.wait_for_function("s => /^Dinner at \\d+:\\d\\d [AP]M · 20 min buffer$/.test(document.querySelector(s + ' span').textContent)", arg=status)
    change = """async ([phase, buffer]) => {
      const s = await import('/js/state.js');
      s.store.view.state.phase = phase;
      s.store.view.state.plan.buffer_min = buffer;
      s.localNotice('info', 'poke');
    }"""
    for phase, buffer in (("low_roast", 0), ("rest", 20)):   # no buffer in the plan, or the pull is over
        page.evaluate(change, ["low_roast", 45])
        page.wait_for_function("s => / · 45 min buffer$/.test(document.querySelector(s + ' span').textContent)", arg=status)
        page.evaluate(change, [phase, buffer])
        page.wait_for_function("s => /^Dinner at \\d+:\\d\\d [AP]M$/.test(document.querySelector(s + ' span').textContent)", arg=status)
    page.evaluate(change, ["done", 20])
    page.wait_for_function("s => /^Served \\d+:\\d\\d [AP]M$/.test(document.querySelector(s + ' span').textContent)", arg=status)
    assert not problems, problems
    page.close()


def test_cooks_page_says_roast_ready_then_served(browser, site):
    overview = json.loads((ROOT / "web" / "fixtures" / "overview.json").read_text(encoding="utf-8"))
    overview["cooks"][1]["phase"] = "done"
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.route("**/fixtures/overview.json*", lambda r: r.fulfill(json=overview))
    page.goto(f"{site}/cooks.html?fixture=1")
    cards = page.locator("article.card")
    cards.nth(1).wait_for()
    roasting, served = (cards.nth(i).locator(".stats").text_content() for i in (0, 1))
    assert "Roast ready" in roasting and "Served" not in roasting
    assert "Served" in served and "Roast ready" not in served
    page.close()


def test_a_probe_that_may_have_moved_says_check_the_probe(browser, site):
    page, _ = _open(browser, site, "phone.html", 390, 844)
    page.evaluate("""async () => {
      const s = await import('/js/state.js'), P = s.store.view.state.prediction;
      Object.assign(P, { status: 'insufficient_data', minutes_vs_target: null });
      P.fitted_params.pull_due = { reading: true, estimated: false, doubt: true, past_f: -38.3, estimate_f: 79.7, read_f: 150, read_min: 0, since: null, well_past: false };
      s.localNotice('info', 'poke');
    }""")
    page.wait_for_function("document.querySelector('#st').textContent.includes('Check the probe')")
    assert "Past the pull" not in page.inner_text("#st")
    page.close()


def test_sound_toggle_keeps_keyboard_focus(browser, site):
    page, _ = _open(browser, site, "index.html", 1512, 860)
    page.click(".cog")
    _section(page, "sound")
    box = page.locator("input[aria-label='Sound on']")
    box.focus()
    page.keyboard.press("Space")
    page.wait_for_timeout(500)
    assert page.evaluate("document.activeElement.getAttribute('aria-label')") == "Sound on"
    page.close()


def test_settings_is_a_page_not_a_dialog_so_tab_leaves_it_and_rows_are_labels(browser, site):
    page, _ = _open(browser, site, "index.html", 1512, 860)
    page.click(".cog")
    page.wait_for_selector("#settings .set-row")
    assert page.locator("[role=dialog], [aria-modal]").count() == 0
    left = False
    for _ in range(60):                  # a dialog would keep Tab inside; the page lets it reach the menu
        page.keyboard.press("Tab")
        left = left or page.evaluate("!document.activeElement.closest('#settings')")
    assert left
    # tapping the name checks the box
    _section(page, "alerts")
    before = page.locator("input[aria-label='Info makes a sound']").is_checked()
    page.locator(".set-row b", has_text="Info").click()
    assert page.locator("input[aria-label='Info makes a sound']").is_checked() != before
    page.close()


def _chart_settled(page, problems=(), failed=()):
    """Wait until the temperature chart is drawn and has stayed the same for half a second and five frames.

    A fixed wait is too short on a busy machine (#237). Frames count too: a page that is too busy to draw has not settled.
    `problems` and `failed` (script errors, files that did not load) go in the message if the chart never appears.
    """
    page.evaluate("window.__chart = null")
    try:
        page.wait_for_function("""() => {
            const svg = document.getElementById('tsvg'), now = performance.now(), was = window.__chart;
            if (![...svg.querySelectorAll('text[text-anchor=end]')].some(e => /^\\d+°$/.test(e.textContent))) return false;
            const looks = svg.clientWidth + 'x' + svg.clientHeight + svg.innerHTML;
            if (was?.looks !== looks) { window.__chart = { looks, since: now, frames: 0 }; return false; }
            return ++was.frames >= 5 && now - was.since >= 500;
        }""", polling="raf", timeout=15000)
    except PWTimeout:
        pytest.fail(f"the chart was not drawn, or kept changing, for 15 s; page errors: {list(problems)}; files that failed: {list(failed)}")


def _fixture_cook(browser, site, w, h, mutate):
    """The dashboard on a fixture cook that `mutate(state)` has changed before the page reads it."""
    page = browser.new_page(viewport={"width": w, "height": h})
    problems: list[str] = []
    page.on("pageerror", lambda e: problems.append(str(e)))

    def serve(route):
        st = json.loads((ROOT / "web/fixtures/state.json").read_text())
        mutate(st)
        route.fulfill(json=st)
    page.route("**/fixtures/state.json", serve)
    failed: list[str] = []
    page.on("requestfailed", lambda r: failed.append(f"{r.url} ({r.failure})"))
    page.goto(f"{site}/index.html?fixture=1")
    _chart_settled(page, problems, failed)
    return page, problems


def _done_chicken(st, unsafe=True):
    st["phase"] = "done"
    st["events"].append({"t": "2026-12-24T16:00:00-08:00", "phase": "done", "oven_setpoint_f": None, "note": ""})
    st["profile"]["safe_temp_f"] = 165
    st["prediction"]["safety"] = "not_yet" if unsafe else "reached"
    st["prediction"]["notes"] = ([_note("NOT SAFE YET: peak so far 150 F, needs 165 F.", unsafe=True)] if unsafe else []) + st["prediction"]["notes"]


def test_done_cook_that_is_not_safe_does_not_say_carve_and_enjoy(browser, site):
    page, problems = _fixture_cook(browser, site, 1512, 860, _done_chicken)
    text = page.inner_text(".banners")
    assert "NOT SAFE YET" in text and "Carve and enjoy" not in text and "COMPLETE" not in text
    assert page.locator(".banner-warn").count() == 1
    page.close()
    assert not problems, problems
    page, _ = _fixture_cook(browser, site, 1512, 860, lambda st: _done_chicken(st, unsafe=False))
    text = page.inner_text(".banners")
    assert "Cook complete" in text and "The cook is marked done." in text and "Carve and enjoy" not in text
    page.close()


@pytest.mark.parametrize("page_name,w,h,done", [("index.html", 1512, 860, "Carve and enjoy"), ("phone.html", 390, 844, "Carve and serve")])
def test_a_done_bird_read_at_one_spot_says_so(browser, site, page_name, w, h, done):   # #647
    one, maybe = "Only one spot was checked.", "Only one spot may have been checked."
    st = json.loads((ROOT / "web/fixtures/state_safety.json").read_text(encoding="utf-8"))["one_spot"]   # as the server sends it
    page = _open_state(browser, site, page_name, w, h, st, "#pullat" if page_name == "index.html" else "#rec .a")
    said = lambda: " ".join(page.inner_text("#pullat" if page_name == "index.html" else "#rec").split())
    assert "Ready to carve" in said() and one in said()
    _change(page, "delete st.prediction.fitted_params.one_spot")         # an older server
    assert done in said() and "spot" not in said()
    for value, line in (("one", one), ("maybe", maybe)):
        _change(page, f"st.prediction.fitted_params.one_spot = '{value}'")
        text = said()
        assert "Ready to carve" in text and line in text and done not in text and "thermometer" not in text
        if page_name == "phone.html":   # the top card does not say "enjoy" above it
            assert page.inner_text("#pa") == "Ready to carve"
        assert page.evaluate("document.documentElement.scrollWidth") <= w
    _change(page, "st.prediction.fitted_params.one_spot = null")
    assert done in said() and "spot" not in said()
    _change(page, "st.prediction.fitted_params.one_spot = 'one'; st.prediction.safety = 'not_yet'")   # the warning wins
    assert "Check for 165°F before carving" in said() and "Ready to carve" not in said() and one not in said()
    page.close()


def _typed_cook(post, profile, readings):
    """(cook id, send(cmd, t, **args), ago(minutes)) for a cook that went in 100 min ago, with readings typed every 20 min."""
    now = datetime.now(timezone.utc)
    ago = lambda m: (now - timedelta(minutes=m)).isoformat()
    cook = post("/api/cook", {"roast": {"weight_lb": 4.5, "length_in": 9, "girth_in": 15, "start_temp_f": 40}, "label": "done", "probes": [],
                              "plan": {"profile": profile, "dinner_time": (now + timedelta(hours=1)).isoformat()}})["cook_id"]
    send = lambda cmd, t=None, **args: post(f"/api/cooks/{cook}/command", {"cmd": cmd, "args": args, "t": t})
    send("in", ago(100))
    for i, f in enumerate(readings):
        send("reading", ago(80 - 20 * i), probe="m", temp_f=f)
    return cook, send, ago


@pytest.mark.parametrize("profile,readings,last,says", [
    ("roast-chicken", (66, 83, 102, 117), 151, "Check for 165°F before carving"),
    ("roast-chicken", (), None, "Check for 165°F before carving"),          # no reading at all
    ("roast-chicken", (66, 83, 120, 160), 170, "Ready to carve"),           # safe, but maybe in one spot only
    ("pork-loin", (66, 83, 102, 117), 140, "Check for 145°F before carving"),
    ("pork-loin", (66, 83, 110, 140), 150, "Carve and enjoy"),
    ("top-loin-low-slow", (50, 66, 83, 102), 125, "Carve and enjoy"),       # beef: no safe temperature in the app
], ids=["chicken-unsafe", "chicken-no-reading", "chicken-one-spot", "pork-unsafe", "pork-safe", "beef"])
def test_the_top_card_of_a_done_cook_says_the_same_on_the_phone_and_the_dashboard(browser, live, profile, readings, last, says):   # #694
    base, _, post = live
    cook, send, ago = _typed_cook(post, profile, readings)
    send("pull", ago(3))
    if last is not None:
        send("reading", ago(1), probe="m", temp_f=last)
    send("done")
    for name, w, h, card in (("phone.html", 390, 844, "#pa"), ("", 1512, 860, "#pullat")):
        page = browser.new_page(viewport={"width": w, "height": h})
        page.goto(f"{base}/{name}?cook={cook}")
        page.wait_for_function("document.querySelector('#count').textContent === 'DONE'")
        text = page.inner_text(card)
        assert text == says if name else text.startswith(says), (name, text)
        if says.startswith("Check"):
            assert "Carve and" not in page.inner_text("body"), name
        page.close()


CHECK_145 = "Check for 145°F before carving"


@pytest.mark.parametrize("page_name,w,h", [("", 1512, 860), ("phone.html", 390, 844)])
@pytest.mark.parametrize("why,profile,last,first,then", [
    ("restart", "pork-loin", 130, CHECK_145, CHECK_145),
    ("restart", "pork-loin", 150, CHECK_145, "Carve and enjoy"),            # already safe: the check goes by itself
    ("restart", "top-loin-low-slow", 125, "Carve and enjoy", "Carve and enjoy"),
    ("no pull", "pork-loin", 130, CHECK_145, CHECK_145),
    ("no pull", "pork-loin", 150, CHECK_145, "Carve and enjoy"),
], ids=["restart-unsafe", "restart-safe", "restart-beef", "no-pull-unsafe", "no-pull-safe"])
def test_a_done_cook_says_to_check_until_its_next_forecast(browser, live, monkeypatch, page_name, w, h, why, profile, last, first, then):   # #694
    base, hub, post = live
    cook, send, ago = _typed_cook(post, profile, (66, 83, 102, 117))

    def forecast(ok):
        end = time.monotonic() + 30
        while not ((p := hub.state(False, cook)["prediction"]) and ok(p)) or hub.slots[cook].predicting:
            assert time.monotonic() < end, p
            time.sleep(0.05)

    if why == "restart":
        send("pull", ago(3))
    send("reading", ago(1), probe="m", temp_f=last)
    if why == "restart":
        send("done")
        forecast(lambda p: p["fitted_params"].get("phase") == "done")
    else:
        forecast(lambda p: p["safety"] == "unknown")
    due = hub._predict_due
    monkeypatch.setattr(hub, "_predict_due", lambda sl: False)              # hold the next forecast back
    if why == "restart":
        post(f"/api/cooks/{cook}/close", {})
        post("/api/cook/resume", {"cook_id": cook})
        assert hub.state(False, cook)["prediction"] is None
    else:
        send("done")
        assert hub.state(False, cook)["prediction"]["safety"] == "unknown"
    page = browser.new_page(viewport={"width": w, "height": h})
    page.goto(f"{base}/{page_name}?cook={cook}")
    page.wait_for_function("document.querySelector('#count').textContent === 'DONE'")
    card = "#pa" if page_name else "#pullat"
    warned = lambda: page.locator(".banner-alarm").count() or "not safe yet" in page.inner_text(".banners")   # only the forecast may warn
    assert page.inner_text(card).startswith(first) and not warned()
    if first == CHECK_145:
        assert "Carve and" not in page.inner_text("body") and not page.locator("#resBtn").is_visible()
    monkeypatch.setattr(hub, "_predict_due", due)
    forecast(lambda p: p["fitted_params"].get("phase") == "done")
    page.wait_for_function("([c, t]) => document.querySelector(c).textContent.startsWith(t)", arg=[card, then])
    if then == CHECK_145:
        page.wait_for_selector(".banner-warn:has-text('not safe yet')")
    else:
        page.wait_for_selector("#resBtn:visible")
        assert "Check for" not in page.inner_text("body") and not warned()
    page.close()


@pytest.mark.parametrize("page_name,w,h", [("index.html", 1512, 860), ("phone.html", 390, 844)])
@pytest.mark.parametrize("old", [False, True])
def test_the_safety_examples_say_the_same_from_a_server_older_than_the_fields(browser, site, page_name, w, h, old):
    """#608 review: a state with plain-string notes and no `safety` must not hide NOT SAFE, on any part of the page."""
    states = json.loads((ROOT / "web/fixtures/state_safety.json").read_text(encoding="utf-8"))
    for name, unsafe in (("not_yet", True), ("reached", False)):
        st = states[name]
        note = st["prediction"]["notes"][0]["text"]
        if old:
            del st["prediction"]["safety"]
            st["prediction"]["notes"] = [n["text"] for n in st["prediction"]["notes"]]
        page = _open_state(browser, site, page_name, w, h, st, ".planline")
        shown = page.locator("#notes .note span").all_inner_texts()
        assert (note in shown) == unsafe and "undefined" not in page.inner_text("body")
        page.click(".planline")
        assert (note in page.locator(".planalarms div").all_inner_texts()) == unsafe
        page.close()
        st["phase"] = "done"
        st["events"].append({"t": st["now"], "phase": "done", "oven_setpoint_f": None, "note": ""})
        page = _open_state(browser, site, page_name, w, h, st, ".banners .banner")
        body = page.inner_text("body")
        assert ("Check for 145°F before carving" in body) == unsafe
        assert ("Cook marked done, but not safe yet" in body) == unsafe and ("Cook complete" in body) != unsafe
        page.close()


@pytest.mark.parametrize("page_name,w,h", [("index.html", 1512, 860), ("phone.html", 390, 844)])
def test_an_old_safety_note_is_never_dropped_by_the_cap(browser, site, page_name, w, h):
    notes = [f"NOT SAFE: reason {i}." for i in range(5)] + ["Not in the oven yet."]
    page = _open_state(browser, site, page_name, w, h, _state(prediction={"notes": notes}), "#notes .note")
    assert page.locator("#notes .note span").all_inner_texts() == notes[:5]
    page.close()


def _alarm_cook(st):
    st["prediction"]["notes"] = [_note("PULL NOW: the coolest probe reached 118 F.", "alarm"), _note("NOT SAFE: pulling at 118 F is below 165 F.", unsafe=True)]


@pytest.mark.parametrize("w,h", [(1512, 860), (1280, 720)])
def test_banners_do_not_push_the_alarm_or_notes_out_of_the_countdown_panel(browser, site, w, h):
    page, problems = _fixture_cook(browser, site, w, h, _alarm_cook)
    inside = """() => ['alarm', 'notes'].map(id => {
      const e = document.getElementById(id).getBoundingClientRect(), p = document.querySelector('.hero').getBoundingClientRect();
      return [id, e.height > 0, e.top >= p.top - 1, e.bottom <= p.bottom + 1];
    })"""
    before = page.evaluate(inside)
    page.evaluate("""async () => {
      const b = await import('/js/banners.js');
      b.showBanner({ id: 'a', level: 'info', text: 'Radio relinked' });
      b.showBanner({ id: 'b', level: 'warn', text: 'About 15 min to the pull' });
    }""")
    assert page.locator(".banner").count() == 2
    assert page.evaluate(inside) == before
    # the alarm card always fits; the notes sit where they did before the banners (the equality above). They are already cut
    # off on a 720 px screen, and since the header chips wrap (#86) a few pixels at 860 px with an alarm up.
    for _id, shown, top_ok, bottom_ok in page.evaluate(inside):
        if _id == "alarm":
            assert shown and top_ok and bottom_ok, _id
    page.close()
    assert not problems, problems


def _four_banners(page):
    page.evaluate("""async () => {
      const b = await import('/js/banners.js');
      b.showBanner({ id: 'a', level: 'info', text: 'Rest has started' });
      b.showBanner({ id: 'b', level: 'warn', text: 'tp08s-1 lost signal' });
      b.showBanner({ id: 'c', level: 'alarm', text: 'Pull roast now' });
      b.showBanner({ id: 'd', level: 'complete', text: 'The cook is marked done.' });
    }""")


@pytest.mark.parametrize("page_name,w,h", [("index.html", 1512, 860), ("phone.html", 390, 844)])
def test_more_banners_button_opens_the_full_list_by_keyboard(browser, site, page_name, w, h):
    page, problems = _open(browser, site, page_name, w, h)
    _four_banners(page)
    more = page.locator("button.banner-more")
    assert page.locator(".banner").count() == 2 and more.inner_text() == "+2 more"
    assert more.get_attribute("aria-expanded") == "false"
    top = page.evaluate("document.querySelector('.hero, .ph').getBoundingClientRect().top") if page_name == "index.html" else None
    more.focus()
    page.keyboard.press("Enter")
    assert page.locator(".banner").count() == 4 and more.get_attribute("aria-expanded") == "true"
    assert page.evaluate("document.activeElement.className") == "banner-more"   # focus stays on the button
    assert "WARNING" in page.inner_text(".banners")   # the warning that was behind "+N more" can be read
    if top is not None:   # an overlay does not push the page down
        assert page.evaluate("document.querySelector('.hero, .ph').getBoundingClientRect().top") == top
    assert page.evaluate("document.documentElement.scrollWidth") <= w + 1
    page.keyboard.press("Escape")
    assert page.locator(".banner").count() == 2 and more.get_attribute("aria-expanded") == "false"
    page.keyboard.press("Space")
    assert page.locator(".banner").count() == 4
    # Escape works from a button inside the list too, and focus goes back to "+N more"
    page.locator(".banner button").first.focus()
    page.keyboard.press("Escape")
    assert page.locator(".banner").count() == 2 and page.evaluate("document.activeElement.className") == "banner-more"
    page.keyboard.press("Enter")
    assert page.locator(".banner").count() == 4
    # the list goes back to normal once nothing is hidden, and focus is not dropped on the page
    page.evaluate("async () => { const b = await import('/js/banners.js'); b.removeBanner('a'); b.removeBanner('b'); }")
    assert page.locator(".banner").count() == 2 and page.locator(".banner-more").count() == 0
    assert page.evaluate("document.activeElement.closest('.banner') !== null")
    page.close()
    assert not problems, "\n".join(problems)


def test_a_warning_banner_lasts_fifteen_minutes(browser, site):
    page = browser.new_page(viewport={"width": 1512, "height": 860})
    page.clock.install()   # fast_forward jumps the clock; run_for would fire every animation frame of the 3D view and take minutes
    page.goto(f"{site}/index.html?fixture=1")
    _ready(page, settle=False)
    page.evaluate("""async () => {
      const b = await import('/js/banners.js');
      b.showBanner({ id: 'w', level: 'warn', text: 'tp08s-1 lost signal' });
      b.showBanner({ id: 'i', level: 'info', text: 'Rest has started' });
    }""")
    page.clock.fast_forward(5 * 60000 + 1000)
    assert page.locator(".banner-warn").count() == 1   # five minutes is no longer the end of it
    page.clock.fast_forward(9 * 60000)
    assert page.locator(".banner-warn").count() == 1
    assert page.locator(".banner-info").count() == 0   # info still fades
    page.clock.fast_forward(60000 + 1000)
    assert page.locator(".banner-warn").count() == 0
    page.close()


def test_a_notice_banner_links_the_other_cook_and_escapes_hostile_text(browser, site):
    page, problems = _open(browser, site, "index.html", 1512, 860)
    page.evaluate("""async () => {
      const { initBanners } = await import('/js/banners.js');
      let f;
      initBanners({ subscribe: g => { f = g; } }, { overlay: true });
      const n = { id: 'n1', t: 't1', level: 'warn', rx: Date.now(), other: true, cook_id: 'c-2',
                  cook_name: 'Brisket <b>x</b>', text: '<img src=x onerror="window.__pwn=1"> lost signal' };
      f({ notices: [n], state: null }, 'notice');
    }""")
    link = page.locator(".banner-warn a.othercook")
    assert link.count() == 1 and link.inner_text() == "Brisket <b>x</b>" and "cook=c-2" in link.get_attribute("href")
    assert page.locator(".banner-text img, .banner-text b").count() == 0   # shown as text, never parsed
    assert '<img src=x onerror="window.__pwn=1"> lost signal' in page.inner_text(".banner-warn")
    assert page.evaluate("window.__pwn") is None
    page.close()
    assert not problems, "\n".join(problems)


def test_the_not_safe_banner_changes_in_place_as_the_peak_moves(browser, site):
    page, problems = _fixture_cook(browser, site, 1512, 860, _done_chicken)
    assert page.locator(".banner-warn").count() == 1
    page.evaluate("window.__node = document.querySelector('.banner-warn')")
    page.evaluate("""async () => {
      const { initBanners } = await import('/js/banners.js');
      const { store } = await import('/js/state.js');
      let f;
      initBanners({ subscribe: g => { f = g; } }, { overlay: true });
      const st = JSON.parse(JSON.stringify(store.view.state));
      st.prediction.notes[0].text = 'NOT SAFE YET: peak so far 153 F, needs 165 F.';
      f({ notices: [], state: st }, 'state');
    }""")
    assert "peak so far 153 F" in page.inner_text(".banner-warn")
    assert page.evaluate("document.querySelector('.banner-warn') === window.__node")   # the same node: not announced again
    assert page.locator(".banner-warn .banner-text").get_attribute("aria-live") == "off"
    page.close()
    assert not problems, problems


@pytest.mark.parametrize("w,h", [(1280, 720), (1400, 800), (1512, 860)])
def test_banners_leave_the_header_links_reachable(browser, site, w, h):
    page, problems = _fixture_cook(browser, site, w, h, _alarm_cook)
    _four_banners(page)
    page.locator("button.banner-more").click()   # the longest the overlay gets
    hit = page.evaluate("""() => ['ctlBtn'].map(id => {
      const r = document.getElementById(id).getBoundingClientRect();
      const e = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
      return [id, e === document.getElementById(id)];
    })""")
    assert all(ok for _, ok in hit), hit
    page.close()
    assert not problems, problems


def test_a_new_banner_does_not_replace_the_alarm_node(browser, site):
    page, _ = _open(browser, site, "index.html", 1512, 860)
    page.evaluate("""async () => {
      const b = await import('/js/banners.js');
      b.showBanner({ id: 'alarm', level: 'alarm', text: 'Pull roast now' });
      window.__node = document.querySelector('.banner-alarm');
      b.showBanner({ id: 'x', level: 'info', text: 'Radio relinked' });
      b.removeBanner('x');
    }""")
    assert page.evaluate("document.querySelector('.banner-alarm') === window.__node")


# ---------------------------------------------------------------- probe link status (#48)
    page.close()


def test_link_status_of_a_probe(browser, site):
    page, _ = _open(browser, site, "phone.html", 390, 844)
    got = page.evaluate("""async () => {
      const { linkStatus, ageText } = await import('/js/util.js');
      const now = Date.parse('2026-12-24T16:12:00-08:00'), ago = s => new Date(now - s * 1000).toISOString();
      const st = { phase: 'low_roast' }, rf = { role: 'meat', source: 'rtl_433', stale: false };
      const s = (p, st2 = st, series) => linkStatus(st2, { ...rf, ...p }, now, series).state;
      const recent = [[now - 40000, 120], [now - 20000, 121]], old = [[now - 200000, 120]];
      return {
        fresh: s({ last_seen: ago(10) }),
        strong: s({ last_seen: ago(10), signal: { scale: 'dbfs', snr_db: 22 } }),
        faint: s({ last_seen: ago(10), signal: { scale: 'dbfs', snr_db: 4 } }),
        slow: s({ last_seen: ago(100) }),
        lost: s({ last_seen: ago(200), stale: true }),
        never: s({ last_seen: null }),
        typed: s({ source: 'manual', last_seen: ago(120), stale: true }),
        typedOld: s({ source: 'manual', last_seen: ago(7200), stale: true }),
        pulledQuiet: s({ last_seen: ago(100) }, { phase: 'sear' }),
        pulledHeard: s({ last_seen: ago(20) }, { phase: 'sear' }),
        otherScale: s({ last_seen: ago(10), signal: { scale: 'dbm', snr_db: 2 } }),
        pulled: s({ last_seen: ago(900), stale: true }, { phase: 'sear' }),
        ovenLost: s({ role: 'ambient', last_seen: ago(900), stale: true }, { phase: 'sear' }),
        newReading: s({ last_seen: ago(100) }, st, recent),
        bothOld: s({ last_seen: ago(100) }, st, old),
        ages: [ageText(-5), ageText(5), ageText(300), ageText(null)],
      };
    }""")
    page.close()
    assert got == {"fresh": "ok", "strong": "ok", "faint": "weak", "slow": "weak", "lost": "lost",
                   "never": "none", "typed": "typed", "typedOld": "old", "pulled": "out",
                   "pulledQuiet": "out", "pulledHeard": "ok", "otherScale": "ok", "ovenLost": "lost",
                   "newReading": "ok", "bothOld": "weak", "ages": ["0s ago", "5s ago", "5 min ago", "no data"]}


def test_phone_probe_cards_show_the_link_status(browser, site):
    page, _ = _open(browser, site, "phone.html", 390, 844)
    words = page.eval_on_selector_all("#probes .lk", "els => els.map(e => e.textContent)")
    text = page.inner_text("#probes")
    page.close()
    # The fixture's clock is fixed and the page's virtual clock starts at it: two clean links and
    # Meat 2, whose signal (6 dB over noise) is under the limit.
    assert words == ["CONNECTED", "WEAK", "CONNECTED"], words
    assert "6 dB" in text, text


# ---------------------------------------------------------------- several cooks (#100)
def _no_dialogs(page) -> list[str]:
    """Pages must confirm in the page, never with window.confirm / alert."""
    seen: list[str] = []
    page.on("dialog", lambda d: (seen.append(d.message), d.dismiss()))
    return seen


@pytest.mark.parametrize("w,h", [(1280, 900), (390, 844)])
def test_overview_in_fixture_mode(browser, site, w, h):
    page, problems = _open(browser, site, "cooks.html", w, h)
    dialogs = _no_dialogs(page)
    cards = page.locator("article.card")
    assert cards.count() == 2
    assert [cards.nth(i).locator("h3").text_content() for i in range(2)] == ["Prime rib, medium-rare", "Top loin, low and slow"]
    first = cards.nth(0).inner_text()
    assert "85.7°F" in first and "260°F" in first and "On track" in first and "pull at 118°F" in first
    assert cards.nth(0).locator("a", has_text="Dashboard").get_attribute("href") == "/?cook=2026-12-24_1340_xmas&fixture=1"
    # one "Open on phone" replaces "Phone" (#512): a link to the phone page at phone width, a button for the code on a computer
    assert page.get_by_text("Phone", exact=True).count() == 0
    if w < 600:
        assert cards.nth(1).get_by_role("link", name="Open Top loin, low and slow on phone").get_attribute("href") == "/phone.html?cook=2026-12-24_1455_loin&fixture=1"
    else:
        assert cards.nth(1).get_by_role("button", name="Open Top loin, low and slow on phone").count() == 1
        assert cards.nth(1).locator("a", has_text="Open on phone").count() == 0
    # the links name their cook for screen readers
    assert cards.nth(0).get_by_role("link", name="Dashboard for Prime rib, medium-rare").count() == 1
    assert page.locator("#res li").count() == 1 and page.locator("#res button", has_text="Resume").count() == 1
    assert page.locator("#probes .probe").count() == 7
    assert page.locator("#probes .probe.free").inner_text().count("Not in any cook") == 1
    # an air probe another cook holds can be shared; a meat probe can only be moved
    opts = lambda pid: page.locator(f'#probes select[data-id="{pid}"] option').all_inner_texts()   # noqa: E731
    assert "Share with Top loin, low and slow (same oven)" in opts("tp07s-1")
    assert not any(o.startswith("Share") for o in opts("tp08s-1"))
    assert "Take it from Prime rib, medium-rare" in opts("tp08s-1")
    # closing a cook asks in the page first
    cards.nth(1).locator("button", has_text="Close").click()
    assert "Close Top loin, low and slow?" in page.locator(".confirm").inner_text()
    page.click(".confirm button:has-text('Cancel')")
    assert page.locator(".confirm").count() == 0 and cards.count() == 2
    assert page.evaluate("document.documentElement.scrollWidth") <= w
    assert not dialogs and not problems, problems
    page.close()


def test_dashboard_links_to_the_overview_and_names_other_cooks(browser, site):
    page, _ = _open(browser, site, "index.html", 1920, 1080)
    page.wait_for_selector("nav.rail a[data-section='home'] .badge")
    assert "2 running" in page.text_content("nav.rail a[data-section='home']")
    assert page.locator("#cooksLink").count() == 0   # the header link is gone: the menu names the running cooks
    assert "Prime rib, medium-rare" in page.inner_text("#mission")
    page.evaluate("""async () => {
        const { store } = await import('/js/state.js');
        store.view.notices.length = 0;
    }""")
    # a notice from the other cook carries its name and a link to its page
    page.evaluate("""async () => {
        const s = await import('/js/state.js');
        s.store.view.notices.push({ id: 'x', level: 'alarm', text: 'PULL NOW: 125 F', t: new Date().toISOString(),
            cook_id: 'other-cook', cook_name: 'Top loin', rx: Date.now(), other: true });
        s.localNotice('info', 'poke');
    }""")
    page.wait_for_selector(".alarmcard a.othercook")
    assert page.locator(".alarmcard a.othercook").inner_text() == "Top loin"
    assert page.locator(".alarmcard a.othercook").get_attribute("href") == "/?cook=other-cook&fixture=1"
    page.close()


# A real server with a stand-in rtl_433 that hears nothing, and six mapped probes in two ovens.
LIVE_KEY = "k3y"
SIX = {"version": 1, "probes": [
    {"model": "Thermopro-TP12", "id": 56, "probe": 1, "probe_id": "rib-1", "role": "meat", "label": "rib center"},
    {"model": "Thermopro-TP12", "id": 56, "probe": 2, "probe_id": "rib-2", "role": "meat", "label": "rib end"},
    {"model": "Thermopro-TP12", "id": 57, "probe": 1, "probe_id": "loin-1", "role": "meat", "label": "loin center"},
    {"model": "Thermopro-TP12", "id": 57, "probe": 2, "probe_id": "loin-2", "role": "meat", "label": "loin end"},
    {"model": "Thermopro-TP11", "id": 3508, "probe": 1, "probe_id": "air-a", "role": "ambient", "label": "oven A"},
    {"model": "Thermopro-TP11", "id": 3509, "probe": 1, "probe_id": "air-b", "role": "ambient", "label": "oven B"}]}
THREE = {"version": 1, "probes": SIX["probes"][:2] + SIX["probes"][4:5]}
RIB = {"roast": {"weight_lb": 9, "length_in": 9, "girth_in": 19, "ribs": 4, "start_temp_f": 38},
       "plan": {"dinner_time": "2030-01-01T18:30:00-08:00"}, "label": "rib"}
LOIN = {"roast": {"weight_lb": 4, "length_in": 10, "girth_in": 13, "start_temp_f": 40},
        "plan": {"profile": "top-loin-low-slow", "dinner_time": "2030-01-01T19:00:00-08:00"}, "label": "loin"}


@pytest.fixture
def live(tmp_path):
    """(base url, hub, post) for a server on its own thread, with two ovens' probes (SIX)."""
    yield from _serve(tmp_path, SIX)


@pytest.fixture
def live_one_oven(tmp_path):
    """The same with today's three probes: one TP-08S (two meat) and one TP-07S (oven air)."""
    yield from _serve(tmp_path, THREE)


def _serve(tmp_path, probes):
    """(base url, hub, post) for a server on its own thread; post(path, body) sends with the control key."""
    import socket
    import sys
    import time

    import httpx
    import uvicorn

    from roastcmd.server.app import Hub, create_app
    from roastcmd.store import CookStore

    pfile = tmp_path / "probes.json"
    pfile.write_text(json.dumps(probes), encoding="utf-8")
    # a stand-in radio that outlasts any test: when it ends, the server raises its "Radio has stopped" alarm on every page
    radio = {"exe": sys.executable, "probes": str(pfile), "args": ["-c", "import time; time.sleep(1800)"], "max_restarts": 0}
    hub = Hub(CookStore(tmp_path / "cooks"), mode="live", key=LIVE_KEY, radio=radio)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    # A page may still be open when the test ends, and by default uvicorn waits for its connections with no limit.
    server = uvicorn.Server(uvicorn.Config(create_app(hub), host="127.0.0.1", port=port, log_level="warning",
                                           timeout_graceful_shutdown=1))
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    base = f"http://127.0.0.1:{port}"
    end = time.monotonic() + 20
    while not server.started:
        assert time.monotonic() < end, "server did not start"
        time.sleep(0.05)

    def post(path, body):
        r = httpx.post(base + path, json=body, headers={"X-Roast-Key": LIVE_KEY}, timeout=30)
        assert r.status_code == 200, r.text
        return r.json()

    yield base, hub, post
    server.should_exit = True
    th.join(10)
    hub.radio.stop()   # uvicorn can fail while a page is closing, and then the server never stops its radio
    assert not th.is_alive(), "the test server did not stop within 10 s"


def _live_page(browser, w=1512, h=860):
    page = browser.new_page(viewport={"width": w, "height": h}, timezone_id="America/Los_Angeles")
    problems: list[str] = []
    page.on("pageerror", lambda e: problems.append(f"script error: {e}"))
    return page, problems


@pytest.mark.parametrize("key", ["%F0%9F%94%A5", "%E2%80%99", "caf%C3%A9", "a%0Ab", "a%0Db", "a%00b"])
def test_a_key_the_browser_cannot_send_leaves_the_pages_view_only(browser, live, key):
    """#282: fetch() throws on a header outside Latin-1, which made the pages act as if the server was down."""
    base, hub, post = live
    post("/api/cook", {**RIB, "probes": ["rib-1", "rib-2", "air-a"]})
    page, problems = _live_page(browser)
    page.goto(f"{base}/cooks.html?key={key}")
    page.wait_for_function("document.querySelectorAll('article.card').length === 1")
    assert page.text_content("#ctlChip") != "Control"
    assert "retrying" not in page.inner_text("body").lower()
    page.goto(f"{base}/setup.html")
    page.wait_for_function("document.querySelector('body').innerText.length > 50")
    assert not problems, problems


@pytest.mark.parametrize("pad", ["%20", "%09", "%20%20"])
def test_a_key_with_spaces_at_either_end_gives_control_on_every_page(browser, live, pad):
    """#309: the browser trims the header but not the WebSocket's URL, so the pages disagreed about control."""
    base, hub, post = live
    post("/api/cook", {**RIB, "probes": ["rib-1", "rib-2", "air-a"]})
    page, problems = _live_page(browser)
    page.goto(f"{base}/cooks.html?key={pad}{LIVE_KEY}{pad}")
    page.wait_for_function("document.querySelectorAll('article.card').length === 1")
    assert page.text_content("#ctlChip") == "Control"
    page.goto(f"{base}/")                                   # the dashboard learns about control from the WebSocket
    page.wait_for_function("document.querySelector('#mission').textContent.includes(',')")
    page.wait_for_function("!document.getElementById('ctlBtn').hidden", timeout=10000)
    assert not problems, problems
    page.close()


def test_two_live_cooks_each_page_shows_its_own(browser, live):
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": ["rib-1", "rib-2", "air-a"]})["cook_id"]
    b = post("/api/cook", {**LOIN, "probes": ["loin-1", "loin-2", "air-b"]})["cook_id"]
    page, problems = _live_page(browser)
    # the overview, with control
    page.goto(f"{base}/cooks.html?key={LIVE_KEY}")
    page.wait_for_function("document.querySelectorAll('article.card').length === 2")
    assert page.locator("article.card h3").all_text_contents() == ["Prime rib, medium-rare", "Top loin, low and slow"]
    assert page.text_content("#ctlChip") == "Control"
    assert "?key=" not in page.url    # the key moved to sessionStorage
    # each dashboard follows its own cook
    for cid, mine, other in ((a, "Prime rib, medium-rare", "Top loin"), (b, "Top loin, low and slow", "Prime rib")):
        page.goto(f"{base}/?cook={cid}")
        page.wait_for_function("document.querySelector('#mission').textContent.includes(',')")
        mission = page.inner_text("#mission")
        assert mine in mission and other not in mission
        assert page.evaluate("import('/js/state.js').then(s => s.store.view.state.cook_id)") == cid
        assert sorted(page.evaluate("import('/js/state.js').then(s => s.store.view.state.probes.map(p => p.probe_id))")) == \
            sorted(hub.assignments.probes_of(cid))
        assert page.is_visible("nav.rail a[data-section='home']")
    # a command goes to the page's cook only
    page.goto(f"{base}/phone.html?cook={b}")
    page.wait_for_function("document.querySelector('#cookName').textContent === 'Top loin, low and slow'")
    assert page.evaluate("import('/js/commands.js').then(c => c.command('door', {})).then(r => r.ok)")
    assert [e.note for e in hub.find(b).eng.events] == ["door"] and hub.find(a).eng.events == []
    # without a cook id, with two cooks: the overview
    for url in (f"{base}/", f"{base}/phone.html"):
        page.goto(url)
        page.wait_for_url("**/cooks.html", timeout=10000)
    # an unknown cook is said, not sent away (#512): the page stays and offers the overview
    page.goto(f"{base}/?cook=20300101-0000-nope")
    page.wait_for_selector("#nocook:not([hidden])", timeout=10000)
    assert "Cook not found" in page.inner_text("#nocook") and "/cooks.html" not in page.url
    assert sessionStorage_key(page) == LIVE_KEY
    assert not problems, problems
    page.close()


def sessionStorage_key(page) -> str:
    return page.evaluate("sessionStorage.getItem('roastKey')")


def test_a_notice_from_another_cook_names_it(browser, live):
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": ["rib-1", "air-a"]})["cook_id"]
    b = post("/api/cook", {**LOIN, "probes": ["loin-1", "air-b"]})["cook_id"]
    page, problems = _live_page(browser)
    page.goto(f"{base}/?cook={a}")
    page.wait_for_function("document.querySelector('#mission').textContent.includes(',')")
    hub.notice("PULL NOW: the core is at 125 F", "alarm", b)
    _wait_alarm(page, "!!document.querySelector('.alarmcard a.othercook')", "the alarm did not show")
    link = page.locator(".alarmcard a.othercook")
    assert link.inner_text() == "Top loin, low and slow" and link.get_attribute("href") == f"/?cook={b}"
    assert "PULL NOW: the core is at 125 F" in page.inner_text(".alarmcard")
    assert "Top loin, low and slow: PULL NOW: the core is at 125 F" in page.inner_text(".banners")   # the banner names the cook too
    # its own notice carries no name
    hub.notice("tp08s-1 silent for 3 min", "warn", a)
    page.wait_for_function("document.querySelector('.banners').textContent.includes('silent for 3 min')", timeout=10000)
    assert "Prime rib" not in page.inner_text(".banner-warn")   # server warnings show as banners now
    assert not problems, problems
    page.close()


@pytest.mark.parametrize("page_name, w", [("", 1512), ("phone.html", 390)])
def test_two_cooks_with_one_profile_are_told_apart_on_every_page(browser, live, page_name, w):   # #651
    base, hub, post = live
    name, long = "Prime rib, medium-rare", "Christmas dinner for the 2"   # labels that differ only at the end
    a = post("/api/cook", {**RIB, "label": long + "1", "probes": ["rib-1", "air-a"]})["cook_id"]
    page, problems = _live_page(browser, w, 844)
    page.goto(f"{base}/{page_name}?cook={a}&key={LIVE_KEY}")
    page.wait_for_function("import('/js/state.js').then(s => s.store.view.conn === 'live')")
    hub.notice("Probe 1 silent", "warn", a)
    page.locator(".banner-warn", has_text="Probe 1 silent").wait_for()
    assert page.inner_text(".banner-warn .banner-text") == "Probe 1 silent"   # one cook: nothing added
    b = post("/api/cook", {**RIB, "label": long + "2", "probes": ["rib-2", "loin-1"]})["cook_id"]
    head = "#mission" if not page_name else "#cookName"
    page.wait_for_function("([h, t]) => document.querySelector(h).textContent.includes(t)", arg=[head, f"{long}1 ({name})"], timeout=10000)
    assert page.inner_text(head).count(long + "1") == 1
    t = (datetime.now().astimezone() - timedelta(hours=3)).isoformat()
    for cook in (a, b):
        assert post(f"/api/cooks/{cook}/command", {"cmd": "in", "args": {"setpoint_f": 250}, "t": t})["ok"]
        assert post(f"/api/cooks/{cook}/command", {"cmd": "reading", "args": {"probe": "m", "temp_f": 119}})["ok"]
    page.wait_for_function("document.querySelectorAll('.banner-alarm').length === 2", timeout=20000)
    said = sorted(page.locator(".banner-alarm .banner-text").all_inner_texts())
    assert said[0].startswith(f"{long}1: Pull roast now") and said[1].startswith(f"{long}2 ({name}): Pull roast now"), said
    assert f"{long}1: Pull roast now" in page.inner_text("#alarm") and page.inner_text("#alarm a.othercook") == f"{long}2 ({name})"
    page.locator(".banner-alarm", has_text=f"{long}2 (").locator("button", has_text="Earlier").click()
    page.locator(".banner-alarm", has_text=f"{long}2 ({name}): Pulled how long ago?").wait_for()
    if page_name:   # the whole name is on the page, not cut at its end
        assert page.evaluate("(e => e.scrollWidth <= e.clientWidth)(document.querySelector('#cookName'))")
    assert page.evaluate("document.documentElement.scrollWidth") <= w
    page.goto(f"{base}/setup.html?key={LIVE_KEY}")   # a third cook: the picker and the menu
    page.wait_for_selector("#picker input[data-pick]")
    assert f"{long}1 ({name}) and {long}2 ({name}) are running" in page.inner_text("#probeSub")
    assert f"in {long}1 ({name})" in page.inner_text("#picker") and f"in {long}2 ({name})" in page.inner_text("#picker")
    page.check('#picker input[data-pick="rib-2"]')
    assert f"Moves here from {long}2 ({name})" in page.inner_text("#picker")
    menu = page.locator("nav.rail a[data-section^='cook:'] .t")
    assert menu.evaluate_all("es => es.map(e => e.textContent)") == [f"{long}1 ({name})", f"{long}2 ({name})"]
    if w > 760:
        assert menu.evaluate_all("es => es.every(e => e.scrollWidth <= e.clientWidth && e.scrollHeight <= e.clientHeight + 1)")
    assert not problems, problems
    page.close()


def test_a_notice_from_before_the_second_cook_gets_the_new_name(browser, site):   # #651
    page, problems = _open(browser, site, "index.html", 1280, 720)
    got = page.evaluate("""async () => {
      const s = await import('/js/state.js'), u = await import('/js/util.js'), v = s.store.view;
      const n = { cook_id: 'b', cook_name: 'Rib', text: '<i>x</i>', other: true, rx: 1000 }, own = { ...n, other: false }, out = [];
      const both = () => out.push(s.noticeText(n), s.noticeText(own));
      v.overview = { cooks: [{ cook_id: 'b', name: 'Rib', tag: null }] }; v.overviewAsked = 2000; both();
      v.overview = { cooks: [{ cook_id: 'b', name: 'Rib 1 (Rib)', tag: 'Rib 1' }] }; both();
      Object.assign(n, { cook_tag: '9 lb roast', cook_name: '9 lb roast (Rib)' }); Object.assign(own, { cook_tag: '9 lb roast' }); both();
      v.overviewAsked = 500; both();                      // an overview from before the notice
      v.overview = { cooks: [] }; both();                  // the cook was closed
      n.cook_name = '<b>1</b>'; own.cook_tag = '<b>1</b>';
      return { out, html: [s.noticeHtml(n), s.noticeHtml(own)],
        labels: ['20261224-1340-rib-1', '20261224-1340-rib-2', '2026-12-24_1340_xmas', '20261224-1340', '20261224-1340-2', '20261224-1340-5-rib-roast'].map(u.cookLabel) };
    }""")
    nine = ["9 lb roast (Rib): <i>x</i>", "9 lb roast: <i>x</i>"]
    one = ["Rib 1 (Rib): <i>x</i>", "Rib 1: <i>x</i>"]
    assert got["out"] == ["Rib: <i>x</i>", "<i>x</i>", *one, *one, *nine, *nine]
    assert got["labels"] == ["Rib 1", "Rib 2", "Xmas", "", "", "5 rib roast"]
    assert all("<b>1" not in h and "<i>" not in h and "&lt;b&gt;1" in h for h in got["html"]), got["html"]
    assert not problems, problems
    page.close()


def _overdue(post, cook_id, hours=9):
    """In the oven for hours with nothing typed: the model alone says that the pull is due, and the alarm asks for a check."""
    t = (datetime.now().astimezone() - timedelta(hours=hours)).isoformat()
    assert post(f"/api/cooks/{cook_id}/command", {"cmd": "in", "args": {"setpoint_f": 250}, "t": t})["ok"]


CHECK = "Check center with a thermometer and enter reading. No meat reading for"


@pytest.mark.scenario(173, 177)
@pytest.mark.parametrize("page_name", ["", "phone.html"])
def test_an_answered_check_leaves_the_page_and_stops_sounding(browser, live, page_name):   # #195
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": []})["cook_id"]
    b = post("/api/cook", {**LOIN, "probes": []})["cook_id"]
    page, problems = _live_page(browser)
    page.goto(f"{base}/{page_name}?cook={a}&key={LIVE_KEY}")
    _until(page, "import('/js/state.js').then(s => s.store.view.conn === 'live')", "the page did not connect", timeout=60)
    page.evaluate("import('/js/alerts.js').then(a => a.soundApi.set(true))")
    _overdue(post, a)
    _overdue(post, b)
    _wait_alarm(page, "document.querySelectorAll('.banner-alarm').length === 2", "the alarm did not show")
    assert CHECK in page.inner_text("#alarm")
    for cook, left in ((a, "Top loin"), (b, None)):   # this page's cook, then the other one
        assert post(f"/api/cooks/{cook}/command", {"cmd": "reading", "args": {"probe": "m", "temp_f": 60}})["ok"]
        n = 1 if left else 0
        page.wait_for_function(f"document.querySelectorAll('.banner-alarm').length === {n}", timeout=20000)
        if left:
            assert left in page.inner_text(".banner-alarm")   # the other cook's alarm still holds
        assert page.evaluate("import('/js/alerts.js').then(a => a.isSounding())") is bool(left)
    page.wait_for_function(f"!document.querySelector('#alarm').textContent.includes('{CHECK}')")
    assert not problems, problems
    page.close()


@pytest.mark.scenario(173)
def test_a_check_replaced_by_the_real_alarm_and_silence_reach_the_server(browser, live):   # #196
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": []})["cook_id"]
    page, problems = _live_page(browser)
    page.goto(f"{base}/?cook={a}&key={LIVE_KEY}")
    _until(page, "import('/js/state.js').then(s => s.store.view.conn === 'live')", "the page did not connect", timeout=60)
    _overdue(post, a)
    _wait_alarm(page, "!!document.querySelector('.banner-alarm')", "no alarm")
    assert post("/api/command", {"cmd": "reading", "args": {"probe": "m", "temp_f": 150}})["ok"]
    _wait_alarm(page, "document.querySelector('.banner-alarm')?.textContent.includes('Pull roast now')", "no pull alarm")
    s = hub.find(a)
    alarm = s.pull_alarms["pull-now"].id
    pull_cards = "[...document.querySelectorAll('.alarmcard b')].map(b => b.textContent).filter(t => /Pull roast now/.test(t))"
    s.notice("Pull roast now. 157 F", "alarm", pull_alarm=alarm)   # as the server repeats it
    _wait_alarm(page, f"{pull_cards}.some(t => t.includes('157'))", "no repeated pull alarm")
    assert len(page.evaluate(pull_cards)) == 1                             # the older reading is gone
    page.locator(".banner-alarm button", has_text="SILENCE").click()
    for _ in range(600):   # 60 s, as in _wait_alarm: the click goes through the same slow page
        if s.pull_alarms["pull-now"].silenced:
            break
        page.wait_for_timeout(100)
    assert s.pull_alarms["pull-now"].silenced                              # so no screen gets the repeats
    assert not problems, problems
    page.close()


def test_an_answered_check_leaves_the_same_cooks_other_alarm_sounding(browser, live):
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": []})["cook_id"]
    page, problems = _live_page(browser)
    page.goto(f"{base}/?cook={a}&key={LIVE_KEY}")
    page.wait_for_function("document.querySelector('#mission').textContent.includes(',')")   # connected
    page.evaluate("import('/js/alerts.js').then(a => a.soundApi.set(true))")
    _overdue(post, a)
    _wait_alarm(page, f"document.querySelector('.banner-alarm')?.textContent.includes('{CHECK}')", "the alarm did not show")
    hub.notice("Take meat probe out, put roast in oven, and mark the sear.", "alarm", a)
    _wait_alarm(page, "document.querySelector('.banner-alarm')?.textContent.includes('Take meat probe out, put roast in oven, and mark the sear.')", "the alarm did not show")
    assert post(f"/api/cooks/{a}/command", {"cmd": "reading", "args": {"probe": "m", "temp_f": 60}})["ok"]
    page.wait_for_function(f"!document.querySelector('#alarm').textContent.includes('{CHECK}')", timeout=20000)
    assert "Take meat probe out, put roast in oven, and mark the sear." in page.inner_text(".banner-alarm")
    assert page.evaluate("import('/js/alerts.js').then(a => a.isSounding())") is True
    assert not problems, problems
    page.close()


def _sear_overdue(post, cook_id):
    """Seared long enough ago that "Sear time is up" is due now."""
    now = datetime.now().astimezone()
    for name, ago in (("in", 240), ("pull", 90), ("sear", 50)):
        assert post(f"/api/cooks/{cook_id}/command", {"cmd": name, "args": {}, "t": (now - timedelta(minutes=ago)).isoformat()})["ok"]


SOUNDING = "import('/js/alerts.js').then(a => a.isSounding())"


@pytest.mark.parametrize("page_name", ["", "phone.html"])
def test_done_takes_the_sear_alarm_down_and_leaves_the_other_cooks(browser, live, page_name):   # #242
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": []})["cook_id"]
    b = post("/api/cook", {**RIB, "probes": []})["cook_id"]
    page, problems = _live_page(browser)
    page.goto(f"{base}/{page_name}?cook={a}&key={LIVE_KEY}")
    _until(page, "import('/js/state.js').then(s => s.store.view.conn === 'live')", "the page did not connect", timeout=60)
    page.evaluate("import('/js/alerts.js').then(a => a.soundApi.set(true))")
    sear_cards = "(document.querySelector('#alarm').textContent.match(/Sear time is up/g) || []).length"
    for cook in (a, b):
        _sear_overdue(post, cook)
    _wait_alarm(page, f"document.querySelectorAll('.banner-alarm').length === 2 && {sear_cards} === 2", "the alarm did not show")
    for cook, left in ((a, 1), (b, 0)):   # this page's cook, then the other one
        assert post(f"/api/cooks/{cook}/command", {"cmd": "done", "args": {}})["ok"]
        page.wait_for_function(f"document.querySelectorAll('.banner-alarm').length === {left} && {sear_cards} === {left}", timeout=20000)
        assert page.evaluate(SOUNDING) is bool(left)
        if left:
            assert page.locator(".banner-alarm a.othercook, .banner-alarm", has_text="Sear time is up").count() == 1
    assert post(f"/api/cooks/{a}/command", {"cmd": "undo", "args": {}})["ok"]          # not done after all
    _wait_alarm(page, f"document.querySelectorAll('.banner-alarm').length === 1 && {sear_cards} === 1", "the alarm did not come back")
    assert page.evaluate(SOUNDING) is True
    assert not problems, problems
    page.close()


def test_the_pull_takes_its_warnings_down_and_no_other(browser, live):   # #244
    from roastcmd.models import ProbeRole, Reading
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": []})["cook_id"]
    b = post("/api/cook", {**LOIN, "probes": []})["cook_id"]
    page, problems = _live_page(browser)
    page.goto(f"{base}/?cook={a}&key={LIVE_KEY}")
    _until(page, "import('/js/state.js').then(s => s.store.view.conn === 'live')", "the page did not connect", timeout=60)
    for cook in (a, b):
        t = (datetime.now().astimezone() - timedelta(minutes=30)).isoformat()
        assert post(f"/api/cooks/{cook}/command", {"cmd": "in", "args": {"setpoint_f": 250}, "t": t})["ok"]
        s = hub.find(cook)
        s.ingest_reading(Reading(datetime.now().astimezone(), "tp08s-1", ProbeRole.MEAT, 50.0, "rtl_433"))   # so "no meat reading" (#584) stays out of the count
        s.steps_up |= {"pull-soon"}                       # as predict() raises them
        for left in ((15, 5) if cook == a else (15,)):
            s.notice(f"About {left} min to the pull", "warn", step_alert="pull-soon")
    hub.notice("tp08s-1 silent for 3 min", "warn", a)     # still true after the pull
    page.wait_for_function("document.querySelector('.banner-more')?.textContent === '+2 more'", timeout=20000)
    page.click(".banner-more")
    assert page.locator(".banner-warn").count() == 4
    assert post(f"/api/cooks/{a}/command", {"cmd": "pull", "args": {}})["ok"]
    page.wait_for_function("document.querySelectorAll('.banner-warn').length === 2", timeout=20000)
    left = page.inner_text(".banners")
    assert "silent for 3 min" in left and "Top loin, low and slow: About 15 min" in left
    assert not problems, problems
    page.close()


@pytest.mark.parametrize("silenced", [False, True])
def test_an_alarm_that_still_holds_returns_after_a_corrected_mark(browser, live, silenced):
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": []})["cook_id"]
    page, problems = _live_page(browser)
    page.goto(f"{base}/?cook={a}&key={LIVE_KEY}")
    _until(page, "import('/js/state.js').then(s => s.store.view.conn === 'live')", "the page did not connect", timeout=60)
    now = datetime.now().astimezone()

    def mark(cmd, ago=None):
        t = {} if ago is None else {"t": (now - timedelta(minutes=ago)).isoformat()}
        assert post(f"/api/cooks/{a}/command", {"cmd": cmd, "args": {}, **t})["ok"]

    def banner(text):
        _wait_alarm(page, "t => document.querySelector('.banner-alarm')?.textContent.includes(t)", "the alarm did not show", text)
    mark("in", 240)
    mark("pull", 90)
    banner("Heat oven to")
    mark("sear", 50)
    banner("Sear time is up")
    if silenced:
        page.locator(".banner-alarm button", has_text="SILENCE").click()
    mark("undo")
    banner("Heat oven to")                    # one banner per cook: this one takes its place
    mark("sear", 51)                                      # corrected to earlier: the sear time is still up
    if silenced:
        page.wait_for_function("!document.querySelector('.banner-alarm')", timeout=20000)
        page.wait_for_timeout(1500)
        assert page.locator(".banner-alarm").count() == 0
    else:
        banner("Sear time is up")
    assert page.evaluate(SOUNDING) is not silenced
    assert "Sear time is up" in page.inner_text("#alarm") and "Heat oven to" not in page.inner_text("#alarm")
    mark("done")
    page.wait_for_function("!document.querySelector('.banner-alarm') && !document.querySelector('#alarm').textContent", timeout=20000)
    page.wait_for_timeout(1000)
    assert page.locator(".banner-alarm").count() == 0 and page.evaluate(SOUNDING) is False
    assert not problems, problems
    page.close()


@pytest.mark.parametrize("own", [True, False], ids=["its own cook", "the other cook"])
def test_a_page_that_missed_the_end_of_an_alarm_catches_up(browser, live, own):
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": []})["cook_id"]
    b = post("/api/cook", {**RIB, "probes": []})["cook_id"]
    page, problems = _live_page(browser)
    page.add_init_script("const W = WebSocket; window.WebSocket = class extends W { constructor(...a) { super(...a); window.__ws = this; } }")
    page.goto(f"{base}/?cook={a if own else b}&key={LIVE_KEY}")
    _until(page, "import('/js/state.js').then(s => s.store.view.conn === 'live')", "the page did not connect", timeout=60)
    _sear_overdue(post, a)
    _wait_alarm(page, "!!document.querySelector('.banner-alarm')", "the alarm did not show")
    page.evaluate("window.__ws.onmessage = null")         # the network is gone, and the page does not know yet
    assert post(f"/api/cooks/{a}/command", {"cmd": "done", "args": {}})["ok"]
    page.wait_for_timeout(1500)
    assert page.locator(".banner-alarm").count() == 1
    page.evaluate("window.__ws.close()")                  # it reconnects
    page.wait_for_function("!document.querySelector('.banner-alarm')", timeout=20000)
    assert page.evaluate(SOUNDING) is False
    assert not problems, problems
    page.close()


def _late_page(browser, url):
    """A page that counts the sounds it plays, with its sound unlocked by a tap."""
    ctx = browser.new_context(viewport={"width": 1512, "height": 860}, timezone_id="America/Los_Angeles")
    page = ctx.new_page()
    problems: list[str] = []
    page.on("pageerror", lambda e: problems.append(f"script error: {e}"))
    page.add_init_script("""const W = WebSocket; window.WebSocket = class extends W { constructor(...a) { super(...a); window.__ws = this; } };
      window.__tones = 0;
      for (const C of [OscillatorNode, AudioBufferSourceNode]) { const s = C.prototype.start; C.prototype.start = function (...a) { window.__tones++; return s.apply(this, a); }; }""")
    page.goto(url)
    _until(page, "import('/js/state.js').then(s => s.store.view.conn === 'live' && !!s.store.view.state)", "the page did not connect", timeout=60)
    return page, problems


@pytest.mark.parametrize("page_name", ["", "phone.html"])
def test_a_page_opened_after_a_resume_shows_its_probe_note(browser, live, page_name):   # #470
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": ["rib-1", "air-a"]})["cook_id"]
    b = post("/api/cook", {**LOIN, "probes": ["loin-1", "air-b"]})["cook_id"]
    assert post("/api/probes/assign", {"probe_id": "rib-1", "cook_id": b, "action": "move"})["ok"]
    assert post(f"/api/cooks/{a}/close", {})["ok"]
    assert post("/api/cook/resume", {"cook_id": a})["ok"]
    time.sleep(1)                                         # the server has sent its notices, to no page
    page, problems = _late_page(browser, f"{base}/{page_name}?cook={a}")   # view-only
    note = page.locator(".banner-warn", has_text="Rib center is in cook")
    note.wait_for(timeout=10000)
    assert note.count() == 1
    page.reload()
    note.wait_for(timeout=10000)                          # not dismissed: still there after a reload
    note.locator("button", has_text="Dismiss").click()
    page.reload()
    _until(page, "import('/js/state.js').then(s => s.store.view.notices.length > 0)", "no notice came")
    page.wait_for_timeout(500)
    assert note.count() == 0
    assert not problems, problems
    page.context.close()


def test_a_warning_from_before_the_page_makes_no_sound_and_no_second_banner(browser, live):   # #470
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": []})["cook_id"]
    hub.notice("Check the drip pan", "warn", a)
    time.sleep(0.6)
    page, problems = _late_page(browser, f"{base}/?cook={a}")
    page.locator(".banner-warn", has_text="drip pan").wait_for(timeout=10000)
    assert page.evaluate("import('/js/alerts.js').then(a => { a.soundApi.set(true); })") is None
    page.mouse.click(5, 5)
    _until(page, "import('/js/alerts.js').then(a => a.soundApi.isOn())", "the sound is not on")
    page.wait_for_timeout(500)                            # the test chime of switching the sound on
    page.evaluate("window.__ws.onmessage = null")         # the network is gone, and a warning comes meanwhile
    hub.notice("Check the foil", "warn", a)
    page.wait_for_timeout(600)
    tones = page.evaluate("window.__tones")
    page.evaluate("window.__ws.close()")                  # it reconnects
    page.locator(".banner-warn", has_text="foil").wait_for(timeout=10000)
    page.wait_for_timeout(500)
    assert page.locator(".banner-warn", has_text="drip pan").count() == 1 and page.locator(".banner-more").count() == 0
    assert page.evaluate("window.__tones") == tones
    hub.notice("Check the rack", "warn", a)               # a new one still sounds
    page.wait_for_function("t => window.__tones > t", arg=tones, timeout=10000)
    assert not problems, problems
    page.context.close()


def test_a_quiet_probe_warning_goes_from_an_open_page_when_the_probe_is_back(browser, live):   # #560
    from roastcmd.models import ProbeRole, Reading
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": ["rib-1", "air-a"]})["cook_id"]
    s = hub.find(a)
    s.expect_probes({"rib-1": "meat"}, {}, s.now() - timedelta(minutes=30))
    s.check_probes()
    page, problems = _live_page(browser)
    page.goto(f"{base}/?cook={a}")
    page.locator(".banner-warn", has_text="plug, distance, and batteries").wait_for(timeout=10000)
    s.ingest_reading(Reading(t=s.now(), probe_id="rib-1", role=ProbeRole.MEAT, temp_f=60, source="rtl_433"))
    page.locator(".banner-warn", has_text="plug, distance, and batteries").wait_for(state="detached", timeout=10000)
    assert not problems, problems
    page.close()


def test_a_quiet_probe_warning_that_ends_leaves_another_warning_with_the_same_id(browser, live):   # #560
    import itertools
    from roastcmd.models import ProbeRole, Reading
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": ["rib-1", "air-a"]})["cook_id"]
    s = hub.find(a)
    s.notice("Check the drip pan", "warn")   # n1
    page, problems = _live_page(browser)
    page.goto(f"{base}/?cook={a}")
    page.locator(".banner-warn", has_text="Check the drip pan").wait_for(timeout=10000)
    s._ids = itertools.count(1)   # a server restart: the next warning is n1 again
    s.expect_probes({"rib-1": "meat"}, {}, s.now() - timedelta(minutes=30))
    s.check_probes()
    page.locator(".banner-warn", has_text="plug, distance, and batteries").wait_for(timeout=10000)
    s.ingest_reading(Reading(t=s.now(), probe_id="rib-1", role=ProbeRole.MEAT, temp_f=60, source="rtl_433"))
    page.locator(".banner-warn", has_text="plug, distance, and batteries").wait_for(state="detached", timeout=10000)
    assert page.locator(".banner-warn", has_text="Check the drip pan").count() == 1
    assert not problems, problems
    page.close()


def test_a_page_that_was_away_loses_the_quiet_probe_warning_when_it_reconnects(browser, live):   # #560
    from roastcmd.models import ProbeRole, Reading
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": ["rib-1", "air-a"]})["cook_id"]
    s = hub.find(a)
    s.expect_probes({"rib-1": "meat"}, {}, s.now() - timedelta(minutes=30))
    s.check_probes()
    page, problems = _live_page(browser)
    page.add_init_script("const W = WebSocket; window.WebSocket = class extends W { constructor(...a) { super(...a); window.__ws = this; } }")
    page.goto(f"{base}/?cook={a}")
    page.locator(".banner-warn", has_text="plug, distance, and batteries").wait_for(timeout=10000)
    page.evaluate("window.__ws.onmessage = null")         # the phone slept: the page hears nothing
    s.ingest_reading(Reading(t=s.now(), probe_id="rib-1", role=ProbeRole.MEAT, temp_f=60, source="rtl_433"))
    page.wait_for_timeout(1500)
    page.evaluate("window.__ws.close()")                  # it reconnects
    page.locator(".banner-warn", has_text="plug, distance, and batteries").wait_for(state="detached", timeout=15000)
    assert not problems, problems
    page.close()


def test_a_warning_from_before_the_page_stays_for_the_time_that_is_left(browser, live):   # #470
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": []})["cook_id"]
    hub.notice("Check the drip pan", "warn", a)
    time.sleep(0.6)
    with hub._mx:
        hub._recent = [(at - (15 * 60 - 8), n) for at, n in hub._recent]
    page, problems = _late_page(browser, f"{base}/?cook={a}")
    note = page.locator(".banner-warn", has_text="drip pan")
    note.wait_for(timeout=7000)
    note.wait_for(state="detached", timeout=15000)
    assert not problems, problems
    page.context.close()


def test_a_view_only_screen_silences_only_itself(browser, live):
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": []})["cook_id"]
    pages = []
    for _ in range(2):                                    # two screens, each with its own storage and no control key
        page, problems = _live_page(browser)
        page.goto(f"{base}/phone.html?cook={a}")
        page.wait_for_function("document.querySelector('#cookName').textContent !== ''")   # connected
        pages.append((page, problems))
    (one, _), (two, _) = pages
    sent = []
    one.on("request", lambda r: sent.append(r.url) if r.method == "POST" else None)
    _overdue(post, a)
    for page, _ in pages:
        _wait_alarm(page, "!!document.querySelector('.banner-alarm')", "the alarm did not show")
    one.locator(".banner-alarm button", has_text="SILENCE").click()
    s = hub.find(a)
    s.notice("Is the roast still in?", "alarm", pull_alarm=s.pull_alarms["check"].id)   # as the server repeats it
    _wait_alarm(two, "document.querySelector('.banner-alarm')?.textContent.includes('Is the roast still in?')", "the alarm did not show")
    _wait_alarm(one, "document.querySelector('#alarm').textContent.includes('Is the roast still in?')", "the alarm did not show")
    assert one.locator(".banner-alarm").count() == 0
    assert not s.pull_alarms["check"].silenced and not sent
    for page, problems in pages:
        assert not problems, problems
        page.close()


def _two_screens(browser, base, cook, names=("", "phone.html"), key=True):
    """Two screens on one cook, each with its own storage, connected and with sound on. With the 2D roast: with no
    graphics card (CI) drawing the 3D one can freeze a page for 10 s, longer than these tests wait."""
    out = []
    for name in names:
        page, problems = _live_page(browser)
        page.route("**/roast3d/roast3d.js", lambda route: route.abort())
        page.add_init_script("const W = WebSocket; window.WebSocket = class extends W { constructor(...a) { super(...a); window.__ws = this; } }")
        q = "&".join(([f"cook={cook}"] if cook else []) + ([f"key={LIVE_KEY}"] if key else []))
        page.goto(f"{base}/{name}?{q}")
        _until(page, "import('/js/state.js').then(s => s.store.view.conn === 'live' && !!s.store.view.state)", "the page did not connect", timeout=60)
        page.evaluate("import('/js/alerts.js').then(a => a.soundApi.set(true))")
        out.append((page, problems))
    return out


def _close(screens):
    for page, problems in screens:
        assert not problems, problems
        page.close()


def _wait_alarm(page, js, what, arg=None):
    """60 s: on a loaded machine with no graphics card (as in CI) the dashboard showed an alarm up to 30 s late (#624). Shorter than the server's repeat of a pull
    alarm (alerts.PULL_REPEAT_MIN), so a lost alarm still fails. Then the page's own banners and notices say which it was."""
    try:
        page.wait_for_function(js, arg=arg, timeout=60000)
    except PWTimeout:
        try:   # not evaluate(): it has no time limit if the page is stuck. A promise itself counts as true, so wait for what it leaves behind
            seen = page.wait_for_function("""window.__seen || (import('/js/state.js').then(s => { window.__seen = {
                banners: [...document.querySelectorAll('.banners')].map(b => b.innerText),
                notices: s.store.view.notices.map(n => [n.level, n.cook_id, n.text]) }; }), null)""", timeout=10000).json_value()
            seen = f"banners: {seen['banners']}\nnotices: {seen['notices']}"
        except PWTimeout:
            seen = "the page did not answer for 10 s more, so its banners and notices are not known"
        raise AssertionError(f"{what} within 60 s on {page.url.split('?')[0]}\n{seen}") from None


def _rings(page, text):
    _wait_alarm(page, "t => [...document.querySelectorAll('.banner-alarm')].some(b => b.textContent.includes(t))", f"no alarm with {text!r}", text)
    assert page.evaluate(SOUNDING) is True


def _quiet(page):
    _wait_alarm(page, "!document.querySelector('.banner-alarm')", "an alarm did not go away")
    assert page.evaluate(SOUNDING) is False


def _press_silence(page, text=""):
    page.locator(".banner-alarm", has_text=text).locator("button", has_text="SILENCE").click()


def _until(page, js, what, arg=None, timeout=20):
    """Wait until js is true, also when it gives a promise, as import() does: wait_for_function takes the promise itself
    for true and does not wait."""
    end = time.monotonic() + timeout
    while not page.evaluate(js, arg):
        assert time.monotonic() < end, what
        page.wait_for_timeout(50)


def _shows(page, temp, width=None):
    """The page has this as its newest center temperature (None: it has none), on the roast, and the phone in its bar and chart."""
    _until(page, """([temp, width]) => import('/js/state.js').then(s => {
        const v = s.store.view, r = Object.values(v.series).flat(), last = r[r.length - 1], phone = document.querySelector('#core');
        if (temp == null ? r.length || v.lastReadingAt : !last || last[1] !== temp || v.lastReadingAt !== last[0]) return false;
        const text = phone ? phone.textContent : document.querySelector('#roastSvg').textContent;
        if (temp == null ? /\\d\\.\\d°/.test(text) : !text.includes(temp.toFixed(1))) return false;
        if (!phone) return true;
        const chart = document.querySelector('#csvg').textContent;
        return document.querySelector('#coreM').style.width === width
            && (temp == null ? !chart.includes('Now') : chart.includes('Now ' + temp.toFixed(1)));
    })""", f"the page does not show {temp}", [temp, width])


@pytest.mark.parametrize("before, width", [(60, "27.5%"), (None, "0%")])
def test_undo_of_a_typed_reading_takes_it_off_every_open_page(browser, live, before, width):   # #649
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": []})["cook_id"]
    b = post("/api/cook", {**LOIN, "probes": []})["cook_id"]
    say = lambda cook, cmd, **args: post(f"/api/cooks/{cook}/command", {"cmd": cmd, "args": args})   # noqa: E731
    say(a, "in")
    say(b, "in")
    say(b, "reading", probe="m", temp_f=71)
    if before:
        say(a, "reading", probe="m", temp_f=before)
    screens = _two_screens(browser, base, a, names=("", "phone.html", ""))
    other = _two_screens(browser, base, b, names=("phone.html",))
    for page, _ in screens:
        page.evaluate("window.__same = true")   # gone after a reload
    say(a, "reading", probe="m", temp_f=160)
    for page, _ in screens:
        _shows(page, 160, "100%")
    assert say(a, "undo")["message"].startswith("removed reading")
    for page, _ in screens:
        _shows(page, before, width)
        # nowhere else either: the other texts, the alarm it raised, and the labels drawn in the charts ("160°" is on an axis)
        page.wait_for_function("""!/160(\\.0| ?°?F)/.test(document.body.innerText + [...document.querySelectorAll('svg text')].map(t => t.textContent).join(' '))""",
                               timeout=20000)
        assert page.evaluate("window.__same") is True
    # a phase can be undone as before, and keeps the readings; the next reading shows
    say(a, "reading", probe="m", temp_f=64)
    say(a, "pull")
    for page, _ in screens:
        _until(page, "import('/js/state.js').then(s => s.store.view.state.phase === 'rest')", "the page is not in rest")
    say(a, "undo")
    for page, _ in screens:
        _until(page, "import('/js/state.js').then(s => s.store.view.state.phase === 'low_roast')", "the page is not in low_roast")
        _shows(page, 64, "32.5%")
        assert page.evaluate("import('/js/state.js').then(s => Object.values(s.store.view.series).flat().map(r => r[1]))") == ([before] if before else []) + [64]
    assert "71.0" in other[0][0].inner_text("#core")
    _close(screens + other)


def test_an_undo_does_not_make_old_readings_look_new(browser, live):   # #649
    from roastcmd.models import Phase, ProbeRole, Reading
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": []})["cook_id"]
    s = hub.find(a)
    now = s.now()
    s.add_event(Phase.LOW_ROAST, now - timedelta(minutes=30))
    s.ingest_reading(Reading(now - timedelta(minutes=10), "rib-1", ProbeRole.MEAT, 60, "sim"))
    (page, problems), = _two_screens(browser, base, a, names=("",))
    stale = "document.querySelector('#ann').textContent.includes('DATA STALE')"
    post(f"/api/cooks/{a}/command", {"cmd": "reading", "args": {"probe": "m", "temp_f": 160}})
    _shows(page, 160)
    assert not page.evaluate(stale)
    post(f"/api/cooks/{a}/command", {"cmd": "undo", "args": {}})
    _shows(page, 60)
    page.wait_for_function(stale, timeout=20000)
    assert page.evaluate("import('/js/state.js').then(s => Date.now() - s.store.view.lastReadingRx)") > 9 * 60000
    _close([(page, problems)])


def test_silence_stops_a_step_alarm_on_every_screen(browser, live):   # #487
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": []})["cook_id"]
    screens = _two_screens(browser, base, a)
    (one, _), (two, _) = screens
    _sear_overdue(post, a)
    for page, _ in screens:
        _rings(page, "Sear time is up")
    _press_silence(one)
    _quiet(one)
    _quiet(two)
    s = hub.find(a)
    assert "sear-out" in s.steps_up and s.eng.phase_at(s.now()).value == "sear"     # heard, not done
    for page, _ in screens:
        assert "Sear time is up" in page.inner_text("#alarm")                       # and still on the page
    assert any("Sear time is up" in n["text"] for n in one.evaluate("fetch('/api/notices').then(r => r.json())")["cooks"])
    s.notice("Take roast out now. Sear time is up.", "alarm", step_alert="sear-out")   # raised again: it sounds again
    for page, _ in screens:
        _rings(page, "Sear time is up")
    _close(screens)


def test_silence_stops_a_pull_alarm_that_is_ringing_on_another_screen(browser, live):   # #487
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": []})["cook_id"]
    screens = _two_screens(browser, base, a)
    (one, _), (two, _) = screens
    _overdue(post, a)
    for page, _ in screens:
        _rings(page, CHECK)
    s = hub.find(a)
    alarm = s.pull_alarms["check"]
    _press_silence(two)
    _quiet(two)
    _quiet(one)
    assert alarm.silenced
    s.notice("Is the roast still in?", "alarm", pull_alarm=alarm.id)                # a repeat already on its way
    for page, _ in screens:
        _wait_alarm(page, "document.querySelector('#alarm').textContent.includes('Is the roast still in?')", "the alarm did not show")
        assert page.locator(".banner-alarm").count() == 0
    with s.lock:   # a new alarm, known to the server too: its next State takes down one that it does not know
        s.pull_alarms["check"] = replace(alarm, id="another", silenced=False)
    s.notice("Pull roast now", "alarm", pull_alarm="another")
    for page, _ in screens:
        _rings(page, "Pull roast now")
    _close(screens)


@pytest.mark.parametrize("cooks", [0, 2])
def test_silence_stops_an_alarm_of_no_cook_and_leaves_a_cooks_own(browser, live, cooks):   # #487
    base, hub, post = live
    ids = [post("/api/cook", {**x, "probes": []})["cook_id"] for x in (RIB, LOIN)[:cooks]]
    screens = _two_screens(browser, base, ids[0] if ids else None, names=("", ""))
    (one, _), (two, _) = screens
    hub._radio_notice("Radio has stopped", "alarm")
    for cid, text in zip(ids, ("First cook's alarm", "Second cook's alarm")):
        hub.notice(text, "alarm", cid)
    for page, _ in screens:
        _wait_alarm(page, f"document.querySelectorAll('.banner-alarm, .banner-more').length === {3 if cooks else 1}", "the alarm did not show")
        if cooks:
            page.click(".banner-more")   # two show at once: the radio's, the oldest, is in the full list
        _rings(page, "Radio has stopped")
    _press_silence(one, "Radio has stopped")
    for page, _ in screens:
        page.wait_for_function(f"document.querySelectorAll('.banner-alarm').length === {cooks}", timeout=10000)
        assert "Radio has stopped" not in page.inner_text(".banners")
        assert page.evaluate(SOUNDING) is bool(cooks)
    if cooks:
        _press_silence(two, "Second cook's alarm")
        one.wait_for_function("document.querySelectorAll('.banner-alarm').length === 1", timeout=10000)
        _rings(one, "First cook's alarm")
    _close(screens)


def test_an_old_pages_silence_leaves_a_newer_alarm(browser, live):   # #487
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": []})["cook_id"]
    screens = _two_screens(browser, base, a)
    (one, _), (two, _) = screens
    hub.notice("Older alarm", "alarm", a)
    for page, _ in screens:
        _rings(page, "Older alarm")
    one.evaluate("window.__ws.onmessage = null")           # its connection hangs
    hub.notice("Newer alarm", "alarm", a)
    _rings(two, "Newer alarm")
    _press_silence(one)
    _quiet(one)
    two.wait_for_timeout(1500)
    _rings(two, "Newer alarm")
    _close(screens)


def test_a_page_that_was_away_hears_of_the_silence_when_it_reconnects(browser, live):   # #487
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": []})["cook_id"]
    screens = _two_screens(browser, base, a)
    (one, _), (two, _) = screens
    hub.notice("Check the oven", "alarm", a)
    for page, _ in screens:
        _rings(page, "Check the oven")
    two.evaluate("window.__ws.onmessage = null")
    _press_silence(one)
    two.wait_for_timeout(1000)
    _rings(two, "Check the oven")
    two.evaluate("window.__ws.close()")                    # it reconnects
    _quiet(two)
    _close(screens)


def test_a_view_only_screen_hears_a_silence_and_sends_none(browser, live):   # #487
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": []})["cook_id"]
    control, view = _two_screens(browser, base, a, names=("",)), _two_screens(browser, base, a, names=("phone.html",), key=False)
    (one, _), (two, _) = control[0], view[0]
    sent = []
    two.on("request", lambda r: sent.append(r.url) if r.method == "POST" else None)
    for text, press, other in (("First", two, one), ("Second", one, two)):
        hub.notice(text, "alarm", a)
        for page in (one, two):
            _rings(page, text)
        _press_silence(press)
        _quiet(press)
        if other is one:
            one.wait_for_timeout(1000)
            _rings(one, text)
        else:
            _quiet(two)
    assert not sent
    _close(control + view)


def _ask_relink(hub, new="4000", old="3508", pid="air-a", model="Thermopro-TP11"):
    """The radio asks about a new transmitter, as it does after a battery change."""
    from collections import deque

    from roastcmd.ingest.rtl433 import RelinkProposal
    detail = {"probe_ids": [pid], "last_f": {pid: 240.0}, "new_f": {pid: 241.0}}
    rl = hub.radio.relinker
    with rl.lock:
        rl.proposals[(model, new)] = RelinkProposal(model, old, new, detail, deque())
        rl.on_propose(model, old, new, detail)


def _answer(page, label, new="4000"):
    page.locator(f"#alarm .relink-btn[data-new='{new}'], #relinkQ .relink-btn[data-new='{new}']", has_text=label).click()


@pytest.mark.parametrize("label, first", [("Accept", ""), ("Not mine", "phone.html"), ("Accept", "cooks.html")])
def test_an_answered_relink_question_stops_only_its_own_alarms(browser, live, label, first):   # #507
    """A shared probe: each cook has its own notice of the question. One answer ends both, on every screen."""
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": ["rib-1", "air-a"]})["cook_id"]
    b = post("/api/cook", {**LOIN, "probes": ["loin-1", "air-a"], "share": ["air-a"]})["cook_id"]
    screens = _two_screens(browser, base, a, names=(first if first != "cooks.html" else "",)) + _two_screens(browser, base, b, names=("phone.html",))
    one, two = screens[0][0], screens[1][0]
    asker = one
    if first == "cooks.html":   # the overview has the buttons too, and no alarms of its own
        asker, problems = _live_page(browser)
        asker.goto(f"{base}/cooks.html?key={LIVE_KEY}")
        screens.append((asker, problems))
    _overdue(post, a)
    for page in (one, two):
        _rings(page, CHECK)
    _ask_relink(hub)                                       # takes that alarm's place on the first cook's banner
    for page in (one, two):
        _wait_alarm(page, "[...document.querySelectorAll('.banner-alarm')].filter(b => b.textContent.includes('transmitter 4000')).length === 2", "not two alarms with 'transmitter 4000'")
    _answer(asker, label)
    for page in (one, two):
        _rings(page, CHECK)                                # nobody answered this one: back, with its sound
        _wait_alarm(page, "document.querySelectorAll('.banner-alarm').length === 1", "not one alarm left")
        assert "transmitter 4000" not in page.inner_text(".banners")
    _press_silence(two)
    for page in (one, two):
        _quiet(page)
    _ask_relink(hub, new="4001", old="4000" if label == "Accept" else "3508")   # a later question rings
    for page in (one, two):
        _rings(page, "transmitter 4001")
    _answer(asker, label, new="4001")
    for page in (one, two):
        _quiet(page)
        page.wait_for_timeout(1000)
        assert page.locator(".banner-alarm").count() == 0  # the pull alarm was silenced: it stays quiet
    _close(screens)


def test_a_relink_answer_leaves_another_open_question_and_a_refused_one_stops_nothing(browser, live):   # #507
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": ["rib-1", "air-a"]})["cook_id"]
    screens = _two_screens(browser, base, a)
    (one, _), (two, _) = screens
    _ask_relink(hub, new="3001")
    for page, _ in screens:
        _rings(page, "transmitter 3001")
    _ask_relink(hub, new="3002")
    for page, _ in screens:
        _rings(page, "transmitter 3002")
    _answer(one, "Not mine", new="3001")
    one.wait_for_function("!document.querySelector(\".relink-btn[data-new='3001']\")", timeout=10000)
    for page, _ in screens:
        page.wait_for_timeout(1000)
        _rings(page, "transmitter 3002")
    hub.radio.relinker.proposals.clear()                   # its old id came back: the answer is refused
    with one.expect_response("**/api/radio/relink") as r:
        _answer(one, "Accept", new="3002")
    assert r.value.status == 404
    for page, _ in screens:
        page.wait_for_timeout(1000)
        _rings(page, "transmitter 3002")
    _close(screens)


def test_a_page_that_was_away_hears_of_the_relink_answer_when_it_reconnects(browser, live):   # #507
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": ["rib-1", "air-a"]})["cook_id"]
    screens = _two_screens(browser, base, a)
    (one, _), (two, _) = screens
    _sear_overdue(post, a)
    for page, _ in screens:
        _rings(page, "Sear time is up")
    _ask_relink(hub)
    for page, _ in screens:
        _rings(page, "transmitter 4000")
    two.evaluate("window.__ws.onmessage = null")
    _ask_relink(hub)                                       # asked again: only the first screen has the newer notice
    one.wait_for_timeout(1000)
    _answer(one, "Accept")
    _rings(one, "Sear time is up")
    _rings(two, "transmitter 4000")
    two.evaluate("window.__ws.close()")                    # it reconnects
    _rings(two, "Sear time is up")
    assert "transmitter 4000" not in two.inner_text(".banners")
    _close(screens)


def test_the_overview_says_that_a_pull_is_due(browser, live):   # #195
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": []})["cook_id"]
    page, problems = _live_page(browser)
    _overdue(post, a)
    page.goto(f"{base}/cooks.html?key={LIVE_KEY}")
    page.wait_for_function("document.querySelector('article.card')?.textContent.includes('Due now')", timeout=20000)
    card = page.inner_text("article.card")
    assert "since" in card and "(estimated)" in card and "Past the pull by an estimated" in card
    assert not problems, problems
    page.close()


def test_setup_picks_this_cooks_probes(browser, live):
    base, hub, post = live
    page, problems = _live_page(browser, 1280, 1000)
    dialogs = _no_dialogs(page)
    bodies: list[dict] = []
    page.on("request", lambda r: bodies.append(json.loads(r.post_data)) if r.url.endswith("/api/cook") and r.method == "POST" else None)
    start_enabled = lambda: page.is_enabled("#startBtn")   # noqa: E731
    # no cook running, but probes for two ovens in the map: nothing is checked, so the first cook can't take the
    # other oven's probes by default, and Start waits for a choice
    page.goto(f"{base}/setup.html?key={LIVE_KEY}")
    page.wait_for_selector("#picker input[data-pick]")
    page.wait_for_function("!!document.querySelector('#profile option[value=\"top-loin-low-slow\"]')")
    assert page.locator("#picker input[data-pick]:checked").count() == 0
    assert "more than one oven" in page.inner_text("#probeSub")
    assert not start_enabled() and page.is_visible("#probeNeed") and "No radio probes" in page.inner_text("#msg")
    page.check("#pk-none")                                   # typed readings only: allowed
    assert start_enabled() and not page.is_visible("#probeNeed") and page.inner_text("#msg") == ""
    page.uncheck("#pk-none")
    assert not start_enabled()
    for pid in ("rib-1", "rib-2", "air-a"):
        page.check(f'#picker input[data-pick="{pid}"]')
    assert start_enabled()
    page.click("#startBtn")
    page.wait_for_url("**/?cook=*", timeout=15000)
    a = page.url.split("cook=")[1]
    assert bodies[-1]["probes"] == ["rib-1", "rib-2", "air-a"] and bodies[-1]["move"] == [] and bodies[-1]["share"] == []
    assert sorted(hub.assignments.probes_of(a)) == ["air-a", "rib-1", "rib-2"]

    # with that cook running, the free probes are checked and nothing it holds is, oven air included. Move one of
    # its meat probes here, and share its oven air: moving is the default (a second oven), sharing is on purpose
    page.goto(f"{base}/setup.html")
    page.wait_for_selector("#picker input[data-pick]")
    ticked = lambda: page.eval_on_selector_all("#picker input[data-pick]:checked", "es => es.map(e => e.dataset.pick)")  # noqa: E731
    assert ticked() == ["loin-1", "loin-2", "air-b"]
    assert "is running" in page.inner_text("#probeSub")
    page.select_option("#profile", "top-loin-low-slow")
    page.uncheck('#picker input[data-pick="air-b"]')
    for pid in ("rib-2", "air-a"):
        page.check(f'#picker input[data-pick="{pid}"]')
    assert page.locator('#picker select[data-how="air-a"]').input_value() == "move"
    page.select_option('#picker select[data-how="air-a"]', "share")
    assert "Moves here from Prime rib, medium-rare" in page.inner_text("#picker")
    page.wait_for_function("!document.querySelector('#startBtn').disabled")
    page.click("#startBtn")
    page.wait_for_url("**/?cook=*", timeout=15000)
    b = page.url.split("cook=")[1]
    body = bodies[-1]
    assert sorted(body["probes"]) == ["air-a", "loin-1", "loin-2", "rib-2"] and body["move"] == ["rib-2"] and body["share"] == ["air-a"]
    assert hub.assignments.holders("air-a") == [a, b] and hub.assignments.holders("rib-2") == [b]
    assert sorted(hub.assignments.probes_of(a)) == ["air-a", "rib-1"]

    # a refusal is shown in plain words, with the cook's name rather than its id
    page.goto(f"{base}/setup.html")
    page.wait_for_selector("#picker input[data-pick]")
    page.route("**/api/cook", lambda r: r.fulfill(status=409, json={
        "ok": False, "message": f"probes: air-b is in cook {a}: say to move it, or for an oven air probe to share it"}))
    page.wait_for_function("!document.querySelector('#startBtn').disabled")
    page.click("#startBtn")
    page.wait_for_function("document.querySelector('#msg').textContent.startsWith('Not started')")
    assert page.inner_text("#msg") == ('Not started: Air-b is in cook "Prime rib, medium-rare": say to move it, or for an oven '
                                       'air probe to share it. Select it again and choose to move or share it, or deselect it.')
    assert not dialogs and not problems, problems
    page.close()


def test_overview_moves_a_probe_and_closes_a_cook(browser, live):
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": ["rib-1", "air-a"]})["cook_id"]
    b = post("/api/cook", {**LOIN, "probes": ["loin-1"]})["cook_id"]
    page, problems = _live_page(browser, 390, 844)
    dialogs = _no_dialogs(page)
    page.goto(f"{base}/cooks.html?key={LIVE_KEY}")
    page.wait_for_selector('#probes select[data-id="air-a"]')
    page.select_option('#probes select[data-id="air-a"]', f"share|{b}")
    page.click('#probes button[data-id="air-a"]')
    page.wait_for_function("document.querySelector('#msg').textContent.includes('now in')")
    assert hub.assignments.holders("air-a") == [a, b]
    assert "Oven A now in \"Prime rib, medium-rare\", \"Top loin, low and slow\"." == page.inner_text("#msg")
    page.select_option('#probes select[data-id="rib-1"]', f"remove|{a}")
    page.click('#probes button[data-id="rib-1"]')
    page.wait_for_function("document.querySelector('#msg').textContent.includes('unassigned')")
    assert hub.assignments.holders("rib-1") == []
    # close the loin, confirming in the page
    page.locator(f'article[data-cook="{b}"] button', has_text="Close").click()
    page.click(f'.confirm button[data-id="{b}"]')
    page.wait_for_function("document.querySelectorAll('article.card').length === 1")
    assert hub.cook_ids() == [a]
    assert page.evaluate("document.documentElement.scrollWidth") <= 390
    assert not dialogs and not problems, problems
    page.close()


def test_a_page_without_a_cook_id_moves_to_the_overview_when_a_second_cook_starts(browser, live):
    base, hub, post = live
    post("/api/cook", {**RIB, "probes": ["rib-1", "air-a"]})
    page, problems = _live_page(browser)
    page.goto(f"{base}/?key={LIVE_KEY}")
    page.wait_for_function("document.querySelector('#mission').textContent.includes(',')")
    assert page.locator("#cooksLink").count() == 0    # one cook, opened without an id: as before
    post("/api/cook", {**LOIN, "probes": ["loin-1", "air-b"]})
    page.wait_for_url("**/cooks.html", timeout=10000)
    page.wait_for_function("document.querySelectorAll('article.card').length === 2")
    assert page.text_content("#ctlChip") == "Control"    # the key came along
    assert not problems, problems
    page.close()


def test_setup_with_one_ovens_probes_gives_the_first_cook_every_probe(browser, live_one_oven):
    base, hub, post = live_one_oven
    page, problems = _live_page(browser, 1280, 1000)
    bodies: list[dict] = []
    page.on("request", lambda r: bodies.append(json.loads(r.post_data)) if r.url.endswith("/api/cook") and r.method == "POST" else None)
    page.goto(f"{base}/setup.html?key={LIVE_KEY}")
    page.wait_for_selector("#picker input[data-pick]")
    assert page.locator("#picker input[data-pick]:checked").count() == 3   # today's behavior
    assert "gets every probe" in page.inner_text("#probeSub") and not page.is_visible("#probeNeed")
    page.wait_for_function("!document.querySelector('#startBtn').disabled")
    page.click("#startBtn")
    page.wait_for_url("**/?cook=*", timeout=15000)
    a = page.url.split("cook=")[1]
    assert "probes" not in bodies[-1]                                        # the request names none, as before
    assert sorted(hub.assignments.probes_of(a)) == ["air-a", "rib-1", "rib-2"]
    assert not problems, problems
    page.close()


def _cook_posts(page) -> list[dict]:
    bodies: list[dict] = []
    page.on("request", lambda r: bodies.append(json.loads(r.post_data)) if r.url.endswith("/api/cook") and r.method == "POST" else None)
    return bodies


def test_setup_unchecks_a_probe_another_cook_took_meanwhile(browser, live_one_oven):
    """Checkboxes the user has not touched follow the server: Start never moves another cook's probe unasked."""
    base, hub, post = live_one_oven
    page, problems = _live_page(browser, 1280, 1000)
    bodies = _cook_posts(page)
    page.goto(f"{base}/setup.html?key={LIVE_KEY}")
    page.wait_for_selector("#picker input[data-pick]")
    assert page.locator("#picker input[data-pick]:checked").count() == 3     # one oven, no cook: all of them
    page.wait_for_function("!document.querySelector('#startBtn').disabled")
    a = post("/api/cook", {**RIB, "probes": ["rib-1", "air-a"]})["cook_id"]  # someone else starts a cook now
    page.click("#startBtn")                                                   # Start looks again before sending
    page.wait_for_function("document.querySelector('#msg').textContent.includes('probes changed')")
    assert bodies == []
    ticked = page.eval_on_selector_all("#picker input[data-pick]:checked", "es => es.map(e => e.dataset.pick)")
    assert ticked == ["rib-2"]
    page.click("#startBtn")
    page.wait_for_url("**/?cook=*", timeout=15000)
    assert bodies[-1] == {**bodies[-1], "probes": ["rib-2"], "move": [], "share": []}
    assert hub.assignments.holders("rib-1") == [a] and hub.assignments.holders("air-a") == [a]
    assert not problems, problems
    page.close()


def test_setup_unchecks_a_probe_the_user_checked_when_another_cook_takes_it(browser, live):
    base, hub, post = live
    page, problems = _live_page(browser, 1280, 1000)
    bodies = _cook_posts(page)
    page.goto(f"{base}/setup.html?key={LIVE_KEY}")
    page.wait_for_selector("#picker input[data-pick]")
    # keyboard: ticking keeps focus on the box (the rows are not rebuilt)
    page.focus('#picker input[data-pick="rib-1"]')
    page.keyboard.press("Space")
    assert page.evaluate("document.activeElement.dataset.pick") == "rib-1" and page.is_checked('#picker input[data-pick="rib-1"]')
    page.keyboard.press("Tab")
    page.keyboard.press("Space")
    assert page.evaluate("document.activeElement.dataset.pick") == "rib-2"
    a = post("/api/cook", {**RIB, "probes": ["rib-1", "air-a"]})["cook_id"]
    page.click("#startBtn")
    page.wait_for_function("document.querySelector('#msg').textContent.includes('no longer selected')")
    assert "rib center is now in Prime rib, medium-rare" in page.inner_text("#msg") and bodies == []
    assert not page.is_checked('#picker input[data-pick="rib-1"]') and page.is_checked('#picker input[data-pick="rib-2"]')
    # checked again on purpose: it moves
    page.check('#picker input[data-pick="rib-1"]')
    page.click("#startBtn")
    page.wait_for_url("**/?cook=*", timeout=15000)
    b = page.url.split("cook=")[1]
    # with a cook running, the free probes the user left alone became checked (the rule for a second cook)
    assert bodies[-1]["probes"] == ["rib-1", "rib-2", "loin-1", "loin-2", "air-b"] and bodies[-1]["move"] == ["rib-1"]
    assert hub.assignments.holders("rib-1") == [b] and hub.assignments.holders("air-a") == [a]
    assert not problems, problems
    page.close()


def test_overview_refresh_keeps_focus_on_the_close_confirm(browser, live):
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": ["rib-1", "air-a"]})["cook_id"]
    post("/api/cook", {**LOIN, "probes": ["loin-1", "air-b"]})
    page, problems = _live_page(browser)
    page.goto(f"{base}/cooks.html?key={LIVE_KEY}")
    page.wait_for_function("document.querySelectorAll('article.card').length === 2")
    page.locator(f'article[data-cook="{a}"] button', has_text="Close").click()
    focused = lambda: page.evaluate("[document.activeElement.dataset.act, document.activeElement.dataset.id]")   # noqa: E731
    assert focused() == ["close-no", a]
    page.wait_for_timeout(6000)                       # a refresh with nothing new: nothing is redrawn
    assert focused() == ["close-no", a]
    post(f"/api/cooks/{a}/command", {"cmd": "setpoint", "args": {"setpoint_f": 275}})
    page.wait_for_function("document.querySelector('article.card').textContent.includes('set 275')", timeout=10000)
    assert focused() == ["close-no", a]               # redrawn with the new set point, focus kept
    page.keyboard.press("Enter")                      # Cancel: back on the card's Close button
    assert focused() == ["close", a]
    assert not problems, problems
    page.close()


# ---------------------------------------------------------------- dinner time at the start of a cook (#130)
def test_setup_dinner_time_starts_blank(browser, site):
    """A missed entry gives no target, never a believable default dinner time."""
    page, problems = _open(browser, site, "setup.html", 1280, 900)
    assert page.input_value("#dinner") == ""
    assert "Set a dinner time" in page.inner_text("#sched")
    page.close()
    assert not problems, problems


def test_setup_plans_without_a_buffer_unless_one_is_set(browser, site):   # #243
    page, problems = _open(browser, site, "setup.html", 1280, 900)
    assert page.input_value("#buffer") == "0"
    page.fill("#dinner", "18:00")                      # rest 30, sear 10: the latest pull is 5:20
    pull = "[...document.querySelectorAll('#sched > *')].map(e => e.textContent).join('|')"
    page.wait_for_function(f"{pull}.includes('5:20 PM')")
    put_in = page.inner_text("#ans")
    page.locator("#buffer").evaluate("e => { e.value = 15; e.dispatchEvent(new Event('input')); }")   # under Advanced
    page.wait_for_function("t => document.querySelector('#ans').innerText !== t && document.querySelector('#ans').innerText !== '--'", arg=put_in)   # in the oven earlier
    page.locator("#buffer").evaluate("e => { e.value = 0; e.dispatchEvent(new Event('input')); }")
    page.wait_for_function("t => document.querySelector('#ans').innerText === t", arg=put_in)
    page.select_option("#profile", "tri-tip")
    assert page.input_value("#buffer") == "10"
    page.select_option("#profile", "pork-loin")
    assert page.input_value("#buffer") == "0"
    page.close()
    assert not problems, problems


def test_setup_keeps_the_starting_temperature_under_advanced(browser, site):
    page, problems = _open(browser, site, "setup.html", 1280, 900)
    page.wait_for_function("document.querySelector('#ans').innerText !== '--'")
    assert page.is_hidden("#start") and page.input_value("#start") == "38"   # the plan uses it while it is closed
    # where the probe goes is not advanced: it shows for each cut with the section closed
    for profile, spot in (("roast-chicken", "deep in the thickest part of the breast"), ("prime-rib-cold-start", "in the center of the thickest part")):
        page.select_option("#profile", profile)
        page.wait_for_function("s => document.querySelector('#probeHint').innerText.startsWith('Insert it ' + s)", arg=spot)
        assert page.is_visible("#probeHint") and page.is_hidden("#start")
    put_in = page.inner_text("#ansP")
    page.click("details summary")
    page.fill("#start", "60")                          # still part of the plan
    page.wait_for_function("t => document.querySelector('#ansP').innerText !== t", arg=put_in)
    page.close()
    assert not problems, problems


def _setup_with_probe(browser, site, temp, role="meat"):
    overview = json.loads((ROOT / "web" / "fixtures" / "overview.json").read_text(encoding="utf-8"))
    # heard "now" by the server's clock (ov.now), whatever this machine's clock says
    overview["probes"] = [{"probe_id": "m1", "role": role, "label": "Loin center", "cook_ids": [],
                           "last_seen": overview["now"], "last_temp_f": temp}]
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.route("**/fixtures/overview.json*", lambda r: r.fulfill(json=overview))
    page.goto(f"{site}/setup.html?fixture=1")
    page.wait_for_selector("#picker input[data-pick]")
    return page


def test_setup_starting_temperature_follows_the_meat_probe_until_typed(browser, site):
    page = _setup_with_probe(browser, site, 41.4)
    page.wait_for_function("document.querySelector('#start').value === '41'")
    assert "Loin center probe" in page.text_content("#startHint") and "41" in page.text_content("#startHint")
    page.locator("#start").evaluate("e => { e.value = '45'; e.dispatchEvent(new Event('input')); }")
    page.click("#picker input[data-pick]")   # off and on again: the probe is read again, the typed value stays
    page.click("#picker input[data-pick]")
    assert page.input_value("#start") == "45" and "Loin center" not in page.text_content("#startHint")
    page.close()


def test_setup_starting_temperature_is_left_alone_without_a_live_meat_probe(browser, site):
    for temp, role in ((41.0, "ambient"), (150.0, "meat"), (70.0, "meat")):   # an oven probe, a hot probe, and one lying in room air
        page = _setup_with_probe(browser, site, temp, role)
        page.wait_for_function("document.querySelector('#ans').innerText !== '--'")
        assert page.input_value("#start") == "38" and "probe it before" in page.text_content("#startHint").lower()
        page.close()


def test_setup_starting_temperature_goes_back_when_the_probe_is_gone(browser, site):
    page = _setup_with_probe(browser, site, 41.4)
    page.wait_for_function("document.querySelector('#start').value === '41'")
    page.click("#picker input[data-pick]")   # deselected: nothing is the source any more
    page.wait_for_function("document.querySelector('#start').value === '38'")
    assert "probe it before" in page.text_content("#startHint").lower()
    page.close()


# ---------------------------------------------------------------- the back-planned schedule on setup (#126)
def _schedule(page) -> list[dict]:
    """The entries of the schedule: the time, the entry's classes, and each event's name, detail and own class."""
    return page.evaluate("""[...document.querySelectorAll('#sched .row')].map(r => ({
        time: r.querySelector('time').textContent, marks: [...r.classList].filter(c => c !== 'row').sort(),
        events: [...r.querySelectorAll('.ev')].map(e => [e.querySelector('b').textContent, e.querySelector('span').textContent, e.className.replace('ev', '').trim()])}))""")


def _names(entries) -> list[list[str]]:
    return [[e[0] for e in x["events"]] for x in entries]


def _type(page, box: str, value) -> None:   # also for a box under Advanced
    page.locator(box).evaluate("(e, v) => { e.value = v; e.dispatchEvent(new Event('input')); }", str(value))


def _plan_schedule(page) -> list[dict]:
    page.fill("#dinner", "18:00")
    page.wait_for_function("document.querySelectorAll('#sched .row').length > 0")
    return _schedule(page)


@pytest.mark.parametrize("w,h", [(1280, 900), (390, 844)])
def test_setup_schedule_of_a_seared_cook_has_one_entry_for_the_pull(browser, site, w, h):   # #126
    page, problems = _open(browser, site, "setup.html", w, h)
    got = _plan_schedule(page)
    assert _names(got) == [["Roast goes in"], ["Planned pull", "Rest, uncovered", "Sear preheat"],
                           ["Latest pull for on-time dinner"], ["Sear"], ["Dinner"]]
    pull = got[1]
    assert pull["marks"] == ["key"]                                    # the planned pull's own mark
    assert "Core reaches 118°F" in pull["events"][0][1]
    assert pull["events"][1][1] == "30 min in a warm spot. Leave meat probe in."
    assert pull["events"][2][1] == "Oven to 550°F · planned 15 min"
    assert [x["marks"] for x in got[2:]] == [["dl"], [], ["din"]]
    assert len({x["time"] for x in got}) == len(got)
    # the line from a dot reaches the next one, however tall the entry is
    gaps = page.evaluate("""[...document.querySelectorAll('#sched .row')].slice(0, -1).map(r => r.getBoundingClientRect().bottom
        - parseFloat(getComputedStyle(r, '::after').bottom) - r.nextElementSibling.querySelector('.dot').getBoundingClientRect().top)""")
    assert all(abs(g) < 1 for g in gaps), gaps
    assert not problems, problems
    page.close()


def test_setup_schedule_without_a_sear_starts_the_rest_at_the_pull(browser, site):   # #126
    page, problems = _open(browser, site, "setup.html", 1280, 900)
    _type(page, "#sear", 0)
    assert _names(_plan_schedule(page)) == [["Into the oven"], ["Planned pull", "Rest, uncovered"],
                                            ["Latest pull for on-time dinner"], ["Carve"], ["Dinner"]]
    _type(page, "#rest", 0)                            # nothing between the pull and dinner: the latest pull is dinner time
    page.wait_for_function("document.querySelectorAll('#sched .row').length === 3")
    got = _schedule(page)
    assert _names(got) == [["Into the oven"], ["Planned pull", "Rest, uncovered", "Carve"], ["Latest pull for on-time dinner", "Dinner"]]
    assert got[2]["time"] == "6:00 PM" and got[2]["marks"] == ["din", "dl"]
    assert [e[2] for e in got[2]["events"]] == ["dl", "din"]           # each still has its own mark
    assert not problems, problems
    page.close()


SAFE_CARVE = "Only once the thickest part reached 145°F"


def test_setup_schedule_of_a_pork_cut_keeps_the_safe_temperature(browser, site):   # #126
    page, problems = _open(browser, site, "setup.html", 1280, 900)
    page.select_option("#profile", "pork-loin")
    got = _plan_schedule(page)
    assert ["Planned pull", "Rest, tented", "Sear preheat"] in _names(got)
    assert [e for x in got for e in x["events"] if e[0] == "Carve"] == [["Carve", SAFE_CARVE, ""]]
    _type(page, "#sear", 0)
    _type(page, "#rest", 0)                            # now the carve is in the pull's entry
    page.wait_for_function("[...document.querySelectorAll('#sched .row')].some(r => /Planned pull.*Carve/.test(r.textContent))")
    pull = next(x for x in _schedule(page) if x["events"][0][0] == "Planned pull")
    assert pull["events"][-1] == ["Carve", SAFE_CARVE, ""]
    assert page.locator("#sched .ev", has_text=SAFE_CARVE).is_visible()
    assert not problems, problems
    page.close()


@pytest.mark.parametrize("early_s,roast_min,merged", [(0, 300, True), (-40, 300, True), (20, 300, False), (0, 24 * 60, True)])
def test_setup_schedule_goes_by_the_minute_shown(browser, live_one_oven, early_s, roast_min, merged):   # #126
    """The planned and the latest pull are one entry when they show the same time, a few seconds apart or not. Times a
    day apart show the same too, and stay apart."""
    base, _, _ = live_one_oven
    page, problems = _live_page(browser, 1280, 1000)

    def answer(route):
        dinner = parse_qs(urlsplit(route.request.url).query).get("dinner_time", [""])[0]
        put = None
        if dinner:                                     # prime rib: rest 30, sear 10, so the latest pull is 5:20 PM
            put = (datetime.fromisoformat(dinner) - timedelta(minutes=40 + roast_min, seconds=early_s)).isoformat()
        route.fulfill(json={"prior_minutes": {"p10": roast_min - 20, "p50": roast_min, "p90": roast_min + 20}, "put_in_by": put, "table": [], "notes": []})
    page.route("**/api/plan_preview*", answer)
    page.goto(f"{base}/setup.html?key={LIVE_KEY}")
    page.wait_for_function("!document.querySelector('#profile').disabled")
    got = _plan_schedule(page)
    latest = next(x for x in got if "Latest pull for on-time dinner" in [e[0] for e in x["events"]])
    assert latest["time"] == "5:20 PM" and "dl" in latest["marks"]
    names = [e[0] for e in latest["events"]]
    if merged:
        assert names == ["Planned pull", "Latest pull for on-time dinner", "Rest, uncovered", "Sear preheat"]
        assert latest["marks"] == ["dl", "key"] and [e[2] for e in latest["events"]] == ["key", "dl", "", ""]
        color = "s => getComputedStyle(document.querySelector(s)).color"
        warn = page.evaluate(color, ".row.dl time")
        assert page.evaluate(color, ".ev.dl b") == warn != page.evaluate(color, ".ev.key b")   # only the deadline's name is colored
    else:
        assert names == ["Latest pull for on-time dinner"]
    assert _names(got)[0] == ["Roast goes in"]
    assert not problems, problems
    page.close()


def test_the_setup_buffer_fits_on_a_phone(browser, site):   # #243
    page, problems = _open(browser, site, "setup.html", 390, 844)
    page.click("details summary")
    hint = page.locator("label:has(#buffer)")
    assert "Buffer before dinner" in hint.inner_text()
    box = hint.bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= 390
    assert page.evaluate("document.documentElement.scrollWidth") <= 390
    page.close()
    assert not problems, problems


def _dashboard_after_start(browser, site, state, flag):
    """The dashboard as the setup page opens it, with the flag the setup page leaves for the started cook."""
    page = browser.new_page(viewport={"width": 1512, "height": 860}, timezone_id="America/Los_Angeles")
    page.add_init_script(f"sessionStorage.setItem('roastCheckDinner', {json.dumps(flag)})")
    page.route("**/fixtures/state.json", lambda r: r.fulfill(json=state))
    page.goto(f"{site}/index.html?fixture=1")
    page.wait_for_function("document.querySelector('#count').textContent !== '-:--:--'")
    return page


def test_dashboard_asks_once_about_the_dinner_time_of_a_new_cook(browser, site):
    st = _state()
    page = _dashboard_after_start(browser, site, st, st["cook_id"])
    page.wait_for_selector("#modal:not([hidden])")
    assert page.inner_text("#modalQ") == "Dinner on the table at 7:00 PM. Is that right?"
    assert page.inner_text("#modalOk") == "Keep 7:00 PM" and page.inner_text("#modalNo") == "Change"
    assert page.evaluate("sessionStorage.getItem('roastCheckDinner')") is None   # asked once
    page.click("#modalNo")
    assert page.is_hidden("#modal")
    assert "open" in page.get_attribute("#drawer", "class")
    assert page.input_value("#dinIn") == "19:00" and page.evaluate("document.activeElement.id") == "dinIn"
    # the control panel's buttons are back to their usual words
    page.click("#dinBtn")
    assert page.inner_text("#modalOk") == "Yes" and page.inner_text("#modalNo") == "Cancel"
    page.close()


def test_dashboard_offers_to_set_a_missing_dinner_time(browser, site):
    st = _state(plan={"dinner_time": None})
    page = _dashboard_after_start(browser, site, st, st["cook_id"])
    page.wait_for_selector("#modal:not([hidden])")
    assert page.inner_text("#modalQ").startswith("No dinner time is set")
    page.click("#modalNo")                                   # "No target": nothing else happens
    assert page.is_hidden("#modal") and "open" not in (page.get_attribute("#drawer", "class") or "")
    page.close()
    page = _dashboard_after_start(browser, site, st, st["cook_id"])
    page.wait_for_selector("#modal:not([hidden])")
    page.click("#modalOk")                                   # "Set dinner time": the drawer, empty field
    assert "open" in page.get_attribute("#drawer", "class") and page.input_value("#dinIn") == ""
    page.close()


def test_phone_says_target_not_set_without_a_dinner_time(browser, site):
    # #140: the phone showed "Target --" where the dashboard says "not set"
    page = _open_state(browser, site, "phone.html", 390, 844, _state(plan={"dinner_time": None}), "#plan")
    assert "Target not set" in page.inner_text("#steps") and "Target --" not in page.inner_text("body")
    assert page.inner_text("#st span") == "No dinner time set"
    page.close()
    page = _open_state(browser, site, "phone.html", 390, 844, _state(), "#plan")   # with a dinner time it is unchanged
    assert "Target 7:00 PM" in page.inner_text("#steps")
    page.close()


def test_dashboard_does_not_ask_for_another_cook(browser, site):
    page = _dashboard_after_start(browser, site, _state(), "some-other-cook")
    page.wait_for_timeout(500)
    assert page.is_hidden("#modal")
    assert page.evaluate("sessionStorage.getItem('roastCheckDinner')") == "some-other-cook"
    page.close()


@pytest.mark.parametrize("keys,sent,asked", [
    ("0530P", "17:30", "at 5:30 PM. Is that right?"),        # "tomorrow at" when the run is after 5:30 PM
    ("0530", None, "No dinner time is set"),                 # AM/PM left blank: no time, and the dashboard asks
])
def test_typed_dinner_time_reaches_the_cook(browser, live_one_oven, keys, sent, asked):
    """Type the time the way a cook does and click Start without leaving the field."""
    base, hub, post = live_one_oven
    page, problems = _live_page(browser, 1280, 1000)
    bodies = _cook_posts(page)
    page.goto(f"{base}/setup.html?key={LIVE_KEY}")
    page.wait_for_function("!document.querySelector('#startBtn').disabled")
    page.focus("#dinner")
    page.keyboard.type(keys)
    page.click("#startBtn")
    page.wait_for_url("**/?cook=*", timeout=15000)
    assert (bodies[-1]["plan"]["dinner_time"] or "")[11:16] == (sent or "")   # local clock time, with the browser's offset
    page.wait_for_selector("#modal:not([hidden])", timeout=15000)
    assert asked in page.inner_text("#modalQ")
    assert not problems, problems
    page.close()


def test_dashboard_escape_leaves_the_dinner_time_alone(browser, site):
    st = _state()
    page = _dashboard_after_start(browser, site, st, st["cook_id"])
    page.wait_for_selector("#modal:not([hidden])")
    page.keyboard.press("Escape")
    assert page.is_hidden("#modal") and "open" not in (page.get_attribute("#drawer", "class") or "")
    page.close()


@pytest.mark.scenario(163, 178)
def test_changing_dinner_after_start_sends_the_browser_offset(browser, live_one_oven):
    """Change on the confirm, then the dinner control: the server stores the time the browser meant,
    whatever its own timezone (#133 review)."""
    from datetime import datetime
    base, hub, post = live_one_oven
    page, problems = _live_page(browser, 1280, 1000)
    cmds: list[dict] = []
    page.on("request", lambda r: cmds.append(json.loads(r.post_data)) if r.url.endswith("/command") and r.method == "POST" else None)
    page.goto(f"{base}/setup.html?key={LIVE_KEY}")
    page.wait_for_function("!document.querySelector('#startBtn').disabled")
    page.fill("#dinner", "17:30")
    page.click("#startBtn")
    page.wait_for_url("**/?cook=*", timeout=15000)
    cid = page.url.split("cook=")[1].split("&")[0]
    page.wait_for_selector("#modal:not([hidden])", timeout=15000)
    page.click("#modalNo")                                   # Change
    page.fill("#dinIn", "18:15")
    page.click("#dinBtn")
    assert "6:15 PM?" in page.inner_text("#modalQ")
    page.click("#modalOk")
    sent = None
    for _ in range(50):
        sent = next((c for c in cmds if c.get("cmd") == "dinner"), None)
        if sent and hub.find(cid).eng.plan.dinner_time == datetime.fromisoformat(sent["args"]["time"]):
            break
        page.wait_for_timeout(100)
    assert sent, cmds
    t = sent["args"]["time"]
    assert t[11:16] == "18:15" and t[19] in "+-", t     # local clock time with the browser's offset
    assert hub.find(cid).eng.plan.dinner_time == datetime.fromisoformat(t)
    assert not problems, problems
    page.close()


def _depth_figures(browser, site, state) -> str:
    page = browser.new_page(viewport={"width": 1512, "height": 860})
    page.route("**/fixtures/state.json", lambda r: r.fulfill(json=state))
    page.goto(f"{site}/index.html?fixture=1")
    page.wait_for_function("/1 IN/.test(document.querySelector('#figs').textContent)")
    text = page.inner_text("#figs")
    page.close()
    return text


def test_depth_figures_use_the_fitted_radius_not_the_girth(browser, site):
    """#122: a girth taped over the bones must not move the 1 IN figure; the engine's effective radius sets it."""
    base = _state()
    over_bones = _state(roast={"girth_in": 30.0})
    no_fit = _state(roast={"girth_in": 30.0})
    no_fit["prediction"] = {**no_fit["prediction"],
                            "fitted_params": {k: v for k, v in no_fit["prediction"]["fitted_params"].items()
                                              if k != "effective_radius_in"}}
    a, b, c = (_depth_figures(browser, site, s) for s in (base, over_bones, no_fit))
    assert a == b, (a, b)
    assert c != a, "without a fitted radius the figures fall back to girth / 2 pi"


# The three real cooks (2026-12-19 top loin, 2026-12-20 pork rib roast and pork loin) and a retaped rib roast.
@pytest.mark.parametrize("profile,weight,length,girth,warns", [
    ("top-loin-low-slow", 4.8, 7.5, 18.5, False),
    ("pork-rib-roast", 4.3, 6.5, 20.0, True),     # taped over untrimmed bones
    ("pork-rib-roast", 4.3, 6.5, 16.5, False),
    ("pork-loin", 4.3, 12.0, 12.0, False),
    ("pork-loin", 4.3, 12.0, 9.0, True),          # too small for the weight: a typo somewhere
])
def test_setup_checks_the_girth_against_weight_and_length(browser, site, profile, weight, length, girth, warns):
    page, problems = _open(browser, site, "setup.html", 1280, 900)
    page.select_option("#profile", profile)
    for k, v in (("weight", weight), ("length", length), ("girth", girth)):
        page.fill(f"#{k}", str(v))
    page.wait_for_timeout(100)
    warn = page.locator("#girthWarn")
    assert warn.is_visible() == warns, warn.inner_text()
    if warns:
        assert "Estimated girth: " in warn.inner_text()
        if girth > 15:
            assert "over bone ends" in warn.inner_text()
    assert not problems, problems
    page.close()


def _weight(page, lb, oz=None):
    page.fill("#weight", lb)
    if oz is not None:
        page.fill("#weightOz", oz)


@pytest.mark.parametrize("lb,oz,sent,shown,hint", [
    ("4", "12", "4.75", "4 lb 12 oz", "= 4.75 lb"),
    ("9", "5", "9.31", "9 lb 5 oz", "= 9.31 lb"),      # rounded to 0.01 lb
    ("", "76", "4.75", "76 oz", "= 4.75 lb"),          # a scale that only shows ounces
    ("5", "", "5", "5 lb", ""),
    ("4.75", None, "4.75", "4.75 lb", "= 4 lb 12 oz"),  # decimal pounds: one box
])
def test_setup_takes_the_weight_in_pounds_and_ounces(browser, live_one_oven, lb, oz, sent, shown, hint):
    """The planner always gets pounds; the page shows the weight the way it was typed."""
    base = live_one_oven[0]
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.goto(f"{base}/setup.html?key={LIVE_KEY}")
    page.wait_for_selector("#profile:not([disabled])")
    page.click(f"#weightUnit [data-u={'lb' if oz is None else 'lb_oz'}]")
    assert page.is_visible("#weightOz") == (oz is not None)
    with page.expect_request(lambda r: "/api/plan_preview" in r.url and f"weight_lb={sent}&" in r.url):
        _weight(page, lb, oz)
    assert f">{shown}</text>" in page.inner_html("#pic")
    assert page.inner_text("#weightHint") == hint
    page.wait_for_function("document.querySelector('.big').style.opacity === '1'")
    page.click(f"#weightUnit [data-u={'lb_oz' if oz is None else 'lb'}]")    # the plan is the same: not dimmed as out of date
    assert page.evaluate("document.querySelector('.big').style.opacity") == "1"
    page.close()


def test_setup_saves_an_oven_and_records_it_with_the_cook(browser, live_one_oven):
    base, hub, post = live_one_oven
    page, problems = _live_page(browser, 1280, 1000)
    bodies: list[dict] = []
    page.on("request", lambda r: bodies.append(json.loads(r.post_data)) if r.url.endswith("/api/cook") and r.method == "POST" else None)

    def open_setup():
        page.goto(f"{base}/setup.html?key={LIVE_KEY}")
        page.wait_for_selector("#profile:not([disabled])")
        page.wait_for_selector("#cooker")        # in the main form, not under Advanced

    def start():
        page.wait_for_selector("#startBtn:not([disabled])")
        page.click("#startBtn")
        page.wait_for_url("**/?cook=*", timeout=15000)

    open_setup()
    page.wait_for_selector("#startBtn:not([disabled])")
    assert page.input_value("#cooker") == "none" and page.is_hidden("#cookerAdd")
    page.select_option("#cooker", "add")
    assert page.is_enabled("#startBtn")          # a label only: it never holds up Start
    page.click("#cookerSave")
    page.wait_for_function("document.querySelector('#cookerHint').textContent.startsWith('Not saved')")
    page.fill("#cookerName", "Top")
    page.press("#cookerName", "Enter")
    page.wait_for_function("document.querySelector('#cooker').value === 'top-oven'")
    assert page.is_hidden("#cookerAdd") and page.inner_text("#msg") == ""
    with page.expect_response(lambda r: "/api/plan_preview" in r.url) as got:   # the plan still works with an oven chosen
        page.fill("#length", "9")
    assert got.value.ok
    start()
    assert bodies[-1]["plan"]["cookers"] == {"low_roast": "top-oven", "sear": "top-oven"}
    page.wait_for_function("document.querySelector('#planLine').textContent.includes(' in Top')")

    # the next cook starts with the last one used, and says so; "Not recorded" is still a choice
    open_setup()
    assert page.locator("#cooker option").all_inner_texts() == ["Not recorded", "Top", "Add a cooker…"]
    assert page.input_value("#cooker") == "top-oven" and "last one used" in page.inner_text("#cookerHint")
    page.select_option("#cooker", "none")
    page.check("#pk-none")
    start()
    assert "cookers" not in bodies[-1]["plan"]
    assert not problems, problems
    page.close()


def test_setup_saves_the_cut_quality_and_keeps_it_out_of_the_plan(browser, live_one_oven):
    base, hub, post = live_one_oven
    page, problems = _live_page(browser, 1280, 1000)
    previews: list[str] = []
    bodies: list[dict] = []
    page.on("request", lambda r: previews.append(r.url) if "/api/plan_preview" in r.url else None)
    page.on("request", lambda r: bodies.append(json.loads(r.post_data)) if r.url.endswith("/api/cook") and r.method == "POST" else None)
    page.goto(f"{base}/setup.html?key={LIVE_KEY}")
    page.wait_for_selector("#profile:not([disabled])")
    assert page.inner_text("#qualityL") == "Cut quality"
    assert page.locator("#quality > button").all_inner_texts() == ["Not stated", "Budget or tough", "Typical", "Premium"]
    assert page.get_attribute("#quality [aria-checked=true]", "data-v") == "unstated"
    page.click("#quality [data-v=budget]")
    assert page.get_attribute("#quality [aria-checked=true]", "data-v") == "budget"
    page.press("#quality [data-v=budget]", "ArrowRight")                      # the arrow keys move the choice, as in the other groups
    assert page.get_attribute("#quality [aria-checked=true]", "data-v") == "typical"
    page.click("#quality [data-v=budget]")
    page.fill("#length", "9")
    page.wait_for_selector("#startBtn:not([disabled])")
    page.click("#startBtn")
    page.wait_for_url("**/?cook=*", timeout=15000)
    assert bodies[-1]["roast"]["cut_quality"] == "budget"
    assert previews and not any("cut_quality" in u for u in previews)
    cid = page.url.split("cook=")[1].split("&")[0]
    assert json.loads((hub.store.path(cid) / "roast.json").read_text(encoding="utf-8"))["cut_quality"] == "budget"
    page.goto(f"{base}/setup.html?key={LIVE_KEY}")                            # a new cook starts as Not stated
    page.wait_for_selector("#profile:not([disabled])")
    assert page.get_attribute("#quality [aria-checked=true]", "data-v") == "unstated"
    assert not problems, problems
    page.close()


def test_setup_says_when_the_ovens_cannot_be_loaded(browser, live_one_oven):
    base, hub, post = live_one_oven
    hub.cookers.add("Top")
    page, _ = _live_page(browser)
    page.route("**/api/cookers", lambda r: r.fulfill(status=500, body="{}"))
    page.goto(f"{base}/setup.html?key={LIVE_KEY}")
    page.wait_for_function("document.querySelector('#cookerHint').textContent.includes('Could not load your saved cookers')")
    page.wait_for_selector("#startBtn:not([disabled])")   # it can still start, without an oven
    assert page.is_visible("#cookerHint") and page.input_value("#cooker") == "none"
    page.close()


@pytest.mark.parametrize("page_name", ["cooks.html", "setup.html"])
def test_every_chip_on_the_page_uses_the_shared_class(browser, site, page_name):
    """#420: the info chips (the control key, a cook card's phase) are `.rc-chip` with the shared info colors.
    The chips we have by name (`#ctlChip`, a card's `.ph`) are looked up too, so one that swaps in another class, or a page
    rule that overrides the colors, fails. The expected colors come from a probe styled with the info tokens."""
    page, _ = _open(browser, site, page_name, 1280, 800)
    got = page.evaluate("""() => {
        const probe = document.body.appendChild(document.createElement('i'));
        probe.style.cssText = 'background:var(--rc-tint-info);color:var(--rc-status-info);border:1px solid var(--rc-edge-info)';
        const look = e => { const s = getComputedStyle(e); return [s.backgroundColor, s.color, s.borderTopColor]; };
        const want = look(probe); probe.remove();
        return { want, private: document.querySelectorAll('.chip').length,
            chips: [...document.querySelectorAll('#ctlChip, .card .ph, .rc-chip')].map(e => { const s = getComputedStyle(e);
                return { name: e.id || e.className, shared: e.classList.contains('rc-chip'), look: look(e),
                         radius: s.borderTopLeftRadius, weight: s.fontWeight }; }) }; }""")
    page.close()
    assert got["chips"] and not got["private"], (page_name, got["private"])
    if page_name == "cooks.html":
        assert any(c["name"].startswith("ph") or "ph" in c["name"].split() for c in got["chips"]), got["chips"]   # the phase chips
    for c in got["chips"]:
        assert c["shared"] and c["look"] == got["want"], (c, got["want"])
        assert c["weight"] == "700" and c["radius"] != "0px", c


SETUP_RADIO_GROUPS = ["weightUnit", "ribs", "bone", "cold", "uncovered", "conv"]   # #420; the groups that must be there
SETUP_CHOICE_EXCEPTIONS = ("pull", "by")                                            # ordinary buttons that keep aria-pressed


def _setup_choice_groups(page):
    """Every `.rc-choice` on the setup page but the exceptions, found in the page, so a group added later without `choice()` fails too."""
    ids = page.evaluate("[...document.querySelectorAll('.rc-choice')].map(e => e.id)")
    assert all(ids), "a .rc-choice without an id"
    groups = [g for g in ids if g not in SETUP_CHOICE_EXCEPTIONS]
    assert set(SETUP_RADIO_GROUPS) <= set(groups), (SETUP_RADIO_GROUPS, groups)
    return groups


def _radio_groups_are_sound(page, unit, others):
    """Every setup group: radiogroup of radio buttons, the weight unit, ribs (which start at 4) and cut quality (Not stated) marked, the others marked `others` (0 or 1)
    times, and exactly one Tab stop (on the marked button when there is one)."""
    for g in _setup_choice_groups(page):
        n = page.locator(f"#{g} > button").count()
        assert page.get_attribute(f"#{g}", "role") == "radiogroup", g
        assert n > 1 and page.locator(f"#{g} > button[role=radio]").count() == n, g
        assert page.locator(f"#{g} > button[tabindex='0']").count() == 1, g
        assert page.locator(f"#{g} > [aria-checked=true]").count() == (1 if g in ("weightUnit", "ribs", "quality") else others), g
        assert page.locator(f"#{g} > [aria-checked=true][tabindex='0']").count() == (1 if g in ("weightUnit", "ribs", "quality") else others), g
        assert page.evaluate(f"document.getElementById('{g}').closest('label') === null"), g   # a label would name the first button
    assert page.get_attribute("#weightUnit [aria-checked=true]", "data-u") == unit


def test_setup_choice_groups_are_radio_groups_after_a_redraw_and_without_profiles(browser, site):   # #420
    page, problems = _open(browser, site, "setup.html", 1280, 900)
    _radio_groups_are_sound(page, "lb", others=1)
    assert page.get_attribute("#ribs", "aria-labelledby") == "ribsL" and page.inner_text("#ribsL") == "Ribs (bones)"
    for g in ("pull", "by"):                                   # listed exceptions: ordinary buttons that keep aria-pressed
        assert page.locator(f"#{g} [role=radio]").count() == 0 and page.locator(f"#{g} [aria-pressed]").count() > 1, g
    page.click("#weightUnit [data-u=lb_oz]")                    # a redraw of the unit
    _radio_groups_are_sound(page, "lb_oz", others=1)
    page.select_option("#profile", "pork-loin")                 # a redraw of the method
    _radio_groups_are_sound(page, "lb_oz", others=1)
    page.close()
    assert not problems, problems
    page = browser.new_page(viewport={"width": 1280, "height": 900})   # the profiles do not load
    page.route("**/fixtures/profiles.json", lambda r: r.fulfill(status=500, body="{}"))
    page.goto(f"{site}/setup.html?fixture=1")
    page.wait_for_function("document.querySelector('#msg').textContent.includes('Could not')")
    _radio_groups_are_sound(page, "lb", others=0)               # nothing is known to mark except the unit
    page.click("#weightUnit [data-u=lb_oz]")
    _radio_groups_are_sound(page, "lb_oz", others=0)
    page.close()


def test_setup_choice_keys_move_the_choice_and_ignore_modifier_keys(browser, site):   # #420
    page, problems = _open(browser, site, "setup.html", 1280, 900)
    cold = lambda: page.locator("#cold [aria-checked=true]").get_attribute("data-v")   # noqa: E731
    start = cold()
    page.locator("#cold [tabindex='0']").focus()
    page.keyboard.press("ArrowRight")
    moved = cold()
    assert moved != start and page.evaluate("document.activeElement.parentElement.id") == "cold"
    for chord in ("Alt+ArrowLeft", "Control+ArrowLeft", "Meta+ArrowLeft", "Alt+Home", "Control+End"):
        page.keyboard.press(chord)
        assert cold() == moved, chord
    page.keyboard.press("ArrowLeft")
    assert cold() == start
    page.keyboard.press("End")
    assert page.locator("#cold [aria-checked=true]").evaluate("e => e === e.parentElement.lastElementChild")
    assert page.locator("#cold > [tabindex='0']").count() == 1
    page.close()
    assert not problems, problems


def test_cookers_set_point_bands_are_radios_and_keep_their_padding(browser, site):   # #420
    page, problems = _cookers(browser, site)
    assert page.get_attribute("#bands", "role") == "radiogroup" and page.get_attribute("#bands", "aria-label") == "Set point"
    n = page.locator("#bands > button").count()
    assert n > 2 and page.locator("#bands > [role=radio]").count() == n
    assert page.locator("#bands > [aria-checked=true]").count() == 1 and page.locator("#bands > [tabindex='0']").count() == 1
    assert page.evaluate("getComputedStyle(document.querySelector('#bands > button')).paddingLeft") == "17.6px"
    assert page.evaluate("getComputedStyle(document.querySelector('#bands > button')).borderRadius") == "0px"   # square, as before the shared class
    page.locator("#bands > [tabindex='0']").focus()
    page.keyboard.press("Alt+ArrowRight")
    assert page.locator("#bands > [aria-checked=true]").get_attribute("data-b") == "0"
    page.keyboard.press("ArrowRight")                           # the page redraws the group: still one mark, one stop, focus kept
    assert page.locator("#bands > [aria-checked=true]").get_attribute("data-b") == "1"
    assert page.locator("#bands > [tabindex='0']").count() == 1 and page.evaluate("document.activeElement.dataset.b") == "1"
    page.close()
    assert not problems, problems


def test_setup_weight_unit_converts_and_is_remembered(browser, site):
    page, problems = _open(browser, site, "setup.html", 1280, 900)
    lb, lb_oz = "#weightUnit [data-u=lb]", "#weightUnit [data-u=lb_oz]"

    def boxes():
        return page.input_value("#weight"), page.input_value("#weightOz")

    assert boxes()[0] == "9.6" and page.is_hidden("#weightOz") and page.get_attribute(lb, "aria-checked") == "true"
    page.click(lb_oz)                                 # the example converts, and stays an example
    assert boxes() == ("9", "9.6") and page.get_attribute(lb_oz, "aria-checked") == "true"
    page.select_option("#profile", "pork-loin")
    assert boxes() != ("9", "9.6") and float(boxes()[0]) >= 1     # another cut's example, split too
    page.fill("#weight", "4")                         # the ounces were the example's: they are not added to the cook's 4 lb
    assert boxes() == ("4", "")
    page.fill("#weightOz", "2")                       # 4.125 lb, sent as 4.13 lb
    assert boxes() == ("4", "2")
    page.click(lb)
    assert boxes()[0] == "4.13"
    page.click(lb_oz)
    assert boxes() == ("4", "2")                      # what was typed, not 2.1 oz
    page.fill("#weightOz", "-8")                      # impossible, so nothing to convert: the pounds are kept
    page.click(lb)
    assert boxes()[0] == "4" and page.get_attribute("#weight", "aria-invalid") == "false"
    page.click(lb_oz)
    page.reload()
    page.wait_for_selector("#profile:not([disabled])")
    assert boxes() == ("9", "9.6")                    # the unit is saved, the weight is not
    page.click(".cog")                                # the settings have the same choice, and the page follows it
    page.wait_for_url("**/settings.html*")
    _section(page, "units")
    assert page.locator("input[aria-label='Weight in pounds and ounces']").is_checked()
    page.locator("input[aria-label='Weight in decimal pounds']").check()
    page.go_back()                                    # the section was a step of its own in the history
    page.go_back()
    page.reload()
    page.wait_for_selector("#profile:not([disabled])")
    assert boxes()[0] == "9.6" and page.is_hidden("#weightOz")
    assert page.evaluate("JSON.parse(localStorage.getItem('rc-settings')).weightUnit") == "lb"
    assert not problems, problems
    page.close()


def test_setup_does_not_plan_or_start_without_a_weight(browser, live_one_oven):
    """No earlier or example weight stands in for boxes that are empty or impossible (#271 review)."""
    from roastcmd.limits import ROAST_LIMITS
    low, high = ROAST_LIMITS["weight_lb"]
    base = live_one_oven[0]
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.goto(f"{base}/setup.html?key={LIVE_KEY}")
    page.wait_for_selector("#startBtn:not([disabled])")
    split = [("", ""), ("", "0"), ("", "7"), ("4", "-8"), ("-1", "76"), (str(high), "1")]
    for unit, bads in (("lb", [("", None), ("0", None), ("-8", None), ("0.4", None), (str(high + 1), None)]), ("lb_oz", split)):
        page.click(f"#weightUnit [data-u={unit}]")
        for bad in bads:
            _weight(page, str(high), None if unit == "lb" else "")     # the limit itself is fine
            page.wait_for_selector("#startBtn:not([disabled])")
            assert "Enter the weight" not in page.inner_text("#msg")
            _weight(page, *bad)
            page.wait_for_selector("#startBtn[disabled]")
            assert page.inner_text("#ans") == "--", bad
            assert page.inner_text("#weightHint") == f"Enter a weight from {low} to {high} lb", bad
            assert "-- lb" in page.locator("#pic").text_content()
            assert "Enter the weight" in page.inner_text("#msg")
    _weight(page, "", "8")                            # the lower limit, in ounces
    page.wait_for_selector("#startBtn:not([disabled])")
    _weight(page, "", "")                             # empty: another cut brings its example
    page.select_option("#profile", "pork-loin")
    page.wait_for_selector("#startBtn:not([disabled])")
    assert float(page.input_value("#weight")) >= 1
    page.close()


@pytest.mark.parametrize("width", [320, 390, 521, 641, 701, 901, 1024, 1280, 1600])
def test_setup_weight_boxes_show_the_whole_number(browser, site, width):
    page, _ = _open(browser, site, "setup.html", width, 900)
    page.click("#weightUnit [data-u=lb_oz]")
    _weight(page, "12.5", "12.5")
    for box in ("#weight", "#weightOz"):
        need, room = page.eval_on_selector(box, """el => {
            const c = getComputedStyle(el), g = document.createElement('canvas').getContext('2d'); g.font = c.font;
            return [g.measureText(el.value).width, el.clientWidth - parseFloat(c.paddingLeft) - parseFloat(c.paddingRight)]; }""")
        assert need <= room + 0.5, (box, width, need, room)
    page.close()


def test_setup_girth_warning_waits_for_the_girth(browser, site):
    """Typing only the weight leaves the example girth in the box: no warning yet (#145 review)."""
    page, problems = _open(browser, site, "setup.html", 1280, 900)
    page.fill("#weight", "5")             # prime rib example 9.6 lb / 9.5 in / 23 in: 23 in is 39% over for 5 lb
    page.wait_for_timeout(100)
    assert not page.locator("#girthWarn").is_visible()
    page.fill("#girth", "23")
    page.wait_for_timeout(100)
    assert page.locator("#girthWarn").is_visible()
    assert not problems, problems
    page.close()


def test_depth_figures_keep_the_fitted_radius_after_the_pull(browser, site):
    """After the pull there is no profile or fitted radius: the held profile keeps the radius it came with."""
    page = browser.new_page(viewport={"width": 1512, "height": 860})
    page.route("**/fixtures/state.json", lambda r: r.fulfill(json=_state()))
    page.goto(f"{site}/index.html?fixture=1")
    page.wait_for_function("/1 IN/.test(document.querySelector('#figs').textContent)")
    live = page.inner_text("#figs")
    _change(page, "st.prediction = {...st.prediction, computed_at: '2026-12-24T18:00:00-08:00', profile: [], "
                  "fitted_params: {phase: 'done'}}; st.roast = {...st.roast, girth_in: 30};")
    page.wait_for_function("/LAST MODEL/.test(document.querySelector('#figs').textContent)")
    held = page.inner_text("#figs")
    page.close()
    assert held.replace("LAST MODEL", "").split() == live.split(), (live, held)


# ------------------------------------------------- the dashboard says what the phone says about a probe (#110)
def test_dashboard_probe_chip_and_log_use_the_phone_words(browser, site):
    def chip(**changes):
        st = _state()
        for p in st["probes"]:
            p["signal"]["snr_db"] = 20.0       # the fixture has one weak probe (6 dB); this test sets its own
        st["probes"][0].update(changes)
        page = browser.new_page(viewport={"width": 1512, "height": 860}, timezone_id="America/Los_Angeles")
        page.route("**/fixtures/state.json", lambda r: r.fulfill(json=st))
        page.goto(f"{site}/index.html?fixture=1")
        page.wait_for_function("document.querySelector('#count').textContent !== '-:--:--'")
        text = page.inner_text("#ann")
        log = page.inner_text("#log") if page.query_selector("#log") else page.inner_text("body")
        page.close()
        return text, log

    ok, log = chip()
    assert "PROBES" in ok and "PROBE " not in ok.replace("PROBES", "") and "connected" in log
    entries = [e.strip() for e in re.split(r"\s+·\s+(?=\d+:\d\d:\d\d)", log.replace("\xa0", " "))]   # #246: 12-hour times, plain phase names
    assert len(entries) > 5 and all(re.match(r"(1[0-2]|[1-9]):\d\d:\d\d [AP]M [A-Z]", e) for e in entries), entries
    assert "PHASE low roast" in log and "low_roast" not in log
    weak, log = chip(signal={"scale": "dbfs", "rssi_db": -12.0, "snr_db": 4.0, "noise_db": -16.0})
    assert "PROBE WEAK ×1" in weak and "weak" in log        # the old chip said all fine here
    lost, log = chip(stale=True)
    assert "PROBE LOST ×1" in lost and "lost" in log
    typed, log = chip(source="manual", stale=True)           # a typed-in reading is not "stale" after 3 min
    assert "PROBE LOST" not in typed and "typed in" in log


# ------------------------------------------------------------ the radio itself went silent (#144)
def test_pages_say_radio_silent_instead_of_lost_for_probes_that_went_quiet_with_it(browser, site):
    st = _state()
    for p in st["probes"]:
        p["signal"]["snr_db"] = 20.0
        p["stale"] = True
    st["radio"]["silent_since"] = st["probes"][0]["last_seen"]       # the radio's last packet: all probes heard then
    page = browser.new_page(viewport={"width": 1512, "height": 860}, timezone_id="America/Los_Angeles")
    page.route("**/fixtures/state.json", lambda r: r.fulfill(json=st))
    page.goto(f"{site}/index.html?fixture=1")
    page.wait_for_function("document.querySelector('#count').textContent !== '-:--:--'")
    ann = page.inner_text("#ann")
    assert "RADIO SILENT" in ann and "PROBE RADIO SILENT ×3" in ann and "PROBE LOST" not in ann
    assert "radio silent" in page.inner_text("body")
    page.close()
    page = browser.new_page(viewport={"width": 390, "height": 800}, timezone_id="America/Los_Angeles")
    page.route("**/fixtures/state.json", lambda r: r.fulfill(json=st))
    page.goto(f"{site}/phone.html?fixture=1")
    page.wait_for_function("document.querySelector('#core').textContent.trim() !== ''")
    page.wait_for_function("document.querySelector('#probes').textContent.toLowerCase().includes('radio silent')")   # the cards draw after the core
    cards = page.text_content("#probes").lower()
    assert cards.count("radio silent") == 3 and "lost" not in cards


def test_a_warning_chip_does_not_push_a_food_safety_note_out_of_the_countdown_card(browser, site):
    """#161 review: with a wider font the chip wraps the header to a second row; the note must still be in sight."""
    note = NOT_SAFE
    page = _open_state(browser, site, "index.html", 1280, 720, _state(prediction={"notes": [NOTE[note]]}), "#planLine")
    page.add_style_tag(content="*{font-family:'DejaVu Sans',Verdana,sans-serif !important}")
    page.wait_for_timeout(300)
    assert page.locator("#ann span.w").count() >= 1            # the fixture's weak probe is showing
    page.click("#planLine")
    assert note in page.locator("#notes .note span").all_inner_texts() and _in_sight(page, "#notes .note span")


def test_confirm_box_is_a_dialog_that_holds_and_returns_focus(browser, site):
    st = _state()
    page = _dashboard_after_start(browser, site, st, st["cook_id"])
    page.wait_for_selector("#modal:not([hidden])")
    box = page.locator("#modal .box")
    assert box.get_attribute("role") == "dialog" and box.get_attribute("aria-modal") == "true"
    assert box.get_attribute("aria-labelledby") == "modalQ"
    page.click("#modalNo")                                   # "Change": the drawer opens on the dinner field
    page.click("#dinBtn")
    page.wait_for_selector("#modal:not([hidden])")
    focus = "document.activeElement.id"
    assert page.evaluate(focus) == "modalOk"
    page.keyboard.press("Tab"); assert page.evaluate(focus) == "modalNo"
    page.keyboard.press("Tab"); assert page.evaluate(focus) == "modalOk"      # wraps, never leaves the box
    page.keyboard.press("Shift+Tab"); assert page.evaluate(focus) == "modalNo"
    page.keyboard.press("Shift+Tab"); assert page.evaluate(focus) == "modalOk"
    page.keyboard.press("Escape")
    assert page.is_hidden("#modal")
    assert page.evaluate(focus) == "dinBtn"                  # back on the button that asked
    assert "open" in page.get_attribute("#drawer", "class") and page.is_visible("#dinBtn")   # still on screen
    page.keyboard.press("Escape")                            # with no box open, Escape closes the drawer as before
    assert "open" not in page.get_attribute("#drawer", "class")
    page.close()


def test_holding_enter_on_a_confirmed_button_asks_once(browser, site):
    """Auto-repeat must not press Yes and reopen the box from the button focus returns to (#160 review)."""
    st = _state(can_control=True)
    page = browser.new_page(viewport={"width": 1512, "height": 860}, timezone_id="America/Los_Angeles")
    sent = []
    page.route("**/api/command", lambda r: (sent.append(r.request.post_data), r.fulfill(json={"ok": True, "message": ""}))[1])
    page.route("**/fixtures/state.json", lambda r: r.fulfill(json=st))
    page.goto(f"{site}/index.html?fixture=1")
    page.wait_for_function("document.querySelector('#count').textContent !== '-:--:--'")
    page.click("#ctlBtn")
    page.focus("#undoBtn")
    for _ in range(12):
        page.keyboard.down("Enter")                          # no key up between: the second on is an auto-repeat
        page.wait_for_timeout(30)
    assert page.is_visible("#modal") and sent == []          # asked once, still waiting for a real answer
    page.keyboard.up("Enter")
    page.click("#modalNo")
    page.wait_for_timeout(200)
    assert sent == [] and page.is_hidden("#modal")
    page.close()


# ---- the side menu (#56, docs/NAVIGATION.md)

def _rail(page):
    page.wait_for_selector("nav.rail a")
    return page.evaluate("() => [...document.querySelectorAll('nav.rail a:not(.cog)')].map(a => [a.querySelector('.t').textContent, a.getAttribute('href'), a.getAttribute('aria-current')])")


@pytest.mark.parametrize("page_name,here", [("cooks.html", "Home"), ("setup.html", "Start a cook"), ("debrief.html", "Past cooks")])
def test_the_menu_is_on_every_page_and_marks_where_you_are(browser, site, page_name, here):
    page, problems = _open(browser, site, page_name, 1280, 900)
    links = _rail(page)
    texts = [t for t, _, _ in links]
    assert texts[0] == "Home" and "Start a cook" in texts and texts[-6:] == ["Record", "Notifications", "Probes", "Cookers", "Cuts", "FAQ"]
    assert [t for t, _, c in links if c == "page"] == [here]
    assert all("fixture=1" in h for _, h, _ in links)        # the fixture mode rides along, like the key
    page.close()
    assert not problems, "\n".join(problems)


def test_the_menu_lists_the_running_cooks_and_each_link_names_its_cook(browser, site):
    ov = json.loads((ROOT / "web" / "fixtures" / "overview.json").read_text(encoding="utf-8"))["cooks"]
    page, _ = _open(browser, site, "setup.html", 1280, 900)
    links = {t: h for t, h, _ in _rail(page)}
    for c in ov:
        assert f"cook={c['cook_id']}" in links[c["name"]]
    dots = page.evaluate("[...document.querySelectorAll('nav.rail a[data-section^=\"cook:\"] .dot')].map(d => d.className)")
    assert dots == ["dot ok", "dot late"]                    # on track, behind
    assert f"{len(ov)} running" in page.text_content("nav.rail a[data-section='home']")
    page.close()


def test_every_link_in_the_menu_opens_the_page_it_names(browser, site):
    for text, path in {"Home": "/cooks.html", "Start a cook": "/setup.html", "Past cooks": "/debrief.html"}.items():
        page, problems = _open(browser, site, "cooks.html", 1280, 900)
        _rail(page)
        page.click(f"nav.rail a:has(.t:text-is('{text}'))")
        page.wait_for_load_state()
        assert page.evaluate("location.pathname") == path and "fixture=1" in page.url, text
        _rail(page)
        assert page.inner_text("nav.rail a[aria-current=page] .t") == text
        page.close()
        assert not problems, (text, problems)


def test_a_running_cook_in_the_menu_opens_that_cook(browser, site):
    ov = json.loads((ROOT / "web" / "fixtures" / "overview.json").read_text(encoding="utf-8"))["cooks"][0]
    page, _ = _open(browser, site, "cooks.html", 1280, 900)
    _rail(page)
    page.click(f"nav.rail a:has(.t:text-is('{ov['name']}'))")
    page.wait_for_load_state()
    assert page.evaluate("location.pathname") in ("/", "/index.html") and f"cook={ov['cook_id']}" in page.url
    page.close()


def test_a_view_only_page_is_not_offered_start(browser, site):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    ov = json.loads((ROOT / "web" / "fixtures" / "overview.json").read_text(encoding="utf-8"))
    ov["can_control"] = False
    asked = []
    page.route("**/fixtures/overview.json", lambda r: (asked.append(1), r.fulfill(json=ov))[1])
    page.goto(f"{site}/cooks.html?fixture=1")
    assert "Start a cook" not in [t for t, _, _ in _rail(page)]   # drawn after the overview answered
    assert asked
    page.close()


def test_the_menu_folds_to_icons_remembers_it_and_answers_the_bracket_key(browser, site):
    page, _ = _open(browser, site, "setup.html", 1280, 900)
    _rail(page)
    width = lambda: page.eval_on_selector("nav.rail", "n => n.getBoundingClientRect().width")   # noqa: E731
    assert width() > 150 and page.get_attribute("nav.rail .fold", "aria-expanded") == "true"
    page.click("nav.rail .fold")
    page.wait_for_function("document.querySelector('nav.rail').getBoundingClientRect().width < 80")
    assert width() < 80 and page.get_attribute("nav.rail .fold", "aria-expanded") == "false"
    assert page.get_attribute("nav.rail .fold", "aria-label") == "Expand menu"
    assert page.eval_on_selector("main", "m => m.getBoundingClientRect().left") >= 60      # the page moved over with it
    page.reload()
    _rail(page)
    page.wait_for_function("document.querySelector('nav.rail').getBoundingClientRect().width < 80")
    assert width() < 80                                      # remembered
    page.keyboard.press("[")
    page.wait_for_function("document.querySelector('nav.rail').getBoundingClientRect().width > 150")
    page.focus("input")
    page.keyboard.type("[")                                  # typing a bracket in a field does not fold it
    page.wait_for_timeout(300)
    assert width() > 150
    page.close()


def test_past_cooks_is_one_tap_from_the_dashboard_and_the_phone_page(browser, site):
    page, _ = _open(browser, site, "index.html", 1512, 860)
    assert "debrief.html" in page.get_attribute("#pastLink", "href") and "fixture=1" in page.get_attribute("#pastLink", "href")
    page.close()
    page, _ = _open(browser, site, "phone.html", 390, 844)
    assert "debrief.html" in page.get_attribute("#pastLink", "href") and page.is_visible("#pastLink")
    assert page.eval_on_selector("#pastLink", "a => a.getBoundingClientRect().height") >= 40
    page.close()


@pytest.mark.parametrize("page_name", ["cooks.html", "setup.html", "debrief.html"])
def test_on_a_phone_the_menu_is_a_bottom_bar_that_covers_nothing(browser, site, page_name):
    page, _ = _open(browser, site, page_name, 390, 844)
    _rail(page)
    box = page.eval_on_selector("nav.rail", "n => { const r = n.getBoundingClientRect(); return [r.top, r.height, r.width]; }")
    assert box[0] + box[1] >= 843 and box[2] >= 389          # along the bottom edge, full width
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1")
    assert page.evaluate("[...document.querySelectorAll('nav.rail a')].filter(a => a.offsetParent).every(a => a.getBoundingClientRect().height >= 44)")
    assert page.evaluate("getComputedStyle(document.body).paddingBottom") != "0px"   # the page leaves room
    assert page.evaluate("[...document.querySelectorAll('nav.rail a:not(.cog)')].filter(a => a.offsetParent).length") == 5   # Home, Start, Past cooks, Record, Notifications (Probes is off the bar)
    page.close()


@pytest.mark.parametrize("font", ["", "Verdana, 'DejaVu Sans'"], ids=["own font", "wide font"])
@pytest.mark.parametrize("width", [320, 360, 390])
def test_on_a_narrow_phone_the_menu_labels_do_not_run_into_each_other(browser, site, width, font):
    page, _ = _open(browser, site, "notifications.html", width, 640)
    _rail(page)
    if font:                                                 # a phone without the page's first font falls back to a wider one
        page.add_style_tag(content=f"nav.rail *{{font-family:{font}!important}}")
    boxes = page.eval_on_selector_all("nav.rail a:not(.cog) .t, nav.rail .cog-t", """els => els.filter(e => e.offsetParent).map(e => {
        const g = document.createRange(); g.selectNodeContents(e); const r = g.getBoundingClientRect(); return [r.left, r.right]; })""")
    boxes = sorted(b for b in boxes if b[1] > b[0])
    assert len(boxes) == 6 and boxes[0][0] >= 0 and boxes[-1][1] <= width
    gaps = [b[0] - a[1] for a, b in zip(boxes, boxes[1:])]
    assert min(gaps) >= 2, gaps
    # no label is cut off, by its own box or by the bottom of the bar
    assert page.evaluate("""[...document.querySelectorAll('nav.rail a .t')].filter(e => e.offsetParent).every(e =>
        e.scrollHeight <= e.clientHeight + 1 && e.scrollWidth <= e.clientWidth + 1 && e.getBoundingClientRect().bottom <= innerHeight)""")
    page.close()


def test_the_menu_follows_cooks_starting_and_closing(browser, site):
    ov = json.loads((ROOT / "web" / "fixtures" / "overview.json").read_text(encoding="utf-8"))
    one = {**ov, "cooks": ov["cooks"][:1]}
    now = {"ov": ov}
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.clock.install()
    page.route("**/fixtures/overview.json", lambda r: r.fulfill(json=now["ov"]))
    page.goto(f"{site}/debrief.html?fixture=1")
    page.wait_for_selector("nav.rail a[data-section^='cook:']")
    assert page.locator("nav.rail a[data-section^='cook:']").count() == 2 and "2 running" in page.text_content("nav.rail a[data-section='home']")
    page.focus("nav.rail a[data-section='past']")
    now["ov"] = one                                          # a cook was closed somewhere
    page.clock.run_for(11000)
    page.wait_for_function("document.querySelectorAll(\"nav.rail a[data-section^='cook:']\").length === 1")
    assert "1 running" in page.text_content("nav.rail a[data-section='home']")
    assert page.evaluate("document.activeElement.dataset.section") == "past"      # the redraw kept the focus
    page.close()


def test_an_unusual_cook_gets_a_plain_dot_a_name_and_an_encoded_link(browser, site):
    ov = json.loads((ROOT / "web" / "fixtures" / "overview.json").read_text(encoding="utf-8"))
    odd = dict(ov["cooks"][0], cook_id="a b&c/<x>", name="", status="insufficient_data")
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.route("**/fixtures/overview.json", lambda r: r.fulfill(json={**ov, "cooks": [odd]}))
    page.goto(f"{site}/setup.html?fixture=1")
    page.wait_for_selector("nav.rail a[data-section^='cook:']")
    a = page.locator("nav.rail a[data-section^='cook:']")
    from urllib.parse import parse_qs, urlparse
    assert parse_qs(urlparse(a.get_attribute("href")).query)["cook"] == ["a b&c/<x>"]    # survives the round trip
    assert a.locator(".dot").get_attribute("class").split() == ["dot"]
    assert a.locator(".t").inner_text().strip() != "" and page.locator("nav.rail x").count() == 0     # no markup got in
    page.close()


def test_the_menu_says_what_its_dots_and_badge_mean_without_color(browser, site):
    page, _ = _open(browser, site, "setup.html", 1280, 900)
    _rail(page)
    names = page.evaluate("[...document.querySelectorAll('nav.rail a')].map(a => a.textContent.replace(/\\s+/g, ' ').trim())")
    assert any("on track" in n for n in names) and any("behind" in n for n in names)
    assert any(n.startswith("Home") and "2 running" in n for n in names)
    assert page.get_attribute("nav.rail .fold", "aria-keyshortcuts") == "["
    page.close()


def test_sound_key_shows_only_while_sound_is_locked_then_goes(browser, site):
    """#193 review: sound is wanted but blocked until a tap, so the key asks for that tap, then leaves the page."""
    page = browser.new_page(viewport={"width": 1512, "height": 860})
    page.goto(f"{site}/index.html?fixture=1")
    page.wait_for_selector("nav.rail .tools .cog")
    assert page.locator("header.top .snd.snd-ask").count() == 1   # locked: the page asks for a tap
    page.mouse.click(700, 500)                                # any tap on the page unlocks it
    page.wait_for_timeout(500)
    if page.locator("header.top .snd.snd-ask").count():
        page.close()
        pytest.skip("this browser would not start audio")
    assert page.locator(".snd").count() == 0                  # unlocked: sound is switched on the Settings page
    _fake_fullscreen(page)                                    # the menu is hidden there, so the key shows in the header
    assert page.locator("header.top .snd").count() == 1
    page.evaluate("""() => { Object.defineProperty(document, 'fullscreenElement', {configurable: true, get: () => null});
      document.dispatchEvent(new Event('fullscreenchange')); }""")
    assert page.locator(".snd").count() == 0
    page.close()


# Audio that starts only when the browser says the user has tapped, on every machine: a real one may refuse to
# start at all, and Escape is not a tap.
_STRICT_AUDIO = """() => {
  let tapped = false;   // what browsers count: a mouse press, the end of a touch, a key other than Escape
  for (const type of ['mousedown', 'touchend', 'keydown']) window.addEventListener(type, e => { if (e.isTrusted && e.key !== 'Escape') tapped = true; }, true);
  window.AudioContext = class extends EventTarget {
    constructor() { super(); this.state = 'suspended'; window.__ctx = this; }
    resume() { if (tapped) setTimeout(() => { this.state = 'running'; this.onstatechange?.(); }, 5); return Promise.resolve(); }
  };
}"""


def _locked(browser, site, name, w, h, wait, **kw):
    """A page where sound still waits for the first tap. Without the 3D model: with no graphics card (CI) drawing it can
    freeze the page for 10 s, longer than these tests wait for a tap to work."""
    page = browser.new_page(viewport={"width": w, "height": h}, **kw)
    page.route("**/*.glb", lambda route: route.abort())
    page.add_init_script(f"({_STRICT_AUDIO})()")
    page.goto(_url(site, name))
    page.wait_for_selector(wait)
    return page


def _still(page, selector, frames=15):
    """Wait until the element has stayed in the same place for this many frames: the dashboard moves its keys (about
    43 px for CONTROL) when it first fills in, and a click aimed before that lands on the wrong spot."""
    page.wait_for_function("""([sel, n]) => { const r = () => { const b = document.querySelector(sel).getBoundingClientRect();
        return [b.x, b.y, b.width, b.height].map(Math.round).join(); };
      const s = window.__still = window.__still && window.__still.sel === sel ? window.__still : {sel, at: r(), n: 0};
      const now = r(); s.n = now === s.at ? s.n + 1 : 0; s.at = now; return s.n >= n; }""",
                           arg=[selector, frames], polling="raf", timeout=10000)


def test_the_key_brings_sound_back_after_an_interruption(browser, site):
    """Safari can report 'interrupted' (a phone call), not only 'suspended': the key's tap must resume from it too."""
    page = _locked(browser, site, "index.html", 1280, 720, "header.top .snd.snd-ask")
    page.locator("header.top .snd.snd-ask").click()
    page.wait_for_function("window.__ctx?.state === 'running'", timeout=3000)
    page.wait_for_selector("header.top .snd", state="detached", timeout=3000)
    page.evaluate("() => { window.__ctx.state = 'interrupted'; window.__ctx.onstatechange?.(); }")   # a call comes in
    page.wait_for_selector("header.top .snd.snd-ask")
    page.locator("header.top .snd.snd-ask").click()
    page.wait_for_function("window.__ctx.state === 'running'", timeout=3000)
    page.close()


def test_a_tap_anywhere_brings_sound_back_after_an_interruption(browser, site):   # #327
    page = _locked(browser, site, "index.html", 1280, 720, "header.top .snd.snd-ask")
    page.locator("header.top .snd.snd-ask").click()
    page.wait_for_function("window.__ctx?.state === 'running'", timeout=3000)
    page.mouse.click(700, 500)                                # a later tap while sound runs
    page.evaluate("() => { window.__ctx.state = 'interrupted'; window.__ctx.onstatechange?.(); }")
    page.wait_for_selector("header.top .snd.snd-ask")
    page.mouse.click(700, 500)                                # not on the key
    page.wait_for_function("window.__ctx.state === 'running'", timeout=3000)
    page.close()


@pytest.mark.parametrize("key", ["Space", "Tab"])
def test_a_key_on_the_sound_switch_after_an_interruption_keeps_sound_on(browser, site, key):   # #327, #414 review
    page = _locked(browser, site, "settings.html#sound", 1280, 900, "input[aria-label='Sound on']")
    page.mouse.click(2, 2)                                    # an empty part of the page unlocks sound
    page.wait_for_function("window.__ctx?.state === 'running'", timeout=3000)
    page.evaluate("() => { window.__ctx.state = 'interrupted'; window.__ctx.onstatechange?.(); }")   # a call comes in
    page.wait_for_selector(".set-tap", state="visible", timeout=3000)   # the note asking for a tap shows that the sound is gone
    page.focus("input[aria-label='Sound on']")
    page.keyboard.down(key)
    page.wait_for_timeout(150)                                # a real press lasts this long
    page.keyboard.up(key)                                     # a Space release must not untick the switch
    page.wait_for_selector(".set-tap", state="hidden", timeout=3000)   # the key went down as the unlock, so the note is gone
    assert page.is_checked("input[aria-label='Sound on']")
    page.wait_for_function("window.__ctx?.state === 'running'", timeout=3000)
    assert page.evaluate("localStorage.getItem('rc-sound')") != "off"
    page.close()


@pytest.mark.parametrize("w,button", [(1280, "#ctlBtn"), (1100, "#bigBtn")])
def test_the_click_that_unlocks_sound_still_presses_the_button(browser, site, w, button):
    page = _locked(browser, site, "index.html", w, 720, "header.top .snd.snd-ask")
    page.wait_for_selector(button)
    page.wait_for_selector("header.top .ann .w")
    _still(page, button)
    page.evaluate("b => document.querySelector(b).addEventListener('click', () => { window.__hit = true; })", button)
    r = page.locator(button).bounding_box()
    page.mouse.move(r["x"] + r["width"] / 2, r["y"] + r["height"] / 2)
    page.mouse.down()
    page.wait_for_timeout(150)   # a real press lasts this long, and the header must not move under it
    page.mouse.up()
    page.wait_for_function("window.__hit === true", timeout=3000)
    page.wait_for_function("window.__ctx?.state === 'running'", timeout=3000)
    page.wait_for_selector("header.top .snd", state="detached", timeout=3000)
    page.close()


@pytest.mark.parametrize("w", [1100, 1280, 1360])
def test_the_key_that_asks_for_a_tap_does_not_move_the_header(browser, site, w):
    """With a wide font (Linux, Verdana) the key got a row of its own: a taller header, a shorter chart, moving keys."""
    page = _locked(browser, site, "index.html", w, 720, "header.top .snd.snd-ask")
    page.wait_for_selector("#ctlBtn")
    page.wait_for_selector("header.top .ann .w")
    moved = page.evaluate("""() => {
      const h = document.querySelector('header.top'), k = h.querySelector('.snd'), out = [];
      const at = () => [h.getBoundingClientRect().height, document.querySelector('#ctlBtn').getBoundingClientRect().x].map(Math.round).join();
      for (let pad = 0; pad <= 400; pad += 10) {   // wider and wider text, whatever font this machine has
        h.querySelector('.clk').style.paddingLeft = pad + 'px';
        k.style.display = ''; const on = at(); k.style.display = 'none'; const off = at();
        if (on !== off) out.push([pad, on, off]);
      }
      return out; }""")
    assert not moved, moved
    page.close()


def test_a_touch_on_the_page_unlocks_sound(browser, site):
    page = _locked(browser, site, "phone.html", 390, 844, ".ph .snd.snd-ask", has_touch=True)
    page.touchscreen.tap(195, 500)
    page.wait_for_function("window.__ctx?.state === 'running'", timeout=3000)
    page.wait_for_selector(".ph .snd", state="detached", timeout=3000)
    page.close()


def test_escape_first_does_not_use_up_the_unlock(browser, site):
    page = _locked(browser, site, "index.html", 1512, 860, "header.top .snd.snd-ask")
    page.keyboard.press("Escape")
    page.wait_for_timeout(150)
    assert page.locator("header.top .snd.snd-ask").count() == 1
    page.mouse.click(700, 500)
    page.wait_for_selector("header.top .snd", state="detached", timeout=3000)
    page.close()


def test_sound_switch_on_the_settings_page_shows_the_saved_choice_and_the_first_tap_clears_the_note(browser, site):
    page = _locked(browser, site, "settings.html#sound", 1280, 900, "#sec-sound .set-row")
    assert page.locator("input[aria-label='Sound on']").is_checked()   # the saved choice, before any tap
    assert page.locator(".set-tap").is_visible()                       # ... with the note that sound needs a tap
    page.mouse.click(900, 700)                                         # the first tap anywhere unlocks sound
    page.wait_for_selector(".set-tap", state="hidden", timeout=3000)
    assert page.locator("input[aria-label='Sound on']").is_checked()
    page.close()


def test_the_first_tap_on_the_sound_switch_keeps_sound_on_and_a_second_turns_it_off(browser, site):
    """Review of #423: the first tap only unlocks sound, even when it lands on the box, the note or Space on the box."""
    page = _locked(browser, site, "settings.html#sound", 1280, 900, "#sec-sound .set-row")
    box = page.locator("input[aria-label='Sound on']")
    box.click()                                                        # the first tap is on the switch itself
    page.wait_for_selector(".set-tap", state="hidden", timeout=3000)
    page.wait_for_timeout(300)
    assert box.is_checked()
    assert page.evaluate("localStorage.getItem('rc-sound')") != "off"
    box.click()                                                        # the second tap means it
    page.wait_for_function("localStorage.getItem('rc-sound') === 'off'", timeout=3000)
    assert not box.is_checked()
    page.close()


def test_the_first_space_on_the_sound_switch_keeps_sound_on(browser, site):
    page = _locked(browser, site, "settings.html#sound", 1280, 900, "#sec-sound .set-row")
    page.locator("input[aria-label='Sound on']").focus()
    page.keyboard.press("Space")
    page.wait_for_selector(".set-tap", state="hidden", timeout=3000)
    page.wait_for_timeout(300)
    assert page.locator("input[aria-label='Sound on']").is_checked()
    assert page.evaluate("localStorage.getItem('rc-sound')") != "off"
    page.close()


def test_settings_shows_sound_off_when_it_is_saved_off(browser, site):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    ctx.add_init_script("localStorage.setItem('rc-sound', 'off')")
    page = ctx.new_page()
    page.goto(f"{site}/settings.html?fixture=1#sound")
    page.wait_for_selector("input[aria-label='Sound on']")
    assert not page.locator("input[aria-label='Sound on']").is_checked()
    assert not page.locator(".set-tap").is_visible()
    ctx.close()


def test_the_phone_page_asks_for_the_tap_that_unlocks_sound(browser, site):
    page = browser.new_page(viewport={"width": 390, "height": 844})
    page.goto(f"{site}/phone.html?fixture=1")
    page.wait_for_selector(".ph .bar")
    assert page.locator(".ph .snd.snd-ask").count() == 1
    page.close()


def test_home_sound_switch_matches_what_the_page_can_play(browser, site):
    """#193 review: Settings must agree with what the page can play. It is a page now (#292), so the tap that unlocks
    sound is on Settings itself: the box stays ticked and the note about the tap goes."""
    page = _locked(browser, site, "cooks.html", 1280, 900, "nav.rail .cog")
    page.mouse.click(700, 500)                                # a tap anywhere on Home unlocks sound
    page.wait_for_function("window.__ctx?.state === 'running'", timeout=3000)
    page.click("nav.rail .cog")
    page.wait_for_url("**/settings.html*")
    _section(page, "sound")
    box = page.locator("input[aria-label='Sound on']")
    assert box.is_checked()                                   # a new page: the choice is saved, nothing plays until a tap
    page.mouse.click(900, 700)
    page.wait_for_selector(".set-tap", state="hidden", timeout=3000)
    assert box.is_checked()
    page.close()


def _two_tabs(browser, site, first, saved_sound=None):
    """Two pages of one browser (they share storage): `first` waits for the tap that unlocks sound, Settings is the other."""
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    ctx.route("**/*.glb", lambda route: route.abort())
    ctx.add_init_script(f"({_STRICT_AUDIO})()")
    if saved_sound:
        ctx.add_init_script(f"if (!sessionStorage.getItem('seeded')) {{ localStorage.setItem('rc-sound', '{saved_sound}'); sessionStorage.setItem('seeded', '1'); }}")
    a = ctx.new_page()
    a.goto(f"{site}/{first}?fixture=1")
    _fake_fullscreen(a)
    b = ctx.new_page()
    b.goto(f"{site}/settings.html?fixture=1#sound")
    b.wait_for_selector("input[aria-label='Sound on']")
    return ctx, a, b


def test_turning_sound_on_in_settings_makes_an_open_page_ask_for_the_tap(browser, site):
    """The Back button restores the dashboard as it was, with sound read once at load (Playwright turns that cache off),
    so a second tab stands in: the storage event is what both cases rely on."""
    ctx, a, b = _two_tabs(browser, site, "index.html", saved_sound="off")
    assert a.locator("header.top .snd.snd-ask").count() == 0           # sound is off: no key asking for a tap
    b.locator("input[aria-label='Sound on']").check()
    a.wait_for_selector("header.top .snd.snd-ask", timeout=3000)
    ctx.close()


def test_turning_sound_off_in_settings_silences_an_open_page(browser, site):
    ctx, a, b = _two_tabs(browser, site, "index.html")
    a.wait_for_selector("header.top .snd.snd-ask")
    b.mouse.click(900, 700)                                   # the first tap on Settings only unlocks sound
    b.wait_for_selector(".set-tap", state="hidden", timeout=3000)
    b.locator("input[aria-label='Sound on']").uncheck()
    a.wait_for_selector("header.top .snd.snd-ask", state="detached", timeout=3000)
    ctx.close()


def test_the_speaker_key_follows_a_volume_change_made_in_another_tab(browser, site):
    ctx, a, b = _two_tabs(browser, site, "index.html")
    a.click("header.top .snd")                                # first tap: the page may now play sound
    a.wait_for_function("window.__ctx?.state === 'running'", timeout=3000)
    a.wait_for_timeout(300)
    assert "only the alarm sounds" not in (a.evaluate("document.querySelector('header.top .snd')?.getAttribute('aria-label')") or "")
    b.locator("input[aria-label='Volume']").fill("0")
    a.wait_for_function("(document.querySelector('header.top .snd')?.getAttribute('aria-label') || '').includes('volume is 0')", timeout=3000)
    ctx.close()


def test_a_view_only_link_does_not_leave_start_a_cook_in_the_menu(browser, site):
    """#193 review: the menu's saved copy must not carry can_control, or Start a cook flashes on a view-only link."""
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.goto(f"{site}/cooks.html?fixture=1")
    _rail(page)
    saved = page.evaluate("localStorage.getItem('roastRailSeen')")
    assert saved and "can_control" not in saved
    page.close()


def test_a_view_only_dashboard_still_lists_past_cooks_in_the_menu(browser, site):
    """#193 review: a view-only link with one cook must keep the Past cooks link in the menu."""
    page = browser.new_page(viewport={"width": 1512, "height": 860})
    ov = json.loads((ROOT / "web" / "fixtures" / "overview.json").read_text(encoding="utf-8"))
    ov["can_control"] = False
    ov["cooks"] = ov["cooks"][:1]
    page.route("**/fixtures/overview.json", lambda r: r.fulfill(json=ov))
    page.goto(f"{site}/index.html?fixture=1")
    texts = [t for t, _, _ in _rail(page)]
    assert "Past cooks" in texts and "Start a cook" not in texts
    assert page.is_visible("nav.rail a:has(.t:text-is('Past cooks'))")
    page.close()


def test_the_menu_draws_its_dividers_as_lines_and_keeps_long_names_off_the_dot(browser, site):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    ov = json.loads((ROOT / "web" / "fixtures" / "overview.json").read_text(encoding="utf-8"))
    ov["cooks"][0]["name"] = "A very long name for a Christmas rib roast that goes on and on"
    page.route("**/fixtures/overview.json", lambda r: r.fulfill(json=ov))
    page.goto(f"{site}/cooks.html?fixture=1")
    _rail(page)
    for hr in page.locator("nav.rail hr").all():
        box = hr.bounding_box()
        assert box and box["width"] > 100, box               # a line across the menu, not a dot
    gap = page.evaluate("""() => { const a = document.querySelector('nav.rail a[data-section^="cook:"]');
      const t = a.querySelector('.t').getBoundingClientRect(), d = a.querySelector('.dot').getBoundingClientRect();
      return d.left - t.right; }""")
    assert gap >= 4, gap
    page.close()


@pytest.mark.parametrize("name", ["cooks.html", "index.html"])
def test_settings_has_a_full_screen_row_on_a_laptop_but_not_a_phone(browser, site, name):
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    page.goto(f"{site}/{name}?fixture=1")
    page.click("nav.rail .cog")
    page.wait_for_selector("#settings .set-row")
    assert page.locator("#settings button", has_text="Full screen").count() == 1
    page.close()
    page = browser.new_page(viewport={"width": 390, "height": 800})
    page.goto(f"{site}/phone.html?fixture=1")
    page.click("nav.rail .cog")
    page.wait_for_selector("#settings .set-nav")
    assert page.locator("#settings button", has_text="Full screen").count() == 0
    assert page.locator(".set-nav a[href='#display']").count() == 0
    page.close()


def test_menu_draws_from_the_last_overview_before_the_fetch_answers(browser, site):
    page = browser.new_page(viewport={"width": 1400, "height": 800})
    page.goto(f"{site}/cooks.html?fixture=1")
    page.wait_for_selector("nav.rail a[data-section='past']")
    # the next page's overview never answers: the menu must still be there, from what the last page saw
    page.route("**/overview*", lambda r: None)
    page.route("**/fixtures/overview.json*", lambda r: None)
    page.goto(f"{site}/debrief.html?fixture=1")
    page.wait_for_selector("nav.rail a[data-section='past']", timeout=1500)
    assert page.get_attribute("nav.rail a[data-section='past']", "aria-current") == "page"
    page.close()


def test_menu_flags_a_cook_with_an_unseen_warning_until_you_open_it(browser, site):
    page = browser.new_page(viewport={"width": 1400, "height": 800})
    page.goto(f"{site}/cooks.html?fixture=1")
    flagged = "nav.rail a[data-section^='cook:']:has(.attn)"
    page.wait_for_selector(flagged)
    assert page.locator(flagged).count() == 1
    assert page.inner_text(f"{flagged} .attn") == "!"
    assert "warning" in page.inner_text(f"{flagged} .attn-said")
    assert page.inner_text("nav.rail a[data-section='home'] .badge") == "!"      # Home says one needs a look
    section = page.get_attribute(flagged, "data-section")
    # opening that cook marks it seen
    page.goto(f"{site}/?cook={section[5:]}&fixture=1")
    page.wait_for_selector("nav.rail a[data-section^='cook:']")
    page.wait_for_timeout(300)
    page.goto(f"{site}/cooks.html?fixture=1")
    page.wait_for_selector("nav.rail a[data-section='home']")
    assert page.locator("nav.rail .attn").count() == 0
    page.close()


@pytest.mark.parametrize("w,h", [(1920, 540), (1366, 600), (1280, 520), (2560, 1440)])
def test_menu_scrolls_only_when_it_cannot_fit(browser, site, w, h):
    page = browser.new_page(viewport={"width": w, "height": h})
    page.goto(f"{site}/cooks.html?fixture=1")
    page.wait_for_selector("nav.rail .tools")
    assert page.evaluate("(() => { const n = document.querySelector('nav.rail'); return n.scrollHeight <= n.clientHeight; })()")
    page.close()


@pytest.mark.parametrize("name", ["cooks.html", "setup.html", "debrief.html", "index.html", "phone.html"])
def test_the_cog_goes_to_the_settings_page_from_every_page(browser, site, name):
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    page.goto(f"{site}/{name}?fixture=1")
    page.wait_for_selector("nav.rail .cog")
    assert page.get_attribute("nav.rail .cog", "href").startswith("/settings.html") and "fixture=1" in page.get_attribute("nav.rail .cog", "href")
    page.click("nav.rail .cog")
    page.wait_for_url("**/settings.html*")
    assert page.text_content("h1") == "Settings" and "fixture=1" in page.url   # the link keeps fixture like the menu does
    assert page.locator(".set-wrap, [role=dialog]").count() == 0
    page.close()


def test_the_phone_bar_has_a_settings_entry_that_opens_the_page(browser, site):
    page = browser.new_page(viewport={"width": 390, "height": 844})
    page.goto(f"{site}/phone.html?fixture=1")
    page.wait_for_selector("nav.rail .cog")
    assert page.locator("nav.rail .cog .cog-t").is_visible() and page.inner_text("nav.rail .cog .cog-t") == "Settings"
    page.click("nav.rail .cog")
    page.wait_for_url("**/settings.html*")
    assert page.text_content("h1") == "Settings" and page.evaluate("document.documentElement.scrollWidth") <= 390
    page.close()


def test_clicking_the_page_you_are_on_does_not_reload_it(browser, site):
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    page.goto(f"{site}/cooks.html?fixture=1")
    page.wait_for_selector("nav.rail a[data-section='home']")
    page.evaluate("window.__same = 1")
    page.click("nav.rail a[data-section='home']")
    page.wait_for_timeout(300)
    assert page.evaluate("window.__same") == 1               # the page was not reloaded
    page.click("nav.rail a[data-section='past']")            # another page still loads
    page.wait_for_url("**/debrief.html*")
    page.close()


def test_the_menu_width_is_on_the_page_before_scripts_run(browser, site):
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    page.add_init_script("document.addEventListener('DOMContentLoaded', () => { window.__early = document.documentElement.className; })")
    page.goto(f"{site}/debrief.html?fixture=1")
    assert "has-rail" in page.evaluate("window.__early")    # so the page never slides over when the menu arrives
    assert page.locator("nav.rail .cog .cog-t").is_hidden()  # the cog stands alone on a laptop
    page.close()


def test_record_page_shows_rank_trophies_and_how_a_cook_counts(browser, site):
    page, problems = _open(browser, site, "record.html", 1440, 900)
    fx = json.loads((ROOT / "web" / "fixtures" / "awards.json").read_text(encoding="utf-8"))
    assert fx["rank"]["name"] in page.text_content("main")
    assert page.locator(".trophy").count() == len(fx["trophies"]) + len(fx["recurring"]) + len(fx["seasonal"])
    assert page.locator(".trophy.locked").count() >= sum(1 for t in fx["trophies"] if not t["earned"])
    assert "How a cook counts" in page.text_content("main")
    assert "Seasons and limited editions" in page.text_content("main") and "limited edition" in page.inner_text("main").lower()
    assert page.locator(".hiddenone").count() == sum(1 for t in fx["trophies"] if t["veiled"])
    assert page.evaluate("document.documentElement.scrollWidth") <= 1440 + 1
    # meaning is never by color alone: every locked trophy says so in words
    assert all("Not yet earned" in t for t in page.eval_on_selector_all(".trophies .trophy.locked", "els => els.map(e => e.innerText)"))
    page.close()
    assert not problems, "\n".join(problems)


def _open_award(page, aid):
    page.evaluate("id => document.querySelector(`main .coin[data-award='${id}']`).click()", aid)
    page.wait_for_selector(".trophy-dlg[open]")


def test_the_record_draws_a_picture_for_each_earned_award_and_redacted_for_the_rest(browser, site):
    fx = json.loads((ROOT / "web" / "fixtures" / "awards.json").read_text(encoding="utf-8"))
    page = browser.new_page(viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
    asked = []
    page.on("request", lambda r: asked.append(r.url.split("/trophies/")[1]) if "/trophies/" in r.url else None)
    page.goto(f"{site}/record.html?fixture=1")
    page.wait_for_selector("html[data-awards=ready]")
    for t in fx["trophies"]:
        coin = page.locator(f".trophies .coin[data-award='{t['id']}']")
        assert coin.locator("img").count() == (1 if t["earned"] else 0) and coin.locator("canvas.redact").count() == (0 if t["earned"] else 1), t["id"]
        assert ("not yet earned" in coin.get_attribute("aria-label")) == (not t["earned"])
    assert page.locator(".trophies .coin[data-award='service-medal'] img").get_attribute("src") == "trophies/service-medal-2.webp"      # a medal goes by its level
    assert page.locator(".trophies .coin[data-award='full-rest'] img").get_attribute("src") == "trophies/full-rest-silver.webp"         # a coin by its metal
    assert page.locator(".trophies .coin[data-award='early-call'] img").get_attribute("src") == "trophies/early-call-gold.webp"
    for img in page.locator("main .coin img").all():      # they load as they come into view
        img.scroll_into_view_if_needed()
    page.wait_for_function("[...document.querySelectorAll('main .coin img')].every(i => i.complete && i.naturalWidth > 0)")
    unearned = [t["id"] for t in fx["trophies"] if not t["earned"]]
    assert not [u for u in asked if any(u.startswith(i + "-") for i in unearned)]      # nobody finds the picture of one they have not earned
    page.close()


def test_an_award_opens_in_a_dialog_with_its_levels_and_gives_focus_back(browser, site):
    page, problems = _open(browser, site, "record.html", 1280, 900)
    page.wait_for_selector("html[data-awards=ready]")
    page.locator(".trophies .coin[data-award='service-medal']").click()
    dlg = page.locator(".trophy-dlg[open]")
    assert dlg.locator("#tdName").inner_text() == "Service Medal" and "Earned November 26, 2026." == dlg.locator("#tdState").inner_text()
    assert dlg.locator(".td-pic").get_attribute("src") == "trophies/service-medal-2.webp"
    dlg.get_by_role("button", name="Level 1").click()
    assert dlg.locator(".td-pic").get_attribute("src") == "trophies/service-medal-1.webp" and "July 4, 2026" in dlg.locator("#tdState").inner_text()
    dlg.get_by_role("button", name="Level 3").click()                 # not reached: what is left, and no picture
    assert dlg.locator("#tdState").inner_text() == "Not yet earned. Progress: 13 of 25 cooks." and dlg.locator(".td-pic").is_hidden()
    assert dlg.locator("canvas.redact").is_visible()
    page.keyboard.press("Escape")
    page.wait_for_function("document.activeElement.dataset.award === 'service-medal'")
    _open_award(page, "hidden-1")
    assert "Hidden trophy" in dlg.locator("#tdName").text_content() and dlg.locator("#tdLevels button").count() == 0
    dlg.get_by_role("button", name="Next").click()
    assert page.locator(".trophy-dlg[open]").count() == 1
    page.close()
    assert not problems, "\n".join(problems)


def test_an_award_earned_in_an_earlier_year_stays_earned(browser, site):
    fx = json.loads((ROOT / "web" / "fixtures" / "awards.json").read_text(encoding="utf-8"))
    ribbon = next(c for c in fx["recurring"] if c["id"] == "annual-service")
    row = {"id": "annual-service", "name": ribbon["name"], "group": "service", "levels": 2, "cook_id": "x"}
    ribbon["history"] = [{"key": "2025", "label": "2025", "level": 1, "earned_on": "2025-06-07", "cook_id": "x"}, *ribbon["history"]]
    ribbon["period"] = {"kind": "year", "key": "2027", "label": "2027"}          # a new year has begun
    ribbon["this_period"] = {"level": 0, "earned": False, "detail": "0 counted cooks so far this year"}
    ribbon["periods_earned"] = 2
    fx["latest"] = [{**row, "level": 2, "earned_on": "2026-12-12", "period": "2026"}, {**row, "level": 1, "earned_on": "2025-06-07", "period": "2025"}]
    page = browser.new_page(viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
    page.route("**/fixtures/awards.json", lambda r: r.fulfill(json=fx))
    page.goto(f"{site}/record.html?fixture=1")
    page.wait_for_selector("html[data-awards=ready]")
    assert page.locator("#rec .coin[data-award='annual-service'] img").get_attribute("src") == "trophies/annual-service-2.webp"
    for button, pic, day in (("#rec .coin[data-award='annual-service']", 2, "December 12, 2026"), ("#latest li:nth-child(1) .coin", 2, "December 12, 2026"),
                             ("#latest li:nth-child(2) .coin", 1, "June 7, 2025")):      # a row of Latest opens with its own day
        page.locator(button).click()
        assert page.locator(".td-pic").get_attribute("src") == f"trophies/annual-service-{pic}.webp"
        assert page.locator("#tdState").inner_text() == f"Earned {day}. Earned in 2 years so far. 2027: 0 counted cooks so far this year."
        page.click("#tdClose")
    page.close()


def test_the_keyboard_stays_in_the_dialog_from_one_award_to_the_next(browser, site):
    page, problems = _open(browser, site, "record.html", 1280, 900)
    page.wait_for_selector("html[data-awards=ready]")
    for aid in ("service-medal", "full-rest", "early-call"):           # each has levels, so the dialog draws its buttons again
        coin = page.locator(f".trophies .coin[data-award='{aid}']")
        coin.focus()
        page.keyboard.press("Enter")
        assert page.evaluate("document.activeElement.id") == "tdName", aid
        page.keyboard.press("Tab")
        page.keyboard.press("Enter")                                    # the first level
        assert page.evaluate("[document.activeElement.dataset.l, !!document.activeElement.closest('.trophy-dlg')]") == ["1", True]
        page.keyboard.press("Escape")
        page.wait_for_function("id => document.activeElement.dataset.award === id", arg=aid)
    page.close()
    assert not problems, "\n".join(problems)


def test_closing_the_dialog_does_not_pull_the_focus_back_later(browser, site):
    page, problems = _open(browser, site, "record.html", 1280, 900)
    page.wait_for_selector("html[data-awards=ready]")
    _open_award(page, "service-medal")
    # the dialog's close event comes after the browser has returned the focus; by then the person may be on another award
    page.evaluate("() => { document.querySelector('.trophy-dlg').close(); document.querySelector(`.trophies .coin[data-award='full-rest']`).focus(); }")
    page.wait_for_timeout(200)
    assert page.evaluate("document.activeElement.dataset.award") == "full-rest"
    page.keyboard.press("Enter")                                        # Next moves on, and closing goes to the award on show
    page.get_by_role("button", name="Next").click()
    shown = page.inner_text("#tdName")
    page.keyboard.press("Escape")
    page.wait_for_function("name => document.activeElement.getAttribute('aria-label')?.startsWith(`Open ${name}`)", arg=shown)
    page.close()
    assert not problems, "\n".join(problems)


def test_a_coin_opens_on_a_phone_and_another_can_follow_at_once(browser, site):
    page, problems = _open(browser, site, "record.html", 390, 844)
    page.wait_for_selector("html[data-awards=ready]")
    _open_award(page, "first-service")
    assert page.locator(".td-pic").get_attribute("src") == "trophies/first-service-gold.webp" and page.locator(".td-pic").is_visible()
    assert page.evaluate("document.querySelector('.trophy-dlg').scrollWidth <= document.querySelector('.trophy-dlg').clientWidth + 1")
    page.evaluate("() => { document.querySelector('#tdClose').click(); document.querySelector(`main .coin[data-award='full-rest']`).click(); }")
    page.wait_for_timeout(200)      # the first one's close event comes after the second has opened, and must not disturb it
    page.get_by_role("button", name="Level 1").click()
    assert page.locator("#tdName").inner_text() == "Full Rest" and page.locator(".td-pic").get_attribute("src") == "trophies/full-rest-bronze.webp"
    page.close()
    assert not problems, "\n".join(problems)


def test_the_completed_cook_screen_shows_the_pictures_of_what_it_earned(browser, site):
    page, problems = _open(browser, site, "done.html", 1280, 900)
    srcs = page.eval_on_selector_all("#doneAcc .award img", "els => els.map(e => e.getAttribute('src'))")
    assert srcs == ["trophies/steady-month-gold.webp", "trophies/campaign-pork-rib-roast-1.webp"]
    page.wait_for_function("[...document.querySelectorAll('#doneAcc .award img')].every(i => i.complete && i.naturalWidth > 0)")
    page.close()
    assert not problems, "\n".join(problems)


def test_record_page_shows_each_groups_tier_and_what_is_left(browser, site):
    fx = json.loads((ROOT / "web" / "fixtures" / "awards.json").read_text(encoding="utf-8"))
    for width in (1280, 390):
        page, problems = _open(browser, site, "record.html", width, 900)
        rows = page.locator("#groups li")
        assert rows.count() == len(fx["groups"]) == 5
        for g, row in zip(fx["groups"], [rows.nth(i) for i in range(5)]):
            text = row.inner_text()
            assert g["name"] in text and f"{g['levels_earned']} of {g['levels_total']} levels" in text    # the share is in words, not only a bar
            low = text.lower()   # the tier tag is drawn in capitals by CSS, and inner_text follows that
            assert (g["tier"]["name"].lower() in low) if g["tier"] else all(f"{t['name'].lower()} " not in low.replace("to " + t["name"].lower(), "") for t in g["tiers"])
            if g["next"]:
                assert f"to {g['next']['name']}." in text
            if g["tier"]:   # a screen reader reads the text, not the look: the tier is a separate word
                assert f"{g['name']} {g['tier']['name']}" in row.locator("b").text_content()
            if g["levels_earned"] < g["levels_total"] and not g["next"]:
                assert "All levels earned" not in text
        assert page.locator("#groups .meter[role=img]").count() == 5
        assert fx["platinum"]["rule_text"] in page.inner_text("#platinum") and f"{fx['platinum']['groups_gold']} of 5 groups at Gold" in page.inner_text("#platinum")
        assert page.locator(".trophy").count() == len(fx["trophies"]) + len(fx["recurring"]) + len(fx["seasonal"])   # the new rows are not trophies
        assert page.evaluate("document.documentElement.scrollWidth") <= width + 1
        text = page.inner_text("#groupSec").lower()
        assert not any(w in text for w in ("missed", "lost", "broken", "behind", "safe", "certified", "approved"))
        page.close()
        assert not problems, "\n".join(problems)


def test_record_page_lists_custom_pull_cooks_once_and_hides_the_block_when_there_are_none(browser, site):
    fx = json.loads((ROOT / "web" / "fixtures" / "awards.json").read_text(encoding="utf-8"))
    assert len(fx["custom_pull"]) >= 1
    page, problems = _open(browser, site, "record.html", 1280, 900)
    assert page.locator("#customPull").is_visible()
    page.locator("#customPull summary").click()
    assert page.locator("#customPullWhy").inner_text().strip() == fx["custom_pull"][0]["why"]
    assert page.locator("#customPullList li").count() == len(fx["custom_pull"])
    assert "typed in" not in page.locator("#customPullList").inner_text()   # the sentence is said once, above the names
    page.close()
    assert not problems, "\n".join(problems)
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.route("**/fixtures/awards.json", lambda route: route.fulfill(json={**fx, "custom_pull": []}))
    page.goto(f"{site}/record.html?fixture=1")
    page.wait_for_selector(".trophy")
    assert page.locator("#customPull").is_hidden()
    page.close()


def test_record_page_shows_totals_by_cut_and_month_and_personal_records(browser, site):
    page, problems = _open(browser, site, "record.html", 1440, 900)
    st = json.loads((ROOT / "web" / "fixtures" / "awards.json").read_text(encoding="utf-8"))["stats"]
    tiles = page.eval_on_selector_all("#tiles div", "els => els.map(e => [e.querySelector('dt').innerText, e.querySelector('dd').innerText])")
    assert [v for _, v in tiles][0] == str(st["totals"]["cooks"]) and [k for k, _ in tiles] == [
        "counted cooks", "hours from roast in to pull", "pounds roasted"]
    assert "average miss" in page.locator("#byCut li").first.inner_text()      # the forecast's average miss for the cut (#66)
    assert re.search(r"average miss [\d.]+ min \(\d+ cooks?\)", page.locator("#byCut li").first.inner_text())
    assert page.locator("#byCut li").count() == len(st["by_cut"]) and page.locator("#byMonth li").count() == len(st["by_month"])
    assert page.locator("#byMonth li b").first.inner_text() == st["by_month"][-1]["label"]      # newest month first
    assert page.locator("#bests li").count() == len(st["records"])
    assert page.inner_text("#streakLine") == f"Weekly streak: {st['streak']['current']} weeks now. Best: {st['streak']['best']} weeks."
    heaviest = page.locator("#bests li", has_text="Heaviest roast")
    assert "lb" in heaviest.inner_text() and "debrief.html?cook=" in heaviest.locator("a").get_attribute("href")
    # nothing here reads as a loss
    text = page.inner_text("#numSec").lower() + page.inner_text("#bestSec").lower()
    assert not any(w in text for w in ("missed", "worst", "lost", "broken"))
    page.close()
    assert not problems, "\n".join(problems)


def test_every_record_link_opens_its_cook_in_the_fixture(browser, site):   # #385
    page, problems = _open(browser, site, "record.html", 1280, 900)
    hrefs = page.eval_on_selector_all("#bests li a", "els => els.map(a => a.href)")
    assert len(hrefs) == 4
    for href in hrefs:
        page.goto(href)
        page.wait_for_function("document.body.innerText.includes('Cook this again') || document.body.innerText.includes('Could not load')", timeout=10000)
        text = page.inner_text("body")
        assert "Could not load" not in text, href
    page.close()


def test_the_second_cook_in_fixture_mode_does_not_replay_the_first(browser, site):   # #385
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.goto(f"{site}/index.html?fixture=1&play=1&cook=2026-12-24_1455_loin")
    page.wait_for_selector("text=No active cook", timeout=10000)
    assert page.evaluate("document.querySelector('#count')?.textContent") in (None, "-:--:--", "")
    page.goto(f"{site}/index.html?fixture=1&play=1&cook=2026-12-24_1340_xmas")
    page.wait_for_function("document.querySelector('#count') && document.querySelector('#count').textContent !== '-:--:--'", timeout=10000)
    page.close()


@pytest.mark.parametrize("width", [390, 1280])
def test_by_cut_rows_do_not_overlap(browser, site, width):
    page, problems = _open(browser, site, "record.html", width, 900)
    rows = page.eval_on_selector_all("#byCut li *", "els => els.map(e => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; })")
    assert rows
    for i, a in enumerate(rows):
        for b in rows[i + 1:]:
            assert a[2] <= b[0] + 1 or b[2] <= a[0] + 1 or a[3] <= b[1] + 1 or b[3] <= a[1] + 1, (a, b)
    page.close()
    assert not problems, "\n".join(problems)


def test_record_page_on_a_phone_does_not_overflow(browser, site):
    page, problems = _open(browser, site, "record.html", 390, 844)
    assert page.locator(".trophy").count() > 5
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1")
    page.close()
    assert not problems, "\n".join(problems)


def test_the_menu_links_to_record_and_marks_it_when_there(browser, site):
    page, _ = _open(browser, site, "record.html", 1280, 900)
    links = {t: (h, c) for t, h, c in _rail(page)}
    assert "record.html" in links["Record"][0] and links["Record"][1] == "page"
    page.close()


def test_notifications_page_hides_info_until_asked_and_links_each_alert_to_its_cook(browser, site):
    fx = json.loads((ROOT / "web" / "fixtures" / "notices.json").read_text(encoding="utf-8"))
    page, problems = _open(browser, site, "notifications.html", 1280, 900)
    quiet = [n for n in fx["cooks"] + fx["app"] if n["level"] != "info"]
    assert page.locator(".alerts li").count() == len(quiet)
    assert all(w in page.inner_text("main") for w in ("Alarm", "Warning"))      # the level is a word, not only a color
    with_cook = [n for n in quiet if n["cook_id"]]
    assert page.locator(".alerts li .meta").count() == len(with_cook)
    href = page.get_attribute(".alerts li .meta a:not(:has-text('Only'))[href*='debrief.html']", "href")
    assert "fixture=1" in href and "debrief.html?cook=" in href
    page.check("#showInfo")
    assert page.locator(".alerts li").count() == len(fx["cooks"]) + len(fx["app"])
    page.close()
    assert not problems, "\n".join(problems)


def test_notifications_page_on_a_phone_does_not_overflow_and_is_marked_in_the_menu(browser, site):
    page, problems = _open(browser, site, "notifications.html", 390, 844)
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1")
    assert page.inner_text("nav.rail a[aria-current=page] .t") == "Notifications"
    page.close()
    assert not problems, "\n".join(problems)


def test_a_debrief_lists_the_alerts_that_were_kept_for_the_cook(browser, site):
    fx = json.loads((ROOT / "web" / "fixtures" / "debrief.json").read_text(encoding="utf-8"))
    cid, deb = next((k, v) for k, v in fx["debriefs"].items() if v["alerts"])
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.goto(f"{site}/debrief.html?fixture=1&cook={cid}")
    page.wait_for_selector("#log li")
    kept = [x for x in deb["log"] if x["kind"] == "alert"]
    assert kept and page.locator("#log .k.warn, #log .k.alarm").count() == len(kept)
    assert all(page.inner_text("#debrief").count(a["text"]) == 1 for a in kept)      # in the log, and nowhere else
    page.close()


LOG_KINDS = {"Alerts": {"alert"}, "Phases": {"phase"}, "Readings": {"reading", "gap"}, "Oven": {"setpoint", "door"}, "Notes": {"note"}}


def _debrief_with_log(browser, site, w, h, change=None):
    """The first cook of the fixture, its log changed by `change(log)`."""
    fx = json.loads((ROOT / "web" / "fixtures" / "debrief.json").read_text(encoding="utf-8"))
    cid = "20261126-1410-simulated-roast"      # the one cook of the fixture with a full log
    deb = fx["debriefs"][cid]
    if change:
        deb["log"] = change(deb["log"])
    page = browser.new_page(viewport={"width": w, "height": h}, timezone_id="America/Los_Angeles")
    page.route("**/fixtures/debrief.json", lambda r: r.fulfill(json=fx))
    page.goto(f"{site}/debrief.html?fixture=1&cook={cid}")
    page.wait_for_selector("#debrief:not([hidden])")
    return page, deb["log"]


def test_the_debrief_log_is_in_order_and_filters_by_keyboard(browser, site):   # #212
    page, entries = _debrief_with_log(browser, site, 1280, 900)
    rows = page.locator("#log li")
    assert rows.count() == len(entries)
    first = [t.replace("\n", " ") for t in rows.all_inner_texts()]
    assert "2:13 PM" in first[0] and "Low roast started" in first[0] and "6:01 PM" in first[-1] and "Served" in first[-1]
    text = page.inner_text("#log")
    for said in ("Set to 250°F", "Door opened", "Oven: 262°F", "No reading from tp08s-2 for 9 min", "Roast pulled, rest started"):
        assert said in text, said
    assert page.locator("#log h3").count() == 0                      # one day: no day headings
    page.focus("#logFilter button")
    for name, kinds in LOG_KINDS.items():
        page.keyboard.press("Tab")
        page.keyboard.press("Enter")
        n = sum(x["kind"] in kinds for x in entries)
        assert n and rows.count() == n, name
        assert page.evaluate("document.activeElement.textContent") == name                    # the focus stays on the filter
        assert page.locator("#logFilter [aria-pressed=true]").all_inner_texts() == [name]
        assert page.inner_text("#logCount") == f"{n} of {len(entries)} entries"               # announced (role=status)
    page.click("#logFilter button:text-is('All')")
    assert rows.count() == len(entries)
    page.close()


def test_the_debrief_says_what_changed_in_the_plan(browser, site):   # #132
    page, _ = _debrief_with_log(browser, site, 1280, 900)
    log = page.inner_text("#log")
    assert "Dinner time changed from 6:15 PM to 6:45 PM" in log and "Planned rest changed from 30 min to 40 min" in log
    assert "Dinner target 6:45 PM, changed from 6:15 PM at 4:00 PM" in page.inner_text("#times")
    assert "Plan 40 min of rest, changed from 30 min at 4:01 PM" in page.inner_text("#phases")
    assert "Pull temperature" not in page.inner_text("#times")
    page.close()

    def more(log):
        def x(t, field, old, new):
            return {"t": f"2026-11-26T{t}:00-08:00", "kind": "plan", "field": field, "old": old, "new": new}
        return [*log, x("16:30", "pull_temp_f", 121.6, 118.0), x("16:31", "serve_temp_f", 130, None), x("16:32", "serve_temp_f", None, 131),
                x("16:33", "low_oven_f", 225.2, 224.9), x("16:34", "dinner_time", "2026-11-26T23:00:00-08:00", "2026-11-27T01:00:00-08:00"),
                x("23:30", "rest_min", 40, 20)]            # long after the cook: in the log, not beside the rest
    page, _ = _debrief_with_log(browser, site, 390, 844, more)
    log = page.inner_text("#log")
    for said in ("Pull temperature changed from 122°F to 118°F", "Serving temperature removed, was 130°F", "Serving temperature set to 131°F",
                 "Planned oven temperature changed from 225.2°F to 224.9°F", "from Thu, Nov 26, 2026, 11:00 PM to Fri, Nov 27, 2026, 1:00 AM",
                 "Planned rest changed from 40 min to 20 min"):
        assert said in log, said
    assert "Changed from 122°F at 4:30 PM" in page.inner_text("#times") and "Plan 40 min of rest, changed from 30 min" in page.inner_text("#phases")
    assert page.evaluate("document.documentElement.scrollWidth") <= 391
    page.close()


def test_the_debrief_log_past_midnight_repeated_alarms_and_empty_filters(browser, site):
    def night(log):
        return [{"t": "2026-11-26T23:50:00-08:00", "kind": "phase", "phase": "low_roast", "from": None},
                {"t": "2026-11-27T00:10:00-08:00", "kind": "alert", "level": "alarm", "text": "PULL NOW: pull temperature reached.",
                 "count": 4, "last_t": "2026-11-27T00:25:00-08:00"},
                {"t": None, "kind": "alert", "level": "warn", "text": "no time", "count": 1, "last_t": None}]
    page, _ = _debrief_with_log(browser, site, 390, 844, night)
    days = page.locator("#log h3").all_inner_texts()
    assert len(days) == 3 and "26" in days[0] and "27" in days[1] and days[2] == "Time unknown"
    assert "Sounded 4 times, last at 12:25 AM" in page.inner_text("#log")
    page.click("#logFilter button:text-is('Oven')")
    assert page.locator("#log li, #log h3").count() == 0 and page.inner_text("#logCount") == "No set points or door openings."
    page.close()


def test_a_long_debrief_log_fits_a_phone(browser, site):
    page, entries = _debrief_with_log(browser, site, 390, 844, lambda log: log * 12 + [
        {"t": log[-1]["t"], "kind": "alert", "level": "warn", "text": "w" * 500, "count": 1, "last_t": log[-1]["t"]}])
    assert page.locator("#log li").count() == len(entries)
    assert page.evaluate("document.documentElement.scrollWidth") <= 391
    assert page.evaluate("[...document.querySelectorAll('#logFilter button')].every(b => b.scrollWidth <= b.clientWidth && b.offsetHeight >= 44)")
    assert page.evaluate("new Set([...document.querySelectorAll('#logFilter button')].map(b => b.offsetTop)).size") == 1    # one row
    page.set_viewport_size({"width": 320, "height": 700})        # a narrower one wraps, and still shows every label
    assert page.evaluate("document.documentElement.scrollWidth") <= 321
    assert page.evaluate("""[...document.querySelectorAll('#logFilter button')].every(b => b.scrollWidth <= b.clientWidth
        && b.getBoundingClientRect().right <= document.querySelector('#logFilter').getBoundingClientRect().right)""")
    page.close()


def _night_cook(hub):
    """A finished cook from 10:30 PM on March 1 to 12:20 AM on March 2, in the browser's zone."""
    from roastcmd.models import Phase, PhaseEvent, Roast
    from roastcmd.profiles import plan_for
    t = datetime(2026, 3, 1, 22, 30, tzinfo=timezone(timedelta(hours=-8)))
    cid = hub.store.create(Roast(3.5, 9, 13, bone_in=False, cut="pork_loin"), plan_for("pork-loin"), t, "night")
    for m, phase in ((0, Phase.LOW_ROAST), (90, Phase.REST), (110, Phase.DONE)):
        hub.store.append_event(cid, PhaseEvent(t + timedelta(minutes=m), phase, None, ""))
    return cid


def _open_night(browser, base, cid, key=True, w=390, zone="America/Los_Angeles"):
    page = browser.new_page(viewport={"width": w, "height": 844}, timezone_id=zone)
    page.goto(f"{base}/debrief.html?cook={cid}" + (f"&key={LIVE_KEY}" if key else ""))
    page.wait_for_selector("#debrief:not([hidden])")
    return page


def _add_note(page, time, text):
    page.click("#noteAddBtn")
    page.fill("#noteTime", time)
    page.fill("#noteText", text)
    page.click("#noteForm button[type=submit]")


def test_a_note_with_a_time_is_added_corrected_and_deleted_in_the_log(browser, live_one_oven):   # #463
    from roastcmd import debrief, timed_notes
    base, hub, _ = live_one_oven
    cid = _night_cook(hub)
    page = _open_night(browser, base, cid)
    focus = lambda: page.evaluate("[document.activeElement.id, document.activeElement.textContent]")   # noqa: E731
    evil = "<img src=x onerror='window.hit=1'> water\nin the pan"
    page.click("#logFilter button:text-is('Oven')")
    page.click("#noteAddBtn")
    assert focus()[0] == "noteTime" and page.input_value("#noteDay") == "2026-03-01" and page.is_hidden("#noteDelete")
    page.fill("#noteTime", "00:05")                                  # after midnight: the cook's second day
    assert page.input_value("#noteDay") == "2026-03-02"
    page.fill("#noteText", evil)
    page.click("#noteForm button[type=submit]")
    page.wait_for_function("document.querySelector('#noteMsg').textContent === 'Note saved'")
    assert focus()[1] == "Edit" and page.is_hidden("#noteForm")
    assert page.locator("#logFilter [aria-pressed=true]").inner_text() == "All"                  # Oven would hide it
    row = page.locator("#log li", has_text="in the pan")
    assert evil in row.inner_text() and "12:05 AM" in row.inner_text() and page.locator("#log img").count() == 0
    assert page.evaluate("window.hit") is None
    folder = hub.store.path(cid)
    assert timed_notes.read(folder)[0]["t"].isoformat() == "2026-03-02T00:05:00-08:00"
    shown = page.locator("#log li").all_inner_texts()
    page.reload()
    page.wait_for_selector("#log li")
    assert page.locator("#log li").all_inner_texts() == shown                                    # the page's order is the server's
    under = lambda d: page.locator(f"#log h3:has-text('Mar {d}') + ol").inner_text()   # noqa: E731
    assert "in the pan" in under(2) and "in the pan" not in under(1)                             # and under its own day
    page.keyboard.press("Tab")
    page.focus("#log button")
    page.keyboard.press("Enter")
    assert page.input_value("#noteTime") == "00:05" and page.input_value("#noteText") == evil and focus()[0] == "noteText"
    page.fill("#noteText", "water in the pan")
    page.fill("#noteTime", "23:00")                                  # back before midnight: the day follows the time
    assert page.input_value("#noteDay") == "2026-03-01"
    page.click("#noteForm button[type=submit]")
    page.wait_for_selector("#log li:has-text('11:00 PM') >> text=water in the pan")
    assert "in the pan" in under(1) and "in the pan" not in under(2)
    assert page.evaluate("document.documentElement.scrollWidth") <= 391
    page.click("#log button")
    page.click("#noteDelete")
    page.wait_for_function("document.querySelector('#noteMsg').textContent === 'Note deleted'")
    assert focus()[0] == "noteAddBtn" and page.locator("#log button").count() == 0
    assert timed_notes.read(folder) == [] and debrief.read_notes(folder) == ""
    page.close()


def test_a_note_put_on_another_day_stays_on_it_when_its_time_changes(browser, live_one_oven):
    base, hub, _ = live_one_oven
    page = _open_night(browser, base, _night_cook(hub))
    page.click("#noteAddBtn")
    page.fill("#noteDay", "2026-03-04")
    page.fill("#noteTime", "18:00")
    page.fill("#noteText", "leftovers")
    page.click("#noteForm button[type=submit]")
    page.click("#log button")
    page.fill("#noteTime", "19:00")
    assert page.input_value("#noteDay") == "2026-03-04"
    page.close()


def test_a_failed_or_repeated_save_keeps_the_typed_note_and_makes_one(browser, live_one_oven):
    from roastcmd import timed_notes
    base, hub, _ = live_one_oven
    cid = _night_cook(hub)
    page = _open_night(browser, base, cid)

    def lost(route):            # the server saves it, and the answer never arrives
        route.fetch()
        route.abort()
    page.route("**/timed_notes", lost)
    _add_note(page, "23:00", "typed once")
    page.wait_for_function("document.querySelector('#noteMsg').textContent === 'Not saved: server unreachable'")
    assert page.is_visible("#noteForm") and page.input_value("#noteText") == "typed once"
    page.unroute("**/timed_notes")
    page.evaluate("() => { const b = document.querySelector('#noteForm button[type=submit]'); b.click(); b.click(); }")
    page.wait_for_function("document.querySelector('#noteMsg').textContent === 'Note saved'")
    assert [n["text"] for n in timed_notes.read(hub.store.path(cid))] == ["typed once"]
    page.click("#log button")                           # typed text is not dropped by opening another form
    page.fill("#noteText", "half typed")
    page.click("#log button")
    assert page.inner_text("#noteMsg") == "Save or cancel this note first." and page.input_value("#noteText") == "half typed"
    page.click("#noteCancel")
    assert "typed once" in page.inner_text("#log") and page.inner_text("#noteMsg") == ""
    page.click("#noteAddBtn")
    page.fill("#noteTime", "23:00")
    page.fill("#noteText", "   ")
    page.click("#noteForm button[type=submit]")
    assert page.inner_text("#noteMsg") == "Not saved: the note is empty"
    page.close()


def test_a_note_changed_or_deleted_on_another_device(browser, live_one_oven):
    from roastcmd import timed_notes
    base, hub, _ = live_one_oven
    cid = _night_cook(hub)
    a, b = _open_night(browser, base, cid), None
    _add_note(a, "23:00", "first")
    a.wait_for_selector("#log button")
    b = _open_night(browser, base, cid)
    for p, text in ((a, "from a"), (b, "from b")):
        p.click("#log button")
        p.fill("#noteText", text)
    a.click("#noteForm button[type=submit]")
    a.wait_for_selector("#log li:has-text('from a')")
    b.click("#noteForm button[type=submit]")
    b.wait_for_function("document.querySelector('#noteMsg').textContent.includes('changed since you opened it')")
    assert "from a" in b.inner_text("#log") and b.input_value("#noteText") == "from b"
    b.click("#noteForm button[type=submit]")                        # seen, and meant
    b.wait_for_selector("#log li:has-text('from b')")
    folder = hub.store.path(cid)
    b.click("#log button")
    b.fill("#noteText", "again")
    (n,) = timed_notes.read(folder)
    timed_notes.delete(folder, n["id"], {"t": n["t"].isoformat(), "text": n["text"]})
    b.click("#noteForm button[type=submit]")
    b.wait_for_function("document.querySelector('#noteMsg').textContent.includes('deleted since you opened it')")
    assert b.is_hidden("#noteDelete") and b.locator("#log button").count() == 0
    b.click("#noteForm button[type=submit]")
    b.wait_for_selector("#log li:has-text('again')")
    assert [x["text"] for x in timed_notes.read(folder)] == ["again"]
    a.close()
    b.close()


def test_a_note_seen_from_another_time_zone_and_without_the_key(browser, live_one_oven):
    from roastcmd import timed_notes
    base, hub, _ = live_one_oven
    cid = _night_cook(hub)
    folder = hub.store.path(cid)
    t = "2026-03-01T23:00:42-08:00"
    timed_notes.save(folder, {"id": "n-1", "t": t, "text": "seen"}, None, datetime.now(timezone.utc))
    page = _open_night(browser, base, cid, zone="America/New_York")
    assert "2:00 AM" in page.locator("#log li", has_text="seen").inner_text()       # as every time on the page
    page.click("#log button")
    assert (page.input_value("#noteTime"), page.input_value("#noteDay")) == ("02:00", "2026-03-02")
    page.fill("#noteText", "seen again")
    page.click("#noteForm button[type=submit]")
    page.wait_for_selector("#log li:has-text('seen again')")
    assert timed_notes.read(folder)[0]["t"].isoformat() == t                         # its text changed, not its time or zone
    page.close()
    page = _open_night(browser, base, cid, key=False)
    page.click("#logFilter button:text-is('Notes')")
    assert "seen again" in page.inner_text("#log")
    assert page.is_hidden("#noteAdd") and page.is_hidden("#noteForm") and page.locator("#log button").count() == 0
    page.close()


def test_alert_text_from_an_imported_cook_is_shown_as_text(browser, site):   # #220: a zip can come from anyone
    evil = "<img src=x onerror='window.hit=1'><b>bold</b>"
    fx = json.loads((ROOT / "web" / "fixtures" / "debrief.json").read_text(encoding="utf-8"))
    cid = next(iter(fx["debriefs"]))
    a = {"id": evil, "level": "warn", "text": evil, "t": "2026-12-24T15:55:00-08:00", "cook_id": cid, "cook_name": evil}
    fx["debriefs"][cid]["alerts"] = [a]
    fx["debriefs"][cid]["log"] = [{"t": a["t"], "kind": "alert", "level": "warn", "text": evil, "count": 1, "last_t": a["t"]},
                                  {"t": a["t"], "kind": "gap", "probe_id": evil, "end": a["t"], "minutes": 9}]
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.route("**/fixtures/debrief.json", lambda r: r.fulfill(json=fx))
    page.route("**/fixtures/notices.json", lambda r: r.fulfill(json={"cooks": [a], "app": [], "truncated": False}))
    for url, box in ((f"debrief.html?fixture=1&cook={cid}", "#log"), ("notifications.html?fixture=1", "#cookList"),
                     (f"notifications.html?fixture=1&cook={cid}", "main")):
        page.goto(f"{site}/{url}")
        page.wait_for_function("([box, s]) => document.querySelector(box).innerText.includes(s)", arg=[box, evil])
        assert page.locator(f"{box} img[src=x], {box} b:text-is('bold')").count() == 0
        assert page.evaluate("window.hit") is None
    page.close()


def test_an_alert_of_a_running_cook_opens_the_live_screen_and_a_finished_one_the_debrief(browser, site):
    ov = json.loads((ROOT / "web" / "fixtures" / "overview.json").read_text(encoding="utf-8"))["cooks"]
    page, _ = _open(browser, site, "notifications.html", 1280, 900)
    live = page.locator(f".alerts li:has(a[href*='cook={ov[0]['cook_id']}'])").first
    assert "live" in live.inner_text().lower() and "debrief.html" not in live.locator(".meta a").first.get_attribute("href")
    old = page.locator(".alerts li:has(a[href*='debrief.html'])").first
    assert "live" not in old.inner_text().lower()
    page.close()


def test_one_cooks_alerts_can_be_shown_alone_and_the_debrief_links_there(browser, site):
    fx = json.loads((ROOT / "web" / "fixtures" / "debrief.json").read_text(encoding="utf-8"))
    cid, deb = next((k, v) for k, v in fx["debriefs"].items() if v["alerts"])
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.goto(f"{site}/debrief.html?fixture=1&cook={cid}")
    page.wait_for_selector("#alertLink:not([hidden])")
    page.click("#alertLink")
    page.wait_for_selector("#scope:not([hidden])")
    page.wait_for_selector(".alerts li")
    assert page.locator("#cookList .alerts li").count() == sum(1 for a in deb["alerts"] if a["level"] != "info")
    assert all(cid in h for h in page.eval_on_selector_all(".alerts li .meta a", "as => as.map(a => a.href)"))
    assert page.is_hidden("#appSec")                        # the app's own alerts belong to no cook
    page.click("#scope a:has-text('Show all')")
    page.wait_for_function("document.querySelectorAll('.alerts li').length > %d" % len(deb["alerts"]))
    page.close()


def test_in_sight_still_fails_for_an_alarm_that_stays_covered(browser):
    """The wait added for #150 must not turn a real covered alarm into a pass."""
    page = browser.new_page(viewport={"width": 400, "height": 300})
    page.set_content("<b id=a style='position:absolute;top:10px;left:10px'>PULL NOW</b>"
                     "<div style='position:fixed;inset:0;background:#000'></div><i id=b style='position:fixed;top:50px;left:10px;z-index:5'>shown</i>")
    assert not _in_sight(page, "#a", wait_ms=400)
    assert _in_sight(page, "#b", wait_ms=400)
    page.close()


def test_one_cooks_alerts_come_from_that_cooks_own_list_and_hidden_info_is_not_asked_for(browser, site):
    """#213 review: ?cook= must not filter the newest 300 of all cooks, and hidden info messages must not use up the limit."""
    asked = []
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    body = {"cook_id": "old", "notices": [{"id": "old/n1", "level": "warn", "text": "Probe dropped out", "t": "2026-01-02T18:00:00+00:00",
                                           "cook_id": "old", "cook_name": "Old roast"}]}
    page.route("**/api/**", lambda r: (asked.append(r.request.url), r.fulfill(json=body if "/notices" in r.request.url and "cooks/old" in r.request.url
                                                                              else {"cooks": [], "app": [], "truncated": False}))[1])
    page.goto(f"{site}/notifications.html?cook=old")
    page.wait_for_selector("#cookList .alerts li")
    assert "Probe dropped out" in page.inner_text("#cookList")
    assert any("/api/cooks/old/notices" in u for u in asked) and not any(u.endswith("/api/notices") or "/api/notices?" in u for u in asked)
    page.close()
    asked.clear()
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.route("**/api/**", lambda r: (asked.append(r.request.url), r.fulfill(json={"cooks": [], "app": [], "truncated": False}))[1])
    page.goto(f"{site}/notifications.html")
    page.wait_for_selector("#cookList .rc-empty")
    assert any("/api/notices?info=0" in u for u in asked)


# ---------------------------------------------------------------- custom pull temperature on the setup page (#125)
def _pressed(page) -> list[str]:
    return page.locator('#pull button[aria-pressed="true"]').all_inner_texts()


def test_setup_takes_a_custom_pull_temperature_from_the_keyboard(browser, site):
    page, problems = _open(browser, site, "setup.html", 1280, 900)
    assert _pressed(page) == ["118°"] and page.is_hidden("#pullIn")
    page.focus('#pull button[data-v="130"]')
    page.keyboard.press("Tab")
    page.keyboard.press("Enter")                       # Custom: the empty field opens with the focus in it
    assert _pressed(page) == ["Custom"] and page.evaluate("document.activeElement.id") == "pullIn"
    assert page.get_by_label("Custom pull temperature").input_value() == ""
    assert page.inner_text("#ans") == "--" and "118" not in page.inner_text("#ansP")
    page.keyboard.type("122")
    page.wait_for_function("document.querySelector('#ansP').textContent.includes('to 122°F')")
    assert "Medium-rare" not in page.inner_text("#pullHint")          # no words borrowed from 120 or 125
    assert page.inner_text("#pullWarn") == "" and page.get_attribute("#pullIn", "aria-invalid") == "false"
    page.fill("#dinner", "18:00")
    page.wait_for_function("document.querySelector('#sched').textContent.includes('Core reaches 122°F')")
    assert "122°F ·" not in page.inner_text("#sched")
    page.fill("#pullIn", "120")                        # exactly a preset: its own words are right
    assert page.inner_text("#pullHint") == "Medium-rare" and _pressed(page) == ["Custom"]
    page.click('#pull button[data-v="125"]')
    assert _pressed(page) == ["125°"] and page.is_hidden("#pullIn")
    page.close()
    assert not problems, problems


def test_setup_custom_pull_does_not_follow_to_another_profile(browser, site):
    page, problems = _open(browser, site, "setup.html", 1280, 900)
    for typed in ("122", ""):
        page.select_option("#profile", "prime-rib-cold-start")
        page.click('#pull button[data-v="custom"]')
        page.fill("#pullIn", typed)
        page.select_option("#profile", "roast-chicken")
        page.wait_for_function("document.querySelector('#ansP').textContent.includes('to 160°F')")
        assert _pressed(page) == ["160°"] and page.is_hidden("#pullIn") and page.input_value("#pullIn") == ""
    page.click('#pull button[data-v="custom"]')
    page.fill("#pullIn", "158")                        # no server here: say that the pull was not checked
    page.wait_for_function("document.querySelector('#pullHint').textContent.includes('has not been checked')")
    hint = page.inner_text("#pullHint")
    assert "Check for 165°F before carving" in hint and "Rises to 165" not in hint
    page.close()
    assert not problems, problems


def test_setup_custom_pull_field_has_the_servers_limits(browser, site):
    from roastcmd.limits import PULL_TEMP_F
    page, _ = _open(browser, site, "setup.html", 1280, 900)
    assert (int(page.get_attribute("#pullIn", "min")), int(page.get_attribute("#pullIn", "max"))) == PULL_TEMP_F
    page.click('#pull button[data-v="custom"]')
    page.fill("#pullIn", "205")
    page.fill("#oven", "200")
    assert "can't reach 205°F" in page.inner_text("#pullWarn")
    page.close()


def test_setup_does_not_start_with_an_invalid_pull(browser, live_one_oven):
    base, hub, post = live_one_oven
    page, problems = _live_page(browser, 1280, 1000)
    bodies = _cook_posts(page)
    page.goto(f"{base}/setup.html?key={LIVE_KEY}")
    page.wait_for_function("!document.querySelector('#startBtn').disabled")
    page.click('#pull button[data-v="custom"]')
    assert page.is_disabled("#startBtn") and "pull temperature first" in page.inner_text("#msg")
    for bad in ("12", "89", "211", "1220", "122.5", "-122", "1e", ""):
        page.fill("#pullIn", "122")
        assert page.is_enabled("#startBtn") and page.inner_text("#msg") == ""
        page.press("#pullIn", "Control+a")
        page.keyboard.press("Backspace")
        page.keyboard.type(bad)
        assert page.is_disabled("#startBtn"), bad
        assert "whole number from 90 to 210" in page.inner_text("#pullWarn" if bad else "#pullHint"), bad
        assert page.get_attribute("#pullIn", "aria-invalid") == ("true" if bad else "false")
        page.wait_for_timeout(450)                     # past the preview delay: no plan for an older value comes back
        assert page.inner_text("#ans") == "--" and page.inner_text("#tbl") == ""
    page.fill("#pullIn", "122")
    page.click("#startBtn")
    page.wait_for_url("**/?cook=*", timeout=15000)
    assert [b["plan"]["pull_temp_f"] for b in bodies] == [122]
    page.click("#modalOk") if page.is_visible("#modalOk") else None
    page.wait_for_function("!document.querySelector('.planline').hidden")
    page.evaluate("document.querySelector('.planline').click()")
    page.wait_for_function("document.querySelector('#planPanel').textContent.includes('Pull at122°F')")
    page.wait_for_timeout(300)                         # the profiles, for the doneness words, load after it opens
    assert "Doneness" not in page.inner_text("#planPanel")
    assert not problems, problems
    page.close()


def test_setup_says_a_hot_oven_cooks_a_tapered_roast_unevenly(browser, live_one_oven):
    # #158: under the pull or the serving temperature, whichever is on the page. It never holds up Start.
    base, _, _ = live_one_oven
    page, problems = _live_page(browser, 1280, 1000)
    page.goto(f"{base}/setup.html?key={LIVE_KEY}")
    page.wait_for_function("!document.querySelector('#startBtn').disabled")
    page.select_option("#profile", "tri-tip")
    page.wait_for_function("document.querySelector('#ans').textContent.includes('at 250°F')")
    assert page.inner_text("#pullWarn") == ""              # the profile's own oven
    page.fill("#oven", "280")
    page.wait_for_function("document.querySelector('#pullWarn').textContent.includes('thin end')")
    assert "set the oven to 250 F" in page.inner_text("#pullWarn") and page.is_enabled("#startBtn")
    page.click('#by button[data-v="serve"]')
    page.fill("#serveIn", "130")
    page.wait_for_function("document.querySelector('#serveWarn').textContent.includes('thin end')")
    page.fill("#oven", "250")
    page.wait_for_function("document.querySelector('#serveWarn').textContent === ''")
    page.fill("#oven", "280")
    page.select_option("#profile", "prime-rib-preheated")  # an even roast
    page.fill("#oven", "250")
    page.wait_for_function("document.querySelector('#ans').textContent.includes('at 250°F')")
    assert page.inner_text("#pullWarn") == ""
    assert not problems, problems
    page.close()


@pytest.mark.parametrize("profile, unsafe, ok, safe", [
    ("roast-chicken", 155, 162, 165), ("pork-rib-roast", 135, 142, 145), ("pork-loin", 139, 142, 145)])
def test_setup_custom_pull_shows_the_engines_not_safe_warning(browser, live_one_oven, profile, unsafe, ok, safe):
    base, hub, post = live_one_oven
    page, problems = _live_page(browser, 1280, 1000)
    page.goto(f"{base}/setup.html?key={LIVE_KEY}")
    page.wait_for_function("!document.querySelector('#startBtn').disabled")
    page.select_option("#profile", profile)
    page.click('#pull button[data-v="custom"]')
    note = f"NOT SAFE: pulling at {unsafe} F may never reach {safe} F. Raise the pull temp to at least {safe - 5} F."
    page.fill("#pullIn", str(unsafe))
    page.wait_for_function("t => document.querySelector('#pullWarn').textContent === t", arg=note)
    assert f"Check for {safe}°F before carving" in page.inner_text("#pullHint") and "Simulated" not in page.inner_text("#pullHint")
    page.fill("#weight", "5")                          # another field: the warning stays while the plan is redone
    assert page.inner_text("#pullWarn") == note
    page.fill("#pullIn", str(ok))
    assert page.inner_text("#pullWarn") == ""          # at once, not a warning about the old number
    page.wait_for_function("t => document.querySelector('#ansP').textContent.includes(t)", arg=f"to {ok}°F")
    assert page.inner_text("#pullWarn") == ""
    page.fill("#pullIn", str(unsafe))
    page.wait_for_function("t => document.querySelector('#pullWarn').textContent === t", arg=note)
    page.click("#startBtn")
    page.wait_for_url("**/?cook=*", timeout=15000)
    cid = page.url.split("cook=")[1].split("&")[0]
    post(f"/api/cooks/{cid}/command", {"cmd": "in", "args": {}})
    page.wait_for_function("t => document.body.innerText.includes(t)", arg=note, timeout=20000)
    assert not problems, problems
    page.close()


def test_setup_says_what_the_time_range_counts_on(browser, live_one_oven):
    base, _, _ = live_one_oven
    page, problems = _live_page(browser, 1280, 1000)
    page.goto(f"{base}/setup.html?key={LIVE_KEY}")
    says = "t => document.querySelector('#rangeNote').textContent.includes(t)"
    page.fill("#dinner", "18:00")
    page.wait_for_function(says, arg="you follow the app's oven advice")
    page.fill("#dinner", "")
    page.wait_for_function(says, arg="the oven stays at one temperature")
    assert not problems, problems
    page.close()


@pytest.mark.parametrize("answer", ["late", "error", "never"])
def test_setup_start_waits_for_the_check_of_a_custom_pull(browser, live_one_oven, answer):
    """The NOT SAFE warning must be on the page before Start can be pressed; without an answer Start is let go."""
    base, hub, post = live_one_oven
    page, problems = _live_page(browser, 1280, 1000)
    held: list = []
    page.route("**/api/plan_preview*", lambda r: held.append(r) if "pull_temp_f=120" in r.request.url else r.continue_())
    page.goto(f"{base}/setup.html?key={LIVE_KEY}")
    page.wait_for_function("!document.querySelector('#startBtn').disabled")
    page.select_option("#profile", "roast-chicken")
    page.click('#pull button[data-v="custom"]')
    page.fill("#pullIn", "120")
    assert page.is_disabled("#startBtn") and "Checking this pull" in page.inner_text("#pullHint")
    for _ in range(100):
        if held:
            break
        page.wait_for_timeout(50)
    assert held and page.is_disabled("#startBtn")
    if answer == "late":
        held[0].continue_()
    elif answer == "error":
        held[0].abort()
    page.wait_for_function("!document.querySelector('#startBtn').disabled", timeout=15000)
    if answer == "late":
        assert page.inner_text("#pullWarn").startswith("NOT SAFE: pulling at 120 F")
        assert "Checking" not in page.inner_text("#pullHint")
    else:
        assert "has not been checked" in page.inner_text("#pullHint")
    assert not problems, problems
    page.close()


# ---------------------------------------------------------------- planning from a serving temperature (#357)
def test_setup_plans_from_a_serving_temperature(browser, live_one_oven):
    base, hub, post = live_one_oven
    page, problems = _live_page(browser, 1280, 1000)
    bodies = _cook_posts(page)
    page.goto(f"{base}/setup.html?key={LIVE_KEY}")
    page.wait_for_function("!document.querySelector('#startBtn').disabled")
    page.select_option("#profile", "roast-chicken")
    assert page.is_hidden("#byFld")                                    # a bird can't have one
    page.select_option("#profile", "pork-rib-roast")
    page.fill("#dinner", "18:00")
    page.click('#by button[data-v="serve"]')
    assert page.is_hidden("#pullFld") and page.evaluate("document.activeElement.id") == "serveIn"
    assert page.is_disabled("#startBtn") and "serving temperature first" in page.inner_text("#msg")
    page.fill("#serveIn", "140")
    assert page.is_disabled("#startBtn") and "must reach 145°F" in page.inner_text("#serveWarn")
    page.fill("#serveIn", "150")
    page.wait_for_function("/Pull at 1[34]\\d°F, serve at 150°F after the rest and the sear/.test(document.querySelector('#serveHint').textContent)")
    assert "Core reaches 1" in page.inner_text("#sched") and page.inner_text("#msg") == ""
    page.click('#by button[data-v="pull"]')                            # back again: the preset as it was
    page.wait_for_function("document.querySelector('#sched').textContent.includes('Core reaches 140°F')")
    page.click('#by button[data-v="serve"]')
    page.wait_for_function("/Core reaches 1[34]\\d°F/.test(document.querySelector('#sched').textContent) && !document.querySelector('#sched').textContent.includes('Core reaches 140°F')")
    page.click("#startBtn")
    page.wait_for_url("**/?cook=*", timeout=15000)
    assert bodies[0]["plan"]["serve_temp_f"] == 150 and "pull_temp_f" not in bodies[0]["plan"]
    if page.is_visible("#modalOk"):
        page.click("#modalOk")
    page.wait_for_function("/to 1[34]\\d°F/.test(document.querySelector('.planline').textContent)", timeout=20000)
    assert "serve at 150°F" in page.inner_text(".planline")
    page.evaluate("document.querySelector('.planline').click()")
    page.wait_for_function("document.querySelector('#planPanel').textContent.includes('Serve at150°F')")
    page.keyboard.press("Escape")
    page.click("#ctlBtn")                                              # change it, then type a pull temp instead
    page.fill("#svIn", "160")
    page.click("#svBtn")
    page.click("#modalOk")
    page.wait_for_function("document.querySelector('.planline').textContent.includes('serve at 160°F')", timeout=20000)
    page.fill("#ptIn", "142")
    page.click("#ptBtn")
    assert "no longer planned from the serving temperature" in page.inner_text("#modalQ")
    page.click("#modalOk")
    page.wait_for_function("/to 142°F/.test(document.querySelector('.planline').textContent)", timeout=20000)
    assert "serve at" not in page.inner_text(".planline")
    assert not problems, problems
    page.close()


@pytest.mark.parametrize("page_name,w,where", [("index.html", 1280, "#pullat"), ("phone.html", 390, "#rec")])
def test_the_rest_says_when_it_is_at_the_serving_temperature(browser, site, page_name, w, where):
    page, problems = _open(browser, site, page_name, w, 860)
    _change(page, """st.phase = 'rest'; st.plan.serve_temp_f = 130; st.plan.sear_min = 0;
                     st.prediction.fitted_params.at_serve_temp = false;""")
    assert "Carve now" not in page.inner_text(where)
    _change(page, "st.prediction.fitted_params.at_serve_temp = true;")
    assert "Carve now: at the serving temperature (130°F)" in page.inner_text(where)
    assert not problems, problems
    page.close()


# ---------------------------------------------------------------- the meat axis of the temperature chart (#127)
_AXIS_JS = """async ([series, pull, prev]) => { const { axisTemps, meatAxis } = await import('/js/axis.js');
    return meatAxis(series.flatMap(s => axisTemps(s.map(([m, t]) => [m * 60000, t]))), pull, prev); }"""


def test_meat_axis_fits_the_readings_and_keeps_the_pull_in_view(browser, site):
    page = browser.new_page()
    page.goto(f"{site}/index.html?fixture=1")
    axis = lambda series, pull=118, prev=None: page.evaluate(_AXIS_JS, [series, pull, prev])   # noqa: E731
    flat = lambda t, n=20: [[m, t] for m in range(n)]   # noqa: E731
    assert axis([]) == [30, 120] and axis([], None) == [30, 140]          # nothing read yet
    assert axis([[[0, 38.0]]]) == [30, 120]                              # one reading, cold
    assert axis([flat(110), flat(112)]) == [90, 120]                     # two probes near the pull: at least 30 F
    assert axis([flat(70), flat(110)]) == [60, 120]                      # far apart: both in view
    lo, hi = axis([flat(131)])                                           # the rest rises above the pull
    assert lo < 118 and 131 < hi <= 135
    assert axis([[[0, 50.0], [45, 90.0], [90, 112.0]]]) == [40, 120]     # typed readings, far apart in time, all count
    # one bad packet does not move it, a change that lasts does
    assert axis([[*flat(105), [20, 5.0], [21, 105.0], [22, 230.0], [23, 105.0]]]) == axis([flat(105)])
    assert axis([[*flat(105), [20, 140.0], [21, 141.0]]])[1] >= 141
    page.close()


def test_meat_axis_moves_in_steps_and_does_not_flicker(browser, site):
    page = browser.new_page()
    page.goto(f"{site}/index.html?fixture=1")
    seen = page.evaluate("""async () => { const { meatAxis } = await import('/js/axis.js');
        const run = lows => { let a = null; const out = []; for (const [lo, hi] of lows) { const n = meatAxis([lo, hi], 118, a); if (!a || n[0] !== a[0] || n[1] !== a[1]) out.push(n); a = n; } return out; };
        const wobble = c => Array.from({ length: 200 }, (_, i) => [c + (i % 2 ? .9 : -.9), c + 2]);
        const flicker = []; for (let c = 35; c < 150; c += .25) flicker.push(run(wobble(c)).length);
        return { flicker: Math.max(...flicker), rise: run(Array.from({ length: 1000 }, (_, i) => [38 + i * .08, 45 + i * .08])) }; }""")
    assert seen["flicker"] <= 2          # noise of about 2 F settles after one step at most, at any temperature
    lows = [a[0] for a in seen["rise"]]
    assert lows == sorted(lows) and len(seen["rise"]) <= 9, seen["rise"]   # an 80 F rise: a few steps, one way
    page.close()


_CHART_JS = """() => {
    const px = t => { const m = [...document.querySelectorAll('#tsvg text[text-anchor=end]')].filter(e => /^\\d+°$/.test(e.textContent));
        const big = Math.max(...m.map(e => +e.getAttribute('font-size'))); return m.filter(e => +e.getAttribute('font-size') === big).map(e => [parseInt(e.textContent), +e.getAttribute('y')]); };
    const g = px().sort((a, b) => a[0] - b[0]), [a, b] = [g[0], g[g.length - 1]];
    const boxes = [...document.querySelectorAll('#tsvg text.lb')].map(e => [e.textContent, e.getBoundingClientRect()]);
    const hit = []; boxes.forEach(([n, r], i) => boxes.slice(i + 1).forEach(([m, q]) => {
        if (r.left < q.right - 1 && q.left < r.right - 1 && r.top < q.bottom - 4 && q.top < r.bottom - 4) hit.push([n, m]); }));
    return { lo: a[0], hi: b[0], perDeg: (a[1] - b[1]) / (b[0] - a[0]), gaps: g.slice(1).map((v, i) => g[i][1] - v[1]), hit,
             pull: boxes.some(([n]) => n.startsWith('Pull 118')), dots: document.querySelectorAll('#tsvg circle').length }; }"""


@pytest.mark.parametrize("w,h", [(1512, 860), (1280, 720), (390, 844)])
def test_chart_gives_the_meat_more_room_and_a_larger_view(browser, site, w, h):
    page, problems = _fixture_cook(browser, site, w, h, lambda st: None)
    small = page.evaluate(_CHART_JS)
    # before #127 the axis ran from 30 to 140 F: 0.92, 0.68 and 1.42 px per degree at these sizes
    assert small["perDeg"] > {1512: 1.5, 1280: 1.1, 390: 2.3}[w]
    assert small["pull"] and small["dots"] == 3 and not small["hit"] and min(small["gaps"]) >= 14, small
    assert _big_icon(page) == 0
    page.focus("#bigBtn")
    page.keyboard.press("Enter")
    _chart_settled(page)
    big = page.evaluate(_CHART_JS)
    assert big["lo"] <= 38 and big["perDeg"] > 3 and not big["hit"], big      # the whole cook, and still larger
    assert page.evaluate("document.documentElement.scrollWidth") <= w + 1
    assert _big_state(page) == ("Larger temperature chart of the whole cook", "true") and page.is_visible("#count")
    assert _big_icon(page) == 1
    box = page.locator("#bigBtn").bounding_box()
    assert (box["width"], box["height"]) == ((44, 44) if w <= 900 else (36, 26)), box
    assert page.get_attribute("#bigBtn", "title") == "Back to the normal chart (Escape)"
    page.keyboard.press("Escape")
    assert page.get_attribute("#bigBtn", "title") == "Larger chart of the whole cook"
    _chart_settled(page)
    assert _big_state(page) == ("Larger temperature chart of the whole cook", "false") and page.evaluate("document.activeElement.id") == "bigBtn"
    assert page.evaluate(_CHART_JS)["perDeg"] == pytest.approx(small["perDeg"])
    page.close()
    assert not problems, problems


def test_enlarged_chart_does_not_turn_the_sound_icon_over(browser, site):
    page, problems = _open(browser, site, "index.html", 1512, 860)
    _fake_fullscreen(page)
    page.evaluate("import('/js/alerts.js').then(a => a.soundApi.set(true))")
    page.wait_for_selector(".snd svg")
    page.click("#bigBtn")
    assert page.get_attribute("#bigBtn", "aria-pressed") == "true"
    assert page.locator(".snd").get_attribute("aria-pressed") == "true"
    assert page.eval_on_selector(".snd svg", "e => getComputedStyle(e).transform") == "none"
    assert page.eval_on_selector_all("#bigBtn svg", "l => l.map(e => getComputedStyle(e).transform)") == ["none", "none"]
    assert not problems, problems
    page.close()


def _big_state(page):
    return page.get_attribute("#bigBtn", "aria-label"), page.get_attribute("#bigBtn", "aria-pressed")


def _big_icon(page):
    """The one icon on the button, with no word beside it: 0 is enlarge, 1 is shrink."""
    assert page.text_content("#bigBtn") == ""
    widths = page.eval_on_selector_all("#bigBtn svg", "l => l.map(e => e.getBoundingClientRect().width)")
    assert sorted(widths) == [0, 24], widths
    return widths.index(24)


@pytest.mark.parametrize("w,h,least,icon", [(1920, 1080, (37, 26), 24), (2560, 1440, (50, 27), 24), (3840, 2160, (75, 41), 48)])
def test_chart_button_grows_with_a_large_screen(browser, site, w, h, least, icon):
    page, _ = _fixture_cook(browser, site, w, h, lambda st: None)
    box, svg = page.locator("#bigBtn").bounding_box(), page.locator("#bigBtn svg").first.bounding_box()
    page.close()
    assert box["width"] >= least[0] and box["height"] >= least[1], box
    assert (svg["width"], svg["height"]) == (icon, icon)


@pytest.mark.parametrize("note,shown", [(PULL_NOW, ".alarmcard b"), (NOT_SAFE, "#notes .note span")])
def test_larger_chart_never_hides_an_alarm(browser, site, note, shown):
    page = _open_state(browser, site, "index.html", 1512, 860, _state(), "#bigBtn")
    page.click("#bigBtn")
    _change(page, f"st.prediction.notes = [{json.dumps(NOTE[note])}]")
    assert note in page.locator(shown).all_inner_texts() and _in_sight(page, shown), _why_hidden(page, shown)
    # Escape closes what is on top first, and only that
    for opener, top in (("#ctlBtn", ".drawer.open"), ("#planLine", "dialog.plan[open]")):
        page.locator(opener).first.click()
        page.wait_for_selector(top)
        page.keyboard.press("Escape")
        page.wait_for_selector(top, state="hidden")
        assert _big_state(page) == ("Larger temperature chart of the whole cook", "true"), opener
    page.keyboard.press("Escape")
    assert _big_state(page) == ("Larger temperature chart of the whole cook", "false")
    page.close()


def test_chart_draws_with_no_readings_one_probe_and_after_the_pull(browser, site):
    def none(st):
        st["readings"] = []

    def single(st):
        st["readings"] = [r for r in st["readings"] if r["probe_id"] == "tp08s-1"]
        st["probes"] = [p for p in st["probes"] if p["probe_id"] == "tp08s-1"]

    def rest(st):
        st["phase"] = "rest"
        st["events"].append({"t": "2026-12-24T16:00:00-08:00", "phase": "rest", "oven_setpoint_f": None, "note": ""})
        st["readings"] += [{"t": f"2026-12-24T16:{m:02d}:00-08:00", "probe_id": "tp08s-1", "role": "meat", "temp_f": 126.0, "source": "rtl_433"}
                           for m in range(5, 12)]
    for mutate, dots in ((none, 1), (single, 2), (rest, 2)):
        page, problems = _fixture_cook(browser, site, 1512, 860, mutate)
        c = page.evaluate(_CHART_JS)
        assert c["pull"] and c["dots"] == dots and not c["hit"] and c["lo"] < 118 <= c["hi"], (mutate.__name__, c)
        page.close()
        assert not problems, problems


def _long_rest(pull, core, other):
    """A rest of 100 min with both probes over the pull, so the axis ends close below the pull line."""
    def mutate(st):
        st["phase"], st["plan"]["pull_temp_f"], st["now"] = "rest", pull, "2026-12-24T17:52:00-08:00"
        st["events"].append({"t": "2026-12-24T16:12:00-08:00", "phase": "rest", "oven_setpoint_f": None, "note": ""})
        st["readings"] += [{"t": f"2026-12-24T{16 + m // 60}:{m % 60:02d}:00-08:00", "probe_id": p, "role": "meat", "temp_f": t, "source": "rtl_433"}
                           for m in range(13, 112) for p, t in (("tp08s-1", core), ("tp08s-2", other))]
    return mutate


@pytest.mark.parametrize("w,h", [(1512, 860), (1280, 720), (390, 844)])
@pytest.mark.parametrize("pull,core,other", [(118, 128, 140), (160, 166, 182), (134, 141, 149), (124, 138, 147)])
def test_chart_labels_stay_apart_late_in_a_rest(browser, site, w, h, pull, core, other):
    page, problems = _fixture_cook(browser, site, w, h, _long_rest(pull, core, other))
    c = page.evaluate(_CHART_JS)
    assert not c["hit"], c
    label, clip = page.evaluate("""() => [[...document.querySelectorAll('#tsvg text.lb')].find(e => /^Pull \\d+°F$/.test(e.textContent)),
        document.querySelector('#meatClip rect')].map(e => { const b = e.getBBox(); return [b.y, b.y + b.height]; })""")
    # strict, since fonts differ between machines: the pull label and the "Earlier" note do not touch at all
    earlier = page.evaluate("(e => { if (!e) return null; const b = e.getBBox(); return [b.y, b.y + b.height]; })(document.querySelector('#earlier'))")
    assert not earlier or label[1] <= earlier[0] or label[0] >= earlier[1], (label, earlier)
    assert clip[0] - 2 <= label[0] and label[1] <= clip[1] + 2, "the pull label left the plot"
    page.close()
    assert not problems, problems


def test_chart_keeps_the_dot_of_a_reading_that_jumped_and_clips_lines(browser, site):
    def jump(st):
        st["readings"].append({"t": "2026-12-24T16:12:30-08:00", "probe_id": "tp08s-1", "role": "meat", "temp_f": 230.0, "source": "rtl_433"})
        st["now"] = "2026-12-24T16:12:40-08:00"
    page, _ = _fixture_cook(browser, site, 1700, 860, jump)   # wide enough for the "Earlier" note beside the menu
    c = page.evaluate(_CHART_JS)
    assert c["dots"] == 3 and c["hi"] == 120, c
    assert page.locator("#tsvg .meatline[clip-path]").count() == 2 and page.locator("#earlier").count() == 1
    assert page.text_content("#earlier") == "Earlier: expand"
    page.click("#bigBtn")
    _chart_settled(page)
    assert page.locator("#earlier").count() == 0
    page.close()


def test_no_earlier_note_for_one_bad_packet(browser, site):
    def late_start(st):   # the first meat reading is well into the cook, and one packet reads 5 F
        st["readings"] = [r for r in st["readings"] if r["role"] != "meat" or r["t"] > "2026-12-24T15:20"]
        for r in [r for r in st["readings"] if r["probe_id"] == "tp08s-1"][20:21]:
            r["temp_f"] = 5.0
    page, _ = _fixture_cook(browser, site, 1512, 860, late_start)
    for _ in range(2):
        assert page.locator("#earlier").count() == 0
        page.click("#bigBtn")
        _chart_settled(page)
    page.close()


# ---- phase-change clips (web/roast3d/transitions.js)
def _viewer(browser, site, query="", quality="low", **context):
    """The viewer's demo page, with step(phase, more) to move the cook on; returns the clip that then plays, or null."""
    page = browser.new_page(viewport={"width": 480, "height": 320}, **context)
    problems: list[str] = []
    page.on("pageerror", lambda e: problems.append(str(e)))
    page.on("console", lambda m: problems.append(m.text) if m.type == "error" and "favicon" not in m.location.get("url", "") else None)
    page.goto(f"{site}/roast3d/demo.html?bare=1&quality={quality}&phase=setup{query}")
    page.wait_for_function("window.viewer && document.getElementById('hud').textContent")
    page.evaluate("window.step = (phase, more) => { viewer.update({ phase, ...more }); return viewer.transition; }; null")   # null: a function here would be called
    return page, problems


def test_each_phase_change_plays_its_clip(browser, site):
    page, problems = _viewer(browser, site)
    step = lambda ph, more=None: page.evaluate("([p, m]) => step(p, m)", [ph, more or {}])   # noqa: E731
    assert page.evaluate("viewer.transition") is None, "a clip played on load"
    assert [step(p) for p in ("low_roast", "rest", "sear_preheat", "sear", "done")] == ["oven_entry", "pull", "preheat", "sear", "served"]
    # going back (undo) stops the clip and plays none; no sear goes straight from the rest to served
    assert [step(p) for p in ("sear", "rest", "done")] == [None, None, "served_no_sear"]
    # another cook on the same view, and a cook that is not in an oven
    assert step("setup", {"cookId": "b"}) is None
    assert step("low_roast", {"cookId": "c"}) is None
    assert step("rest", {"cookId": "c", "ovenCook": False}) is None
    # a tap skips it
    assert step("sear_preheat", {"ovenCook": True}) == "preheat"
    assert page.evaluate("viewer.inspect()") is False and page.evaluate("viewer.transition") is None
    page.close()
    assert not problems, "\n".join(problems)


def test_a_clip_ends_by_itself(browser, site):
    page, problems = _viewer(browser, site)
    assert page.evaluate("step('low_roast')") == "oven_entry"
    page.wait_for_function("viewer.transition === null", timeout=25000)
    page.close()
    assert not problems, "\n".join(problems)


def test_no_clip_under_reduced_motion(browser, site):
    page, _ = _viewer(browser, site, reduced_motion="reduce")
    assert page.evaluate("step('low_roast')") is None
    page.close()


# what theme.js does when the Reduce motion setting is turned on
REDUCE = "document.documentElement.setAttribute('data-motion', 'reduce'); window.dispatchEvent(new Event('rc-theme'));"


def test_the_reduce_motion_setting_stops_the_clips(browser, site):
    page, _ = _viewer(browser, site)   # the device setting stays at its default
    assert page.evaluate("matchMedia('(prefers-reduced-motion: reduce)').matches") is False
    assert page.evaluate("step('low_roast')") == "oven_entry"
    page.evaluate(REDUCE)
    assert page.evaluate("viewer.transition") is None, "a clip went on after the setting was turned on"
    assert page.evaluate("step('rest')") is None
    page.close()
    page = browser.new_page()   # and when it was on before the page loaded
    page.add_init_script("localStorage.setItem('rc-motion', 'reduce')")
    page.route("**/roast3d/demo.html*", lambda r: r.fulfill(content_type="text/html", body=(ROOT / "web/roast3d/demo.html").read_text(
        encoding="utf-8").replace("<head>", '<head><script src="/js/theme-boot.js"></script>', 1)))
    page.goto(f"{site}/roast3d/demo.html?bare=1&quality=low&phase=setup")
    page.wait_for_function("window.viewer && document.getElementById('hud').textContent")
    assert page.evaluate("document.documentElement.dataset.motion") == "reduce"
    assert page.evaluate("viewer.update({ phase: 'low_roast' }); viewer.transition") is None
    page.close()


def test_a_clip_ends_when_the_view_goes_off_screen(browser, site):
    page, problems = _viewer(browser, site)
    assert page.evaluate("step('low_roast')") == "oven_entry"
    page.evaluate("viewer._internals.renderer.domElement.parentElement.style.transform = 'translateY(-3000px)'")
    page.wait_for_function("viewer.transition === null", timeout=3000)   # a clip left alone runs for six seconds
    page.close()
    assert not problems, "\n".join(problems)


# what is on the 3D canvas, as the mean red, green and blue (0-255) of 48 x 32 blocks. Read right after the viewer has
# drawn (its own frame callback is ahead of this one), since the canvas is empty again once the frame is shown.
PIXELS = """() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(() => {
  const c = document.createElement('canvas'); c.width = 48; c.height = 32;
  const g = c.getContext('2d'); g.drawImage(viewer._internals.renderer.domElement, 0, 0, 48, 32);
  done([...g.getImageData(0, 0, 48, 32).data].filter((_, i) => i % 4 < 3)); })))"""


def _apart(a, b) -> float:
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def test_a_clip_is_drawn_with_bloom_and_hands_back_to_the_cutaway(browser, site):
    # "high" is the default quality without its automatic step down, which a slow test machine would trigger
    page, problems = _viewer(browser, site, "&still&noscan", quality="high")
    assert page.evaluate("viewer.stats.bloom") is True
    cutaway = page.evaluate(PIXELS)
    page.evaluate("viewer._internals.holdClip('pull', 20)")
    clip = page.evaluate(PIXELS)
    assert _apart(clip, cutaway) > 20, "the cutaway was still on screen during the clip"
    page.set_viewport_size({"width": 640, "height": 400})
    page.wait_for_function("viewer._internals.renderer.domElement.clientWidth === 640")
    assert _apart(page.evaluate(PIXELS), cutaway) > 20 and page.evaluate("viewer.stats.bloom") is True
    page.set_viewport_size({"width": 480, "height": 320})
    page.wait_for_function("viewer._internals.renderer.domElement.clientWidth === 480")
    page.evaluate("viewer.skipTransition()")
    assert _apart(page.evaluate(PIXELS), cutaway) < 5, "the cutaway did not come back as it was"
    page.close()
    page, more = _viewer(browser, site, "&still&noscan")   # the same frame without bloom
    page.evaluate("viewer._internals.holdClip('pull', 20)")
    plain = page.evaluate(PIXELS)
    page.close()
    assert sum(clip) / sum(plain) < 2.7, "the bloom washes the clip out"   # 2.0 as set for the clips, 3.5 at the strength of the cutaway
    assert not problems + more, "\n".join(problems + more)


# headless pages are never hidden, so say so as the browser does when another tab comes to the front
HIDE = """hidden => { Object.defineProperty(document, 'hidden', { configurable: true, get: () => hidden });
  document.dispatchEvent(new Event('visibilitychange')); }"""


def test_a_clip_ends_when_the_tab_is_hidden(browser, site):
    page, problems = _viewer(browser, site)
    assert page.evaluate("step('low_roast')") == "oven_entry"
    assert page.evaluate(f"({HIDE})(true); viewer.transition") is None
    page.evaluate(HIDE, False)
    assert page.evaluate("viewer.transition") is None, "the clip came back with the tab"
    page.close()
    assert not problems, "\n".join(problems)


def test_no_clip_for_a_phase_change_in_a_hidden_tab(browser, site):
    page, problems = _viewer(browser, site)
    page.evaluate(HIDE, True)
    assert page.evaluate("step('low_roast')") is None
    page.evaluate(HIDE, False)
    assert page.evaluate("viewer.transition") is None, "a missed clip played late"
    assert page.evaluate("step('rest')") == "pull"   # the next step plays as usual
    page.close()
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("cookers, kinds, clip", [
    ({"low_roast": "backyard-smoker", "sear": "backyard-smoker"}, {}, None),
    ({"low_roast": "backyard-smoker", "sear": "kitchen-oven"}, {}, None),   # one oven is not enough
    ({"low_roast": "Top Oven", "sear": "bottom-oven"}, {}, "pull"),
    ({"low_roast": "upstairs"}, {"upstairs": "oven"}, "pull"),          # a saved cooker goes by its kind, not its id
    ({"low_roast": "pizza-oven"}, {"pizza-oven": "grill"}, None),
    (None, {}, "pull"),   # no cooker named: an oven cook on purpose
])
def test_the_dashboard_plays_clips_only_for_an_oven_cook(browser, site, cookers, kinds, clip):
    # the real page and the real viewer: from the cooker ids in the state to the clip
    st = _state(phase="low_roast")
    st["plan"].pop("cookers", None)
    if cookers:
        st["plan"]["cookers"] = cookers
    st["cookers"] = {k: {"name": k, "kind": v} for k, v in kinds.items()}
    page = browser.new_page(viewport={"width": 1280, "height": 720})
    page.route("**/fixtures/state.json", lambda r: r.fulfill(json=st))
    page.route("**/roast3d/roast3d.js", lambda r: r.fulfill(content_type="text/javascript", body="""
      import * as real from '/roast3d/roast3d.js?real';
      export const createRoastViewer = async (el, opts) => {
        const v = await real.createRoastViewer(el, { ...opts, quality: 'low' }), update = v.update;
        v.update = s => { update(s); if (s.phase) window.__drawn = { phase: s.phase, clip: v.transition }; };
        return v; };"""))
    page.goto(f"{site}/index.html?fixture=1")
    page.wait_for_function("window.__drawn && document.querySelector('#count').textContent !== '-:--:--'")
    assert page.evaluate("__drawn") == {"phase": "low_roast", "clip": None}
    _change(page, "st.phase = 'rest';")
    page.wait_for_function("__drawn.phase === 'rest'")
    assert page.evaluate("__drawn.clip") == clip
    page.close()


@pytest.mark.parametrize("look", ["rib_roast", "top_loin", "tri_tip", "bottom_round", "pork_rack", "pork_loin", "chicken"])
def test_every_roast_fits_the_pan_and_the_oven(browser, site, look):
    page, problems = _viewer(browser, site, f"&look={look}")
    size = page.evaluate("""async () => {
      const THREE = await import('/vendor/three/build/three.module.js');
      viewer.update({ roast: { length_in: 30, girth_in: 40 } });   // the largest the viewer draws
      viewer._internals.holdClip("oven_entry", 180); viewer._internals.clip.view.seek(180);   // on the rack
      const scene = viewer._internals.clip.view.scene; scene.updateMatrixWorld(true);
      const b = new THREE.Box3();
      scene.traverse(n => { if (n.isMesh && n.material.isMeshLambertMaterial) b.expandByObject(n, true); });
      return [b.min.toArray(), b.max.toArray()]; }""")
    page.close()
    (x0, y0, z0), (x1, y1, z1) = size   # Y up; the rack is at 0.155 and the upper coils at 0.41
    assert x0 > -0.125 and x1 < 0.125 and z1 - z0 < 0.215
    assert 0.155 < y0 and y1 < 0.36
    assert not problems, "\n".join(problems)


def test_dashboard_tells_the_viewer_about_the_cook_and_says_a_tap_skips(browser, site):
    fake = """export async function createRoastViewer(el, opts) { window.__opts = opts;
      return { update(s) { if (s.phase) window.__sent = s; }, resize() {}, setPadding() {}, dispose() {} }; }"""
    page = _roast_view(browser, site, lambda route: route.fulfill(content_type="text/javascript", body=fake))
    page.wait_for_function("window.__sent")
    sent = page.evaluate("({ ...window.__sent, state: undefined })")
    assert sent["cookId"] and sent["ovenCook"] is True and sent["phaseNames"]["done"] == "Served"
    page.evaluate("window.__opts.onTransition(true)")
    assert page.inner_text("#tag3d") == "PHASE CHANGE · TAP OR ESC TO SKIP"
    page.evaluate("window.__opts.onTransition(false)")
    assert page.inner_text("#tag3d") == "3D THERMAL CUTAWAY · TAP TO INSPECT"
    page.close()


def test_escape_skips_a_clip_after_whatever_is_open_and_leaves_focus_alone(browser, site):
    fake = """export async function createRoastViewer(el, opts) {
      return window.__v = { transition: null, update() {}, resize() {}, setPadding() {}, dispose() {},
        play() { this.transition = 'pull'; opts.onTransition(true); }, skipTransition() { this.transition = null; opts.onTransition(false); } }; }"""
    page = _roast_view(browser, site, lambda route: route.fulfill(content_type="text/javascript", body=fake))
    page.wait_for_function("document.querySelector('#tag3d').textContent.startsWith('3D THERMAL')")
    playing = lambda: page.evaluate("__v.transition") is not None   # noqa: E731
    page.click("#bigBtn")
    assert page.locator(".app.bigchart").count() == 1
    page.evaluate("__v.play()")
    page.keyboard.press("Escape")   # the larger chart is on top: it closes first
    assert page.locator(".app.bigchart").count() == 0 and playing()
    page.evaluate("document.getElementById('drawer').classList.add('open')")
    page.keyboard.press("Escape")
    assert page.locator(".drawer.open").count() == 0 and playing()
    page.focus("#ctlBtn")
    page.keyboard.press("Escape")
    assert not playing() and page.evaluate("document.activeElement.id") == "ctlBtn"
    assert page.inner_text("#tag3d") == "3D THERMAL CUTAWAY · TAP TO INSPECT"
    page.close()


def _roast_view(browser, site, serve):
    """The dashboard with `serve` answering for the 3D module; window.__saw2d says whether the 2D roast was ever on screen."""
    page = browser.new_page(viewport={"width": 1280, "height": 720})
    page.add_init_script("""(() => { const look = () => { const s = document.getElementById('roastSvg');
      if (s && s.childElementCount && getComputedStyle(s).display !== 'none') window.__saw2d = true; requestAnimationFrame(look); }; look(); })()""")
    page.route("**/roast3d/roast3d.js", serve)
    page.goto(f"{site}/index.html?fixture=1")
    return page


# a module that is ready after `ms`, so the test does not depend on this machine's graphics
def _fake_3d(ms):
    return lambda route: route.fulfill(content_type="text/javascript", body=f"""export async function createRoastViewer() {{
      await new Promise(r => setTimeout(r, {ms})); return {{ update() {{}}, resize() {{}}, setPadding() {{}}, dispose() {{}} }}; }}""")


def test_the_2d_roast_does_not_flash_before_the_3d_model(browser, site):
    page = _roast_view(browser, site, _fake_3d(1200))
    page.wait_for_function("document.querySelector('#roastSvg').childElementCount > 0")   # drawn, in case it is needed
    assert page.is_visible("#load3d") and page.inner_text("#load3d") == "Loading 3D view"
    page.wait_for_function("document.querySelector('#tag3d').textContent.startsWith('3D THERMAL')")
    assert not page.evaluate("window.__saw2d === true") and not page.is_visible("#load3d")
    page.close()


def test_the_2d_roast_fills_in_for_a_slow_3d_model_and_leaves_when_it_is_ready(browser, site):
    page = _roast_view(browser, site, _fake_3d(12000))
    page.wait_for_selector("#roastSvg", state="visible")
    assert not page.is_visible("#load3d")
    assert page.inner_text("#tag3d") == "2D STAND-IN · 3D LOADING"
    page.wait_for_function("document.querySelector('#tag3d').textContent.startsWith('3D THERMAL')")
    assert not page.is_visible("#roastSvg")
    page.close()


def test_the_2d_roast_shows_at_once_when_3d_fails(browser, site):
    page = _roast_view(browser, site, lambda route: route.abort())
    page.wait_for_selector("#roastSvg", state="visible", timeout=3000)
    page.wait_for_timeout(10500)   # the timer for a slow model must not relabel it
    assert page.inner_text("#tag3d") == "2D STAND-IN · 3D MODULE OFFLINE" and not page.is_visible("#load3d")
    page.close()


@pytest.mark.parametrize("theme", ["night", "day", "contrast", "mission", "ember"])
def test_roast_figures_are_readable_over_the_2d_and_the_3d_view(browser, site, theme):
    """#285: the 3D view is black in every theme, while the 2D roast has the card's color behind it."""
    ctx = browser.new_context(viewport={"width": 1280, "height": 720})
    ctx.add_init_script(f"localStorage.setItem('rc-theme', '{theme}')")
    page = ctx.new_page()
    page.route("**/roast3d/roast3d.js", lambda route: route.abort())
    page.goto(f"{site}/index.html?fixture=1")
    page.wait_for_selector("#roastSvg text", state="visible")
    page.wait_for_function("/1 IN/.test(document.querySelector('#figs').textContent)")
    # the panel behind the figures does not cover the probe labels of the 2D roast (their capitals start near y = 16)
    assert page.evaluate("""() => { const m = document.querySelector('#roastSvg text').getScreenCTM();
      return document.querySelector('#figs').getBoundingClientRect().bottom <= m.f + m.d * 16; }""")
    assert page.evaluate("getComputedStyle(document.querySelector('#figs')).textShadow") == "none"   # it blurred dark text
    found = {}
    for view, ground in (("2D", ""), ("3D", "#000")):   # black stands in for the 3D view, which needs WebGL
        page.evaluate("c => { document.querySelector('.stage').style.background = c; }", ground)
        found[view] = page.evaluate(CONTRAST_JS, "#figs")
        for corner in ("#tag3d", "#legend3d"):   # #303: the tag and the color legend at the bottom of the view
            found[f"{view} {corner}"] = page.evaluate(CONTRAST_JS, corner)
    # replaced and measured in one step: the page redraws the figures at least every 10 s, which takes this text away
    found["no profile"] = page.evaluate("""() => {
      document.querySelector('#figs').innerHTML = '<span>NO TEMPERATURE PROFILE YET</span>';
      return (""" + CONTRAST_JS + """)('#figs'); }""")
    ctx.close()
    assert len(found["2D"]) >= 6 and len(found["3D"]) >= 6 and len(found["no profile"]) == 1, found   # labels and values
    assert all(found[f"{v} {c}"] for v in ("2D", "3D") for c in ("#tag3d", "#legend3d")), found
    bad = [f"{view}: {t} '{x}' {r}:1" for view, rows in found.items() for t, x, r in rows if r < 4.5]
    assert not bad, f"{theme}: " + "; ".join(bad)


def test_probes_page_says_each_transmitters_health_in_words_and_keeps_neighbors_apart(browser, site):
    fx = json.loads((ROOT / "web" / "fixtures" / "heard.json").read_text(encoding="utf-8"))
    page, problems = _open(browser, site, "probes.html", 1280, 900)
    ours = [d for d in fx["devices"] if d["ours"]]
    assert page.locator("#ours .tx").count() == len(ours)
    assert page.locator("#ours .tx.h-weak .st").inner_text().strip().endswith("weak")   # a word, not only a color
    assert "weaker than its best" in page.inner_text("#ours .tx.h-weak .hint")
    assert page.locator("#others > li").count() == len(fx["devices"]) - len(ours)       # the neighbors are not in our list
    assert "our transmitters" in page.inner_text("#oursH").lower() and "Meat 1" in page.inner_text("#ours")
    assert "Prime rib" in page.inner_text("#ours")                                    # the cook that holds the probe
    assert "not reported" in page.inner_text("#ours").lower()                         # no battery level is invented
    assert page.inner_text("nav.rail a[aria-current=page] .t") == "Probes"
    assert "SOON" not in page.inner_text("nav.rail")
    assert page.locator("#models tbody tr").count() >= 2
    page.close()
    assert not problems, "\n".join(problems)


def test_probes_page_on_a_phone_does_not_overflow(browser, site):
    page, problems = _open(browser, site, "probes.html", 390, 844)
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1")
    page.close()
    assert not problems, "\n".join(problems)


def test_the_menu_links_to_the_faq_and_marks_it_when_there(browser, site):
    page, problems = _open(browser, site, "cooks.html", 1280, 900)
    link = page.locator("nav.rail a[data-section='faq']")
    assert link.inner_text().strip() == "FAQ" and "faq.html" in link.get_attribute("href")
    page.close()
    page, problems2 = _open(browser, site, "faq.html", 1280, 900)
    assert page.inner_text("nav.rail a[aria-current=page] .t") == "FAQ"
    page.close()
    assert not problems and not problems2, "\n".join(problems + problems2)


def test_every_faq_question_has_an_id_and_its_link_opens_it(browser, site):
    page, problems = _open(browser, site, "faq.html", 1280, 900)
    qs = page.locator("details.q")
    ids = [qs.nth(i).get_attribute("id") for i in range(qs.count())]
    assert len(ids) >= 5 and all(ids) and len(set(ids)) == len(ids)
    assert "weight" in ids and "Which weight" in page.inner_text("#weight summary")
    assert page.eval_on_selector_all("details.q", "els => els.every(e => !e.open)")
    for i in ids:                                            # every question: its own link opens it, the others stay shut
        page.goto("about:blank")                             # a fresh load each time: a changed #hash alone would not reload
        page.goto(f"{site}/faq.html?fixture=1#{i}")
        page.wait_for_function("id => document.getElementById(id).open", arg=i)
        assert page.locator("details.q[open]").count() == 1
    page.goto(f"{site}/faq.html?fixture=1")
    page.focus("#weight summary")
    page.keyboard.press("Enter")                             # keyboard: opens it and the address becomes its link
    page.wait_for_function("location.hash === '#weight'")
    assert page.evaluate("document.getElementById('weight').open")
    other = next(i for i in ids if i != "weight")
    page.focus(f"#{other} summary")
    page.keyboard.press("Enter")                             # a second question takes the highlight from the first
    page.wait_for_function("id => location.hash === '#' + id", arg=other)
    assert page.eval_on_selector_all("details.q.hit", "els => els.map(e => e.id)") == [other]
    page.close()
    assert not problems, "\n".join(problems)


def test_faq_answers_say_what_the_review_asked(browser, site):
    page, problems = _open(browser, site, "faq.html", 1280, 900)
    text = page.evaluate("document.querySelector('main').textContent")
    for need in ("another thermometer", "8 times in 10, and less often early in a cook",
                 "no warning does not mean", "well before the forecast", "Measure both with care", "for some cuts",
                 "Why do I pull the roast before", "running early or late",
                 "remove the roast from the oven and reposition the probe", "instant-read thermometer in several places", "switch each transmitter off and on, one at a time"):
        assert need in text, need
    assert "more than weight" not in text and "Back to the setup page" not in text
    page.close()
    assert not problems, "\n".join(problems)


def test_a_malformed_faq_address_does_not_throw_and_opens_nothing(browser, site):
    page = browser.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(f"{site}/faq.html?fixture=1#%E0%A4%A")
    _ready(page)
    assert not errors and page.locator("details.q[open]").count() == 0
    page.close()


def test_home_has_a_faq_link_at_the_foot_that_keeps_the_fixture(browser, site):
    page, problems = _open(browser, site, "cooks.html", 390, 844)
    href = page.get_attribute("#faqLink", "href")
    assert href.startswith("/faq.html") and "fixture=1" in href
    assert page.evaluate("document.querySelector('#faqLink').getBoundingClientRect().top > document.querySelector('main').getBoundingClientRect().top")
    page.close()
    assert not problems, "\n".join(problems)


def test_faq_on_a_phone_does_not_overflow_with_every_answer_open(browser, site):
    page, problems = _open(browser, site, "faq.html", 390, 844)
    page.evaluate("document.querySelectorAll('details.q').forEach(d => d.open = true)")
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1")
    assert page.evaluate("[...document.querySelectorAll('details.q summary')].every(s => s.getBoundingClientRect().height >= 44)")
    page.close()
    assert not problems, "\n".join(problems)


def test_the_setup_weight_box_points_at_the_first_faq_answer(browser, site):
    page, problems = _open(browser, site, "setup.html", 1280, 900)
    href = page.get_attribute("#weightFaq", "href")
    assert href.startswith("/faq.html") and "fixture=1" in href and href.endswith("#weight")
    assert page.get_attribute("#weightFaq", "target") == "_blank" and "noopener" in page.get_attribute("#weightFaq", "rel")
    assert page.locator("#weightFaq").evaluate("a => a.closest('.hint').textContent.trim().startsWith('Which weight')")   # its own line
    assert "Measure both with care" in page.inner_text("body") and "matter about equally" not in page.content() and "more than weight" not in page.content()
    page.close()
    assert not problems, "\n".join(problems)


def test_the_setup_cut_quality_points_at_its_faq_answer_and_fits_a_phone(browser, site):
    page, problems = _open(browser, site, "setup.html", 390, 844)
    href = page.get_attribute("#qualityFaq", "href")
    assert href.startswith("/faq.html") and "fixture=1" in href and href.endswith("#cut-quality")
    assert page.get_attribute("#qualityFaq", "target") == "_blank" and "noopener" in page.get_attribute("#qualityFaq", "rel")
    assert page.inner_text("#qualityHint").startswith("Does not change the plan. Which one?")
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1")
    assert page.evaluate("""[...document.querySelectorAll('#quality > button')].every(b => {
        const r = b.getBoundingClientRect(), p = document.querySelector('#quality').getBoundingClientRect();
        return r.right <= p.right + 1 && r.left >= p.left - 1 && r.height >= 44; })""")
    page.goto(href.replace("/faq.html", f"{page.url.split('/setup.html')[0]}/faq.html"))
    assert page.evaluate("document.getElementById('cut-quality').open")
    assert "Prime chuck roast" in page.inner_text("#cut-quality") and "Wagyu is a breed" in page.inner_text("#cut-quality")
    page.close()
    assert not problems, "\n".join(problems)


def test_the_cut_quality_faq_maps_grades_from_other_countries_to_a_choice(browser, site):
    page, problems = _open(browser, site, "faq.html", 390, 844)
    text = page.evaluate("document.getElementById('cut-quality').textContent")
    lines = {li.split(":")[0]: " ".join(li.split()) for li in page.evaluate(
        "[...document.querySelectorAll('#cut-quality li')].map(li => li.textContent)")}
    assert "A and AA are Budget or tough, AAA is Typical, Prime is Premium" in lines["Canada"]
    assert "MSA graded or MSA 3 stars is Typical, 4 and 5 stars are Premium" in lines["Australia"]
    assert "1++ and 1+ are Premium, 1 is Typical, 2 and 3 are Budget or tough" in lines["South Korea"]
    assert "pork" in lines["South Korea"]
    assert "ending in 4 or 5 is Premium" in lines["Japan"] and "Wagyu" in lines["Japan"]
    assert "leave it on Not stated" in lines["UK and EU"]
    assert "US beef with no grade" in text
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1")
    page.close()
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("theme", ["night", "day", "contrast", "mission", "ember"])
def test_faq_text_and_links_are_readable_in_every_theme(browser, site, theme):
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    ctx.add_init_script(f"localStorage.setItem('rc-theme', '{theme}')")
    page = ctx.new_page()
    page.goto(f"{site}/faq.html?fixture=1#weight")           # one answer open and marked (.hit)
    _ready(page, settle=False)
    found = page.evaluate(CONTRAST_JS, "main")
    ctx.close()
    assert len(found) >= 5, found
    bad = [f"{t} '{x}' {r}:1" for t, x, r in found if r < 4.5]
    assert not bad, f"faq in {theme}: " + "; ".join(bad)


def test_home_shows_a_one_line_probe_health_card_that_opens_the_probes_page(browser, site):
    page, problems = _open(browser, site, "cooks.html", 1280, 900)
    assert page.is_visible("#probeCard")
    text = page.inner_text("#probeCard")
    assert "1 connected" in text and "1 weak" in text and "0 lost" in text
    assert "weak" in page.inner_text("#pcMore") and "Probes page" in page.inner_text("#pcMore")
    page.click("#pcLink")
    page.wait_for_url("**/probes.html*")
    page.close()
    assert not problems, "\n".join(problems)


def _heard_variant(browser, site, page_name, change, overview=None):
    """Open a page in fixture mode with `heard.json` changed by `change(dict)`, and with `overview` when given."""
    fx = json.loads((ROOT / "web" / "fixtures" / "heard.json").read_text(encoding="utf-8"))
    change(fx)
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    problems: list[str] = []
    page.on("pageerror", lambda e: problems.append(f"script error: {e}"))
    page.route("**/fixtures/heard.json", lambda r: r.fulfill(json=fx))
    if overview is not None:
        page.route("**/fixtures/overview.json", lambda r: r.fulfill(json=overview))
    page.goto(f"{site}/{page_name}?fixture=1")
    _ready(page)
    return page, problems


def test_probes_page_says_a_mapped_transmitter_was_never_heard_and_counts_neighbors_without_the_key(browser, site):
    def view_only(fx):
        ours = [d for d in fx["devices"] if d["ours"]]
        fx.update(full=False, others=2, devices=ours)
        fx["unheard"] = [{"transport": "rtl_433", "model": "Thermopro-TP12", "device_id": "56", "ours": True, "name": "ThermoPro TP-08S",
                          "status": "not_heard", "hint": "Not heard since the server started. Check its battery and that it is in range.",
                          "seconds_since": 1e9, "probes": []}]
        fx["summary"].update(not_heard=1, ours=3)
    page, problems = _heard_variant(browser, site, "probes.html", view_only)
    assert "not heard" in page.inner_text("#ours .tx.h-not_heard .st") and "Not heard since the server started" in page.inner_text("#ours .tx.h-not_heard")
    assert "1 not heard" in page.inner_text("#oursSum")
    others = page.inner_text("#others")
    assert "2 other transmitters heard nearby" in others and "control link" in others   # a count, no ids
    page.close()
    page, _ = _heard_variant(browser, site, "cooks.html", lambda fx: fx["summary"].update(not_heard=1))
    assert "1 not heard" in page.inner_text("#pcRow")
    page.close()
    assert not problems, "\n".join(problems)


def test_the_probe_pages_say_the_radio_is_silent_instead_of_calling_everything_lost(browser, site):
    page, problems = _heard_variant(browser, site, "probes.html", lambda fx: fx["summary"].update(radio_silent=True))
    assert "radio is silent" in page.inner_text("#oursSum") and "Check the USB receiver, then switch each transmitter off and on" in page.inner_text("#ours")
    page.close()
    page, _ = _heard_variant(browser, site, "cooks.html", lambda fx: fx["summary"].update(radio_silent=True))
    assert "radio is silent" in page.inner_text("#pcRow").lower() and "printed nothing" in page.inner_text("#pcMore") and "off and on" in page.inner_text("#pcMore")
    page.close()
    assert not problems, "\n".join(problems)


def test_the_probe_pages_leave_out_the_switch_off_advice_while_the_receiver_has_an_error(browser, site):
    def chg(fx):
        fx["summary"].update(radio_silent=True, receiver_error="usb_claim_interface error -6", receiver_message="The USB receiver could not be opened. Another program may be using it.")
    page, problems = _heard_variant(browser, site, "probes.html", chg)
    assert "could not be opened" in page.inner_text("#ours") and "off and on" not in page.inner_text("#ours")
    page.close()
    page, _ = _heard_variant(browser, site, "cooks.html", chg)
    assert "could not be opened" in page.inner_text("#pcMore") and "off and on" not in page.inner_text("#pcMore")
    page.close()
    assert not problems, "\n".join(problems)


def test_the_probes_page_says_why_the_radio_did_not_start(browser, site):
    """#584: a missing probe map used to leave only "restart the server" with no reason."""
    reason = "the probe list is missing. Correct the --probes path or create the list (the server log says how), then restart the server."
    page, problems = _heard_variant(browser, site, "probes.html", lambda fx: fx.update(running=False) or fx["summary"].update(start_error=reason))
    assert f"The radio did not start: {reason}" in page.inner_text("#ours")
    page.close()
    assert not problems, "\n".join(problems)


def test_the_probe_pages_show_no_counts_while_the_receiver_has_an_error(browser, site):
    """Right after the receiver is lost radio_silent is still false; the counts must not say 3 connected above the error."""
    def chg(fx):
        fx["summary"].update(radio_silent=False, receiver_error="usb_open error -3",
                             receiver_message="The USB receiver could not be opened. Another program may be using it.")
    page, problems = _heard_variant(browser, site, "probes.html", chg)
    assert "can't hear anything" in page.inner_text("#oursSum") and "connected" not in page.inner_text("#oursSum")
    assert "could not be opened" in page.inner_text("#ours")
    page.close()
    page, _ = _heard_variant(browser, site, "cooks.html", chg)
    assert "can't hear anything" in page.inner_text("#pcRow") and "connected" not in page.inner_text("#pcRow")
    assert "could not be opened" in page.inner_text("#pcMore")
    page.close()
    assert not problems, "\n".join(problems)


def test_the_probe_pages_say_what_is_wrong_with_the_receiver_even_when_transmitters_were_heard_earlier(browser, site):
    """#312: the receiver's own words and error replace the dongle-and-antenna advice."""
    def chg(fx):
        fx["summary"].update(radio_silent=True, receiver_error="usb_claim_interface error -6",
                             receiver_message="The USB receiver could not be opened. Another program may be using it.")
    page, problems = _heard_variant(browser, site, "probes.html", chg)
    ours = page.inner_text("#ours")
    assert "The USB receiver could not be opened" in ours and "usb_claim_interface error -6" in ours and "antenna" not in ours
    page.close()
    page, _ = _heard_variant(browser, site, "cooks.html", chg)
    more = page.inner_text("#pcMore")
    assert "The USB receiver could not be opened" in more and "usb_claim_interface error -6" in more and "antenna" not in more
    page.close()
    assert not problems, "\n".join(problems)


# ---------------------------------------------------------------- readable text in every theme (#259)
# axe and the token test cannot see states that are not on screen (an alarm, a battery-change question, a tooltip), so
# these put the real markup for each into the page and measure the text against what is actually behind it.

CONTRAST_JS = """(css) => {
  const cv = document.createElement('canvas'); cv.width = cv.height = 1; const cx = cv.getContext('2d', { willReadFrequently: true });
  const rgba = c => { cx.clearRect(0, 0, 1, 1); cx.fillStyle = '#000'; cx.fillStyle = c; cx.fillRect(0, 0, 1, 1); const d = cx.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2], d[3] / 255]; };
  const over = (top, under) => { const a = top[3] + under[3] * (1 - top[3]); return a ? [0, 1, 2].map(i => (top[i] * top[3] + under[i] * under[3] * (1 - top[3])) / a).concat(a) : [0, 0, 0, 0]; };
  const lum = c => { const f = v => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; }; return .2126 * f(c[0]) + .7152 * f(c[1]) + .0722 * f(c[2]); };
  const behind = el => { let c = [0, 0, 0, 0]; for (let e = el; e; e = e.parentElement) { c = over(c, rgba(getComputedStyle(e).backgroundColor)); if (c[3] >= .999) return c; } return over(c, rgba(getComputedStyle(document.documentElement).backgroundColor || '#fff')); };
  const out = [];
  for (const el of document.querySelectorAll(css + ', ' + css + ' *')) {
    if (![...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) continue;
    const s = getComputedStyle(el); if (s.visibility === 'hidden' || s.display === 'none') continue;
    const fg = over(rgba(el instanceof SVGElement ? s.fill : s.color), behind(el)), bg = behind(el), a = lum(fg), b = lum(bg), r = (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
    out.push([el.tagName.toLowerCase() + (el.className && typeof el.className === 'string' ? '.' + el.className.split(' ')[0] : ''), el.textContent.trim().slice(0, 24), Math.round(r * 100) / 100]);
  }
  return out;
}"""

ALARM_BTNS = '<button class="relink-btn" data-ok="1">Yes</button><button class="relink-btn" data-ok="0">No</button>'
CONTRAST_CASES = {
    "index.html": '<div class="alarmcard"><b>PULL NOW</b><span>Take it out</span>' + ALARM_BTNS + '</div>'
                  '<div class="notes"><div class="note alarm"><span>Alarm note</span></div><div class="note warn"><span>Warn note</span></div></div>'
                  '<button class="danger">Close cook</button><div class="rec info"><span class="k">Info</span><span class="g">text</span></div>'
                  '<div class="ann"><span class="a">ALARM</span><span class="w">WARN</span><span class="ok">OK</span></div><div class="tip">tip text</div>'
                  '<div class="lost">CONNECTION LOST</div>'
                  '<div class="banners"><div class="banner banner-alarm"><span class="banner-tag">ALARM</span> message <button>Silence</button></div>'
                  '<div class="banner banner-info"><span class="banner-tag">INFO</span> message</div><div class="banner banner-warn"><span class="banner-tag">WARN</span> message</div></div>',
    "cooks.html": '<div class="ask">Is this your new probe? ' + ALARM_BTNS + '</div><button class="danger">Undo</button><div class="lost">LOST</div>',
    "phone.html": '<div class="alarm">Pull now ' + ALARM_BTNS + '</div><div class="lost">LOST</div><button class="rec">x</button>',
    "debrief.html": '<div class="tip">tooltip text</div>',
}


@pytest.mark.parametrize("theme", ["night", "day", "contrast", "mission", "ember"])
@pytest.mark.parametrize("page_name", sorted(CONTRAST_CASES))
def test_alarm_and_status_text_is_readable_in_every_theme(browser, site, page_name, theme):
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    ctx.add_init_script(f"localStorage.setItem('rc-theme', '{theme}')")
    page = ctx.new_page()
    page.goto(f"{site}/{page_name}?fixture=1")
    _ready(page, settle=False)
    page.evaluate("html => { const d = document.createElement('div'); d.id = 'rc-probe'; d.innerHTML = html; document.body.append(d); }", CONTRAST_CASES[page_name])
    found = page.evaluate(CONTRAST_JS, "#rc-probe")
    if page_name in ("index.html", "phone.html"):   # the status chip the page draws itself, Behind / On track / Ahead / Learning
        found += page.evaluate(CONTRAST_JS, "#status" if page_name == "index.html" else "#st")
    if page_name != "debrief.html":   # the drawings' own labels (chart axes, the setup diagram, the roast), measured as drawn
        found += page.evaluate(CONTRAST_JS, "svg:not(.bi)")
    ctx.close()
    assert len(found) >= (1 if page_name == "debrief.html" else 3), found
    bad = [f"{t} '{x}' {r}:1" for t, x, r in found if r < 4.5]
    assert not bad, f"{page_name} in {theme}: " + "; ".join(bad)


# --- short windows (#245) ---
LONG_PULL_NOW = "PULL NOW: coolest meat probe reads 118 F (target 118 F)."   # the engine's wording: two lines in the card


def _short_state(name) -> dict:
    st = _state()
    if name == "unsafe_alarm":
        st["prediction"]["notes"] = [_note(LONG_PULL_NOW, "alarm"), _note("NOT SAFE: pulling at 118 F may never reach 165 F. Raise the pull temp to at least 155 F.", unsafe=True)]
    if name == "setup":
        st.update(phase="setup", events=[])
    if name in ("alarm", "relink_alarm"):
        st["prediction"]["notes"] = [NOTE[PULL_NOW]] + st["prediction"]["notes"]
    if name.startswith("relink"):
        st["radio"] = {**(st.get("radio") or {}), "relink": [{"model": "Probe", "old_id": "1", "new_id": "2",
                       "text": "Meat 1 went quiet and a new probe appeared. Same probe after a battery change?"}]}
    return st


# the button's whole box is inside the window and inside every parent that clips
_WHOLE_JS = """e => { const r = e.getBoundingClientRect(), ok = b => r.top >= b.top - 1 && r.bottom <= b.bottom + 1 && r.left >= b.left - 1 && r.right <= b.right + 1;
    if (!r.height || !ok({ top: 0, left: 0, bottom: innerHeight, right: innerWidth })) return 'outside the window';
    for (let p = e.parentElement; p && p !== document.body; p = p.parentElement)
      if (getComputedStyle(p).overflowY !== 'visible' && !ok(p.getBoundingClientRect())) return 'cut off by ' + p.className;
    return ''; }"""
_SCROLLS_JS = "document.documentElement.scrollHeight - innerHeight"


def _check_short_window(page, w, h):
    # The page redraws these cards every second, so each check finds and measures its element in one step.
    # A click is recorded and goes no further, so that Dismiss does not remove the card under test.
    page.evaluate("addEventListener('click', e => { window.__hit = e.target.textContent; e.preventDefault(); e.stopImmediatePropagation(); }, true)")
    names = page.locator(".hero .rec button, .hero .relink button").all_text_contents()
    assert names
    for i, name in enumerate(names):
        # scroll the page only, as a user can: scrollIntoView would also move the content of a card that hides its overflow
        why, x, y = page.evaluate("""i => { const e = document.querySelectorAll('.hero .rec button, .hero .relink button')[i];
            scrollTo(0, scrollY + e.getBoundingClientRect().bottom - innerHeight + 20);
            const r = e.getBoundingClientRect(); return [(%s)(e), r.x + r.width / 2, r.y + r.height / 2]; }""" % _WHOLE_JS, i)
        assert why == "", f"{name} at {w}x{h}"
        page.mouse.click(x, y)
        assert page.evaluate("window.__hit") == name, f"the click on {name} landed on something else"
    cut = page.evaluate("""() => ['.hero .alarmcard', '#notes', '#tplot', '#eplot', '#tl'].filter(s => { const e = document.querySelector(s); if (!e) return false;
        return e.getBoundingClientRect().bottom > e.closest('.p').getBoundingClientRect().bottom + 1; })""")
    assert not cut, f"cut off by their card: {cut}"
    assert page.evaluate("document.documentElement.scrollWidth") <= w
    page.evaluate("scrollTo(0, 0)")
    for sel in ("#count", ".alarmcard b"):
        why = page.evaluate("s => { const e = document.querySelector(s); return e ? (%s)(e) : ''; }" % _WHOLE_JS, sel)
        assert why == "", f"{sel} is not in view at the top of the page at {w}x{h}"


# (width, height, states that fit without scrolling); one page is resized through them, which keeps CI fast
SHORT_SIZES = [
    (1366, 650, ()), (1600, 618, ()), (1280, 600, ()), (1024, 600, ()),
    (1280, 720, ("low_roast", "setup")),   # an alarm fits too, but not in the wider font of a Linux machine (CI)
    (1536, 730, ("low_roast", "setup")),
    (1512, 860, ("low_roast", "alarm", "setup", "relink", "unsafe_alarm")),
    (1920, 1080, ("low_roast", "alarm", "setup", "relink", "unsafe_alarm")),
]


@pytest.mark.parametrize("state", ["low_roast", "alarm", "unsafe_alarm", "setup", "relink", "relink_alarm"])
def test_every_button_in_the_main_card_can_be_reached_in_a_short_window(browser, site, state):
    page = _open_state(browser, site, "index.html", 1366, 650, _short_state(state), ".hero .rec button")
    for w, h, fits in SHORT_SIZES:
        page.set_viewport_size({"width": w, "height": h})
        page.wait_for_timeout(200)
        _check_short_window(page, w, h)
        if state in fits:   # no scrollbar, and the countdown keeps its size
            assert page.evaluate(_SCROLLS_JS) <= 0, f"{w}x{h}"
            assert page.evaluate("parseFloat(getComputedStyle(document.querySelector('#count')).fontSize)") > 80
    page.close()


@pytest.mark.parametrize("menu", ["wide", "icons"])
def test_a_short_window_follows_alarms_large_text_and_the_larger_chart(browser, site, menu):
    w, h = 1366, 650
    page = _open_state(browser, site, "index.html", w, h, _short_state("low_roast"), ".hero .rec button")
    page.evaluate("on => document.documentElement.classList.toggle('rail-icons', on)", menu == "icons")
    page.wait_for_timeout(300)
    size = "[...document.querySelectorAll('.p')].map(e => Math.round(e.getBoundingClientRect().height))"
    before = page.evaluate(size)
    _change(page, f"st.prediction.notes.unshift({json.dumps(NOTE[PULL_NOW])})")
    grown = page.evaluate(size)
    page.wait_for_timeout(500)
    assert page.evaluate(size) == grown, "a card keeps growing"
    # the plan, opened from the top and still open after scrolling, stays beside the alarm and resizes nothing
    scrolls = page.evaluate(_SCROLLS_JS)
    page.click("#planLine")
    assert page.evaluate(size) == grown and page.evaluate(_SCROLLS_JS) == scrolls
    assert _in_sight(page, ".alarmcard b"), _why_hidden(page, ".alarmcard b")
    page.evaluate("scrollTo(0, 9999)")
    assert _in_sight(page, "dialog.plan .planx"), _why_hidden(page, "dialog.plan .planx")
    page.keyboard.press("Escape")
    page.wait_for_selector("dialog.plan", state="hidden")
    _change(page, "st.prediction.notes.shift()")
    page.wait_for_timeout(300)
    assert page.evaluate(size) == before
    page.evaluate("scrollTo(0, 0)")
    page.click("#bigBtn")
    page.wait_for_timeout(300)
    assert page.evaluate("document.querySelector('#tplot').getBoundingClientRect().bottom <= document.querySelector('.chart').getBoundingClientRect().bottom")
    page.click("#bigBtn")
    page.add_style_tag(content=".hero .rec p,.hero .rec .a,.hero .pullat{font-size:26px !important}")
    page.wait_for_timeout(300)
    _check_short_window(page, w, h)
    page.close()


# --- chart headings in a small window (#669, #670) ---
# Text is measured as drawn and compared with its own box, its neighbors and its card.
_HEADS_JS = """() => {
    const box = e => e.getBoundingClientRect(), text = e => { const g = document.createRange(); g.selectNodeContents(e); return g.getBoundingClientRect(); };
    const meets = (a, b) => a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1;
    const inside = (r, c) => r.left >= c.left - 1 && r.right <= c.right + 1 && r.top >= c.top - 1 && r.bottom <= c.bottom + 1;
    const q = s => document.querySelector(s), bad = [], items = [...document.querySelectorAll('#tlegend span')];
    const title = document.createRange(); title.selectNode(q('.chart h2').firstChild);
    const around = [['the title', title.getBoundingClientRect()], ['the button', box(q('#bigBtn'))], ['the plot', box(q('#tplot'))]];
    items.forEach((e, i) => {
        const t = text(e), name = e.textContent;
        if (t.width > box(e).width + 1) bad.push(`${name}: ${t.width} px of text in ${box(e).width} px`);
        if (!inside(t, box(q('.chart')))) bad.push(`${name} is outside its card`);
        items.slice(i + 1).forEach(o => { if (meets(t, text(o))) bad.push(`${name} overlaps ${o.textContent}`); });
        around.forEach(([what, r]) => { if (meets(t, r)) bad.push(`${name} overlaps ${what}`); });
    });
    if (q('.side2').offsetWidth) {
        const t = text(q('#convS')), h = document.createRange(); h.selectNode(q('.side2 h2').firstChild);
        if (!inside(t, box(q('.side2')))) bad.push('the forecast figure is cut off');
        if (meets(t, h.getBoundingClientRect())) bad.push('the forecast figure overlaps its title');
        if (meets(t, box(q('#eplot')))) bad.push('the forecast figure overlaps its plot');
    }
    for (const s of ['#tplot', '#eplot']) {
        const e = q(s), svg = e.querySelector('svg');
        if (e.offsetWidth && (e.clientHeight < 150 || !inside(box(svg), box(e.closest('.p'))))) bad.push(`${s} is too short or cut off`);
    }
    if (document.documentElement.scrollWidth > innerWidth) bad.push('the page is wider than the window');
    return { bad, lines: new Set(items.map(e => Math.round(box(e).top))).size, figure: q('#convS').textContent, items: items.length };
}"""
HEAD_SIZES = [(1024, 600), (1280, 610), (1366, 650), (901, 600), (1280, 720), (1920, 1080), (3840, 2160), (390, 844)]


@pytest.mark.parametrize("case", ["fixture", "long_names", "three_digits"])
def test_the_chart_headings_are_whole_in_a_small_window(browser, site, case):
    st = _state()
    if case == "long_names":   # one with spaces, one without, and a third meat probe
        meat = [p for p in st["probes"] if p["role"] == "meat"]
        meat[1]["label"] = "Thick end near the bone"
        st["probes"].insert(2, {**meat[1], "probe_id": "tp08s-3", "label": "Thickest_end_beside_the_rib_bone"})
    if case == "three_digits":   # the widest forecast: 125 minutes each way
        pull = datetime.fromisoformat(st["prediction"]["pull_time"])
        for p in (st["prediction"], st["prediction_history"][-1]):
            p.update(pull_time=pull.isoformat(), pull_time_lo=(pull - timedelta(minutes=125)).isoformat(),
                     pull_time_hi=(pull + timedelta(minutes=125)).isoformat())
    page = browser.new_page(viewport={"width": 1024, "height": 600}, timezone_id="America/Los_Angeles")
    page.route("**/fixtures/state.json", lambda r: r.fulfill(json=st))
    page.route("**/roast3d/roast3d.js", lambda r: r.abort())   # not under test, and slow to draw at 4K without a graphics card
    page.goto(_url(site, "index.html"))
    _ready(page, settle=False)
    for big in (False, True):
        if big:
            page.click("#bigBtn")
        for w, h in HEAD_SIZES:
            page.set_viewport_size({"width": w, "height": h})
            page.wait_for_timeout(200)
            got = page.evaluate(_HEADS_JS)
            assert not got["bad"], f"{w}x{h}, larger chart {big}: {got['bad']}"
            assert got["items"] == (5 if case == "long_names" else 4)
            assert got["figure"] == ("80% ±125 min" if case == "three_digits" else "80% ±13 min")
            if w >= 1280 and case != "long_names":   # one line, so the plot keeps its height
                assert got["lines"] == 1, f"{w}x{h}"
    page.close()


# --- review of #253: ages, a stopped radio, calm zeros, no page rebuild ---

def test_probes_page_dims_an_old_probe_and_replaces_one_that_has_not_been_read_for_minutes(browser, site):
    def stale(fx):
        d = next(x for x in fx["devices"] if x["ours"] and x["device_id"] == "56")     # heard 9 s ago; its probes are meat 1 and 2
        d["probes"][0]["read_at"] = "2026-12-24T16:09:57-08:00"                        # 120 s before the device was last heard
        d["probes"][1]["read_at"] = "2026-12-24T16:06:57-08:00"                        # 300 s before: unplugged from a working transmitter
        d["probes"][1]["temp_f"] = 104.0
    page, problems = _heard_variant(browser, site, "probes.html", stale)
    rows = page.locator("#ours .tx.h-connected .prl > li")
    assert rows.nth(0).get_attribute("class") == "prl-old" and "old: read" in rows.nth(0).inner_text()   # a word, and dimmed
    assert "not read lately" in rows.nth(1).inner_text() and "last 104.0°" in rows.nth(1).inner_text()   # the number is not shown as current
    assert "104.0°" not in rows.nth(1).locator(".prl-t").inner_text()
    page.close()
    assert not problems, "\n".join(problems)


def test_probes_page_shows_a_fresh_probe_with_its_age(browser, site):
    page, problems = _open(browser, site, "probes.html", 1280, 900)
    row = page.locator("#ours .tx.h-connected .prl > li").first
    assert "read " in row.locator(".prl-age").inner_text() and "ago" in row.locator(".prl-age").inner_text()
    assert "prl-old" not in (row.get_attribute("class") or "")
    page.close()
    assert not problems, "\n".join(problems)


def test_a_stopped_radio_is_said_first_on_the_probes_page_and_the_home_card(browser, site):
    def stopped(fx):
        fx["running"] = False
        fx["unheard"] = [{"transport": "rtl_433", "model": "Thermopro-TP12", "device_id": "56", "ours": True, "name": "ThermoPro TP-08S",
                          "status": "not_heard", "hint": "Not heard since the server started. Check its battery and that it is in range.",
                          "seconds_since": 1e9, "probes": []}]
        fx["summary"].update(not_heard=1)
    page, problems = _heard_variant(browser, site, "probes.html", stopped)
    ours = page.inner_text("#ours").lower()
    assert "rtl_433 is installed" in ours
    assert "battery" not in ours and "not heard" not in ours                          # the probes are not blamed
    assert "radio is not running" in page.inner_text("#oursSum")
    page.close()
    page, _ = _heard_variant(browser, site, "cooks.html", stopped)
    assert page.inner_text("#pcRow").strip() == "The radio is not running" and "rtl_433 is installed" in page.inner_text("#pcMore")
    page.close()
    assert not problems, "\n".join(problems)


def test_a_count_of_zero_is_gray_and_only_a_count_above_zero_takes_its_color(browser, site):
    page, problems = _open(browser, site, "probes.html", 1280, 900)          # the fixture: 1 connected, 1 weak, 0 lost
    cls = lambda w: page.locator(f"#oursSum .cnt:has-text('{w}')").get_attribute("class")
    assert "h-weak" in cls("weak") and "h-connected" in cls("connected") and "h-lost" not in cls("lost")
    page.close()
    page, _ = _open(browser, site, "cooks.html", 1280, 900)
    zero = page.locator("#pcRow .st", has_text="0 lost")
    assert "zero" in zero.get_attribute("class") and "h-lost" not in zero.get_attribute("class")
    page.close()
    assert not problems, "\n".join(problems)


def test_the_probes_page_is_not_rebuilt_every_second(browser, site):
    # Covers the one-second tick only: it must move ages and nothing else. Refreshing with new data is the next tests.
    page, problems = _open(browser, site, "probes.html", 1280, 900)
    page.evaluate("document.querySelector('#ours .tx').dataset.mark = 'kept'")
    page.evaluate("const r = document.createRange(); r.selectNodeContents(document.querySelector('#ours .tx h3')); getSelection().removeAllRanges(); getSelection().addRange(r)")
    page.wait_for_timeout(2600)
    assert page.evaluate("document.querySelector('#ours .tx').dataset.mark") == "kept"        # the same element: nothing was rebuilt
    assert page.evaluate("getSelection().toString().length") > 0                              # so selected text stays selected
    page.close()
    assert not problems, "\n".join(problems)


def test_the_ages_on_the_probes_page_still_move_each_second(browser, site):
    page, problems = _open(browser, site, "probes.html", 1280, 900)
    before = page.locator("#ours .tx .age").first.inner_text()
    page.wait_for_function("b => document.querySelector('#ours .tx .age').textContent !== b", arg=before, timeout=10000)
    assert page.locator("#ours .tx .age").first.inner_text() != before
    page.close()
    assert not problems, "\n".join(problems)


def test_the_home_probe_card_does_not_touch_the_card_above_it(browser, site):
    page, problems = _open(browser, site, "cooks.html", 1280, 900)
    assert page.evaluate("getComputedStyle(document.getElementById('probeCard')).marginTop") == "14px"
    page.close()
    assert not problems, "\n".join(problems)


# ---------------------------------------------------------------- look and comfort settings (#258)
@pytest.mark.parametrize("page_name,w,h", [("index.html", 1280, 800), ("phone.html", 390, 844)])
def test_high_contrast_is_a_choice_in_settings_and_survives_a_reload(browser, site, page_name, w, h):
    page, problems = _open(browser, site, page_name, w, h)
    assert page.evaluate("document.documentElement.getAttribute('data-theme')") in (None, "day")   # the default follows the device
    page.click(".cog")
    page.wait_for_url("**/settings.html*")
    _section(page, "appearance")
    page.locator("input[aria-label='High contrast']").check()
    assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "contrast"
    assert page.evaluate("getComputedStyle(document.body).backgroundColor") == "rgb(0, 0, 0)"
    assert page.evaluate("localStorage.getItem('rc-theme')") == "contrast"
    page.reload()
    _ready(page, settle=False)
    assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "contrast"   # set before first paint, no flash
    assert page.locator("input[aria-label='High contrast']").is_checked()
    page.goto(f"{site}/{page_name}?fixture=1")                                                 # the dashboard and the phone page follow it
    page.wait_for_timeout(1000)
    assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "contrast"
    page.close()
    assert not problems, "\n".join(problems)


def test_match_this_device_follows_a_request_for_more_contrast(browser, site):
    ctx = browser.new_context(viewport={"width": 1280, "height": 800}, contrast="more")
    page = ctx.new_page()
    page.goto(f"{site}/cooks.html?fixture=1")
    _ready(page, settle=False)
    assert page.evaluate("localStorage.getItem('rc-theme')") is None   # nothing was chosen: Match this device
    assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "contrast"
    ctx.close()


@pytest.mark.parametrize("page_name", ["index.html", "phone.html"])
def test_reduce_motion_in_settings_stops_every_animation_and_is_remembered(browser, site, page_name):
    page, problems = _open(browser, site, page_name, 1280, 800)
    page.click(".cog")
    page.wait_for_url("**/settings.html*")
    _section(page, "accessibility")
    probe = "const d = document.createElement('div'); d.id = 'mo'; d.style.animation = 'rc-pulse 1s infinite'; d.style.transition = 'color 2s'; document.body.append(d);"
    page.evaluate(probe)
    assert page.evaluate("getComputedStyle(document.getElementById('mo')).animationName") != "none"   # the probe does animate by default
    page.locator("input[aria-label='Reduce motion']").check()
    assert page.evaluate("document.documentElement.getAttribute('data-motion')") == "reduce"
    assert page.evaluate("getComputedStyle(document.getElementById('mo')).animationName") == "none"
    assert page.evaluate("getComputedStyle(document.getElementById('mo')).transitionDuration") == "0s"
    page.reload()
    _ready(page, settle=False)
    assert page.evaluate("document.documentElement.getAttribute('data-motion')") == "reduce"
    page.locator("input[aria-label='Reduce motion']").uncheck()
    assert page.evaluate("document.documentElement.getAttribute('data-motion')") is None
    page.close()
    assert not problems, "\n".join(problems)


def test_the_phone_bar_leaves_probes_off_since_the_home_card_links_to_it(browser, site):
    page, problems = _open(browser, site, "cooks.html", 360, 800)
    assert not page.locator("nav.rail a[data-section=probes]").is_visible()
    assert page.locator("nav.rail a[data-section=past]").is_visible()
    assert page.locator("#pcLink").is_visible()
    page.close()
    page, _ = _open(browser, site, "cooks.html", 1280, 900)
    assert page.locator("nav.rail a[data-section=probes]").is_visible()
    page.close()
    assert not problems, "\n".join(problems)


# --- the refresh path (the page's own poll, run on demand): what a second answer does to the first paint ---

def _heard_fixture():
    return json.loads((ROOT / "web" / "fixtures" / "heard.json").read_text(encoding="utf-8"))


def _probes_page_with_answers(browser, site, answers):
    """Open probes.html with a frozen clock (no tick can change an age) and a heard.json that serves `answers` in order,
    one per load. Returns the page and a function that makes the page load again, as its 5-second poll would."""
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    problems: list[str] = []
    page.on("pageerror", lambda e: problems.append(f"script error: {e}"))
    page.clock.install()
    queue = list(answers)
    page.route("**/fixtures/heard.json", lambda r: r.fulfill(json=queue.pop(0) if len(queue) > 1 else queue[0]))
    page.goto(f"{site}/probes.html?fixture=1")
    page.wait_for_selector("#ours .tx, #ours .rc-empty")
    return page, problems, lambda: page.evaluate("window.__probesRefresh()")


def test_probes_summary_recovers_cleanly_when_the_radio_goes_silent_and_comes_back(browser, site):
    ok, silent = _heard_fixture(), _heard_fixture()
    silent["summary"]["radio_silent"] = True
    page, problems, refresh = _probes_page_with_answers(browser, site, [ok, silent, ok, silent])
    sum_text = lambda: page.inner_text("#oursSum")
    assert "connected" in sum_text() and "silent" not in sum_text()
    refresh()
    assert sum_text().strip() == "the radio is silent"
    refresh()                                                                  # back to normal: no leftover words in front of the counts
    assert "silent" not in sum_text() and "1 connected" in sum_text() and "1 weak" in sum_text()
    refresh()
    assert sum_text().strip() == "the radio is silent" and page.locator("#oursSum .cnt").count() == 0
    page.close()
    assert not problems, "\n".join(problems)


def test_probes_refresh_keeps_a_card_that_did_not_change_and_replaces_one_that_did(browser, site):
    first, second = _heard_fixture(), _heard_fixture()
    ours = [d for d in second["devices"] if d["ours"]]
    ours[1]["probes"][0]["temp_f"] = 251.0                                       # only the TP-07S moved
    page, problems, refresh = _probes_page_with_answers(browser, site, [first, second])
    assert page.locator("#ours .tx").count() == 2
    page.evaluate("document.querySelectorAll('#ours .tx').forEach((e, i) => e.__mark = 'm' + i)")   # a property, not an attribute: isEqualNode compares attributes
    refresh()
    marks = page.evaluate("[...document.querySelectorAll('#ours .tx')].map(e => e.__mark || null)")
    assert marks == ["m0", None]                                                 # the first card is the same element; the changed one is new
    assert "251.0" in page.inner_text("#ours")
    page.close()
    assert not problems, "\n".join(problems)


def test_a_probe_without_its_own_timestamp_takes_the_age_of_its_transmitter(browser, site):
    fx = _heard_fixture()
    d = next(x for x in fx["devices"] if x["ours"] and x["device_id"] == "56")
    d["seconds_since"] = 300                                                     # the transmitter itself has been quiet for 5 minutes
    d["probes"][0]["read_at"] = None
    page, problems, _ = _probes_page_with_answers(browser, site, [fx])
    row = page.locator("#ours .tx").first.locator(".prl > li").first
    assert "not read lately" in row.inner_text() and "prl-old" in (row.get_attribute("class") or "")   # not shown as a fresh number
    page.close()
    assert not problems, "\n".join(problems)


def test_the_models_table_region_has_a_short_name(browser, site):
    page, problems = _open(browser, site, "probes.html", 1280, 900)
    assert page.get_attribute(".tablewrap", "aria-label") == "Supported models"
    page.close()
    assert not problems, "\n".join(problems)



@pytest.mark.parametrize("w,h", [(1100, 700), (1280, 720), (1280, 800), (1366, 768), (1512, 860), (1920, 1080), (390, 844)])
def test_the_countdown_fits_inside_its_card_at_common_screen_sizes(browser, site, w, h):
    """The figures are in a monospace font, which is wider than the old one: the countdown must not run out of its card."""
    page, problems = _open(browser, site, "index.html" if w > 600 else "phone.html", w, h)
    sel = ".count"
    box = page.evaluate("s => { const e = document.querySelector(s); return [e.scrollWidth, e.clientWidth, e.getBoundingClientRect().right, e.closest('.p, .hero, .ph, body').getBoundingClientRect().right]; }", sel)
    assert box[0] <= box[1] + 1, f"the countdown is {box[0]}px wide in a {box[1]}px box at {w}x{h}"
    assert box[2] <= box[3] + 1, f"the countdown sticks out of its card at {w}x{h}: {box}"
    page.close()
    assert not problems, "\n".join(problems)


# ---------------------------------------------------------------- the Settings page (#264)
DAY_PAGE = "b6c0a1"   # color.sage.300 in tokens.json, the Day page color


@pytest.mark.parametrize("w", [1280, 390])
def test_settings_theme_samples_keep_their_size(browser, site, w):
    page, problems = _open(browser, site, "settings.html#appearance", w, 900)
    dots = page.eval_on_selector_all(".set-sw-one i", "els => els.map(e => Math.round(e.getBoundingClientRect().width))")
    assert len(dots) == 21 and set(dots) == {10}, dots   # the dots stay round, the label gives way instead
    assert page.evaluate("document.documentElement.scrollWidth") <= w + 1
    page.close()
    assert not problems, "\n".join(problems)


def test_settings_page_has_every_choice_and_the_saved_state_follows_the_browser(browser, site):
    page, problems = _open(browser, site, "settings.html", 1280, 900)
    assert page.text_content("h1") == "Settings" and page.locator("main").count() == 1
    sections = [t.lower() for t in page.locator(".set-nav b").all_inner_texts()]
    assert sections == ["appearance", "accessibility", "sound", "alerts", "units", "record", "display", "about"]
    assert [t.lower() for t in page.locator(".set-panel h2").all_inner_texts()] == sections   # the list and the headings say the same
    for label in ("Match this device", "Night", "Day", "High contrast"):
        assert page.locator(f"input[aria-label='{label}']").count() == 1
    assert page.locator(".set-sw-one").count() == 7   # a sample for Night and Day under Match this device, then each theme, Mission Ops and Ember included
    page.locator("input[aria-label='High contrast']").check()
    _section(page, "accessibility")
    page.locator("input[aria-label='Reduce motion']").check()
    assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "contrast"
    page.goto(f"{site}/cooks.html?fixture=1")   # another page, same browser: the cog leads to the page, which shows what was saved
    _ready(page, settle=False)
    page.click(".cog")
    page.wait_for_url("**/settings.html*")
    assert page.locator("input[aria-label='High contrast']").is_checked()   # a wide screen opens the first section
    _section(page, "accessibility")
    assert page.locator("input[aria-label='Reduce motion']").is_checked()
    page.close()
    assert not problems, "\n".join(problems)


def test_the_cog_on_the_settings_page_scrolls_to_the_top_and_is_marked_as_the_current_page(browser, site):
    page, problems = _open(browser, site, "settings.html", 1280, 420)
    page.evaluate("scrollTo(0, document.documentElement.scrollHeight)")
    assert page.evaluate("scrollY") > 0                                    # there is somewhere to scroll from
    cog = page.locator("nav.rail .cog")
    assert cog.get_attribute("aria-current") == "page" and cog.get_attribute("aria-haspopup") is None
    assert page.evaluate("getComputedStyle(document.querySelector('nav.rail .cog')).boxShadow") != "none"   # a visible marker, not only for a screen reader
    cog.click()                                                            # on the page itself the cog does not reload it
    page.wait_for_function("scrollY === 0", timeout=3000)
    assert page.locator("nav.rail .cog").get_attribute("href").startswith("/settings.html")
    page.close()
    assert not problems, "\n".join(problems)


SETTINGS_SECTIONS = ["appearance", "accessibility", "sound", "alerts", "units", "record", "display", "about"]


def _visible_panels(page, want=None):
    """The sections on screen. With `want`, wait (a hash change is asynchronous) until they are those, and return them."""
    got = None
    for _ in range(40):
        got = page.eval_on_selector_all(".set-panel", "els => els.filter(e => !e.hidden && e.offsetParent !== null).map(e => e.id.slice(4))")
        if want is None or got == want:
            break
        page.wait_for_timeout(50)
    return got


@pytest.mark.parametrize("section", SETTINGS_SECTIONS)
@pytest.mark.parametrize("w", [1280, 390])
def test_each_settings_section_is_reachable_at_its_own_address(browser, site, section, w):   # #511
    if section == "display" and w == 390:
        pytest.skip("full screen is not offered on a phone, so there is no Display section there")
    page, problems = _open(browser, site, f"settings.html#{section}", w, 900)
    assert _visible_panels(page, [section]) == [section]                       # that section and no other
    assert page.locator(f".set-panel#sec-{section} h2").inner_text().lower() == section
    current = page.eval_on_selector_all(".set-nav a[aria-current=page]", "els => els.map(e => e.getAttribute('href'))")
    assert current == [f"#{section}"]
    assert page.evaluate("document.documentElement.scrollWidth") <= w + 1
    page.close()
    assert not problems, "\n".join(problems)


def test_the_side_list_marks_the_current_section_and_a_click_changes_the_address(browser, site):   # #511
    page, problems = _open(browser, site, "settings.html", 1280, 900)
    assert _visible_panels(page, ["appearance"]) == ["appearance"] and page.locator(".set-nav").is_visible()   # a wide screen opens the first
    assert page.locator(".set-nav a[aria-current=page]").get_attribute("href") == "#appearance"
    page.locator(".set-nav a[href='#sound']").click()
    assert page.url.endswith("settings.html?fixture=1#sound")      # the fixture parameter stays, the section is the address
    assert _visible_panels(page, ["sound"]) == ["sound"] and page.locator(".set-nav").is_visible()
    assert page.locator(".set-nav a[aria-current=page]").get_attribute("href") == "#sound"
    assert page.locator(".set-nav a[aria-current=page]").count() == 1
    page.go_back()                                                  # each section is a step in the history
    assert _visible_panels(page, ["appearance"]) == ["appearance"] and page.locator(".set-nav a[aria-current=page]").get_attribute("href") == "#appearance"
    page.close()
    assert not problems, "\n".join(problems)


def test_an_unknown_settings_address_is_the_same_as_none(browser, site):   # #511
    page, problems = _open(browser, site, "settings.html#nonsense", 1280, 900)
    assert _visible_panels(page, ["appearance"]) == ["appearance"]
    page.close()
    page, problems2 = _open(browser, site, "settings.html#nonsense", 390, 844)
    assert _visible_panels(page, []) == [] and page.locator(".set-nav").is_visible()
    page.close()
    assert not problems and not problems2


def test_a_phone_shows_the_list_of_sections_first_and_each_section_has_a_way_back(browser, site):   # #511
    page, problems = _open(browser, site, "settings.html", 390, 844)
    assert _visible_panels(page, []) == [] and page.locator(".set-nav").is_visible()
    assert page.locator(".set-nav a").count() == 7                  # no Display: full screen is not offered on a phone
    assert page.locator(".set-nav a[aria-current=page]").count() == 0
    boxes = page.eval_on_selector_all(".set-nav a", "els => els.map(e => Math.round(e.getBoundingClientRect().height))")
    assert min(boxes) >= 44, boxes                                  # a touch target
    page.locator(".set-nav a[href='#sound']").click()
    assert _visible_panels(page, ["sound"]) == ["sound"] and not page.locator(".set-nav").is_visible()
    assert page.evaluate("document.activeElement.textContent") == "Sound"   # focus moves to the section's heading
    page.locator("#sec-sound .set-back").click()                    # the way back
    assert _visible_panels(page, []) == [] and page.locator(".set-nav").is_visible()
    assert page.evaluate("document.activeElement.getAttribute('href')") == "#sound"   # ... to the entry it came from
    page.locator(".set-nav a[href='#alerts']").click()
    page.go_back()                                                  # the browser's Back does the same
    assert _visible_panels(page, []) == [] and page.locator(".set-nav").is_visible()
    page.close()
    assert not problems, "\n".join(problems)


def test_the_screen_size_decides_between_a_list_page_and_a_side_list(browser, site):   # #511
    page, problems = _open(browser, site, "settings.html", 1280, 900)
    assert _visible_panels(page, ["appearance"]) == ["appearance"]
    page.set_viewport_size({"width": 390, "height": 844})           # narrowed with no section in the address: the list
    assert _visible_panels(page, []) == [] and page.locator(".set-nav").is_visible()
    page.goto(f"{site}/settings.html?fixture=1#accessibility")
    assert _visible_panels(page, ["accessibility"]) == ["accessibility"] and not page.locator(".set-nav").is_visible()
    page.set_viewport_size({"width": 1280, "height": 900})          # widened: the section stays, with the list beside it
    assert _visible_panels(page, ["accessibility"]) == ["accessibility"] and page.locator(".set-nav").is_visible()
    page.close()
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("w,h", [(1280, 900), (390, 844)])
def test_a_link_to_a_setting_opens_that_section_of_the_settings_page(browser, site, w, h):   # #511
    page, problems = _open(browser, site, "faq.html", w, h)
    link = page.locator("a[data-page='settings.html#about']")
    assert link.count() == 1 and "fixture=1" in link.get_attribute("href")   # like every link between pages
    link.evaluate("a => a.closest('details')?.setAttribute('open', '')")
    link.click()
    page.wait_for_url("**/settings.html?fixture=1#about")
    assert _visible_panels(page, ["about"]) == ["about"]
    assert page.get_by_role("link", name="Source and license", exact=True).is_visible()
    page.close()
    assert not problems, "\n".join(problems)


def test_a_note_inside_the_settings_page_links_to_the_section_it_names(browser, site):   # #511
    page, problems = _open(browser, site, "settings.html#accessibility", 1280, 900)
    page.locator("#sec-accessibility .set-note a", has_text="Appearance").click()
    assert _visible_panels(page, ["appearance"]) == ["appearance"]
    page.close()
    assert not problems, "\n".join(problems)


def test_keyboard_focus_follows_the_section_when_the_open_one_closes_on_a_wide_screen(browser, site):   # #521 review
    page, problems = _open(browser, site, "settings.html#accessibility", 1280, 900)
    page.locator("#sec-accessibility .set-note a", has_text="Appearance").focus()
    page.keyboard.press("Enter")
    assert _visible_panels(page, ["appearance"]) == ["appearance"]
    assert page.evaluate("document.activeElement.id") == "sec-appearance-h"          # not <body>
    page.goto(_url(site, "settings.html#sound"))
    page.reload()
    _ready(page)
    page.locator("#sec-sound input[type=range]").focus()
    page.evaluate("history.back()")                                                  # the section under focus closes
    assert _visible_panels(page, ["appearance"]) == ["appearance"]
    assert page.evaluate("document.activeElement.tagName") != "BODY"
    page.locator(".set-nav a[href='#sound']").click()                                # a click in the list keeps its focus there
    assert _visible_panels(page, ["sound"]) == ["sound"]
    assert page.evaluate("document.activeElement.getAttribute('href')") == "#sound"
    page.close()
    assert not problems, "\n".join(problems)


def test_the_sound_section_says_that_sound_off_silences_the_alarm(browser, site):   # #521 review
    page, problems = _open(browser, site, "settings.html#sound", 1280, 900)
    assert "An alarm always shows its banner. It sounds unless Sound is off." in page.locator("#sec-sound").inner_text()
    page.close()
    page, problems2 = _open(browser, site, "settings.html#alerts", 1280, 900)
    assert "An alarm always shows its banner. It sounds unless Sound is off." in page.locator("#sec-alerts").inner_text()
    page.close()
    assert not problems and not problems2


@pytest.mark.parametrize("w", [768, 901])
def test_the_look_rows_keep_room_for_their_text_on_a_tablet(browser, site, w):   # #521 review: the samples look at the panel, not the window
    page, problems = _open(browser, site, "settings.html#appearance", w, 900)
    widths = page.eval_on_selector_all("#sec-appearance .set-row .set-l", "els => els.map(e => Math.round(e.getBoundingClientRect().width))")
    assert min(widths) >= 140, widths
    page.close()
    assert not problems, "\n".join(problems)


def test_the_settings_entry_in_the_phone_bar_goes_back_to_the_list_from_inside_a_section(browser, site):   # #521 review
    page, problems = _open(browser, site, "settings.html#sound", 390, 844)
    assert _visible_panels(page, ["sound"]) == ["sound"]
    page.locator("nav.rail .cog").click()
    assert _visible_panels(page, []) == [] and page.locator(".set-nav").is_visible()
    page.close()
    assert not problems, "\n".join(problems)


def test_a_section_opened_on_a_short_window_is_not_left_above_the_top_edge(browser, site):   # #521 review
    page, problems = _open(browser, site, "settings.html#appearance", 1024, 500)
    page.evaluate("scrollTo(0, document.documentElement.scrollHeight)")
    page.locator(".set-nav a[href='#sound']").click()
    assert _visible_panels(page, ["sound"]) == ["sound"]
    page.wait_for_timeout(200)
    assert page.evaluate("document.querySelector('#sec-sound-h').getBoundingClientRect().top") >= 0
    page.close()
    assert not problems, "\n".join(problems)


def test_the_page_title_names_the_open_section_and_the_back_link_steps_back(browser, site):   # #521 review
    page, problems = _open(browser, site, "settings.html#sound", 1280, 900)
    assert page.title() == "Sound - Roast Command settings"
    page.close()
    page, problems2 = _open(browser, site, "settings.html", 390, 844)
    page.locator(".set-nav a[href='#sound']").click()
    _visible_panels(page, ["sound"])
    n = page.evaluate("history.length")
    page.locator("#sec-sound .set-back").click()
    assert _visible_panels(page, []) == []
    assert page.evaluate("history.length") == n                                      # no new history step
    page.close()
    assert not problems and not problems2


def test_a_link_between_pages_keeps_the_part_of_the_page_it_names(browser, site):   # #511: withKey dropped the # before
    page, problems = _open(browser, site, "cooks.html", 1280, 900)
    got = page.evaluate("import('/js/util.js').then(m => [m.withKey('settings.html#sound'), m.withKey('faq.html'), m.withKey('debrief.html?cook=a#x')])")
    assert got == ["/settings.html?fixture=1#sound", "/faq.html?fixture=1", "/debrief.html?cook=a&fixture=1#x"]
    page.close()
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("address,w", [("settings.html", 1280), ("settings.html", 390), ("settings.html#sound", 390)])
def test_opening_a_section_waits_for_a_settings_page_that_draws_late(browser, site, address, w):   # #554
    """`_section` itself: on a slow machine it can be called before settings.js has drawn the list."""
    source = (ROOT / "web/js/settings.js").read_text(encoding="utf-8")
    page = browser.new_page(viewport={"width": w, "height": 900})
    page.route("**/js/settings.js*", lambda r: r.fulfill(body="await new Promise(go => { window.__draw = go; });\n" + source, content_type="text/javascript"))
    page.goto(_url(site, address))
    page.wait_for_function("!!window.__draw")
    assert page.locator(".set-nav").count() == 0        # nothing is drawn yet
    page.evaluate("void setTimeout(window.__draw, 500)")
    page.set_default_timeout(10000)
    _section(page, "alerts")
    assert _visible_panels(page, ["alerts"]) == ["alerts"]
    page.close()


def test_splitting_settings_into_sections_keeps_every_key_it_saved_before(browser, site):   # #511
    page, problems = _open(browser, site, "settings.html", 1280, 900)
    for name, label in (("appearance", "High contrast"), ("appearance", "Scanlines and glow"), ("accessibility", "Reduce motion"), ("sound", "Command"),
                        ("alerts", "Info makes a sound"), ("units", "Weight in pounds and ounces")):
        _section(page, name)
        box = page.get_by_label(label, exact=True)
        box.uncheck() if label == "Scanlines and glow" else box.check()
    keys = page.evaluate("Object.keys(localStorage).filter(k => k.startsWith('rc-')).sort()")
    assert keys == ["rc-fx", "rc-motion", "rc-settings", "rc-soundset", "rc-theme"], keys
    saved = page.evaluate("JSON.parse(localStorage.getItem('rc-settings'))")
    assert saved["levels"]["info"] is True and saved["weightUnit"] == "lb_oz"
    page.close()
    assert not problems, "\n".join(problems)


def test_the_settings_page_only_promises_that_look_and_comfort_leave_alarms_alone(browser, site):
    page, problems = _open(browser, site, "settings.html", 1280, 900)
    lede = page.inner_text(".lede")
    assert "Appearance and Accessibility never change alarm words, shapes or sounds." in lede
    assert "do not change with any of these" not in lede      # Sound off, on the same page, does silence alarms
    page.close()
    assert not problems, "\n".join(problems)


def test_the_full_screen_button_on_the_settings_page_leaves_full_screen_when_it_is_on(browser, site):
    page, problems = _open(browser, site, "settings.html#display", 1280, 900)
    page.evaluate("""() => {
        window.__fs = null; window.__calls = [];
        Object.defineProperty(document, 'fullscreenElement', { get: () => window.__fs, configurable: true });
        document.documentElement.requestFullscreen = () => { __calls.push('enter'); __fs = document.documentElement; document.dispatchEvent(new Event('fullscreenchange')); return Promise.resolve(); };
        document.exitFullscreen = () => { __calls.push('exit'); __fs = null; document.dispatchEvent(new Event('fullscreenchange')); return Promise.resolve(); };
    }""")
    page.locator("#settings button:text-is('Full screen')").click()
    assert page.evaluate("__calls") == ["enter"]
    page.locator("#settings button:text-is('Leave full screen')").click()   # the button on the page is the same one: it must now leave
    assert page.evaluate("__calls") == ["enter", "exit"]
    assert page.locator("#settings button:text-is('Full screen')").count() == 1
    page.close()
    assert not problems, "\n".join(problems)


_FS_STUB = """() => {
    window.__fs = null; window.__calls = [];
    Object.defineProperty(document, 'fullscreenElement', { get: () => window.__fs, configurable: true });
    document.documentElement.requestFullscreen = () => { __calls.push('enter'); __fs = document.documentElement; document.dispatchEvent(new Event('fullscreenchange')); return Promise.resolve(); };
    document.exitFullscreen = () => { __calls.push('exit'); __fs = null; document.dispatchEvent(new Event('fullscreenchange')); return Promise.resolve(); };
}"""


def test_the_cook_screen_has_no_full_button(browser, site):
    page, problems = _open(browser, site, "index.html", 1280, 800)
    assert page.locator("#fsBtn").count() == 0
    assert page.locator("header.top button", has_text="FULL").count() == 0
    page.close()
    assert not problems, "\n".join(problems)


def test_settings_turns_full_screen_on_and_off_and_remembers_it(browser, site):
    page, problems = _open(browser, site, "settings.html#display", 1280, 900)
    page.evaluate(_FS_STUB)
    page.locator("#settings button:text-is('Full screen')").click()
    assert page.evaluate("localStorage.getItem('rc-fullscreen')") == "on"
    page.locator("#settings button:text-is('Leave full screen')").click()
    assert page.evaluate("localStorage.getItem('rc-fullscreen')") is None
    page.close()
    assert not problems, "\n".join(problems)

def test_full_screen_hides_the_menu_on_the_dashboard_only(browser, site):
    """The TV view (the dashboard) drops the menu in full screen; every other page, Home included, keeps it, so a person can still move around."""
    for name, shown in (("index.html", False), ("cooks.html", True), ("settings.html", True), ("record.html", True)):
        page, problems = _open(browser, site, name, 1280, 900)
        page.wait_for_selector("nav.rail")
        entered = page.evaluate("document.documentElement.requestFullscreen().then(() => true, () => false)")
        if not entered:
            page.close()
            pytest.skip("this browser would not enter full screen")
        page.wait_for_timeout(300)
        assert page.locator("nav.rail").is_visible() is shown, name
        page.close()
        assert not problems, "\n".join(problems)



def test_the_dashboard_menu_key_shows_the_menu_in_full_screen_and_hides_it_again(browser, site):
    page, problems = _open(browser, site, "index.html", 1280, 900)
    page.wait_for_selector("nav.rail")
    if not page.evaluate("document.documentElement.requestFullscreen().then(() => true, () => false)"):
        page.close()
        pytest.skip("this browser would not enter full screen")
    key = page.locator("header.top button:text-is('Menu')")
    key.wait_for()
    assert not page.locator("nav.rail").is_visible()
    key.click()
    assert page.locator("nav.rail").is_visible()
    assert page.evaluate("!!document.fullscreenElement")          # still full screen
    key.click()
    assert not page.locator("nav.rail").is_visible()
    page.evaluate("document.exitFullscreen()")
    page.wait_for_function("!document.fullscreenElement")
    key.wait_for(state="detached")   # fullscreenElement clears a moment before the fullscreenchange that removes the key
    page.close()
    assert not problems, "\n".join(problems)


def _real_full_screen_page(browser, site, name, touch=False):
    """A page opened with the choice already on and the browser NOT in full screen, no stubs: the tap has to be a real one."""
    ctx = browser.new_context(viewport={"width": 1280, "height": 900}, has_touch=touch)
    ctx.add_init_script("localStorage.setItem('rc-fullscreen', 'on')")
    page = ctx.new_page()
    problems: list[str] = []
    page.on("pageerror", lambda e: problems.append(f"script error: {e}"))
    page.goto(f"{site}/{name}?fixture=1")
    page.wait_for_selector(".fs-hint")
    return page, problems


def test_a_finger_tap_enters_full_screen(browser, site):
    """The browser counts a touch only when the finger lifts, so the hint must listen for the click, not the press."""
    page, problems = _real_full_screen_page(browser, site, "notifications.html", touch=True)
    page.touchscreen.tap(600, 450)
    page.wait_for_function("!!document.fullscreenElement", timeout=3000)
    assert page.locator(".fs-hint").count() == 0
    page.context.close()
    assert not problems, "\n".join(problems)


def test_esc_as_the_first_key_does_not_use_up_the_full_screen_hint(browser, site):
    page, problems = _real_full_screen_page(browser, site, "notifications.html")
    page.keyboard.press("Escape")
    assert page.locator(".fs-hint").count() == 1
    assert not page.evaluate("!!document.fullscreenElement")
    page.mouse.click(600, 450)
    page.wait_for_function("!!document.fullscreenElement", timeout=3000)
    page.context.close()
    assert not problems, "\n".join(problems)


def test_the_settings_button_turns_full_screen_on_when_the_choice_is_already_on(browser, site):
    """On a new page with the choice saved, pressing Settings' Full screen button must enter, not enter and then leave again."""
    page, problems = _real_full_screen_page(browser, site, "settings.html")
    page.evaluate("location.hash = '#display'")   # the Full screen button lives in the Display section
    page.locator("#settings button:text-is('Full screen')").click()
    page.wait_for_function("!!document.fullscreenElement", timeout=3000)
    page.wait_for_timeout(300)
    assert page.evaluate("!!document.fullscreenElement")
    assert page.evaluate("localStorage.getItem('rc-fullscreen')") == "on"
    page.context.close()
    assert not problems, "\n".join(problems)


def test_a_menu_link_press_does_not_spend_the_full_screen_hint(browser, site):
    page, problems = _real_full_screen_page(browser, site, "notifications.html")
    page.evaluate("document.querySelector('nav.rail a[href]').addEventListener('click', e => e.preventDefault())")
    page.locator("nav.rail a[href]").first.click()
    assert not page.evaluate("!!document.fullscreenElement")
    assert page.locator(".fs-hint").count() == 1
    page.context.close()
    assert not problems, "\n".join(problems)


def test_the_first_press_on_a_dashboard_button_still_lands_after_entering_full_screen(browser, site):
    """Entering full screen on the press moved the page before the release, so the click missed (1920 x 1080 CONTROL, Dismiss)."""
    page, problems = _real_full_screen_page(browser, site, "index.html")
    page.evaluate("window.__hit = 0; document.querySelector('header.top').insertAdjacentHTML('beforeend', '<button id=probe class=tbtn>Probe</button>'); probe.addEventListener('click', e => { __hit++; (window.__ev = window.__ev || []).push([e.detail, e.isTrusted]) })")
    page.locator("#probe").click()
    page.wait_for_function("!!document.fullscreenElement", timeout=3000)
    assert page.evaluate("__hit") == 1, page.evaluate("__ev")
    page.context.close()
    assert not problems, "\n".join(problems)


def test_the_first_press_on_open_on_phone_shows_the_code_and_does_not_enter_full_screen(browser, site):
    """With the choice saved, the page-wide hint listener must leave Home's Open on phone button alone, or the button and its code vanish."""
    page, problems = _real_full_screen_page(browser, site, "cooks.html")
    page.wait_for_selector('#cards [data-act="phone"]')
    page.locator('#cards [data-act="phone"]').first.click()
    page.wait_for_timeout(300)
    assert page.locator("#cards .rc-qr-panel").count() == 1
    assert not page.evaluate("!!document.fullscreenElement")
    assert page.locator(".fs-hint").count() == 1   # the hint is still waiting for a press elsewhere
    page.context.close()
    assert not problems, "\n".join(problems)


def test_a_new_page_asks_for_a_tap_to_bring_full_screen_back(browser, site):
    page, problems = _open(browser, site, "cooks.html", 1280, 800)
    page.evaluate("localStorage.setItem('rc-fullscreen', 'on')")
    page.goto(f"{site}/notifications.html?fixture=1")   # the browser left full screen with the old page
    page.evaluate(_FS_STUB)
    page.wait_for_selector(".fs-hint")
    assert "Tap anywhere to go full screen" in page.inner_text(".fs-hint")
    page.mouse.click(600, 400)
    page.wait_for_function("window.__calls.length === 1")
    assert page.evaluate("__calls") == ["enter"]
    assert page.locator(".fs-hint").count() == 0
    page.close()
    assert not problems, "\n".join(problems)


def test_there_is_no_full_screen_hint_when_it_is_off_or_on_a_phone(browser, site):
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    page.goto(f"{site}/cooks.html?fixture=1")
    page.wait_for_selector("nav.rail")
    assert page.locator(".fs-hint").count() == 0
    page.evaluate("localStorage.setItem('rc-fullscreen', 'on')")
    page.close()
    page = browser.new_page(viewport={"width": 390, "height": 800})
    page.goto(f"{site}/phone.html?fixture=1")
    page.evaluate("localStorage.setItem('rc-fullscreen', 'on')")
    page.goto(f"{site}/notifications.html?fixture=1")
    page.wait_for_selector("nav.rail")
    assert page.locator(".fs-hint").count() == 0
    page.close()


def test_the_settings_page_has_no_link_to_itself_left_over_from_the_popup(browser, site):
    page, problems = _open(browser, site, "settings.html", 1280, 900)
    assert page.get_by_text("All settings are on the").count() == 0
    assert page.locator("#settings a[href*='settings.html']").count() == 0
    page.close()
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("theme", ["night", "day", "contrast", "mission", "ember"])
@pytest.mark.parametrize("w,h", [(1280, 900), (390, 844)])
def test_settings_page_text_and_theme_samples_are_readable_and_fit(browser, site, theme, w, h):
    ctx = browser.new_context(viewport={"width": w, "height": h})
    ctx.add_init_script(f"localStorage.setItem('rc-theme', '{theme}')")
    page = ctx.new_page()
    page.goto(f"{site}/settings.html?fixture=1#appearance")
    _ready(page, settle=False)
    found = page.evaluate(CONTRAST_JS, "main")
    found += page.evaluate(CONTRAST_JS, ".set-sw-one")   # the samples show other themes' colors, each against its own page color
    assert len(found) >= 10, found
    bad = [f"{t} '{x}' {r}:1" for t, x, r in found if r < 4.5]
    assert not bad, f"settings in {theme} at {w}: " + "; ".join(bad)
    assert page.evaluate("document.documentElement.scrollWidth") <= w
    # the sample really is that theme's: Day's page color in the Day sample while the page itself is in another theme
    bg = page.evaluate("getComputedStyle(document.querySelector('.set-sw-one[data-preview=day]')).backgroundColor")
    assert bg == "rgb(%s)" % ", ".join(str(int(v, 16)) for v in (DAY_PAGE[0:2], DAY_PAGE[2:4], DAY_PAGE[4:6])), bg


# Every element that animates on the dashboard, by the selector and markup that make it appear: they blink, spin, scroll or pulse
ANIMATED = {
    "alarm card": ("alarmcard", '<div class="alarmcard" id="mo1">alarm</div>'),
    "connection bar": ("lost", '<div class="lost" id="mo2">lost</div>'),
    "alarm word": ("ann", '<div class="ann" id="mo3"><span class="a">ALARM</span></div>'),
    "3D loading ring": ("load3d", '<div class="load3d" id="mo4"><i></i></div>'),
    "log ticker": ("log", '<div class="log" id="mo5"><span class="run">ticker</span></div>'),
}


def _animating(page):
    """Every element on the page that has an animation or a non-zero transition right now."""
    return page.evaluate("""() => [...document.querySelectorAll('*')].filter(e => {
        const c = getComputedStyle(e);
        return c.animationName !== 'none' || c.transitionDuration.split(',').some(t => parseFloat(t) > 0);
    }).map(e => e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') + (e.className && e.className.baseVal === undefined ? '.' + String(e.className).trim().split(' ').join('.') : ''))""")


def test_the_device_reduced_motion_setting_stops_every_animation_with_the_setting_off(browser, site):
    """Settings says Reduce motion 'Off follows your device setting', so a device set to less motion must stop the alarm card,
    the connection bar and everything else, as the checkbox does (#263)."""
    markup = "".join(m for _, m in ANIMATED.values())
    ctx = browser.new_context(viewport={"width": 1280, "height": 800}, reduced_motion="reduce")
    page = ctx.new_page()
    problems: list[str] = []
    page.on("pageerror", lambda e: problems.append(f"script error: {e}"))
    page.goto(f"{site}/index.html?fixture=1")
    _ready(page)
    assert page.evaluate("document.documentElement.getAttribute('data-motion')") is None     # the setting is Off: only the device asks
    page.evaluate("m => document.body.insertAdjacentHTML('beforeend', m)", markup)
    assert _animating(page) == [], "still moving with the device set to reduced motion"
    ctx.close()
    assert not problems, "\n".join(problems)


def test_the_same_elements_do_animate_when_the_device_has_no_preference(browser, site):
    """The check above means something only if these elements do move otherwise."""
    markup = "".join(m for _, m in ANIMATED.values())
    ctx = browser.new_context(viewport={"width": 1280, "height": 800}, reduced_motion="no-preference")
    page = ctx.new_page()
    page.goto(f"{site}/index.html?fixture=1")
    _ready(page)
    page.evaluate("m => document.body.insertAdjacentHTML('beforeend', m)", markup)
    moving = _animating(page)
    missing = [what for what, (cls, _) in ANIMATED.items() if not any(cls in m for m in moving)]
    assert not missing, f"{missing} should animate by default; moving: {moving}"
    ctx.close()


def _saved_prefs(page):
    return page.evaluate("JSON.parse(localStorage.getItem('rc-settings') || '{}')")


def test_revealing_hidden_trophies_asks_first_and_can_be_turned_off_without_asking(browser, site):
    page, problems = _open(browser, site, "settings.html#record", 1280, 900)
    box = page.get_by_label("Reveal hidden trophies", exact=True)
    assert not box.is_checked() and page.locator(".set-ask").is_hidden()
    box.click()                                                       # asks; nothing is saved yet
    assert page.locator(".set-ask").is_visible() and not box.is_checked()
    assert "spoiler" in page.inner_text(".set-ask").lower()
    desc = page.locator(".set-ask").get_attribute("aria-describedby")
    assert desc and page.locator(f"#{desc}").inner_text() == page.locator(".set-ask p").inner_text()
    assert not _saved_prefs(page).get("revealHidden")
    page.get_by_role("button", name="Keep them hidden").click()
    assert page.locator(".set-ask").is_hidden() and not _saved_prefs(page).get("revealHidden")
    box.click()
    page.get_by_role("button", name="Show them").click()
    assert box.is_checked() and _saved_prefs(page)["revealHidden"] is True
    box.uncheck()                                                     # hiding again needs no question
    assert page.locator(".set-ask").is_hidden() and _saved_prefs(page)["revealHidden"] is False
    page.close()
    assert not problems, "\n".join(problems)


def test_the_record_page_names_hidden_trophies_only_after_reveal_is_on(browser, live):
    base, hub, post = live
    page, problems = _live_page(browser)
    page.goto(f"{base}/record.html")
    page.wait_for_selector(".trophy")
    assert page.locator(".hiddenone").count() >= 8 and "Operation Whole Hog" not in page.inner_text("main")
    page.evaluate("localStorage.setItem('rc-settings', JSON.stringify({revealHidden: true}))")
    page.goto(f"{base}/record.html")
    page.wait_for_selector(".trophy")
    assert page.locator(".hiddenone").count() == 0
    text = page.inner_text("main")
    assert "Operation Whole Hog" in text and "50 lb" in text and "hidden" in text.lower()
    page.close()
    assert not problems, "\n".join(problems)


def _unlock_mission(page, unlocked: bool):
    """Answer the page's awards request with Mission Ops unlocked (or not), as a server with fewer or more counted cooks would."""
    def answer(route):
        fx = json.loads((ROOT / "web" / "fixtures" / "awards.json").read_text(encoding="utf-8"))
        for t in fx["themes"]:
            t["unlocked"], t["left"] = unlocked, 0 if unlocked else 3
        route.fulfill(json=fx)
    page.route("**/fixtures/awards.json", answer)


def test_a_locked_look_is_listed_with_how_to_earn_it_and_cannot_be_picked(browser, site):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    _unlock_mission(page, False)
    page.goto(f"{site}/settings.html?fixture=1#appearance")
    _ready(page, settle=False)
    page.get_by_label("Mission Ops", exact=True).wait_for()
    fx = json.loads((ROOT / "web" / "fixtures" / "awards.json").read_text(encoding="utf-8"))["themes"][0]
    radio = page.get_by_label("Mission Ops", exact=True)
    assert radio.is_disabled() and not radio.is_checked()
    text = page.inner_text("main")
    assert "Locked." in text and fx["rank_name"] in text and "3 to go" in text
    # Night, Day and High contrast are never locked
    assert all(page.get_by_label(n, exact=True).is_enabled() for n in ("Night", "Day", "High contrast"))
    page.close()


def test_ember_is_listed_with_its_rank_and_can_be_picked_once_unlocked(browser, site):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    page = ctx.new_page()
    page.goto(f"{site}/settings.html?fixture=1")                      # the fixture has Mission Ops open and Ember not yet
    radio = page.get_by_label("Ember", exact=True)
    page.wait_for_function("/Locked/.test(document.querySelector('main').innerText)")
    assert radio.is_disabled() and not page.get_by_label("Mission Ops", exact=True).is_disabled()
    assert "Reach the rank of Roast Officer: 15 counted cooks. 7 to go." in page.inner_text("main")
    _unlock_mission(page, True)
    page.goto(f"{site}/settings.html?fixture=1")
    page.wait_for_function("!document.querySelector('input[aria-label=\"Ember\"]').disabled")
    page.get_by_label("Ember", exact=True).check()
    assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "ember"
    page.goto(f"{site}/index.html?fixture=1")
    assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "ember"
    ctx.close()


def test_the_record_page_follows_the_reveal_option_without_a_reload(browser, live):
    base, hub, post = live
    page, problems = _live_page(browser)
    page.goto(f"{base}/record.html")
    page.wait_for_selector(".trophy")
    assert page.locator(".hiddenone").count() >= 8 and "Operation Whole Hog" not in page.inner_text("main")
    # what Settings does, here or in another tab: save the option and announce it
    page.evaluate("localStorage.setItem('rc-settings', JSON.stringify({revealHidden: true})); "
                  "window.dispatchEvent(new StorageEvent('storage', {key: 'rc-settings'}))")
    page.wait_for_function("document.querySelectorAll('.hiddenone').length === 0")
    assert "Operation Whole Hog" in page.inner_text("main")
    page.evaluate("localStorage.setItem('rc-settings', JSON.stringify({revealHidden: false})); "
                  "window.dispatchEvent(new StorageEvent('storage', {key: 'rc-settings'}))")
    page.wait_for_function("document.querySelectorAll('.hiddenone').length >= 8")
    assert "Operation Whole Hog" not in page.inner_text("main")
    page.close()
    assert not problems, "\n".join(problems)


def test_an_unlocked_look_can_be_picked_and_is_kept(browser, site):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    page = ctx.new_page()
    _unlock_mission(page, True)
    page.goto(f"{site}/settings.html?fixture=1#appearance")
    radio = page.get_by_label("Mission Ops", exact=True)
    page.wait_for_function("!document.querySelector('input[aria-label=\"Mission Ops\"]').disabled")
    assert "Unlocked." in page.inner_text("main")
    radio.check()
    assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "mission"
    assert page.evaluate("localStorage.getItem('rc-theme')") == "mission"
    page.goto(f"{site}/index.html?fixture=1")                        # the choice is applied before the next page paints
    assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "mission"
    ctx.close()


def test_a_saved_look_is_never_changed_even_when_the_server_says_it_is_locked(browser, site):
    """Locked here (a demo server at the same address, a cook that cannot be read) must not change what the user chose."""
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    ctx.add_init_script("localStorage.setItem('rc-theme', 'mission')")
    page = ctx.new_page()
    _unlock_mission(page, False)
    page.goto(f"{site}/settings.html?fixture=1#appearance")
    page.wait_for_function("document.querySelector('input[aria-label=\"Mission Ops\"]').disabled && /Locked/.test(document.querySelector('main').innerText)")
    assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "mission"
    assert page.evaluate("localStorage.getItem('rc-theme')") == "mission"
    assert page.get_by_label("Mission Ops", exact=True).is_checked()          # a look is still selected
    ctx.close()


def _preheating(ago: int, **rest_oven) -> str:
    """JS: as _resting, but the preheat is marked too (phase sear_preheat)."""
    return (_resting(ago, marked=True, **rest_oven) + " st.phase = 'sear_preheat'; st.events = st.events.filter(e => e.phase !== 'sear_preheat'); "
            "st.events.push({t: new Date(new Date(st.now).getTime() - 5 * 60000).toISOString(), phase: 'sear_preheat', oven_setpoint_f: 450, note: ''});")


def _resting(ago: int, **rest_oven) -> str:
    """JS: a cook pulled `ago` minutes ago (30 min rest), with what the engine says about the oven."""
    ro = {"step": "heat", "rest_over": ago >= 30, "marked": False, "target_f": 500, "oven_f": None, **rest_oven}
    return ("st.phase = 'rest'; st.events = st.events.filter(e => e.phase !== 'rest'); "
            f"st.events.push({{t: new Date(new Date(st.now).getTime() - {ago} * 60000).toISOString(), phase: 'rest', oven_setpoint_f: null, note: ''}}); "
            f"st.rest_oven = {json.dumps(ro) if rest_oven else 'undefined'};")


@pytest.mark.parametrize("page_name,w,h,sel", [("phone.html", 390, 844, "#rec"), ("index.html", 1512, 860, "#pullat")])
def test_the_rest_text_goes_by_the_engines_oven_answer(browser, site, page_name, w, h, sel):   # #229, #233
    page = _open_state(browser, site, page_name, w, h, _state(profile={"safe_temp_f": 145.0, "safe_spot": "the thickest part"}), sel)
    phone = page_name == "phone.html"

    def text(ago, **ro):
        _change(page, _resting(ago, **ro))
        return page.inner_text("#countL") + " | " + page.inner_text(sel)

    t = text(10, step="in", oven_f=495)
    assert "sear at " in t.lower() and "heat oven" not in t.lower() and "is over" not in t
    t = text(35, step="in", oven_f=495)
    assert "sear now" in t.lower() and "rest is over" in t.lower() and "heat oven" not in t.lower()
    t = text(35, step="heat", oven_f=250, target_f=450)       # the temperature logged with the preheat, not the plan's
    assert "preheat now" in t.lower() and "rest is over" in t.lower() and (not phone or "Heat oven to 450°F for the sear and mark the preheat." in t)
    t = text(35, step="check")
    assert "check oven" in t.lower() and "rest is over" in t.lower() and (not phone or "When oven is at 500°F, take meat probe out" in t)
    t = text(35, step="heating", marked=True, oven_f=470)     # it may never get there: as the "oven-late" alarm
    assert "keep oven heating to 500°f" in t.lower() and (not phone or "If it has stopped climbing, take meat probe out" in t) and "rest is over" in t.lower() and "ends in" not in t.lower()
    t = text(10, step="heating", marked=True)
    assert "keep oven heating to 500°f" in t.lower() and "is over" not in t
    t = text(10)                                              # a server that does not send the field: the plan's advice
    assert "preheat now" in t.lower() and (not phone or "Heat oven to 550°F" in t) and "undefined" not in t and "NaN" not in t
    if phone:
        assert "Before carving, check the thickest part with a thermometer you trust. It must read 145°F or higher." in t
    _change(page, "st.plan.sear_min = 0; st.rest_oven = null;")
    t = page.inner_text(sel)
    assert "oven to" not in t and ("then carve" in t if phone else "check for 145°F before carving" in t)
    page.close()


@pytest.mark.parametrize("page_name,w,h,sel", [("phone.html", 390, 844, "#rec"), ("index.html", 1512, 860, "#pullat")])
def test_a_rest_that_waits_for_a_later_dinner_counts_down_to_its_own_end(browser, site, page_name, w, h, sel):   # #398
    page = _open_state(browser, site, page_name, w, h, _state(profile={"safe_temp_f": None}), sel)
    phone = page_name == "phone.html"

    def text(ago, **ro):   # the rest ends 65 min after the pull (30 planned), the oven goes on at 50
        minutes = lambda m: f"new Date(new Date(st.now).getTime() + {m - ago} * 60000).toISOString()"
        _change(page, _resting(ago, **{"rest_over": False, **ro}) + f"st.rest_oven.rest_end = {minutes(65)}; st.rest_oven.heat_at = {minutes(50)}; "
                      f"st.schedule = [{{phase: 'rest', start: {minutes(0)}, estimated: false}}, {{phase: 'sear_preheat', start: {minutes(50)}, estimated: true}}, "
                      f"{{phase: 'sear', start: {minutes(65)}, estimated: true}}, {{phase: 'done', start: {minutes(75)}, estimated: true}}];")
        clock = page.evaluate("""m => Promise.all([import('/js/state.js'), import('/js/util.js')]).then(([s, u]) => u.ampm(new Date(s.store.view.state.now).getTime() + m * 60000))""",
                              (50 if ro["step"] == "wait" else 65) - ago)
        return page.inner_text("#countL") + " | " + page.inner_text(sel), clock, page.inner_text("#count")

    t, clock, count = text(40, step="wait")                   # past the planned rest, before the oven goes on
    assert f"heat oven at {clock}".lower() in t.lower() and "rest ends in" in t.lower() and "is over" not in t.lower()
    assert "preheat now" not in t.lower() and "NaN" not in t and (not phone or f"Heat oven to 500°F at {clock}. Leave meat probe in." in t)
    assert "25" in count or "24:" in count
    assert not phone or "65 min, " in page.inner_text("#steps")   # the step list agrees with the countdown
    t, _, _ = text(52, step="heat")
    assert "preheat now" in t.lower() and "rest ends in" in t.lower()
    t, clock, _ = text(40, step="in", oven_f=495)             # hot early: ready, and still not time
    assert f"sear at {clock}".lower() in t.lower() and "sear now" not in t.lower() and (not phone or "Oven is hot. Leave meat probe in." in t)
    for bare, foil in ((True, "Tent roast with foil"), (False, "Keep roast tented with foil")):   # past the planned rest
        _change(page, f"st.plan.rest_uncovered = {str(bare).lower()};")
        for step in ("wait", "heat", "in"):
            t, _, _ = text(40, step=step, tent=True)
            assert foil.lower() in t.lower() and "resting" not in t.lower() and "uncovered" not in t.lower()
            assert not phone or f"{foil} until the sear. It cools while it waits for dinner." in t
        assert not phone or ("tented after 30 min" if bare else "65 min, tented with foil") in page.inner_text("#steps")
        t, _, _ = text(20, step="wait", tent=False)
        assert "foil until" not in t
    _change(page, "st.plan.rest_uncovered = true;")
    for step in ("wait", "heat", "in"):   # a wait that leaves the roast cool says so, before the foil and with it, and gives one reason
        for ago, foil in ((20, False), (40, True)):
            t, _, _ = text(ago, step=step, tent=foil, cool=True)
            dinner = page.evaluate("() => Promise.all([import('/js/state.js'), import('/js/util.js')]).then(([s, u]) => u.ampm(new Date(s.store.view.state.plan.dinner_time)))")
            assert (f"To serve roast warmer, move dinner earlier. It will be cool by {dinner}." if phone else f"roast cool by {dinner}").lower() in t.lower()
            assert "It cools while" not in t and ("foil" in t) is foil
    t, _, _ = text(40, step="wait", tent=True, cool=False)
    assert "cool by" not in t
    page.close()


def test_the_phone_tells_a_chicken_cook_to_check_both_spots_and_what_to_do_if_it_stalls(browser, site):
    page = _open_state(browser, site, "phone.html", 390, 844, _chicken(), "#rec")
    _change(page, _resting(5))
    line = ("Leave meat probe in. Before carving, check the thickest breast and thigh with a thermometer you trust. "
            "Both must read 165°F or higher. If the temperature stops rising before that, put the roast back in the oven.")
    assert line in page.inner_text("#rec")
    _change(page, "st.profile.safe_spot = 'the thickest part'; st.profile.safe_two_spots = false;")
    assert "check the thickest part with a thermometer you trust. It must read 165°F" in page.inner_text("#rec")
    page.close()


def test_the_phone_hides_a_step_only_when_this_cooks_own_alarm_gives_it(browser, site):
    page = _open_state(browser, site, "phone.html", 390, 844, _state(profile={"safe_temp_f": None}), "#rec")
    step = "Take meat probe out, put roast in oven, and mark the sear."
    _change(page, _resting(35, step="in", oven_f=495))
    assert step in page.inner_text("#rec")
    for other, shown in ((True, True), (False, False)):   # another cook's alarm says nothing about this roast
        page.evaluate("""([text, other]) => import('/js/state.js').then(s => { s.store.view.notices.length = 0;
          s.store.view.notices.push({ id: 'x', level: 'alarm', text, other, cook_id: 'c', cook_name: 'B', rx: Date.now(), t: new Date().toISOString() }); })""", [step, other])
        _change(page, "st.status_note = '';")
        assert step in page.inner_text("#alarm") and (step in page.inner_text("#rec")) is shown
    page.close()


def test_the_phone_preheat_advice_says_the_safe_temperature_like_the_rest(browser, site):   # #324
    page = _open_state(browser, site, "phone.html", 390, 844, _state(profile={"safe_temp_f": 145.0, "safe_spot": "the thickest part"}), "#rec")
    for ro in ("step: 'heating', marked: true, rest_over: false, target_f: 450, oven_f: 300", None):   # None: an older server
        _change(page, _preheating(10) + f" st.rest_oven = {'{' + ro + '}' if ro else 'undefined'};")
        assert "Before carving, check the thickest part with a thermometer you trust. It must read 145°F or higher." in page.inner_text("#rec")
    _change(page, "st.profile = {safe_temp_f: null};")        # beef: no safe temperature, nothing added
    assert "before carving" not in page.inner_text("#rec").lower()
    page.close()


@pytest.mark.parametrize("page_name,w,h,sel", [("phone.html", 390, 844, "#rec"), ("index.html", 1512, 860, "#pullat")])
def test_the_preheat_text_goes_by_the_engines_oven_answer(browser, site, page_name, w, h, sel):   # #298
    page = _open_state(browser, site, page_name, w, h, _state(), sel)

    def text(ago, **ro):
        _change(page, _preheating(ago, **ro))
        return page.inner_text(sel)

    t = text(10, step="in", oven_f=445, target_f=450)
    assert "sear at " in t.lower() and "heating" not in t.lower()
    t = text(35, step="in", oven_f=445, target_f=450)
    assert "sear now" in t.lower() and "heating" not in t.lower()
    t = text(10, step="heating", oven_f=300, target_f=450)    # the temperature logged with the preheat, not the plan's
    assert "heating to 450°f" in t.lower() and "500" not in t
    t = text(35, step="check", target_f=450)
    assert "check oven" in t.lower() and (page_name == "index.html" or "450°F" in t)
    _change(page, "st.rest_oven = undefined;")                # an older server does not send the field
    assert "NaN" not in page.inner_text(sel) and "undefined" not in page.inner_text(sel)
    page.close()


# ---------------------------------------------------------------- the Cookers page (#135)
def _cookers(browser, site, change=None, w=1280, h=900, hash_=""):
    """Open cookers.html with cookers.json changed by `change(list of cookers)`, which may return a new list."""
    fx = json.loads((ROOT / "web" / "fixtures" / "cookers.json").read_text(encoding="utf-8"))
    if change:
        fx["cookers"] = change(fx["cookers"]) or fx["cookers"]
    page = browser.new_page(viewport={"width": w, "height": h})
    problems: list[str] = []
    page.on("pageerror", lambda e: problems.append(f"script error: {e}"))
    page.on("console", lambda m: problems.append(f"console error: {m.text}") if m.type == "error" else None)
    page.route("**/fixtures/cookers.json", lambda r: r.fulfill(json=fx))
    page.goto(f"{site}/cookers.html?fixture=1{hash_}")
    page.wait_for_selector("#wait", state="hidden")
    return page, problems


def _bad_numbers(page):
    return page.evaluate("/NaN|undefined|Infinity|null/.test(document.querySelector('main').innerHTML)")


@pytest.mark.parametrize("w,h", [(1280, 900), (390, 844), (320, 700)])
def test_a_cooker_shows_its_charts_and_says_what_they_show(browser, site, w, h):
    page, problems = _cookers(browser, site, w=w, h=h)
    assert page.inner_text("#name").lower() == "kitchen oven"          # the one with the most runs opens first
    assert page.inner_text("#state") == "Ready: 4 runs, 3 with a roast"
    assert page.inner_text("#lede").startswith("Runs hot after a change. Allow")
    for chart in ("sig", "peak", "hold", "door", "cool", "fc"):
        assert page.locator(f"#{chart} path, #{chart} circle").count() > 1, chart
        assert page.get_attribute(f"#{chart}", "aria-label")
    face, token = page.evaluate("[getComputedStyle(document.querySelector('#sig text')).fontFamily, getComputedStyle(document.documentElement).getPropertyValue('--rc-font-numeric')]")
    assert face == token.strip()                                        # chart values are in the numeral face
    assert not _bad_numbers(page)
    assert page.evaluate("document.documentElement.scrollWidth") <= w + 1
    page.close()
    assert not problems, "\n".join(problems)


_LABELS_THAT_TOUCH = """() => ['sig', 'peak', 'hold', 'door', 'cool', 'fc'].flatMap(id => {
  const t = [...document.querySelectorAll(`#${id} text:not([transform])`)].map(e => [e.textContent, e.getBoundingClientRect()]);
  return t.flatMap(([a, p], i) => t.slice(i + 1).filter(([b, q]) => Math.min(p.right, q.right) - Math.max(p.left, q.left) > .5
    && Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top) > 5).map(([b]) => `${id}: ${a} / ${b}`));
})"""


@pytest.mark.parametrize("w", [1280, 390, 320])
def test_chart_labels_do_not_overlap(browser, site, w):
    page, problems = _cookers(browser, site, w=w)
    page.evaluate("document.fonts.ready.then(() => 1)")
    bad = set(page.evaluate(_LABELS_THAT_TOUCH))
    for i in range(page.locator("#tests button").count()):               # each forecast puts its set-point labels elsewhere
        page.locator("#tests button").nth(i).click()
        for k in range(int(page.get_attribute("#when", "max")) + 1):
            page.eval_on_selector("#when", "(e, k) => { e.value = k; e.dispatchEvent(new Event('input')); }", k)
            bad |= set(page.evaluate(_LABELS_THAT_TOUCH))
    page.close()
    assert not problems, "\n".join(problems)
    assert not bad, "\n".join(sorted(bad))


def test_comparing_adds_the_second_cooker_and_switching_swaps_them(browser, site):
    page, problems = _cookers(browser, site)
    before = page.locator("#hold g").count()
    page.select_option("#cmp", "upper-oven")
    assert page.locator("#hold g").count() > before
    assert "Upper oven" in page.inner_text("#facts") and "Upper oven" in page.inner_text("#sigK")
    page.click("#t-upper-oven")
    assert page.inner_text("#state").startswith("Still learning: 1 run, no roast yet")
    assert page.input_value("#cmp") == "kitchen-oven" and page.url.endswith("#upper-oven")
    page.keyboard.press("Home")                                          # arrow keys, Home and End move between the tabs
    assert page.inner_text("#name").lower() == "garage smoker"
    assert page.evaluate("document.activeElement.id") == "t-smoker"
    assert page.locator("#coolP").is_hidden() and page.locator("#fcP").is_hidden()   # nothing measured: no empty charts
    assert not _bad_numbers(page)
    page.close()
    assert not problems, "\n".join(problems)


def test_a_new_width_redraws_the_charts_and_keeps_the_focus(browser, site):
    page, problems = _cookers(browser, site)
    box = "document.getElementById('{}').getAttribute('viewBox')"
    for button in ("#t-upper-oven", "#tests button", "#runs button"):
        page.click(button)
        was = page.evaluate(box.format("sig")), page.evaluate(box.format("fc"))
        page.set_viewport_size({"width": 1000 if page.viewport_size["width"] == 1280 else 1280, "height": 900})
        page.wait_for_function(f"{box.format('sig')} !== '{was[0]}' && {box.format('fc')} !== '{was[1]}'")
        assert page.evaluate(f"document.activeElement.matches('{button}')"), button
    page.close()
    assert not problems, "\n".join(problems)


def test_picking_a_run_highlights_it_and_opens_its_forecast(browser, site):
    page, problems = _cookers(browser, site)
    page.click("#runs button:has-text('Pork loin')")
    assert page.inner_text("#selT") == "Highlighting Pork loin, Oct 17"
    assert page.inner_text("#whenT").startswith("Pork loin, Oct 17")
    assert page.locator("#tab tr.on").count() == 3
    said = page.inner_text("#whenT")
    page.eval_on_selector("#when", "e => { e.value = 0; e.dispatchEvent(new Event('input')); }")
    assert page.inner_text("#whenT") != said
    page.click("#selX")
    assert page.locator("#sel").is_hidden()
    page.close()
    assert not problems, "\n".join(problems)


def test_pointing_at_a_chart_shows_the_value(browser, site):
    page, problems = _cookers(browser, site)
    page.locator("#peak").scroll_into_view_if_needed()
    page.locator("#peak circle").first.hover(force=True)
    assert "Kitchen oven, " in page.inner_text("#tip") and "°F over" in page.inner_text("#tip")
    page.close()
    assert not problems, "\n".join(problems)


def test_four_cookers_are_a_dropdown_and_one_without_runs_says_so(browser, site):
    new = {"id": "new-oven", "name": "New <b>oven</b>", "kind": "oven", "status": {"ready": False, "runs": 0, "with_roast": 0}, "runs": [], "forecast": []}
    page, problems = _cookers(browser, site, lambda cs: [*cs, new])
    assert page.locator("#pick [role=tab]").count() == 0 and page.locator("#ck option").count() == 4
    assert page.locator("#cmp option").count() == 3                      # None and the two others with runs
    page.select_option("#ck", "new-oven")
    assert page.inner_text("#name").lower() == "new <b>oven</b>"         # a typed name is text, not markup
    assert page.locator("#noRuns").is_visible() and page.locator("#body").is_hidden() and page.locator("#state").is_hidden()
    page.select_option("#ck", "smoker")
    assert page.locator("#sig path").count() > 1
    page.close()
    assert not problems, "\n".join(problems)


def test_a_broken_link_opens_the_usual_cooker(browser, site):
    page, problems = _cookers(browser, site, hash_="#%E0%A4%A")
    assert page.inner_text("#name").lower() == "kitchen oven"
    page.close()
    assert not problems, "\n".join(problems)


def test_one_cooker_has_nothing_to_choose_and_none_says_how_to_add_one(browser, site):
    page, problems = _cookers(browser, site, lambda cs: cs[:1])
    assert page.locator("#pick").is_hidden() and page.locator("#cmpL").is_hidden()
    page.close()
    page, more = _cookers(browser, site, lambda cs: cs.clear())
    page.wait_for_selector("#addBtn")
    assert "No cookers yet" in page.inner_text("#none") and page.locator("#pick").is_hidden() and page.locator("#cmpL").is_hidden()
    page.close()
    assert not problems + more, "\n".join(problems + more)


def test_cookers_are_added_edited_and_deleted_on_their_page(browser, live_one_oven):
    base, hub, post = live_one_oven
    page, problems = _live_page(browser, 390, 844)
    page.goto(f"{base}/cookers.html?key={LIVE_KEY}")
    page.click("#addBtn")
    assert page.evaluate("document.activeElement.id") == "fName" and page.is_hidden("#fDelete")
    page.keyboard.press("Escape")
    assert page.is_hidden("#form") and page.evaluate("document.activeElement.id") == "addBtn"
    page.click("#addBtn")
    page.fill("#fName", "Weber")
    page.select_option("#fKind", "grill")
    page.press("#fName", "Enter")
    page.wait_for_selector("#noRuns")
    assert page.inner_text("#name").lower() == "weber" and page.url.endswith("#weber-grill")
    assert page.evaluate("document.activeElement.id") == "editBtn"

    page.click("#addBtn")                                                # there is always a way to add another
    page.fill("#fName", "<b>Top</b>")
    page.click("#fSave")
    page.wait_for_selector("#pick [role=tab]")
    assert page.inner_text("#name").lower() == "<b>top</b>"

    page.click("#editBtn")
    page.fill("#fName", "Top")
    page.click("#fSave")
    page.wait_for_function("document.querySelector('#name').textContent === 'Top'")
    page.click("#editBtn")
    page.click("#t-weber-grill")                                         # the form was for the cooker left behind
    assert page.is_hidden("#form")
    page.click("#editBtn")
    assert page.input_value("#fName") == "Weber" and page.input_value("#fKind") == "grill"
    page.click("#fDelete")                                               # asks first, and Keep it changes nothing
    assert page.inner_text("#fAskT").startswith("Delete Weber?") and page.evaluate("document.activeElement.id") == "fKeep"
    page.click("#fKeep")
    assert page.is_hidden("#fAsk") and len(hub.cookers.list()) == 2
    page.click("#fDelete")
    page.click("#fSure")
    page.wait_for_function("document.querySelector('#name').textContent === 'Top'")
    page.click("#editBtn")
    page.click("#fDelete")
    page.click("#fSure")
    page.wait_for_selector("#none")
    assert hub.cookers.list() == [] and page.is_visible("#addBtn") and page.is_hidden("#page")
    assert page.evaluate("document.documentElement.scrollWidth") <= 391
    assert not problems, problems
    page.close()


def test_a_cooker_name_that_is_taken_is_refused_on_the_page(browser, live_one_oven):
    base, hub, post = live_one_oven
    hub.cookers.add("Top")
    page, _ = _live_page(browser)                                        # the 409 is a console error on purpose
    page.goto(f"{base}/cookers.html?key={LIVE_KEY}")
    page.click("#addBtn")
    page.fill("#fName", "top")
    page.click("#fSave")
    page.wait_for_function("document.querySelector('#formMsg').textContent.includes('already a cooker called top')")
    assert page.input_value("#fName") == "top" and page.is_enabled("#fSave")
    assert page.evaluate("document.activeElement.id") == "fSave"         # the keyboard stays in the form
    page.route("**/api/cookers", lambda r: r.abort())
    page.click("#fSave")
    page.wait_for_function("document.querySelector('#formMsg').textContent.includes('server cannot be reached')")
    page.close()
    page, _ = _live_page(browser)                                        # no key: nothing to press
    page.goto(f"{base}/cookers.html")
    page.wait_for_selector("#noRuns")
    page.wait_for_load_state("networkidle")
    assert page.is_hidden("#addBtn") and page.is_hidden("#editBtn")
    page.close()


def test_the_cooker_buttons_come_back_after_a_failed_first_request(browser, live_one_oven):
    base, hub, post = live_one_oven
    hub.cookers.add("Top")
    page, _ = _live_page(browser)
    page.route("**/api/overview", lambda r: r.abort(), times=1)
    page.goto(f"{base}/cookers.html?key={LIVE_KEY}")
    page.wait_for_selector("#noRuns")
    assert page.is_hidden("#addBtn")
    page.wait_for_selector("#addBtn", timeout=15000)
    page.close()


def test_setup_says_the_forecast_treats_a_grill_as_an_oven(browser, live_one_oven):
    base, hub, post = live_one_oven
    hub.cookers.add("Top"), hub.cookers.add("Weber", "grill")
    page, problems = _live_page(browser)
    page.goto(f"{base}/setup.html?key={LIVE_KEY}")
    page.wait_for_selector("#cooker")
    page.select_option("#cooker", "weber-grill")
    assert "treats it as an oven" in page.inner_text("#cookerHint")
    page.select_option("#cooker", "top-oven")
    assert page.inner_text("#cookerHint") == "Saved with the cook"
    assert not problems, problems
    page.close()


def test_deleting_a_cooker_with_runs_keeps_them_and_moves_them(browser, live_one_oven):
    base, hub, post = live_one_oven
    fx = json.loads((ROOT / "web" / "fixtures" / "cookers.json").read_text(encoding="utf-8"))["cookers"]
    for name, c in (("Top", fx[0]), ("Bottom", fx[1])):
        cid = hub.cookers.add(name).id
        (hub.cookers.root / cid / "profile.json").write_text(json.dumps({"runs": c["runs"], "forecast": []}), encoding="utf-8")
    top, bottom = len(fx[0]["runs"]), len(fx[1]["runs"])
    page, problems = _live_page(browser, 390, 844)
    page.goto(f"{base}/cookers.html?key={LIVE_KEY}#top-oven")
    page.click("#editBtn")
    page.click("#fDelete")
    assert page.inner_text("#fAskT") == f"Delete Top? Its {top} runs are kept."
    assert page.locator("#fTo option").all_inner_texts() == ["No cooker for now", "Bottom"]
    page.click("#fSure")                                                 # left for later
    page.wait_for_selector("#lostP")
    assert f"Top (deleted): {top} runs" in page.inner_text("#lostL")
    assert page.inner_text("#state").startswith("Still learning: " + str(bottom))
    page.click("#lostL button")
    page.wait_for_selector("#lostP", state="hidden")
    assert page.inner_text("#state").startswith(f"Still learning: {top + bottom} runs")

    page.click("#editBtn")                                               # and out again
    assert "Includes the runs of Top (deleted)" in page.inner_text("#fMoved")
    page.click("#fMoved button")
    page.wait_for_selector("#lostP")
    page.click("#editBtn")
    page.click("#fDelete")
    assert page.is_hidden("#fToL")                                       # no other cooker to move them to
    page.click("#fSure")
    page.wait_for_selector("#none")
    assert page.locator("#lostL .ck-moves").count() == 2 and "Add a cooker first" in page.inner_text("#lostMsg")
    assert page.evaluate("document.documentElement.scrollWidth") <= 391

    page.goto(f"{base}/setup.html?key={LIVE_KEY}")                       # a deleted cooker is not offered
    page.wait_for_selector("#cooker")
    assert page.locator("#cooker option").all_inner_texts() == ["Not recorded", "Add a cooker\u2026"]
    assert not problems, problems
    page.close()


def _finished_cook(hub, cid, sear=False, every=1, plan=None):
    """A finished cook of two hours at 225 F, a reading a minute from a radio probe in the air, or one every `every` minutes."""
    folder, t0 = hub.store.path(cid), datetime.strptime(cid[:13], "%Y%m%d-%H%M").replace(tzinfo=timezone(timedelta(hours=-8)))
    folder.mkdir(parents=True)
    at = lambda m: (t0 + timedelta(minutes=m)).isoformat()   # noqa: E731
    events = [(1, "low_roast", 225), (110, "rest", None), *([(120, "sear", 500)] if sear else []), (130, "done", None)]
    (folder / "plan.json").write_text(json.dumps(plan or {"cold_start": True}), encoding="utf-8")
    (folder / "roast.json").write_text('{"cut": "pork_loin"}', encoding="utf-8")
    (folder / "events.jsonl").write_text("".join(json.dumps({"t": at(m), "phase": p, "oven_setpoint_f": f}) + "\n" for m, p, f in events), encoding="utf-8")
    (folder / "readings.jsonl").write_text("".join(json.dumps(
        {"t": at(m), "probe_id": "air", "role": "ambient", "source": "rtl_433", "temp_f": min(70 + 12 * m, 225 + m % 9)}) + "\n" for m in range(0, 130, every)), encoding="utf-8")


@pytest.mark.parametrize("w, h", [(1280, 900), (390, 844)])
def test_a_new_cooker_gets_runs_from_past_cooks(browser, live_one_oven, w, h):
    base, hub, post = live_one_oven
    hub.cookers.add("Bottom")
    both = {"cold_start": True, "cookers": {"low_roast": "bottom-oven", "sear": "bottom-oven"}}
    _finished_cook(hub, "20261001-1200-first")
    _finished_cook(hub, "20261002-1200-typed", every=15)
    _finished_cook(hub, "20261003-1200", sear=True, plan=both)
    plan = lambda cid: json.loads((hub.store.path(cid) / "plan.json").read_text(encoding="utf-8")).get("cookers")   # noqa: E731
    page, problems = _live_page(browser, w, h)
    page.goto(f"{base}/cookers.html?key={LIVE_KEY}")
    page.click("#addBtn")
    page.fill("#fName", "<i>Top</i>")
    page.click("#fSave")
    page.wait_for_selector("#cooksF")                                    # offered right after adding one
    assert page.inner_text("#cooksH").lower() == "which cooks were in <i>top</i>?" and page.evaluate("document.activeElement.id") == "cooksH"
    rows = page.locator(".ck-cook")
    assert [t.split("\n")[0] for t in rows.all_inner_texts()] == [
        "Boneless pork loin roast, Oct 3, 2026, 12:01 PM", "Typed, Oct 2, 2026, 12:01 PM", "First, Oct 1, 2026, 12:01 PM"]
    assert "Recorded: roast and sear in Bottom." in rows.nth(0).inner_text() and "Adds no run" not in rows.nth(0).inner_text()
    assert "Adds no run: no usable oven air readings." in rows.nth(1).inner_text()
    assert page.locator("#cooksL input:checked").count() == 0 and page.locator("#cooksL input").count() == 4      # one sear
    assert page.evaluate("document.documentElement.scrollWidth") <= w + 1
    for i in range(3):
        rows.nth(i).get_by_text("Roast", exact=True).click()
    page.click("#cooksSave")
    page.wait_for_function("document.querySelector('#cooksSaid').textContent !== ''")
    assert page.inner_text("#cooksSaid") == "Saved 3 cooks. 1 without a run: no usable oven air readings."
    assert page.is_hidden("#cooksF") and page.inner_text("#state").startswith("Still learning: 2 runs")
    assert plan("20261003-1200") == {"low_roast": "i-top-i-oven", "sear": "bottom-oven"}                         # the sear was not named

    page.click("#cooksBtn")                                              # later, to correct it
    page.wait_for_selector("#cooksF")
    assert page.locator("#cooksL input:checked").count() == 3 and "Recorded: sear in Bottom." in rows.nth(0).inner_text()
    rows.nth(0).get_by_text("Sear", exact=True).click()
    rows.nth(2).get_by_text("Roast", exact=True).click()
    page.click("#cooksSave")
    page.wait_for_function("document.querySelector('#cooksSaid').textContent === 'Saved 2 cooks.'")
    assert plan("20261003-1200") == {"low_roast": "i-top-i-oven", "sear": "i-top-i-oven"} and plan("20261001-1200-first") is None
    page.click("#cooksBtn")
    page.wait_for_selector("#cooksF")
    page.keyboard.press("Escape")
    assert page.is_hidden("#cooksF") and page.evaluate("document.activeElement.id") == "cooksBtn"
    assert not problems, problems
    page.close()


def test_an_open_cook_cannot_be_chosen_and_a_refusal_keeps_the_ticks(browser, live_one_oven):
    base, hub, post = live_one_oven
    hub.cookers.add("Top")
    page, _ = _live_page(browser)                                        # the 409 is a console error on purpose
    page.goto(f"{base}/cookers.html?key={LIVE_KEY}")
    page.click("#cooksBtn")
    page.wait_for_selector("#cooksF")
    assert "No past cooks yet" in page.inner_text("#cooksS") and page.is_hidden("#cooksSave")
    page.click("#cooksX")
    _finished_cook(hub, "20261001-1200-first")
    _finished_cook(hub, "20261002-1200-second")
    (hub.store.path("20261002-1200-second") / "roast.json").write_text('{"weight_lb": 5, "length_in": 9, "girth_in": 14}', encoding="utf-8")
    hub.resume("20261002-1200-second")
    page.click("#cooksBtn")
    page.wait_for_selector(".ck-cook")
    assert "Still open. Close the cook first." in page.locator(".ck-cook").nth(0).inner_text()
    assert page.locator(".ck-cook").nth(0).locator("input").is_disabled()
    page.locator(".ck-cook input").nth(1).check()
    (hub.store.path("20261001-1200-first") / "plan.json").write_text("{", encoding="utf-8")
    page.click("#cooksSave")
    page.wait_for_function("document.querySelector('#cooksMsg').textContent.startsWith('Not saved: cook 20261001-1200-first could not be read')")
    assert page.locator(".ck-cook input").nth(1).is_checked() and page.is_enabled("#cooksSave")
    page.close()
    page, _ = _live_page(browser)                                        # no key: nothing to press
    page.goto(f"{base}/cookers.html")
    page.wait_for_selector("#noRuns")
    page.wait_for_load_state("networkidle")
    assert page.is_hidden("#cooksBtn")
    page.close()


def test_the_phone_reaches_cookers_from_home(browser, site):
    page, problems = _open(browser, site, "cooks.html", 360, 800)
    assert not page.locator("nav.rail a[data-section=cookers]").is_visible()
    page.click("#cookersLink")
    page.wait_for_url("**/cookers.html*")
    page.close()
    assert not problems, "\n".join(problems)


# ---------------------------------------------------------------- one numeral face on every page
NUMERAL_PAGES = [("index.html", 1280, 800), ("phone.html", 390, 844), ("cooks.html", 1280, 900), ("debrief.html", 1280, 900),
                 ("record.html", 1280, 900), ("probes.html", 1280, 900), ("cookers.html", 1280, 900), ("setup.html", 1280, 900), ("settings.html", 1280, 900),
                 ("sounds.html", 1280, 900), ("notifications.html", 1280, 900), ("faq.html", 1280, 900), ("styleguide.html", 1280, 900)]

# Every element that holds a digit, with its own face. Only the page titles and cook names are skipped (B612 Mono by design); the brand and other headings must be Share Tech Mono.
# What this cannot see: alarms and banners that are hidden until a cook raises them, and the 3D view's temperature labels
# (canvas text in Consolas). It also skips the text inside <input>s, which the second loop in this script covers.
_NUMERALS_JS = """() => {
  const out = [];
  for (const el of document.querySelectorAll('body *')) {
    if (['SCRIPT', 'STYLE', 'TITLE', 'OPTION', 'NOSCRIPT'].includes(el.tagName)) continue;
    if (el.closest('h1.pageh,.card h3')) continue;   // the only B612 Mono text
    if (!el.getClientRects().length) continue;
    const own = [...el.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join('').trim();
    if (!/\\d/.test(own)) continue;
    const c = getComputedStyle(el);
    out.push({ tag: el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + (typeof el.className === 'string' && el.className ? '.' + el.className.trim().split(/\\s+/).join('.') : ''),
               text: own.slice(0, 40), family: c.fontFamily.split(',')[0].replace(/["']/g, '').trim(), weight: +c.fontWeight,
               synth: c.fontSynthesisWeight });
  }
  for (const el of document.querySelectorAll('input,textarea')) {
    if (!el.getClientRects().length || !/\\d/.test(el.value || '') || ['checkbox', 'radio', 'range', 'color', 'file'].includes(el.type)) continue;
    const c = getComputedStyle(el);
    out.push({ tag: 'input#' + (el.id || el.name || el.type), text: el.value.slice(0, 40), family: c.fontFamily.split(',')[0].replace(/["']/g, '').trim(),
               weight: +c.fontWeight, synth: c.fontSynthesisWeight });
  }
  return out;
}"""


@pytest.mark.parametrize("page_name,w,h", NUMERAL_PAGES)
def test_every_figure_uses_the_one_numeral_face(browser, site, page_name, w, h):
    """Every number on every page is in Share Tech Mono (B612 Mono is the heading face), and no figure is a synthesized
    bold of it, since that face has only a regular weight."""
    page, problems = _open(browser, site, page_name, w, h)
    found = page.evaluate(_NUMERALS_JS)
    loaded = page.evaluate("document.fonts.check('16px \"Share Tech Mono\"', '0123456789')")
    page.close()
    assert not problems, "\n".join(problems)
    assert loaded and (found or page_name == "sounds.html")   # the sound page shows no figure
    bad = [f"{f['tag']} {f['text']!r}: {f['family']}" for f in found if f["family"] != "Share Tech Mono"]
    assert not bad, "figures not in Share Tech Mono:\n" + "\n".join(bad)
    faux = [f"{f['tag']} {f['text']!r}: weight {f['weight']}" for f in found if f["weight"] >= 600 and f["synth"] != "none"]
    assert not faux, "figures drawn as a synthesized bold:\n" + "\n".join(faux)


@pytest.mark.parametrize("page_name,w,h,sel", [("index.html", 1280, 800, ".count"), ("index.html", 1280, 800, ".clk b"), ("phone.html", 390, 844, ".core .v"),
                                                ("phone.html", 390, 844, ".count"), ("cooks.html", 1280, 900, ".stat b"), ("debrief.html", 1280, 900, ".big .a")])
def test_the_large_figures_share_the_numeral_token_with_tabular_digits(browser, site, page_name, w, h, sel):
    page, problems = _open(browser, site, page_name, w, h)
    got = page.evaluate("""s => { const e = document.querySelector(s); const c = getComputedStyle(e);
        return [c.fontFamily, c.fontVariantNumeric, +c.fontWeight, getComputedStyle(document.documentElement).getPropertyValue('--rc-font-numeric')]; }""", sel)
    page.close()
    assert not problems, "\n".join(problems)
    assert got[0] == got[3].strip() and got[0].startswith('"Share Tech Mono"'), got
    assert "tabular-nums" in got[1] and got[2] == 400, got


def _no_cook(st):
    st["cook_id"] = None


@pytest.mark.parametrize("w,h", [(1920, 1080), (1280, 900), (1024, 700), (390, 844), (568, 320), (320, 400)])
def test_menu_stays_clickable_with_no_cook(browser, site, w, h):   # #351
    page = browser.new_page(viewport={"width": w, "height": h})

    def serve(route):
        st = json.loads((ROOT / "web/fixtures/state.json").read_text())
        _no_cook(st)
        route.fulfill(json=st)
    page.route("**/fixtures/state.json", serve)
    page.goto(f"{site}/index.html?fixture=1")
    page.wait_for_selector("nav.rail a[data-section]", timeout=10000)
    page.wait_for_selector("#nocook", state="visible")
    assert page.is_visible("#nocook"), "the no-cook screen did not show"
    links = page.evaluate("""() => [...document.querySelectorAll('nav.rail a[data-section]')].filter(a => a.offsetParent).map(a => {
      const r = a.getBoundingClientRect(), hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
      return { id: a.dataset.section, ok: !!hit && (hit === a || a.contains(hit)) };
    })""")
    assert links, "no menu entries found"
    assert [l["id"] for l in links if not l["ok"]] == [], "the no-cook screen covers these menu entries"
    box = page.evaluate("""() => { const r = document.querySelector('#nocook').getBoundingClientRect(), n = document.querySelector('nav.rail').getBoundingClientRect();
      return { overlap: r.left < n.right && r.right > n.left && r.top < n.bottom && r.bottom > n.top }; }""")
    assert not box["overlap"], "the no-cook screen sits behind the menu"
    assert page.is_visible("#setupLink")
    page.click("nav.rail a[data-section='start']", timeout=10000)   # includes the start of the next page, slow on a busy machine
    page.wait_for_url(re.compile(r"setup\.html"), timeout=10000)
    page.close()


@pytest.mark.parametrize("cook", [False, True])
def test_tab_skips_the_hidden_controls(browser, site, cook):   # #356
    page = browser.new_page(viewport={"width": 1280, "height": 900})

    def serve(route):
        st = json.loads((ROOT / "web/fixtures/state.json").read_text())
        if not cook:
            _no_cook(st)
        route.fulfill(json=st)
    page.route("**/fixtures/state.json", serve)
    page.goto(f"{site}/index.html?fixture=1")
    page.wait_for_selector("nav.rail a[data-section]", timeout=10000)
    page.wait_for_selector("#nocook:not([hidden])" if not cook else "#ctlBtn:not([hidden])", timeout=10000)
    stops = []
    for _ in range(80):
        page.keyboard.press("Tab")
        stops.append(page.evaluate("""() => { const e = document.activeElement;
          return e.closest('#drawer') ? 'drawer' : (e.closest('.app') ? 'page' : 'other'); }"""))
    page.close()
    assert "drawer" not in stops, "Tab reached the closed drawer"
    if not cook:
        assert "page" not in stops, "Tab reached the page behind the no-cook screen"


_STATE_JS = "import('/js/state.js')"


def _open_controls(browser, site):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.goto(f"{site}/index.html?fixture=1")
    page.wait_for_selector("#ctlBtn:not([hidden])", timeout=10000)
    page.click("#ctlBtn")
    page.wait_for_selector("#drawer.open")
    return page


def test_the_controls_close_when_the_cook_goes_away(browser, site):   # #416 review
    page = _open_controls(browser, site)
    page.evaluate(f"{_STATE_JS}.then(m => {{ m.store.view.state.cook_id = null; }})")
    page.wait_for_selector("#nocook:not([hidden])", timeout=15000)
    stops = []
    for _ in range(40):
        page.keyboard.press("Tab")
        stops.append(page.evaluate("() => document.activeElement.closest('#drawer') ? 'drawer' : 'other'"))
    open_now = page.evaluate("document.getElementById('drawer').classList.contains('open')")
    page.close()
    assert not open_now, "the drawer stayed open behind the no-cook screen"
    assert "drawer" not in stops, "Tab reached the controls behind the no-cook screen"


def test_closing_the_controls_returns_focus_to_control(browser, site):   # #416 review
    page = _open_controls(browser, site)
    page.focus("#drawerX")
    page.keyboard.press("Enter")
    page.wait_for_selector("#drawer:not(.open)")
    focused = page.evaluate("document.activeElement.id")
    page.close()
    assert focused == "ctlBtn"


@pytest.mark.parametrize("theme", ["night", "day", "contrast", "mission", "ember"])
@pytest.mark.parametrize("w", [430, 390, 360, 320])
def test_phone_core_temperature_keeps_its_unit_over_100f(browser, site, theme, w):
    # #337: the Core number was a fixed 52px, so "123.3°F" ran out of its card and the F was cut off
    ctx = browser.new_context(viewport={"width": w, "height": 844}, timezone_id="America/Los_Angeles")
    ctx.add_init_script(f"localStorage.setItem('rc-theme', '{theme}')")
    page = ctx.new_page()
    page.route("**/fixtures/state.json", lambda r: r.fulfill(json=_state()))
    page.goto(f"{site}/phone.html?fixture=1")
    page.wait_for_function("document.querySelector('#count').textContent !== '-:--:--'")
    for value in ("123.3", "107.6", "43.3"):
        page.evaluate("v => { document.getElementById('core').innerHTML = v + '<sup>°F</sup>'; }", value)
        fit = page.evaluate("""() => {
            const card = document.querySelector('.core').getBoundingClientRect(), v = document.getElementById('core');
            const r = document.createRange(); r.selectNodeContents(v);
            const t = r.getBoundingClientRect(), u = v.querySelector('sup').getBoundingClientRect();
            return {cardRight: card.right, textRight: t.right, unitRight: u.right, clipped: v.scrollWidth > v.clientWidth,
                    unitWidth: u.width, lines: v.getClientRects().length && Math.round(t.height / parseFloat(getComputedStyle(v).fontSize))};
        }""")
        assert fit["unitWidth"] > 0 and not fit["clipped"], (theme, w, value, fit)
        assert fit["unitRight"] <= fit["cardRight"] - 1 and fit["textRight"] <= fit["cardRight"] - 1, (theme, w, value, fit)
    # readable from across the kitchen: about 47px on a 390px phone, and nothing spills sideways
    size = page.evaluate("parseFloat(getComputedStyle(document.getElementById('core')).fontSize)")
    if w == 390:
        assert 44 <= size <= 50, (theme, w, size)
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"), (theme, w)
    page.close()
    ctx.close()


@pytest.mark.parametrize("theme", ["night", "day", "contrast", "mission", "ember"])
def test_header_status_chips_are_readable_in_every_theme(browser, site, theme):
    """#345: RADIO OFF and VIEW ONLY sat on a fixed dark background, so in Day their text was 1.9 to 1."""
    st = _state(radio={"enabled": False}, can_control=False)
    ctx = browser.new_context(viewport={"width": 1512, "height": 860})   # the plain chips are hidden below 1360 px
    ctx.add_init_script(f"localStorage.setItem('rc-theme', '{theme}')")
    page = ctx.new_page()
    page.route("**/fixtures/state.json", lambda r: r.fulfill(json=st))
    page.goto(f"{site}/index.html?fixture=1")
    page.wait_for_function("document.querySelector('#count').textContent !== '-:--:--'")
    text = page.inner_text("#ann")
    assert "RADIO OFF" in text and "VIEW ONLY" in text
    page.add_style_tag(content=".ann span{animation:none!important}")   # the alarm chip blinks
    # added and measured in one step: the page redraws the header at least every 10 s, which takes the added chips away
    chips = page.evaluate("""() => {
      document.getElementById('ann').insertAdjacentHTML('beforeend', '<span class="a">ALARM</span><span class="w">WARN</span>');
      return (""" + CONTRAST_JS + """)('#ann'); }""")
    ctx.close()
    names = [c[1] for c in chips]
    assert {"RADIO OFF", "VIEW ONLY", "ALARM", "WARN", "FIXTURE"} <= set(names), names
    weak = [c for c in chips if c[2] < 4.5]
    assert not weak, (theme, weak)


_ALARM_BOLD_JS = """() => {
  const mk = (html) => { const d = document.createElement('div'); d.innerHTML = html; document.body.append(d); return d.firstElementChild; };
  const read = (e) => { const c = getComputedStyle(e); return { weight: +c.fontWeight, synth: c.fontSynthesisWeight, shown: !!e.getClientRects().length }; };
  const out = {};
  out.planalarm = read(mk('<div class="planalarms"><div>PULL NOW</div></div>').firstElementChild);
  out.banner = read(mk('<div class="banner banner-warn"><div class="banner-title">Cook marked done, but not safe yet</div></div>').firstElementChild);
  const pw = document.getElementById('pullWarn');
  if (pw) { pw.textContent = 'Pull temperature is below the safe minimum.'; out.pullWarn = read(pw); }
  return out;
}"""


@pytest.mark.parametrize("page_name,w,h,keys", [("index.html", 600, 900, {"planalarm", "banner"}), ("setup.html", 1280, 900, {"pullWarn"})])
def test_alarm_and_safety_text_keeps_a_real_bold(browser, site, page_name, w, h, keys):
    """The Plan panel alarms on narrow screens, the custom pull warning and the 'not safe yet' banner title opt back in to
    bold (font-synthesis-weight: auto) even though the page default is none. The elements are injected with the real
    classes/ids so the CSS rules are what is tested (the fixtures do not show these states)."""
    page, problems = _open(browser, site, page_name, w, h)
    got = page.evaluate(_ALARM_BOLD_JS)
    page.close()
    assert not problems, "\n".join(problems)
    for k in keys:
        assert got[k]["shown"], (k, got[k])
        assert got[k]["weight"] >= 600 and got[k]["synth"] == "auto", (k, got[k])


@pytest.mark.parametrize("page_name,w,h,sel", [("phone.html", 390, 844, "#rec"), ("index.html", 1512, 860, "#pullat")])
def test_a_retaken_sear_does_not_show_the_false_start_on_the_pages(browser, site, page_name, w, h, sel):   # #299
    """Sear marked, then the preheat again: the sear is still to come. The server's schedule says when; the first sear
    event must not (that left "Roast back in for the sear in" at 0:00:00 and a false start on the timeline)."""
    page = _open_state(browser, site, page_name, w, h, _state(), sel)
    _change(page, """
        const now = new Date(st.now).getTime(), at = m => new Date(now + m * 60000).toISOString();
        st.phase = 'sear_preheat'; st.rest_oven = undefined;
        st.events = st.events.filter(e => !['rest', 'sear_preheat', 'sear'].includes(e.phase));
        st.events.push({t: at(-40), phase: 'rest', oven_setpoint_f: null, note: ''},
                       {t: at(-30), phase: 'sear_preheat', oven_setpoint_f: 550, note: ''},
                       {t: at(-12), phase: 'sear', oven_setpoint_f: null, note: ''},
                       {t: at(-6), phase: 'sear_preheat', oven_setpoint_f: 550, note: ''});
        st.schedule = st.schedule.filter(s => !['rest', 'sear_preheat', 'sear', 'done'].includes(s.phase));
        st.schedule.push({phase: 'rest', start: at(-40), estimated: false}, {phase: 'sear_preheat', start: at(-30), estimated: false},
                         {phase: 'sear', start: at(9), estimated: true}, {phase: 'done', start: at(19), estimated: true});
    """)
    shown = page.evaluate("import('/js/util.js').then(u => import('/js/state.js').then(s => { const p = u.phaseTimes(s.store.view.state); return [p.t.sear, p.actual.sear ?? null, new Date(s.store.view.state.now).getTime()]; }))")
    assert shown[1] is None and shown[0] - shown[2] == 9 * 60000, shown   # the schedule's sear, 9 min on, not the false start
    assert "0:00:00" not in page.inner_text("#count")
    page.close()


@pytest.mark.parametrize("page_name,w,h,sel", [("phone.html", 390, 844, "#rec"), ("index.html", 1512, 860, "#pullat")])
def test_the_pages_in_a_sear_that_runs_over_and_on_the_final_rest(browser, site, page_name, w, h, sel):   # #387, #361
    page = _open_state(browser, site, page_name, w, h, _state(), sel)
    marks = """
        const now = new Date(st.now).getTime(), at = m => new Date(now + m * 60000).toISOString(), sear = st.plan.sear_min;
        const put = (phase, m, estimated) => st.schedule.push({phase, start: at(m), estimated});
        st.phase = 'sear'; st.rest_oven = null; st.can_control = true; st.peak_temp_f = 130.2;
        st.events = st.events.filter(e => !['rest', 'sear_preheat', 'sear', 'done'].includes(e.phase));
        for (const [phase, m] of [['rest', -60], ['sear_preheat', -50], ['sear', -sear - 5]]) st.events.push({t: at(m), phase, oven_setpoint_f: null, note: ''});
        st.schedule = st.schedule.filter(s => !['rest', 'sear_preheat', 'sear', 'done'].includes(s.phase));
        put('rest', -60, false); put('sear_preheat', -50, false); put('sear', -sear - 5, false);
    """
    _change(page, marks + "put('done', 0, true);")
    assert page.inner_text("#countL").lower() == "sear time is up"
    if page_name == "phone.html":
        assert "Take roast out now" in page.inner_text(sel) and "Out at" not in page.inner_text(sel)
    _change(page, marks + "st.phase = 'rest'; st.events.push({t: at(-5), phase: 'rest', oven_setpoint_f: null, note: ''}); put('done', -5, true);")
    assert page.inner_text("#countL").lower() == "sear is done"
    shown = page.inner_text(sel)
    assert "expected peak" not in page.inner_text("body").lower()
    out = page.evaluate("import('/js/util.js').then(u => import('/js/state.js').then(s => u.probeOutExpected(s.store.view.state, {role: 'meat'})))")
    assert out is True   # taken out for the sear, so not "lost"
    assert "Carve when you are ready" in shown and "reheat" not in shown and "Oven on for the sear" not in shown, shown
    # an earlier rest: the server says the sear is still to come
    _change(page, marks + "st.phase = 'rest'; st.schedule.pop(); put('sear', 5, true); put('done', 5 + sear, true); "
                          "st.rest_oven = {step: 'in', rest_over: true, marked: true, target_f: 550, oven_f: 545};")
    assert "Sear now" in page.inner_text(sel)
    page.close()


def _past_cook(hub, label, events=(), **plan):
    """A pulled pork loin in the server's store, with `events` between the roast going in and the pull."""
    from roastcmd.models import Phase, PhaseEvent, Roast
    from roastcmd.profiles import plan_for
    t = datetime.now().astimezone() - timedelta(days=3)
    cid = hub.store.create(Roast(3.5, 9, 13, bone_in=False, cut="pork_loin"), plan_for("pork-loin", **plan), t, label)
    for m, phase, sp, note in [(0, Phase.LOW_ROAST, plan["low_oven_f"], ""), *events, (90, Phase.REST, None, ""), (110, Phase.DONE, None, "")]:
        hub.store.append_event(cid, PhaseEvent(t + timedelta(minutes=m), phase, sp, note))
    return cid


def test_setup_copies_a_past_cooks_settings(browser, live_one_oven):
    from roastcmd.models import Phase
    base, hub, _ = live_one_oven
    cid = _past_cook(hub, "good one", [(40, Phase.LOW_ROAST, 325, "setpoint")], pull_temp_f=139, low_oven_f=310, rest_min=22, buffer_min=7)
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.goto(f"{base}/setup.html?key={LIVE_KEY}")
    page.wait_for_selector("#profile:not([disabled])")
    page.wait_for_timeout(500)
    assert page.is_hidden("#copyFld")                    # prime rib: no past cook of this profile
    page.select_option("#profile", "pork-loin")
    before = page.input_value("#oven")
    page.fill("#length", "11")
    page.select_option("#copyFrom", cid)
    values = lambda: [page.input_value(f"#{k}") for k in ("pullIn", "oven", "rest", "buffer", "length", "dinner")]   # noqa: E731
    assert values() == ["139", "310", "22", "7", "11", ""]          # the typed length stays
    assert "from 310°F to 325°F" in page.inner_text("#copyHint")
    page.wait_for_selector("#startBtn:not([disabled])")
    assert "NOT SAFE" in page.inner_text("#pullWarn")               # a copied pull is checked like a typed one
    page.select_option("#copyFrom", "")
    assert page.input_value("#oven") == before and page.is_hidden("#pullCustom") and page.input_value("#length") == "11"
    page.select_option("#copyFrom", cid)
    page.select_option("#profile", "tri-tip")                       # another profile starts from its own settings
    assert page.is_hidden("#copyFld") and page.input_value("#oven") != "310"
    page.close()


def _plan_gone(page, name):
    """Setup asks for the emptied box by name, shows no plan, and Start waits."""
    page.wait_for_function("t => document.querySelector('#msg').textContent === t", arg=f"Enter the {name} first.")
    assert page.is_disabled("#startBtn")
    assert page.inner_text("#ans") == "--" and page.inner_text("#ansP") == f"Enter the {name} to see the plan."
    assert not any(page.inner_html(f"#{i}") for i in ("stats", "range", "tbl", "sched"))


def _plan_back(page):
    page.wait_for_selector("#startBtn:not([disabled])")
    page.wait_for_selector("#stats b")
    assert page.inner_text("#msg") == "" and page.inner_text("#ans") != "--"


SETUP_NUMBERS = {"length": "length", "girth": "girth", "start": "starting core temperature", "oven": "oven set point", "rest": "rest time",
                 "searF": "sear oven temperature", "pre": "sear preheat time", "sear": "sear time", "buffer": "buffer before dinner"}


def test_setup_asks_for_an_emptied_number_box(browser, site):   # #663
    """No hidden old value stands in for any number box that is empty or holds no number."""
    page, problems = _open(browser, site, "setup.html", 1280, 900)
    _plan_back(page)
    page.click("details:has(#rest) > summary")
    for box, name in SETUP_NUMBERS.items():
        old = page.input_value(f"#{box}")
        page.fill(f"#{box}", "")
        assert page.is_disabled("#startBtn"), box      # at once, before the page asks
        page.locator(f"#{box}").blur()
        _plan_gone(page, name)
        assert page.get_attribute(f"#{box}", "aria-invalid") == "true"
        assert not re.search("null|NaN|undefined", page.inner_text("body")), box
        page.focus(f"#{box}")
        page.keyboard.type("-")                        # not a number either
        page.wait_for_timeout(50)
        assert page.is_disabled("#startBtn"), box
        page.fill(f"#{box}", old)
        _plan_back(page)
        assert page.get_attribute(f"#{box}", "aria-invalid") == "false"
    page.fill("#length", "")
    page.fill("#girth", "")
    page.locator("#girth").blur()
    _plan_gone(page, "length")
    assert "-- in" in page.locator("#pic").text_content() and "girth -- in" in page.locator("#pic").text_content()
    page.fill("#length", "9")                          # one at a time, until none is left
    _plan_gone(page, "girth")
    page.fill("#rest", "0")                            # zero is a value
    page.fill("#girth", "23")
    _plan_back(page)
    assert not problems, problems
    page.close()


def test_setup_does_not_ask_while_a_number_is_typed(browser, site):   # #663
    page, _ = _open(browser, site, "setup.html", 1280, 900)
    _plan_back(page)
    page.evaluate("""() => { window.said = []; const m = document.querySelector('#msg'), a = document.querySelector('#ans');
        new MutationObserver(() => said.push(m.textContent, a.textContent)).observe(document.body, { subtree: true, childList: true, characterData: true }); }""")
    page.focus("#length")
    page.keyboard.press("Control+a")
    page.keyboard.press("Backspace")
    page.keyboard.type("-")
    page.keyboard.press("Backspace")
    page.keyboard.type("3.5")
    _plan_back(page)
    page.wait_for_timeout(1000)                        # longer than the page waits before it asks
    said = page.evaluate("said")
    assert "--" not in said and not any("Enter" in s for s in said), said
    page.fill("#length", "")
    page.press("#length", "Tab")                       # leaving the box: no more typing to wait for
    assert page.inner_text("#msg") == "Enter the length first."
    page.close()


def test_setup_refills_emptied_boxes_with_the_cut(browser, site):   # #663
    page, problems = _open(browser, site, "setup.html", 1280, 900)
    _plan_back(page)
    page.click("details:has(#rest) > summary")
    page.fill("#length", "7")
    page.fill("#girth", "21")
    for box in ("length", "girth", "oven", "rest", "sear"):
        page.fill(f"#{box}", "")
    _plan_gone(page, "length")
    page.select_option("#profile", "pork-loin")        # its own example and method fill them
    _plan_back(page)
    page.fill("#start", "")
    _plan_gone(page, "starting core temperature")
    page.select_option("#profile", "tri-tip")          # the starting temperature is the roast's own: still asked for
    _plan_gone(page, "starting core temperature")
    page.fill("#start", "38")
    _plan_back(page)
    assert all(page.input_value(f"#{b}") for b in SETUP_NUMBERS)
    page.fill("#searF", "")
    _plan_gone(page, "sear oven temperature")
    chicken = page.eval_on_selector("#profile", "el => [...el.options].find(o => /chicken/i.test(o.text)).value")
    page.select_option("#profile", chicken)            # no sear: its fields are hidden and hold nothing up
    _plan_back(page)
    assert page.is_hidden("#searF")
    page.evaluate("() => { const s = document.querySelector('#searF'); s.value = ''; s.dispatchEvent(new Event('input')); }")
    page.wait_for_timeout(1000)
    _plan_back(page)
    assert not problems, problems
    page.close()


def test_setup_copying_a_cook_refills_an_emptied_box(browser, live_one_oven):   # #663
    base, hub, _ = live_one_oven
    cid = _past_cook(hub, "good one", low_oven_f=310, rest_min=22)
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    bodies = _cook_posts(page)
    page.goto(f"{base}/setup.html?key={LIVE_KEY}")
    page.wait_for_selector("#profile:not([disabled])")
    page.select_option("#profile", "pork-loin")
    _plan_back(page)
    page.click("details:has(#rest) > summary")
    page.fill("#rest", "")
    _plan_gone(page, "rest time")
    page.select_option("#copyFrom", cid)
    _plan_back(page)
    assert page.input_value("#rest") == "22"
    page.fill("#buffer", "")
    _plan_gone(page, "buffer before dinner")
    page.fill("#buffer", "0")
    _plan_back(page)
    page.click("#startBtn")
    page.wait_for_url("**/?cook=*", timeout=15000)
    assert bodies[0]["plan"]["rest_min"] == 22 and bodies[0]["plan"]["buffer_min"] == 0
    page.close()


def test_setup_drops_a_plan_that_arrives_after_a_box_was_emptied(browser, live_one_oven):   # #663
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.goto(f"{live_one_oven[0]}/setup.html?key={LIVE_KEY}")
    _plan_back(page)
    held = []
    page.route("**/api/plan_preview?*", lambda r: held.append(r))
    with page.expect_request("**/api/plan_preview?*"):
        page.fill("#length", "8")
    page.fill("#length", "")
    _plan_gone(page, "length")
    with page.expect_response("**/api/plan_preview?*"):
        held[0].continue_()
    page.wait_for_timeout(200)
    _plan_gone(page, "length")
    page.click("#simulations [data-run]")
    assert page.inner_text("#simulations [data-msg]") == "Enter the length first."
    page.close()


def test_setup_says_in_plain_words_that_the_server_is_unreachable(browser, live_one_oven):   # #665
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.goto(f"{live_one_oven[0]}/setup.html?key={LIVE_KEY}")
    _plan_back(page)
    why = "the server cannot be reached. Try again when it is running."
    page.route("**/api/**", lambda r: r.abort())
    for button, said in (("#startBtn", f"Not started: {why}"), ("#resumeBtn", f"Not resumed: {why}")):
        page.click(button)
        page.wait_for_function("t => document.querySelector('#msg').textContent === t", arg=said)
        assert page.get_attribute("#msg", "class") == "msg err"
        assert page.is_enabled(button)                 # so it can be tried again
        for box in ("weight", "length"):               # a box emptied after that is asked for in its place
            old = page.input_value(f"#{box}")
            page.fill(f"#{box}", "")
            page.locator(f"#{box}").blur()
            assert page.inner_text("#msg").startswith(f"Enter the {box}"), box
            page.fill(f"#{box}", old)
            page.wait_for_selector("#startBtn:not([disabled])")
            page.click(button)
            page.wait_for_function("t => document.querySelector('#msg').textContent === t", arg=said)
    page.close()


def test_copying_a_past_cook_copies_how_it_was_planned(browser, live_one_oven):   # #407
    """Planned from a serving temperature: so is the new cook, which gets its own pull. Planned from a pull: that is
    copied, and a serving temperature on the page before the copy must not stay on, unseen."""
    base, hub, _ = live_one_oven
    served = _past_cook(hub, "planned from serving", pull_temp_f=137.4, serve_temp_f=150, low_oven_f=310)
    pulled = _past_cook(hub, "planned from pull", pull_temp_f=143, low_oven_f=300)
    page, problems = _live_page(browser, 1280, 900)
    bodies = _cook_posts(page)
    page.goto(f"{base}/setup.html?key={LIVE_KEY}")
    page.wait_for_selector("#profile:not([disabled])")
    page.select_option("#profile", "pork-loin")
    page.click('#by button[data-v="serve"]')
    page.fill("#serveIn", "155")
    page.select_option("#copyFrom", pulled)
    assert page.is_hidden("#serveFld") and page.is_visible("#pullFld") and page.input_value("#pullIn") == "143"
    assert page.inner_text("#copyHint").startswith("Copied the pull temperature, oven")
    page.click('#by button[data-v="serve"]')
    assert page.input_value("#serveIn") == ""                       # the 155 was for the settings before the copy

    page.select_option("#copyFrom", served)
    assert page.is_visible("#serveFld") and page.is_hidden("#pullFld") and page.input_value("#serveIn") == "150"
    assert page.get_attribute('#by button[data-v="serve"]', "aria-pressed") == "true"
    assert page.inner_text("#copyHint").startswith("Copied the serving temperature, oven")
    page.wait_for_function("/Pull at 1[34]\\d°F, serve at 150°F/.test(document.querySelector('#serveHint').textContent)")
    page.click('#by button[data-v="pull"]')                         # the past roast's pull, checked like a typed one
    page.wait_for_function("document.querySelector('#pullWarn').textContent.startsWith('NOT SAFE: pulling at 137 F')")
    page.select_option("#copyFrom", "")
    assert page.is_hidden("#serveFld") and page.is_hidden("#pullCustom")
    page.click('#by button[data-v="serve"]')
    assert page.input_value("#serveIn") == ""
    page.select_option("#copyFrom", served)
    page.select_option("#profile", "roast-chicken")                 # a bird can't have a serving temperature
    assert page.is_hidden("#byFld") and page.is_hidden("#serveFld") and page.is_visible("#pullFld")

    page.select_option("#profile", "pork-loin")
    assert page.is_hidden("#serveFld")
    page.select_option("#copyFrom", served)
    page.wait_for_selector("#startBtn:not([disabled])")
    page.click("#startBtn")
    page.wait_for_url("**/?cook=*", timeout=15000)
    assert bodies[0]["plan"]["serve_temp_f"] == 150 and "pull_temp_f" not in bodies[0]["plan"]
    assert not problems, problems
    page.close()


def test_cook_this_again_copies_a_serving_temperature_and_checks_it(browser, live_one_oven):   # #407
    base, hub, _ = live_one_oven
    ok = _past_cook(hub, "good one", pull_temp_f=143.4, serve_temp_f=150, low_oven_f=310)
    low = _past_cook(hub, "edited file", pull_temp_f=135, serve_temp_f=140, low_oven_f=310)   # the server refuses 140 for pork
    page, problems = _live_page(browser, 390, 844)
    page.goto(f"{base}/debrief.html?cook={ok}&key={LIVE_KEY}")
    page.click("#againLink")
    page.wait_for_function("id => document.getElementById('copyFrom')?.value === id", arg=ok)
    assert page.is_visible("#serveFld") and page.input_value("#serveIn") == "150"
    assert page.evaluate("document.documentElement.scrollWidth") <= 391
    page.wait_for_selector("#startBtn:not([disabled])")
    page.goto(f"{base}/setup.html?from={low}&key={LIVE_KEY}")
    page.wait_for_function("id => document.getElementById('copyFrom').value === id", arg=low)
    page.wait_for_function("document.querySelector('#serveWarn').textContent.includes('must reach 145°F')")
    assert page.input_value("#serveIn") == "140" and page.is_disabled("#startBtn")
    assert not problems, problems
    page.close()


def _pulled_prime_rib(hub):
    from roastcmd.models import Phase, PhaseEvent, Roast
    from roastcmd.profiles import plan_for
    t = datetime.now().astimezone() - timedelta(days=3)
    cid = hub.store.create(Roast(9.6, 9.5, 23, ribs=4), plan_for("prime-rib-cold-start", low_oven_f=230), t, "rib")
    for m, phase, sp in [(0, Phase.LOW_ROAST, 230), (90, Phase.REST, None), (110, Phase.DONE, None)]:
        hub.store.append_event(cid, PhaseEvent(t + timedelta(minutes=m), phase, sp, ""))
    return cid


def _ribs_and_length(page):
    return page.get_attribute("#ribs [aria-checked=true]", "data-v"), page.input_value("#length")


@pytest.mark.parametrize("weight", ["14", None])
def test_setup_keeps_the_length_of_the_chosen_ribs(browser, live_one_oven, weight):   # #652
    base, hub, _ = live_one_oven
    cid = _pulled_prime_rib(hub)
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.goto(f"{base}/setup.html?key={LIVE_KEY}")
    page.wait_for_selector("#copyFrom:not([disabled])")
    page.select_option("#profile", "prime-rib-rare")
    assert _ribs_and_length(page) == ("4", "9.5")                   # no ribs chosen: the example
    page.select_option("#profile", "prime-rib-cold-start")
    if weight:
        page.fill("#weight", weight)
    page.click("#ribs [data-v='6']")
    assert _ribs_and_length(page) == ("6", "14.5")
    page.select_option("#copyFrom", cid)
    assert page.input_value("#oven") == "230" and _ribs_and_length(page) == ("6", "14.5")
    page.select_option("#copyFrom", "")
    assert page.input_value("#oven") != "230" and _ribs_and_length(page) == ("6", "14.5")
    page.select_option("#profile", "prime-rib-rare")
    assert _ribs_and_length(page) == ("6", "14.5")
    page.select_option("#profile", "pork-loin")                     # no ribs: its own example, not the ribs' length
    assert page.is_hidden("#ribs") and page.input_value("#length") == "10"
    page.select_option("#profile", "prime-rib-cold-start")
    assert _ribs_and_length(page) == ("6", "14.5")
    with page.expect_request(lambda r: "/api/plan_preview" in r.url and "length_in=14.5" in r.url and "ribs=6" in r.url):
        page.fill("#dinner", "18:00")                               # the plan uses what the page shows
    page.close()


def test_debrief_cook_this_again_keeps_ribs_and_length_together(browser, live_one_oven):   # #652
    base, hub, _ = live_one_oven
    cid = _pulled_prime_rib(hub)
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.goto(f"{base}/setup.html?from={cid}&key={LIVE_KEY}")
    page.wait_for_function("id => document.getElementById('copyFrom')?.value === id", arg=cid)
    assert _ribs_and_length(page) == ("4", "9.5")
    page.click("#ribs [data-v='3']")
    assert _ribs_and_length(page) == ("3", "8")
    page.select_option("#copyFrom", "")
    assert _ribs_and_length(page) == ("3", "8")
    page.close()


@pytest.mark.parametrize("ribs_first", [True, False])
def test_setup_keeps_a_typed_length_whatever_the_ribs(browser, site, ribs_first):   # #652
    page, problems = _open(browser, site, "setup.html", 1280, 900)
    steps = [lambda: page.click("#ribs [data-v='6']"), lambda: page.fill("#length", "13")]
    for step in steps if ribs_first else steps[::-1]:
        step()
    assert _ribs_and_length(page) == ("6", "13")
    for profile in ("prime-rib-rare", "pork-loin", "prime-rib-cold-start"):
        page.select_option("#profile", profile)
        assert page.input_value("#length") == "13", profile
    page.fill("#length", "")                                        # an emptied box takes the length of the ribs again
    page.click("#ribs [data-v='5']")
    assert _ribs_and_length(page) == ("5", "12.5")
    page.select_option("#profile", "pork-loin")
    assert page.input_value("#length") == "10"
    assert not problems, problems
    page.close()


def test_debrief_cook_this_again_opens_setup_with_its_settings(browser, live_one_oven):
    base, hub, _ = live_one_oven
    cid = _past_cook(hub, "good one", pull_temp_f=145, low_oven_f=310)
    page = browser.new_page(viewport={"width": 390, "height": 844})
    page.goto(f"{base}/debrief.html?cook={cid}&key={LIVE_KEY}")
    page.click("#againLink")
    page.wait_for_function("id => document.getElementById('copyFrom')?.value === id", arg=cid)
    assert page.input_value("#profile") == "pork-loin" and page.input_value("#oven") == "310"
    assert page.evaluate("document.documentElement.scrollWidth") <= 391
    page.wait_for_selector("#startBtn:not([disabled])")
    page.click("#startBtn")
    page.wait_for_url("**/?cook=*")
    assert [s.session.eng.plan.low_oven_f for s in hub.slots.values()] == [310]
    page.goto(f"{base}/setup.html?from=nope&key={LIVE_KEY}")
    page.wait_for_function("document.getElementById('copyHint').textContent.startsWith('Settings not copied')")
    page.close()


@pytest.mark.parametrize("slow", ["profiles", "cooks"])
def test_setup_says_when_past_cooks_do_not_load(browser, live_one_oven, slow):
    """In either load order: the reason stays on the page, and Start is held only until it is there."""
    import time
    base, hub, _ = live_one_oven
    cid = _past_cook(hub, "good one", pull_temp_f=145, low_oven_f=310)
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    held = []

    def profiles(route):
        if slow == "profiles":
            time.sleep(1)
        route.continue_()

    page.route("**/api/profiles", profiles)
    page.route("**/api/cooks", lambda r: held.append(r) if slow == "cooks" else r.fulfill(status=500, body="{}"))
    page.goto(f"{base}/setup.html?from={cid}&key={LIVE_KEY}")
    page.wait_for_selector("#profile:not([disabled])")
    if slow == "cooks":
        page.wait_for_function("document.getElementById('msg').textContent.startsWith('Wait: loading')")
        assert page.is_disabled("#startBtn") and page.is_visible("#copyHint")
        held[0].fulfill(status=500, body="{}")
    page.wait_for_selector("#startBtn:not([disabled])")
    assert page.is_visible("#copyHint") and "Could not load your past cooks" in page.inner_text("#copyHint")
    assert "Wait" not in page.inner_text("#msg")
    page.close()


# ---------------------------------------------------------------- simulations on the setup page (#283)
def _simulations(browser, base, key=LIVE_KEY, dinner=True, w=1280, h=900):
    page = browser.new_page(viewport={"width": w, "height": h})
    problems: list[str] = []
    page.on("pageerror", lambda e: problems.append(f"script error: {e}"))
    page.on("console", lambda m: problems.append(f"console error: {m.text}") if m.type == "error" else None)
    page.goto(f"{base}/setup.html" + (f"?key={key}" if key else ""))
    page.wait_for_selector("#profile:not([disabled])")
    page.wait_for_selector("#simulations [data-stories] .st", state="attached")
    if dinner:   # nine hours ahead on the page's clock
        page.fill("#dinner", page.evaluate("new Date(Date.now() + 9 * 36e5).toTimeString().slice(0, 5)"))
    return page, problems


def _wait_for_run(page, problems, seconds=30):
    """Until the run is over. If it does not end well, or not at all, say what the panel and the page's console said."""
    msg, late = "[...document.querySelectorAll('#simulations [data-run], #simulations [data-msg]')].map(x => x.textContent).join(': ')", ""
    try:
        page.wait_for_function("document.querySelector('#simulations [data-stop]').disabled", timeout=seconds * 1000)
    except PWTimeout:
        late = f" after {seconds} s"
    said = page.evaluate(msg)
    assert "Change the plan" in said, f"The run did not finish{late}. The panel says {said!r}. Page errors: {problems}"


def _sim_run(seed, story, pull_f, early, did=(), **kw):
    return {"seed": seed, "run": seed + 1, "story": story, "response": "missed", "start_min": 0, "dinner": None, "delay_min": None, "oven_off_f": 0,
            "door_min": None, "pull_min": 200, "pull_f": pull_f, "early_min": early, "not_safe": False, "off_plan": None, "finished": True,
            "sets": [[0, 225]], "out": None, "did": list(did), "curve": [[0, 38], [200, pull_f]], **kw}


def _canned(page, runs, **head):
    """Answer with these runs. A real one is minutes of work on a busy computer, because the workers give way to everything."""
    t_in = datetime(2026, 12, 25, 17, tzinfo=timezone.utc)
    first = {"n": len(runs), "can_start_earlier_min": 0, "t_in": t_in.isoformat(), "starts_now": False, "dinner": (t_in + timedelta(hours=6)).isoformat(),
             "post_pull_min": 60, "pull_temp_f": 118, "temp_off_f": 5, "safe_temp_f": None, "notes": [], **head}
    body = "".join(json.dumps(x) + "\n" for x in (first, *runs))
    page.route("**/api/simulations", lambda r: r.fulfill(body=body))


def _canned_42():
    """As many runs as the page asks for: every story with every response."""
    from roastcmd.presim import RESPONSES, TWISTS
    runs = []
    for seed in range(42):
        story, how, kw = list(TWISTS)[seed % 14], RESPONSES[(seed % 14 + seed // 14) % 3], {}
        pull_f, did = 118, []
        if story.startswith("168"):
            did = [[180, "slip", 31]] if how == "missed" else [[180, "slip", 31], [181, "check", 97]]
            if how == "missed":
                pull_f, kw = 97, {"off_plan": "under", "finished": False}
        elif story.startswith("176"):
            kw = {"out": [84, 129, 154]}
        elif story.startswith("171") and how != "missed":
            did, kw = [[90, "oven", 250]], {"sets": [[0, 225], [90, 250]]}
        runs.append(_sim_run(seed, story, pull_f, 40 - seed, did, response=how, **kw))
    return runs


def _shows_limits(page) -> bool:
    text = page.inner_text("#simulations .sim-limits")
    assert page.locator("#simulations .sim-limits a").get_attribute("href").endswith("#simulations")
    return all(x in text for x in ("Simulated roasts, not a forecast", "Not a food-safety check. Before serving, confirm the final temperature in the thickest part with a thermometer you trust."))


def test_simulations_run_with_stories_and_one_can_be_followed(browser, live_one_oven):
    base, hub, _ = live_one_oven
    page, problems = _simulations(browser, base)
    assert _shows_limits(page)                  # before a run too
    _canned(page, _canned_42())
    page.click("#simulations [data-run]")
    _wait_for_run(page, problems)
    said = page.inner_text("#simulations [data-answer]")
    assert re.search(r"\d+ of 42 (was|were) undercooked", said) and re.search(r"8 of 10 of the other runs finish between .+ dinner", said) and re.search(r"\d+ of 42 finish by dinner", said)
    assert page.locator("#simulations [data-svg=ready] .d").count() == 42
    assert page.is_hidden("#simulations .st >> nth=0")     # compact: the rest is one tap away
    page.click("#simulations [data-more] summary")
    n = page.locator("#simulations [data-rows] tr").count()
    assert n == 42 and page.locator("#simulations .sts").evaluate("x => x.clientHeight") < 300
    assert _shows_limits(page) and page.locator("#simulations svg[data-svg=meat] polyline").count() == n
    # a story: its own words, what it does to this roast, and its cooks
    page.click("#simulations .st[data-story='168-suspicious-reading']")
    dlg = page.locator("#simulations dialog[open]")
    assert "A good outcome" in dlg.inner_text() and "reads 31°F too high" in dlg.inner_text()
    assert dlg.locator("section").count() == 3
    missed = dlg.locator("section", has_text="undercooked").inner_text()      # the advice is missed: what went wrong is still there
    assert "The meat probe slips and reads 31°F too high" in missed and "as the app says" not in missed and "finished" not in missed
    dlg.locator("section", has_text="as the app says").locator("[data-show]").first.click()    # follow one of them
    assert page.locator("#simulations dialog[open]").count() == 0
    one = page.inner_text("#simulations [data-one]")
    assert "The meat probe slips" in one and "check with another thermometer" in one and "You follow the app's advice" in one
    assert page.locator("#simulations svg[data-svg=meat] polyline.on").count() == 1
    page.click("#simulations [data-step='1']")
    assert page.inner_text("#simulations [data-one]") != one
    # another plan: these cooks were for the old one
    page.fill("#length", "10")
    assert page.is_hidden("#simulations [data-out]") and page.is_enabled("#simulations [data-run]")
    assert not hub.sessions and not problems, problems
    page.close()


def test_simulations_need_a_dinner_time_and_fit_a_phone(browser, live_one_oven):
    page, problems = _simulations(browser, live_one_oven[0], dinner=False, w=390, h=844)
    page.click("#simulations [data-run]")
    assert page.inner_text("#simulations [data-msg]") == "Set a dinner time first."
    page.fill("#dinner", page.evaluate("new Date(Date.now() + 9 * 36e5).toTimeString().slice(0, 5)"))
    _canned(page, _canned_42())
    page.click("#simulations [data-run]")
    _wait_for_run(page, problems)
    page.click("#simulations [data-more] summary")
    line = "getComputedStyle(document.querySelector('#simulations svg[data-svg=meat] polyline%s')).opacity"
    before = float(page.evaluate(line % ""))
    page.click("#simulations [data-step='1']")     # the one that is followed stands out from the rest
    assert float(page.evaluate(line % ".on")) == 1 and float(page.evaluate(line % ":not(.on)")) < before
    assert _shows_limits(page) and page.evaluate("document.documentElement.scrollWidth") <= 390 and not problems, problems
    page.close()


def test_simulations_never_count_a_not_safe_pull_as_good(browser, live_one_oven, monkeypatch):
    """Real runs, from the page to the worker processes and back. Only three, because the workers give way to everything on
    a busy computer: one story for each response, and the slipped probe with the advice missed is out over 20°F early."""
    from roastcmd import presim
    monkeypatch.setattr(presim, "TWISTS", {k: presim.TWISTS[k] for k in ("169-ordinary-sunday", "177-the-handoff", "168-suspicious-reading")})
    sent = []

    def fewer(route):
        sent.append(route.request.post_data_json)
        route.continue_(post_data=json.dumps({**sent[-1], "n": 3}))
    page, problems = _simulations(browser, live_one_oven[0])
    page.route("**/api/simulations", fewer)
    page.select_option("#profile", "pork-loin")
    page.click("#simulations [data-run]")
    _wait_for_run(page, problems, 180)
    assert sent[0]["n"] == 42
    said = page.inner_text("#simulations [data-answer]")
    assert re.search(r"NOT SAFE: 1 of 3 were pulled too early and may never reach 145°F\. Before you pull, check", said)
    assert "of 10" not in said and "Too few finished runs" in said      # three runs say nothing about the finish
    page.click("#simulations [data-more] summary")
    cells = [x for x in page.locator("#simulations [data-rows] td").all_inner_texts() if "NOT SAFE" in x]
    assert cells and all("it may never reach 145°F" in x and "finished" not in x for x in cells)
    # a plan that is itself too low
    page.click("#pull [data-v=custom]")
    page.fill("#pullIn", "125")
    page.click("#simulations [data-run]")
    _wait_for_run(page, problems, 180)
    assert page.inner_text("#simulations [data-notes]").startswith("NOT SAFE")
    said = page.inner_text("#simulations [data-answer]")
    assert said.startswith("NOT SAFE: 3 of 3 were") and "finish" not in said
    assert not problems, problems
    page.close()


def test_simulations_say_undercooked_and_not_finished(browser, live_one_oven):
    """What counts is the server's: 5 F is not repeated in the page, so these fields, not pull_f, decide."""
    page, problems = _simulations(browser, live_one_oven[0])
    under = {"off_plan": "under", "finished": False}
    runs = [_sim_run(0, "168-suspicious-reading", 97, 89, [[199, "slip", 31]], **under),
            _sim_run(1, "177-the-handoff", 110, 35, [[160, "dies", None]], **under),
            _sim_run(2, "180-the-first-turkey", 118, 10, [[180, "slip", 19], [180, "own_check", 102]]),
            _sim_run(3, "173-the-beep-nobody-heard", 126, 5, off_plan="over"), _sim_run(4, "169-ordinary-sunday", 118, 20),
            *(_sim_run(i, "169-ordinary-sunday", 118, 7 + i) for i in range(5, 12))]
    _canned(page, runs)
    page.click("#simulations [data-run]")
    _wait_for_run(page, problems)
    said = page.locator("#simulations [data-answer] p").all_inner_texts()
    assert said[0] == "2 of 12 were undercooked: pulled more than 5°F below the pull temperature. Most often: meat probe slips, meat probe dies."
    assert said[1] == "8 of 10 of the other runs finish between 18 min and 10 min before dinner."
    assert said[2].startswith("10 of 12 finish by dinner")
    assert said[3:] == ["1 of 12 was overcooked: pulled more than 5°F above the pull temperature. Most often: alarm nobody hears."]
    page.click("#simulations [data-more] summary")
    rows = page.locator("#simulations [data-rows] tr").all_text_contents()
    tips = page.locator("#simulations [data-svg=ready] title").all_text_contents()
    for texts in (rows, tips):
        for x in texts:
            assert ("undercooked" in x) == ("pulled at 97°F" in x or "pulled at 110°F" in x) == ("finished" not in x), x
    seen = []
    for _ in range(3):
        page.click("#simulations [data-step='1']")
        seen.append(page.inner_text("#simulations [data-one]"))
    assert "The meat probe slips and reads 31°F too high" in seen[0] and "Pulled at 97°F (undercooked)" in seen[0]
    assert "The meat probe's battery dies" in seen[1] and "finished" not in seen[0] + seen[1]
    assert "You check with another thermometer: 102°F" in seen[2] and "as the app says" not in seen[2]
    assert not problems, problems
    page.close()


@pytest.mark.parametrize("width", [1280, 360])
def test_simulations_on_a_slow_computer_say_how_long_and_can_be_stopped(browser, live_one_oven, monkeypatch, width):
    import time
    from concurrent.futures import Future

    from roastcmd import presim
    running, post = [], live_one_oven[2]

    def start(self):
        self.futures = [Future() for _ in self.cooks]
        running.append(self)
    monkeypatch.setattr(presim.Run, "start", start)
    page, problems = _simulations(browser, live_one_oven[0])
    said, count = (f"document.querySelector('#simulations [data-{x}]').textContent" for x in ("msg", "run"))
    top = "JSON.stringify(['run', 'stop', 'msg'].map(x => { const at = s => document.querySelector(s).getBoundingClientRect(), r = at(`#simulations [data-${x}]`); return [r.x, r.y - at('#simulations').y, r.width, r.height]; }))"
    assert page.is_disabled("#simulations [data-stop]") and page.evaluate(count) == "Run 42 simulations"
    page.set_viewport_size({"width": width, "height": 844})
    page.locator("#simulations [data-run]").scroll_into_view_if_needed()
    before = page.evaluate(top)
    page.clock.install()
    page.click("#simulations [data-run]")
    assert page.evaluate(count) == "Running 0 of 42" and page.is_enabled("#simulations [data-stop]") and page.evaluate(top) == before
    page.clock.fast_forward(11000)
    page.wait_for_function(f"{said} === 'Still starting. The computer that runs the app is slow or busy.'")
    assert page.evaluate(top) == before
    end = time.monotonic() + 20
    while not running:
        assert time.monotonic() < end, "the server did not start a run"
        time.sleep(0.05)
    under = {"off_plan": "under", "finished": False}
    running[0].futures[0].set_result(_sim_run(0, "169-ordinary-sunday", 118, 20))
    page.wait_for_function(f"{count} === 'Running 1 of 42' && /^Estimated \\d+ min left$/.test({said})")
    assert page.evaluate(top) == before         # nothing moves, also not when the first result is drawn
    running[0].futures[1].set_result(_sim_run(1, "168-suspicious-reading", 97, 89, **under))
    page.wait_for_function(f"{count} === 'Running 2 of 42'")
    page.click("#simulations [data-stop]")      # what is done stays, and the server ends the rest
    assert page.evaluate(said) == "Stopped after 2 of 42 runs." and page.evaluate(count) == "Run 42 simulations"
    assert page.evaluate(top) == before
    answer = page.inner_text("#simulations [data-answer]")
    assert "1 of 2 was undercooked" in answer and "Too few finished runs to show a finish range." in answer
    assert "of 10" not in answer and "by dinner" not in answer and _shows_limits(page)
    assert page.locator("#simulations [data-svg=ready] .d").count() == 2
    end = time.monotonic() + 20
    while not running[0]._closed:
        assert time.monotonic() < end, "the server did not end the run"
        time.sleep(0.05)
    # again, and stopped before anything is done
    assert page.is_disabled("#simulations [data-stop]") and page.is_enabled("#simulations [data-run]")
    page.click("#simulations [data-run]")
    page.clock.fast_forward(11000)
    page.click("#simulations [data-stop]")
    assert page.evaluate(said) == "Stopped before any run finished." and page.is_hidden("#simulations [data-out]")
    # and in the second pass: all the runs are kept
    monkeypatch.setattr(presim.Run, "again", lambda self, earlier: [Future() for _ in self.cooks])
    page.click("#simulations [data-run]")
    page.clock.fast_forward(11000)
    end = time.monotonic() + 20
    while page.evaluate(said) != "Trying an earlier start.":
        assert time.monotonic() < end, f"no second pass: {page.evaluate(count)!r}, {page.evaluate(said)!r}"
        for i, f in enumerate(running[-1].futures):     # maybe still the stopped run, or that one never got to start
            if not f.done():
                f.set_result(_sim_run(i, "169-ordinary-sunday", 118, -30))
        time.sleep(0.05)
    page.click("#simulations [data-stop]")
    assert page.evaluate(said) == "Stopped before an earlier start was tried."
    assert "0 of 42 finish by dinner" in page.inner_text("#simulations [data-answer]")
    # one run done early, and then nothing for long: the estimate does not wait for the next one
    started = len(running)
    page.click("#simulations [data-run]")
    end = time.monotonic() + 20
    while len(running) == started:
        assert time.monotonic() < end, "the server did not start a run"
        time.sleep(0.05)
    running[-1].futures[0].set_result(_sim_run(0, "169-ordinary-sunday", 118, 20))
    page.wait_for_function(f"{count} === 'Running 1 of 42'")
    page.clock.fast_forward(11000)
    page.wait_for_function(f"/^Estimated \\d+ min left$/.test({said})")
    page.click("#simulations [data-stop]")
    post("/api/cook", RIB)          # Run is off now, and the panel says why
    page.clock.fast_forward(11000)
    page.wait_for_function(f"{said}.startsWith('Finish or close the current cook first')")
    assert not problems, problems
    page.close()


def test_simulations_are_view_only_without_the_key(browser, live_one_oven):
    page, problems = _simulations(browser, live_one_oven[0], key="")
    page.wait_for_function("document.querySelector('#simulations [data-msg]').textContent.includes('view only')")
    assert page.is_disabled("#simulations [data-run]") and _shows_limits(page)
    page.click("#simulations [data-more] summary")
    page.click("#simulations .st[data-story='the-wrong-oven']")    # the stories can still be read
    assert "Not simulated" in page.inner_text("#simulations dialog[open]") and not problems, problems
    page.close()


def test_simulations_are_off_during_a_cook_and_stop_when_one_starts(browser, live_one_oven, monkeypatch):
    """The server's own stream, with one run done and the rest never ending. Stopping real ones: test_simulation_routes.py."""
    from concurrent.futures import Future

    from roastcmd import presim

    def start(self):
        self.futures = [Future() for _ in self.cooks]
        self.futures[0].set_result(_sim_run(0, "169-ordinary-sunday", 118, 20))
    monkeypatch.setattr(presim.Run, "start", start)
    base, hub, post = live_one_oven
    page, _ = _simulations(browser, base)
    page.click("#simulations [data-run]")
    page.wait_for_function("document.querySelector('#simulations [data-run]').textContent === 'Running 1 of 42'", timeout=30000)
    assert page.is_disabled("#simulations [data-run]")     # a second press does nothing
    post("/api/cook", RIB)
    page.wait_for_function("document.querySelector('#simulations [data-msg]').textContent.includes('Finish or close the current cook first')", timeout=20000)
    assert page.is_disabled("#simulations [data-run]")
    page.close()


def test_simulations_need_a_server(browser, site):
    page, _ = _open(browser, site, "setup.html", 1280, 900)
    assert page.is_hidden("#simulations")
    page.close()


def test_closed_settings_drawer_casts_no_shadow(browser, site):   # #331
    page = browser.new_page(viewport={"width": 1000, "height": 700})
    page.goto(f"{site}/index.html?fixture=1")
    page.wait_for_function("document.querySelector('#count').textContent !== '-:--:--'")
    assert page.evaluate("getComputedStyle(document.getElementById('drawer')).boxShadow") == "none"
    page.evaluate("document.getElementById('drawer').classList.add('open')")
    assert page.evaluate("getComputedStyle(document.getElementById('drawer')).boxShadow") != "none"
    page.close()


# ------------------------------------------------------------------ confirming a probe's position (#455)

_JUMP = "2026-12-24T16:10:00-08:00"
_MOVED = [{"probe_id": "tp08s-1", "t": _JUMP, "from_f": 85.7, "to_f": 108.0}]
_WARNING = "Check center with another thermometer and enter reading. Probe move suspected: Meat 1 jumped 22 F in 2 min."


def _doubtful(browser, site, page_name, w, h, control=True):
    """A page of the fixture cook with one probe in doubt. `sent` collects the commands; page.tell() is a server message."""
    page = browser.new_page(viewport={"width": w, "height": h})
    st = json.loads((ROOT / "web" / "fixtures" / "state.json").read_text(encoding="utf-8"))
    st.update(moved_probes=_MOVED, can_control=control)
    sent = []

    def command(route):
        sent.append((route.request.url.split("/api/")[1], route.request.post_data_json))
        route.fulfill(json={"ok": True, "message": "ok"})
    page.route("**/api/**", lambda r: r.fulfill(json={"cooks": [], "resumable": [], "probes": []}))
    page.route("**/api/cooks/*/command", command)
    page.add_init_script("""
      window.WebSocket = class { constructor() { window.__ws = this; setTimeout(() => this.onopen && this.onopen(), 0); } close() {} send() {} };
      window.tell = m => window.__ws.onmessage({ data: JSON.stringify(m) });""")
    page.goto(f"{site}/{page_name}")
    page.wait_for_function("!!(window.__ws && window.__ws.onmessage)")
    page.evaluate("st => tell({ type: 'snapshot', state: st })", st)
    page.evaluate("n => tell(n)", {"type": "notice", "id": "c/n1", "level": "warn", "text": _WARNING, "t": st["now"], "cook_id": st["cook_id"],
                                   "cook_name": st["cook_name"], "moved_probe": "tp08s-1", "moved_at": _JUMP})
    page.wait_for_selector(".banner-warn")
    page.wait_for_selector("#moved .note")
    return page, st, sent


@pytest.mark.parametrize("page_name,w,h", [("index.html", 1512, 860), ("index.html", 1920, 1080), ("phone.html", 390, 844)])
def test_a_probe_position_can_be_confirmed_from_the_banner_and_after_it(browser, site, page_name, w, h):
    page, st, sent = _doubtful(browser, site, page_name, w, h)
    banner = page.locator(".banner-warn button", has_text="Confirm probe position")
    line = page.locator("#moved button")
    assert banner.count() == 1 and line.count() == 1
    if shots := os.environ.get("BROWSER_SHOTS"):
        page.screenshot(path=f"{shots}/confirm-banner-{w}.png")
    page.locator(".banner-warn button", has_text="Dismiss").click()
    assert page.locator(".banner").count() == 0 and line.is_visible()
    line.scroll_into_view_if_needed()
    if shots:
        page.screenshot(path=f"{shots}/confirm-line-{w}.png")
    box = line.bounding_box()
    assert box["height"] >= 40 and box["x"] >= 0 and box["x"] + box["width"] <= w
    # it is really on screen: nothing cuts it off or covers it
    assert line.evaluate("""b => { const r = b.getBoundingClientRect();
      return document.elementFromPoint(r.x + r.width / 2, r.bottom - 4) === b; }""")
    line.focus()
    page.evaluate("st => tell({ type: 'state', state: st })", {**st, "oven_setpoint_f": 260})
    page.wait_for_function("document.body.innerText.includes('260')")
    assert line.evaluate("b => b === document.activeElement")          # a new state does not take the focus
    line.click()
    page.wait_for_function("!document.querySelector('#moved button').disabled")
    assert sent == [(f"cooks/{st['cook_id']}/command", {"cmd": "confirm_probe", "args": {"probe_id": "tp08s-1"}, "t": None})]
    page.evaluate("st => tell({ type: 'state', state: st })", {**st, "moved_probes": []})
    page.wait_for_function("!document.querySelector('#moved').childElementCount")
    page.close()


@pytest.mark.parametrize("page_name,w,h", [("index.html", 1512, 860), ("index.html", 1920, 1080), ("phone.html", 390, 844)])
def test_the_confirm_button_is_in_reach_while_the_pull_alarm_is_up(browser, site, page_name, w, h):
    page, st, _ = _doubtful(browser, site, page_name, w, h)
    st["prediction"]["recommendation"] = None
    st["prediction"]["status"] = "insufficient_data"
    st["prediction"]["fitted_params"]["pull_due"] = {"reading": True, "estimated": False, "doubt": True, "past_f": -20, "estimate_f": 98, "read_f": 119,
                                                     "read_min": 0, "read_at": st["now"], "since": None, "well_past": False}
    st["prediction"]["notes"] = [_note("CHECK NOW: pull temperature reached, but probe move suspected.", "alarm", code="pull-doubt")]
    page.evaluate("st => tell({ type: 'state', state: st })", st)
    page.evaluate("n => tell(n)", {"type": "notice", "id": "c/n3", "level": "alarm", "t": st["now"],
                                   "text": "Check center with another thermometer before you pull. Probe move suspected.",
                                   "cook_id": st["cook_id"], "cook_name": st["cook_name"]})
    page.wait_for_selector(".banner-alarm")
    for _ in range(2):
        page.locator(".banner button", has_text=re.compile("SILENCE|Dismiss")).first.click()
    line = page.locator("#moved button")
    line.scroll_into_view_if_needed()
    if shots := os.environ.get("BROWSER_SHOTS"):
        page.screenshot(path=f"{shots}/confirm-alarm-{w}.png")
    assert line.evaluate("""b => { const r = b.getBoundingClientRect();
      return document.elementFromPoint(r.x + r.width / 2, r.bottom - 4) === b; }""")
    page.close()


def test_the_banner_button_confirms_and_the_banner_goes_when_settled(browser, site):
    page, st, sent = _doubtful(browser, site, "phone.html", 390, 844)
    page.locator(".banner-warn button", has_text="Confirm probe position").click()
    page.wait_for_function("!document.querySelector('.banner-warn')")
    assert [c[1]["cmd"] for c in sent] == ["confirm_probe"]
    page.close()
    # confirmed on another screen, or settled by a hand check: the banner goes here too
    done = {"type": "notice", "id": "c/n2", "level": "info", "text": "Correct probe position confirmed: Meat 1 at 4:12 PM.",
            "t": st["now"], "cook_id": st["cook_id"], "cook_name": st["cook_name"], "confirmed_probe": "tp08s-1"}
    for msg in (done, {"type": "state", "state": {**st, "moved_probes": []}}):
        page, _, _ = _doubtful(browser, site, "phone.html", 390, 844)
        page.evaluate("st => tell({ type: 'state', state: st })", st)          # still in doubt: it stays
        assert page.locator(".banner-warn").count() == 1
        page.evaluate("m => tell(m)", msg)
        page.wait_for_function("!document.querySelector('.banner-warn')")
        page.close()


@pytest.mark.parametrize("page_name,w,h,cap", [("index.html", 1512, 860, 3), ("phone.html", 390, 844, 2)])
def test_a_note_shows_by_its_fields_whatever_its_words(browser, site, page_name, w, h, cap):
    """#561: a reworded safety note stays on the page, and words such as "hot" or a probe's name do not make a warning."""
    safety = [_note(f"Not yet safe, reworded {i}.", unsafe=True) for i in range(cap + 1)]
    plain = _note("Off-center is the slower spot (120 F, hot side 131 F): the pull waits for it.", "info")
    alarm = _note("Take the roast out.", "alarm")
    page = _open_state(browser, site, page_name, w, h, _state(prediction={"notes": [plain, _note("Check something."), alarm, *safety]}), "#notes .note")
    assert page.locator("#notes .note span").all_inner_texts() == [n["text"] for n in safety]     # all of them, past the cap
    assert page.locator("#alarm").inner_text().strip() == alarm["text"]
    page.close()


def test_an_oven_that_is_ready_early_is_not_a_warning(browser, site):   # #398
    page = _open_state(browser, site, "phone.html", 390, 844, _state(), "#rec")
    ready = [_note("Resting: 35 min left. Oven is hot. Sear at 6:50 PM.", "info", code="rest-oven"), _note("Oven is hot. Sear at 6:50 PM.", "info", code="sear-at")]
    unsafe = _note("NOT SAFE YET: coolest meat probe reads 138 F, needs 145 F.", unsafe=True, code="not-safe-yet")
    _change(page, _resting(18, step="in", rest_over=False, oven_f=495) + f"st.prediction.notes = {json.dumps([unsafe] + ready)};")
    assert page.locator("#notes .note").all_inner_texts() == [unsafe["text"]]
    page.close()


def test_a_page_without_control_shows_the_doubt_but_no_button(browser, site):
    page, _, _ = _doubtful(browser, site, "phone.html", 390, 844, control=False)
    assert "the tip of Meat 1 is in the center. Probe move suspected." in page.inner_text("#moved") and page.locator("#moved button").count() == 0
    assert page.locator(".banner-warn button").all_inner_texts() == ["Dismiss"]
    page.close()


def test_a_confirmed_probe_event_starts_no_phase(browser, site):
    page, problems = _open(browser, site, "phone.html", 390, 844)
    got = page.evaluate("""async () => {
      const { phaseTimes } = await import('/js/util.js');
      return phaseTimes({ plan: {}, events: [{ t: '2026-12-24T17:00:00Z', phase: 'rest', note: 'probe_confirmed tp08s-1' }] }).actual;
    }""")
    assert got == {} and not problems
    page.close()


def _tp930(**kw):
    d = {"transport": "ble", "model": "TP930", "device_id": "1", "band": "2.4 GHz", "ours": True, "packets": 40, "packets_per_min": 40.0,
         "rssi_db": -61.0, "rssi_weakest_db": -61.0, "snr_db": None, "signal_scale": "dbm", "rssi_age_s": 90.0, "battery_pct": 93.0,
         "rssi_avg_db": None, "signal_drop_db": None, "hint": None, "name": "TempPro TP930", "tested": "one thermometer, no cook yet",
         "battery_reported": True, "status": "connected", "first_heard": "2026-12-24T16:00:00-08:00", "last_heard": "2026-12-24T16:11:57-08:00",
         "seconds_since": 3.0,
         "probes": [{"probe_id": "tp930-1", "probe": 1, "label": "Meat 1", "role": "meat", "cook_ids": [], "temp_f": 70.0, "read_at": "2026-12-24T16:11:57-08:00"}]}
    d.update(kw)
    return d


def test_probes_page_shows_a_bluetooth_thermometers_signal_in_dbm_with_its_age_and_battery(browser, site):
    page, problems = _heard_variant(browser, site, "probes.html", lambda fx: (fx["devices"].append(_tp930()), fx["summary"].update(ours=3)))
    card = page.locator("#ours .tx", has_text="TempPro TP930").inner_text()
    assert "Bluetooth signal" in card and "dBm" in card and "dBFS" not in card.split("Battery")[0].split("TempPro TP930")[1]
    assert "2 min ago" in card or "1.5 min ago" in card or "90 s ago" in card
    assert "just before it connected" in card and "93%" in card and "one thermometer, no cook yet" in card
    assert page.locator("#models tbody tr", has_text="TP930").inner_text().count("Bluetooth") == 1
    page.close()
    assert not problems, "\n".join(problems)


def test_probes_page_does_not_say_a_combustion_probe_connected_or_ask_to_close_an_app(browser, site):
    """The bridge only listens to it, so there is no connection and no app to close."""
    kw = dict(model="Combustion", device_id="1000ABCD", name="Combustion Predictive Thermometer", tested="untested", rssi_age_s=3.0, battery_pct=None, battery_reported=False)
    page, problems = _heard_variant(browser, site, "probes.html", lambda fx: fx["devices"].append(_tp930(**kw)))
    card = page.locator("#ours .tx", has_text="Combustion").inner_text()
    assert "measured 3 s ago" in card and "before it connected" not in card and "not reported by this model" in card
    page.close()

    def unheard(fx):
        fx["unheard"] = [_tp930(**kw, status="not_heard", hint="Not heard since the server started.", probes=[])]
        fx["summary"].update(not_heard=1)
    page, more = _heard_variant(browser, site, "probes.html", unheard)
    assert "TempPro" not in page.locator("#ours .tx.h-not_heard").inner_text()
    page.close()
    assert not problems + more, "\n".join(problems + more)


def test_probes_page_drops_the_bar_and_word_of_an_old_bluetooth_signal_but_keeps_number_and_age(browser, site):
    def card(age):
        page, problems = _heard_variant(browser, site, "probes.html", lambda fx: fx["devices"].append(_tp930(rssi_age_s=age)))
        tx = page.locator("#ours .tx", has_text="TempPro TP930")
        out = (tx.inner_text(), tx.locator("dd .bar").count())
        page.close()
        assert not problems, "\n".join(problems)
        return out
    text, bars = card(120.0)
    assert bars == 1 and "strong" in text
    text, bars = card(3 * 3600.0)
    assert "\u221261.0 dBm" in text and "3.0 h ago" in text
    assert bars == 0 and not any(w in text for w in ("strong", "fair", "weak"))


def test_probes_page_tells_a_bluetooth_thermometer_that_is_not_heard_to_close_the_tempro_app(browser, site):
    def unheard(fx):
        fx["unheard"] = [{"transport": "ble", "model": "TP930", "device_id": "1", "ours": True, "name": "TempPro TP930", "status": "not_heard",
                          "hint": "Not heard since the server started. Check its battery and that it is in range.", "seconds_since": 1e9, "probes": []}]
        fx["summary"].update(not_heard=1)
    page, problems = _heard_variant(browser, site, "probes.html", unheard)
    card = page.locator("#ours .tx.h-not_heard").inner_text()
    assert "Close the TempPro app: only one can connect." in card and "Check its battery" in card
    page.close()
    page, _ = _heard_variant(browser, site, "probes.html", lambda fx: (unheard(fx), fx["unheard"][0].update(transport="rtl_433", model="Thermopro-TP12", name="ThermoPro TP-08S")))
    assert "TempPro" not in page.locator("#ours .tx.h-not_heard").inner_text()
    page.close()
    assert not problems, "\n".join(problems)


def test_probes_page_marks_a_bluetooth_thermometer_with_the_bluetooth_icon_and_a_radio_one_with_the_radio_icon(browser, site):
    """The card's header icon says how the transmitter connects, and each probe row has its role icon, from the shared icon set."""
    page, problems = _heard_variant(browser, site, "probes.html", lambda fx: fx["devices"].append(_tp930()))
    ble = page.locator("#ours .tx", has_text="TempPro TP930")
    ble_svg = ble.locator("h3 svg.rc-ico").inner_html()
    assert ble.locator("h3 svg.rc-ico").count() == 1 and ble.locator(".prl-n svg.rc-ico").count() == 1
    radio = page.locator("#ours .tx").filter(has_not_text="TempPro TP930").first
    assert radio.locator("h3 svg.rc-ico").count() == 1 and radio.locator("h3 svg.rc-ico").inner_html() != ble_svg
    assert ble.locator("h3 .ico").get_attribute("aria-hidden") == "true"   # the words stay; the icon is decoration
    page.close()
    assert not problems, "\n".join(problems)


def test_probes_page_says_not_known_for_a_bluetooth_thermometer_without_signal_or_battery(browser, site):
    bare = _tp930(rssi_db=None, rssi_age_s=None, signal_scale=None, battery_pct=None)
    page, problems = _heard_variant(browser, site, "probes.html", lambda fx: fx["devices"].append(bare))
    card = page.locator("#ours .tx", has_text="TempPro TP930").inner_text()
    assert "no signal reading" in card and "Battery" in card and "not known" in card and "dBm" not in card
    page.close()
    assert not problems, "\n".join(problems)


# ---------------------------------------------------------------- Open on phone (#512)
_LAN = "http://roast.test"   # a name a phone could reach; the test server is on 127.0.0.1, which the panel refuses


def _lan_page(browser, site, path, *, control=True, key=""):
    """Open Home or the phone page under a non-loopback host name (the browser is sent to the test server)."""
    port = site.rsplit(":", 1)[1]
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    ctx.route(f"{_LAN}:{port}/**", lambda r: r.continue_(url=r.request.url.replace("roast.test", "127.0.0.1")))
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    if not control:
        overview = json.loads((ROOT / "web" / "fixtures" / "overview.json").read_text(encoding="utf-8"))
        page.route("**/fixtures/overview.json", lambda r: r.fulfill(json={**overview, "can_control": False}))
    page.goto(f"{_LAN}:{port}/{path}" + (f"&key={key}" if key else ""))
    return page, ctx, errors, f"{_LAN}:{port}"


def _open_phone_panel(page):
    page.wait_for_selector("#cards .card")
    page.locator('#cards [data-act="phone"]').first.click()
    return page.locator("#cards .rc-qr-panel").first


def test_phone_url_builder_puts_the_key_after_the_hash_and_only_when_given(browser, site):
    page = browser.new_page()
    page.goto(f"{site}/faq.html")
    got = page.evaluate("""import('/js/phone-link.js').then(m => [
        m.phoneUrl('http://192.168.1.23:8433/cooks.html', 'tri tip-1'), m.phoneUrl('http://192.168.1.23:8433/cooks.html', 'tri tip-1', 'a&b=c#d'),
        m.isLoopback('localhost'), m.isLoopback('127.0.0.1'), m.isLoopback('[::1]'), m.isLoopback('192.168.1.23'), m.isLoopback('roast.home'),
        m.phoneUrl('https://x.github.io/roast-command/demo/cooks.html?fixture=1&play=1&speed=120&key=k', 'c1'),
        m.phoneUrl('https://x.github.io/roast-command/demo/cooks.html?fixture=1&play=1&speed=120&key=k', 'c1', 'k')])""")
    assert got[0] == "http://192.168.1.23:8433/phone.html?cook=tri%20tip-1"
    assert got[1] == "http://192.168.1.23:8433/phone.html?cook=tri%20tip-1#key=a%26b%3Dc%23d"
    assert got[2:7] == [True, True, True, False, False]
    # the demo is under a sub-path and runs on fixtures: the link stays beside the page and keeps them, and never copies a key
    assert got[7] == "https://x.github.io/roast-command/demo/phone.html?fixture=1&play=1&speed=120&cook=c1"
    assert got[8] == got[7] + "#key=k"
    page.close()


def test_home_open_on_phone_code_carries_the_key_in_the_fragment_for_a_controller(browser, site):
    page, ctx, errors, _ = _lan_page(browser, site, "cooks.html?fixture=1", key="s3cret")
    base = page.evaluate("location.href")
    panel = _open_phone_panel(page)
    cook = page.evaluate("fetch('fixtures/overview.json').then(r => r.json()).then(o => o.cooks[0].cook_id)")
    drawn = panel.locator("svg.rc-qr path").get_attribute("d")
    expect = page.evaluate("([o, c]) => import('/js/phone-link.js').then(m => [m.qrSvg(m.phoneUrl(o, c, 's3cret'), 'x'), m.qrSvg(m.phoneUrl(o, c), 'x')])", [base, cook])
    assert f'd="{drawn}"' in expect[0] and f'd="{drawn}"' not in expect[1]   # the code is the one for the link with the key
    text = panel.inner_text()
    assert "control key" in text and "s3cret" not in text and "#key" not in text   # the key is in the code, never in the words
    link = panel.locator(".rc-qr-url a")   # the address is a link to the phone page, which opens it here
    assert link.inner_text() == f"{base.split('cooks.html')[0]}phone.html?fixture=1&cook={cook}" and "/phone.html?cook=" in link.get_attribute("href")
    assert page.evaluate("location.search.includes('key') || location.hash.includes('key')") is False
    ctx.close()
    assert not errors


def test_home_open_on_phone_code_for_a_view_only_viewer_has_no_key(browser, site):
    page, ctx, errors, _ = _lan_page(browser, site, "cooks.html?fixture=1", control=False, key="s3cret")
    base = page.evaluate("location.href")
    panel = _open_phone_panel(page)
    cook = page.evaluate("fetch('fixtures/overview.json').then(r => r.json()).then(o => o.cooks[0].cook_id)")
    drawn = panel.locator("svg.rc-qr path").get_attribute("d")
    plain = page.evaluate("([o, c]) => import('/js/phone-link.js').then(m => m.qrSvg(m.phoneUrl(o, c), 'x'))", [base, cook])
    assert f'd="{drawn}"' in plain   # the code is the one for the link without a key, though the tab holds a key
    assert "view only" in panel.inner_text()
    ctx.close()
    assert not errors


def test_home_open_on_phone_refuses_a_localhost_address_and_hides_in_full_screen(browser, site):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.goto(f"{site}/cooks.html?fixture=1")
    panel = _open_phone_panel(page)
    assert panel.locator("svg").count() == 0
    assert "Open the control link the server printed. A phone cannot reach localhost." in panel.inner_text()
    page.close()
    page, ctx, errors, _ = _lan_page(browser, site, "cooks.html?fixture=1", key="s3cret")
    _open_phone_panel(page)
    page.evaluate("document.documentElement.requestFullscreen()")
    page.wait_for_function("!!document.fullscreenElement")
    page.wait_for_function("document.querySelectorAll('#cards .rc-qr-panel, #cards [data-act=phone]').length === 0")
    page.evaluate("document.exitFullscreen()")
    page.wait_for_function("!document.fullscreenElement")
    page.wait_for_selector('#cards [data-act="phone"]')
    ctx.close()
    assert not errors


_FAKE_DISPLAY_MODE = """(() => {
  const real = window.matchMedia.bind(window), ls = new Set(), mql = { matches: false, media: '(display-mode: fullscreen)',
    addEventListener: (t, f) => ls.add(f), removeEventListener: (t, f) => ls.delete(f) };
  window.matchMedia = q => (/display-mode:\\s*fullscreen/.test(q) ? mql : real(q));
  window.__setWindowFullscreen = v => { mql.matches = v; ls.forEach(f => f({ matches: v })); };
})()"""


def test_home_open_on_phone_hides_when_the_browser_window_is_full_screen(browser, site):
    """F11: document.fullscreenElement stays null, only (display-mode: fullscreen) is true (#512)."""
    page, ctx, errors, _ = _lan_page(browser, site, "cooks.html?fixture=1", key="s3cret")
    page.add_init_script(_FAKE_DISPLAY_MODE)
    page.reload()
    _open_phone_panel(page)
    page.evaluate("window.__setWindowFullscreen(true)")
    page.wait_for_function("document.querySelectorAll('#cards .rc-qr-panel, #cards [data-act=phone]').length === 0")
    assert page.evaluate("document.fullscreenElement") is None
    page.evaluate("window.__setWindowFullscreen(false)")
    page.wait_for_selector('#cards [data-act="phone"]')
    ctx.close()
    assert not errors


def test_the_key_in_the_address_fragment_is_saved_and_removed_and_the_query_key_still_works(browser, site):
    for tail in ("#key=frag-key", "&key=query-key"):
        page = browser.new_page()
        page.goto(f"{site}/phone.html?fixture=1&cook=2026-12-24_1340_xmas{tail}")
        _ready(page, settle=False)
        assert page.evaluate("sessionStorage.getItem('roastKey')") == tail.split("=")[1]
        assert page.evaluate("location.hash + location.search") == "?fixture=1&cook=2026-12-24_1340_xmas"
        page.close()
    page = browser.new_page()   # another fragment, such as a page anchor, is left alone
    page.goto(f"{site}/phone.html?fixture=1#top")
    _ready(page, settle=False)
    assert page.evaluate("location.hash") == "#top"
    page.close()


def _live_phone(browser, site, *, can_control=True, close_code=None, cook="tri-tip"):
    """The phone page against a pretend server: it gets the fixture's state, or the socket closes with `close_code`."""
    page = browser.new_page(viewport={"width": 390, "height": 844})
    state = json.loads((ROOT / "web" / "fixtures" / "state.json").read_text(encoding="utf-8"))
    state["can_control"] = can_control

    def server(ws):
        if close_code:
            ws.close(code=close_code, reason="")
        else:
            ws.send(json.dumps({"type": "snapshot", "state": state}))
    page.route_web_socket("**/ws*", server)
    page.route("**/api/overview", lambda r: r.fulfill(json={"cooks": [], "probes": [], "resumable": [], "can_control": can_control, "now": state["now"], "mode": "live"}))
    page.goto(f"{site}/phone.html?cook={cook}")
    return page


def test_phone_says_view_only_when_there_is_no_key(browser, site):
    page = _live_phone(browser, site, can_control=False)
    page.wait_for_function("document.querySelector('#count').textContent !== '-:--:--'")
    note = page.locator("#access")
    assert note.is_visible() and note.inner_text() == "View only. For control, scan the Open on phone code on Home."
    page.close()
    page = _live_phone(browser, site, can_control=True)
    page.wait_for_function("document.querySelector('#count').textContent !== '-:--:--'")
    assert page.locator("#access").is_hidden()
    page.close()


@pytest.mark.parametrize("page_name,box", [("phone.html", "#access"), ("index.html", "#nocook")])
def test_a_page_says_when_the_cook_in_its_address_is_not_found(browser, site, page_name, box):
    page = browser.new_page(viewport={"width": 390, "height": 844})
    page.route_web_socket("**/ws*", lambda ws: ws.close(code=4404, reason=""))
    page.route("**/api/overview", lambda r: r.fulfill(json={"cooks": [], "probes": [], "resumable": [], "can_control": False, "now": "2026-01-01T00:00:00Z", "mode": "live"}))
    page.goto(f"{site}/{page_name}?cook=nope")
    page.wait_for_function(f"document.querySelector('{box}').textContent.includes('Cook not found')")
    assert page.url.split("?")[0].endswith(page_name)   # it stayed, instead of going to the overview
    assert page.locator(f"{box} a", has_text="Open all cooks").get_attribute("href") == "/cooks.html"
    page.close()


def test_a_control_link_opened_in_a_tab_already_on_the_phone_page_takes_effect(browser, site):
    page = browser.new_page()
    page.goto(f"{site}/phone.html?fixture=1&cook=2026-12-24_1340_xmas")
    _ready(page, settle=False)
    assert page.evaluate("sessionStorage.getItem('roastKey')") is None
    with page.expect_navigation():   # only the fragment changes, as when a scanned code opens in the same tab
        page.evaluate("location.hash = '#key=frag-key'")
    _ready(page, settle=False)
    assert page.evaluate("sessionStorage.getItem('roastKey')") == "frag-key"
    assert page.evaluate("location.hash + location.search") == "?fixture=1&cook=2026-12-24_1340_xmas"   # the key is out of the address bar
    page.close()


def test_a_phone_page_left_open_when_its_cook_is_closed_stops_looking_live(browser, site):
    page = browser.new_page(viewport={"width": 390, "height": 844})
    state = json.loads((ROOT / "web" / "fixtures" / "state.json").read_text(encoding="utf-8"))
    state["can_control"] = True
    socks = []

    def server(ws):
        socks.append(ws)
        ws.send(json.dumps({"type": "snapshot", "state": state}))
    page.route_web_socket("**/ws*", server)
    page.route("**/api/overview", lambda r: r.fulfill(json={"cooks": [], "probes": [], "resumable": [], "can_control": True, "now": state["now"], "mode": "live"}))
    page.goto(f"{site}/phone.html?cook=tri-tip")
    page.wait_for_function("document.querySelector('#count').textContent !== '-:--:--'")
    page.evaluate("""Promise.all([import('/js/banners.js'), import('/js/alerts.js')]).then(([b, a]) => {
      b.showBanner({ id: 'alarm', level: 'alarm', text: 'Pull roast now', actions: [{ label: 'SILENCE', run: a.silence }] });
      b.showBanner({ id: 'notice-1', level: 'warn', text: 'Oven is cool', actions: [] });
    })""")
    page.wait_for_selector(".banner-alarm")
    assert "Live · control enabled" in page.inner_text("#foot") and page.locator("#plan").is_visible() and page.locator("#live").is_visible()
    socks[0].close(code=4404, reason="")   # the cook is closed from Home while this page is open
    page.wait_for_function("document.querySelector('#access').textContent.includes('Cook not found')")
    assert page.locator(".banner").count() == 0   # the alarm banner and the warning are gone (silence() also ends the sound)
    assert page.locator("#main").is_hidden() and page.locator("#plan").is_hidden() and page.locator("#live").is_hidden()
    assert page.inner_text("#foot").strip() == "" and page.inner_text("#chip").strip() == "" and page.inner_text("#cookName").strip() == "" or page.locator("#cookName").is_hidden()
    assert "Live" not in page.inner_text("body")
    page.close()


@pytest.mark.parametrize("page_name", ["phone.html", "index.html"])
def test_closing_one_cook_leaves_another_cooks_alarm_up_on_the_page(browser, site, page_name):
    page = browser.new_page(viewport={"width": 390, "height": 844})
    state = json.loads((ROOT / "web" / "fixtures" / "state.json").read_text(encoding="utf-8"))
    state["can_control"] = True
    socks = []

    def server(ws):
        socks.append(ws)
        ws.send(json.dumps({"type": "snapshot", "state": state}))
    page.route_web_socket("**/ws*", server)
    page.route("**/api/overview", lambda r: r.fulfill(json={"cooks": [], "probes": [], "resumable": [], "can_control": True, "now": state["now"], "mode": "live"}))
    page.goto(f"{site}/{page_name}?cook=tri-tip")
    page.wait_for_function("document.querySelector('.app, #main') !== null")
    page.wait_for_timeout(500)
    now = page.evaluate("new Date().toISOString()")
    for cook, text in (("tri-tip", "Pull the tri-tip now"), ("ribs", "Pull the ribs now")):
        socks[0].send(json.dumps({"type": "notice", "id": "n-" + cook, "level": "alarm", "text": text, "cook_id": cook, "t": now}))
    page.wait_for_function("document.querySelectorAll('.banner-alarm').length === 2")
    socks[0].close(code=4404, reason="")   # cook A is closed from Home while this page is open
    page.wait_for_function("document.querySelectorAll('.banner-alarm').length === 1")
    assert "ribs" in page.locator(".banner-alarm").inner_text()   # B's alarm stays, and so does its sound
    page.close()


# ---------------------------------------------------------------- the completed-cook screen (#206)
LOSS_WORDS = re.compile(r"\b(miss(ed|es)?|fail(ed|ure|s)?|lost|loss|worse|wrong|penalt\w*|late|early|behind|only|unfortunately)\b", re.I)


def _results_fixture(browser, site, mutate=None, w=1280, h=900, settings=None, reduce=False, motion=None):
    """done.html on the fixture cook, after `mutate(debrief)` has changed the debrief the page reads."""
    ctx = browser.new_context(viewport={"width": w, "height": h}, timezone_id="America/Los_Angeles", reduced_motion="reduce" if reduce else "no-preference")
    page = ctx.new_page()
    problems: list[str] = []
    page.on("pageerror", lambda e: problems.append(str(e)))
    if settings:
        page.add_init_script(f"localStorage.setItem('rc-settings', {json.dumps(json.dumps(settings))})")
    if motion:
        page.add_init_script(f"localStorage.setItem('rc-motion', '{motion}')")

    def serve(route):
        j = json.loads((ROOT / "web/fixtures/debrief.json").read_text())
        for d in j["debriefs"].values():
            if mutate:
                mutate(d)
        route.fulfill(json=j)
    page.route("**/fixtures/debrief.json", serve)
    page.goto(f"{site}/done.html?fixture=1&cook=20261126-1410-simulated-roast")   # the first finished cook in the fixture is now a real-looking one
    _ready(page, settle=False)
    return page, problems


def test_results_page_shows_the_result_the_stats_and_the_accomplishments(browser, site):
    page, problems = _results_fixture(browser, site)
    text = page.text_content("#doneRoot")
    for want in ("Cook complete", "Served at 6:01 PM, 43 min before the 6:45 PM dinner target", "Target 118°F", "133°F", "3,044", "117 min",
                 "Low roast", "Steady Month", "Pork Rib Roast Campaign Medal", "2 more counted cooks to Roast Officer"):
        assert want in text, want
    assert page.locator("h1#doneT").evaluate("e => document.activeElement === e")   # a screen reader starts at the title
    assert page.get_by_role("link", name="Open the full debrief").get_attribute("href").startswith("/debrief.html?cook=")
    assert not LOSS_WORDS.search(text), LOSS_WORDS.search(text).group(0)
    assert not problems, problems
    page.context.close()


def test_results_say_what_is_missing_and_never_call_a_miss_a_loss(browser, site):
    def bare(d):
        d["pull"].update(t=None, reached=None, why="No pull was logged.")
        d["dinner"].update(t="2026-11-26T19:25:00-08:00", late_min=40.0)
        d["accuracy"].update(error_min=31.0, in_window=False)
        d["oven"].update(longest_hold=None, hold_why="No set point had settled oven readings.")
        d["temps"]["probes"] = []
        d["temps"]["why"] = "No probe readings after the pull."
        d["readings_received"] = None
    page, _ = _results_fixture(browser, site, bare)
    text = page.text_content("#doneRoot")
    assert "No pull was logged." in text and "No set point had settled oven readings." in text and "No probe readings after the pull." in text
    assert "40 min after the 6:45 PM dinner target" in text and "outside the 80% window" in text
    assert not LOSS_WORDS.search(text), LOSS_WORDS.search(text).group(0)
    page.context.close()


@pytest.mark.parametrize("reached", [False, None], ids=["below it", "not confirmed"])
def test_results_do_not_celebrate_a_cook_that_is_not_safe_yet(browser, site, reached):
    def chicken(d):
        d["temps"].update(safe_temp_f=165.0, reached_safe=reached, safe_why="The coolest probe peaked at 150°F.")
    page, _ = _results_fixture(browser, site, chicken)
    text = page.text_content("#doneRoot")
    assert ("NOT SAFE YET" if reached is False else "Safe temperature not confirmed") in text
    assert "165°F or higher" in text and "thermometer you trust" in text
    assert "Cook complete" not in text and "Steady Month" not in text and page.locator("#doneSound").count() == 0
    page.context.close()


@pytest.mark.parametrize("field,reached,line", [
    ("one", True, "Only one spot was checked."), ("maybe", True, "Only one spot may have been checked."), (None, True, None),
    ("absent", True, None), ("one", False, None), ("one", None, None)])
def test_results_say_if_only_one_spot_of_a_bird_was_checked(browser, site, field, reached, line):   # #647
    def chicken(d):
        d["temps"].update(safe_temp_f=165.0, reached_safe=reached, one_spot=field)
        if field == "absent":   # an older server
            del d["temps"]["one_spot"]
    page, problems = _results_fixture(browser, site, chicken, w=390, h=844)
    text = page.text_content("#doneRoot")
    assert ("Only one spot" in text) == (line is not None) and (line or "") in text
    assert (page.locator(".warnbox").count() == 0) == (reached is True)   # a plain line, not the warning box
    if reached:
        page.wait_for_selector("#doneAcc .earned")
        assert "Cook complete" in page.text_content("#doneRoot")
    assert not problems, problems
    page.context.close()


def test_results_motion_is_staged_but_the_finished_page_is_there_when_motion_is_reduced(browser, site):
    page, _ = _results_fixture(browser, site)
    assert page.locator(".tile").first.evaluate("e => getComputedStyle(e).animationName") != "none"
    page.context.close()
    for page, _ in (_results_fixture(browser, site, reduce=True), _results_fixture(browser, site, motion="reduce")):   # the device setting, and Settings > Comfort
        assert page.locator(".tile").first.evaluate("e => getComputedStyle(e).animationName") == "none"
        assert page.locator(".award").first.evaluate("e => getComputedStyle(e).animationName") == "none"
        assert page.locator(".cnt").first.inner_text() == "3,044" and page.locator(".vh", has_text="3,044").count() == 0   # no count-up, no second copy
        page.context.close()


def test_the_count_up_leaves_one_copy_of_each_figure(browser, site):
    page, _ = _results_fixture(browser, site)
    page.wait_for_function("document.querySelectorAll('.cnt[aria-hidden]').length === 0", timeout=5000)
    assert page.locator(".cnt").first.inner_text() == "3,044" and page.locator("#doneRoot .vh").count() == 0
    page.context.close()


@pytest.mark.parametrize("settings,played", [(None, True), ({"levels": {"complete": False}}, False), ({"volume": 0}, False)],
                         ids=["on", "switch off", "volume 0"])
def test_the_finish_sound_follows_the_sound_settings(browser, site, settings, played):
    page, _ = _results_fixture(browser, site, settings=settings)
    said = page.evaluate("import('/js/alerts.js').then(a => a.celebrate())")
    assert (said != "off") is played, said   # 'locked' until the first tap in a browser that has not allowed sound; 'off' when switched off
    assert (page.locator("#doneSound").count() == 1) is played
    page.context.close()


@pytest.mark.parametrize("w,h", [(390, 844), (1920, 1080)])
def test_results_fit_the_screen_in_every_theme(browser, site, w, h):
    for theme in ("night", "day", "contrast", "mission"):
        page, _ = _results_fixture(browser, site, w=w, h=h, settings=None)
        page.evaluate(f"document.documentElement.dataset.look = '{theme}'")
        assert page.evaluate("document.documentElement.scrollWidth") <= w + 1, theme
        assert page.locator("#doneRoot").bounding_box()["width"] <= w
        page.context.close()


def _open_results_from_the_banner(page):
    page.get_by_role("button", name="See the results").click()
    page.wait_for_selector(".results-screen[role=dialog] #doneT", timeout=10000)


def test_results_open_over_the_dashboard_close_with_escape_and_give_focus_back(browser, site):
    page, problems = _fixture_cook(browser, site, 1512, 860, lambda st: _done_chicken(st, unsafe=False))
    inert_before = page.evaluate("[...document.body.children].filter(c => c.inert).length")   # the closed drawer is inert already
    _open_results_from_the_banner(page)
    assert page.locator(".results-screen").get_attribute("aria-modal") == "true"
    assert page.evaluate("document.activeElement.id") == "doneT"
    assert page.evaluate("[...document.body.children].filter(c => c.inert).length") > 0   # the page behind cannot be reached
    page.wait_for_function("!document.querySelector('#doneAcc').textContent.includes('Loading')")
    assert "Steady Month" in page.text_content(".results-screen")
    page.keyboard.press("Escape")
    assert page.locator(".results-screen").count() == 0
    assert page.evaluate("[...document.body.children].filter(c => c.inert).length") == inert_before
    _open = page.evaluate("import('/js/done.js').then(m => m.openDone('x'))")   # and it opens again, and Close works too
    page.wait_for_selector(".results-screen #doneT")
    page.get_by_role("dialog").get_by_role("button", name="Close").click()
    assert page.locator(".results-screen").count() == 0
    assert not problems, problems
    page.close()


def test_an_alarm_stays_above_the_results(browser, site):
    page, _ = _fixture_cook(browser, site, 1512, 860, lambda st: _done_chicken(st, unsafe=False))
    _open_results_from_the_banner(page)
    page.evaluate("import('/js/banners.js').then(b => b.showBanner({ id: 'a', level: 'alarm', title: 'Alarm', text: 'Check the probe.', sticky: true }))")
    page.wait_for_selector(".banner-alarm")
    box = page.locator(".banner-alarm").bounding_box()
    hit = page.evaluate("([x, y]) => !!document.elementFromPoint(x, y).closest('.banner-alarm')", [box["x"] + 20, box["y"] + box["height"] / 2])
    assert hit, "the alarm is hidden behind the results"
    page.close()


_FEED = """async () => {
  const { initBanners } = await import('/js/banners.js');
  const { store } = await import('/js/state.js');
  sessionStorage.clear();
  let f;
  initBanners({ subscribe: g => { f = g; } }, { overlay: true });
  const base = JSON.parse(JSON.stringify(store.view.state));
  window.__feed = (phase, { unsafe = false, agoMin = 1, why = 'state', cook = base.cook_id, prediction } = {}) => {
    const st = JSON.parse(JSON.stringify(base)), now = Date.parse(base.now);
    st.phase = phase; st.profile.safe_temp_f = 165; st.cook_id = cook;
    st.events = st.events.filter(e => e.phase !== 'done');
    if (phase === 'done') st.events.push({ t: new Date(now - agoMin * 60000).toISOString(), phase: 'done', oven_setpoint_f: null, note: '' });
    st.prediction.notes = (unsafe ? [{ code: 'not-safe-yet', level: 'warn', unsafe: true, text: 'NOT SAFE YET: peak so far 150 F, needs 165 F.' }] : []).concat(st.prediction.notes.filter(n => !n.unsafe));
    st.prediction.safety = unsafe ? 'not_yet' : phase === 'done' ? 'reached' : 'unknown';
    if (prediction === null) st.prediction = null;
    f({ notices: [], state: st }, why);
  };
}"""


def _results_open(page):
    page.wait_for_selector(".results-screen[role=dialog] #doneT", timeout=10000)


def _results_closed(page):
    page.wait_for_function("!document.querySelector('.results-screen')", timeout=10000)


def test_results_that_are_open_do_not_hide_the_not_safe_warning_when_the_cook_turns_unsafe(browser, site):
    page, problems = _open(browser, site, "index.html", 1512, 860)
    page.evaluate(_FEED)
    page.evaluate("__feed('low_roast'); __feed('done')")
    _results_open(page)
    page.evaluate("__feed('done', { unsafe: true })")   # done and safe, then the note turns NOT SAFE
    _results_closed(page)
    assert "not safe yet" in page.inner_text(".banners").lower()
    assert not problems, problems
    page.close()


def _hold(page, pattern):
    """Requests for `pattern` wait until `release()`, which can also fail them; `asked()` returns once there is one."""
    held = []
    page.route(pattern, held.append)

    def asked():
        for _ in range(200):
            if held:
                return
            page.wait_for_timeout(50)
        raise AssertionError(f"nothing asked for {pattern}")

    def release(fail=False):
        for r in held:
            r.abort() if fail else r.continue_()
        page.unroute(pattern)
    return asked, release


def _banner(page, level):
    page.wait_for_selector(f".banner-{level}", timeout=10000)
    assert page.locator(".banner").count() == 1, page.inner_text(".banners")
    return page.inner_text(f".banner-{level}").lower()


def test_the_not_safe_warning_ends_when_the_cook_is_safe_again_and_comes_back_when_it_is_not(browser, site):
    page, problems = _open(browser, site, "index.html", 1512, 860)
    page.evaluate(_FEED)
    page.evaluate("__feed('low_roast'); __feed('done')")
    _results_open(page)
    for _ in range(2):
        page.evaluate("__feed('done', { unsafe: true })")
        _results_closed(page)
        assert "not safe yet" in _banner(page, "warn")
        page.evaluate("__feed('done')")   # a hand check cleared it (#556)
        assert "cook complete" in _banner(page, "complete")
    _open_results_from_the_banner(page)
    page.evaluate("__feed('done', { unsafe: true, agoMin: 9 * 60 })")   # results left open for hours still give way to the warning
    _results_closed(page)
    assert "not safe yet" in _banner(page, "warn")
    page.evaluate("__feed('done', { agoMin: 9 * 60 })")
    assert "cook complete" in _banner(page, "complete")
    _open_results_from_the_banner(page)
    page.keyboard.press("Escape")
    page.evaluate("__feed('done')")
    assert page.locator(".banner").count() == 0   # opened and closed while it stayed safe: nothing more to say
    assert not problems, problems
    page.close()


def test_a_dismissed_not_safe_warning_stays_away_until_the_cook_was_safe_in_between(browser, site):
    page, problems = _open(browser, site, "index.html", 1512, 860)
    page.evaluate(_FEED)
    page.evaluate("__feed('done')")
    page.locator(".banners").get_by_role("button", name="Dismiss").click()   # "Cook complete" dismissed: that must not hide the warning
    page.evaluate("__feed('done'); __feed('done', { unsafe: true })")
    assert "not safe yet" in _banner(page, "warn")
    page.locator(".banners").get_by_role("button", name="Dismiss").click()
    page.evaluate("__feed('done', { unsafe: true }); __feed('done', { prediction: null }); __feed('done', { unsafe: true })")
    assert page.locator(".banner").count() == 0
    page.evaluate("__feed('done')")
    assert "cook complete" in _banner(page, "complete")
    page.evaluate("__feed('done', { unsafe: true })")
    assert "not safe yet" in _banner(page, "warn")
    page.evaluate("__feed('done', { prediction: null })")   # a restarted server has no forecast yet: that does not make the food safe
    assert "not safe yet" in _banner(page, "warn")
    assert not problems, problems
    page.close()


@pytest.mark.parametrize("by_hand", [False, True], ids=["on its own", "from the button"])
@pytest.mark.parametrize("held", ["**/js/done.js", "**/fixtures/debrief.json"], ids=["script", "debrief"])
@pytest.mark.parametrize("change", ["unsafe", "undone", "other cook", "gone"])
def test_results_do_not_open_for_a_cook_that_changed_while_they_loaded(browser, site, change, held, by_hand):
    page, problems = _open(browser, site, "index.html", 1512, 860)
    page.evaluate(_FEED)
    asked, release = _hold(page, held)
    if by_hand:
        page.evaluate("__feed('done')")
        page.get_by_role("button", name="See the results").click()
    else:
        page.evaluate("__feed('low_roast'); __feed('done')")
    asked()
    page.evaluate({"unsafe": "__feed('done', { unsafe: true })", "undone": "__feed('low_roast')",
                   "other cook": "__feed('low_roast', { cook: 'another' })",
                   "gone": "__feed('done', { why: 'missing' })"}[change])
    release()   # only now does the script or the debrief arrive (#557)
    page.wait_for_timeout(500)
    assert page.locator(".results-screen").count() == 0
    if change == "unsafe":
        assert "not safe yet" in _banner(page, "warn")
    else:
        assert page.locator(".banner").count() == 0
    page.evaluate("__feed('done')")   # safe, done, or back on the page: there is a way to the results
    if change != "undone":
        assert "cook complete" in _banner(page, "complete")
        _open_results_from_the_banner(page)
    _results_open(page)
    assert not problems, problems
    page.close()


def test_open_results_close_when_the_page_moves_to_another_cook(browser, site):
    page, problems = _open(browser, site, "index.html", 1512, 860)
    page.evaluate(_FEED)
    page.evaluate("__feed('low_roast'); __feed('done')")
    _results_open(page)
    page.evaluate("__feed('done', { cook: 'another', unsafe: true })")
    _results_closed(page)
    assert "not safe yet" in _banner(page, "warn")
    assert not problems, problems
    page.close()


def test_an_old_cook_that_was_never_safe_here_is_not_news_when_its_first_forecast_arrives(browser, site):
    page, problems = _open(browser, site, "index.html", 1512, 860)
    page.evaluate(_FEED)
    page.evaluate("__feed('done', { agoMin: 9 * 60, prediction: null }); __feed('done', { agoMin: 9 * 60, unsafe: true })")
    assert page.locator(".banner").count() == 0
    page.evaluate("__feed('done', { agoMin: 9 * 60 }); __feed('done', { agoMin: 9 * 60, prediction: null }); __feed('done', { agoMin: 9 * 60, unsafe: true })")
    assert "not safe yet" in _banner(page, "warn")   # it was safe on this screen, and is not any more
    assert not problems, problems
    page.close()


@pytest.mark.parametrize("unsafe", [False, True], ids=["safe", "not safe"])
def test_results_that_cannot_load_leave_the_banner_that_fits_the_cook(browser, site, unsafe):
    page, _ = _open(browser, site, "index.html", 1512, 860)
    page.evaluate(_FEED)
    asked, release = _hold(page, "**/js/done.js")
    page.evaluate("__feed('low_roast'); __feed('done')")
    asked()
    if unsafe:
        page.evaluate("__feed('done', { unsafe: true })")
    release(fail=True)
    page.wait_for_timeout(500)
    assert ("not safe yet" if unsafe else "cook complete") in _banner(page, "warn" if unsafe else "complete")
    assert page.locator(".results-screen").count() == 0
    page.close()


def test_a_cook_that_is_undone_and_done_again_while_not_safe_gets_the_warning(browser, site):
    page, problems = _open(browser, site, "index.html", 1512, 860)
    page.evaluate(_FEED)
    page.evaluate("__feed('low_roast'); __feed('done')")
    _results_open(page)
    page.evaluate("__feed('low_roast')")   # undone on another screen: the results close with it
    _results_closed(page)
    page.evaluate("__feed('done', { unsafe: true })")
    page.wait_for_selector(".banner-warn")
    assert "not safe yet" in page.inner_text(".banner-warn").lower() and page.locator(".results-screen").count() == 0
    assert not problems, problems
    page.close()


def test_a_cook_that_is_undone_and_done_again_safe_opens_the_results_again(browser, site):
    page, problems = _open(browser, site, "index.html", 1512, 860)
    page.evaluate(_FEED)
    page.evaluate("__feed('low_roast'); __feed('done')")
    _results_open(page)
    page.keyboard.press("Escape")
    page.evaluate("__feed('low_roast'); __feed('done')")
    _results_open(page)
    assert page.locator(".banner-complete").count() == 0
    assert not problems, problems
    page.close()


def test_a_cook_that_finished_hours_ago_does_not_open_the_results_when_a_snapshot_arrives(browser, site):
    page, problems = _open(browser, site, "index.html", 1512, 860)
    page.evaluate(_FEED)
    page.evaluate("__feed('low_roast'); __feed('done', { agoMin: 9 * 60, why: 'snapshot' })")   # a laptop that slept through "done"
    page.wait_for_timeout(500)
    assert page.locator(".results-screen").count() == 0 and page.locator(".banner-complete").count() == 0
    page.evaluate("__feed('low_roast'); __feed('done', { agoMin: 2, why: 'snapshot' })")   # a recent one still does
    _results_open(page)
    assert not problems, problems
    page.close()


def test_on_the_phone_an_alarm_over_the_results_can_be_silenced(browser, site):
    page, problems = _open(browser, site, "phone.html", 390, 844)
    page.evaluate(_FEED)
    page.evaluate("__feed('low_roast'); __feed('done')")
    _results_open(page)
    page.evaluate("""import('/js/banners.js').then(b => b.showBanner({ id: 'a', level: 'alarm', title: 'Alarm', text: 'Check the probe.', sticky: true,
      actions: [{ label: 'SILENCE', run: () => { window.__silenced = true; } }] }))""")
    page.wait_for_selector(".banner-alarm")
    box = page.locator(".banner-alarm").bounding_box()
    assert page.evaluate("([x, y]) => !!document.elementFromPoint(x, y).closest('.banner-alarm')", [box["x"] + 20, box["y"] + box["height"] / 2]), \
        "the alarm is hidden behind the results"
    page.get_by_role("button", name="SILENCE").click(timeout=3000)
    assert page.evaluate("window.__silenced") is True
    page.keyboard.press("Escape")
    _results_closed(page)
    assert page.evaluate("document.querySelector('.banners').parentElement.className").startswith("ph")   # the banners went home
    assert not problems, problems
    page.close()


def _finish(post, cook, ago_in=240, ago_pull=60):
    now = datetime.now().astimezone()
    for name, ago in (("in", ago_in), ("pull", ago_pull)):
        assert post(f"/api/cooks/{cook}/command", {"cmd": name, "args": {}, "t": (now - timedelta(minutes=ago)).isoformat()})["ok"]


def test_marking_a_cook_done_opens_the_results_and_they_stay_reachable(browser, live):
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": []})["cook_id"]
    _finish(post, a)
    page, problems = _live_page(browser)
    page.goto(f"{base}/?cook={a}&key={LIVE_KEY}")
    _until(page, "import('/js/state.js').then(s => s.store.view.conn === 'live')", "the page did not connect", timeout=60)
    assert page.locator(".results-screen").count() == 0
    assert post(f"/api/cooks/{a}/command", {"cmd": "done", "args": {}})["ok"]
    page.wait_for_selector(".results-screen[role=dialog] #doneT", timeout=20000)
    page.wait_for_function("!document.querySelector('#doneAcc').textContent.includes('Loading')")
    text = page.text_content(".results-screen")
    assert "Cook complete" in text and "Served at" in text and "Pulled" in text and "Accomplishments" in text
    assert "No new awards" in text or "not counted" in text or page.locator(".award").count()
    assert page.locator(".banner-complete").count() == 0   # the dialog took the banner's place, once
    page.keyboard.press("Escape")
    assert page.locator(".results-screen").count() == 0
    # Home and the debrief still lead back to it
    page.goto(f"{base}/cooks.html?key={LIVE_KEY}")
    page.get_by_role("link", name=re.compile("Results for")).click()
    page.wait_for_selector("#doneRoot h1#doneT")
    assert "Served at" in page.text_content("#doneRoot")
    page.goto(f"{base}/debrief.html?cook={a}&key={LIVE_KEY}")
    page.get_by_role("link", name="Results screen").click()
    page.wait_for_selector("#doneRoot h1#doneT")
    assert not problems, problems
    page.close()


def test_a_cook_that_was_already_done_does_not_open_the_results_by_itself(browser, live):
    base, hub, post = live
    a = post("/api/cook", {**RIB, "probes": []})["cook_id"]
    _finish(post, a)
    assert post(f"/api/cooks/{a}/command", {"cmd": "done", "args": {}})["ok"]
    page, _ = _live_page(browser)
    page.goto(f"{base}/?cook={a}&key={LIVE_KEY}")
    page.wait_for_selector(".banner-complete", timeout=20000)
    assert page.locator(".results-screen").count() == 0
    page.get_by_role("button", name="See the results").click()
    page.wait_for_selector(".results-screen #doneT")


# ---------------------------------------------------------------- shared text blocks: empty note, lede, section title (#420)
TEXT_BLOCK_CSS = """(sel) => [...document.querySelectorAll(sel)].map(e => { const c = getComputedStyle(e);
  return [c.color, c.marginTop, c.marginBottom, c.maxWidth, c.fontSize, c.fontWeight, c.borderTopStyle, c.borderTopLeftRadius, c.paddingTop, c.paddingLeft].join('|'); })"""


def _text_blocks(page, sel):
    """The computed look of every element matching `sel`, found in the page (so one added later is checked too)."""
    return page.evaluate(TEXT_BLOCK_CSS, sel)


@pytest.mark.parametrize("page_name", ["faq.html", "notifications.html", "probes.html", "record.html"])
def test_every_lede_is_the_shared_lede(browser, site, page_name):   # #420
    page, problems = _open(browser, site, page_name, 1280, 900)
    assert not page.locator("main > .lede").count(), "a page lede that is not .rc-lede"
    looks = _text_blocks(page, ".rc-lede")
    assert looks, "no .rc-lede on the page"
    ink2 = page.evaluate("getComputedStyle(document.body).getPropertyValue('--ink2').trim()")
    assert ink2
    for look in looks:
        color, mt, mb, maxw, fs, fw, *_ = look.split("|")
        assert (mt, mb, fs, fw) == ("0px", "10px", "16px", "400"), look
        assert maxw != "none" and color == page.evaluate("(() => { const p = document.createElement('p'); p.style.color = 'var(--ink2)'; document.body.append(p); const c = getComputedStyle(p).color; p.remove(); return c; })()"), look
    page.close()
    assert not problems, problems


@pytest.mark.parametrize("page_name", ["debrief.html", "setup.html"])
def test_every_section_title_on_debrief_and_setup_is_the_shared_title(browser, site, page_name):   # #420
    page, problems = _open(browser, site, page_name, 1280, 900)
    page.wait_for_timeout(500)                                  # setup builds its Simulations heading after load
    bare = page.evaluate("[...document.querySelectorAll('h2:not(.rc-title)')].map(e => e.textContent.trim())")
    assert not bare, f"h2 without .rc-title: {bare}"
    looks = _text_blocks(page, "h2.rc-title")
    assert len(looks) >= 3, looks
    for look in looks:
        color, mt, mb, _, fs, fw, *_ = look.split("|")
        assert (mt, mb, fs, fw) == ("0px", "12px", "15px", "600"), look
    page.close()
    assert not problems, problems


def test_every_empty_note_is_the_shared_empty_note(browser, site):   # #420
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.route("**/api/**", lambda r: r.fulfill(json={"cooks": [], "app": [], "truncated": False}))
    page.goto(f"{site}/notifications.html")
    page.wait_for_selector("#cookList .rc-empty")
    assert not page.locator(".empty-note").count(), "the old .empty-note class is still used"
    looks = _text_blocks(page, ".rc-empty")
    assert looks
    for look in looks:
        _, mt, mb, _, _, _, bstyle, radius, pt, pl = look.split("|")
        assert (mt, mb, bstyle, radius, pt, pl) == ("0px", "0px", "dashed", "6px", "16px", "18px"), look
    page.close()


@pytest.mark.parametrize("page_name,fixture,change,box", [
    ("cooks.html", "debrief.json", {"cooks": []}, "#kitchen"),
    ("probes.html", "heard.json", {"radio": False}, "#ours"),
    ("record.html", "awards.json", {"counted_cooks": 0}, "#rank"),
])
def test_an_empty_note_has_the_dashed_box_on_each_page(browser, site, page_name, fixture, change, box):   # #420
    data = {**json.loads((ROOT / "web" / "fixtures" / fixture).read_text(encoding="utf-8")), **change}
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.route(f"**/fixtures/{fixture}", lambda r: r.fulfill(json=data))
    page.goto(f"{site}/{page_name}?fixture=1")
    page.wait_for_selector(f"{box} .rc-empty")
    look = _text_blocks(page, f"{box} .rc-empty")[0].split("|")
    page.close()
    assert look[1:3] + look[6:] == ["0px", "0px", "dashed", "6px", "16px", "18px"], look


def _pages_with_shared_header():
    """Every page in web/ that has a <header class="rc-header">, found by reading the files (#420)."""
    return sorted(p.name for p in (ROOT / "web").glob("*.html") if 'class="rc-header"' in p.read_text(encoding="utf-8"))


def test_every_shared_header_page_uses_the_component_and_no_private_copy(browser, site):   # #420
    pages = _pages_with_shared_header()
    assert {"cooks.html", "debrief.html", "setup.html", "settings.html"} <= set(pages), pages
    for name in pages:
        css = " ".join(re.findall(r'href="(css/[^"]+)"', (ROOT / "web" / name).read_text(encoding="utf-8")))
        assert css.count("css/components.css") == 1, name   # a second link after the page CSS would beat it
        assert css.index("css/components.css") < min(css.index(c) for c in ("css/cooks.css", "css/debrief.css", "css/setup.css") if c in css), name
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.goto(f"{site}/{name}?fixture=1")
        r = page.evaluate("""() => { const h = document.querySelector('header.rc-header'), l = h.querySelector(':scope > .rc-logo');
            const hs = getComputedStyle(h), ls = getComputedStyle(l), sv = getComputedStyle(l, '::before');
            return [hs.display, hs.paddingTop, hs.flexWrap, ls.fontSize, ls.fontWeight, sv.width, sv.height, document.querySelectorAll('.logo').length]; }""")
        assert r[:3] == ["flex", "14px", "wrap"] and r[3:7] == ["22px", "700", "30px", "30px"] and r[7] == 0, (name, r)
        page.close()
        phone = browser.new_page(viewport={"width": 390, "height": 800})
        phone.goto(f"{site}/{name}?fixture=1")
        size = phone.evaluate("() => getComputedStyle(document.querySelector('header.rc-header > .rc-logo')).fontSize")
        assert size == ("19px" if "css/cooks.css" in css else "22px"), (name, size)
        phone.close()


def test_every_page_logo_is_the_app_icon_from_one_rule(browser, site):   # the header logo is icons/favicon.svg, drawn by look.css
    shared = (ROOT / "web/css/look.css").read_text(encoding="utf-8")
    assert shared.count("url(../icons/favicon.svg)") == 1
    for p in (ROOT / "web").glob("*.html"):
        assert "lg-ring" not in p.read_text(encoding="utf-8"), p.name   # no page draws its own mark any more
    for name, sel in [(n, "header.rc-header .rc-logo") for n in _pages_with_shared_header()] + [("index.html", "h1.logo"), ("phone.html", "h1.brand")]:
        for theme in ("night", "day", "contrast", "mission"):
            ctx = browser.new_context(viewport={"width": 1280, "height": 800})
            ctx.add_init_script(f"localStorage.setItem('rc-theme', '{theme}')")
            page = ctx.new_page()
            page.goto(f"{site}/{name}?fixture=1")
            r = page.evaluate("""(sel) => { const l = document.querySelector(sel), b = getComputedStyle(l, '::before');
                return [b.backgroundImage, parseFloat(b.width), parseFloat(b.height), l.querySelectorAll('svg').length]; }""", sel)
            assert r[0].endswith('icons/favicon.svg")') and r[1] >= 24 and r[2] >= 24 and r[3] == 0, (name, theme, r)
            ctx.close()


# The base rules every page shares live in css/base.css (the button focus ring); this fails on a page that lost them (#420)
@pytest.mark.parametrize("page_name", ["index.html", "cooks.html", "debrief.html", "phone.html", "setup.html"])
def test_base_rules_reach_every_page(browser, site, page_name):
    page, problems = _open(browser, site, page_name, 1280, 900)
    if page_name == "debrief.html":   # its list has no button: a cook's debrief has
        page.locator("#cooks a").first.click()
        page.wait_for_selector("#debrief:not([hidden])")
    page.keyboard.press("Tab")   # keyboard use, so :focus-visible applies to a script focus
    got = page.evaluate("""() => {
      const b = [...document.querySelectorAll('button')].find(e => e.offsetParent && !e.disabled && !e.closest('[hidden],nav,.banner,.setpage,.seg,.rc-choice'));
      b.focus();
      const s = getComputedStyle(b);
      const probe = document.body.appendChild(document.createElement('i'));
      probe.style.color = 'var(--ink)';
      const ink = getComputedStyle(probe).color;   // the pages draw the ring in --ink; look.css's generic ring uses --rc-text-hi
      probe.remove();
      return {focus: b.matches(':focus-visible'), style: s.outlineStyle, width: s.outlineWidth, offset: s.outlineOffset, ring: s.outlineColor, ink};
    }""")
    page.close()
    assert not problems, "\n".join(problems)
    assert got.pop("ring") == got.pop("ink")
    assert got == {"focus": True, "style": "solid", "width": "2px", "offset": "2px"}


@pytest.mark.parametrize("phase,shown", [("low_roast", True), ("rest", False)])
def test_the_serving_temp_row_hides_once_the_roast_is_out(browser, site, phase, shown):
    """css/base.css: `hidden` wins over `.drawer .row{display:flex}`."""
    state = json.loads((ROOT / "web" / "fixtures" / "state.json").read_text(encoding="utf-8"))
    state["phase"] = phase
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.route("**/fixtures/state.json*", lambda r: r.fulfill(json=state))
    page.goto(f"{site}/index.html?fixture=1")
    _ready(page)
    page.click("#ctlBtn")
    page.wait_for_selector(".drawer.open")
    page.wait_for_timeout(400)
    assert page.locator("#svRow").is_visible() == shown
    page.close()


# ---------------------------------------------------------------- Results button on the dashboard and the phone page (#559)
def _done_state(unsafe=False, phase="done"):
    st = _state(phase=phase, profile={"safe_temp_f": 165.0})
    notes = [n for n in st["prediction"]["notes"] if not n["text"].startswith("NOT SAFE")]
    st["prediction"]["safety"] = "not_yet" if unsafe else "reached"
    st["prediction"]["notes"] = ([_note("NOT SAFE YET: peak so far 150 F, needs 165 F.", unsafe=True)] if unsafe else []) + notes
    return st


@pytest.mark.parametrize("page_name,w,h", [("index.html", 1512, 860), ("phone.html", 390, 844)])
def test_a_done_cook_has_a_results_button_that_opens_the_results(browser, site, page_name, w, h):
    page = _open_state(browser, site, page_name, w, h, _done_state(), "#resBtn:not([hidden])")
    assert page.locator("#resBtn").inner_text().strip().lower() == "results"
    page.click("#resBtn")
    _results_open(page)
    page.keyboard.press("Escape")
    _results_closed(page)
    assert page.locator("#resBtn").is_visible()   # the way back stays after they are closed
    page.close()


@pytest.mark.parametrize("page_name,w,h", [("index.html", 1512, 860), ("phone.html", 390, 844)])
@pytest.mark.parametrize("kind", ["not_safe", "not_done"])
def test_no_results_button_while_the_cook_is_not_safe_or_not_done(browser, site, page_name, w, h, kind):
    st = _done_state(unsafe=True) if kind == "not_safe" else _done_state(phase="low_roast")
    page = _open_state(browser, site, page_name, w, h, st, "#count")
    page.wait_for_timeout(500)
    assert not page.locator("#resBtn").is_visible()
    page.close()


_UNSAFE = ("st.prediction.safety = 'not_yet'; st.prediction.notes = [{code: 'not-safe-yet', level: 'warn', unsafe: true, "
           "text: 'NOT SAFE YET: peak so far 150 F, needs 165 F.'}].concat(st.prediction.notes)")


def _open_pushable(browser, site, page_name, w, h, state):
    """Like `_open_state`, with `_push` to send the page a state update, as the server's push does."""
    page = browser.new_page(viewport={"width": w, "height": h}, timezone_id="America/Los_Angeles")
    page.route("**/fixtures/state.json", lambda r: r.fulfill(json=state))

    def expose(route):   # the page has no door for a pushed state: this one is for the test only
        route.fulfill(response=route.fetch(), body=route.fetch().text() + "\nwindow.__handle = handle;\n")
    page.route("**/js/state.js", expose)
    page.goto(f"{site}/{page_name}?fixture=1")
    page.wait_for_function("document.querySelector('#count').textContent !== '-:--:--'")
    page.wait_for_selector("#resBtn:not([hidden])")
    return page


def _push(page, js: str) -> None:
    page.evaluate("""async js => {
        const { store } = await import('/js/state.js');
        const st = JSON.parse(JSON.stringify(store.view.state));
        new Function('st', js)(st);
        window.__handle({ type: 'state', state: st });
        await new Promise(drawn => requestAnimationFrame(drawn));
    }""", js)
    page.wait_for_timeout(150)


@pytest.mark.parametrize("page_name,w,h", [("index.html", 1512, 860), ("phone.html", 390, 844)])
def test_results_opened_from_the_button_close_when_the_cook_turns_unsafe(browser, site, page_name, w, h):
    page = _open_pushable(browser, site, page_name, w, h, _done_state())
    page.click("#resBtn")
    _results_open(page)
    _push(page, _UNSAFE)
    _results_closed(page)
    assert "not safe yet" in _banner(page, "warn")
    assert not page.locator("#resBtn").is_visible()
    page.close()


@pytest.mark.parametrize("page_name,w,h", [("index.html", 1512, 860), ("phone.html", 390, 844)])
def test_results_from_the_button_do_not_open_if_the_cook_turns_unsafe_while_they_load(browser, site, page_name, w, h):
    page = _open_pushable(browser, site, page_name, w, h, _done_state())
    asked, release = _hold(page, "**/js/done.js")
    page.click("#resBtn")
    asked()
    _push(page, _UNSAFE)
    release()
    page.wait_for_timeout(500)
    assert page.locator(".results-screen").count() == 0
    assert "not safe yet" in _banner(page, "warn")
    page.close()


@pytest.mark.parametrize("page_name,w,h", [("index.html", 1512, 860), ("phone.html", 390, 844)])
def test_no_results_button_until_the_first_forecast_of_a_done_cook(browser, site, page_name, w, h):
    st = _done_state()
    st["prediction"] = None   # a restarted server has no forecast yet: that says nothing about the food
    page = _open_state(browser, site, page_name, w, h, st, "#count")
    page.wait_for_timeout(500)
    assert not page.locator("#resBtn").is_visible()
    page.close()


@pytest.mark.parametrize("page_name,w,h", [("index.html", 1512, 860), ("phone.html", 390, 844)])
def test_the_results_button_takes_the_cook_complete_banner_away(browser, site, page_name, w, h):
    page = _open_pushable(browser, site, page_name, w, h, _done_state())
    _push(page, _UNSAFE)
    _push(page, "st.prediction.safety = 'reached'; st.prediction.notes = st.prediction.notes.filter(n => !/^NOT SAFE/i.test(n.text))")   # a hand check cleared it
    page.wait_for_selector(".banner-complete", timeout=10000)
    page.click("#resBtn")
    _results_open(page)
    assert page.locator(".banner-complete").count() == 0
    page.keyboard.press("Escape")
    _results_closed(page)
    assert page.locator(".banner-complete").count() == 0
    page.close()


# --- naming a heard probe on the Probes page (#114) ---

NAME_201 = "#others [data-jack*='201']"


def _name_dialog(page):
    page.click(NAME_201)
    page.wait_for_selector("#npDlg[open]")


@pytest.fixture
def live_no_probes(tmp_path):
    """A server whose probe list is still empty."""
    yield from _serve(tmp_path, {"version": 1, "probes": []})


def _hear_201(hub, temp_1_c=21.0, temp_2_c=4.0, dev=201):
    from datetime import datetime
    hub.radio._heard(json.dumps({"model": "Thermopro-TP12", "id": dev, "temperature_1_C": temp_1_c, "temperature_2_C": temp_2_c}),
                     datetime.now().astimezone(), None)


@pytest.mark.parametrize("w, h", [(1280, 900), (390, 844)])
def test_a_new_setup_names_its_first_probe_on_the_probes_page(browser, live_no_probes, w, h):
    base, hub, _ = live_no_probes
    page = browser.new_page(viewport={"width": w, "height": h})
    problems: list[str] = []
    page.on("pageerror", lambda e: problems.append(f"script error: {e}"))
    page.goto(f"{base}/probes.html?key={LIVE_KEY}")
    page.wait_for_selector("#setup:not([hidden])")
    assert "Switch on a transmitter" in page.inner_text("#setup") and page.locator("#ours").is_hidden()
    _hear_201(hub)
    page.wait_for_selector(NAME_201, timeout=8000)
    assert "name its probes" in page.inner_text("#setup")
    page.locator(NAME_201).first.focus()
    page.keyboard.press("Enter")
    page.wait_for_selector("#npDlg[open]")
    facts = page.inner_text("#npDlg .facts")
    assert "Thermopro-TP12" in facts and "201" in facts and "69.8°F" in facts
    assert page.evaluate("document.activeElement.id") == "npName" and page.locator("#npKind").is_hidden()
    page.keyboard.type("<b>Center</b>")
    assert page.is_disabled("#npSave")                       # not confirmed yet
    page.keyboard.press("Enter")
    assert hub.radio.roles() == {}
    page.check("#npMine")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth && document.querySelector('#npDlg').scrollWidth <= document.querySelector('#npDlg').clientWidth")
    page.click("#npSave")
    page.wait_for_selector("#npDlg:not([open])", state="attached")
    page.wait_for_selector("#ours .tx")
    assert "<b>Center</b> now reads probe 1 of id 201." in page.inner_text("#msg")
    assert "<b>Center</b>" in page.inner_text("#ours") and page.locator("#setup").is_hidden()
    assert hub.radio.labels() == {"tp08s-1": "<b>Center</b>"}
    assert page.locator("#ours [data-jack]").count() == 1    # probe 2 of the same transmitter is next
    page.wait_for_function("document.activeElement.id === 'msg'")
    page.close()
    assert not problems, "\n".join(problems)


def test_an_existing_name_moves_only_when_no_cook_holds_it(browser, live):
    base, hub, post = live
    post("/api/cook", {**RIB, "probes": ["rib-1", "rib-2", "air-a"]})
    _hear_201(hub)
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.goto(f"{base}/probes.html?key={LIVE_KEY}")
    page.wait_for_selector(NAME_201)
    _name_dialog(page)
    page.check("#npMine")
    page.fill("#npName", "Center")
    assert "new batteries" in page.inner_text("#npWhy") and page.is_disabled("#npSave")   # rib-1's own was never heard
    _hear_201(hub, dev=56)                                   # it is on the air too, so 201 is another one
    page.wait_for_function("!document.querySelector('#npWhy').textContent", timeout=8000)
    page.check("#npOld")
    assert page.evaluate("document.querySelector('#npPick option[value=rib-1]').disabled")
    page.select_option("#npPick", "loin-1")
    assert "stops reading probe 1 of id 57" in page.inner_text("#npEffect")
    page.check("#npMine")
    page.click("#npSave")
    page.wait_for_function("document.querySelector('#msg').textContent.includes('now reads probe 1 of id 201')")
    assert {a.probe_id: a.id for a in hub.radio.probe_map.assignments}["loin-1"] == "201"
    page.close()


def test_the_name_dialog_shows_the_servers_refusal_and_stays_open(browser, live):
    base, hub, _ = live
    _hear_201(hub)
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.goto(f"{base}/probes.html?key={LIVE_KEY}")
    page.wait_for_selector(NAME_201)
    _name_dialog(page)
    page.fill("#npName", "LOIN-1")
    page.check("#npMine")
    page.click("#npSave")
    page.wait_for_function("document.querySelector('#npErr').textContent.includes('already used')")
    assert page.locator("#npDlg[open]").count() == 1 and page.is_enabled("#npSave")
    page.close()


def test_naming_is_only_for_the_control_link(browser, live_no_probes):
    base, hub, _ = live_no_probes
    _hear_201(hub)
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.goto(f"{base}/probes.html")
    page.wait_for_selector("#setup:not([hidden])")
    assert "control link" in page.inner_text("#setup") and page.locator("[data-jack]").count() == 0
    page.close()


def test_the_name_button_keeps_the_focus_through_a_refresh_and_after_cancel(browser, site):
    first, second = _heard_fixture(), _heard_fixture()
    second["devices"][2]["unnamed"][0]["temp_f"] = 75.0
    page, problems, refresh = _probes_page_with_answers(browser, site, [first, second, first])
    page.focus(NAME_201)
    refresh()
    assert "75.0" in page.inner_text("#others")
    assert "201" in page.evaluate("document.activeElement.dataset.jack")
    _name_dialog(page)
    refresh()                                                # the button behind the dialog is replaced
    assert "68.4°F" in page.inner_text("#npNow")
    page.keyboard.press("Escape")
    page.wait_for_function("(document.activeElement.dataset.jack || '').includes('201')")
    page.close()
    assert not problems, "\n".join(problems)


def test_a_transmitter_that_goes_quiet_while_the_dialog_is_open_cannot_be_saved(browser, site):
    first, second = _heard_fixture(), _heard_fixture()
    second["devices"][2].update(seconds_since=200.0, status="lost")
    page, problems, refresh = _probes_page_with_answers(browser, site, [first, second])
    _name_dialog(page)
    page.fill("#npName", "Center")
    page.check("#npMine")
    assert page.is_enabled("#npSave")
    refresh()
    assert page.is_disabled("#npSave") and "gone quiet" in page.inner_text("#npWhy")
    page.keyboard.press("Escape")
    assert page.locator("[data-jack]").count() == 0          # lost ones and unplugged probes offer no button
    page.close()
    assert not problems, "\n".join(problems)


# ---------------------------------------------------------------- systems check on setup (#603)
def _syscheck(page):
    """{item: (state, text)} as the panel shows it."""
    page.wait_for_selector("#sysList li")
    return {n: (s, t) for n, s, t in page.eval_on_selector_all(
        "#sysList li", "els => els.map(li => [li.querySelector('b').textContent, li.className, li.querySelector('small').textContent])")}


def _setup_heard(browser, site, change=lambda fx: None, pick=("tp08s-1", "tp07s-1")):
    live = json.loads((ROOT / "web" / "fixtures" / "overview.json").read_text(encoding="utf-8")) | {"mode": "live"}
    page, problems = _heard_variant(browser, site, "setup.html", change, overview=live)
    page.wait_for_selector("#picker input[data-pick]")
    for pid in pick:
        page.check(f'#picker input[data-pick="{pid}"]')
    for pid in page.eval_on_selector_all("#picker input[data-pick]:checked", "els => els.map(e => e.dataset.pick)"):
        if pid not in pick:
            page.uncheck(f'#picker input[data-pick="{pid}"]')
    return page, problems


def _tx(fx, model):
    return next(d for d in fx["devices"] if d["model"] == model and d["ours"])


def _bluetooth(fx, **over):
    _tx(fx, "Thermopro-TP12").update(transport="ble", signal_scale="dbm", snr_db=None, **over)


def _unheard(fx, model):
    d = _tx(fx, model)
    fx["devices"].remove(d)
    d.update(status="not_heard", seconds_since=1e9)
    for k in ("first_heard", "last_heard", "snr_db", "signal_scale"):
        d.pop(k)
    for p in d["probes"]:
        p.update(temp_f=None, read_at=None)
    fx["unheard"] = [d]


def test_the_systems_check_lists_the_radio_and_each_selected_probe(browser, site):
    page, problems = _setup_heard(browser, site)
    got = _syscheck(page)                                                 # the ages keep counting, so only their words are checked
    assert list(got) == ["Radio", "Meat 1", "Oven air"] and {s for s, _ in got.values()} == {"ok"}, got
    assert got["Radio"][1] == "Running and receiving."
    assert re.fullmatch(r"86°F, read \d+s ago", got["Meat 1"][1]) and re.fullmatch(r"245°F, read \d+s ago", got["Oven air"][1])
    assert page.inner_text("#sysSum") == "Radio and probes OK"
    page.uncheck('#picker input[data-pick="tp07s-1"]')
    assert set(_syscheck(page)) == {"Radio", "Meat 1"}                    # it follows the picker at once
    page.check("#pk-none")                                                # a handheld thermometer: no false problems
    assert [s for s, _ in _syscheck(page).values()] == ["off"] and page.inner_text("#sysSum") == "No radio probes in use"
    page.uncheck("#pk-none")
    assert _syscheck(page)["Probes"][0] == "warn"
    page.close()
    assert not problems, "\n".join(problems)


def _radio_off(fx):
    fx.update(radio=False, running=False, devices=[])


def _quiet_before_a_cook(fx):   # the server says radio_silent only while a cook waits on its probes
    for d in fx["devices"]:
        d.update(status="lost", seconds_since=600.0)


@pytest.mark.parametrize("change, item, state, says", [
    (lambda fx: fx.update(running=False), "Radio", "warn", "rtl_433 is installed"),
    (lambda fx: fx.update(running=False) or fx["summary"].update(start_error="can't load probe map."), "Radio", "warn", "did not start: can't load probe map."),
    (lambda fx: fx["summary"].update(receiver_error="usb_open error -3", receiver_message="The USB receiver could not be opened."), "Radio", "warn", "could not be opened"),
    (lambda fx: fx["summary"].update(radio_silent=True), "Radio", "warn", "Check the USB receiver"),
    (_quiet_before_a_cook, "Radio", "warn", "Check the USB receiver"),
    (_quiet_before_a_cook, "Meat 1", "warn", "No reading for 10 min."),
    (lambda fx: fx.update(devices=[]), "Radio", "warn", "Nothing heard yet"),
    # without the control key: neighbors heard at some time do not prove that the radio receives now
    (lambda fx: (_quiet_before_a_cook(fx), fx.update(full=False), fx["summary"].update(others=3)), "Radio", "warn", "Check the USB receiver"),
    (lambda fx: (fx.update(devices=[], full=False), fx["summary"].update(others=3)), "Radio", "ok", "Running. None of your radio transmitters heard yet."),
    (_radio_off, "Radio and probes", "off", "without a radio"),
    (lambda fx: _unheard(fx, "Thermopro-TP12"), "Meat 1", "warn", "Check plug, distance, and batteries. No reading yet."),
    # unplugged: the transmitter is still heard, the probe's last number stays and goes old
    (lambda fx: _tx(fx, "Thermopro-TP12")["probes"][0].update(read_at="2026-12-24T16:01:57-08:00"), "Meat 1", "warn", "No reading for 10 min."),
    (lambda fx: _tx(fx, "Thermopro-TP11").update(snr_db=7.0), "Oven air", "warn", "Weak signal"),
    # one quiet spell of 90 s to 3 min is not a fault
    (lambda fx: _tx(fx, "Thermopro-TP11").update(status="weak", seconds_since=120.0), "Oven air", "ok", "read 2 min ago"),
    (lambda fx: (_unheard(fx, "Thermopro-TP12"), fx["unheard"][0].update(transport="ble")), "Meat 1", "warn", "Check power, distance, and TempPro app closed. No reading yet."),
    (lambda fx: (_unheard(fx, "Thermopro-TP12"), fx["unheard"][0].update(transport="ble", model="Combustion")), "Meat 1", "warn", "Check power and distance. No reading yet."),
])
def test_the_systems_check_says_what_needs_attention_and_never_blocks_start(browser, site, change, item, state, says):
    page, problems = _setup_heard(browser, site, change)
    got = _syscheck(page)
    assert got[item][0] == state and says in got[item][1], got
    n = sum(s == "warn" for s, _ in got.values())
    assert ("attention" in page.inner_text("#sysSum")) == bool(n)
    if item == "Radio" and state == "warn":                               # one cause, said once: the probes are not blamed too
        assert not any("batteries" in t for _, t in got.values()), got
    assert page.is_enabled("#startBtn")
    page.close()
    assert not problems, "\n".join(problems)


def test_the_systems_check_does_not_ask_for_a_usb_receiver_when_every_probe_uses_bluetooth(browser, site):
    def change(fx):
        _bluetooth(fx)
        fx["summary"].update(receiver_error="No supported devices found.", receiver_message="No USB receiver was found. Is it plugged in?")
    page, problems = _setup_heard(browser, site, change, pick=("tp08s-1",))
    got = _syscheck(page)
    assert got["Radio"][0] == "off" and got["Meat 1"][0] == "ok"
    page.check('#picker input[data-pick="tp07s-1"]')                      # a radio probe needs it
    assert _syscheck(page)["Radio"][0] == "warn"
    page.close()
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("over, says", [
    ({"running": False}, "Check the Bluetooth bridge, then restart the server."),
    ({"error": "exit code 1"}, "The bridge said: exit code 1"),          # the bridge itself keeps ending
])
def test_the_systems_check_names_the_bridge_when_only_bluetooth_is_used_and_it_is_down(browser, site, over, says):
    def change(fx):
        _unheard(fx, "Thermopro-TP12")
        fx["unheard"][0].update(transport="ble")
        fx["running"] = over.get("running", True)
        if "error" in over:
            fx["summary"].update(receiver_error=over["error"], receiver_message="rtl_433 keeps stopping right after it starts.")
    page, problems = _setup_heard(browser, site, change, pick=("tp08s-1",))
    got = _syscheck(page)
    assert got["Radio"][0] == "warn" and says in got["Radio"][1] and "rtl_433" not in got["Radio"][1], got
    page.close()
    assert not problems, "\n".join(problems)


def test_the_systems_check_finds_no_faults_in_the_two_cook_demo(browser, live):
    """The demo's simulated radio has probes with readings, but hears no transmitter."""
    from roastcmd.server.demo import SimRadio
    base, hub, _ = live
    radio, mode = hub.radio, hub.mode
    hub.radio, hub.mode = SimRadio({"rib-1": "meat", "air-a": "ambient"}, {}), "demo"
    hub.radio.start(hub._on_radio_reading)
    try:
        page, problems = _live_page(browser, 1280, 1000)
        page.goto(f"{base}/setup.html?key={LIVE_KEY}")
        page.wait_for_selector("#picker input[data-pick]")
        got = _syscheck(page)
        assert list(got) == ["Radio and probes"] and got["Radio and probes"][0] == "off" and "simulation" in got["Radio and probes"][1], got
        page.close()
    finally:
        hub.radio, hub.mode = radio, mode
    assert not problems, problems


def test_the_systems_check_can_run_again_and_says_when_it_cannot(browser, site):
    page, problems = _setup_heard(browser, site, _quiet_before_a_cook)
    assert _syscheck(page)["Meat 1"][0] == "warn"
    page.unroute("**/fixtures/heard.json")                                # the transmitters are switched on
    page.focus("#sysAgain")
    page.keyboard.press("Enter")
    page.wait_for_function("document.querySelector('#sysSum').textContent === 'Radio and probes OK'")
    page.wait_for_function("document.querySelector('#sysAgain').textContent === 'Check again'")
    assert page.evaluate("document.activeElement.id") == "sysAgain"
    page.route("**/fixtures/heard.json", lambda r: r.fulfill(status=500, body=""))
    page.click("#sysAgain")
    page.wait_for_function("document.querySelector('#sysList').textContent.includes('Could not load the radio status')")
    assert page.is_enabled("#startBtn")
    page.close()
    assert not problems, "\n".join(problems)


def test_the_systems_check_fits_a_phone(browser, site):
    page, problems = _open(browser, site, "setup.html", 390, 844)
    assert "Radio" in _syscheck(page)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()
    assert not problems, "\n".join(problems)


def test_the_systems_check_on_a_live_server_follows_a_probe_that_is_switched_on(browser, live_one_oven):
    base, hub, _ = live_one_oven
    page, problems = _live_page(browser, 1280, 1000)
    page.goto(f"{base}/setup.html?key={LIVE_KEY}")
    page.wait_for_function("document.querySelectorAll('#sysList li').length === 4")
    got = _syscheck(page)
    assert got["Radio"] == ("warn", "Switch on each transmitter. Nothing heard yet.")
    assert all(s == "warn" for s, _ in got.values())
    page.wait_for_function("!document.querySelector('#startBtn').disabled")
    from datetime import datetime

    from roastcmd.models import ProbeRole, Reading
    now, first = datetime.now().astimezone(), THREE["probes"][0]
    hub.radio._heard(json.dumps({"model": first["model"], "id": first["id"], "temperature_1_C": 4.0, "temperature_2_C": 4.0}), now, None)
    for pid in ("rib-1", "rib-2"):
        hub._on_radio_reading(Reading(now, pid, ProbeRole.MEAT, 39.2, "rtl_433"))
    page.click("#sysAgain")
    page.wait_for_function("document.querySelector('#sysSum').textContent === '1 item needs attention'")
    got = _syscheck(page)
    assert got["Radio"][0] == "ok" and [s for s, _ in got.values()].count("ok") == 3
    assert any("39°F" in t for _, t in got.values())
    page.close()
    assert not problems, problems


def test_the_systems_check_says_that_no_probe_has_a_name_yet(browser, live_no_probes):
    base, _, _ = live_no_probes
    page, problems = _live_page(browser, 1280, 1000)
    page.goto(f"{base}/setup.html?key={LIVE_KEY}")
    page.wait_for_function("document.querySelector('#sysList').textContent.includes('Name your probes')")
    assert not page.is_visible("#probeSec")
    page.close()
    assert not problems, problems


def test_a_past_cook_downloads_as_a_zip_without_its_crew(browser, live):
    import zipfile

    from roastcmd.models import CrewMember
    base, hub, post = live
    post("/api/cook", {**RIB, "probes": ["rib-1", "rib-2", "air-a"]})
    cid = hub.store.list_cooks()[0]
    hub.store.save_crew(cid, (CrewMember("Mike"),))
    page, problems = _live_page(browser)
    page.goto(f"{base}/debrief.html?cook={cid}&key={LIVE_KEY}")
    with page.expect_download() as got:
        page.get_by_role("button", name="Download cook").click()
    assert got.value.suggested_filename == f"cook-{cid}.zip" and LIVE_KEY not in got.value.url
    with zipfile.ZipFile(got.value.path()) as z:
        assert "crew" not in json.loads(z.read("roast.json"))
        assert "rtl433_raw.jsonl" not in z.namelist()
    page.wait_for_function("document.getElementById('exportMsg').textContent === 'Download started'")
    assert page.locator("#exportBtn").is_enabled()
    page.get_by_role("link", name="How to share this cook").click()
    page.wait_for_selector("#share-cook[open]")
    assert re.fullmatch(r"mailto:[\w.+-]+@[\w-]+(\.[\w-]+)+", page.get_attribute("#share-cook a[href^=mailto]", "href"))   # a real address
    page.close()
    assert not problems, problems


def test_an_export_waits_for_unsaved_changes(browser, live):
    """The zip holds only what is saved."""
    from roastcmd.models import Phase, PhaseEvent, Roast
    from roastcmd.profiles import plan_for
    base, hub, _ = live
    t = datetime.now(timezone.utc) - timedelta(hours=4)
    cid = hub.store.create(Roast(9, 9, 19, ribs=4, start_temp_f=38), plan_for(), t, "rib")
    for hours, phase in enumerate((Phase.LOW_ROAST, Phase.REST, Phase.DONE)):
        hub.store.append_event(cid, PhaseEvent(t + timedelta(hours=hours), phase))
    page, problems = _live_page(browser)
    page.goto(f"{base}/debrief.html?cook={cid}&key={LIVE_KEY}")
    said = "document.getElementById('exportMsg').textContent === "
    page.locator("#notes").fill("oven ran hot")
    page.locator("#noteAddBtn").click()
    page.locator("#noteText").fill("fan on")
    asked: list[str] = []
    page.on("request", lambda r: asked.append(r.url) if "/export" in r.url else None)
    page.get_by_role("button", name="Download cook").click()
    page.wait_for_function(said + "'Not downloaded: save changes to log and notes first'")
    assert not asked
    page.locator("#noteCancel").click()
    page.locator("#saveBtn").click()
    page.wait_for_function("document.getElementById('saveMsg').textContent === 'Saved'")
    with page.expect_download():
        page.get_by_role("button", name="Download cook").click()
    page.close()
    assert not problems, problems


def test_a_failed_export_says_why_and_view_only_has_no_export(browser, live):
    base, hub, post = live
    post("/api/cook", {**RIB, "probes": ["rib-1", "rib-2", "air-a"]})
    cid = hub.store.list_cooks()[0]
    page, problems = _live_page(browser)
    page.goto(f"{base}/debrief.html?cook={cid}")
    page.wait_for_selector("#debrief:not([hidden])")
    assert page.locator("#exportBox").is_hidden()
    page.goto(f"{base}/debrief.html?cook={cid}&key={LIVE_KEY}")
    page.route("**/export?*", lambda r: r.fulfill(status=413, json={"ok": False, "message": "this cook is too big to export"}))
    page.get_by_role("button", name="Download cook").click()
    page.wait_for_function("document.getElementById('exportMsg').textContent === 'Not downloaded: this cook is too big to export'")
    page.unroute("**/export?*")
    page.route("**/export?*", lambda r: r.abort())
    page.get_by_role("button", name="Download cook").click()
    page.wait_for_function("document.getElementById('exportMsg').textContent === 'Not downloaded: server unreachable'")
    assert page.locator("#exportBtn").is_enabled()
    page.close()
    assert not problems, problems




# ---------------------------------------------------------------- dinner too soon for any oven (#587)
def _clock_in(page, minutes: int) -> str:
    """HH:MM for `minutes` from now by the page's own clock (the fixture's, not the computer's): what the dinner box reads."""
    return page.evaluate("async m => { const { store } = await import('/js/state.js'); const d = new Date(store.view.now() + m * 60000); "
                         "return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0'); }", minutes)


def _hhmm(said: str, after: str) -> str:
    """The clock time (as the dinner box wants it) that follows `after` in a warning, e.g. '10:40 AM'."""
    m = re.search(re.escape(after) + r"(\d+):(\d\d) (AM|PM)", said)
    assert m, said
    h = int(m[1]) % 12 + (12 if m[3] == "PM" else 0)
    return f"{h:02d}:{m[2]}"


def _plus(hhmm: str, minutes: int) -> str:
    t = (int(hhmm[:2]) * 60 + int(hhmm[3:]) + minutes) % 1440
    return f"{t // 60:02d}:{t % 60:02d}"


def _dinner_page(browser, site, zone, at):
    """Setup in fixture mode with the computer's clock and time zone set to `zone` and `at` (UTC ISO): the line must go by
    the page's own clock, whatever the computer says."""
    page = browser.new_page(viewport={"width": 1280, "height": 900}, timezone_id=zone)
    problems: list[str] = []
    page.on("pageerror", lambda e: problems.append(f"script error: {e}"))
    page.clock.install(time=at)
    page.goto(_url(site, "setup.html"))
    _ready(page)
    return page, problems


@pytest.mark.parametrize("zone,at", [("UTC", "2026-12-31T00:15:00Z"), ("UTC", "2026-12-31T09:15:00Z"), ("Asia/Kolkata", "2026-12-31T19:15:00Z"), ("America/Los_Angeles", "2026-12-31T23:15:00Z")])
def test_setup_says_when_dinner_is_too_soon_for_every_oven(browser, site, zone, at):
    page, problems = _dinner_page(browser, site, zone, at)
    assert page.is_hidden("#dinnerWarn")
    page.click('#cold [data-v="0"]')
    page.fill("#dinner", _clock_in(page, 20))
    page.wait_for_function("!document.querySelector('#dinnerWarn').hidden")
    said = page.inner_text("#dinnerWarn")
    assert "too soon at any set point" in said and "oven setting" not in said, said
    assert re.search(r"Earliest dinner that works: \d+:\d\d [AP]M at \d+°F\.$", said), said
    # the time it names is on the box's 5 min step and works: typing it clears the line
    best = _hhmm(said, "Earliest dinner that works: ")
    assert int(best[3:]) % 5 == 0
    page.fill("#dinner", best)
    page.wait_for_function("document.querySelector('#dinnerWarn').hidden")
    page.fill("#dinner", _clock_in(page, 600))   # hours away: some oven makes it
    page.wait_for_function("document.querySelector('#dinnerWarn').hidden")
    page.fill("#dinner", "")
    assert page.is_hidden("#dinnerWarn")
    page.close()
    assert not problems, problems


def test_setup_dinner_line_goes_quiet_while_the_new_plan_is_on_its_way(browser, site):
    page, problems = _dinner_page(browser, site, "UTC", "2026-12-31T04:15:00Z")
    page.fill("#dinner", _clock_in(page, 20))
    page.wait_for_function("!document.querySelector('#dinnerWarn').hidden")
    page.fill("#dinner", _clock_in(page, 600))
    # at once, before the plan for the new time arrives: the old plan's numbers must not be read against it
    assert page.evaluate("document.querySelector('#dinnerWarn').hidden && document.querySelector('#dinnerWarn').textContent === ''")
    page.wait_for_timeout(900)
    assert page.is_hidden("#dinnerWarn")
    page.close()
    assert not problems, problems


def test_setup_dinner_line_says_a_cold_oven_is_the_only_problem_as_a_condition(browser, site):
    page, problems = _dinner_page(browser, site, "UTC", "2026-12-31T04:15:00Z")
    page.click('#cold [data-v="0"]')   # preheated: the 30 min before the roast goes in count
    page.fill("#dinner", _clock_in(page, 20))
    page.wait_for_function("!document.querySelector('#dinnerWarn').hidden")
    best = _hhmm(page.inner_text("#dinnerWarn"), "Earliest dinner that works: ")
    # 20 min earlier than the earliest: the roast could still go in, but the 30 min of preheat before it does not fit
    page.fill("#dinner", _plus(best, -20))
    page.wait_for_function("document.querySelector('#dinnerWarn').textContent.startsWith('If the oven is not hot yet')")
    said = page.inner_text("#dinnerWarn")
    assert re.fullmatch(r"If the oven is not hot yet, earliest dinner is \d+:\d\d [AP]M at \d+°F\.", said), said
    assert "too soon" not in said
    page.click('#cold [data-v="1"]')   # a cold-start cook has no preheat to fit
    page.wait_for_function("document.querySelector('#dinnerWarn').hidden")
    page.close()
    assert not problems, problems


def test_setup_shows_the_data_folder_and_warns_when_it_is_new(browser, live):
    """#591: the folder's full path is on the page; a folder with no cooks and no ovens gets a note, not a block."""
    base, hub, post = live
    page, problems = _live_page(browser, 1280, 1000)
    page.goto(f"{base}/setup.html?key={LIVE_KEY}")
    page.wait_for_selector("#dataNew:not([hidden])")
    folder = str(hub.store.root.resolve())
    assert folder in page.inner_text("#dataFolder")
    note = page.inner_text("#dataNew")
    assert note.startswith(f"No earlier cooks, awards, or saved ovens were found in {folder}.") and "different copy of the app" in note
    page.wait_for_function("!!document.querySelector('#profile option[value=\"top-loin-low-slow\"]')")
    assert page.is_enabled("#profile")                      # a note, never a block
    hub.cookers.add("Oven")                                  # a saved oven: the folder is not new
    page.reload()
    page.wait_for_selector("#dataFolder:not([hidden])")
    assert page.is_hidden("#dataNew") and not problems


# ------------------------------------------------------------------ asking whether the door was opened (#590)

_DIP = {"at": "2026-12-24T16:10:00-08:00", "from_f": 348.0, "to_f": 305.0}


def _asked_about_the_door(browser, site, control=True):
    page, st, sent = _doubtful(browser, site, "phone.html", 390, 844, control)
    page.evaluate("n => tell(n)", {"type": "notice", "id": "c/n9", "level": "warn", "t": st["now"], "cook_id": st["cook_id"],
                                   "cook_name": st["cook_name"], "door_dip": _DIP,
                                   "text": "The oven air dropped from 348 to 305 F. Was the door opened?"})
    page.locator(".banner-warn button", has_text="Dismiss").first.click()    # the probe warning, to leave the question up top
    page.wait_for_selector(".banner-warn button:has-text('Yes, door opened')")
    return page, sent


def test_yes_logs_the_door_at_the_start_of_the_dip(browser, site):
    page, sent = _asked_about_the_door(browser, site)
    if shots := os.environ.get("BROWSER_SHOTS"):
        page.screenshot(path=f"{shots}/door-question-390.png")
    page.locator(".banner-warn button", has_text="Yes, door opened").click()
    page.wait_for_function("!document.querySelector('.banner-warn')")
    assert [(c[1]["cmd"], c[1]["t"]) for c in sent] == [("door", _DIP["at"])]
    page.close()


def test_no_sends_nothing_and_without_control_there_is_no_question_to_answer(browser, site):
    page, sent = _asked_about_the_door(browser, site)
    page.locator(".banner-warn button", has_text="No").click()
    page.wait_for_function("!document.querySelector('.banner-warn')")
    assert sent == []
    page.close()
    page, _, _ = _doubtful(browser, site, "phone.html", 390, 844, control=False)
    page.evaluate("n => tell(n)", {"type": "notice", "id": "c/n9", "level": "warn", "t": _MOVED[0]["t"], "cook_id": "x", "cook_name": "x",
                                   "door_dip": _DIP, "text": "The oven air dropped from 348 to 305 F. Was the door opened?"})
    page.wait_for_function("document.querySelectorAll('.banner').length === 2")
    assert not page.locator(".banner button", has_text="Yes, door opened").count()
    page.close()


# ---------------------------------------------------------------- the question at the pull temp (#586)
NOW_ROAST = {"roast": RIB["roast"], "label": "rib"}   # no dinner time: the oven is due 15 min after the pull


def _pull_question(browser, live, plan=NOW_ROAST, view_only=True):
    """A cook whose meat probe is at the pull temp: screens with the control key (a page and a phone page), and a view-only one.
    Returns (cook id, session, control screens, view-only screens)."""
    base, hub, post = live
    a = post("/api/cook", {**plan, "probes": []})["cook_id"]
    control = _two_screens(browser, base, a)
    only = _two_screens(browser, base, a, names=("phone.html",), key=False) if view_only else []
    _overdue(post, a)
    for page, _ in control:
        _rings(page, CHECK)
        assert page.locator(".banner-alarm button", has_text="Yes").count() == 0   # a check is no reading to pull on
    assert post("/api/command", {"cmd": "reading", "args": {"probe": "m", "temp_f": 150}})["ok"]
    for page, _ in control + only:
        _rings(page, "Pull roast now")
    return a, hub.find(a), control, only


def _stopped(page):
    """The banner is gone and the sound has stopped. The page takes the banner down as soon as the state says the roast is out, the
    sound a moment later, when the reply to the tap arrives."""
    page.wait_for_function("!document.querySelector('.banner-alarm')", timeout=60000)
    _until(page, "import('/js/alerts.js').then(a => !a.isSounding())", "an alarm still sounds", timeout=60)


def _answer_pull(page, label):
    """Tap an answer to the pull question and wait until the server has carried it out. The screen does not tell: the question goes
    away at the tap, and the sound can end by itself after 3 min (#684)."""
    with page.expect_response(lambda r: r.url.endswith("/command") and r.request.post_data_json["cmd"] == "pull", timeout=60000) as reply:
        page.locator(".banner-alarm button", has_text=label).click()
    body = reply.value.json()   # a refused command is a 200 too, with ok: false
    assert body["ok"], body


def _buttons(page):
    return [b.inner_text() for b in page.locator(".banner-alarm button").all()]


def test_yes_at_the_pull_question_pulls_and_marks_the_preheat_on_every_screen(browser, live):   # #586
    base, hub, post = live
    a, s, control, only = _pull_question(browser, live)
    for page, _ in control:
        assert _buttons(page) == ["Yes", "Earlier", "Not yet"]
        assert "Pull roast? Rest 30 min. Turn oven to 550 F now." in page.inner_text(".banner-alarm")
    assert _buttons(only[0][0]) == ["SILENCE"] and "Turn oven to 550 F now." in only[0][0].inner_text(".banner-alarm")   # no key: no Yes
    assert s.eng.phase_at(s.now()).value == "low_roast"                                  # nothing starts before the tap
    _answer_pull(control[0][0], "Yes")
    for page, _ in control + only:
        _stopped(page)
    assert [e.phase.value for e in s.eng.events[-2:]] == ["rest", "sear_preheat"]
    assert "pull-now" not in s.pull_alarms or s.pull_alarms["pull-now"].gone is not None
    _close(control + only)


def test_a_yes_that_does_not_get_through_keeps_the_question_and_says_why(browser, live):   # #586
    base, hub, post = live
    a, s, control, _ = _pull_question(browser, live, view_only=False)
    page = control[0][0]
    page.route("**/api/cooks/*/command", lambda route: route.abort())
    page.locator(".banner-alarm button", has_text="Yes").click()
    _wait_alarm(page, "document.querySelector('.banner-alarm')?.textContent.includes('Not sent')", "the alarm did not show")
    shown = page.inner_text(".banner-alarm")
    assert "Not sent: the server cannot be reached." in shown and "TypeError" not in shown   # not the browser's own error text
    assert _buttons(page) == ["Yes", "Earlier", "Not yet"] and page.evaluate(SOUNDING) is True
    assert s.eng.phase_at(s.now()).value == "low_roast"
    page.unroute("**/api/cooks/*/command")
    _answer_pull(page, "Yes")                                                             # the same question, answered again
    _stopped(page)
    assert [e.phase.value for e in s.eng.events[-2:]] == ["rest", "sear_preheat"]
    for _, problems in control:
        problems[:] = [p for p in problems if "ERR_FAILED" not in str(p) and "Failed to load resource" not in str(p)]
    _close(control)


def test_earlier_backdates_the_pull_and_marks_the_preheat_now(browser, live):   # #586
    base, hub, post = live
    a, s, control, _ = _pull_question(browser, live, view_only=False)
    page = control[0][0]
    page.locator(".banner-alarm button", has_text="Earlier").click()
    assert _buttons(page) == ["2 min", "5 min", "10 min", "Back"] and "Pulled how long ago?" in page.inner_text(".banner-alarm")
    s.notice("Pull roast now. 151 F", "alarm", pull_alarm=s.pull_alarms["pull-now"].id, pull_next=s.pull_next())   # a repeat arrives
    page.wait_for_timeout(500)
    assert "Pulled how long ago?" in page.inner_text(".banner-alarm")                      # the choices stay open
    _answer_pull(page, "5 min")
    for p, _ in control:
        _stopped(p)
    rest, pre = s.eng.events[-2:]
    assert (rest.phase.value, pre.phase.value) == ("rest", "sear_preheat")
    assert 4.5 <= (pre.t - rest.t).total_seconds() / 60 <= 5.5                           # the oven was not on 5 min ago
    _close(control)


@pytest.mark.parametrize("tap", ["Yes", "Earlier"])
@pytest.mark.parametrize("shown", [True, False])
def test_an_answer_starts_what_this_screens_question_said(browser, live, tap, shown):   # #644
    """The server's own answer at the tap is the other one: what the cook read on the screen counts."""
    base, hub, post = live
    a, s, control, _ = _pull_question(browser, live, plan=NOW_ROAST, view_only=False)
    real = s.pull_next()
    assert real["preheat"] is True
    page = control[0][0]
    if not shown:
        later = {**real, "ask": "Pull roast? Rest until 7:47 PM. Turn oven to 550 F at 7:32 PM.", "preheat": False}
        s.notice("Pull roast now. 151 F", "alarm", pull_alarm=s.pull_alarms["pull-now"].id, pull_next=later)
        _wait_alarm(page, "document.querySelector('.banner-alarm')?.textContent.includes('at 7:32 PM')", "the alarm did not show")
    else:
        s.eng.pull_next = lambda *_a, **_k: {**real, "preheat": False}
    if tap == "Earlier":
        page.locator(".banner-alarm button", has_text="Earlier").click()
    _answer_pull(page, "5 min" if tap == "Earlier" else "Yes")
    for p, _ in control:
        _stopped(p)
    assert [e.phase.value for e in s.eng.events[1:]] == (["rest", "sear_preheat"] if shown else ["rest"])
    _close(control)


def test_not_yet_is_five_quiet_minutes_on_every_screen_and_then_it_asks_again(browser, live):   # #586
    base, hub, post = live
    a, s, control, only = _pull_question(browser, live)
    alarm = s.pull_alarms["pull-now"]
    control[1][0].locator(".banner-alarm button", has_text="Not yet").click()
    for page, _ in control + only:
        _stopped(page)
    for _ in range(50):
        if alarm.snooze_until:
            break
        control[0][0].wait_for_timeout(100)
    assert alarm.snooze_until and not alarm.silenced and s.eng.phase_at(s.now()).value == "low_roast"
    assert "pull-now" not in control[0][0].evaluate("localStorage.getItem('rc-silenced') || ''")   # not hushed for good
    s.notice("Pull roast now. 153 F", "alarm", pull_alarm=alarm.id, pull_next=s.pull_next())   # the server asks again
    for page, _ in control + only:
        _rings(page, "153 F")
    assert _buttons(control[0][0]) == ["Yes", "Earlier", "Not yet"]
    _close(control + only)


# ---------------------------------------------------------------- several past cooks in one download (#720)
@pytest.mark.parametrize("w,h", [(1440, 900), (390, 844)])
def test_select_all_picks_finished_cooks_that_are_not_imported(browser, site, w, h):
    page, problems = _open(browser, site, "debrief.html", w, h)
    cooks = json.loads((ROOT / "web" / "fixtures" / "debrief.json").read_text(encoding="utf-8"))["cooks"]
    mine = [i for i, c in enumerate(cooks) if c["finished"] and not c["imported"]]
    ticked = "[...document.querySelectorAll('#cooks input')].flatMap((b, i) => b.checked ? [i] : [])"
    assert page.locator("#cooks input").first.is_hidden()
    page.click("#pickStart")
    assert page.is_disabled("#pickGo") and page.evaluate("document.activeElement.id") == "pickAll"
    page.click("#pickAll")
    assert page.evaluate(ticked) == mine and len(mine) < len(cooks)
    assert page.inner_text("#pickGo") == f"Download {len(mine)} cooks" and page.inner_text("#pickAll") == "Select none"
    page.locator("#cooks .row").last.click()                       # an imported cook can still be picked by hand, and the row is no link
    assert "cook=" not in page.url and len(cooks) - 1 in page.evaluate(ticked)
    assert page.evaluate("document.documentElement.scrollWidth") <= w + 1
    assert page.evaluate("[...document.querySelectorAll('#cooks .pick')].every(l => l.offsetWidth >= 44 && l.offsetHeight >= 44)")
    shots = os.environ.get("BROWSER_SHOTS")
    if shots:
        page.screenshot(path=str(Path(shots) / f"past-cooks-select-{w}x{h}.png"))
    page.click("#pickAll")
    assert page.evaluate(ticked) == [] and page.inner_text("#pickGo") == "Download cooks"
    page.click("#pickCancel")
    assert page.locator("#cooks input").first.is_hidden() and page.evaluate("document.activeElement.id") == "pickStart"
    page.locator("#cooks a").first.click()                         # a link again
    page.wait_for_selector("#debrief:not([hidden])")
    page.close()
    assert not problems, "\n".join(problems)


def test_several_cooks_download_and_a_skipped_one_is_named(browser, live_one_oven):
    import zipfile
    base, hub, _ = live_one_oven
    first, second = _night_cook(hub), _night_cook(hub)
    page = browser.new_page(viewport={"width": 390, "height": 844})
    page.goto(f"{base}/debrief.html")
    page.wait_for_selector("#cooks li")
    assert page.is_hidden("#pick")                                 # view only
    page.goto(f"{base}/debrief.html?key={LIVE_KEY}")
    page.click("#pickStart")
    page.click("#pickAll")
    with page.expect_download() as got:
        page.click("#pickGo")
    with zipfile.ZipFile(got.value.path()) as z:
        assert {f"cook-{first}.zip", f"cook-{second}.zip"} <= set(z.namelist())
    page.wait_for_function("document.querySelector('#pickMsg').textContent === 'Download started'")
    (hub.store.path(first) / "plan.json").unlink()                 # damaged since the page was opened
    with page.expect_download():
        page.click("#pickGo")
    page.wait_for_function("document.querySelector('#pickMsg').textContent.startsWith('Download started without')")
    assert "skipped.txt" in page.inner_text("#pickMsg")
    page.close()


def test_cancel_stops_a_download_of_several_cooks(browser, live_one_oven):
    base, hub, _ = live_one_oven
    _night_cook(hub)
    page = browser.new_page(viewport={"width": 390, "height": 844})
    held, saved = [], []
    page.route("**/api/cooks/export", held.append)                 # the server is still making the zip
    page.on("download", saved.append)
    page.goto(f"{base}/debrief.html?key={LIVE_KEY}")
    page.click("#pickStart")
    page.click("#pickAll")
    with page.expect_event("requestfailed"):
        page.click("#pickGo")
        page.wait_for_function("document.querySelector('#pickMsg').textContent === 'Preparing…'")
        assert page.locator("#cooks input:not(:disabled)").count() == 0 and page.is_disabled("#pickAll")
        page.click("#pickCancel")
    page.click("#pickStart")
    assert page.inner_text("#pickMsg") == "" and page.locator("#cooks input:disabled").count() == 0
    assert len(held) == 1 and not saved
    page.close()
