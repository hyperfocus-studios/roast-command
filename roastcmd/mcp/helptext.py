"""Search over our own help: the FAQ page first, then the setup docs. No model and no network."""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FAQ = "web/faq.html"
DOCS = ("docs/RADIO_SETUP.md", "docs/SELF_HOSTING.md", "docs/SERVER.md", "docs/MCP.md")   # for users; the others are for developers
MAX_TEXT = 1500     # characters of one answer
FAQ_BOOST = 2.0     # written as answers, so they win over a doc section that uses the same words

_STOP = frozenset("a about an and app are at be can cook do does for from get go have how i if in is it its me my of on or "
                  "roast should so that the there this to use was what when where which who why will with you your".split())
# what people type -> a word our own text uses for it
_ALSO = {"place": "tip", "placement": "tip", "insert": "tip", "position": "tip", "accurate": "range", "accuracy": "range",
         "safety": "safe", "circumference": "girth", "password": "key", "container": "docker", "thermometer": "probe",
         "sensor": "probe", "late": "behind", "backup": "back"}


@dataclass(frozen=True)
class Entry:
    title: str
    text: str
    source: str
    boost: float = 1.0


class _Faq(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.entries: list[Entry] = []
        self._id: str | None = None
        self._in_title = False
        self._title: list[str] = []
        self._text: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "details" and "q" in (a.get("class") or "").split():
            self._id, self._title, self._text = a.get("id") or "", [], []
        elif tag == "summary":
            self._in_title = True

    def handle_endtag(self, tag):
        if tag == "summary":
            self._in_title = False
        elif tag in ("p", "li"):
            self._text.append("\n")
        elif tag == "details" and self._id is not None:
            text = "\n".join(" ".join(ln.split()) for ln in "".join(self._text).splitlines() if ln.strip())
            self.entries.append(Entry(" ".join("".join(self._title).split()), text, f"FAQ page, /faq.html#{self._id}", FAQ_BOOST))
            self._id = None

    def handle_data(self, data):
        if self._id is not None:
            (self._title if self._in_title else self._text).append(data)


def _sections(name: str, md: str) -> list[Entry]:
    out: list[Entry] = []
    title, lines, fenced = "", [], False

    def put() -> None:
        text = "\n".join(lines).strip()
        if title and text:
            out.append(Entry(title, text, f"{name}, \"{title}\""))
    for ln in md.splitlines():
        if ln.startswith("```"):
            fenced = not fenced
        m = None if fenced else re.match(r"#{1,4}\s+(.+)", ln)
        if m:
            put()
            title, lines = m[1].strip(), []
        else:
            lines.append(ln)
    put()
    return out


@lru_cache(maxsize=4)
def entries(root: Path = ROOT) -> tuple[Entry, ...]:
    """Every answer there is. A file that is not there (the container has no docs/) is left out."""
    out: list[Entry] = []
    for name in (FAQ, *DOCS):
        try:
            text = (root / name).read_text(encoding="utf-8")
        except OSError:
            continue
        if name == FAQ:
            p = _Faq()
            p.feed(text)
            out += p.entries
        else:
            out += _sections(name, text)
    return tuple(out)


def _stem(w: str) -> str:
    for end in ("ing", "ed", "es", "s"):
        if w.endswith(end) and len(w) - len(end) >= 3:
            return w[:-len(end)]
    return w


def _words(text: str) -> list[str]:
    return [_stem(w) for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _STOP]


def search(question: str, limit: int = 3, root: Path = ROOT) -> list[Entry]:
    """The best matches, best first. Empty when nothing shares a word with the question."""
    asked = re.findall(r"[a-z0-9]+", question.lower())
    want = set(_words(" ".join(asked))) | {_stem(_ALSO[w]) for w in asked if w in _ALSO}
    found = entries(root)
    bags = [(Counter(_words(e.title)), Counter(_words(e.text))) for e in found]
    scored = []
    for e, (title, body) in zip(found, bags):
        score = 0.0
        for w in want:
            seen = sum(1 for t, b in bags if w in t or w in b)
            if seen:
                rare = math.log(1 + len(bags) / seen)
                score += rare * (3.0 * (w in title) + min(body[w], 3) / 3 * 1.5)
        if score:
            scored.append((score * e.boost, e))
    scored.sort(key=lambda x: -x[0])
    return [e for s, e in scored[:limit] if s >= scored[0][0] * 0.35]


def shorten(text: str, limit: int = MAX_TEXT) -> str:
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + " [...]"
