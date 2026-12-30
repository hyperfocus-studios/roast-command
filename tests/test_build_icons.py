"""scripts/build_icons.py redraws web/icons from its drawings and the color tokens, and the pictures there match them."""
import importlib.util
import math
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

# (file, point as a fraction of the width and height, color drawn there)
FULL_SPOTS = [((0.5, 0.017), "ground"), ((0.5, 0.09), "phosphor.500"), ((0.09, 0.5), "now"), ((0.29, 0.135), "passed"),
              ((0.62, 0.42), "crust"), ((0.53, 0.72), "outline"), ((0.48, 0.24), "bone"), ((0.35, 0.6), "red.700")]
SCALE = build_icons.MASKABLE_SCALE
SPOTS = {
    "app-icon.svg": FULL_SPOTS,
    "app-icon-maskable.svg": [((0.01, 0.01), "ground")] + [((0.5 + (x - 0.5) * SCALE, 0.5 + (y - 0.5) * SCALE), c) for (x, y), c in FULL_SPOTS],
    "favicon.svg": [((0.28, 0.28), "ground"), ((0.53, 0.09), "phosphor.500"), ((0.09, 0.53), "now"), ((0.22, 0.16), "passed"),
                    ((0.53, 0.53), "crust"), ((0.47, 0.22), "bone"), ((0.34, 0.53), "red.700")],   # the string is under 1 px wide at 16 px
}
NEW = {"red.700": "#222222", "phosphor.500": "#333333"}   # other values for the two tokens the icons use
PNG_SOURCE = {out: src for out, src, _ in build_icons.PNGS}


def rgb(hex_color):
    return tuple(int(hex_color[i:i + 2], 16) for i in (1, 3, 5))


def pixel(png: bytes, fx, fy):
    """The (r, g, b) or (r, g, b, a) of a point in an 8-bit RGB or RGBA PNG that is not interlaced."""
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
    return tuple(rows[y][x * bpp:x * bpp + bpp])


def without_colors(svg):
    return re.sub(r'fill="#[0-9a-fA-F]{6}"', "", svg)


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
        assert all(f'"{t}"' in text for t in tokens if t not in build_icons.ARTWORK)
    assert {c.lower() for c in build_icons.ARTWORK.values()} == {c for c in re.findall(r"#[0-9a-f]{6}", text)}
    assert {o for o, _, _ in build_icons.PNGS} | {"favicon.ico"} == {p.name for p in ICONS.iterdir() if p.suffix in (".png", ".ico")}


def test_the_svg_files_are_up_to_date():
    for name, text in build_icons.svg_texts().items():
        assert (ICONS / name).read_text(encoding="utf-8") == text, "run: python scripts/build_icons.py"


def test_the_app_icons_are_the_selfhst_drawing():
    """One source: only a token color may differ from docs/brand/selfhst/roast-command.svg."""
    full = without_colors(build_icons.FULL.read_text(encoding="utf-8"))
    assert without_colors((ICONS / "app-icon.svg").read_text(encoding="utf-8")) == full
    assert full.split(">", 1)[1].strip().removesuffix("</svg>") in without_colors((ICONS / "app-icon-maskable.svg").read_text(encoding="utf-8"))


def test_check_fails_when_the_selfhst_drawing_changes(monkeypatch, tmp_path, capsys):
    changed = tmp_path / "full.svg"
    changed.write_text(build_icons.FULL.read_text(encoding="utf-8").replace('r="256"', 'r="250"'), encoding="utf-8")
    monkeypatch.setattr(build_icons, "FULL", changed)
    monkeypatch.setattr(build_icons.sys, "argv", ["build_icons.py", "--check"])
    assert build_icons.main() == 1
    err = capsys.readouterr().err
    assert "app-icon.svg" in err and "app-icon-maskable.svg" in err and "favicon.svg" not in err


@pytest.mark.parametrize("out", ["apple-touch-icon.png", "icon-maskable-512.png"])
def test_icons_that_phones_crop_have_ground_to_the_edges_and_the_ring_in_the_safe_zone(out):
    """iOS fills transparent corners with black; Android can crop to a circle 80% of the width."""
    png, ground = (ICONS / out).read_bytes(), rgb(build_icons.ARTWORK["ground"]) + (255,)
    assert all(pixel(png, x, y) == ground for x in (0, 0.999) for y in (0, 0.5, 0.999))
    ring = [pixel(png, 0.5 + 0.405 * math.cos(math.radians(a)), 0.5 + 0.405 * math.sin(math.radians(a))) for a in range(0, 360, 15)]
    assert set(ring) == {ground}


@pytest.mark.parametrize("out", ["icon-192.png", "icon-512.png"])
def test_the_other_app_icons_have_clear_corners(out):
    assert pixel((ICONS / out).read_bytes(), 0.01, 0.01)[3] == 0


def test_a_changed_token_recolors_each_role_and_nothing_else(monkeypatch):
    old = {t: build_icons.token(t) for t in NEW}
    monkeypatch.setattr(build_icons, "token", NEW.__getitem__)
    texts = build_icons.svg_texts()
    for name, tokens in build_icons.FILES.items():
        before = (ICONS / name).read_text(encoding="utf-8")
        after = texts[name]
        assert {c.lower() for c in re.findall(r'fill="(#[0-9a-f]{6})"', after, re.I)} == {(NEW.get(t) or build_icons.ARTWORK[t]).lower() for t in tokens}
        assert re.sub(r'fill="#[0-9a-fA-F]{6}"', "", before) == re.sub(r'fill="#[0-9a-fA-F]{6}"', "", after)   # only colors changed
        assert after == before.replace(old["red.700"], NEW["red.700"]).replace(old["phosphor.500"], NEW["phosphor.500"])   # each token in its own place


def test_an_svg_with_the_wrong_number_of_colors_stops_the_script():
    with pytest.raises(SystemExit):
        build_icons.recolor('<path fill="#0B2A1B" d="M0 0"/>', ["ground", "red.700"])


def test_a_color_that_is_not_listed_stops_the_script():
    """Otherwise a changed drawing would be recolored to the old artwork color without a word."""
    with pytest.raises(SystemExit, match="#123456"):
        build_icons.recolor('<path fill="#123456" d="M0 0"/>', ["ground"])


@pytest.mark.parametrize("out", PNG_SOURCE)
def test_each_png_is_drawn_in_the_listed_colors(out):
    png = (ICONS / out).read_bytes()
    for (fx, fy), name in SPOTS[PNG_SOURCE[out]]:
        assert pixel(png, fx, fy) == rgb(build_icons.color(name)) + (255,), (out, name)


def test_the_ico_holds_three_sizes_in_the_listed_colors():
    images = list(ico_images((ICONS / "favicon.ico").read_bytes()))
    assert [s for s, _ in images] == list(build_icons.ICO_SIZES)
    for _, png in images:
        for (fx, fy), name in SPOTS["favicon.svg"]:
            assert pixel(png, fx, fy) == rgb(build_icons.color(name)) + (255,), name


def png_size(png: bytes):
    return struct.unpack(">II", png[16:24])


def test_each_ico_image_is_drawn_at_its_entry_size():
    for size, png in ico_images((ICONS / "favicon.ico").read_bytes()):
        assert png_size(png) == (size, size)


def test_ico_assembly_writes_a_valid_directory():
    out = build_icons.ico([(16, b"a" * 5), (32, b"b" * 7)])
    assert list(ico_images(out)) == [(16, b"a" * 5), (32, b"b" * 7)]


def test_each_ico_image_is_rgba():
    """Windows' image decoder rejects an RGB image inside an ICO: PNG color type 6 is RGBA."""
    for size, png in ico_images((ICONS / "favicon.ico").read_bytes()):
        assert png[25] == 6, size


def test_two_tokens_with_the_same_value_stop_the_script_and_are_named(monkeypatch):
    monkeypatch.setattr(build_icons, "token", lambda name: "#123456")
    with pytest.raises(SystemExit) as e:
        build_icons.svg_texts()
    assert "red.700" in str(e.value) and "phosphor.500" in str(e.value)


def test_without_a_browser_nothing_is_written_and_the_install_command_is_printed(monkeypatch, capsys):
    before = {p.name: p.read_bytes() for p in ICONS.iterdir()}
    monkeypatch.setattr(build_icons, "token", NEW.__getitem__)   # the SVG files would change
    monkeypatch.setattr(build_icons, "ICONS", ICONS)

    def no_browser(jobs):
        raise build_icons.BrowserMissing("Executable does not exist")
    monkeypatch.setattr(build_icons, "draw_all", no_browser)
    monkeypatch.setattr(build_icons.sys, "argv", ["build_icons.py"])
    assert build_icons.main() == 1
    assert {p.name: p.read_bytes() for p in ICONS.iterdir()} == before
    assert build_icons.INSTALL in capsys.readouterr().err


def test_check_names_the_file_that_is_wrong(monkeypatch, capsys):
    monkeypatch.setattr(build_icons, "token", NEW.__getitem__)
    monkeypatch.setattr(build_icons.sys, "argv", ["build_icons.py", "--check"])
    assert build_icons.main() == 1
    err = capsys.readouterr().err
    assert all(name in err for name in build_icons.FILES)


def test_drawing_the_favicon_gives_the_listed_colors():
    """Draws with Chromium, so it needs requirements-browser.txt; it is skipped only when the browser is missing."""
    pytest.importorskip("playwright.sync_api")
    svg = build_icons.svg_texts()["favicon.svg"]
    try:
        png = build_icons.draw(svg, 32)
    except build_icons.BrowserMissing as e:
        pytest.skip(f"Chromium is not available: {e}")
    assert png[25] == 6
    assert png_size(png) == (32, 32)
    for (fx, fy), name in SPOTS["favicon.svg"]:
        assert pixel(png, fx, fy) == rgb(build_icons.color(name)) + (255,), name


def fake_playwright(monkeypatch, launch):
    import sys
    import types
    stopped = []

    class P:
        chromium = types.SimpleNamespace(launch=launch)

        def stop(self):
            stopped.append(True)

    mod = types.ModuleType("playwright.sync_api")
    mod.sync_playwright = lambda: types.SimpleNamespace(start=lambda: P())
    monkeypatch.setitem(sys.modules, "playwright", types.ModuleType("playwright"))
    monkeypatch.setitem(sys.modules, "playwright.sync_api", mod)
    return stopped


def test_a_startup_error_that_is_not_a_missing_browser_is_passed_on_and_playwright_is_stopped(monkeypatch):
    def boom():
        raise TypeError("bad argument")
    stopped = fake_playwright(monkeypatch, boom)
    with pytest.raises(TypeError):
        build_icons.draw_all([("<svg/>", 16)])
    assert stopped == [True]


def test_a_missing_chromium_is_reported_as_missing_and_playwright_is_stopped(monkeypatch):
    def missing():
        raise Exception("BrowserType.launch: Executable doesn't exist at /x\nrun install")
    stopped = fake_playwright(monkeypatch, missing)
    with pytest.raises(build_icons.BrowserMissing):
        build_icons.draw_all([("<svg/>", 16)])
    assert stopped == [True]
