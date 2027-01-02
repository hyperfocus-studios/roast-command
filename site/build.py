"""Assemble the landing page into `_site/`: `python site/build.py [OUT]`.

The page needs the 3D viewer, the models and a few screenshots from elsewhere in the repo. They are copied
into one folder at build time instead of being kept twice, so the page always shows the models the app has.
Preview it with `python -m http.server -d _site`.

The dashboard itself goes in `demo/`: the app's own pages in their fixture mode (a simulated cook replayed in the
browser, no server). The pages name the models and the viewer with absolute paths (`/assets/...`), which only work
at the root of a server, so the copy gets them rewritten to relative ones and shares the models with the landing page.
"""
from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCREENS = ("index-live.png", "phone-live.png", "setup-fixture.png", "cooks-fixture.png")
# (file in web/, text the app uses at the server root, what works in a sub-folder next to ../assets/)
DEMO_PATHS = (
    ("js/looks.js", "'/assets/", "'../assets/"),
    ("roast3d/roast3d.js", "'/assets/", "'../assets/"),
    ("js/index.js", "'/roast3d/roast3d.js", "'../roast3d/roast3d.js"),
)
ICONS = ("favicon.svg", "favicon.ico", "apple-touch-icon.png")
MODELS = ("roast_retro", "top_loin", "tri_tip", "bottom_round", "pork_rack", "pork_loin", "chicken")


# An absolute path to the models or the viewer, in either quote style: a 404 under a sub-path. Not checked in vendor/ (third-party).
ABSOLUTE = re.compile(r"""['"`(]/(?:assets|roast3d)/""")

# Every demo page, before anything else runs: without ?fixture=1 the app looks for a server and shows "connection lost",
# so a shortened link (demo/ or demo/index.html) is sent to the same page in fixture mode. The home and phone pages replay.
# The phone page plays on its own clock, so it always gets a speed: Home's link to it carries none, and the app's default is 600x.
# The styles move down what the app pins to the top of the window, so the strip covers none of it (tests/browser/test_built_demo.py).
REDIRECT = r"""<script>(function(){var q=new URLSearchParams(location.search),bare=q.get('fixture')!=='1',slow=!q.has('speed')&&(bare||/(^|\/)phone\.html$/.test(location.pathname));
if(bare){q.set('fixture','1');if(!q.has('play')&&/(^|\/)(index|phone)\.html$|\/$/.test(location.pathname))q.set('play','1');}
if(slow)q.set('speed','120');if(bare||slow){
location.replace(location.pathname+'?'+q+location.hash);}})();</script>
<style>html{box-sizing:border-box;padding-top:30px;scroll-padding-top:30px}html:has(#sel:not([hidden])){scroll-padding-top:106px!important}
.demo-strip{position:fixed;top:0;left:0;right:0;height:30px;z-index:2147483000;display:flex;align-items:center;gap:.9em;
padding:0 12px;box-sizing:border-box;background:#2b3a2e;color:#f3f5e8;font:600 13px/1 system-ui,sans-serif;white-space:nowrap;overflow:hidden}
.demo-strip a{color:#cfe6b8;text-decoration:underline}.demo-strip .gap{flex:1}
.drawer{top:30px!important}@media(min-width:601px){nav.rail,html.has-rail::before{top:30px!important}}
.ph .banners,.results-screen,#sel{top:30px!important}.set-nav{top:42px!important}.banners.over{--strip-top:max(38px,var(--over-top,0px));top:var(--strip-top)!important;max-height:calc(100vh - var(--strip-top) - 8px)!important}
.demo-strip a{flex:none}
@media(max-width:520px){.demo-strip .long,.demo-strip .own{display:none}}</style>
"""
STRIP = """<div class="demo-strip" role="note"><span>Demo: a simulated cook.<span class="long"> Nothing you change is saved to a cook.</span></span>
<span class="gap"></span><a href="../index.html">About Roast Command</a><a class="own" href="https://github.com/hyperfocus-studios/roast-command#try-it">Run your own</a></div>
"""


def add_demo_notice(page: Path) -> None:
    html = page.read_text(encoding="utf-8")
    html, a = re.subn(r"<head>", lambda m: "<head>\n" + REDIRECT, html, count=1)
    html, b = re.subn(r"<body[^>]*>", lambda m: m.group(0) + "\n" + STRIP, html, count=1)
    if a != 1 or b != 1:
        raise SystemExit(f"site/build.py: {page.name} has no <head> or <body> to add the demo notice to")
    page.write_text(html, encoding="utf-8")


def build_demo(out: Path) -> None:
    """The dashboard in fixture mode, in `out`, with its paths made relative. Fails if one is left that would break."""
    shutil.copytree(ROOT / "web", out, ignore=shutil.ignore_patterns("screens", "tools", "demo.html", "*.md", "__pycache__"))
    for name, old, new in DEMO_PATHS:
        f = out / name
        text = f.read_text(encoding="utf-8")
        if old not in text:
            raise SystemExit(f"site/build.py: {name} no longer contains {old!r}; update DEMO_PATHS")
        f.write_text(text.replace(old, new), encoding="utf-8")
    for page in out.glob("*.html"):
        add_demo_notice(page)
    for f in out.rglob("*"):
        if f.is_file() and f.suffix in {".html", ".css", ".js"} and "vendor" not in f.relative_to(out).parts:
            left = ABSOLUTE.search(f.read_text(encoding="utf-8"))
            if left:
                raise SystemExit(f"site/build.py: {f.relative_to(out)} still has an absolute path ({left.group(0)}), which breaks under a sub-path")


def build(out: Path) -> Path:
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for f in (ROOT / "site").iterdir():
        if f.suffix in {".html", ".css", ".js"}:
            shutil.copy2(f, out / f.name)
    shutil.copytree(ROOT / "web" / "roast3d", out / "roast3d", ignore=shutil.ignore_patterns("screens", "tools", "demo.html", "*.md"))
    shutil.copytree(ROOT / "web" / "vendor", out / "vendor", ignore=shutil.ignore_patterns("*.md"))
    # the app's look: its tokens, its fonts (with their licenses) and the script that applies the saved theme before the first paint
    shutil.copy2(ROOT / "web" / "css" / "tokens.css", out / "tokens.css")
    shutil.copy2(ROOT / "web" / "js" / "theme-boot.js", out / "theme-boot.js")
    shutil.copytree(ROOT / "web" / "fonts", out / "fonts", ignore=shutil.ignore_patterns("*.md"))
    (out / "icons").mkdir()
    for i in ICONS:   # the app's own favicon, so the two cannot differ
        shutil.copy2(ROOT / "web" / "icons" / i, out / "icons")
    (out / "assets").mkdir()
    for m in MODELS:
        shutil.copy2(ROOT / "assets" / f"{m}.glb", out / "assets")
        shutil.copy2(ROOT / "assets" / f"{m}_cross_section.json", out / "assets")
    build_demo(out / "demo")
    (out / "screens").mkdir()
    for s in SCREENS:
        shutil.copy2(ROOT / "web" / "screens" / s, out / "screens")
    # The license and the notices travel with the pages (a copy of the site is a distribution); .txt so a browser shows them
    shutil.copy2(ROOT / "LICENSE", out / "LICENSE.txt")
    shutil.copy2(ROOT / "THIRD-PARTY-NOTICES.md", out / "THIRD-PARTY-NOTICES.txt")
    (out / ".nojekyll").write_text("", encoding="utf-8")   # serve the folders as they are
    return out


if __name__ == "__main__":
    dest = build(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "_site")
    print(f"built {dest}")
