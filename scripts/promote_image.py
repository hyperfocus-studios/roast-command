#!/usr/bin/env python3
"""Give a stable release the image of its release candidate, instead of building it again.

    python scripts/promote_image.py --image ghcr.io/hyperfocus-studios/roast-command --tag v0.3.0 --sha <commit> \\
        --tags-file tags.txt [--latest] [--dry-run]

The candidate was tested (Release verify, and by hand). A second build from the same commit can still differ from it: a
base image that moved, a package fetched again. So the release points its tags at the candidate's own image: the same
digest, for every platform. It only does that when the candidate was built from this very commit (the revision label the
build puts on every image). With no candidate on this commit it says so and the Release workflow builds the image as it
always did. But when a candidate IS on this commit and its image cannot be read, or was built from another commit, that is
an error, not a reason to build: a short registry failure must not put an untested image on `:latest`. Run the job again.

Exit code 0: the tags now name the candidate's image. 3: no candidate on this commit, build instead. 1: something is wrong.
It prints `promoted=true` or `promoted=false` (and the reason) for the workflow to read.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import release_branch as rb  # noqa: E402

REVISION = "org.opencontainers.image.revision"
Runner = Callable[[list[str]], subprocess.CompletedProcess]


def run_docker(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True, text=True, encoding="utf-8", errors="replace")


def tags_for(version: str, latest: bool) -> list[str]:
    """The image tags a stable release owns: X.Y.Z and X.Y, and latest only when it is the newest stable release."""
    major, minor, _ = rb.parse_version(version)
    return [version, f"{major}.{minor}"] + (["latest"] if latest else [])


def revisions(config_json: str) -> set[str]:
    """The revision label of every platform image in `docker buildx imagetools inspect --format '{{json .Image}}'`.
    An index gives one config per platform, a single image gives one config."""
    data = json.loads(config_json)
    configs = [data] if isinstance(data, dict) and "config" in data else [v for v in data.values() if isinstance(v, dict)]
    return {(c.get("config") or {}).get("Labels", {}).get(REVISION, "") for c in configs}


def digest(image: str, run: Runner) -> str:
    out = run(["buildx", "imagetools", "inspect", image, "--format", "{{.Manifest.Digest}}"])
    return out.stdout.strip() if out.returncode == 0 else ""


def same_image(target: str, want: str, run: Runner) -> bool:
    """The tag has the candidate's digest, or is an index whose only entry is the candidate's image. The second is what
    `imagetools create` makes when the candidate is one image, not an index. The images of a release are indexes (one
    per platform), which keep their digest."""
    if digest(target, run) == want:
        return True
    raw = run(["buildx", "imagetools", "inspect", target, "--raw"])
    try:
        return raw.returncode == 0 and [m.get("digest") for m in json.loads(raw.stdout).get("manifests", [])] == [want]
    except (ValueError, AttributeError):
        return False


def promote(image: str, tag: str, sha: str, tag_names: list[str], latest: bool, candidate_sha: str,
            run: Runner = run_docker, dry_run: bool = False) -> tuple[bool, str]:
    """(promoted, reason). (False, reason) means build the image instead: there is no candidate on this commit.
    Raises RuntimeError when there is one and something is wrong with it, or when it started and could not finish."""
    version = tag.lstrip("v")
    candidate = rb.latest_candidate(tag_names, version)
    if not candidate:
        return False, f"no candidate tag for {version}"
    if candidate_sha != sha:
        return False, f"the newest candidate {candidate} is on {candidate_sha[:7]}, not on {sha[:7]}"
    # From here a candidate is on this very commit, so its image is the one to ship: no fallback to a new build
    source = f"{image}:{candidate[1:]}"
    found = run(["buildx", "imagetools", "inspect", source, "--format", "{{json .Image}}"])
    if found.returncode:
        raise RuntimeError(f"the image {source} of the candidate on this commit cannot be read: {found.stderr.strip()[:200]}")
    have = revisions(found.stdout)
    if have != {sha}:
        raise RuntimeError(f"{source} is the candidate on this commit but was built from {sorted(have)}, not from {sha}")
    want = digest(source, run)
    if not want:
        raise RuntimeError(f"cannot read the digest of {source}")
    targets = [f"{image}:{t}" for t in tags_for(version, latest)]
    if dry_run:
        return True, f"would point {', '.join(targets)} at {source} ({want})"
    made = run(["buildx", "imagetools", "create", *[x for t in targets for x in ("-t", t)], source])
    if made.returncode:
        raise RuntimeError(f"imagetools create failed: {made.stderr.strip()[:300]}")
    wrong = [t for t in targets if not same_image(t, want, run)]
    if wrong:
        raise RuntimeError(f"after promoting, {', '.join(wrong)} do not have the digest {want}")
    return True, f"{', '.join(targets)} now name {source} ({want})"


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--image", required=True, help="registry/owner/name, lower case, no tag")
    ap.add_argument("--tag", required=True, help="the stable tag, like v0.3.0")
    ap.add_argument("--sha", required=True, help="the commit the tag is on")
    ap.add_argument("--candidate-sha", required=True, help="the commit the newest candidate tag is on (git ls-remote, peeled)")
    ap.add_argument("--tags-file", required=True, help="the git tags, one per line")
    ap.add_argument("--latest", action="store_true", help="also point :latest (only for the newest stable release)")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    if not rb.STABLE_TAG.match(a.tag):
        print(f"promote_image.py: {a.tag} is not a stable tag like v0.3.0", file=sys.stderr)
        return 1
    try:
        done, why = promote(a.image, a.tag, a.sha, Path(a.tags_file).read_text(encoding="utf-8").split(), a.latest,
                            a.candidate_sha, dry_run=a.dry_run)
    except RuntimeError as e:
        print(f"promote_image.py: {e}", file=sys.stderr)
        return 1
    print(f"promoted={'true' if done else 'false'}")
    print(why, file=sys.stderr)
    return 0 if done else 3


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
