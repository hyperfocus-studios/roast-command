"""Build the app icon and favicon in web/icons/ from their drawings and the colors in web/tokens/tokens.json.

    python scripts/build_icons.py          # write the SVG files, then redraw the PNG and ICO files
    python scripts/build_icons.py --check  # exit 1 if an SVG file is not what this script makes (no browser needed, for CI)

There are two drawings of the same roast and ring. The full one, docs/brand/selfhst/roast-command.svg (the selfh.st
listing), makes both app icons: change it there, never in web/icons/. The simplified one for 16 to 64 px is
web/icons/favicon.svg itself: browsers that take an SVG favicon use it at every size.

Run it only when a drawing or a color token the icons use changes (tests/test_icons.py fails). It is not a build step.
The SVG files cannot read the page's CSS variables, so their colors are typed in. Each color is found by its
place in the file: the order in which the colors first appear, listed in FILES below. The colors in ARTWORK belong to
the drawing, not to the app's look, and are not tokens. The PNG and ICO files are drawn from the SVG files with Chromium through Playwright (requirements-browser.txt, not requirements.txt):

    python -m pip install -r requirements-browser.txt && python -m playwright install chromium
"""
import base64
import json
import re
import struct
import sys
from urllib.parse import quote
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOKENS = ROOT / "web" / "tokens" / "tokens.json"
ICONS = ROOT / "web" / "icons"
FULL = ROOT / "docs" / "brand" / "selfhst" / "roast-command.svg"

# The drawing's own colors. They stay as they are when a token changes. Keep them in step with ARTWORK in tests/test_icons.py.
ARTWORK = {
    "ground": "#0B2A1B",
    "passed": "#1C4630",    # ring segments whose time has passed
    "now": "#FF5A47",       # the ring segment at 9 o'clock
    "outline": "#1C0F0A",
    "crust": "#D9923C",
    "bone": "#F6EFDC",      # and fat
}
# The core token or ARTWORK name behind each color, in the order the colors first appear in the file. Keep the sets in
# step with FILE_COLORS in tests/test_icons.py.
FULL_COLORS = ["ground", "phosphor.500", "now", "passed", "outline", "crust", "bone", "red.700"]   # phosphor: time left, red.700: meat
FILES = {
    "app-icon.svg": FULL_COLORS,
    "app-icon-maskable.svg": FULL_COLORS,
    "favicon.svg": ["ground", "phosphor.500", "now", "passed", "crust", "outline", "bone", "red.700"],
}
# Android crops a maskable icon to a circle as small as 80% of the width, and iOS fills transparent corners with black.
# So that version has the ground to the edges, and the ring (radius 238 of 512) scaled to fit inside the 80% (radius 204.8).
MASKABLE_SCALE = 0.84
# (output file, SVG it is drawn from, size in px)
PNGS = [
    ("apple-touch-icon.png", "app-icon-maskable.svg", 180),
    ("icon-192.png", "app-icon.svg", 192),
    ("icon-512.png", "app-icon.svg", 512),
    ("icon-maskable-512.png", "app-icon-maskable.svg", 512),
]
ICO_SIZES = (16, 32, 48)
COLOR = re.compile(r'(?<=fill=")#[0-9a-fA-F]{6}(?=")')


def token(name: str) -> str:
    node = json.loads(TOKENS.read_text(encoding="utf-8"))["color"]
    for part in name.split("."):
        node = node[part]
    return node["$value"]


def color(name: str) -> str:
    return ARTWORK[name] if name in ARTWORK else token(name)


def recolor(svg: str, tokens: list[str]) -> str:
    """The SVG with its token colors replaced by the tokens' values. `tokens` can also hold ARTWORK names.

    Fails if the file does not have one color per name, or has another color where an ARTWORK one belongs."""
    values: dict[str, str] = {}
    for t in tokens:
        same = values.get(color(t).lower())
        if same:
            raise SystemExit(f"{same} and {t} have the same value, {color(t)}. Give them different values, then run this again.")
        values[color(t).lower()] = t
    found = []
    for c in COLOR.findall(svg):
        if c.lower() not in [f.lower() for f in found]:
            found.append(c)
    if len(found) != len(tokens):
        raise SystemExit(f"expected {len(tokens)} colors, found {len(found)}: {found}. Fix the SVG by hand, then run this again.")
    for old, t in zip(found, tokens):
        if t in ARTWORK and old.lower() != ARTWORK[t].lower():
            raise SystemExit(f"expected {ARTWORK[t]} ({t}), found {old}. Fix the SVG by hand, or change ARTWORK, then run this again.")
    by_old = {old.lower(): color(t) for old, t in zip(found, tokens)}
    return COLOR.sub(lambda m: by_old[m.group(0).lower()], svg)


def maskable(svg: str) -> str:
    """The full drawing (512 x 512) made smaller, on a ground that fills the square."""
    head, rest = svg.split(">", 1)
    s = MASKABLE_SCALE
    move = round(256 * (1 - s), 2)
    ground = f'<path fill="{ARTWORK["ground"]}" d="M0 0h512v512H0z"/>'
    return f'{head}>{ground}<g transform="translate({move} {move}) scale({s})">{rest.replace("</svg>", "</g></svg>")}'


def svg_texts() -> dict[str, str]:
    """What each SVG file in web/icons/ should hold."""
    full = FULL.read_text(encoding="utf-8")
    drawings = {
        "app-icon.svg": full,
        "app-icon-maskable.svg": maskable(full),
        "favicon.svg": (ICONS / "favicon.svg").read_text(encoding="utf-8"),
    }
    return {name: recolor(drawings[name], names) for name, names in FILES.items()}


def ico(images: list[tuple[int, bytes]]) -> bytes:
    """An ICO file holding PNG images (size, png bytes)."""
    head = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries, body = b"", b""
    for size, png in images:
        entries += struct.pack("<BBBBHHII", size, size, 0, 0, 1, 32, len(png), offset + len(body))
        body += png
    return head + entries + body


class BrowserMissing(Exception):
    """Playwright or its Chromium is not installed."""


INSTALL = "python -m pip install -r requirements-browser.txt && python -m playwright install chromium"
# Chromium saves a screenshot as RGB: the corners outside the disc would be white, and Windows' image decoder rejects
# RGB inside an ICO. A canvas gives RGBA.
CANVAS = """async ([src, size]) => {
    const img = new Image();
    img.src = src;
    await img.decode();
    const c = document.createElement('canvas');
    c.width = size; c.height = size;   // not the SVG's natural size, which is 150
    c.getContext('2d').drawImage(img, 0, 0, size, size);
    return c.toDataURL('image/png');
}"""


def draw_all(jobs: list[tuple[str, int]]) -> list[bytes]:
    """Draw each (svg, size) as a size x size RGBA PNG (color type 6) with one Chromium."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        raise BrowserMissing(str(e)) from e
    p = sync_playwright().start()
    try:
        browser = p.chromium.launch()
    except Exception as e:
        p.stop()   # otherwise its asyncio loop keeps running and breaks later Playwright users
        if "Executable doesn't exist" in str(e):
            raise BrowserMissing(str(e).splitlines()[0]) from e
        raise
    try:
        out = []
        for svg, size in jobs:
            src = f"data:image/svg+xml,{quote(svg)}"
            page = browser.new_page(viewport={"width": size, "height": size}, device_scale_factor=1)
            page.set_content("<body></body>")   # the canvas needs a page, not a screenshot
            data = page.evaluate(CANVAS, [src, size])
            out.append(base64.b64decode(data.split(",", 1)[1]))
            page.close()
        return out
    finally:
        browser.close()
        p.stop()


def draw(svg: str, size: int) -> bytes:
    """The SVG as a PNG of size x size, drawn by Chromium."""
    return draw_all([(svg, size)])[0]


def main() -> int:
    texts = svg_texts()   # fails here, before any file is written, if two tokens in a file share a value
    if "--check" in sys.argv:
        stale = [n for n, t in texts.items() if (ICONS / n).read_text(encoding="utf-8") != t]
        for n in stale:
            print(f"{n} does not match its drawing or the color tokens. Run: python scripts/build_icons.py", file=sys.stderr)
        return 1 if stale else 0
    jobs = [(texts[src], size) for _, src, size in PNGS] + [(texts["favicon.svg"], s) for s in ICO_SIZES]
    try:
        drawn = draw_all(jobs)   # draw everything first, so a missing browser leaves every file as it was
    except BrowserMissing as e:
        print(f"Chromium is not available ({e}). Nothing was written. Install it with:\n    {INSTALL}", file=sys.stderr)
        return 1
    for name, text in texts.items():
        (ICONS / name).write_text(text, encoding="utf-8", newline="")
    for (out, _, _), png in zip(PNGS, drawn):
        (ICONS / out).write_bytes(png)
    (ICONS / "favicon.ico").write_bytes(ico(list(zip(ICO_SIZES, drawn[len(PNGS):]))))
    print(f"wrote {len(texts)} SVG, {len(PNGS)} PNG and 1 ICO file in {ICONS.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
