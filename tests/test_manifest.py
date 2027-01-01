"""The web app manifest: linked from every page, its icons are real, it holds no key, and the server sends it as a manifest."""
import json
import mimetypes
import re
import struct
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from roastcmd.server.app import WEB_DIR, Hub, create_app
from roastcmd.store import CookStore

WEB = Path(WEB_DIR)
PAGES = sorted(WEB.glob("*.html"))
TEXT = (WEB / "manifest.webmanifest").read_text(encoding="utf-8")
MANIFEST = json.loads(TEXT)
KEY = "k3y"


@pytest.fixture
def client(tmp_path):
    before = mimetypes.guess_type("x.webmanifest")[0]
    mimetypes.add_type("text/plain", ".webmanifest")   # what a Windows registry entry can do
    with TestClient(create_app(Hub(CookStore(tmp_path), mode="live", key=KEY))) as c:
        yield c
    mimetypes.add_type(before or "application/manifest+json", ".webmanifest")


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_every_page_links_the_manifest_once(page):
    assert re.findall(r'<link rel="manifest"[^>]*>', page.read_text(encoding="utf-8")) == ['<link rel="manifest" href="manifest.webmanifest">']


def test_each_icon_exists_with_the_stated_size():
    for icon in MANIFEST["icons"]:
        head = (WEB / icon["src"]).read_bytes()[:24]
        assert head[:8] == b"\x89PNG\r\n\x1a\n" and icon["type"] == "image/png", icon["src"]
        assert "{}x{}".format(*struct.unpack(">II", head[16:24])) == icon["sizes"], icon["src"]
    # what Chrome asks for, and one icon Android may crop
    assert {(i["sizes"], i["purpose"]) for i in MANIFEST["icons"]} >= {("192x192", "any"), ("512x512", "any"), ("512x512", "maskable")}


def test_the_colors_match_the_pages():
    meta = {c for p in PAGES for c in re.findall(r'<meta name="theme-color" content="([^"]+)"', p.read_text(encoding="utf-8"))}
    assert meta == {MANIFEST["theme_color"]} == {MANIFEST["background_color"]}


def test_the_manifest_holds_no_key_and_opens_home_as_an_app():
    assert MANIFEST["start_url"] == "/cooks.html" and MANIFEST["scope"] == "/" and MANIFEST["display"] == "standalone"
    assert "key" not in TEXT.lower() and "?" not in TEXT and "#" not in MANIFEST["start_url"]


def test_the_server_sends_the_manifest_without_a_key_or_cookies(client):
    r = client.get("/manifest.webmanifest")
    assert r.status_code == 200 and r.json() == MANIFEST
    assert r.headers["content-type"].split(";")[0] == "application/manifest+json"
    assert KEY not in r.text and "set-cookie" not in r.headers


def test_the_start_page_loads_and_a_viewer_without_a_key_has_no_control(client):
    assert client.get(MANIFEST["start_url"]).status_code == 200
    assert client.get("/api/overview").json()["can_control"] is False
