"""The 3D cuts (web/roast3d/cuts3d.js, one data file per animal): the clip ends with the pieces apart, every section can be picked by pointer and
keyboard, the names stay readable on a phone, and reduced motion skips the clip."""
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
BIRD = {"bird-breast", "bird-body", "bird-wing", "bird-thigh", "bird-drumstick"}
# the section ids of the Cuts page (#576), without its whole pig and whole lamb; and a few cuts each animal must have
SECTIONS = {
    "beef": {"chuck", "rib", "short-loin", "sirloin", "round", "brisket", "shank", "plate", "flank"},
    "pork": {"pork-shoulder", "pork-rib", "pork-loin", "pork-belly", "pork-leg"},
    "lamb": {"lamb-shoulder", "lamb-rack", "lamb-loin", "lamb-leg", "lamb-breast", "lamb-shank"},
    "chicken": BIRD,
    "turkey": BIRD,
    "kangaroo": {"kangaroo-shoulder", "kangaroo-loin", "kangaroo-leg", "kangaroo-tail"},
    "frog": {"frog-body", "frog-leg"},
    "alligator": {"alligator-head", "alligator-neck", "alligator-back", "alligator-ribs", "alligator-tail", "alligator-leg"},
    "ostrich": BIRD - {"bird-breast"},      # the breast plate has no cut
    "trex": BIRD,
}
COUNTS = {"beef": 27, "pork": 19, "lamb": 13, "chicken": 10, "turkey": 10}
MUST = {
    "beef": {"tri-tip", "prime-rib", "top-loin"}, "pork": {"rib-roast", "loin-roast", "boston-butt", "belly", "st-louis-ribs", "spare-ribs", "inside-ham", "outside-ham", "ham-tip"},
    "lamb": {"rack", "leg-butt", "leg-shank", "fore-shank"}, "chicken": {"breast", "thigh", "drumstick"}, "turkey": {"breast", "thigh", "drumstick"},
}
# every cut of the novelty animals, by section: the Cuts page looks cuts up by id
EXACT = {
    "kangaroo": {
        "kangaroo-shoulder": {"forequarter": "Forequarter"},
        "kangaroo-loin": {"loin": "Loin", "tenderloin": "Tenderloin", "long-fillet": "Long fillet", "striploin": "Striploin"},
        "kangaroo-leg": {"rump": "Rump", "silverside": "Silverside", "knuckle": "Knuckle", "topside": "Topside", "shank": "Shank"},
        "kangaroo-tail": {"tail": "Tail"},
    },
    "frog": {"frog-body": {"back": "Back", "front-leg": "Front leg"}, "frog-leg": {"thigh": "Thigh", "calf": "Calf"}},
    "alligator": {
        "alligator-head": {"jowl": "Jowl"}, "alligator-neck": {"neck": "Neck"}, "alligator-ribs": {"ribs": "Ribs"},
        "alligator-back": {"backstrap": "Backstrap", "tenderloin": "Tenderloin"},
        "alligator-tail": {"tail-meat": "Tail meat", "tail-tender": "Tail tender"},
        "alligator-leg": {"wing": "Wing (front leg)", "back-leg": "Back leg"},
    },
    "ostrich": {
        "bird-body": {"neck": "Neck", "back-tender": "Back tender"}, "bird-wing": {"wing": "Wing"},
        "bird-thigh": {"oyster": "Oyster", "top-strip": "Top strip", "outside-thigh": "Outside thigh", "fan": "Fan", "outside-strip": "Outside strip",
                       "inside-strip": "Inside strip", "tip": "Tip"},
        "bird-drumstick": {"mid-leg": "Mid leg", "outside-leg": "Outside leg", "inside-leg": "Inside leg"},
    },
    "trex": {
        "bird-body": {"neck": "Neck", "back": "Back", "parsons-nose": "Parson's nose"},
        "bird-breast": {"wishbone": "Wishbone", "breast": "Breast", "tender": "Tender"},
        "bird-wing": {"drumette": "Drumette", "flat": "Flat", "wing-tip": "Wing tip"},
        "bird-thigh": {"thigh": "Thigh"}, "bird-drumstick": {"drumstick": "Drumstick"},
    },
}
SHOWN = "bs => bs.filter(b => b.offsetParent)"
APART = "viewer.state.apart === 1 && !viewer.state.playing"
SETTLED = "viewer.state.settled"


class _Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass


class _Server(http.server.ThreadingHTTPServer):
    request_queue_size = 64      # a page asks for its modules at once; with the usual 5, Windows refuses some and the page never starts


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


def _open(browser, site, query, w=960, h=540, **ctx):
    page = browser.new_page(viewport={"width": w, "height": h}, **ctx)
    page.problems = []
    page.on("pageerror", lambda e: page.problems.append(str(e)))
    page.goto(f"{site}/roast3d/cuts3d.html?quality=low&still&{query}")
    page.wait_for_selector("body[data-ready='1']")
    return page


def test_the_clip_starts_whole_and_a_pick_during_it_ends_it(browser, site):
    page = _open(browser, site, "frame=60")
    assert page.evaluate("viewer.state.apart") == 0
    assert not page.is_visible(".cut-labels button[data-id=tri-tip]")   # no names on the whole animal
    page.evaluate("viewer.select('tri-tip')")
    page.wait_for_function(APART)
    assert page.evaluate("viewer.state.selected") == "tri-tip" and page.inner_text("#picked") == "Tri-tip"
    assert not page.problems, page.problems
    page.close()


@pytest.mark.parametrize("animal", SECTIONS)
def test_every_cut_has_one_name_and_works_from_the_keyboard(browser, site, animal):
    page = _open(browser, site, f"noplay&animal={animal}")
    page.wait_for_function(APART)
    ids = page.eval_on_selector_all(".cut-labels button", SHOWN + ".map(b => b.dataset.id)")
    cuts = page.evaluate("viewer.cuts")
    assert {c["section"] for c in cuts} == SECTIONS[animal]
    if animal in EXACT:
        assert sorted((c["section"], c["id"], c["name"]) for c in cuts) == sorted((s, i, n) for s, named in EXACT[animal].items() for i, n in named.items())
    else:
        assert MUST[animal] <= {c["id"] for c in cuts} and len(cuts) == COUNTS[animal]
    assert sorted(ids) == sorted(c["id"] for c in cuts) and len(set(ids)) == len(ids)
    for i in ids:
        page.focus(f".cut-labels button[data-id='{i}']")
        page.keyboard.press("Enter")
        assert page.evaluate("viewer.state.selected") == i
        assert page.get_attribute(f".cut-labels button[data-id='{i}']", "aria-pressed") == "true"
    page.keyboard.press("Enter")   # again lets go
    assert page.evaluate("viewer.state.selected") is None
    assert not page.problems, page.problems
    page.close()


def test_a_click_on_the_model_picks_a_cut(browser, site):
    page = _open(browser, site, "noplay")
    page.wait_for_function(APART)
    end = page.evaluate("""() => { const i = [...document.querySelectorAll('.cut-labels button')].findIndex(b => b.dataset.id === 'neck');
        return document.querySelectorAll('.cut-labels svg path')[i].getAttribute('d'); }""")
    x, y = map(float, end.split("L")[1].split("m")[0].split())     # its leader line ends in the middle of the neck
    page.mouse.click(x, y)
    assert page.evaluate("viewer.state.selected") == "neck"
    page.close()


@pytest.mark.parametrize("animal", SECTIONS)
@pytest.mark.parametrize("w,h", [(390, 700), (560, 420), (640, 480), (1280, 720)])
def test_the_names_are_on_screen_and_do_not_overlap(browser, site, w, h, animal):
    page = _open(browser, site, f"noplay&animal={animal}", w, h)
    page.wait_for_function(SETTLED)
    assert page.locator(".cut-labels button:visible").count() == (len(SECTIONS[animal]) if w < 560 else len(page.evaluate("viewer.cuts")))
    r = page.eval_on_selector_all(".cut-labels button", SHOWN + ".map(b => { const r = b.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; })")
    assert all(a >= 0 and b >= 0 and c <= w and d <= h for a, b, c, d in r), r
    assert not [1 for i, p in enumerate(r) for q in r[i + 1:] if p[0] < q[2] and q[0] < p[2] and p[1] < q[3] and q[1] < p[3]], r
    page.close()


@pytest.mark.parametrize("animal", ["beef", "pork", "lamb", "chicken", "turkey"])
@pytest.mark.parametrize("w,h", [(640, 480), (900, 675)])
def test_the_names_stay_clear_of_the_animal_and_each_other_through_the_sway(browser, site, w, h, animal):
    """The box of the Cuts page on a PC, and a larger one: every cut is named on the whole animal at both ends of the sway."""
    page = _open(browser, site, f"noplay&animal={animal}", w, h)
    page.wait_for_function(SETTLED)
    for drag in (0.3, -0.6):   # the sway is 0.3 rad to each side; a drag turns the model by 4 rad per width
        page.mouse.move(w / 2, h / 2)
        page.mouse.down()
        page.mouse.move(w / 2 + drag / 4 * w, h / 2, steps=3)
        page.mouse.up()
        page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
        boxes = page.eval_on_selector_all(".cut-labels button", SHOWN + ".map(b => { const r = b.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; })")
        assert len(boxes) == COUNTS[animal]
        assert all(a >= 0 and b >= 0 and c <= w and d <= h for a, b, c, d in boxes), boxes
        assert page.evaluate(OVERLAPS) == 0
        above, below = [b[3] for b in boxes if b[1] < h / 2], [b[1] for b in boxes if b[1] >= h / 2]
        assert min(below) - max(above) > h * 0.4, boxes   # the rows leave the middle of the view to the animal
    page.close()


# the hovered name, where it is in each of 12 frames
STILL = """async id => {
    const b = document.querySelector(`.cut-labels button[data-id='${id}']`), seen = new Set();
    for (let i = 0; i < 12; i++) { await new Promise(r => requestAnimationFrame(r)); seen.add(b.style.transform); }
    return [b.matches(':hover'), seen.size];
}"""


@pytest.mark.parametrize("animal", ["beef", "pork", "lamb", "chicken", "turkey"])
def test_a_name_stays_under_the_pointer_and_a_click_picks_that_cut(browser, site, animal):
    """A lit piece moves out a little. Its name must not follow: Rib roast and Baby back ribs traded rows under the pointer."""
    page = _open(browser, site, f"noplay&animal={animal}", 640, 480, reduced_motion="reduce")
    page.wait_for_function(SETTLED)
    for i in page.evaluate("viewer.cuts.map(c => c.id)"):
        r = page.locator(f".cut-labels button[data-id='{i}']").bounding_box()
        x, y = r["x"] + r["width"] / 2, r["y"] + r["height"] / 2
        page.mouse.move(x, y)
        assert page.evaluate(STILL, i) == [True, 1], i
        page.mouse.down()
        page.mouse.up()
        assert page.evaluate("viewer.state.selected") == i
        page.evaluate("viewer.select(null)")
        page.mouse.move(2, 478)
    page.close()


def test_the_names_keep_their_rows_through_the_sway(browser, site):
    page = _open(browser, site, "noplay&animal=beef", 640, 480)
    page.wait_for_function(SETTLED)
    page.evaluate("""() => { const raf = requestAnimationFrame;
        window.orders = new Set(); viewer.setAutoRotate(true);
        const look = () => { orders.add([...document.querySelectorAll('.cut-labels button')].filter(b => b.offsetParent)
            .map(b => [b.dataset.id, b.getBoundingClientRect()]).sort((p, q) => p[1].top - q[1].top || p[1].left - q[1].left).map(p => p[0]).join()); raf(look); };
        raf(look); }""")
    page.wait_for_timeout(10000)     # past one end of the sway (4.5 s) and through the middle
    assert page.evaluate("orders.size") == 1
    page.close()


RED_AT_THE_RIBS = """async id => {
    viewer.select(id);
    await new Promise(r => requestAnimationFrame(r));
    return new Promise(done => requestAnimationFrame(() => {       // after the viewer's own frame, while its picture is still there
        const src = document.querySelector('#view canvas'), c = new OffscreenCanvas(src.width, src.height).getContext('2d');
        c.drawImage(src, 0, 0);
        const labels = [...document.querySelectorAll('.cut-labels button')], i = labels.findIndex(b => b.dataset.id === 'st-louis-ribs');
        const [x, y] = document.querySelectorAll('.cut-labels svg path')[i].getAttribute('d').split('L')[1].split('m')[0].split(' ').map(Number);
        const k = src.width / src.clientWidth, d = c.getImageData(x * k - 15, y * k - 8, 30, 16).data;
        let sum = 0;
        for (let j = 0; j < d.length; j += 4) sum += d[j];
        done(sum / (d.length / 4));
    }));
}"""


def test_spare_ribs_light_up_the_st_louis_ribs_they_contain(browser, site):
    page = _open(browser, site, "noplay&animal=pork", reduced_motion="reduce")
    page.wait_for_function(SETTLED)
    spare, louis, belly = (page.evaluate(RED_AT_THE_RIBS, i) for i in ("spare-ribs", "st-louis-ribs", "belly"))
    assert abs(spare - louis) < 15 and belly < 0.75 * spare, (spare, louis, belly)   # lit by both, dimmed by another cut
    page.close()


def test_the_cuts_page_names_every_pork_cut_on_a_pc_and_escape_goes_back_to_the_same_section(browser, site):
    page = browser.new_page(viewport={"width": 1920, "height": 1000}, reduced_motion="reduce")
    page.goto(f"{site}/cuts.html?fixture=1")
    page.click("#animals button[data-animal=pork]")
    page.wait_for_selector("#model3d[data-animal=pork] #view3d button[data-id=st-louis-ribs]")
    assert page.eval_on_selector_all("#view3d button", SHOWN + ".length") == COUNTS["pork"]
    page.click("#view3d button[data-id=ham-tip]")
    assert page.get_attribute("#card", "data-open") == "pork-leg"
    page.keyboard.press("Escape")
    page.wait_for_function("document.activeElement.closest('#view3d') && document.activeElement.dataset.section === 'pork-leg'")
    assert page.eval_on_selector_all("#view3d button", SHOWN + ".length") == COUNTS["pork"]   # the whole pig again
    page.close()


def test_on_a_phone_a_section_opens_into_its_cuts(browser, site):
    page = _open(browser, site, "noplay", 390, 700)
    page.wait_for_function(APART)
    page.click(".cut-labels button[data-section=sirloin]")
    page.wait_for_selector(".cut-labels button[data-id=tri-tip]")
    assert set(page.eval_on_selector_all(".cut-labels button", SHOWN + ".map(b => b.textContent)")) == {"Top sirloin", "Picanha", "Tri-tip", "Bavette"}
    page.select_option("#section", "")   # back to the whole animal
    page.wait_for_selector(".cut-labels button[data-section=sirloin]")
    page.close()


def test_reduced_motion_shows_the_pieces_without_the_clip(browser, site):
    page = _open(browser, site, "", reduced_motion="reduce")
    assert page.evaluate(APART)
    page.click("#apart")
    assert page.evaluate("viewer.state.apart") == 0   # at once
    page.close()


def test_the_animal_menu_opens_another_animal(browser, site):
    page = _open(browser, site, "noplay&pick=tri-tip")
    page.select_option("#animal", "lamb")
    page.wait_for_function("window.viewer?.cuts.some(c => c.id === 'rack')")
    assert page.evaluate("viewer.state.selected") is None and page.input_value("#animal") == "lamb"
    page.close()


def test_the_beef_only_module_still_works(browser, site):
    page = _open(browser, site, "noplay")
    got = page.evaluate("""async () => {
        const m = await import('./cow.js'), box = document.body.appendChild(document.createElement('div'));
        box.style.cssText = 'width:400px;height:300px';
        const cow = m.createCow(box, { play: false, quality: 'low' });
        cow.select('tri-tip');
        const out = [m.CUTS.length, m.SECTIONS.length, cow.state.selected, m.COW_CLIP_S > 0];
        cow.dispose();
        return [...out, box.children.length];
    }""")
    assert got == [27, 9, "tri-tip", True, 0]
    page.close()


OVERLAPS = """() => { const r = [...document.querySelectorAll('.cut-labels button')].filter(b => b.offsetParent).map(b => b.getBoundingClientRect());
    return r.flatMap((p, i) => r.slice(i + 1).filter(q => p.left < q.right && q.left < p.right && p.top < q.bottom && q.top < p.bottom)).length; }"""


@pytest.mark.parametrize("query", ["animal=beef&section=chuck", "animal=pork&section=pork-leg"])
def test_turning_a_phone_keeps_the_names_apart(browser, site, query):
    page = _open(browser, site, query, 390, 844)
    page.wait_for_function(SETTLED)
    page.set_viewport_size({"width": 844, "height": 390})
    page.wait_for_function("document.querySelector('#view canvas').width === 844 && " + SETTLED)
    assert page.evaluate(OVERLAPS) == 0
    page.select_option("#section", "")
    page.wait_for_function(SETTLED)
    assert page.evaluate(OVERLAPS) == 0
    page.close()


def test_the_host_hears_every_change_and_nothing_else(browser, site):
    page = _open(browser, site, "noplay")
    got = page.evaluate("""async () => {
        const { createCuts } = await import('./cuts3d.js'), { PORK } = await import('./animals/pork.js');
        const box = document.body.appendChild(document.createElement('div')), log = [];
        box.style.cssText = 'width:400px;height:300px';
        const cuts = createCuts(box, PORK, { quality: 'low', onSelect: (...a) => log.push(['select', ...a]), onFocus: a => log.push(['focus', a]) });
        const atStart = log.length;
        cuts.focus('pork-loin'); cuts.select('tenderloin'); cuts.select('belly'); cuts.select('belly'); cuts.focus(null);
        cuts.dispose();
        return [atStart, log];
    }""")
    assert got == [0, [["focus", "pork-loin"], ["select", "tenderloin", "pork-loin"], ["focus", "pork-belly"], ["select", "belly", "pork-belly"],
                       ["select", None, None], ["focus", None]]]
    page.close()


def test_the_section_menu_follows_a_pick_in_another_section(browser, site):
    page = _open(browser, site, "section=sirloin")
    page.evaluate("viewer.select('neck')")
    assert page.input_value("#section") == "chuck" and page.inner_text("#picked") == "Neck"
    page.close()


def test_the_keyboard_stays_on_the_names_when_a_section_opens(browser, site):
    page = _open(browser, site, "noplay", 390, 700)
    page.wait_for_function(APART)
    page.focus(".cut-labels button[data-section=sirloin]")
    page.keyboard.press("Enter")
    assert page.evaluate("document.activeElement.dataset.id") == "top-sirloin"
    page.close()


def test_dispose_frees_the_graphics_context(browser, site):
    page = _open(browser, site, "noplay")
    lost = page.evaluate("""async () => {
        const { createCuts } = await import('./cuts3d.js'), { LAMB } = await import('./animals/lamb.js');
        const box = document.body.appendChild(document.createElement('div'));
        box.style.cssText = 'width:200px;height:150px';
        const held = [];
        for (let i = 0; i < 20; i++) {
            const cuts = createCuts(box, LAMB, { play: false, quality: 'low' }), gl = box.querySelector('canvas').getContext('webgl2');
            cuts.dispose(); held.push(gl);
        }
        return [held.every(gl => gl.isContextLost()), document.querySelector('#view canvas').getContext('webgl2').isContextLost()];
    }""")
    assert lost == [True, False]
    page.close()
