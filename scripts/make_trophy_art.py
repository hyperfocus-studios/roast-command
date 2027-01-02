"""Turn the trophy art from the roast-command-icons repo into the files the Record page uses, in web/trophies/.

    python scripts/make_trophy_art.py <roast-command-icons>/command-concepts

Coins: <id>-<metal>.webp, 288 px. Medals: <id>-<level>.webp, 640 px.
Needs Pillow (requirements-dev.txt). Run it again after the art changes, and delete the files of an award that is gone.
"""
from __future__ import annotations

import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

OUT = Path(__file__).resolve().parents[1] / "web" / "trophies"


def main(art: Path) -> None:
    coins, medals = art / "trophy-mockup" / "overlay" / "trophies", art / "trophy-medals"
    OUT.mkdir(parents=True, exist_ok=True)
    jobs = []
    hangs = {p.stem.rsplit("-", 1)[0] for p in medals.glob("*.png")}
    for p in medals.glob("*.png"):
        jobs.append(lambda p=p: Image.open(p).resize((640, 640), Image.LANCZOS).save(OUT / f"{p.stem}.webp", quality=84, method=5))
    for p in coins.glob("*.webp"):
        if not p.name.endswith(".map.webp") and p.stem.rsplit("-", 1)[0] not in hangs and p.name != "platinum-ribbon.webp":
            jobs.append(lambda p=p: shutil.copyfile(p, OUT / p.name))
    with ThreadPoolExecutor(6) as ex:
        for done in [ex.submit(j) for j in jobs]:
            done.result()
    files = list(OUT.glob("*.webp"))
    print(f"{len(files)} files, {sum(f.stat().st_size for f in files) / 1e6:.1f} MB")


if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) != 1:
        sys.exit(__doc__)
    main(Path(args[0]))
