"""The pages follow the server's list of active alerts (#561, part 2). The server is played by the test, so the order is exact."""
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
SOUNDING = "import('/js/alerts.js').then(m => m.isSounding())"
T0 = "2026-12-24T16:05:00-08:00"
PAGES = pytest.mark.parametrize("page_name,w,h", [("index.html", 1512, 860), ("phone.html", 390, 844)])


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


def _page(browser, site, page_name, w, h, **state):
    page = browser.new_page(viewport={"width": w, "height": h})
    problems = []
    page.on("pageerror", lambda e: problems.append(str(e)))
    st = {**json.loads((ROOT / "web" / "fixtures" / "state.json").read_text(encoding="utf-8")), "can_control": True, **state}
    page.route("**/api/**", lambda r: r.fulfill(json={"cooks": [], "resumable": [], "probes": []}))
    page.add_init_script("""
      window.WebSocket = class { constructor() { window.__ws = this; setTimeout(() => this.onopen && this.onopen(), 0); } close() {} send() {} };
      window.tell = m => window.__ws.onmessage({ data: JSON.stringify(m) });""")
    page.goto(f"{site}/{page_name}")
    page.wait_for_function("!!(window.__ws && window.__ws.onmessage)")
    page.evaluate("st => tell({ type: 'snapshot', state: st })", st)
    return page, st, problems


def _alert(st, n, text, level="alarm", rev=10, t=T0, **extra):
    return {"id": f"c/n{n}", "level": level, "text": text, "t": t, "cook_id": st["cook_id"], "cook_name": st["cook_name"], "alerts_rev": rev, **extra}


def _tell(page, m):
    page.evaluate("m => tell(m)", m)


def _list(page, st, rev, *alerts):
    _tell(page, {"type": "alerts", "cook_id": st["cook_id"], "alerts_rev": rev, "alerts": [{**a, "age_s": 60.0} for a in alerts]})


def _banners(page):
    return page.locator(".banner .banner-text").all_inner_texts()


@PAGES
def test_a_page_that_opens_late_shows_what_holds_without_sound(browser, site, page_name, w, h):
    cook = json.loads((ROOT / "web" / "fixtures" / "state.json").read_text(encoding="utf-8"))
    up = [{**_alert(cook, 1, "Check probe 1.", "warn"), "age_s": 60.0}, {**_alert(cook, 2, "Sear time is up.", step_alert="sear-out"), "age_s": 60.0},
          {**_alert(cook, 3, "From long ago.", "warn"), "age_s": 3600.0}]
    page, st, problems = _page(browser, site, page_name, w, h, alerts=up, alerts_rev=10, step_alerts=["sear-out"])
    page.wait_for_selector(".banner-alarm")
    assert sorted(_banners(page)) == ["Check probe 1.", "Sear time is up."]
    assert page.evaluate(SOUNDING) is False
    _list(page, st, 11, up[0])
    assert _banners(page) == ["Check probe 1."]
    _list(page, st, 12)
    assert _banners(page) == [] and not problems, problems
    page.close()


def test_an_alarm_silenced_on_another_screen_does_not_come_up_on_a_new_page(browser, site):
    cook = json.loads((ROOT / "web" / "fixtures" / "state.json").read_text(encoding="utf-8"))
    page, st, problems = _page(browser, site, "index.html", 1512, 860, alerts_rev=10, step_alerts=["sear-out"],
                               alerts=[{**_alert(cook, 1, "Sear time is up.", step_alert="sear-out"), "silenced": True, "age_s": 60.0}])
    page.wait_for_function("document.querySelector('#alarm').textContent.includes('Sear time is up')")     # it still holds
    assert _banners(page) == [] and not problems, problems
    page.close()


@PAGES
def test_an_older_list_that_comes_late_changes_nothing(browser, site, page_name, w, h):
    page, st, problems = _page(browser, site, page_name, w, h)
    a = _alert(st, 1, "Check probe 1.", "warn", rev=20)
    _tell(page, {"type": "notice", **a})
    _list(page, st, 19)                                   # made before the alert
    _tell(page, {"type": "state", "state": {**st, "alerts": [], "alerts_rev": 19}})
    assert _banners(page) == ["Check probe 1."]
    _list(page, st, 21)
    assert _banners(page) == []
    _list(page, st, 20, a)                                # made before its end
    assert _banners(page) == [] and not problems, problems
    page.close()


@PAGES
def test_an_alarm_still_sounds_when_the_list_has_it_first(browser, site, page_name, w, h):
    page, st, problems = _page(browser, site, page_name, w, h)
    a = _alert(st, 1, "Sear time is up.", step_alert="sear-out", t=st["now"])
    _tell(page, {"type": "state", "state": {**st, "step_alerts": ["sear-out"], "alerts": [{**a, "age_s": 0.1}], "alerts_rev": 10}})
    assert _banners(page) == ["Sear time is up."] and page.evaluate(SOUNDING) is False
    _tell(page, {"type": "notice", **a})
    assert _banners(page) == ["Sear time is up."] and page.evaluate(SOUNDING) is True
    _list(page, st, 11)
    assert _banners(page) == [] and page.evaluate(SOUNDING) is False and not problems, problems
    page.close()


def test_an_alarm_whose_notice_is_still_to_come_is_not_shown_silent_first(browser, site):
    page, st, problems = _page(browser, site, "index.html", 1512, 860)
    a = _alert(st, 1, "Sear time is up.", step_alert="sear-out", t=st["now"])
    _tell(page, {"type": "state", "state": {**st, "step_alerts": ["sear-out"], "alerts": [{**a, "age_s": 0.0, "pending": True}], "alerts_rev": 10}})
    assert _banners(page) == []
    _tell(page, {"type": "notice", **a})
    _list(page, st, 10, {**a, "pending": True})           # a State that was made before the notice went out
    assert _banners(page) == ["Sear time is up."] and page.evaluate(SOUNDING) is True and not problems, problems
    page.close()


def test_a_step_raised_again_keeps_its_new_alarm(browser, site):
    page, st, problems = _page(browser, site, "index.html", 1512, 860)
    old = _alert(st, 1, "Sear time is up.", step_alert="sear-out", t=st["now"])
    new = _alert(st, 2, "Sear time is up again.", step_alert="sear-out", t=st["now"], rev=12)
    _tell(page, {"type": "notice", **old})
    _tell(page, {"type": "notice", **new})
    _list(page, st, 12, new)                              # the first one is over, the second has the same kind
    assert _banners(page) == ["Sear time is up again."] and page.evaluate(SOUNDING) is True and not problems, problems
    page.close()


def test_two_alerts_with_one_id_do_not_replace_each_other(browser, site):
    """Ids start again after a server restart, and a step that is up keeps its old one."""
    page, st, problems = _page(browser, site, "index.html", 1512, 860, step_alerts=["sear-out"])
    old = _alert(st, 1, "Sear time is up.", step_alert="sear-out")
    new = _alert(st, 1, "Check probe 1.", "warn", t=st["now"], rev=11)
    _list(page, st, 11, old, new)
    page.evaluate("window.__was = [...document.querySelectorAll('.banner')]")
    _list(page, st, 12, old, new)
    assert sorted(_banners(page)) == ["Check probe 1.", "Sear time is up."]
    assert page.evaluate("window.__was.every(b => b.isConnected)")          # not built again
    _list(page, st, 13, new)
    assert _banners(page) == ["Check probe 1."] and not problems, problems
    page.close()


@pytest.mark.parametrize("silenced", [False, True])
def test_an_alarm_this_page_never_sounded_comes_back_without_sound(browser, site, silenced):
    page, st, problems = _page(browser, site, "index.html", 1512, 860, step_alerts=["oven-late", "sear-in"])
    first = {**_alert(st, 1, "Check oven.", step_alert="oven-late"), **({"silenced": True} if silenced else {})}
    second = _alert(st, 2, "Sear now.", step_alert="sear-in", t="2026-12-24T16:06:00-08:00")
    _list(page, st, 10, first, second)
    assert _banners(page) == ["Sear now."]
    _list(page, st, 11, first)
    if silenced:
        page.wait_for_timeout(1500)                       # longer than the 0.5 s it takes to come back
    else:
        page.wait_for_selector(".banner-alarm", timeout=20000)
    assert _banners(page) == ([] if silenced else ["Check oven."])
    assert page.evaluate(SOUNDING) is False and not problems, problems
    page.close()


def test_another_cooks_list_only_takes_down(browser, site):
    page, st, problems = _page(browser, site, "index.html", 1512, 860)
    other = {**st, "cook_id": "other", "cook_name": "Top loin"}
    a, b = _alert(other, 1, "Sear time is up.", step_alert="sear-out", t=st["now"]), _alert(other, 2, "Check probe 1.", "warn")
    _tell(page, {"type": "notice", **a})
    _list(page, other, 11, a, b)                          # b was raised before this page opened: that cook's own pages have it
    assert _banners(page) == ["Top loin: Sear time is up."]
    _list(page, st, 99)                                   # this page's own cook
    assert _banners(page) == ["Top loin: Sear time is up."]
    _list(page, other, 12, b)
    assert _banners(page) == [] and page.evaluate(SOUNDING) is False and not problems, problems
    page.close()


def test_a_dismissed_warning_stays_away(browser, site):
    page, st, problems = _page(browser, site, "index.html", 1512, 860)
    a = _alert(st, 1, "Check probe 1.", "warn")
    _tell(page, {"type": "notice", **a})
    page.locator(".banner-warn button", has_text="Dismiss").click()
    for rev in (11, 12):
        _list(page, st, rev, a)
    _tell(page, {"type": "snapshot", "state": {**st, "alerts": [{**a, "age_s": 60.0}], "alerts_rev": 13}})
    assert _banners(page) == [] and not problems, problems
    page.close()


@PAGES
def test_an_alarm_silenced_on_another_screen_can_come_back_without_sound_after_a_reload(browser, site, page_name, w, h):
    """A choice made in #695. A view-only screen silences only itself, and a server restart forgets silences: the list then has the
    alarm with no `silenced`, and a page that is loaded again shows it, without sound. Better one alarm too many than one too few."""
    cook = json.loads((ROOT / "web" / "fixtures" / "state.json").read_text(encoding="utf-8"))
    a = _alert(cook, 1, "Sear time is up.", step_alert="sear-out", t=cook["now"])
    page, st, problems = _page(browser, site, page_name, w, h)
    _tell(page, {"type": "notice", **a})
    assert _banners(page) == ["Sear time is up."] and page.evaluate(SOUNDING) is True
    _tell(page, {"type": "silenced", "cook_id": cook["cook_id"], "id": a["id"], "t": a["t"]})      # on another screen
    assert _banners(page) == [] and page.evaluate(SOUNDING) is False
    _list(page, st, 11, a)                                # the page that was told keeps it away
    assert _banners(page) == [] and not problems, problems
    page.reload()                                         # the same tab: what it keeps in its storage stays
    page.wait_for_function("!!(window.__ws && window.__ws.onmessage)")
    page.evaluate("st => tell({ type: 'snapshot', state: st })",
                  {**st, "step_alerts": ["sear-out"], "alerts": [{**a, "age_s": 60.0}], "alerts_rev": 12})
    page.wait_for_selector(".banner-alarm")
    assert _banners(page) == ["Sear time is up."] and page.evaluate(SOUNDING) is False
    _list(page, st, 13)
    assert _banners(page) == [] and not problems, problems
    page.close()
