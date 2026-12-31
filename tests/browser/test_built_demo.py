"""The dashboard demo as the landing page publishes it (site/build.py): the same pages, with a 30 px "Demo" strip on top.
test_demo_scrub.py opens web/ itself, so it cannot see what the strip changes. Same setup as there (Playwright)."""
from __future__ import annotations

import http.server
import importlib.util
import os
import threading
from functools import partial
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
STRIP = 30


class _Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass


class _Server(http.server.ThreadingHTTPServer):
    request_queue_size = 128


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    spec = importlib.util.spec_from_file_location("site_build", ROOT / "site" / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    out = mod.build(tmp_path_factory.mktemp("built") / "_site")
    srv = _Server(("127.0.0.1", 0), partial(_Handler, directory=str(out)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        b = pw.chromium.launch(channel=os.environ.get("PW_CHANNEL") or None, headless=True)
        yield b
        b.close()


@pytest.fixture
def open_page(browser, site):
    pages = []

    def go(path, w, h):
        page = browser.new_page(viewport={"width": w, "height": h}, timezone_id="America/Los_Angeles")
        pages.append(page)
        page.goto(f"{site}/{path}")
        return page
    yield go
    for page in pages:
        page.close()


def _top(page, selector):
    return page.evaluate("s => Math.round(document.querySelector(s).getBoundingClientRect().top)", selector)


def _wait_for_bar(page):
    """Until the scrub bar has its stylesheet and the page has made room for it. scrub.js measures the bar once before
    scrub.css is applied (0px) and again after, so a value alone does not mean the layout is final."""
    page.wait_for_selector("#scrub-r:not([disabled])")
    page.wait_for_function("""() => {
      const bar = document.querySelector('.scrub'), clear = document.documentElement.style.getPropertyValue('--scrub-clear');
      return getComputedStyle(bar).position === 'fixed' && parseInt(clear) > 0
        && Math.abs(parseFloat(clear) - (innerHeight - bar.getBoundingClientRect().top)) <= 1;
    }""")


@pytest.mark.parametrize("w, h", [(1920, 1080), (1440, 900)])
def test_the_dashboard_fits_a_large_window_under_the_strip(open_page, w, h):
    page = open_page("demo/index.html?fixture=1&play=1", w, h)
    _wait_for_bar(page)
    assert page.evaluate("document.documentElement.scrollHeight - innerHeight") == 0


@pytest.mark.parametrize("w, h", [(1440, 900), (1366, 768), (1280, 720), (1024, 600), (820, 1100), (390, 844)])
def test_the_log_still_scrolls_clear_of_the_scrub_bar(open_page, w, h):
    page = open_page("demo/index.html?fixture=1&play=1", w, h)
    _wait_for_bar(page)
    page.evaluate("scrollTo(0, document.documentElement.scrollHeight)")
    log, bar = page.evaluate("['.log', '.scrub'].map((s, i) => document.querySelector(s).getBoundingClientRect()[i ? 'top' : 'bottom'])")
    assert log <= bar


def test_home_opens_the_phone_page_at_the_demos_speed(open_page):
    page = open_page("index.html", 390, 844)     # Home links to the phone page only at phone width
    page.click("text=Try the demo in your browser")
    page.wait_for_url("**/demo/index.html?*")
    page.click("nav a[data-section=home]")
    page.click("text=Open on phone")
    page.wait_for_url("**/phone.html?*speed=*")
    assert "speed=120" in page.url and "play=1" in page.url and "fixture=1" in page.url


def test_a_speed_in_the_address_of_the_phone_page_is_kept(open_page):
    page = open_page("demo/phone.html?fixture=1&play=1&speed=30", 390, 844)
    page.wait_for_selector(".banners", state="attached")
    assert page.url.endswith("speed=30")


SHOW_ALARM = """async () => {
  const { showBanner } = await import('./js/banners.js');
  showBanner({ id: 'test', key: '', level: 'alarm', title: 'Test alarm', text: 'Test' });
}"""


def test_an_alarm_on_the_phone_page_sticks_below_the_strip(open_page):
    page = open_page("demo/phone.html?fixture=1", 390, 600)
    page.wait_for_function("document.documentElement.scrollHeight > innerHeight + 300")
    page.evaluate(SHOW_ALARM)
    page.wait_for_selector(".ph .banners .banner")
    page.evaluate("scrollTo(0, 300)")
    assert page.evaluate("scrollY") == 300
    assert _top(page, ".ph .banners") == STRIP


def test_the_results_and_an_alarm_over_them_start_below_the_strip(open_page):
    page = open_page("demo/phone.html?fixture=1", 390, 600)
    page.wait_for_function("document.documentElement.scrollHeight > innerHeight")
    page.evaluate(SHOW_ALARM)
    page.evaluate("async () => { const m = await import('./js/done.js'); await m.openDone('2026-12-24_1340_xmas'); }")
    assert _top(page, ".results-screen") == STRIP
    assert _top(page, ".banners.over .banner") >= STRIP


def test_the_settings_list_and_the_cookers_selection_stick_below_the_strip(open_page):
    page = open_page("demo/settings.html?fixture=1", 1280, 700)
    page.wait_for_selector(".set-nav a")
    page.evaluate("() => { document.querySelector('.set-panels').style.minHeight = '3000px'; scrollTo(0, 800); }")
    assert _top(page, ".set-nav") >= STRIP
    page = open_page("demo/cookers.html?fixture=1", 1280, 700)
    page.wait_for_selector("#sel", state="attached")
    page.evaluate("""() => { const e = document.getElementById('sel'); e.hidden = false; e.parentElement.style.minHeight = '3000px';
      scrollTo(0, e.getBoundingClientRect().top + scrollY + 500); }""")
    assert _top(page, "#sel") == STRIP


def test_a_link_to_a_faq_answer_lands_below_the_strip(open_page):
    page = open_page("demo/faq.html?fixture=1", 1280, 500)
    page.wait_for_selector(".q[id]")
    first = page.evaluate("() => { const id = document.querySelectorAll('.q[id]')[3].id; location.hash = id; return id; }")
    page.wait_for_function("scrollY > 0")
    page.wait_for_timeout(600)
    assert _top(page, f"#{first}") >= STRIP
