"""Turn the trophy art from the roast-command-icons repo into the files the Record page uses, in web/trophies/.

    python scripts/make_trophy_art.py <roast-command-icons>/command-concepts [--spin]

Coins: <id>-<metal>.webp, 288 px. Medals: <id>-<level>.webp, 640 px. With --spin, also the surface pictures of the 3D view
(spin/<id>.webp) at half size. Each one is four gray pictures in a square: slope in x, slope in y, tarnish and height.
Needs Pillow (requirements-dev.txt). Run it again after the art changes, and delete the files of an award that is gone.
"""
from __future__ import annotations

import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

OUT = Path(__file__).resolve().parents[1] / "web" / "trophies"
SPIN_PX = 512     # one of the four pictures; the art is 1024


def half(src: Path, dst: Path) -> None:
    """Each quarter is scaled on its own, so the four pictures do not run into each other at the seams."""
    im = Image.open(src).convert("RGB")
    n = im.width // 2
    out = Image.new("RGB", (2 * SPIN_PX, 2 * SPIN_PX))
    for x in (0, 1):
        for y in (0, 1):
            part = im.crop((x * n, y * n, (x + 1) * n, (y + 1) * n)).resize((SPIN_PX, SPIN_PX), Image.LANCZOS)
            out.paste(part, (x * SPIN_PX, y * SPIN_PX))
    out.save(dst, quality=84, method=5)


def main(art: Path, spin: bool) -> None:
    coins, medals = art / "trophy-mockup" / "overlay" / "trophies", art / "trophy-medals"
    OUT.mkdir(parents=True, exist_ok=True)
    jobs = []
    hangs = {p.stem.rsplit("-", 1)[0] for p in medals.glob("*.png")}
    for p in medals.glob("*.png"):
        jobs.append(lambda p=p: Image.open(p).resize((640, 640), Image.LANCZOS).save(OUT / f"{p.stem}.webp", quality=84, method=5))
    for p in coins.glob("*.webp"):
        if not p.name.endswith(".map.webp") and p.stem.rsplit("-", 1)[0] not in hangs and p.name != "platinum-ribbon.webp":
            jobs.append(lambda p=p: shutil.copyfile(p, OUT / p.name))
    if spin:
        (OUT / "spin").mkdir(exist_ok=True)
        for p in coins.glob("*.map.webp"):
            name = p.name.removesuffix(".map.webp")
            if name not in hangs:
                jobs.append(lambda p=p, name=name: half(p, OUT / "spin" / f"{name}.webp"))
        for name in ("platinum.json", "platinum-ribbon.webp"):
            jobs.append(lambda name=name: shutil.copyfile(coins / name, OUT / "spin" / name))
    with ThreadPoolExecutor(6) as ex:
        for done in [ex.submit(j) for j in jobs]:
            done.result()
    for d in (OUT, OUT / "spin"):
        files = [f for f in d.glob("*") if f.is_file()]
        print(f"{d.relative_to(OUT.parent)}: {len(files)} files, {sum(f.stat().st_size for f in files) / 1e6:.1f} MB")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--spin"]
    if len(args) != 1:
        sys.exit(__doc__)
    main(Path(args[0]), "--spin" in sys.argv)
