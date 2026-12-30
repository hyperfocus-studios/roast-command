"""What a probe is called in the text a cook reads (#435), and on the pages, so that both say the same.

The label from the probe map, or "probe 1", "probe 2" for a meat probe without one. Ids ("tp08s-1") stay in keys, logs
and data fields, and in the question about a new transmitter (`radio.relink_question`)."""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping


def typed_name(probe_id: str) -> str:
    """The name of a typed-in reading's probe, as in the menu it was entered with ("Meat 1"). Any other probe: its id."""
    if probe_id.startswith("manual-meat-"):
        return f"Meat {probe_id.removeprefix('manual-meat-')}"
    return "oven air" if probe_id.startswith("manual-ambient") else probe_id


def name_probes(roles: Mapping[str, str], labels: Mapping[str, str], numbered: bool = True) -> dict[str, str]:
    """probe_id -> name, for the probes in `roles` (probe_id -> role), in the order the pages show them. Two probes that
    would have the same name get their ids added. `numbered` False: a radio probe without a label keeps its id, for a text
    that is not about one cook ("probe 1" is the first one of a cook)."""
    names, n_meat = {}, 0
    for pid, role in roles.items():
        n_meat += role == "meat"
        if pid.startswith("manual-"):
            names[pid] = f"{typed_name(pid)} (manual)"   # a radio probe can have the label "Meat 1" too
        else:
            names[pid] = " ".join(labels.get(pid, "").split()) or (
                pid if not numbered else f"probe {n_meat}" if role == "meat" else "oven air")
    same = Counter(n.casefold() for n in names.values())
    return {pid: f"{n} ({pid})" if same[n.casefold()] > 1 and n != pid else n for pid, n in names.items()}


def first_word(name: str, probe_id: str) -> str:
    """A name at the start of a sentence: "Probe 1 is back". An id is never changed, nor a label such as "iGrill"."""
    return name if name == probe_id or name[1:2].isupper() else name[:1].upper() + name[1:]
