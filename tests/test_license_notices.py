"""THIRD-PARTY-NOTICES.md names every package the requirements files install, so a new one is not forgotten."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _key(name: str) -> str:
    """One spelling per package, as pip compares them: PyYAML and pyyaml, typing_extensions and typing-extensions."""
    return re.sub(r"[-_.]+", "-", name.strip()).lower()


def _required() -> dict[str, str]:
    """Each package named in a requirements*.txt file, and the file."""
    out = {}
    for path in sorted(ROOT.glob("requirements*.txt")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if m := re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", line):   # not a comment, an option or an empty line
                out[_key(m[1])] = path.name
    return out


def _listed() -> set[str]:
    """The names in the first column of the package tables."""
    text = (ROOT / "THIRD-PARTY-NOTICES.md").read_text(encoding="utf-8")
    section = text.split("\n## Python packages", 1)[1].split("\n## ", 1)[0]
    cells = re.findall(r"^\|([^|]+)\|", section, re.M)
    return {_key(name) for cell in cells for name in cell.split(",")}


def test_every_required_package_is_in_the_notices():
    required, listed = _required(), _listed()
    assert {"numpy", "bleak", "mcp", "playwright", "coverage"} <= set(required)   # the files were found and read
    missing = {name: file for name, file in required.items() if name not in listed}
    assert not missing, f"add these to the package tables in THIRD-PARTY-NOTICES.md, with their license: {missing}"
