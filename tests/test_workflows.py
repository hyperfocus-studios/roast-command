"""Rules for the GitHub workflows that are easy to forget when one is added or changed."""
import re
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
USES = re.compile(r"""^[^#]*\buses["']?:\s*["']?([^\s"',}]+)""", re.M)
PINNED = re.compile(r"@[0-9a-f]{40}$")


def test_every_action_is_pinned_to_a_commit():
    """A tag like @v7 can be moved to other code later, and some of these workflows can write to the repository."""
    used = [(f.name, action) for f in sorted(WORKFLOWS.glob("*.y*ml"))
            for action in USES.findall(f.read_text(encoding="utf-8"))]
    assert used
    loose = [f"{name}: {action}" for name, action in used if not action.startswith("./") and not PINNED.search(action)]
    assert not loose, "pin these to a 40-character commit, with the version in a comment: " + ", ".join(loose)


def test_the_published_image_is_scanned_even_when_the_new_build_fails():
    text = (WORKFLOWS / "image-scan.yml").read_text(encoding="utf-8")
    step = text.split("- name: Scan the published image\n")[1]
    assert step.lstrip().startswith("if: ${{ !cancelled() && github.event_name != 'pull_request' }}\n")
