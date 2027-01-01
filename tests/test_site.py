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


def test_the_page_has_the_apps_favicon(tmp_path):
    out = _build(tmp_path)
    links = re.findall(r'<link rel="(?:apple-touch-)?icon" href="([^"]+)"', (out / "index.html").read_text(encoding="utf-8"))
    assert links == ["icons/favicon.svg", "icons/favicon.ico", "icons/apple-touch-icon.png"]
    for link in links:
        assert (out / link).read_bytes() == (ROOT / "web" / link).read_bytes()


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


def test_the_page_uses_the_apps_tokens_and_fonts(tmp_path):
    out = _build(tmp_path)
    css = (out / "site.css").read_text(encoding="utf-8")
    used = set(re.findall(r"var\((--rc-[\w-]+)", css))
    defined = set(re.findall(r"(--rc-[\w-]+)\s*:", (out / "tokens.css").read_text(encoding="utf-8")))
    assert len(used) > 10 and used <= defined, sorted(used - defined)
    sheets = re.findall(r'<link rel="stylesheet" href="([^"]+)"', (out / "index.html").read_text(encoding="utf-8"))
    assert {"fonts/fonts.css", "tokens.css"} <= set(sheets) and sheets.index("tokens.css") < sheets.index("site.css"), sheets
    faces = re.findall(r"url\(['\"]?([^'\")]+)", (out / "fonts" / "fonts.css").read_text(encoding="utf-8"))
    assert faces
    for f in [*faces, "B612-OFL.txt", "ShareTechMono-OFL.txt"]:
        assert (out / "fonts" / f).is_file(), f


def test_the_docker_demo_command_follows_the_latest_release():
    """compose.yaml stays on one minor version; the demo command in the README and on the page is never updated by hand."""
    for f in ("README.md", "site/index.html"):
        tags = re.findall(r"docker run [^\n]*/roast-command:([\w.]+) --demo", (ROOT / f).read_text(encoding="utf-8"))
        assert tags == ["latest"], f


def _module():
    spec = importlib.util.spec_from_file_location("site_build", ROOT / "site" / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_no_page_script_or_stylesheet_of_the_demo_has_an_absolute_model_or_viewer_path(tmp_path):
    demo = _build(tmp_path) / "demo"
    pattern = re.compile(r"""['"`(]/(?:assets|roast3d)/""")       # all three quote styles, and CSS url(/...)
    checked = 0
    for f in demo.rglob("*"):
        if f.is_file() and f.suffix in {".html", ".css", ".js"} and "vendor" not in f.relative_to(demo).parts:
            assert not pattern.search(f.read_text(encoding="utf-8")), f.relative_to(demo)
            checked += 1
    assert checked > 20       # it looked at the whole app, not at three files


def test_every_demo_page_sends_a_bare_address_to_fixture_mode_and_says_it_is_a_demo(tmp_path):
    demo = _build(tmp_path) / "demo"
    pages = sorted(demo.glob("*.html"))
    assert len(pages) >= 10
    for page in pages:
        html = page.read_text(encoding="utf-8")
        assert "q.get('fixture')!=='1'" in html and html.index("fixture") < html.index("<script type=\"module\"") , page.name
        assert 'class="demo-strip"' in html and "a simulated cook" in html, page.name
        assert html.count("demo-strip") >= 4 and "recorded" not in html.lower().split("demo-strip")[1][:400], page.name


def test_the_build_stops_when_a_rewrite_no_longer_matches_or_an_absolute_path_is_left(tmp_path):
    import shutil
    mod = _module()
    for case in ("lost rewrite", "new absolute path"):
        root = tmp_path / case.replace(" ", "-")
        shutil.copytree(ROOT / "web", root / "web", ignore=shutil.ignore_patterns("screens", "roast3d/tools", "__pycache__"))
        if case == "lost rewrite":
            f = root / "web" / "js" / "looks.js"
            f.write_text(f.read_text(encoding="utf-8").replace("'/assets/", "'./models/"), encoding="utf-8")
        else:
            f = root / "web" / "js" / "faq.js"
            f.write_text(f.read_text(encoding="utf-8") + "\nfetch('/assets/other.glb');\n", encoding="utf-8")
        mod.ROOT = root
        try:
            mod.build_demo(root / "out")
        except SystemExit as e:
            assert "site/build.py" in str(e), case
        else:
            raise AssertionError(f"{case}: the build went on")


def test_the_license_and_the_notices_are_in_the_built_site(tmp_path):
    out = _build(tmp_path)
    assert "GNU AFFERO GENERAL PUBLIC LICENSE" in (out / "LICENSE.txt").read_text(encoding="utf-8")
    assert "Third-party notices" in (out / "THIRD-PARTY-NOTICES.txt").read_text(encoding="utf-8")
