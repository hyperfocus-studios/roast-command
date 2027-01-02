"""The printed welcome letter tells a guest to send a cook the way the app does (#630)."""
import argparse
import importlib.util
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _letter(**given) -> str:
    """The letter as the print script builds it, before the browser makes the PDF."""
    path = REPO / "docs" / "onboarding" / "kit" / "print" / "build.py"
    spec = importlib.util.spec_from_file_location("welcome_kit_build", path)
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    fields = dict.fromkeys(("name", "contact", "date", "report_by", "number"))
    return build.documents(argparse.Namespace(**fields | given))["letter"]


def test_the_letter_sends_a_cook_with_the_button_and_the_faqs_address():
    letter = _letter()
    button = re.search(r'id="exportBtn">([^<]+)<', (REPO / "web" / "debrief.html").read_text(encoding="utf-8"))[1]
    address = re.search(r'href="mailto:([^"]+)"', (REPO / "web" / "faq.html").read_text(encoding="utf-8"))[1]
    assert button in letter and address in letter
    assert "roastcmd.archive" not in letter


def test_every_placeholder_in_the_letter_is_filled():
    assert "Report to Sam by May 1." in _letter(contact="Sam", report_by="May 1")
    assert not re.search(r"\[[A-Z][a-z]+\]", _letter())
