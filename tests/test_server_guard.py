"""Host and Origin checks, response headers, body size cap, and the control key from the environment."""
import json
import logging

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from roastcmd.server import __main__ as server_main
from roastcmd.server.app import Hub, create_app
from roastcmd.server.guard import REFUSED_MAX, host_allowed, origin_ok, parse_allowed
from roastcmd.server.launch import bind_names
from roastcmd.store import CookStore

KEY = "k3y"
H = {"X-Roast-Key": KEY}


def make(tmp_path, **kw):
    (tmp_path / "web").mkdir(exist_ok=True)
    return TestClient(create_app(Hub(CookStore(tmp_path), mode="live", key=KEY), web_dir=tmp_path / "web", **kw))


@pytest.fixture
def c(tmp_path):
    with make(tmp_path) as client:
        yield client


@pytest.mark.parametrize("host", [
    "192.168.1.23:8433", "127.0.0.1", "[::1]:8433", "[fe80::1]", "localhost:8433", "brianserver", "roast:8433",
    "testserver", "pi.local", "pi.lan:8433", "nas.home", "x.home.arpa", "x.internal", "LOCALHOST", "pi.local."])
def test_hosts_that_are_allowed(host):
    assert host_allowed(host)


@pytest.mark.parametrize("host", [
    "evil.example.com", "roast.example.com:8433", "a.b.ts.net", "x.localhost.evil.com", "", None])
def test_hosts_that_are_not(host):
    assert not host_allowed(host)


def test_listed_hosts_and_wildcards():
    extra = parse_allowed("roast.example.com, *.ts.net", None, "Other.Example.org:443")
    assert extra == ["roast.example.com", "*.ts.net", "other.example.org"]
    assert host_allowed("roast.example.com:8433", extra) and host_allowed("box.tail1.ts.net", extra)
    assert host_allowed("other.example.org", extra)
    assert not host_allowed("ts.net", extra) and not host_allowed("evilts.net", extra)
    assert not host_allowed("roast.example.com.evil.io", extra)


def test_origin_must_be_this_server():
    assert origin_ok(None, "h:1") and origin_ok("http://h:1", "h:1") and origin_ok("HTTP://H:1", "h:1")
    assert not origin_ok("http://evil.com", "h:1") and not origin_ok("http://h:2", "h:1")
    assert not origin_ok("null", "h:1") and not origin_ok("", "h:1")


def test_foreign_host_is_refused_with_the_fix(c):
    r = c.get("/api/state", headers={"Host": "evil.example.com"})
    assert r.status_code == 421 and r.headers["content-type"].startswith("text/plain")
    assert "--allow-host evil.example.com" in r.text and "ROAST_ALLOWED_HOSTS" in r.text
    assert c.get("/api/state").status_code == 200  # TestClient's own host: testserver


def test_listed_host_is_served(tmp_path):
    with make(tmp_path, allow_hosts=["roast.example.com"]) as client:
        assert client.get("/api/state", headers={"Host": "roast.example.com"}).status_code == 200
        assert client.get("/api/state", headers={"Host": "evil.example.com"}).status_code == 421


def test_foreign_origin_cannot_post(c):
    body = {"cmd": "door", "args": {}}
    for origin in ("http://evil.example.com", "null", "http://testserver:9"):
        r = c.post("/api/command", json=body, headers={**H, "Origin": origin})
        assert r.status_code == 403, origin
        assert r.headers["content-type"] == "application/json"
        assert r.json() == {"ok": False, "message": "Roast Command: this request came from another site, so it was refused."}
        assert c.post("/api/cook", json={}, headers={**H, "Origin": origin}).status_code == 403
    assert c.delete("/api/state", headers={"Origin": "http://evil.example.com"}).status_code == 403
    # same origin, no Origin, and a GET with a foreign Origin all pass the check (the key still decides)
    assert c.post("/api/command", json=body, headers={**H, "Origin": "http://testserver"}).status_code != 403
    assert c.post("/api/command", json=body, headers=H).status_code != 403
    assert c.get("/api/state", headers={"Origin": "http://evil.example.com"}).status_code == 200


def warnings(caplog):
    return [r.getMessage() for r in caplog.records if r.name == "roastcmd.server.guard" and r.levelno == logging.WARNING]


def test_a_refusal_is_logged_once_per_name_and_origin(c, caplog):
    for host in ("evil.example.com", "EVIL.example.com:8433", "other.example.com"):
        for _ in range(2):
            c.get(f"/api/state?key={KEY}", headers={"Host": host})
    for origin in ("http://evil.example.com", "http://evil.example.com", "null"):
        c.post(f"/api/command?key={KEY}", json={}, headers={**H, "Origin": origin})
    with pytest.raises(WebSocketDisconnect):   # already logged, by the POST
        with c.websocket_connect("/ws", headers={"Origin": "http://evil.example.com"}):
            pass
    with pytest.raises(WebSocketDisconnect):
        with c.websocket_connect("/ws", headers={"Origin": "http://ws.example.com"}):
            pass
    c.get("/api/state")
    got = warnings(caplog)
    assert len(got) == 5
    for text, said in zip(got, ("name 'evil.example.com': ", "name 'other.example.com': ", "origin 'http://evil.example.com': ",
                                "origin 'null': ", "origin 'http://ws.example.com': "), strict=True):
        assert said in text and KEY not in text
    assert "--allow-host" in got[0]


def test_refusals_cannot_flood_or_forge_the_log(c, caplog):
    c.post("/api/command", json={}, headers={"Origin": "http://x\x1b31m" + "y" * 5000})
    assert len(warnings(caplog)[0]) < 600 and "\x1b" not in warnings(caplog)[0]
    for i in range(REFUSED_MAX + 20):
        assert c.get("/api/state", headers={"Host": f"h{i}.example.com"}).status_code == 421
    got = warnings(caplog)
    assert len(got) == REFUSED_MAX + 1 and "not logged" in got[-1]


def test_foreign_origin_cannot_open_the_websocket(c):
    with pytest.raises(WebSocketDisconnect):
        with c.websocket_connect("/ws", headers={"Origin": "http://evil.example.com"}):
            pass
    with pytest.raises(WebSocketDisconnect):
        with c.websocket_connect("/ws", headers={"Host": "evil.example.com"}):
            pass
    with c.websocket_connect("/ws", headers={"Origin": "http://testserver"}) as ws:
        assert ws.receive_json()["type"] == "snapshot"
    with c.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "snapshot"


def test_security_headers_on_every_kind_of_response(c):
    for r in (c.get("/api/state"), c.get("/nope"), c.post("/api/command", json={}),
              c.get("/api/state", headers={"Host": "evil.example.com"})):
        assert r.headers["referrer-policy"] == "same-origin" and r.headers["x-content-type-options"] == "nosniff"


def test_body_over_the_limit_is_413(c):
    big = json.dumps({"cmd": "door", "pad": "x" * 300_000})
    for url in ("/api/command", "/api/cook", "/api/probes/assign", "/api/radio/relink", "/api/cook/resume"):
        r = c.post(url, content=big, headers={**H, "Content-Type": "application/json"})
        assert r.status_code == 413 and r.json()["ok"] is False, url
    chunks = (b"x" * 100_000 for _ in range(4))  # no Content-Length: the bytes read are counted
    assert c.post("/api/command", content=chunks, headers=H).status_code == 413
    small = c.post("/api/command", json={"cmd": "door", "args": {}}, headers=H)
    assert small.status_code != 413


def test_debrief_error_does_not_leak_details(c, monkeypatch):
    from roastcmd import debrief
    monkeypatch.setattr(c.app.state.hub.store, "list_cooks", lambda: ["x"])

    def boom(*a):
        raise KeyError("/home/secret/path/plan.json")
    monkeypatch.setattr(debrief, "debrief", boom)
    r = c.get("/api/cooks/x/debrief")
    assert r.status_code == 400
    assert "KeyError" not in r.text and "secret" not in r.text and r.json()["message"]


@pytest.mark.parametrize("env, args, want", [("fromenv", [], "fromenv"), ("fromenv", ["--key", "flag"], "flag"),
                                             ("", [], None), (None, [], None),
                                             (" fromenv\t\r\n", [], "fromenv"), ("fromenv", ["--key", " two words "], "two words"),
                                             (" \t ", [], None), (None, ["--key", "  "], None), ("fromenv", ["--key", " "], None)])
def test_key_comes_from_the_environment(monkeypatch, tmp_path, env, args, want):
    seen = {}
    monkeypatch.setattr("roastcmd.server.__main__.serve", lambda app, *a: seen.update(app=app))
    monkeypatch.setattr(server_main, "port_in_use", lambda port: False)
    monkeypatch.delenv("ROAST_ALLOWED_HOSTS", raising=False)
    if env is None:
        monkeypatch.delenv("ROAST_KEY", raising=False)
    else:
        monkeypatch.setenv("ROAST_KEY", env)
    server_main.main(["--demo", "--data", str(tmp_path), *args])
    key = seen["app"].state.hub.key
    assert key == want if want else len(key) >= 8 and key != "fromenv"
    with TestClient(seen["app"]) as client:   # whatever the setting, only the key itself gives control
        for given in ("", " ", env or ""):
            can = client.get("/api/state", params={"key": given}).json()["can_control"]
            assert can is (given == key), repr(given)
        assert client.get("/api/state").json()["can_control"] is False
        assert client.get("/api/state", params={"key": key}).json()["can_control"] is True


def test_allowed_hosts_from_flag_and_environment(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setattr("roastcmd.server.__main__.serve", lambda app, *a: seen.update(app=app))
    monkeypatch.setattr(server_main, "port_in_use", lambda port: False)
    monkeypatch.setenv("ROAST_ALLOWED_HOSTS", "env.example.com,*.ts.net")
    server_main.main(["--demo", "--data", str(tmp_path), "--allow-host", "flag.example.com", "--allow-host", "b.example.com"])
    with TestClient(seen["app"]) as client:
        for h in ("flag.example.com", "b.example.com", "env.example.com", "x.ts.net"):
            assert client.get("/api/state", headers={"Host": h}).status_code == 200, h
        assert client.get("/api/state", headers={"Host": "evil.example.com"}).status_code == 421


@pytest.mark.parametrize("host, want", [
    ("roast.example.com", ["roast.example.com"]), ("Roast.Example.com.", ["roast.example.com"]), ("0.0.0.0", []), ("::", []), ("", []),
    ("192.168.1.23", []), ("::1", []), ("fe80::1%eth0", []), ("*", []), ("*.example.com", []), ("a.example.com,b.example.com", [])])
def test_only_a_plain_name_is_taken_from_the_host_option(host, want):
    assert bind_names(host) == want


@pytest.mark.parametrize("host, status", [("roast.example.com", 200), ("0.0.0.0", 421), ("::", 421), ("192.168.1.23", 421)])
def test_the_host_option_name_is_answered_and_no_other(monkeypatch, tmp_path, capsys, host, status):
    seen = {}
    monkeypatch.setattr("roastcmd.server.__main__.serve", lambda app, *a: seen.update(app=app))
    monkeypatch.setattr(server_main, "port_in_use", lambda port: False)
    monkeypatch.delenv("ROAST_ALLOWED_HOSTS", raising=False)
    monkeypatch.delenv("ROAST_PUBLIC_URL", raising=False)
    server_main.main(["--demo", "--data", str(tmp_path), "--host", host])
    if status == 200:
        assert "view:    http://roast.example.com:8433/" in capsys.readouterr().out
    with TestClient(seen["app"]) as client:
        assert client.get("/api/state", headers={"Host": "roast.example.com:8433"}).status_code == status
        for h in ("evil.example.com", "x.roast.example.com", "example.com", "roast.example.com.evil.io"):
            assert client.get("/api/state", headers={"Host": h}).status_code == 421, h
        assert client.get("/api/state", headers={"Host": "192.168.1.23:8433"}).status_code == 200
        r = client.post("/api/command", json={}, headers={"Host": "roast.example.com", "Origin": "http://evil.example.com"})
        assert r.status_code == (403 if status == 200 else 421)
