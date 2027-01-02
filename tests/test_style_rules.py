"""scripts/style_rules.py: what counts as a typed-in color, an undefined CSS name or a ruled-out word, and that only new ones are reported."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import check  # noqa: E402
import style_rules as sr  # noqa: E402


def found(path, text, rule=None):
    return [(h.what, h.line) for h in sr.scan({path: text}) if rule in (None, h.rule)]


@pytest.mark.parametrize("path, text, expected", [
    ("web/css/a.css", ".a{}\n.b{color:#FFF}", [("#fff", 2)]),
    ("web/css/a.css", ".b{background:rgba(0, 0, 0, .5)}", [("rgba(0,0,0,.5)", 1)]),
    ("web/css/a.css", "/* #fff\n#abcdef */\n.b{color:var(--ink);--ink:1}", []),
    ("web/css/a.css", "#add,.b{width:1px}\n#fed .c{top:0}", []),                # ids in a selector
    ("web/js/a.js", "const a = '#0b0f10';", [("#0b0f10", 1)]),
    ("web/js/a.js", "$('#add'); $('#face'); // #fff\n/* #123456 */ const t = 'see #251';", []),
    ("web/js/a.js", "x = `<i style=\"color:#123456\">${ok ? '#654321' : ''}</i>`", [("#123456", 1), ("#654321", 1)]),
    ("web/a.html", "<p>Issue #585</p>\n<i style=\"color:#123\"></i>", [("#123", 2)]),
    ("web/a.html", "<meta name=\"theme-color\" content=\"#0b0e12\">", []),        # cannot use a token
    ("web/a.html", "<style>\n.a{color:#123456}\n</style>", [("#123456", 2)]),
    ("web/a.html", "<script>\nconst c = '#123456';\n</script>", [("#123456", 2)]),
    ("web/a.html", "<script>\nconst c = '#123456';\n</script >", [("#123456", 2)]),
    ("web/css/a.css", ".a{fill:url(#add);clip-path:url('#bad')}", []),
    ("web/a.html", "<a href=\"#add\" style=\"top:0\"></a><i fill=\"url(#bad)\"></i>", []),
    ("web/js/a.js", "t = '#251'; u = '#1234 is done'; v = 'color:#251'", [("#251", 1)]),
    ("web/roast3d/a.js", "const a = '#0b0f10';", []),
    ("web/css/tokens.css", ":root{--rc-a:#123456}", []),
])
def test_typed_in_colors(path, text, expected):
    assert found(path, text, "color") == expected


def test_a_name_must_be_defined_somewhere():
    tree = {"web/css/tokens.css": ":root{--rc-line:#123456}", "web/js/a.js": "el.style.setProperty('--u', '1px')",
            "web/css/a.css": ".a{color:var(--rc-line);width:var(--u);height:var(--gone);top:var(--mine,1px);left:var(--rc-old,1px)}"}
    assert [h.what for h in sr.scan(tree) if h.rule == "name"] == ["--gone", "--rc-old"]


def test_a_name_finished_in_a_template_is_not_checked():
    assert not found("web/js/a.js", "x = `var(--rc-type-${size})`", "name")


@pytest.mark.parametrize("path, text, expected", [
    ("web/a.html", "<p>\nSetpoint reached</p>", ["setpoint"]),
    ("web/a.html", "<div class=\"setpoint about 5\" data-k=\"target temp\">Set point</div>", []),
    ("web/a.html", "<button title=\"Change the target temperature\">x</button>", ["target temp"]),
    ("web/js/a.js", "run('setpoint', { setpoint_f: 1 }); // usually\nconst re = /usually \"/; t = 'ok then';", []),
    ("web/js/a.js", "t = `Pull in about ${n} min`", ["about N"]),
    ("web/js/a.js", "t = `a ${on ? 'It usually settles' : ''} b`", ["usually"]),
    ("web/js/a.js", "t = 'All about ovens'; u = `All about ${cut}`; v = `no answer about ${model} id`", []),
    ("web/js/a.js", "t = 'It takes about 15 min'", ["about N"]),
    ("roastcmd/a.py", '"""Usually a docstring."""\nlog.info("usually about 5")\nT = f"Pull in about {n} min"', ["about N"]),
    ("roastcmd/a.py", 'T = "The final temperature"', []),
    ("roastcmd/cli.py", 'T = "It usually works"', []),
])
def test_ruled_out_words_in_text_users_read(path, text, expected):
    got = [what for what, _ in found(path, text, "word")]
    assert len(got) == len(expected) and all(g.startswith(e) for g, e in zip(got, expected, strict=True)), got


def test_a_hedge_in_a_food_safety_line_is_left_alone():
    for line in ("Before carving, it usually reads about 145 F.", "Food is usually not safe yet.", "Check with a thermometer in about 5 min."):
        assert not found("web/js/a.js", f"t = '{line}'", "word")


def test_only_what_a_change_adds_is_reported():
    old = {"web/css/a.css": ".a{color:#123456}\n"}
    assert not sr.added(old, {"web/css/a.css": "\n\n.a{color:#123456}\n"})            # a line moved
    assert not sr.added(old, {"web/css/b.css": ".z{color:#123456}"})                  # moved to another file
    hits = sr.added(old, {"web/css/a.css": ".a{color:#123456}\n.b{top:0;color:#123456}"})
    assert [(h.path, h.line) for h in hits] == [("web/css/a.css", 2)]                 # the new line, not the old one
    assert sr.added({"web/css/a.css": ""}, old)                                       # gone from the base: no longer an exception


def test_removing_a_token_still_in_use_is_reported_where_it_is_used():
    page = {"web/css/a.css": ".a{color:var(--rc-x)}"}
    hits = sr.added({**page, "web/css/tokens.css": ":root{--rc-x:1}"}, {**page, "web/css/tokens.css": ":root{}"})
    assert [(h.rule, h.path) for h in hits] == [("name", "web/css/a.css")]


def test_notes_group_a_line_and_stop_after_a_few_places():
    hits = [sr.Hit("color", c, "web/css/a.css", n) for n in range(1, 12) for c in ("#111", "#222")]
    (note,) = sr.notes(hits)
    assert "web/css/a.css:1 #111, #222;" in note and note.endswith("; and 3 more")


def _git(repo, *args):
    subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args],
                   cwd=repo, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    _git(tmp_path, "init", "-b", "master")
    (tmp_path / "web" / "css").mkdir(parents=True)
    (tmp_path / "web" / "css" / "a.css").write_text(".a{color:#111111}\n", encoding="utf-8")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "Start")
    _git(tmp_path, "checkout", "-b", "work")
    monkeypatch.setattr(check, "ROOT", tmp_path)
    return tmp_path


def test_in_a_repository_new_findings_are_notes_and_old_ones_are_silent(repo):
    (repo / "web" / "css" / "a.css").write_text(".a{color:#111111}\n.b{color:#222222}\n", encoding="utf-8")
    (repo / "web" / "b.html").write_text("<p>It usually settles.</p>", encoding="utf-8")   # not tracked yet
    found = check.style("master", {"web/css/a.css", "web/b.html"})
    assert [f.level for f in found] == ["note", "note"]
    assert "web/css/a.css:2 #222222" in found[0].text and "#111111" not in found[0].text
    assert "web/b.html:1 usually" in found[1].text
    assert check.style("master", {"docs/a.md"}) == []


def test_a_scan_that_breaks_is_one_note(repo, monkeypatch):
    monkeypatch.setattr(sr, "scan", lambda tree: 1 / 0)
    (note,) = check.style("master", {"web/css/a.css"})
    assert note.level == "note" and "did not run (ZeroDivisionError" in note.text


def test_every_file_of_the_app_can_be_read():
    tree = sr.tree_now(ROOT)
    assert len(tree) > 100 and "web/css/tokens.css" in tree
    # Known tokens are seen as defined. Undefined names elsewhere are not a failure here: check.py only notes them
    assert {"--rc-line", "--rc-bg-page", "--ink"} <= sr.names_defined(sr.css_code(tree["web/css/tokens.css"]))
    sr.scan(tree)


@pytest.mark.parametrize("source, line", [
    ('T = "one\\n\\n\\nIt usually works"', 1),
    ('\nT = ("one\\n"\n     "two, usually")', 2),
    ('T = """one\n\nIt usually works"""', 3),
    ('T = f"é {1}\\n\\nIt usually works"', 1),
])
def test_a_python_string_is_reported_at_a_line_that_exists(source, line):
    hits = sr.added({}, {"roastcmd/a.py": source})
    assert [(h.what, h.line) for h in hits] == [("usually", line)]


def test_check_py_runs_it_and_still_passes(repo, monkeypatch, capsys):
    (repo / "web" / "css" / "a.css").write_text(".a{color:#111111}\n.b{color:#222222}\n", encoding="utf-8")
    monkeypatch.setattr(check, "run", lambda *a, **k: True)   # ruff
    monkeypatch.setattr(check, "ruff_cmd", lambda: ["ruff"])
    assert check.main(["--quick", "--base", "master"]) == 0
    assert "NOTE: Typed-in color" in capsys.readouterr().out
