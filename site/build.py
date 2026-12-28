"""Assemble the landing page into `_site/`: `python site/build.py [OUT]`.

The page needs the 3D viewer, the models and a few screenshots from elsewhere in the repo. They are copied
into one folder at build time instead of being kept twice, so the page always shows the models the app has.
Preview it with `python -m http.server -d _site`.

The dashboard itself goes in `demo/`: the app's own pages in their fixture mode (a recorded cook replayed in the
browser, no server). The pages name the models and the viewer with absolute paths (`/assets/...`), which only work
at the root of a server, so the copy gets them rewritten to relative ones and shares the models with the landing page.
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCREENS = ("index-live.png", "phone-live.png", "setup-fixture.png", "cooks-fixture.png")
DEMO_PAGE = "index.html?fixture=1&play=1"
# (file in web/, text the app uses at the server root, what works in a sub-folder next to ../assets/)
DEMO_PATHS = (
    ("js/looks.js", "'/assets/", "'../assets/"),
    ("roast3d/roast3d.js", "'/assets/", "'../assets/"),
    ("js/index.js", "'/roast3d/roast3d.js", "'../roast3d/roast3d.js"),
)
MODELS = ("roast_retro", "top_loin", "tri_tip", "pork_rack", "pork_loin", "chicken")


def build_demo(out: Path) -> None:
    """The dashboard in fixture mode, in `out`, with its paths made relative. Fails if one is left that would break."""
    shutil.copytree(ROOT / "web", out, ignore=shutil.ignore_patterns("screens", "tools", "demo.html", "*.md", "__pycache__"))
    for name, old, new in DEMO_PATHS:
        f = out / name
        text = f.read_text(encoding="utf-8")
        if old not in text:
            raise SystemExit(f"site/build.py: {name} no longer contains {old!r}; update DEMO_PATHS")
        f.write_text(text.replace(old, new), encoding="utf-8")


def build(out: Path) -> Path:
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for f in (ROOT / "site").iterdir():
        if f.suffix in {".html", ".css", ".js"}:
            shutil.copy2(f, out / f.name)
    shutil.copytree(ROOT / "web" / "roast3d", out / "roast3d", ignore=shutil.ignore_patterns("screens", "tools", "demo.html", "*.md"))
    shutil.copytree(ROOT / "web" / "vendor", out / "vendor", ignore=shutil.ignore_patterns("*.md"))
    (out / "assets").mkdir()
    for m in MODELS:
        shutil.copy2(ROOT / "assets" / f"{m}.glb", out / "assets")
        shutil.copy2(ROOT / "assets" / f"{m}_cross_section.json", out / "assets")
    build_demo(out / "demo")
    (out / "screens").mkdir()
    for s in SCREENS:
        shutil.copy2(ROOT / "web" / "screens" / s, out / "screens")
    (out / ".nojekyll").write_text("", encoding="utf-8")   # serve the folders as they are
    return out


if __name__ == "__main__":
    dest = build(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "_site")
    print(f"built {dest}")
