"""Which cook this is, and which versions of the app ran it: `identity.json` in the cook's folder.

    {"guid": "<uuid4>", "runs": [{"t": "<when>", "version": "0.3.0", "commit": "<40 hex>", "tag": "v0.3.0"}]}

The cook id is a start time and a label, and an import may change it. The guid never changes, so a zip, a post-mortem
and the cook in the store can be matched. A run is added when a cook is opened by a different version than the last one;
`commit` and `tag` are left out when they are not known. A cook from before this file gets a guid when it is next opened
or exported. The versions that ran it before that stay unknown: its first run is then later than its first reading.
"""
from __future__ import annotations

import json
import os
import re
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from . import __version__

IDENTITY_FILE = "identity.json"
COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
TAG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,99}")
_lock = threading.Lock()


def git_commit(root: Path) -> str | None:
    """The commit checked out in `root`, or None if it is not a git checkout (a ZIP, the Docker image). Read from the
    files, not with the git command: that would find a repository around a ZIP and name its commit."""
    try:
        git = root / ".git"
        if git.is_file():   # a worktree
            git = root / git.read_text(encoding="utf-8").strip().removeprefix("gitdir: ")
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if head.startswith("ref: "):
            ref = head[5:]
            common = git / (git / "commondir").read_text(encoding="utf-8").strip() if (git / "commondir").exists() else git
            loose = common / ref
            if loose.is_file():
                head = loose.read_text(encoding="utf-8").strip()
            else:
                packed = (common / "packed-refs").read_text(encoding="utf-8").splitlines()
                head = next((p[0] for p in map(str.split, packed) if p[1:] == [ref]), "")
        return head if COMMIT.fullmatch(head) else None
    except (OSError, ValueError):
        return None


def _build() -> dict[str, str]:
    # A checkout knows its commit; a Docker image has no .git, so the release build passes the commit in
    given = os.environ.get("ROAST_SOURCE_COMMIT", "").strip().lower()
    commit = git_commit(Path(__file__).resolve().parent.parent) or (given if COMMIT.fullmatch(given) else None)
    tag = os.environ.get("ROAST_SOURCE_TAG", "").strip()
    version = re.sub(r"[^A-Za-z0-9._+-]+", "-", __version__).strip("-")[:100] or "unknown"   # a fork may write anything there
    return ({"version": version} | ({"commit": commit} if commit else {})
            | ({"tag": tag} if TAG.fullmatch(tag) else {}))


# Read once, when the app starts: a `git pull` under a running app does not change the code it runs.
BUILD = _build()


def _check_guid(guid: Any) -> str:
    try:
        if isinstance(guid, str) and str(uuid.UUID(guid)) == guid:
            return guid
    except ValueError:
        pass
    raise ValueError("guid is not a GUID")


def _check_run(r: Any) -> dict[str, str]:
    if not (isinstance(r, dict) and isinstance(r.get("t"), str) and datetime.fromisoformat(r["t"]).tzinfo
            and isinstance(r.get("version"), str) and TAG.fullmatch(r["version"])):
        raise ValueError("a run needs a version and a time with its time zone")
    for k, form in (("commit", COMMIT), ("tag", TAG)):
        if k in r and not (isinstance(r[k], str) and form.fullmatch(r[k])):
            raise ValueError(f"a run has an unusable {k}")
    return {k: r[k] for k in ("t", "version", "commit", "tag") if k in r}


def check(d: dict[str, Any]) -> dict[str, Any]:
    """The guid and runs in `d`, and nothing else. ValueError if any of it is not as this module writes it."""
    guid, runs = _check_guid(d.get("guid")), d.get("runs", [])
    if not isinstance(runs, list):
        raise ValueError("runs is not a list")
    return {"guid": guid, "runs": [_check_run(r) for r in runs]}


def read(folder: Path) -> dict[str, Any] | None:
    """The cook's guid and its usable runs: a damaged run must not cost the cook its guid. None without a usable guid.
    An OSError other than "no such file" is raised: a file that is only busy must not be taken for a missing one, which
    would give the cook a second guid."""
    try:
        d = json.loads((folder / IDENTITY_FILE).read_text(encoding="utf-8"))
        if not isinstance(d, dict):
            return None
        out: dict[str, Any] = {"guid": _check_guid(d.get("guid")), "runs": []}
    except (FileNotFoundError, ValueError, RecursionError):
        return None
    for r in d["runs"] if isinstance(d.get("runs"), list) else []:
        try:
            out["runs"].append(_check_run(r))
        except ValueError:
            continue
    return out


def _read_or_new(folder: Path) -> tuple[dict[str, Any], bool]:
    """(guid and runs, whether the guid is new). A file without a usable guid is kept as identity.json.bad."""
    d = read(folder)
    if d is not None:
        return d, False
    path = folder / IDENTITY_FILE
    if path.exists():
        os.replace(path, path.with_name(IDENTITY_FILE + ".bad"))
    return {"guid": str(uuid.uuid4()), "runs": []}, True


def ensure(folder: Path) -> dict[str, Any]:
    """The cook's guid and runs. A cook without a guid gets one, which is saved."""
    with _lock:
        d, new = _read_or_new(folder)
        return _save(folder, d) if new else d


def note_run(folder: Path, now: datetime) -> None:
    """The cook is being opened by this version of the app."""
    with _lock:
        d, _ = _read_or_new(folder)
        last = {k: v for k, v in d["runs"][-1].items() if k != "t"} if d["runs"] else None
        if last != BUILD:
            _save(folder, d | {"runs": [*d["runs"], {"t": now.isoformat(), **BUILD}]})


def _save(folder: Path, d: dict[str, Any]) -> dict[str, Any]:
    from .store import _write_whole
    _write_whole(folder / IDENTITY_FILE, json.dumps(d, indent=2))
    return d
