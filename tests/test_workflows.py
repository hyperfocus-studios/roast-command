"""Rules for the GitHub workflows that are easy to forget when one is added or changed."""
import re
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
USES = re.compile(r"""^[^#\n]*\buses["']?:\s*["']?([^\s"',}]+)""", re.M)
PINNED = re.compile(r"@[0-9a-f]{40}$")


def loose_actions(text):
    """The actions a workflow uses that are not pinned to a commit."""
    return [a for a in USES.findall(text) if not a.startswith("./") and not PINNED.search(a)]


def test_an_unpinned_action_is_found_wherever_it_stands():
    pinned = "a/b@" + "0" * 40
    text = f"steps:\n  - uses: one/first@v7\n  - uses: {pinned} # v1\n  - name: x\n    uses: 'two/last@main'\n  # uses: a/c@v1\n"
    assert USES.findall(text) == ["one/first@v7", pinned, "two/last@main"]
    assert loose_actions(text) == ["one/first@v7", "two/last@main"]


def test_every_action_is_pinned_to_a_commit():
    """A tag like @v7 can be moved to other code later, and some of these workflows can write to the repository."""
    files = sorted(WORKFLOWS.glob("*.y*ml"))
    assert files
    loose = [f"{f.name}: {action}" for f in files for action in loose_actions(f.read_text(encoding="utf-8"))]
    assert not loose, "pin these to a 40-character commit, with the version in a comment: " + ", ".join(loose)


def test_the_published_image_is_scanned_even_when_the_new_build_fails():
    text = (WORKFLOWS / "image-scan.yml").read_text(encoding="utf-8")
    step = text.split("- name: Scan the published image\n")[1]
    assert step.lstrip().startswith("if: ${{ !cancelled() && github.event_name != 'pull_request' }}\n")
