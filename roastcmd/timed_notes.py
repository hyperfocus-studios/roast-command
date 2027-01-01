"""Notes with a time (#463), written on a cook's debrief and listed in its log beside what the app logged.

They are in `timed-notes.jsonl` in the cook's folder, one JSON object per line: `{id, t, text}`, `t` with its time zone. Only
the debrief reads them, and the awards through it (awards.py): nothing here reaches the engine or a
forecast. The free-text note (`notes.txt`, debrief.py) is separate.

Reading is forgiving: a damaged line is skipped. Saving keeps such a line as it is, so a slip in a hand edit is never
lost. The page makes the id, so a save sent twice is one note, and says what the note was when it was opened (`was`), so a
change made on another device is never overwritten unseen.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from .store import _replace

TIMED_NOTES_FILE = "timed-notes.jsonl"
MAX_TEXT = 1000                         # characters in one note
MAX_NOTES = 500                         # in one cook
YEARS = (2020, 2100)                    # as in an import (archive.YEARS)
CLOCK_SLACK = timedelta(minutes=5)      # another device's clock may run a little ahead of the server's
NOTE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")

_lock = threading.Lock()


class Conflict(ValueError):
    """The note was changed or deleted since the page read it. Nothing was saved."""


def check(d: Any) -> dict[str, Any]:
    """`{id, t, text}` with `t` as a datetime, from a saved line or a request. ValueError if it is not a usable note."""
    if not isinstance(d, dict):
        raise ValueError("a note must be a JSON object")
    nid, t, text = d.get("id"), d.get("t"), d.get("text")
    if not (isinstance(nid, str) and NOTE_ID.fullmatch(nid)):
        raise ValueError("id is not a note id")
    if not isinstance(text, str):
        raise ValueError("a note must be text")
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        raise ValueError("the note is empty")
    if len(text) > MAX_TEXT:
        raise ValueError(f"a note can be at most {MAX_TEXT:,} characters (this is {len(text):,})")
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("the note contains characters that can't be saved") from None
    try:
        when = datetime.fromisoformat(t)
    except (TypeError, ValueError):
        raise ValueError("the note needs a date and a time") from None
    if when.utcoffset() is None:
        raise ValueError("the note's time has no time zone")
    if when.utcoffset() % timedelta(minutes=1):     # Python reads such an offset, a browser does not
        raise ValueError("the note's time zone is not in whole minutes")
    if not YEARS[0] <= when.year < YEARS[1]:
        raise ValueError(f"the note's time has the year {when.year}")
    return {"id": nid, "t": when, "text": text}


def _lines(folder: Path) -> list[tuple[bytes, dict[str, Any] | None]]:
    """(the line as it is, its note, or None when it is damaged). Caller holds `_lock`."""
    try:
        raw = (folder / TIMED_NOTES_FILE).read_bytes()
    except FileNotFoundError:
        return []
    out = []
    for line in raw.split(b"\n"):      # not splitlines: a note's text may hold a U+2028
        if not line.strip():
            continue
        try:
            out.append((line, check(json.loads(line.decode("utf-8")))))
        except (ValueError, RecursionError):   # not JSON, not UTF-8 (a ValueError), nested too deeply, or not a note
            out.append((line, None))
    return out


def _notes(lines: list[tuple[bytes, dict[str, Any] | None]]) -> list[dict[str, Any]]:
    first: dict[str, dict[str, Any]] = {}
    for _, n in lines:
        if n is not None:
            first.setdefault(n["id"], n)   # an id twice can only come from a hand edit
    return sorted(first.values(), key=lambda n: n["t"])


def read(folder: Path) -> list[dict[str, Any]]:
    """The cook's timed notes, oldest first. A cook without the file has none."""
    with _lock:
        return _notes(_lines(folder))


def read_bytes(folder: Path) -> bytes:
    """The file as it is, for an export."""
    with _lock:
        return (folder / TIMED_NOTES_FILE).read_bytes()


def _same(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return a["t"] == b["t"] and a["text"] == b["text"]


def save(folder: Path, note: Any, was: Any, now: datetime) -> list[dict[str, Any]]:
    """Add a note (`was` None) or correct the one that read `was`, and return all of them. Conflict when it no longer
    reads that; ValueError if it can't be saved."""
    new = check(note)
    if new["t"] > now + CLOCK_SLACK:
        raise ValueError("the note's time is in the future")
    old = None if was is None else check({**was, "id": new["id"]} if isinstance(was, dict) else was)
    with _lock:
        lines = _lines(folder)
        notes = _notes(lines)
        cur = next((n for n in notes if n["id"] == new["id"]), None)
        if cur is not None and _same(cur, new):
            return notes            # the same save again: a double tap, or its first answer was lost
        if cur is None and old is not None:
            raise Conflict("this note was deleted since you opened it")
        if cur is not None and (old is None or not _same(cur, old)):
            raise Conflict("this note has changed since you opened it")
        if cur is None and len(notes) >= MAX_NOTES:
            raise ValueError(f"a cook can have at most {MAX_NOTES} notes")
        line = json.dumps({**new, "t": new["t"].isoformat()}, ensure_ascii=False).encode("utf-8")
        out, placed = [], False
        for raw, n in lines:
            if n is None or n["id"] != new["id"]:
                out.append((raw, n))
            elif not placed:
                out.append((line, new))
                placed = True
        if not placed:
            out.append((line, new))
        _write(folder, out)
        return _notes(out)


def delete(folder: Path, nid: Any, was: Any) -> list[dict[str, Any]]:
    """Delete the note that read `was` and return the rest. One that is already gone is not an error."""
    old = check({**was, "id": nid} if isinstance(was, dict) else was)
    with _lock:
        lines = _lines(folder)
        cur = next((n for n in _notes(lines) if n["id"] == nid), None)
        if cur is not None:
            if not _same(cur, old):
                raise Conflict("this note has changed since you opened it")
            lines = [(raw, n) for raw, n in lines if n is None or n["id"] != nid]
            _write(folder, lines)
        return _notes(lines)


def _write(folder: Path, lines: list[tuple[bytes, Any]]) -> None:
    """The whole file at once, so a crash leaves the old one or the new one. Caller holds `_lock`."""
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".timed-notes-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(b"".join(raw + b"\n" for raw, _ in lines))
            f.flush()
            os.fsync(f.fileno())
        _replace(Path(tmp), folder / TIMED_NOTES_FILE)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
