"""The landing-page demo is scrubbed, not played (#430): ``index.html?fixture=1&play=1`` opens on a frame of the
recorded cook, with a slider that moves one replay clock. Same setup as test_pages.py (Playwright, fixture mode)."""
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
URL = "/index.html?fixture=1&play=1"
OPEN_MIN = 112   # 3:07 PM: low roast under way, the radio-dropout warning (3:05 PM) is up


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


# Every animation frame comes this much later, as on a busy runner. Frames still run in the order they were asked for.
SLOW_FRAMES = """
  window.requestAnimationFrame = f => setTimeout(() => f(performance.now()), %d);
  window.cancelAnimationFrame = id => clearTimeout(id);
"""
# The recorded cook arrives this much later.
SLOW_COOK = """
  const get = window.fetch;
  window.fetch = async (url, ...rest) => {
    if (String(url).includes('cook_timeline')) await new Promise(done => setTimeout(done, %d));
    return get(url, ...rest);
  };
"""


def _open(browser, site, w=1440, h=900, init=None):
    page = browser.new_page(viewport={"width": w, "height": h}, timezone_id="America/Los_Angeles")
    if init:
        page.add_init_script(init)
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(site + URL)
    page.wait_for_selector("#scrub-r", timeout=5000)
    page.wait_for_timeout(500)
    page.errors = errors
    return page


# The slider moves the replay clock on the next frame, and the page is redrawn on the one after. So the header clock
# agreeing with the replay clock is not enough: just after a move both can still show the old place. The extra frame at
# the end is there because a one-second timer also draws the header clock, sometimes before the rest of the page.
# (A loop here, not page.wait_for_function: that does not wait for an async function's answer.)
SETTLE = """async timeout => {
  const { store } = await import('./js/state.js');
  const { ampm, clock } = await import('./js/util.js');
  const r = document.getElementById('scrub-r'), wall = document.getElementById('wall');
  const there = () => { const p = store.view.player; return !!p && !r.disabled && p.pos === p.t0 + r.value * 60000 && wall.textContent === clock(p.pos); };
  const pause = ms => new Promise(done => setTimeout(done, ms));
  const end = performance.now() + timeout;
  while (performance.now() < end) {
    if (there()) {
      const drawn = await Promise.race([new Promise(done => requestAnimationFrame(() => done(true))), pause(end - performance.now())]);
      if (drawn && there()) return null;
    }
    await pause(20);
  }
  const p = store.view.player;
  if (!p) return 'the recorded cook has not loaded';
  return `the slider is at ${ampm(p.t0 + r.value * 60000)}, the replay clock at ${clock(p.pos)}, the header clock shows ${wall.textContent}`;
}"""


def _settle(page, timeout_ms=10000):
    """Wait until the page shows the place the slider is at. It asks for no change: the page may be there already."""
    behind = page.evaluate(SETTLE, timeout_ms)
    assert behind is None, f"the page did not catch up with the slider in {timeout_ms / 1000:g} s: {behind}"


def _go(page, minute):
    page.fill("#scrub-r", str(minute))
    _settle(page)


def _look(page):
    """What the page shows at this moment: the clock, the phase, what the charts hold and the banners up."""
    _settle(page)
    return page.evaluate("""async () => {
      const { store } = await import('./js/state.js');
      const v = store.view;
      return { pos: v.now(), phase: v.state && v.state.phase, cook: !!(v.state && v.state.cook_id),
               readings: Object.values(v.series).map(s => s.length), notices: v.notices.map(n => n.id),
               banners: [...document.querySelectorAll('.banner')].map(b => b.className.split(' ').pop().replace('banner-', '') + ':' + b.querySelector('.banner-text').textContent),
               overlay: !document.getElementById('nocook').hidden, wall: document.getElementById('wall').textContent };
    }""")


def test_it_opens_populated_at_the_chosen_frame_without_the_no_cook_overlay(browser, site):
    page = _open(browser, site)
    look = _look(page)
    assert look["cook"] and look["phase"] == "low_roast" and not look["overlay"]
    assert page.get_attribute("#scrub-r", "role") in (None, "slider")   # a range input is a slider already
    assert page.get_attribute("#scrub-r", "aria-valuetext") == "3:07 PM"
    assert page.input_value("#scrub-r") == str(OPEN_MIN)
    assert page.inner_text(".scrub-l") == "Demo only: drag to move through a simulated cook"
    assert look["banners"] == ["warn:Meat 2 silent for 3 min (radio dropout?)"]
    assert not page.errors
    page.close()


def test_the_first_look_waits_for_a_cook_that_loads_slowly(browser, site):
    page = _open(browser, site, init=SLOW_COOK % 1500)   # longer than the pause in _open
    look = _look(page)
    assert look["phase"] == "low_roast" and look["wall"] == "3:07:00 PM"
    assert not page.errors
    page.close()


@pytest.mark.parametrize("frame_delay_ms", [0, 200])   # 200: the clock is redrawn 400 ms after the slider moves (#610)
def test_a_place_in_the_cook_looks_the_same_reached_forward_or_backward(browser, site, frame_delay_ms):
    page = _open(browser, site, init=SLOW_FRAMES % frame_delay_ms if frame_delay_ms else None)
    start = _look(page)
    _go(page, 300)
    late = _look(page)
    assert late["phase"] == "rest" and late["readings"] != start["readings"]
    _go(page, OPEN_MIN)
    assert _look(page) == start   # back from later
    _go(page, 20)
    _go(page, OPEN_MIN)
    assert _look(page) == start   # forward from earlier
    _go(page, 300)
    assert _look(page) == late
    page.close()


def test_banners_and_alarms_follow_the_position_both_ways(browser, site):
    page = _open(browser, site)
    _go(page, 20)                    # 1:35 PM, before the warning
    assert _look(page)["banners"] == []
    _go(page, 111)                   # 3:06 PM: the 3:05 warning is up
    assert len(_look(page)["banners"]) == 1
    _go(page, 130)                   # 3:25 PM: its 15 minutes are over
    assert _look(page)["banners"] == []
    _go(page, OPEN_MIN)              # back: it returns
    assert len(_look(page)["banners"]) == 1
    page.click(".banner button")     # dismissed ...
    assert _look(page)["banners"] == []
    _go(page, 113)                   # ... and back after a seek
    assert len(_look(page)["banners"]) == 1
    _go(page, 349)                   # the end: the radio alarm, and no warning
    end = _look(page)["banners"]
    assert any(b.startswith("alarm:") and "Radio stopped" in b for b in end) and not any(b.startswith("warn:tp08") for b in end)
    _go(page, OPEN_MIN)              # the alarm goes when scrubbed back before it
    assert not any(b.startswith("alarm:") for b in _look(page)["banners"])
    assert not page.errors
    page.close()


def test_the_demo_cook_shows_the_final_rest(browser, site):   # #361
    page = _open(browser, site)
    _go(page, 344)                   # 6:59 PM: out of the sear since 6:55, not served yet
    assert _look(page)["phase"] == "rest" and page.inner_text("#countL").lower() == "sear is done"
    page.close()


def test_arrow_keys_move_one_cook_minute(browser, site):
    page = _open(browser, site)
    page.focus("#scrub-r")
    before = _look(page)["pos"]
    page.keyboard.press("ArrowRight")
    page.wait_for_timeout(250)
    assert page.input_value("#scrub-r") == str(OPEN_MIN + 1)
    assert _look(page)["pos"] - before == 60000
    assert page.get_attribute("#scrub-r", "aria-valuetext") == "3:08 PM"
    page.keyboard.press("ArrowLeft")
    page.keyboard.press("ArrowLeft")
    page.wait_for_timeout(250)
    assert _look(page)["pos"] - before == -60000
    page.close()


def test_the_bar_fits_a_phone_and_nothing_else_loads_it(browser, site):
    page = _open(browser, site, 390, 844)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    box = page.locator(".scrub").bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= 390
    page.close()
    plain = browser.new_page()
    plain.goto(site + "/index.html?fixture=1")
    plain.wait_for_timeout(1500)
    assert plain.locator(".scrub").count() == 0 and plain.evaluate("!document.documentElement.classList.contains('has-scrub')")
    plain.close()


@pytest.mark.parametrize("size", [(390, 844), (820, 1100), (1366, 768), (1280, 720)])
def test_the_end_of_the_page_can_be_scrolled_to_above_the_bar(browser, site, size):
    page = _open(browser, site, *size)
    page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
    page.wait_for_timeout(150)
    box = page.evaluate("""() => ({ log: document.querySelector('.log').getBoundingClientRect().bottom,
                                    bar: document.querySelector('.scrub').getBoundingClientRect().top })""")
    assert box["log"] <= box["bar"] + 1, box   # the last strip of the page is above the bar
    page.close()


def test_the_slider_waits_until_the_cook_has_loaded(browser, site):
    page = browser.new_page(viewport={"width": 1440, "height": 900}, timezone_id="America/Los_Angeles")
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route("**/fixtures/cook_timeline.json", lambda route: page.wait_for_timeout(400) or route.continue_())
    page.goto(site + URL)
    page.wait_for_selector("#scrub-r", state="attached")
    assert page.is_disabled("#scrub-r")
    page.wait_for_function("!document.getElementById('scrub-r').disabled", timeout=5000)
    assert not errors
    page.close()


def _probe_chip(page, want=None):
    """The probe chip in the header. With `want`, wait (up to 5 s) for it to start with that first: a slow runner
    can still be showing the frame the page opened on when a fixed pause is over."""
    read = "[...document.querySelectorAll('#ann span')].map(s => s.textContent).find(t => t.startsWith('PROBE')) || ''"
    if want is not None:
        try:
            page.wait_for_function(f"(() => {{ const t = {read}; return t.startsWith({want!r}); }})()", timeout=5000)
        except Exception:
            pass   # the assert below reports what the chip really says
    return page.evaluate(read)


@pytest.mark.parametrize("minute", [40, 90, 168, 200, 250, 300])
def test_healthy_probes_do_not_read_weak_while_scrubbing(browser, site, minute):
    # #449: the fixture has a reading only every few minutes, so the replay clock outran every probe's last reading
    page = _open(browser, site)
    _go(page, minute)
    assert _probe_chip(page, "PROBES") == "PROBES", minute   # 168 is 4:03 PM
    page.close()


def test_the_dropout_still_reads_lost_while_scrubbing(browser, site):
    page = _open(browser, site)
    _go(page, 112)   # 3:07 PM, in the 3:05 PM dropout
    assert _probe_chip(page, "PROBE LOST").startswith("PROBE LOST")
    _go(page, 168)
    assert _probe_chip(page, "PROBES") == "PROBES"
    page.close()


def test_probes_not_yet_heard_still_read_not_heard_during_setup(browser, site):
    # the recording has no reading from any probe before minute 30: keeping "never heard" is not the same as healthy
    page = _open(browser, site)
    _go(page, 20)
    assert _probe_chip(page, "PROBE NOT HEARD") == "PROBE NOT HEARD ×3"
    page.close()
