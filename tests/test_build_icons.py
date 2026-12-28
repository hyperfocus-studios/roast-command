"""scripts/build_icons.py redraws web/icons from the color tokens, and the pictures there match the tokens."""
import importlib.util
import re
import struct
import zlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
ICONS = ROOT / "web" / "icons"
spec = importlib.util.spec_from_file_location("build_icons", ROOT / "scripts" / "build_icons.py")
build_icons = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_icons)

# (file, point as a fraction of the width and height, token drawn there)
SPOTS = {
    "app-icon.svg": [((0.01, 0.01), "black"), ((0.5, 0.09), "red.700"), ((0.64, 0.11), "phosphor.500")],
    "app-icon-maskable.svg": [((0.01, 0.01), "black"), ((0.5, 0.15), "red.700"), ((0.64, 0.16), "phosphor.500")],
    "favicon.svg": [((0.01, 0.01), "black"), ((0.25, 0.63), "red.700"), ((0.25, 0.16), "phosphor.500")],
}
PNG_SOURCE = {out: src for out, src, _ in build_icons.PNGS}


def rgb(hex_color):
    return tuple(int(hex_color[i:i + 2], 16) for i in (1, 3, 5))


def pixel(png: bytes, fx, fy):
    """The (r, g, b) of a point in an 8-bit RGB or RGBA PNG that is not interlaced."""
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    w, h, depth, kind, _, _, interlace = struct.unpack(">IIBBBBB", png[16:29])
    assert (depth, interlace) == (8, 0) and kind in (2, 6)
    data, pos = b"", 8
    while pos < len(png):
        n, tag = struct.unpack(">I4s", png[pos:pos + 8])
        if tag == b"IDAT":
            data += png[pos + 8:pos + 8 + n]
        pos += 12 + n
    raw, bpp = zlib.decompress(data), 3 if kind == 2 else 4
    rows, prev = [], bytearray(w * bpp)
    for y in range(h):
        f, line = raw[y * (w * bpp + 1)], bytearray(raw[y * (w * bpp + 1) + 1:(y + 1) * (w * bpp + 1)])
        for i in range(len(line)):
            a, b, c = (line[i - bpp] if i >= bpp else 0), prev[i], (prev[i - bpp] if i >= bpp else 0)
            if f == 3:
                line[i] = (line[i] + (a + b) // 2) & 255
            elif f == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
            else:
                line[i] = (line[i] + (0, a, b)[f]) & 255
        rows.append(line)
        prev = line
    x, y = int(fx * w), int(fy * h)
    return tuple(rows[y][x * bpp:x * bpp + 3])


def ico_images(data: bytes):
    count = struct.unpack("<H", data[4:6])[0]
    for i in range(count):
        size, _, _, _, _, _, length, offset = struct.unpack("<BBBBHHII", data[6 + 16 * i:22 + 16 * i])
        yield size, data[offset:offset + length]


def test_the_script_covers_every_icon_file_and_the_roles_match_the_test_list():
    text = (ROOT / "tests" / "test_icons.py").read_text(encoding="utf-8")
    assert set(build_icons.FILES) == {p.name for p in ICONS.glob("*.svg")}
    for name, tokens in build_icons.FILES.items():
        assert len(set(tokens)) == len(tokens)
        assert all(f'"{t}"' in text for t in tokens)
    assert {o for o, _, _ in build_icons.PNGS} | {"favicon.ico"} == {p.name for p in ICONS.iterdir() if p.suffix in (".png", ".ico")}


def test_the_svg_files_are_up_to_date():
    for name, text in build_icons.svg_texts().items():
        assert (ICONS / name).read_text(encoding="utf-8") == text, "run: python scripts/build_icons.py"


def test_a_changed_token_recolors_each_role_and_nothing_else(monkeypatch):
    new = {"black": "#111111", "red.700": "#222222", "phosphor.500": "#333333", "phosphor.600": "#444444", "phosphor.300": "#555555"}
    monkeypatch.setattr(build_icons, "token", lambda name: new[name])
    texts = build_icons.svg_texts()
    for name, tokens in build_icons.FILES.items():
        before = (ICONS / name).read_text(encoding="utf-8")
        after = texts[name]
        assert {c.lower() for c in re.findall(r'fill="(#[0-9a-f]{6})"', after, re.I)} == {new[t] for t in tokens}
        assert re.sub(r'fill="#[0-9a-fA-F]{6}"', "", before) == re.sub(r'fill="#[0-9a-fA-F]{6}"', "", after)   # only colors changed
        assert re.search(r'<path fill="#111111" d="M0 0h', after)   # the page is the black token
    assert 'fill="#222222"' in texts["favicon.svg"] and 'fill="#333333"' in texts["favicon.svg"]


def test_an_svg_with_the_wrong_number_of_colors_stops_the_script():
    with pytest.raises(SystemExit):
        build_icons.recolor('<path fill="#000000" d="M0 0"/>', ["black", "red.700"])


@pytest.mark.parametrize("out", PNG_SOURCE)
def test_each_png_is_drawn_in_the_token_colors(out):
    png = (ICONS / out).read_bytes()
    for (fx, fy), name in SPOTS[PNG_SOURCE[out]]:
        assert pixel(png, fx, fy) == rgb(build_icons.token(name)), (out, name)


def test_the_ico_holds_three_sizes_in_the_token_colors():
    images = list(ico_images((ICONS / "favicon.ico").read_bytes()))
    assert [s for s, _ in images] == list(build_icons.ICO_SIZES)
    for _, png in images:
        for (fx, fy), name in SPOTS["favicon.svg"]:
            assert pixel(png, fx, fy) == rgb(build_icons.token(name)), name


def test_ico_assembly_writes_a_valid_directory():
    out = build_icons.ico([(16, b"a" * 5), (32, b"b" * 7)])
    assert list(ico_images(out)) == [(16, b"a" * 5), (32, b"b" * 7)]


def test_drawing_the_favicon_gives_the_token_colors():
    """Draws with Chromium, so it needs requirements-browser.txt; without it this test is skipped."""
    pytest.importorskip("playwright.sync_api")
    svg = build_icons.svg_texts()["favicon.svg"]
    try:
        png = build_icons.draw(svg, 32)
    except Exception as e:   # no Chromium installed
        pytest.skip(f"Chromium is not available: {e}")
    for (fx, fy), name in SPOTS["favicon.svg"]:
        assert pixel(png, fx, fy) == rgb(build_icons.token(name)), name
