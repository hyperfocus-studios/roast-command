"""Copy a cook to another machine: export one cook or several as a zip, import one from a zip.

    python -m roastcmd.archive export COOK_ID [-o FILE] [--raw]
    python -m roastcmd.archive export --all [-o FILE] [--raw]
    python -m roastcmd.archive import FILE

The raw radio log holds every nearby thermometer heard during the cook, not only yours, with their ids (docs/RADIO_SETUP.md), so it is only
exported on request. It is kept for every cook together in `data/radio/`, and the export takes the
lines from the cook's time span; a cook from before that keeps its own `rtl433_raw.jsonl`. A zip to import can come from anyone: it is read and checked completely, in
memory, before anything is written, and it never replaces a cook that is already there. Imported cooks are
marked by an `imported.json` in their folder, and "resume the latest cook" skips them.

A zip of several cooks holds each cook's own zip, unchanged, so any one of them can be imported by itself.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import secrets
import shutil
import stat
import sys
import tempfile
import time
import zipfile
import zlib
from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import IO, Any

from . import identity, timed_notes
from .limits import OPTIONAL, PLAN_LIMITS, SETPOINT_F, check_cook, check_number
from .models import Status
from .notices import LEVELS, MAX_TEXT, NOTICES_FILE, read_bytes
from .profiles import check_cut
from .store import PLANS_FILE, CookStore, crew_from_list, crew_to_list, event_from_dict, parse_events, parse_readings, plan_from_dict, reading_from_dict, roast_from_dict

MB = 1024 * 1024
MANIFEST = "export.json"     # in the zip only: which cook it was, its guid and app versions (identity.py), and when and by which version it was exported
IMPORTED = "imported.json"   # in an imported cook's folder only
REQUIRED = ("roast.json", "plan.json")
LOGS = ("readings.jsonl", "events.jsonl", "predictions.jsonl")
ALERTS = NOTICES_FILE         # the kept alerts; a cook from before they were kept has no such file
PLANS = PLANS_FILE           # how the plan changed; a cook from before it was kept, or whose plan never changed, has none
RAW = "rtl433_raw.jsonl"
NOTES = "notes.txt"          # debrief.NOTES_FILE: the notes typed on the past cooks page, plain text
TIMED_NOTES = timed_notes.TIMED_NOTES_FILE   # the notes with a time, in the debrief's log
# Every name a zip may hold, with its largest uncompressed size. A long cook logs a few MB.
MAX_FILE = {MANIFEST: MB // 16, "roast.json": MB // 16, "plan.json": MB // 16,
            "readings.jsonl": 32 * MB, "events.jsonl": 4 * MB, "predictions.jsonl": 32 * MB, RAW: 64 * MB,
            ALERTS: 20 * MB,   # just over notices.COOK_MAX_BYTES, so alerts alone never stop an export
            NOTES: MB // 16, PLANS: 4 * MB,
            TIMED_NOTES: 4 * MB}   # room for timed_notes.MAX_NOTES of the longest
MAX_TOTAL = 96 * MB
MAX_ZIP = 32 * MB
MAX_BUNDLE = 512 * MB         # several cooks in one zip; a cook is usually well under 1 MB
MAX_BUNDLE_COOKS = 1000
SKIPPED = "skipped.txt"      # in a zip of several cooks only: the cooks left out of it, and why

TEMP_F = (-60, 1000)         # wider than any probe reads; catches junk, not unusual cooks
YEARS = (2020, 2100)
MAX_AHEAD = timedelta(days=2)   # the demo's clock runs ahead, and another PC's may be wrong
MAX_SPAN = timedelta(days=7)    # the engine simulates every minute, so a wrong year would never finish
COOK_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
WINDOWS_DEVICE = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)", re.IGNORECASE)


class ArchiveError(ValueError):
    """The cook can't be exported, or the zip can't be imported. The message is for the user."""


class TooLarge(ArchiveError):
    pass


@dataclass(frozen=True)
class Imported:
    cook_id: str
    original_id: str | None   # None when the zip does not say, e.g. one made by hand

    @property
    def message(self) -> str:
        if self.original_id in (None, self.cook_id):
            return f"imported cook {self.cook_id}"
        return f"imported as {self.cook_id}, because there is already a cook {self.original_id}"


def is_imported(store: CookStore, cid: str) -> bool:
    return (store.path(cid) / IMPORTED).exists()


def own_cooks(store: CookStore) -> list[str]:
    """The cooks recorded here, oldest first: the ones "resume the latest" may pick from."""
    return [c for c in store.list_cooks() if not is_imported(store, c)]


# ---------------------------------------------------------------------- strict JSON

def _refuse(text: str) -> Any:
    raise ValueError(f"{text[:20]} is not a usable number")


def _float(text: str) -> float:
    v = float(text)
    return v if abs(v) < float("inf") else _refuse(text)   # 1e999 parses as infinity


def _int(text: str) -> int:
    return int(text) if len(text) <= 18 else _refuse(text)


def _parse(text: str) -> dict[str, Any]:
    """A JSON object with only finite numbers. ValueError for anything else."""
    try:
        d = json.loads(text, parse_constant=_refuse, parse_float=_float, parse_int=_int)
    except json.JSONDecodeError as e:
        raise ValueError(f"not valid JSON ({e.msg})") from None
    except RecursionError:
        raise ValueError("nested too deeply") from None
    if not isinstance(d, dict):
        raise ValueError("expected a JSON object")
    return d


# ---------------------------------------------------------------------- export

def export_name(cid: str) -> str:
    return f"cook-{_portable_id(cid)}.zip"


def _portable_id(cid: str) -> str:
    """The id as another machine will accept it. Only differs for folders renamed by hand."""
    s = re.sub(r"[^A-Za-z0-9_-]+", "-", cid).strip("-_")[:64]
    return s if s and not WINDOWS_DEVICE.fullmatch(s) else "cook"


def _clean_log(name: str, data: bytes) -> bytes:
    """The usable lines. The last one may be half written, during a cook or after a crash; the
    store skips such lines when it loads a cook, so leaving them out loses nothing. The same goes for a
    damaged reading, which an import would refuse the whole cook for."""
    parse = {"readings.jsonl": parse_readings, "events.jsonl": parse_events}.get(name)
    if parse:
        bad = {b.line for b in parse(data)[1]}
        data = b"\n".join(line for n, line in enumerate(data.splitlines(), 1) if n not in bad)
    out = []
    for line in data.decode("utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            _parse(line)
        except ValueError:
            if name != "predictions.jsonl":
                continue
            try:  # a forecast with one NaN in it is still worth keeping
                line = json.dumps(json.loads(line, parse_constant=lambda _: None))
                _parse(line)
            except (ValueError, RecursionError):
                continue
        out.append(line + "\n")
    return "".join(out).encode("utf-8")


def _clean_lines(name: str, data: bytes, now: datetime) -> bytes:
    """The alerts, timed notes or plan changes an import will take. One damaged line must not make the whole cook impossible to import, and the
    pages skip nearly all of these anyway (notices._read, timed_notes.read)."""
    out = []
    for line in data.split(b"\n"):
        try:
            CHECKS[name](_parse(line.decode("utf-8")), now)
        except (ValueError, KeyError, TypeError, OverflowError):
            continue
        out.append(line + b"\n")
    return b"".join(out)


def _read_object(path: Path) -> bytes:
    """roast.json or plan.json. A live cook in another process may be rewriting it, so try again."""
    for attempt in range(5):
        if attempt:
            time.sleep(0.05)
        try:
            data = path.read_bytes()
            _parse(data.decode("utf-8"))
            return data
        except FileNotFoundError:
            raise ArchiveError(f"this cook has no {path.name}") from None
        except (ValueError, PermissionError) as e:   # a save in another process may be swapping the file in
            problem = e
    # Not the whole OSError: its text holds the full path, and this can end up in a zip that gets shared.
    raise ArchiveError(f"{path.name} can't be read: {getattr(problem, 'strerror', None) or problem}")


def _without_crew(roast_json: bytes) -> bytes:
    d = _parse(roast_json.decode("utf-8"))
    d.pop("crew", None)
    return json.dumps(d, indent=2).encode()


def _cleaned_crew(roast_json: bytes) -> bytes:
    """roast.json with its crew as `store.crew_from_list` reads it, so what an import could not read is not kept on disk."""
    d = _parse(roast_json.decode("utf-8"))
    if "crew" not in d:
        return roast_json
    crew = crew_to_list(crew_from_list(d.pop("crew")))
    if crew:
        d["crew"] = crew
    return json.dumps(d, indent=2).encode()


def export_cook(store: CookStore, cid: str, raw: bool = False, now: datetime | None = None,
                lock: AbstractContextManager | None = None, with_names: bool = True) -> bytes:
    """The cook as a zip. `lock` is the session's when the cook is live, so no file is caught
    half rewritten; it is held only while the files are read. `with_names` False leaves out the crew's names (#221):
    not the notes, which are free text and may still name someone."""
    if cid not in store.list_cooks():   # also keeps "../x" and absolute paths inside the store
        raise FileNotFoundError(f"no cook {cid!r}")
    d = store.path(cid)
    names = [n for n in LOGS + (PLANS, ALERTS, NOTES, TIMED_NOTES) + ((RAW,) if raw else ()) if (d / n).exists()]
    size = sum((d / n).stat().st_size for n in names)
    for n in names:
        if (d / n).stat().st_size > MAX_FILE[n] or size > MAX_TOTAL:
            raise TooLarge("this cook is too big to export" + (" with the raw radio log" if raw else ""))
    with lock or nullcontext():
        files = {n: _read_object(d / n) for n in REQUIRED}
        if not with_names:
            files["roast.json"] = _without_crew(files["roast.json"])
        files |= {n: (d / n).read_bytes() for n in names if n not in (ALERTS, TIMED_NOTES)}
    if ALERTS in names:   # has a lock of its own, and is never rewritten: no need to hold up the session for it
        files[ALERTS] = read_bytes(d)
    if TIMED_NOTES in names:   # has a lock of its own too, and is only ever replaced whole
        files[TIMED_NOTES] = timed_notes.read_bytes(d)
    if raw and RAW not in names:
        files[RAW] = _raw_from_radio_log(store, cid, limit=min(MAX_FILE[RAW], MAX_TOTAL - sum(map(len, files.values()))))
        if len(files[RAW]) > MAX_FILE[RAW] or sum(map(len, files.values())) > MAX_TOTAL:
            raise TooLarge("this cook is too big to export with the raw radio log")
        names.append(RAW)
    now = now or datetime.now().astimezone()
    for n in names:
        if n == NOTES:   # text, not a log; one edited by hand may not be UTF-8, which the import requires
            files[n] = files[n].decode("utf-8", errors="replace").encode("utf-8")
        else:
            files[n] = _clean_lines(n, files[n], now) if n in LINE_LOGS else _clean_log(n, files[n])
    for n in (TIMED_NOTES, PLANS):   # nothing in it: a version from before the file existed can still import the cook
        if not files.get(n):
            files.pop(n, None)
    try:
        who = identity.ensure(d)
    except OSError:   # a guid that cannot be saved would be another one next time
        who = {}
    # In the manifest, not a file of its own: a version from before guids refuses a zip with a file it does not know.
    files[MANIFEST] = json.dumps({"cook_id": _portable_id(cid), "exported_at": now.isoformat(), "exported_by": identity.BUILD, **who},
                                 indent=2).encode()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n, data in files.items():
            z.writestr(n, data)
    out = buf.getvalue()
    if len(out) > MAX_ZIP:
        raise TooLarge("this cook is too big to export")
    return out


@dataclass(frozen=True)
class Bundle:
    file: IO[bytes]                  # a temporary file at its start, gone once closed
    cooks: list[str]                 # the ids in it
    skipped: list[tuple[str, str]]   # (id, why) of each cook left out


def bundle_name(now: datetime) -> str:
    return f"roast-command-cooks-{now:%Y%m%d-%H%M}.zip"


def finished_cooks(store: CookStore) -> list[str]:
    """What "all" means: the finished cooks recorded here. Imported ones are someone else's to share. A cook that can't be read
    is in the list too, so that an export names it as skipped instead of saying nothing."""
    from .debrief import list_cooks
    return [c["id"] for c in list_cooks(store) if (c["finished"] or c["problem"]) and not is_imported(store, c["id"])]


def export_cooks(store: CookStore, cids: Iterable[str], raw: bool = False, now: datetime | None = None,
                 lock_for: Callable[[str], AbstractContextManager | None] = lambda cid: None,
                 with_names: bool = True) -> Bundle:
    """Several cooks in one zip, each as the zip `export_cook` makes. A cook that can't be exported is left out and named in
    `skipped.txt`. ArchiveError if none could be. The caller closes the file."""
    now = now or datetime.now().astimezone()
    done: list[str] = []
    skipped: list[tuple[str, str]] = []
    used: set[str] = set()
    f = tempfile.TemporaryFile()
    try:
        with zipfile.ZipFile(f, "w", zipfile.ZIP_STORED) as z:   # the cooks are compressed already
            for cid in dict.fromkeys(cids):
                try:
                    data = export_cook(store, cid, raw=raw, now=now, lock=lock_for(cid), with_names=with_names)
                except ArchiveError as e:
                    skipped.append((cid, str(e)))
                    continue
                except FileNotFoundError:
                    skipped.append((cid, "not found, or one of its files is missing"))
                    continue
                except (OSError, ValueError, KeyError, TypeError):   # not its text: it can hold a path, and this file gets shared
                    skipped.append((cid, "its files can't be read"))
                    continue
                if f.tell() + len(data) > MAX_BUNDLE:
                    raise TooLarge("these cooks are too big for one file: choose fewer")
                name, n = export_name(cid), 2
                while name.lower() in used:   # only for folders renamed by hand
                    name, n = f"cook-{_portable_id(cid)}-{n}.zip", n + 1
                used.add(name.lower())
                z.writestr(name, data)
                done.append(cid)
            # An id from a request can hold half a character pair, which UTF-8 can't.
            lines = [f"{c}: {why}".encode("utf-8", errors="replace").decode("utf-8") for c, why in skipped]
            if skipped:
                z.writestr(SKIPPED, "These cooks could not be exported:\n\n" + "".join(f"{x}\n" for x in lines))
        if not done:   # no zip, so no skipped.txt: say why here
            more = f"; and {len(lines) - 5} more" if len(lines) > 5 else ""
            raise ArchiveError(f"none of these cooks could be exported ({'; '.join(lines[:5])}{more})"
                               if skipped else "there are no finished cooks to export")
        f.seek(0)
        return Bundle(f, done, skipped)
    except BaseException:
        f.close()
        raise


def _raw_from_radio_log(store: CookStore, cid: str, margin: timedelta = timedelta(minutes=5),
                        limit: int = MAX_FILE[RAW]) -> bytes:
    """The lines of the shared raw radio log (data/radio/) from this cook's first to last record."""
    from .radio import radio_dir, raw_lines_between
    _, _, readings, events = store.load(cid)
    times = [r.t for r in readings] + [e.t for e in events]
    if not times:
        return b""
    out, size = [], 0
    for line in raw_lines_between(radio_dir(store), min(times) - margin, max(times) + margin):
        out.append(line)
        size += len(line)
        if size > limit:   # stop reading a huge shared log as soon as the answer is known
            raise TooLarge("this cook is too big to export with the raw radio log")
    return "".join(out).encode("utf-8")


# ---------------------------------------------------------------------- import

def _check_entries(infos: list[zipfile.ZipInfo]) -> None:
    seen = set()
    inner = [i for i in infos if i.filename.startswith("cook-") and i.filename.endswith(".zip")]
    if inner and len(inner) >= len(infos) - 1:   # all but skipped.txt
        raise ArchiveError("this zip holds several cooks: unzip it, then import each cook's zip")
    for i in infos:
        # zipfile tidies `filename` (cuts it at a NUL, turns \ into / on Windows); the original must match too
        name = i.orig_filename
        if name not in MAX_FILE or i.filename != name:
            raise ArchiveError(f"unexpected file {name[:80]!r}: the zip may only hold a cook's own files, "
                               "not inside a folder")
        if name in seen:
            raise ArchiveError(f"{name} is in the zip twice")
        seen.add(name)
        if i.flag_bits & 0x41:
            raise ArchiveError(f"{name} is encrypted")
        if stat.S_IFMT(i.external_attr >> 16) not in (0, stat.S_IFREG):
            raise ArchiveError(f"{name} is not a plain file")
        if i.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise ArchiveError(f"{name} uses an unsupported compression")
    for name in REQUIRED:
        if name not in seen:
            raise ArchiveError(f"not a cook: {name} is missing")


def _read_zip(data: bytes) -> dict[str, bytes]:
    if len(data) > MAX_ZIP:
        raise TooLarge(f"the zip is larger than {MAX_ZIP // MB} MB")
    if data.count(b"PK\x01\x02") > 1000:   # zipfile builds an object per entry before we can look
        raise ArchiveError("too many files in the zip")
    files, total = {}, 0
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            _check_entries(z.infolist())
            for i in z.infolist():
                # Count what really comes out: the sizes in the headers can lie.
                room = min(MAX_FILE[i.filename], MAX_TOTAL - total)
                with z.open(i) as f:
                    b = f.read(room + 1)
                if len(b) > room:
                    raise TooLarge(f"{i.filename} is too large")
                total += len(b)
                files[i.filename] = b
    except ArchiveError:
        raise
    except (zipfile.BadZipFile, zlib.error, EOFError, OSError, RuntimeError, ValueError) as e:
        raise ArchiveError(f"not a usable zip file: {e}"[:200]) from None
    return files


def _check_time(name: str, t: datetime) -> datetime:
    if t.tzinfo is None:
        raise ValueError(f"{name} has no time zone")
    if not YEARS[0] <= t.year < YEARS[1]:
        raise ValueError(f"{name} has the year {t.year}")
    return t


def _check_past(name: str, t: datetime, now: datetime) -> datetime:
    if _check_time(name, t) > now + MAX_AHEAD:
        raise ValueError(f"{name} is in the future")
    return t


def _check_text(d: dict[str, Any], *names: str) -> None:
    for n in names:
        if n in d and not (isinstance(d[n], str) and len(d[n]) <= 1000):
            raise ValueError(f"{n} must be a short text")


def _check_roast_and_plan(roast_d: dict[str, Any], plan_d: dict[str, Any]) -> None:
    roast, plan = roast_from_dict(roast_d), plan_from_dict(plan_d)
    check_cut(roast.cut)
    check_cook(roast, replace(plan, cookers=()))   # check_cook takes only this computer's cookers; a saved cook may have others
    if plan.profile is not None:
        _check_text(plan_d, "profile")
    _check_text(plan_d.get("cookers") or {}, *(phase.value for phase, _ in plan.cookers))
    if plan.dinner_time is not None:
        _check_time("dinner_time", plan.dinner_time)


def _check_reading(d: dict[str, Any], now: datetime) -> datetime:
    r = reading_from_dict(d)
    check_number("temp_f", d["temp_f"], TEMP_F)
    _check_text(d, "probe_id", "source")
    return _check_past("t", r.t, now)


def _check_event(d: dict[str, Any], now: datetime) -> datetime:
    e = event_from_dict(d)
    if e.oven_setpoint_f is not None:
        check_number("oven_setpoint_f", e.oven_setpoint_f, SETPOINT_F)
    _check_text(d, "note")
    return _check_past("t", e.t, now)


def _check_prediction(d: dict[str, Any], now: datetime) -> datetime:
    Status(d["status"])
    for k in ("pull_time", "pull_time_lo", "pull_time_hi", "dinner_ready_time"):
        if d.get(k) is not None:
            _check_time(k, datetime.fromisoformat(d[k]))
    for k, kind in (("fitted_params", dict), ("notes", list), ("core_forecast", list), ("profile", list)):
        if not isinstance(d.get(k, kind()), kind):
            raise ValueError(f"{k} is not a {kind.__name__}")
    return _check_past("computed_at", datetime.fromisoformat(d["computed_at"]), now)


def _check_alert(d: dict[str, Any], now: datetime) -> datetime:
    """One kept alert, as notices.record writes it. Its `cook_id` may be any short text: readers go by the folder."""
    if d["level"] not in LEVELS:
        raise ValueError(f"level must be one of {', '.join(LEVELS)}")
    if not (isinstance(d["text"], str) and d["text"].strip() and len(d["text"]) <= MAX_TEXT):
        raise ValueError(f"text must be 1 to {MAX_TEXT} characters")
    _check_text(d, "id", "pull_alarm", *(k for k in ("cook_id", "cook_name") if d.get(k) is not None))
    return _check_past("t", datetime.fromisoformat(d["t"]), now)


def _check_timed_note(d: dict[str, Any], now: datetime) -> datetime:
    return _check_past("t", timed_notes.check(d)["t"], now)


def _check_plan_change(d: dict[str, Any], now: datetime) -> datetime:
    """One line of plans.jsonl, as CookSession writes it. A field this version does not know may have any simple value."""
    field = d["field"]
    if not (isinstance(field, str) and field):
        raise ValueError("field must be a short text")
    _check_text({"by": d["by"]}, "by")
    _check_text(d, "field")
    for k in ("old", "new"):
        v = d[k]
        if v is None and (field not in PLAN_LIMITS or field in OPTIONAL):
            continue
        if field in PLAN_LIMITS:
            check_number(f"{k} {field}", v, PLAN_LIMITS[field])
        elif field == "dinner_time":
            _check_time(f"{k} {field}", datetime.fromisoformat(v))
        elif isinstance(v, dict):   # cookers
            _check_text(v, *v)
        elif not isinstance(v, (bool, int, float)):
            _check_text(d, k)
    return _check_past("t", datetime.fromisoformat(d["t"]), now)


CHECKS = {"readings.jsonl": _check_reading, "events.jsonl": _check_event, "predictions.jsonl": _check_prediction,
          ALERTS: _check_alert, TIMED_NOTES: _check_timed_note, PLANS: _check_plan_change}
LINE_LOGS = (ALERTS, TIMED_NOTES, PLANS)   # exported a checked line at a time, split only at \n
# Not part of the cook's time span: an old cook opened again predicts again, and can raise alerts again. A note can have any time, and a plan can change after the cook.
NOT_IN_SPAN = ("predictions.jsonl", ALERTS, TIMED_NOTES, PLANS)


def _check_contents(files: dict[str, bytes], now: datetime) -> tuple[str | None, datetime]:
    """(original cook id, when the cook began). ArchiveError unless the store and the engine can use it all."""
    where = ""
    times: list[datetime] = []
    try:
        text = {}
        for where, b in files.items():
            text[where] = b.decode("utf-8")
        objects = {}
        for where in (MANIFEST, *REQUIRED):
            objects[where] = _parse(text[where]) if where in text else {}
        where = "roast.json and plan.json"
        _check_roast_and_plan(*(objects[n] for n in REQUIRED))
        where = MANIFEST
        original = objects[MANIFEST].get("cook_id")
        if original is not None and not (isinstance(original, str) and COOK_ID.fullmatch(original)
                                         and not WINDOWS_DEVICE.fullmatch(original)):
            raise ValueError("cook_id is not a cook id")
        if "guid" in objects[MANIFEST]:
            identity.check(objects[MANIFEST])
        for name in (*LOGS, *LINE_LOGS, RAW):
            first = last = None
            log = text.get(name, "")
            # split as the readers do: the store at any line break, the others only at \n (their text may hold a U+2028)
            for n, line in enumerate(log.split("\n") if name in LINE_LOGS else log.splitlines(), 1):
                where = f"{name} line {n}"
                if not line.strip():
                    continue
                d = _parse(line)
                if name in CHECKS:
                    t = CHECKS[name](d, now)
                    first, last = min(first or t, t), max(last or t, t)
            if first and last and name not in NOT_IN_SPAN:
                times += [first, last]
        where = "readings.jsonl and events.jsonl"
        if times and max(times) - min(times) > MAX_SPAN:
            raise ValueError(f"the cook is longer than {MAX_SPAN.days} days")
    except KeyError as e:
        raise ArchiveError(f"{where}: {e} is missing"[:200]) from None
    except (ValueError, TypeError, AttributeError, OverflowError) as e:
        raise ArchiveError(f"{where}: {e}"[:200]) from None
    return original, min(times, default=now)


def _move_into_place(store: CookStore, src: Path, wanted: str) -> str:
    """Rename src to a free cook id. Renaming never replaces a cook, even one made a moment ago."""
    tries = 0
    while True:
        cid, i = wanted, 2
        while os.path.lexists(store.path(cid)):
            cid, i = f"{wanted}-{i}", i + 1
        try:
            os.rename(src, store.path(cid))
            return cid
        except OSError:   # the id was just taken, or a virus scanner has a file open
            tries += 1
            if tries == 10:
                raise
            time.sleep(0.1)


def import_cook(store: CookStore, data: bytes, now: datetime | None = None) -> Imported:
    """Add the cook in a zip to the store, under a new id if its own is taken."""
    now = now or datetime.now().astimezone()
    files = _read_zip(data)
    original, began = _check_contents(files, now)
    manifest = _parse(files.pop(MANIFEST, b"{}").decode("utf-8"))
    if "guid" in manifest:   # the same cook keeps its guid on every machine; one without gets its own when it is opened or exported
        files[identity.IDENTITY_FILE] = json.dumps(identity.check(manifest), indent=2).encode()
    files["roast.json"] = _cleaned_crew(files["roast.json"])
    files[IMPORTED] = json.dumps({"original_id": original, "imported_at": now.isoformat()}, indent=2).encode()
    # list_cooks wants roast.json directly in a cook's folder, so it never sees this one.
    tmp = store.root / f".import-{secrets.token_hex(6)}"
    try:
        cook = tmp / "cook"
        cook.mkdir(parents=True)
        for name in (*REQUIRED, *LOGS, *LINE_LOGS, RAW, NOTES, IMPORTED, identity.IDENTITY_FILE):
            if name in files or name in LOGS:
                (cook / name).write_bytes(files.get(name, b""))
        return Imported(_move_into_place(store, cook, original or store.new_cook_id(began, "imported")), original)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------- command line

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m roastcmd.archive", description="Copy a cook to another machine")
    sub = ap.add_subparsers(dest="cmd", required=True)
    ex = sub.add_parser("export", help="write a cook, or all of them, to a zip")
    which = ex.add_mutually_exclusive_group(required=True)
    which.add_argument("cook_id", nargs="?")
    which.add_argument("--all", action="store_true", help="every finished cook recorded here (not imported ones), in one zip")
    ex.add_argument("-o", "--out", help="zip to write (default: cook-<COOK_ID>.zip here, or roast-command-cooks-<TIME>.zip for --all)")
    ex.add_argument("--no-names", action="store_true",
                    help="leave out the names of the people on the cook (notes are not changed)")
    ex.add_argument("--raw", action="store_true",
                    help="include the raw radio log: every nearby thermometer heard during the cook, "
                         "not only yours, with their ids")
    im = sub.add_parser("import", help="add a cook from a zip")
    im.add_argument("file")
    for p in (ex, im):
        p.add_argument("--data", help="cooks directory (default: data/cooks)")
    a = ap.parse_args(argv)
    store = CookStore(a.data)
    try:
        if a.cmd == "export" and a.all:
            now = datetime.now().astimezone()
            try:
                b = export_cooks(store, finished_cooks(store), raw=a.raw, now=now, with_names=not a.no_names)
            except TooLarge:   # "choose fewer" is for the page: there is nothing to choose here
                raise TooLarge(f"these cooks are over {MAX_BUNDLE // MB} MB together: {'leave out --raw, or ' if a.raw else ''}"
                               "export them one at a time by COOK_ID") from None
            out = Path(a.out or bundle_name(now))
            with b.file, open(out, "xb") as f:
                shutil.copyfileobj(b.file, f)
            print(f"wrote {out} with {len(b.cooks)} cook{'' if len(b.cooks) == 1 else 's'}")
            for cid, why in b.skipped:
                print(f"skipped {cid}: {why}", file=sys.stderr)
        elif a.cmd == "export":
            data = export_cook(store, a.cook_id, raw=a.raw, with_names=not a.no_names)
            out = Path(a.out or export_name(a.cook_id))
            with open(out, "xb") as f:   # never replaces a file
                f.write(data)
            print(f"wrote {out}")
        else:
            with open(a.file, "rb") as f:
                print(import_cook(store, f.read(MAX_ZIP + 1)).message)
    except (ArchiveError, OSError) as e:
        print(f"{a.cmd} failed: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
