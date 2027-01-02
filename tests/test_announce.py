"""The line .github/workflows/announce.yml says about a finished run (scripts/announce.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import announce  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
URL = "https://github.com/o/r/actions/runs/1"


def run(name, conclusion, event="workflow_dispatch", branch="master"):
    return {"name": name, "conclusion": conclusion, "event": event, "head_branch": branch, "html_url": URL}


def test_a_failed_release_workflow_is_announced_with_its_tag_and_no_issue():
    text, issue, channel = announce.describe(run("Release", "failure", branch="v0.4.0"))
    assert text == f"Release failed on v0.4.0: {URL}"
    assert issue is False and channel == "alerts"


def test_a_cancelled_run_says_cancelled():
    assert "was cancelled" in announce.describe(run("Release verify", "cancelled", branch="v0.4.0"))[0]


def test_a_failed_scheduled_run_is_announced_and_gets_an_issue():
    text, issue, channel = announce.describe(run("Weekly backtest", "failure", event="schedule"))
    assert text == f"Weekly backtest failed: {URL}"
    assert issue is True and channel == "alerts"


def test_a_failed_manual_run_of_another_workflow_is_not_announced():
    assert announce.describe(run("Image scan", "failure")) == (None, False, "alerts")


def test_pull_request_runs_and_successes_are_quiet():
    assert announce.describe(run("Release", "failure", event="pull_request")) == (None, False, "alerts")
    assert announce.describe(run("Weekly backtest", "success", event="schedule")) == (None, False, "alerts")


def test_a_passed_verify_says_published_or_draft():
    done = run("Release verify", "success", branch="v0.4.0")
    text, _, channel = announce.describe(done, published=lambda tag: True)
    assert "is published" in text and channel == "announcements"
    text, _, channel = announce.describe(done, published=lambda tag: False)
    assert "is a draft" in text and channel == "alerts"   # a draft waiting to be read is for the maintainers only
    assert announce.describe(run("Release verify", "success", branch="v0.4.0-rc.1"), published=lambda t: True) == (None, False, "alerts")


def test_a_title_cannot_ping_or_run_long():
    line = announce.one_line("@everyone " + "x" * 300 + "\nsecond line")
    assert "@everyone" not in line and "\n" not in line and len(line) <= 120


def test_a_published_release_goes_public_only_when_that_webhook_exists():
    both = {"DISCORD_WEBHOOK_ALERTS": "a", "DISCORD_WEBHOOK_ANNOUNCEMENTS": "b"}
    assert announce.webhook_for("announcements", both) == "b"
    assert announce.webhook_for("alerts", both) == "a"
    assert announce.webhook_for("announcements", {"DISCORD_WEBHOOK_ALERTS": "a"}) == "a"   # no public channel yet
    assert announce.webhook_for("alerts", {"DISCORD_WEBHOOK_ANNOUNCEMENTS": "b"}) == ""    # a failure never goes public
    assert announce.webhook_for("alerts", {}) == ""


def test_only_a_discord_webhook_address_is_posted_to():
    assert announce.post("", "x") is False
    assert announce.post("https://example.com/api/webhooks/1/a", "x") is False


def test_the_workflow_skips_pull_requests_and_never_checks_out_the_run():
    text = (ROOT / ".github/workflows/announce.yml").read_text(encoding="utf-8")
    assert "workflow_run.event != 'pull_request'" in text
    assert "head_sha" not in text and "head_branch" not in text.replace("toJSON(github.event.workflow_run)", "")
