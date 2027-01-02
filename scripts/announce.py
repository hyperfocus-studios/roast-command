"""Says in one line what a finished release or scheduled run came to (.github/workflows/announce.yml).

It runs from `workflow_run`, in the default branch's code and with the repository secrets, so it reads only the fields
GitHub gives it about the finished run, from the environment, and never runs or reads anything from that run's code.
Titles and branch names are text others choose: they are cut down to one short line and pinged names are turned off.

    python scripts/announce.py            print the line (and write `text` and `issue` to $GITHUB_OUTPUT)
    python scripts/announce.py --post     send TEXT to the Discord webhook in DISCORD_WEBHOOK_URL, if there is one

Nothing here fails the workflow over a missing or broken webhook: the announcement is a convenience, and the checklist
issue stays the record.
"""
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request

# The releases' own workflows: a failure of one says something about a release. Anything else that fails on a
# schedule (the weekly backtest, the image scan, CodeQL) is announced too, and gets an issue.
RELEASE_WORKFLOWS = ("Release start", "Release tag", "Release", "Release verify", "Release after", "Release yank", "Release hotfix start")
BAD = ("failure", "cancelled", "timed_out")
STABLE_TAG = re.compile(r"^v\d+\.\d+\.\d+$")
WEBHOOK = re.compile(r"^https://(?:discord|discordapp)\.com/api/webhooks/\d+/[\w-]+$")


def one_line(text, limit=120):
    """Something others chose, cut to a single short line with no pings."""
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    text = text.replace("@", "@\u200b")
    return text if len(text) <= limit else text[: limit - 1] + "\u2026"


def release_is_published(tag):
    """True when the release exists and is not a draft. Anything unclear counts as not published."""
    try:
        out = subprocess.run(["gh", "release", "view", tag, "--json", "isDraft"], capture_output=True, text=True, timeout=60)
        return out.returncode == 0 and json.loads(out.stdout).get("isDraft") is False
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def describe(run, published=release_is_published):
    """(text, issue): the line to announce, or None, and whether a scheduled run failed and needs an issue."""
    name, result, event = run.get("name", ""), run.get("conclusion", ""), run.get("event", "")
    branch, url = one_line(run.get("head_branch"), 60), run.get("html_url", "")
    if event == "pull_request":
        return None, False
    scheduled = event == "schedule"
    if result in BAD:
        if name in RELEASE_WORKFLOWS or scheduled:
            what = "was cancelled" if result == "cancelled" else "failed"
            where = f" on {branch}" if name in RELEASE_WORKFLOWS and branch else ""
            return f"{one_line(name, 40)} {what}{where}: {url}", scheduled and name not in RELEASE_WORKFLOWS
        return None, False
    if name == "Release verify" and result == "success" and STABLE_TAG.match(run.get("head_branch", "")):
        tag = run["head_branch"]
        if published(tag):
            return f"Roast Command {tag[1:]} is published: {os.environ.get('REPO_URL', '')}/releases/tag/{tag}", False
        return f"Roast Command {tag[1:]} passed Release verify and is a draft, waiting to be read and published: {os.environ.get('REPO_URL', '')}/releases/tag/{tag}", False
    return None, False


def post(url, text):
    """Send one message. Returns True when Discord took it."""
    if not url:
        print("No DISCORD_WEBHOOK_URL: nothing to post.")
        return False
    if not WEBHOOK.match(url):
        print("::warning::DISCORD_WEBHOOK_URL is not a Discord webhook address, so nothing was posted.")
        return False
    body = json.dumps({"content": text[:1900], "allowed_mentions": {"parse": []}}).encode()
    request = urllib.request.Request(url, body, {"Content-Type": "application/json", "User-Agent": "roast-command-announce"})
    try:
        urllib.request.urlopen(request, timeout=20).close()
    except (urllib.error.URLError, OSError) as e:
        print(f"::warning::The Discord post failed ({type(e).__name__}).")
        return False
    return True


def main(argv):
    if "--post" in argv:
        post(os.environ.get("DISCORD_WEBHOOK_URL", ""), os.environ.get("TEXT", ""))
        return 0
    run = json.loads(os.environ.get("RUN", "{}"))
    text, issue = describe(run)
    print(text or "Nothing to announce.")
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(f"text={text or ''}\nissue={'true' if issue else 'false'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
