"""Redraw the app icon and favicon in web/icons/ from the colors in web/tokens/tokens.json.

    python scripts/build_icons.py          # recolor the SVG files, then redraw the PNG and ICO files
    python scripts/build_icons.py --check  # exit 1 if an SVG color is not its token's (no browser needed, for CI)

Run it only when a color token the icons use changes (tests/test_icons.py fails). It is not a build step.
The SVG files cannot read the page's CSS variables, so their colors are typed in. Each color is found by its
place in the file: the order in which the colors first appear, listed in FILES below. The PNG and ICO files are
drawn from the SVG files with Chromium through Playwright (requirements-browser.txt, not requirements.txt):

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
    values: dict[str, str] = {}
    for t in tokens:
        same = values.get(token(t).lower())
        if same:
            raise SystemExit(f"{same} and {t} have the same value, {token(t)}. Give them different values, then run this again.")
        values[token(t).lower()] = t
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


class BrowserMissing(Exception):
    """Playwright or its Chromium is not installed."""


INSTALL = "python -m pip install -r requirements-browser.txt && python -m playwright install chromium"
# Chromium saves a screenshot as RGB, which Windows' image decoder rejects inside an ICO. A canvas gives RGBA.
CANVAS = """async ([src, size]) => {
    const img = new Image();
    img.src = src;
    await img.decode();
    const c = document.createElement('canvas');
    c.width = size; c.height = size;   // not the SVG's natural size, which is 150
    c.getContext('2d').drawImage(img, 0, 0, size, size);
    return c.toDataURL('image/png');
}"""


def draw_all(jobs: list[tuple[str, int, bool]]) -> list[bytes]:
    """Draw each (svg, size, rgba) as a size x size PNG with one Chromium. rgba=True gives PNG color type 6."""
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
        for svg, size, rgba in jobs:
            src = f"data:image/svg+xml,{quote(svg)}"
            page = browser.new_page(viewport={"width": size, "height": size}, device_scale_factor=1)
            if rgba:
                page.set_content("<body></body>")   # the canvas needs a page, not a screenshot
                data = page.evaluate(CANVAS, [src, size])
                out.append(base64.b64decode(data.split(",", 1)[1]))
            else:
                page.set_content(f'<body style="margin:0"><img style="display:block" width="{size}" height="{size}" src="{src}">')
                page.wait_for_function("document.images[0].naturalWidth > 0")
                out.append(page.screenshot())
            page.close()
        return out
    finally:
        browser.close()
        p.stop()


def draw(svg: str, size: int, rgba=False) -> bytes:
    """The SVG as a PNG of size x size, drawn by Chromium."""
    return draw_all([(svg, size, rgba)])[0]


def main() -> int:
    texts = svg_texts()   # fails here, before any file is written, if two tokens in a file share a value
    if "--check" in sys.argv:
        stale = [n for n, t in texts.items() if (ICONS / n).read_text(encoding="utf-8") != t]
        for n in stale:
            print(f"{n} does not match the color tokens. Run: python scripts/build_icons.py", file=sys.stderr)
        return 1 if stale else 0
    jobs = [(texts[src], size, False) for _, src, size in PNGS] + [(texts["favicon.svg"], s, True) for s in ICO_SIZES]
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
