"""The user's own cookers: data/cookers/<id>/cooker.json, next to data/cooks/ (docs/adr/0001-cooks-cookers-probes.md, #22).

A cook names the cooker it uses by id (`CookPlan.cookers`). So far this only records which one a cook was in, so a
learned profile (#135) knows whose readings it has: no prediction uses it.
"""
from __future__ import annotations

import json
import re
import threading
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from .models import Cooker, CookerKind, Phase
from .store import CookStore, _write_whole

NAME_MAX = 40
_ID = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")


class CookerExists(ValueError):
    """There is already a cooker with this name."""


class CookerInUse(ValueError):
    """Something still needs this cooker, so it cannot be deleted."""


class NoCooker(LookupError):
    """There is no saved cooker with this id."""


def cookers_dir(store: CookStore) -> Path:
    """`data/cookers/` next to `data/cooks/`."""
    return store.root.parent / "cookers"


def cooker_to_dict(c: Cooker) -> dict[str, Any]:
    return {**asdict(c), "kind": c.kind.value}


def _name(raw: Any) -> str:
    if not isinstance(raw, str):
        raise ValueError("name must be text")
    name = " ".join(raw.split())
    if not name or not name.isprintable():
        raise ValueError("give the cooker a name")
    if len(name) > NAME_MAX:
        raise ValueError(f"name is too long (at most {NAME_MAX} characters)")
    return name


def _kind(raw: Any) -> CookerKind:
    try:
        return CookerKind(raw)
    except ValueError:
        raise ValueError(f"kind must be one of {', '.join(k.value for k in CookerKind)}") from None


class CookerStore:
    def __init__(self, root: str | Path):
        self.root = Path(root)   # made with the first cooker, not before
        self._mx = threading.Lock()

    def get(self, cooker_id: Any) -> Cooker | None:
        """A saved cooker, or None. Ids also come from request bodies and saved plans, so only a plain one is joined
        to the folder; a file that does not read as a cooker counts as not there."""
        if not isinstance(cooker_id, str) or not _ID.fullmatch(cooker_id):
            return None
        try:
            d = json.loads((self.root / cooker_id / "cooker.json").read_text(encoding="utf-8"))
            return Cooker(id=cooker_id, name=_name(d["name"]), kind=CookerKind(d.get("kind", "oven")),
                          temp_min_f=d.get("temp_min_f"), temp_max_f=d.get("temp_max_f"),
                          convection=bool(d.get("convection", False)))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def list(self) -> list[Cooker]:
        if not self.root.is_dir():
            return []
        found = (self.get(p.name) for p in self.root.iterdir())
        return sorted((c for c in found if c), key=lambda c: c.name.casefold())

    def _free(self, name: str, cooker_id: str | None = None) -> None:
        """CookerExists when a cooker other than ``cooker_id`` has this name."""
        if any(c.name.casefold() == name.casefold() and c.id != cooker_id for c in self.list()):
            raise CookerExists(f"there is already a cooker called {name}")

    def add(self, raw_name: Any, raw_kind: Any = CookerKind.OVEN.value) -> Cooker:
        """Save a new cooker. The id comes from the name and never changes, since cooks point at it."""
        name, kind = _name(raw_name), _kind(raw_kind)
        with self._mx:
            self._free(name)
            # "Top" -> "top-oven": readable in a saved plan, and never a name Windows reserves ("con", "nul")
            slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
            base = slug if kind.value in slug else f"{slug}-{kind.value}".strip("-")
            cid, i = base, 2
            while (self.root / cid).exists():
                cid, i = f"{base}-{i}", i + 1
            c = Cooker(id=cid, name=name, kind=kind)
            (self.root / cid).mkdir(parents=True)
            _write_whole(self.root / cid / "cooker.json", json.dumps(cooker_to_dict(c), indent=2))
            return c

    def edit(self, cooker_id: Any, raw_name: Any = None, raw_kind: Any = None) -> Cooker:
        """Change the name, the kind or both; None keeps what is saved. The id stays, so cooks still find it."""
        with self._mx:
            was = self.get(cooker_id)
            if was is None:
                raise NoCooker(cooker_id)
            c = replace(was, name=was.name if raw_name is None else _name(raw_name),
                        kind=was.kind if raw_kind is None else _kind(raw_kind))
            self._free(c.name, c.id)
            _write_whole(self.root / c.id / "cooker.json", json.dumps(cooker_to_dict(c), indent=2))
            return c

    def remove(self, cooker_id: Any) -> Cooker:
        """Delete a cooker that has no profile.json; any other file in its folder is left there. Whether a cook names it is the caller's to check."""
        with self._mx:
            c = self.get(cooker_id)
            if c is None:
                raise NoCooker(cooker_id)
            folder = self.root / c.id
            if (folder / "profile.json").exists():
                raise CookerInUse(f"{c.name} has saved runs, so it cannot be deleted")
            (folder / "cooker.json").unlink()
            try:
                folder.rmdir()
            except OSError:   # another file is in it, or on Windows something has it open: a folder with no record is not a cooker
                pass
            return c

    def for_plan(self, cookers: tuple[tuple[Phase, str], ...]) -> dict[str, dict[str, str]]:
        """Name and kind of each saved cooker a plan names, by id. One with no record here is left out."""
        found = {cid: self.get(cid) for _, cid in cookers}
        return {cid: {"name": c.name, "kind": c.kind.value} for cid, c in found.items() if c}
