"""The landing page (site/): it builds into one folder and everything it points at is in it."""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _build(tmp_path: Path) -> Path:
    spec = importlib.util.spec_from_file_location("site_build", ROOT / "site" / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.build(tmp_path / "_site")


def test_every_local_file_the_page_names_is_in_the_build(tmp_path):
    out = _build(tmp_path)
    html = (out / "index.html").read_text(encoding="utf-8")
    refs = re.findall(r'(?:src|href)="([^"#:]+?)"', html)          # relative links only: no scheme, no anchor
    refs = [r.split("?")[0] for r in refs if not r.startswith(("data", "http"))]    # a query (the demo's) is not a file
    assert "site.css" in refs and "screens/index-live.png" in refs
    for r in refs:
        assert (out / r).is_file(), r


def test_the_viewer_cuts_use_models_that_are_built_and_that_the_dashboard_has(tmp_path):
    out = _build(tmp_path)
    js = (out / "site.js").read_text(encoding="utf-8")
    files = re.findall(r"(?:glb|json): '([^']+)'", js)
    assert len(files) == 12
    for f in files:
        assert (out / f).is_file(), f
    looks = (ROOT / "web" / "js" / "looks.js").read_text(encoding="utf-8")
    for f in files:   # the same files as the dashboard's table (which names them with a leading slash)
        assert "/" + f in looks, f
    assert (out / "roast3d" / "roast3d.js").is_file() and (out / "vendor" / "three" / "LICENSE").is_file()
    assert (out / ".nojekyll").is_file()


def test_the_build_leaves_out_what_the_page_does_not_use(tmp_path):
    out = _build(tmp_path)
    assert not (out / "roast3d" / "screens").exists() and not (out / "roast3d" / "demo.html").exists()
    assert not list(out.rglob("*.md"))


def test_the_dashboard_demo_is_built_with_paths_that_work_in_a_sub_folder(tmp_path):
    out = _build(tmp_path)
    demo = out / "demo"
    for page in ("index.html", "setup.html", "cooks.html", "record.html", "faq.html"):
        assert (demo / page).is_file(), page
    assert (demo / "fixtures" / "cook_timeline.json").is_file() and (demo / "roast3d" / "roast3d.js").is_file()
    # No absolute model or viewer path is left: at a sub-path of a server (GitHub Pages) it would be a 404
    for f in ("js/looks.js", "roast3d/roast3d.js", "js/index.js"):
        text = (demo / f).read_text(encoding="utf-8")
        assert "'/assets/" not in text and "'/roast3d/" not in text, f
    for glb in re.findall(r"'\.\./assets/([^']+)'", (demo / "js" / "looks.js").read_text(encoding="utf-8")):
        assert (out / "assets" / glb).is_file(), glb       # shared with the landing page, not copied twice
    assert not list(demo.rglob("*.md")) and not (demo / "screens").exists()


def test_the_landing_page_opens_the_demo_in_fixture_mode_and_it_exists(tmp_path):
    out = _build(tmp_path)
    html = (out / "index.html").read_text(encoding="utf-8")
    link = "demo/index.html?fixture=1&amp;play=1"
    assert html.count(link) >= 2
    assert (out / "demo" / "index.html").is_file()
