import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import promote_image as pi  # noqa: E402

SHA = "a" * 40
IMG = "ghcr.io/o/r"
D = "sha256:" + "1" * 64


def config(rev):
    return {"config": {"Labels": {pi.REVISION: rev}}}


class Docker:
    """A fake `docker`: the candidate image, and what promoting does to the tags."""

    def __init__(self, rev=SHA, index=True, break_tags=False, missing=False):
        self.rev, self.index, self.break_tags, self.missing = rev, index, break_tags, missing
        self.digests = {f"{IMG}:0.3.0-rc.1": D}
        self.created = []

    def __call__(self, args):
        def ok(out=""):
            return subprocess.CompletedProcess(args, 0, out, "")
        if self.missing and "{{json .Image}}" in args:
            return subprocess.CompletedProcess(args, 1, "", "not found")
        if "{{json .Image}}" in args:
            return ok(json.dumps({"linux/amd64": config(self.rev), "linux/arm64": config(self.rev)} if self.index else config(self.rev)))
        if "{{.Manifest.Digest}}" in args:
            d = self.digests.get(args[3])
            return ok(d + "\n") if d else subprocess.CompletedProcess(args, 1, "", "no")
        if args[:3] == ["buildx", "imagetools", "create"]:
            names = [args[i + 1] for i, a in enumerate(args) if a == "-t"]
            self.created += names
            for n in names:
                self.digests[n] = "sha256:" + "9" * 64 if self.break_tags else (D if self.index else "sha256:" + "2" * 64)
            return ok()
        if "--raw" in args:
            inner = self.digests[args[3]] if self.break_tags else D       # a wrapper around the candidate's image, or something else
            return ok(json.dumps({"manifests": [{"digest": inner}]}))
        raise AssertionError(args)


def test_a_release_owns_its_version_and_minor_tags_and_latest_only_when_newest():
    assert pi.tags_for("0.3.0", True) == ["0.3.0", "0.3", "latest"]
    assert pi.tags_for("0.2.2", False) == ["0.2.2", "0.2"]


def test_the_candidate_is_promoted_when_it_was_built_from_this_commit():
    d = Docker()
    done, why = pi.promote(IMG, "v0.3.0", SHA, ["v0.3.0-rc.1", "v0.3.0"], True, run=d)
    assert done and d.created == [f"{IMG}:0.3.0", f"{IMG}:0.3", f"{IMG}:latest"]
    assert D in why


def test_the_newest_candidate_is_the_one_used():
    d = Docker()
    d.digests[f"{IMG}:0.3.0-rc.10"] = D
    done, why = pi.promote(IMG, "v0.3.0", SHA, ["v0.3.0-rc.2", "v0.3.0-rc.10", "v0.3.0-rc.1"], False, run=d)
    assert done and f"{IMG}:0.3.0-rc.10" in why and d.created == [f"{IMG}:0.3.0", f"{IMG}:0.3"]


@pytest.mark.parametrize("kwargs,tags,sha,fragment", [
    ({}, ["v0.3.0"], SHA, "no candidate"),                                  # none was tagged
    ({"rev": "b" * 40}, ["v0.3.0-rc.1"], SHA, "was built from"),            # the branch moved after the candidate
    ({"missing": True}, ["v0.3.0-rc.1"], SHA, "cannot be read"),            # no image for the tag
    ({"index": False, "rev": ""}, ["v0.3.0-rc.1"], SHA, "was built from"),  # an image with no revision label
])
def test_nothing_is_promoted_without_a_candidate_on_this_commit(kwargs, tags, sha, fragment):
    d = Docker(**kwargs)
    done, why = pi.promote(IMG, "v0.3.0", sha, tags, True, run=d)
    assert not done and fragment in why and d.created == []


def test_a_candidate_from_another_platform_image_with_one_wrong_revision_is_refused():
    class Mixed(Docker):
        def __call__(self, args):
            if "{{json .Image}}" in args:
                return subprocess.CompletedProcess(args, 0, json.dumps({"linux/amd64": config(SHA), "linux/arm64": config("c" * 40)}), "")
            return super().__call__(args)
    done, _ = pi.promote(IMG, "v0.3.0", SHA, ["v0.3.0-rc.1"], False, run=Mixed())
    assert not done


def test_a_single_image_candidate_is_accepted_when_the_wrapper_holds_exactly_that_image():
    done, _ = pi.promote(IMG, "v0.3.0", SHA, ["v0.3.0-rc.1"], False, run=Docker(index=False))
    assert done


def test_tags_that_do_not_end_up_on_the_candidate_s_digest_are_an_error():
    with pytest.raises(RuntimeError, match="do not have the digest"):
        pi.promote(IMG, "v0.3.0", SHA, ["v0.3.0-rc.1"], False, run=Docker(break_tags=True))


def test_a_dry_run_changes_nothing():
    d = Docker()
    done, why = pi.promote(IMG, "v0.3.0", SHA, ["v0.3.0-rc.1"], True, run=d, dry_run=True)
    assert done and why.startswith("would point") and d.created == []


def test_the_command_line_says_promoted_and_uses_exit_3_for_build_instead(tmp_path, capsys, monkeypatch):
    tags = tmp_path / "tags"
    tags.write_text("v0.3.0-rc.1\nv0.3.0\n")
    monkeypatch.setattr(pi, "run_docker", Docker())
    argv = ["--image", IMG, "--tag", "v0.3.0", "--sha", SHA, "--tags-file", str(tags)]
    monkeypatch.setattr(pi, "promote", lambda *a, **k: (True, "ok"))
    assert pi.main(argv) == 0 and capsys.readouterr().out.strip() == "promoted=true"
    monkeypatch.setattr(pi, "promote", lambda *a, **k: (False, "no"))
    assert pi.main(argv) == 3 and capsys.readouterr().out.strip() == "promoted=false"
    assert pi.main(["--image", IMG, "--tag", "v0.3.0-rc.1", "--sha", SHA, "--tags-file", str(tags)]) == 1
