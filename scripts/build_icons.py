"""Redraw the app icon and favicon in web/icons/ from the colors in web/tokens/tokens.json.

    python scripts/build_icons.py          # recolor the SVG files, then redraw the PNG and ICO files
    python scripts/build_icons.py --check  # exit 1 if an SVG color is not its token's (no browser needed, for CI)

Run it only when a color token the icons use changes (tests/test_icons.py fails). It is not a build step.
The SVG files cannot read the page's CSS variables, so their colors are typed in. Each color is found by its
place in the file: the order in which the colors first appear, listed in FILES below. The PNG and ICO files are
drawn from the SVG files with Chromium through Playwright (requirements-browser.txt, not requirements.txt):

    python -m pip install -r requirements-browser.txt && python -m playwright install chromium
"""
import json
import re
import struct
import sys
from urllib.parse import quote
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOKENS = ROOT / "web" / "tokens" / "tokens.json"
ICONS = ROOT / "web" / "icons"

# The core token behind each color, in the order the colors first appear in the file. Keep the sets in step with
# FILE_TOKENS in tests/test_icons.py.
FILES = {
    "app-icon.svg": ["black", "red.700", "phosphor.500", "phosphor.600", "phosphor.300"],   # page, first cell, lit cells, dim cells, roast
    "app-icon-maskable.svg": ["black", "red.700", "phosphor.500", "phosphor.600", "phosphor.300"],
    "favicon.svg": ["black", "phosphor.500", "red.700"],
}
# (output file, SVG it is drawn from, size in px)
PNGS = [
    ("apple-touch-icon.png", "app-icon.svg", 180),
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


def recolor(svg: str, tokens: list[str]) -> str:
    """The SVG with its colors replaced by the tokens' values. Fails if the file does not have one color per token."""
    found = []
    for c in COLOR.findall(svg):
        if c.lower() not in [f.lower() for f in found]:
            found.append(c)
    if len(found) != len(tokens):
        raise SystemExit(f"expected {len(tokens)} colors, found {len(found)}: {found}. Fix the SVG by hand, then run this again.")
    by_old = {old.lower(): token(t) for old, t in zip(found, tokens)}
    return COLOR.sub(lambda m: by_old[m.group(0).lower()], svg)


def svg_texts() -> dict[str, str]:
    return {name: recolor((ICONS / name).read_text(encoding="utf-8"), toks) for name, toks in FILES.items()}


def ico(images: list[tuple[int, bytes]]) -> bytes:
    """An ICO file holding PNG images (size, png bytes)."""
    head = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries, body = b"", b""
    for size, png in images:
        entries += struct.pack("<BBBBHHII", size, size, 0, 0, 1, 32, len(png), offset + len(body))
        body += png
    return head + entries + body


def draw(svg: str, size: int, transparent=False) -> bytes:
    """The SVG as a PNG of size x size, drawn by Chromium."""
    from playwright.sync_api import sync_playwright
    html = f'<body style="margin:0;background:none"><img style="display:block" width="{size}" height="{size}" src="data:image/svg+xml,{quote(svg)}">'
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": size, "height": size}, device_scale_factor=1)
        page.set_content(html)
        page.wait_for_function("document.images[0].naturalWidth > 0")
        png = page.screenshot(omit_background=transparent)
        browser.close()
    return png


def main() -> int:
    texts = svg_texts()
    if "--check" in sys.argv:
        return 0 if all((ICONS / n).read_text(encoding="utf-8") == t for n, t in texts.items()) else 1
    for name, text in texts.items():
        (ICONS / name).write_text(text, encoding="utf-8", newline="")
    for out, src, size in PNGS:
        (ICONS / out).write_bytes(draw(texts[src], size))
    (ICONS / "favicon.ico").write_bytes(ico([(s, draw(texts["favicon.svg"], s, transparent=True)) for s in ICO_SIZES]))
    print(f"wrote {len(texts)} SVG, {len(PNGS)} PNG and 1 ICO file in {ICONS.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
