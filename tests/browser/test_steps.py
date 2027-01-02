"""The current step on the dashboard and the phone page (#561). Its words are the server's (tests/test_steps.py); here: that the pages
change them on time by their own clock, put the times in their own time zone, treat them as text, and work with a server that sends none."""
from datetime import datetime, timedelta

import pytest

pytest.importorskip("playwright")
from test_pages import _change, _note, _open_state, _state, _step, browser, site  # noqa: E402, F401

PAGES = pytest.mark.parametrize("page_name,w,h,sel", [("phone.html", 390, 844, "#rec"), ("index.html", 1512, 860, "#pullat")])


def _marked(phase, marks, seconds=0, **changes):
    """The fixture's cook with `marks` (phase, minutes before now), its clock moved on by `seconds`."""
    st = _state(**changes)
    now, st["plan"]["dinner_time"] = datetime.fromisoformat(st["now"]), None   # no dinner for the rest to wait for
    st["events"] += [{"t": (now - timedelta(minutes=m)).isoformat(), "phase": p, "oven_setpoint_f": None, "note": ""} for p, m in marks]
    st.update(phase=phase, can_control=True, now=(now + timedelta(seconds=seconds)).isoformat(),
              schedule=[{"phase": p, "start": (now - timedelta(minutes=m)).isoformat(), "estimated": False} for p, m in marks])
    return st


@PAGES
@pytest.mark.parametrize("speed", [1, 20])
def test_a_step_that_ends_between_two_messages_changes_on_time(browser, site, page_name, w, h, sel, speed):   # noqa: F811
    st = _state()
    sear, rest = st["plan"]["sear_min"], st["plan"]["rest_min"]
    for phase, marks, left, before, after, say in (
            ("sear", [("rest", 60), ("sear_preheat", 50), ("sear", sear)], 4, "Out of the oven in", "Sear time is up", "Take roast out now"),
            ("rest", [("rest", rest)], 4, "Rest ends in", "Rest is over", "Check oven")):
        page = _open_state(browser, site, page_name, w, h, _marked(phase, marks, -left * speed, speed=speed), sel)
        label = lambda: page.inner_text("#countL").lower()   # noqa: E731
        assert label() == before.lower() and say not in page.inner_text(sel)
        page.wait_for_function("t => document.querySelector('#countL').textContent === t", arg=after, timeout=8000)   # no message came
        assert page.inner_text("#count") == "0:00:00"
        shown = page.inner_text(sel)
        assert say in shown if page_name == "phone.html" or phase == "rest" else "Searing at" in shown
        page.close()


def test_the_plan_bar_keeps_the_preheat_when_the_rest_waits_for_dinner(browser, site):   # noqa: F811
    """The rest then ends as the sear starts. The bars follow one another until #62, so one drawn to that end leaves the preheat no room."""
    for phase, marks in (("sear_preheat", [("rest", 35), ("sear_preheat", 10)]), ("sear", [("rest", 60), ("sear_preheat", 20), ("sear", 2)])):
        st = _marked(phase, marks)
        st["plan"]["dinner_time"] = (datetime.fromisoformat(st["now"]) + timedelta(minutes=30)).isoformat()
        assert (datetime.fromisoformat(_step(st)["rest_end"]) - datetime.fromisoformat(st["events"][-len(marks)]["t"])).total_seconds() / 60 > st["plan"]["rest_min"]
        page = _open_state(browser, site, "index.html", 1512, 860, st, "#pullat")
        assert page.evaluate("[...document.querySelectorAll('#tl .seg > span')].map(x => x.firstChild.textContent)")[-4:] == ["Rest", "Preheat", "Sear", "Served"]
        page.close()


@PAGES
def test_a_change_of_only_the_detail_shows_on_time(browser, site, page_name, w, h, sel):   # noqa: F811
    """An oven that is still heating when the rest ends: the label and the headline stay, and the phone's text says what to do if it stalls."""
    page = _open_state(browser, site, page_name, w, h, _marked("sear_preheat", [("rest", 30), ("sear_preheat", 25)], -6), sel)
    _change(page, """const end = st.step.ends_at, w = { label: 'Roast back in for the sear in', headline: 'Keep oven heating', line: 'Keep oven heating' };
                     st.step = { ...st.step, ...w, detail: 'Leave meat probe in.', over: { ...w, detail: 'If it has stopped climbing, sear.' } };""", step=False)
    if page_name == "phone.html":
        assert "Leave meat probe in." in page.inner_text(sel)
        page.wait_for_function("document.querySelector('#rec').textContent.includes('If it has stopped climbing')", timeout=9000)
    else:
        assert "Keep oven heating" in page.inner_text(sel)
    page.close()


@PAGES
def test_a_time_in_the_words_is_shown_in_the_pages_own_time_zone(browser, site, page_name, w, h, sel):   # noqa: F811
    page = _open_state(browser, site, page_name, w, h, _state(), sel)   # a page in Los Angeles; the server is on UTC
    text = "Sear at {2026-12-25T02:30:00+00:00}"
    _change(page, f"st.phase = 'rest'; st.step = {{name: 'rest', ends_at: '2026-12-25T02:30:00+00:00', rest_end: null, label: 'Rest ends in', "
                  f"headline: '{text}', detail: '', line: '{text}', over: null}};", step=False)
    assert "Sear at 6:30 PM" in page.inner_text(sel) and "{" not in page.inner_text(sel)
    page.close()


@PAGES
def test_the_words_of_a_step_are_text(browser, site, page_name, w, h, sel):   # noqa: F811
    page = _open_state(browser, site, page_name, w, h, _state(), sel)
    bad = "<img src=x onerror=window.hit=1>"
    _change(page, f"st.phase = 'sear_preheat'; const s = '{bad} {{<b>}}'; "
                  "st.step = {name: 'sear_preheat', ends_at: null, rest_end: null, label: s, headline: s, detail: s, line: s, over: null};", step=False)
    page.wait_for_timeout(200)
    assert "<img src=x" in page.inner_text("#countL").lower() and "<img src=x" in page.inner_text(sel)
    assert page.evaluate("window.hit === undefined && !document.querySelector('#countL img, #rec img, #pullat img')")
    page.close()


@PAGES
@pytest.mark.parametrize("phase", ["setup", "low_roast", "rest", "sear_preheat", "sear", "done"])
def test_a_server_that_sends_no_step_leaves_no_page_blank_or_silent_about_safety(browser, site, page_name, w, h, sel, phase):   # noqa: F811
    steps = ["rest", "sear_preheat", "sear", "done"]
    marks = [(p, 40 - 10 * i) for i, p in enumerate(steps[:steps.index(phase) + 1])] if phase in steps else []
    note = _note("NOT SAFE YET: peak so far 142 F, needs 145 F.", unsafe=True)
    st = _marked(phase, marks, profile={"safe_temp_f": 145.0, "safe_spot": "the thickest part"},
                 prediction={"safety": "not_yet", "notes": [note]})
    del st["step"]
    problems = []
    page = browser.new_page(viewport={"width": w, "height": h})
    page.on("pageerror", lambda e: problems.append(str(e)))
    page.route("**/fixtures/state.json", lambda r: r.fulfill(json=st))
    page.goto(f"{site}/{page_name}?fixture=1")
    page.wait_for_function("document.querySelector('#count').textContent !== '-:--:--'")
    text = page.inner_text("body")
    assert "NOT SAFE YET" in text and page.inner_text("#countL").strip()
    assert all(x not in text for x in ("undefined", "NaN", "null"))
    if marks:
        assert "Check for 145°F before carving" in page.inner_text(sel)
    if marks and phase != "done" and page_name == "phone.html":   # a cook with nothing to check keeps the button for the next step
        _change(page, "st.profile.safe_temp_f = null;", step=False)
        assert page.locator("#rec button[data-act=phase]").is_visible()
    page.close()
    assert not problems, problems


def test_the_helper_makes_the_step_the_fixture_has():
    """`_step`, which the browser tests use for a changed state, is the server's own answer."""
    st = _state()
    assert _step(st) == st["step"]
