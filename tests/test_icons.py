"""The icon set (web/js/icons.js, web/icons) fits the app: theme colors, the app's cuts, and a favicon on every page in web/."""
import json
import re
from pathlib import Path

import pytest

from roastcmd.profiles import CUTS

WEB = Path(__file__).resolve().parents[1] / "web"
JS = (WEB / "js" / "icons.js").read_text(encoding="utf-8")
ICONS_JS, CUTS_JS = JS.split("export const CUTS", 1)
PAGES = sorted(p for p in WEB.glob("*.html"))
COLORS = json.loads((WEB / "tokens" / "tokens.json").read_text(encoding="utf-8"))["color"]

# The drawing's own colors, which are not tokens: ground, passed segment, now segment, outline, crust, bone.
ARTWORK = {"#0b2a1b", "#1c4630", "#ff5a47", "#1c0f0a", "#d9923c", "#f6efdc"}
# The core tokens each file in web/icons is drawn with, beside ARTWORK. These files cannot read the page's CSS variables.
FILE_COLORS = {
    "app-icon.svg": {"phosphor.500", "red.700"},   # time left, meat
    "app-icon-maskable.svg": {"phosphor.500", "red.700"},
    "favicon.svg": {"phosphor.500", "red.700"},
}


def test_icons_have_no_color_of_their_own():
    """A fixed color would not follow Night, Day and High contrast."""
    assert set(re.findall(r'fill="([^"]+)"', JS)) <= {"currentColor", "none"}
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", JS)


def _token(name):
    node = COLORS
    for part in name.split("."):
        node = node[part]
    return node["$value"].lower()


def test_every_standalone_icon_has_its_tokens_listed():
    assert {p.name for p in (WEB / "icons").glob("*.svg")} == set(FILE_COLORS)


@pytest.mark.parametrize("name", FILE_COLORS)
def test_standalone_icons_use_exactly_their_token_and_artwork_colors(name):
    """A token change fails here instead of leaving the app icon and favicon behind."""
    svg = (WEB / "icons" / name).read_text(encoding="utf-8")
    used = {c.lower() for c in re.findall(r'(?<=fill=")[^"]+|(?<=stroke=")[^"]+|#[0-9a-fA-F]{3,8}\b', svg)}
    assert used == {_token(t) for t in FILE_COLORS[name]} | ARTWORK, "run scripts/build_icons.py (docs/DESIGN_SYSTEM.md, Icons)"


def test_cut_pictures_are_named_by_real_cut_ids():
    drawn = set(re.findall(r"^  (\w+): 'M", CUTS_JS, re.M))
    assert drawn and drawn <= set(CUTS)


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_every_page_has_a_favicon_that_exists(page):
    links = re.findall(r'<link rel="(?:apple-touch-)?icon" href="([^"]+)"', page.read_text(encoding="utf-8"))
    assert len(links) == 3
    assert [h for h in links if not (page.parent / h).is_file()] == []


def test_the_dashboard_uses_icons_that_exist():
    used = set(re.findall(r"\bicon\('([\w-]+)'\)", (WEB / "js" / "index.js").read_text(encoding="utf-8")))
    assert {"enlarge", "shrink"} <= used <= set(re.findall(r"^  '([\w-]+)':", ICONS_JS, re.M))
    assert "css/icons.css" in (WEB / "index.html").read_text(encoding="utf-8")


def test_the_menu_uses_icons_that_exist_on_pages_that_load_their_css():
    """icon() returns nothing for an unknown name, and an icon without css/icons.css has no size."""
    nav = (WEB / "js" / "nav.js").read_text(encoding="utf-8")
    used = set(re.findall(r"svg\('([\w-]+)'\)", nav)) | set(re.findall(r"item\('[\w-]+', '[^']+', '([\w-]+)'", nav))
    used |= set(re.findall(r"item\('cook:'.*?, '([\w-]+)',", nav))   # a running cook: its id and label are not literals
    assert {"menu", "settings", "home", "faq", "cook"} <= used
    assert used <= set(re.findall(r"^  '([\w-]+)':", ICONS_JS, re.M))
    pages = [p for p in PAGES if "css/nav.css" in p.read_text(encoding="utf-8")]
    assert pages and [p.name for p in pages if "css/icons.css" not in p.read_text(encoding="utf-8")] == []
