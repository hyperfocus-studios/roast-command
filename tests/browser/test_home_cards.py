"""Home's cards: no green or finished look for meat that is not confirmed safe, and a silent meat probe is named (#725, #728)."""
import json
import time
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("playwright")
from test_pages import LIVE_KEY, ROOT, _live_page, browser, live, site  # noqa: E402, F401

from roastcmd.models import ProbeRole, Reading  # noqa: E402

SIZES = pytest.mark.parametrize("w,h", [(1280, 900), (390, 844)])
CHECK = "Check for 165°F before carving"
CHICKEN = {"id": "roast-chicken", "name": "Roast chicken", "safe_temp_f": 165}


def _home(browser, site, w, h, second=None, **change):   # noqa: F811
    """Home with the fixture's first cook changed (and its second)."""
    ov = json.loads((ROOT / "web" / "fixtures" / "overview.json").read_text(encoding="utf-8"))
    ov["cooks"][0].update(status="ahead", **change)
    ov["cooks"][1].update(second or {})
    page = browser.new_page(viewport={"width": w, "height": h})
    page.route("**/fixtures/overview.json*", lambda r: r.fulfill(json=ov))
    page.goto(f"{site}/cooks.html?fixture=1")
    page.wait_for_selector("article.card")
    page.wait_for_selector("nav.rail a[data-section^='cook:']", state="attached")
    return page


@SIZES
@pytest.mark.parametrize("phase", ["rest", "sear_preheat", "sear", "done"])
def test_meat_that_is_not_confirmed_safe_is_never_green_or_served(browser, site, w, h, phase):   # noqa: F811
    note = "NOT SAFE YET: peak so far 158 F, needs 165 F. <b>"
    page = _home(browser, site, w, h, phase=phase, profile=CHICKEN, check_f=165, unsafe_note=note)
    card, dot = page.locator("article.card").first, page.locator("nav.rail a[data-section^='cook:']").first
    status = card.locator(".status")
    assert (status.inner_text(), status.get_attribute("class")) == (CHECK, "status warn")
    assert card.locator(".note").all_inner_texts() == [note]   # as text
    text = card.inner_text().lower()
    assert "ahead" not in text and "served" not in text and card.locator("a", has_text="Results").count() == 0
    assert ("marked done" in text) == (phase == "done")
    assert dot.locator(".dot").get_attribute("class") == "dot late" and CHECK in dot.text_content() and "ahead" not in dot.text_content()
    assert page.evaluate("document.documentElement.scrollWidth") <= w
    page.close()


@SIZES
@pytest.mark.parametrize("profile", [CHICKEN, None], ids=["reached", "beef"])
def test_a_done_cook_with_nothing_to_check_keeps_its_card(browser, site, w, h, profile):   # noqa: F811
    page = _home(browser, site, w, h, phase="done", **({"profile": profile} if profile else {}))
    card = page.locator("article.card").first
    assert (card.locator(".status").inner_text(), card.locator(".status").get_attribute("class")) == ("Ahead", "status good")
    assert "Served" in card.locator(".stats").text_content() and card.locator("a", has_text="Results").count() == 1
    assert card.locator(".note").count() == 0
    page.close()


@pytest.mark.parametrize("phase,says", [
    ("rest", "Before carving, check the thickest breast and thigh with a thermometer you trust. Both must read 165°F or higher."),
    ("done", "Only one spot may have been checked.")])
def test_a_bird_read_at_one_spot_keeps_the_dashboards_words(browser, site, phase, says):   # noqa: F811
    bird = {**CHICKEN, "safe_spot": "the thickest breast and thigh", "safe_two_spots": True}
    page = _home(browser, site, 1280, 900, phase=phase, profile=bird, one_spot="maybe")
    assert page.locator("article.card").first.locator(".note").all_inner_texts() == [says]
    page.close()


@SIZES
def test_the_card_names_each_silent_meat_probe(browser, site, w, h):   # noqa: F811
    never = {"probe_id": "x", "label": "Meat <2>", "last_seen": None, "last_temp_f": None}
    page = _home(browser, site, w, h, phase="low_roast", silent_meat=[never])
    cards = page.locator("article.card")
    assert cards.nth(0).locator(".note").all_inner_texts() == ["Check the meat at Meat <2> with a thermometer and enter reading. No reading yet."]
    assert cards.nth(1).locator(".note").all_inner_texts() == [   # the fixture's own
        "Check the meat at Loin end with a thermometer and enter reading. No reading for 13 min. Last 98.2°F."]
    assert page.evaluate("document.documentElement.scrollWidth") <= w
    page.close()


@pytest.mark.parametrize("key", [f"?key={LIVE_KEY}", ""], ids=["control", "view-only"])
def test_a_served_chicken_with_a_silent_probe_on_the_live_home_page(browser, live, key):   # noqa: F811
    base, hub, post = live
    now = datetime.now(timezone.utc)
    ago = lambda m: now - timedelta(minutes=m)   # noqa: E731
    cook = lambda profile, probes, label: post("/api/cook", {   # noqa: E731
        "roast": {"weight_lb": 4.5, "length_in": 9, "girth_in": 15, "start_temp_f": 40}, "label": label, "probes": probes,
        "plan": {"profile": profile, "dinner_time": (now + timedelta(hours=1)).isoformat()}})["cook_id"]
    send = lambda c, cmd, m: post(f"/api/cooks/{c}/command", {"cmd": cmd, "args": {}, "t": ago(m).isoformat()})   # noqa: E731
    bird, beef = cook("roast-chicken", ["rib-1", "rib-2"], "bird"), cook("top-loin-low-slow", ["loin-1"], "beef")
    for c, readings in ((bird, {"rib-1": [(80, 66), (40, 110), (13, 150), (4, 158), (0, 158)], "rib-2": [(80, 60), (40, 90), (13, 110)]}),
                        (beef, {"loin-1": [(80, 66), (40, 100), (4, 125), (0, 126)]})):
        send(c, "in", 100)
        for pid, rs in readings.items():
            for m, f in rs:
                hub.find(c).ingest_reading(Reading(ago(m), pid, ProbeRole.MEAT, f, "rtl_433"))
        send(c, "pull", 3)
        send(c, "done", 0)
    end = time.monotonic() + 30
    while any((hub.find(c).prediction is None or hub.find(c).prediction.fitted_params.get("phase") != "done") for c in (bird, beef)):
        assert time.monotonic() < end
        time.sleep(0.05)
    page, problems = _live_page(browser, 1280, 900)
    page.goto(f"{base}/cooks.html{key}")
    card = page.locator(f'article[data-cook="{bird}"]')
    card.wait_for()
    text = card.inner_text()
    assert CHECK in text and "NOT SAFE YET: peak so far" in text
    assert "Check the meat at rib end with a thermometer and enter reading. No reading for 13 min. Last 110.0°F." in text
    assert card.locator(".status.good").count() == 0 and card.locator("a", has_text="Results").count() == 0
    other = page.locator(f'article[data-cook="{beef}"]')
    assert other.locator(".status").inner_text() != CHECK and other.locator(".note").count() == 0
    assert "served" in other.inner_text().lower() and other.locator("a", has_text="Results").count() == 1
    assert not problems, problems
    page.close()
