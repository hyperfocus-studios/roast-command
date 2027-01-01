"""Who may run simulations, and that nothing is left behind (roastcmd/server/simulation_routes.py)."""
import asyncio
import gc
import json
import multiprocessing
import os
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import Future
from datetime import datetime, timedelta

import httpx
import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from roastcmd import presim, profiles
from roastcmd.server import simulation_routes
from roastcmd.server.app import Hub, create_app
from roastcmd.server.launch import make_server
from roastcmd.store import CookStore

KEY = {"X-Roast-Key": "k"}
ROAST = {"weight_lb": 9.6, "length_in": 9.5, "girth_in": 23, "ribs": 4, "start_temp_f": 38}


def _body(n=2, roast=None, **plan):
    dinner = (datetime.now().astimezone() + timedelta(hours=9)).isoformat()
    return {"roast": {**ROAST, **(roast or {})}, "plan": {"profile": "prime-rib-cold-start", "dinner_time": dinner, **plan},
            "n": n}


@pytest.fixture
def server(tmp_path):
    """(client, hub, stop): a real server, because a test client never disconnects half way."""
    hub = Hub(CookStore(tmp_path / "cooks"), key="k")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = make_server(create_app(hub), "127.0.0.1", port)
    th = threading.Thread(target=srv.run, daemon=True)
    th.start()
    _until(lambda: srv.started, "the server did not start")

    def stop():
        srv.should_exit = True
        th.join(60)
        assert not th.is_alive()
    with httpx.Client(base_url=f"http://127.0.0.1:{port}", headers=KEY, timeout=60) as c:
        yield c, hub, stop
    stop()
    _no_workers()


def _until(done, what, seconds=20.0):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, what
        time.sleep(0.05)


def _no_workers():
    _until(lambda: not multiprocessing.active_children(), "worker processes are left")


def _run(c, body):
    r = c.post("/api/simulations", json=body)
    return r.status_code, [json.loads(x) for x in r.text.splitlines()]


def test_a_run_gives_the_plan_and_every_cook_and_saves_nothing(server, tmp_path):
    c, hub, _ = server
    before = sorted(tmp_path.rglob("*"))
    code, (head, *cooks) = _run(c, _body(3))
    assert code == 200 and sorted(x["seed"] for x in cooks) == [0, 1, 2]
    assert len({x["story"] for x in cooks}) == 3 and not head["starts_now"] and head["notes"] == []
    assert sorted(tmp_path.rglob("*")) == before and not hub.sessions
    _no_workers()


def _fake(earlies):
    """A `Run` whose first cooks finish this many minutes early; put in earlier, all of them do."""
    class Fake(presim.Run):
        asked = []

        def start(self):
            self.futures = [self._done(e) for e in earlies]

        def _done(self, early):
            f = Future()
            f.set_result({"early_min": early, "finished": True})
            return f

        def again(self, earlier_min):
            self.asked.append(earlier_min)
            return [self._done(e + earlier_min) for e in earlies]
    return Fake


def test_a_plan_that_runs_late_is_cooked_again_with_an_earlier_start(server, monkeypatch):
    c, *_ = server
    fake = _fake([10, -8, -18])
    monkeypatch.setattr(presim, "Run", fake)
    _, (head, *cooks, last) = _run(c, _body(3))
    assert head["can_start_earlier_min"] > 60 and last == {"earlier_min": 20, "on_time": 3} and fake.asked == [20]
    assert sorted(x["run"] for x in cooks[:3]) == [1, 2, 3] and cooks[3:] == [{"trying": 20, "done": i} for i in (0, 1, 2, 3)]


def test_no_earlier_start_when_the_plan_is_on_time_or_has_to_start_now(server, monkeypatch):
    c, *_ = server
    monkeypatch.setattr(presim, "Run", _fake([10, 5, 1]))
    assert len(_run(c, _body(3))[1]) == 4
    monkeypatch.setattr(presim, "Run", _fake([-10, -50, -90]))
    soon = (datetime.now().astimezone() + timedelta(minutes=90)).isoformat()
    _, (head, *cooks) = _run(c, _body(3, dinner_time=soon))
    assert head["starts_now"] and head["can_start_earlier_min"] == 0 and len(cooks) == 3


def test_a_pull_that_is_too_low_keeps_its_warning(server):
    c, *_ = server
    pork = {"cut": "pork_loin", "bone_in": False, "ribs": None, "weight_lb": 4.2, "length_in": 9, "girth_in": 13}
    code, (head, *_) = _run(c, _body(1, roast=pork, profile="pork-loin", pull_temp_f=125))
    assert code == 200 and head["notes"][0]["unsafe"] and head["notes"][0]["text"].startswith("NOT SAFE")


@pytest.mark.parametrize("change,why", [
    ({"n": 0}, "n must"), ({"n": 61}, "n must"), ({"n": "9"}, "n must"), ({"n": True}, "n must"),
    ({"roast": {**ROAST, "weight_lb": 5000}}, "weight_lb"), ({"roast": {**ROAST, "girth_in": float("nan")}}, "girth_in"),
    ({"roast": {**ROAST, "cut": "whale"}}, "cut"), ({"roast": "big"}, ""), ({"plan": [1]}, ""), ({"plan": {"profile": "x"}}, ""),
    ({"plan": {"low_oven_f": 9999}}, "low_oven_f"), ({"plan": {"low_oven_f": 115}}, "16 hours"),
    ({"plan": {"serve_temp_f": 130}}, "serving temperature"), ({"plan": {}}, "dinner time"),
    ({"plan": {"dinner_time": "0001-01-01T00:00:00+00:00"}}, ""), ({"roast": {**ROAST, "weight_lb": 10**400}}, ""),
    ({"plan": {"dinner_time": "2099-01-01T18:00:00+00:00"}}, "two days")])
def test_a_bad_or_huge_plan_is_refused(server, monkeypatch, change, why):
    monkeypatch.setattr(presim.Run, "start", lambda self: pytest.fail("a run started"))
    c, *_ = server
    r = c.post("/api/simulations", content=json.dumps({**_body(), **change}))
    assert r.status_code == 400 and why in r.json()["message"], r.text


@pytest.mark.parametrize("change", [{"roast": "big"}, {"plan": [1]}, {"roast": {**ROAST, "weight_lb": 10**400}}])
def test_a_plan_that_cannot_be_read_gets_a_fixed_reply(server, change):
    r = server[0].post("/api/simulations", content=json.dumps({**_body(), **change}))
    assert r.status_code == 400 and r.json()["message"] == simulation_routes.BAD_PLAN


def test_a_failure_goes_in_the_log_and_not_on_the_page(server, monkeypatch, caplog):
    class Broken(_fake([])):
        def start(self):
            f = Future()
            f.set_exception(RuntimeError("secret C:/path"))
            self.futures = [f]
    monkeypatch.setattr(presim, "Run", Broken)
    _, lines = _run(server[0], _body(1))
    assert lines[1:] == [{"error": simulation_routes.FAILED}]
    assert "secret" not in json.dumps(lines) and "secret C:/path" in caplog.text


def test_a_view_only_screen_cannot_start_a_run(server, monkeypatch):
    monkeypatch.setattr(presim.Run, "start", lambda self: pytest.fail("a run started"))
    c, *_ = server
    for key in ("", "wrong"):
        assert c.post("/api/simulations", json=_body(), headers={"X-Roast-Key": key}).status_code == 403
    assert c.get("/api/stories", headers={"X-Roast-Key": ""}).status_code == 200


def test_no_run_while_a_cook_is_active(server):
    c, hub, _ = server
    hub.new_cook(_body())
    r = c.post("/api/simulations", json=_body())
    assert r.status_code == 409 and r.json()["message"] == simulation_routes.BUSY_COOK
    assert c.post("/api/command", json={"cmd": "done"}).json()["ok"]
    assert _run(c, _body(1))[0] == 200


def _start(c, n=60):
    """A run that is going: (the stream, its lines)."""
    s = c.stream("POST", "/api/simulations", json=_body(n))
    lines = s.__enter__().iter_lines()
    assert json.loads(next(lines))["n"] == n
    _until(multiprocessing.active_children, "no run started")
    return s, lines


def test_a_run_stops_when_a_cook_starts(server):
    c, hub, _ = server
    s, lines = _start(c)
    assert len(multiprocessing.active_children()) <= presim.MAX_WORKERS
    hub.new_cook(_body())
    t = time.monotonic()
    assert json.loads(list(lines)[-1]) == {"error": "a cook started"}
    s.__exit__(None, None, None)
    _no_workers()
    assert time.monotonic() - t < 5


def test_leaving_the_page_ends_the_run_and_frees_the_slot(server):
    c, *_ = server
    s, _ = _start(c)
    s.__exit__(None, None, None)
    code, lines = _run(c, _body(1))     # at once: it waits for the first one to end
    assert code == 200 and [x.get("seed") for x in lines] == [None, 0]
    _no_workers()


@pytest.mark.parametrize("line", [1, 2])
def test_leaving_while_a_line_is_sent_frees_the_slot_at_once(tmp_path, monkeypatch, line):
    """Not some time later, when Python collects the generator (#607). Called without a server, to stop at that moment."""
    monkeypatch.setattr(presim, "Run", _fake([10, 5, 1]))
    hub, app = Hub(CookStore(tmp_path / "cooks"), key="k"), FastAPI()
    sims = simulation_routes.add_simulation_routes(
        app, hub, lambda r: True, lambda obj, status=200: JSONResponse(obj, status),
        lambda d, now: profiles.plan_for(d["profile"], dinner_time=datetime.fromisoformat(d["dinner_time"])))
    scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"}, "http_version": "1.1", "method": "POST",
             "path": "/api/simulations", "query_string": b"", "headers": [(b"content-type", b"application/json")]}

    async def leave():
        asked, gone, sent = [], asyncio.Event(), []

        async def receive():
            if not asked:
                asked.append(1)
                return {"type": "http.request", "body": json.dumps(_body(3)).encode()}
            await gone.wait()
            return {"type": "http.disconnect"}

        async def send(m):
            if m["type"] == "http.response.body":
                sent.append(m["body"])
                if len(sent) == line:
                    gone.set()
                    await asyncio.Event().wait()    # the page does not read it: canceled here
        await asyncio.wait_for(app(scope, receive, send), 20)
        assert len(sent) == line and b"error" not in sent[0]
        for _ in range(100):        # `finish` has its own thread
            if not sims._slot.locked():
                return
            await asyncio.sleep(0.05)
        pytest.fail("the stopped run kept the slot")
    gc.disable()
    try:
        asyncio.run(leave())
    finally:
        gc.enable()


def test_one_run_at_a_time(server, monkeypatch):
    monkeypatch.setattr(simulation_routes, "WAIT_FOR_SLOT_S", 0.3)
    c, *_ = server
    s, _ = _start(c)
    assert "running on another screen" in _run(c, _body(1))[1][0]["error"]
    assert len(multiprocessing.active_children()) <= presim.MAX_WORKERS
    s.__exit__(None, None, None)


def test_stopping_the_server_ends_a_run_at_once(server):
    """As `docker stop` does: only the server is told, not its workers. uvicorn waits for open responses."""
    c, _, stop = server
    s, lines = _start(c)
    t = time.monotonic()
    stop()
    assert time.monotonic() - t < 4
    rest = [json.loads(x) for x in lines]
    assert rest[-1] == {"error": simulation_routes.STOPPING} and len(rest) < 50
    s.__exit__(None, None, None)
    _no_workers()


def test_a_cook_that_starts_while_a_run_waits_for_its_turn_stops_it(server, monkeypatch):
    c, hub, _ = server

    async def take(self):
        self._slot.acquire()
        hub.new_cook(_body())
        return True
    monkeypatch.setattr(simulation_routes.Simulations, "take", take)
    monkeypatch.setattr(presim.Run, "start", lambda self: pytest.fail("a run started"))
    assert _run(c, _body(1))[1] == [{"error": simulation_routes.BUSY_COOK}]


def test_a_run_that_is_closed_first_never_starts():
    from roastcmd import profiles
    from roastcmd.models import Roast
    run = presim.Run(Roast(9.6, 9.5, 23.0), profiles.plan_for("prime-rib-cold-start"), datetime.now().astimezone(), 4)
    run.close()
    run.start()
    assert run.futures == [] and not multiprocessing.active_children()


def _alive(pid: int) -> bool:
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
    import ctypes
    k = ctypes.windll.kernel32
    k.OpenProcess.restype, k.WaitForSingleObject.argtypes = ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_uint]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    if not (h := k.OpenProcess(0x100000, False, pid)):      # SYNCHRONIZE
        return False
    try:
        return k.WaitForSingleObject(h, 0) == 0x102         # WAIT_TIMEOUT: still running
    finally:
        k.CloseHandle(h)


KILLED = """
import sys, time
from datetime import datetime
from roastcmd import presim, profiles
from roastcmd.models import Roast
if __name__ == "__main__":
    run = presim.Run(Roast(9.6, 9.5, 23.0), profiles.plan_for("prime-rib-cold-start"), datetime.now().astimezone(), 60)
    run.start()
    run.futures[0].result()
    print(*[p.pid for p in run._processes], flush=True)
    time.sleep(60)
"""


def test_workers_end_with_a_server_that_was_killed(tmp_path):
    """Killed, so nothing of ours runs in it any more."""
    f = tmp_path / "killed.py"
    f.write_text(KILLED, encoding="utf-8")
    root = str(simulation_routes.presim_stories.STORY_DIR.parents[1])
    p = subprocess.Popen([sys.executable, str(f)], stdout=subprocess.PIPE, text=True, env={**os.environ, "PYTHONPATH": root})
    try:
        pids = [int(x) for x in p.stdout.readline().split()]
        assert pids and all(_alive(x) for x in pids)
    finally:
        p.kill()
        p.wait()
        p.stdout.close()
    _until(lambda: not any(_alive(x) for x in pids), "workers outlived the server")
