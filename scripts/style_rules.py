"""The clear-cut parts of docs/DESIGN_SYSTEM.md and docs/COPY_STYLE.md, for scripts/check.py. Notes only: nothing here fails a check.

It looks for three things: a color typed into a page's CSS, HTML or JavaScript (hex, rgb() or hsl(); not names such as "white"), a CSS custom property that is not defined
anywhere, and a few words the copy guide rules out, in text users read.

Only what a branch adds is reported. The commit it started from is the list of exceptions: what was there already is never
reported, moving it to another file is not either, and what is taken out cannot come back unnoticed.
"""
from __future__ import annotations

import ast
import io
import re
import subprocess
import tarfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

SCOPE = ("web", "site", "roastcmd")
SUFFIXES = (".css", ".html", ".js", ".py")
SKIP = ("web/vendor/", "web/fixtures/", "web/css/tokens.css")     # not ours, data, and where the colors belong
OWN_COLORS = ("web/roast3d/", "web/js/icons.js")  # DESIGN_SYSTEM.md: the 3D roast keeps its own colors
NOT_ON_SCREEN = ("roastcmd/mcp/", "roastcmd/cli.py", "roastcmd/backtest.py", "roastcmd/sim.py",
                 "roastcmd/profile_check.py", "roastcmd/radio_survey.py", "roastcmd/ble_survey.py")   # terminal programs
NOT_ON_SCREEN_CALLS = {"print", "add_argument", "ArgumentParser", "add_parser", "debug", "info", "warning", "exception", "error"}
MAX_PLACES = 8

# COPY_STYLE.md, "Words we use" and rule 1. What to write instead is shown with each one.
WORDS = [
    (re.compile(r"\bsetpoints?\b", re.I), 'setpoint (write "set point")'),
    (re.compile(r"\btarget temp(?:erature)?s?\b", re.I), 'target temp (write "pull temperature")'),
    (re.compile(r"\bdial temp(?:erature)?s?\b", re.I), 'dial temperature (write "set point")'),
    (re.compile(r"\bfinal temps?\b", re.I), 'final temp (write "serving temperature")'),
]
HEDGES = [
    (re.compile(r"\b(?:roughly|usually|cautious guess)\b", re.I), None),
    (re.compile(r"\babout (?:(?=\d)|\0(?=\s?(?:min|sec|hours?|h|s|°|deg|F|lb|oz|in|ft|%)(?![a-z])))", re.I), 'about N (give the number, or say "estimated")'),
]
# Rule 5: a food-safety line is exempt from rule 1, so a hedge in one is left alone.
SAFETY = re.compile(r"\bsafe|\bcarv|\bthermometer|\bfood|\bbefore serving|\bfinal temperature", re.I)


@dataclass(frozen=True)
class Hit:
    rule: str    # "color", "name" or "word"
    what: str    # the color, the property or the words
    path: str
    line: int


Tree = dict[str, str]   # path -> text


def wanted(path: str) -> bool:
    return path.startswith(tuple(s + "/" for s in SCOPE)) and path.endswith(SUFFIXES) and not path.startswith(SKIP[:2])


def tree_at(root: Path, ref: str) -> Tree:
    top = subprocess.run(["git", "ls-tree", "--name-only", ref], cwd=root, capture_output=True, text=True, encoding="utf-8")
    folders = [s for s in SCOPE if s in top.stdout.split("\n")]
    if top.returncode == 0 and not folders:
        return {}
    r = subprocess.run(["git", "archive", "--format=tar", ref, "--", *folders, ":(exclude)web/vendor"], cwd=root, capture_output=True)
    if r.returncode:
        raise RuntimeError("git archive: " + r.stderr.decode("utf-8", "replace").strip())
    with tarfile.open(fileobj=io.BytesIO(r.stdout)) as tar:
        return {m.name: tar.extractfile(m).read().decode("utf-8", "replace") for m in tar if m.isfile() and wanted(m.name)}


def tree_now(root: Path) -> Tree:
    """The files as they are on disk, so also changes not committed yet. Ignored files are left out."""
    r = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *SCOPE], cwd=root,
                       capture_output=True)
    if r.returncode:
        raise RuntimeError("git ls-files: " + r.stderr.decode("utf-8", "replace").strip())
    names = [n for n in r.stdout.decode("utf-8", "replace").split("\0") if wanted(n) and (root / n).is_file()]
    return {n: (root / n).read_text(encoding="utf-8", errors="replace") for n in names}


def _blank(text: str) -> str:
    """Spaces in place of everything but the line breaks, so that line numbers stay right."""
    return re.sub(r"[^\n]", " ", text)


REGEX_AFTER = set("(,=:[!&|?{};+-*%~^<>\n") | {""}


def js_parts(src: str, first_line: int = 1) -> tuple[str, list[tuple[int, str]]]:
    """(the source with comments blanked, its strings as (line, text)). In a template, each ${...} is a \\0 in the text."""
    strings: list[tuple[int, str]] = []
    out: list[str] = []
    n = len(src)

    def line(i: int) -> int:
        return first_line + src.count("\n", 0, i)

    def code(i: int, nested: bool) -> int:
        """Read code from i to the end, or to the } that closes a ${."""
        depth, last, word = 0, "", ""
        while i < n:
            c = src[i]
            if src.startswith("//", i) or src.startswith("/*", i):
                end = src.find("\n", i) if src[i + 1] == "/" else src.find("*/", i + 2) + 2
                end = n if end < i + 2 else end
                out.append(_blank(src[i:end]))
                i = end
                continue
            if c in "'\"":
                m = re.compile(r"(?:\\.|[^\\\n%s])*" % c, re.S).match(src, i + 1)
                strings.append((line(i), m[0]))
                out.append(src[i:m.end() + 1])
                i, last, word = m.end() + 1, c, ""
                continue
            if c == "`":
                out.append(c)
                i, last, word = template(i + 1), c, ""
                continue
            if c == "/" and (last in REGEX_AFTER or word in ("return", "typeof", "case")):
                m = re.compile(r"/(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\[\n])+/\w*").match(src, i)
                if m:
                    out.append(_blank(m[0]))
                    i, last, word = m.end(), "/", ""
                    continue
            if nested and c == "}" and depth == 0:
                out.append(c)
                return i + 1
            depth += (c == "{") - (c == "}")
            out.append(c)
            if not c.isspace():
                word = word + c if (c.isalnum() or c in "_$") and i and not src[i - 1].isspace() else c
                last = c
            i += 1
        return n

    def template(i: int) -> int:
        start, text = i, []
        while i < n and src[i] != "`":
            if src[i] == "\\":
                text.append(src[i:i + 2])
                out.append(src[i:i + 2])
                i += 2
            elif src.startswith("${", i):
                text.append("\0")
                out.append("${")
                i = code(i + 2, True)
            else:
                text.append(src[i])
                out.append(src[i])
                i += 1
        # One entry for each line of a long template, so that a hit names the right one
        strings.append((line(start), "".join(text)))
        out.append("`")
        return i + 1

    code(0, False)
    return "".join(out), strings


def html_parts(src: str) -> tuple[str, str, list[tuple[int, str]]]:
    """(markup without scripts, script code, script strings), each keeping the line numbers of `src`."""
    src = re.sub(r"<!--.*?-->", lambda m: _blank(m[0]), src, flags=re.S)
    scripts, strings = [], []

    def take(m: re.Match) -> str:
        code, found = js_parts(m[2], src.count("\n", 0, m.start(2)) + 1)
        scripts.append((m.start(2), code))
        strings.extend(found)
        return _blank(m[0])

    markup = re.sub(r"(<script\b[^>]*>)(.*?)</script\b[^>]*>", take, src, flags=re.S | re.I)
    code = list(_blank(src))
    for at, text in scripts:
        code[at:at + len(text)] = text
    return markup, "".join(code), strings


def css_code(src: str) -> str:
    return re.sub(r"/\*.*?\*/", lambda m: _blank(m[0]), src, flags=re.S)


def visible(text: str) -> str:
    """What a piece of HTML, or a plain string, shows: its text, and the attributes a user sees or hears."""
    def tag(m: re.Match) -> str:
        said = re.findall(r"\b(?:title|alt|placeholder|aria-label)=\\?([\"'])(.*?)\1", m[0], re.S)
        return " " + " ".join(t for _, t in said) + "\n" * m[0].count("\n") + " "
    return re.sub(r"</?[a-zA-Z!](?:\"[^\"]*\"|'[^']*'|[^>\"'])*(?:>|$)", tag, text)


def python_strings(src: str) -> list[tuple[int, str]]:
    """The strings of a module without its docstrings, program output and command-line help. {...} in an f-string is a \\0."""
    out: list[tuple[int, str]] = []
    lines = src.split("\n")

    def add(node: ast.Constant | ast.JoinedStr, text: str) -> None:
        # Only a triple-quoted string has its line breaks in the source; any other is one line of text, at its first line
        here = lines[node.lineno - 1].encode()[node.col_offset:].decode("utf-8", "replace")
        triple = re.match(r"[a-zA-Z]*(?:\"{3}|'{3})", here)
        out.append((node.lineno, text if triple else text.replace("\n", "  ")))

    def visit(node: ast.AST) -> None:
        if isinstance(node, ast.Call):
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if name in NOT_ON_SCREEN_CALLS:
                return
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            return
        if isinstance(node, ast.JoinedStr):
            add(node, "".join(str(v.value) if isinstance(v, ast.Constant) else "\0" for v in node.values))
            for v in node.values:
                if isinstance(v, ast.FormattedValue):
                    visit(v.value)
            return
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            add(node, node.value)
        for child in ast.iter_child_nodes(node):
            visit(child)

    try:
        visit(ast.parse(src))
    except SyntaxError:   # ruff reports it
        return []
    return out


HEX = re.compile(r"(?<![\w&/#-])#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})(?![\w-])")
LINK = re.compile(r"(?:url\(\s*|href\s*=\s*)\\?[\"']?$", re.I)   # url(#add) and href="#add" point at an id
FUNCTION = re.compile(r"\b(?:rgb|hsl)a?\(\s*[\d.][^()]*\)", re.I)


def colors(code: str, script: bool) -> list[tuple[int, str]]:
    out = []
    for m in [*HEX.finditer(code), *FUNCTION.finditer(code)]:
        value = re.sub(r"\s+", "", m[0].lower())
        digits = value[1:]
        if LINK.search(code[max(0, m.start() - 12):m.start()]):
            continue
        if not script and value[0] == "#" and re.match(r"[^;{}\"'<]*\{", code[m.end():m.end() + 300]):
            continue   # #add{...}: the id in a selector
        if script and value[0] == "#":
            # '#add' and '#face' are element ids, and '#251' is an issue unless it is a value, as in color:#251
            if digits.isalpha() and len(set(digits)) > 1:
                continue
            if digits.isdigit() and len(set(digits)) > 1 and len(digits) < 6 and code[m.start() - 1:m.start()] != ":":
                continue
        out.append((code.count("\n", 0, m.start()) + 1, value))
    return out


USED = re.compile(r"var\(\s*(--[\w-]+)(?![\w-]|\$\{)\s*([,)])")
DEFINED = re.compile(r"(?<![\w-])(--[\w-]+)[\"'`]?\s*[:,](?!:)")


def names_used(code: str) -> list[tuple[int, str]]:
    """Custom properties read with var(). One with a fallback may be left undefined on purpose, unless it is a token name."""
    return [(code.count("\n", 0, m.start()) + 1, m[1]) for m in USED.finditer(code)
            if m[2] == ")" or m[1].startswith("--rc-")]


def names_defined(code: str) -> set[str]:
    """`--x: 1` in CSS or a style attribute, and setProperty('--x', ...) in a script."""
    return set(DEFINED.findall(re.sub(r"var\(\s*--[\w-]+", "", code)))


def words(strings: list[tuple[int, str]]) -> list[tuple[int, str]]:
    out = []
    for first, raw in strings:
        for n, text in enumerate(visible(raw).replace("\\n", "  ").split("\n")):
            if re.fullmatch(r"\s*[a-z_\d-]*\s*", text):   # one lowercase word is a key or a command, not text
                continue
            for pattern, label in WORDS + ([] if SAFETY.search(text) else HEDGES):
                out += [(first + n, label or m[0].lower()) for m in pattern.finditer(text)]
    return out


def scan(tree: Tree) -> list[Hit]:
    hits: list[Hit] = []
    used: list[Hit] = []
    defined: set[str] = set()
    for path, src in sorted(tree.items()):
        strings: list[tuple[int, str]] = []
        if path.endswith(".py"):
            styles = scripts = ""
            strings = python_strings(src)
        elif path.endswith(".css"):
            styles, scripts = css_code(src), ""
        elif path.endswith(".js"):
            styles = ""
            scripts, strings = js_parts(src)
        else:
            styles, scripts, strings = html_parts(src)
            # Text in the page itself; a <style> block is not text
            strings = [*strings, (1, re.sub(r"<style\b.*?</style>", lambda m: _blank(m[0]), styles, flags=re.S | re.I))]
            styles = css_code(styles)
        for code in (styles, scripts):
            defined |= names_defined(code)
            used += [Hit("name", v, path, n) for n, v in names_used(code)]
        if not path.startswith((*OWN_COLORS, *SKIP)):
            css_only = styles if path.endswith(".css") else "\n".join(
                line if keep else "" for line, keep in zip(styles.split("\n"), _style_lines(styles), strict=True))
            hits += [Hit("color", v, path, n) for n, v in colors(css_only, False) + colors(scripts, True)]
        if not path.startswith(NOT_ON_SCREEN):
            hits += [Hit("word", v, path, n) for n, v in words(strings)]
    return hits + [h for h in used if h.what not in defined]


def _style_lines(markup: str) -> list[bool]:
    """Which lines of a page's markup hold CSS or a color attribute, so "#585" in its text is not a color."""
    inside, out = False, []
    for line in markup.split("\n"):
        inside = inside or "<style" in line
        out.append(inside or bool(re.search(r"\b(?:style|fill|stroke|color)=", line)))   # not <meta name="theme-color">: it cannot use a token
        inside = inside and "</style" not in line
    return out


def added(old: Tree, new: Tree) -> list[Hit]:
    """What `new` has more of than `old`, counted over all files, so moved code is not new. Lines that are new come first."""
    before = Counter((h.rule, h.what) for h in scan(old))
    now: dict[tuple[str, str], list[Hit]] = defaultdict(list)
    for h in scan(new):
        now[h.rule, h.what].append(h)
    out: list[Hit] = []
    for key, hits in now.items():
        more = len(hits) - before[key]
        if more > 0:
            def old_line(h: Hit) -> bool:
                lines = new[h.path].split("\n")
                return lines[min(h.line, len(lines)) - 1].strip() in old.get(h.path, "")
            out += sorted(hits, key=old_line)[:more]
    return sorted(out, key=lambda h: (h.rule, h.path, h.line))


SAY = {
    "color": "Typed-in color. Pages use the --rc-* tokens, so that every theme works (docs/DESIGN_SYSTEM.md). Fine for artwork that "
             "looks the same in every theme:",
    "name": "CSS name that is not defined in any file (docs/DESIGN_SYSTEM.md; the tokens are in web/css/tokens.css):",
    "word": "Wording to check against docs/COPY_STYLE.md. Keep food-safety lines as they are:",
}


def notes(hits: list[Hit]) -> list[str]:
    """One note for each rule, with the places."""
    out = []
    for rule, say in SAY.items():
        at: dict[str, list[str]] = {}
        for h in hits:
            if h.rule == rule and h.what not in at.setdefault(f"{h.path}:{h.line}", []):
                at[f"{h.path}:{h.line}"].append(h.what)
        places = [f"{place} {', '.join(what)}" for place, what in at.items()]
        if places:
            more = f"; and {len(places) - MAX_PLACES} more" if len(places) > MAX_PLACES else ""
            out.append(f"{say} " + "; ".join(places[:MAX_PLACES]) + more)
    return out


def check(root: Path, fork: str) -> list[str]:
    return notes(added(tree_at(root, fork), tree_now(root)))
