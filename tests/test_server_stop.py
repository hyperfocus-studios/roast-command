"""Stopping the real server always runs the app's own shutdown, which ends the radio (roastcmd/server/launch.py, #620)."""
import asyncio
import json
import socket
import sys
import threading
import time
from contextlib import ExitStack
from types import SimpleNamespace

import pytest
from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect

from roastcmd.server.app import Hub, create_app
from roastcmd.server.launch import make_server
from roastcmd.store import CookStore


def _until(done, what, seconds=20.0):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, what
        time.sleep(0.02)


@pytest.fixture
def running(tmp_path, monkeypatch):
    """A real server with a stand-in radio process, and what its shutdown did, in order (`calls`)."""
    probes = tmp_path / "probes.json"
    probes.write_text(json.dumps({"probes": []}), encoding="utf-8")
    hub = Hub(CookStore(tmp_path / "cooks"), mode="live", key="k", radio={
        "exe": sys.executable, "probes": str(probes), "args": ["-c", "import time; time.sleep(120)"], "max_restarts": 0})
    app = create_app(hub)
    calls = []
    hub_shutdown, stop_simulations = hub.shutdown, app.state.simulations.stop
    monkeypatch.setattr(hub, "shutdown", lambda: (calls.append("hub"), hub_shutdown()))
    on_stop = []        # run once, when the stop has begun

    def simulations_stop():
        calls.append("simulations")
        while on_stop:
            on_stop.pop()()
        stop_simulations()
    monkeypatch.setattr(app.state.simulations, "stop", simulations_stop)

    @app.get("/slow")
    async def slow():
        calls.append("slow began")
        await asyncio.sleep(1)
        calls.append("slow ended")
        return {}
    # first, before the route that serves the pages
    app.router.routes.insert(0, app.router.routes.pop())

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = make_server(app, "127.0.0.1", port)
    ended = []

    def run():
        try:
            srv.run()
        except Exception as e:      # kept for the test, which looks at what was left running
            ended.append(e)
    th = threading.Thread(target=run, daemon=True)
    th.start()
    _until(lambda: srv.started and hub.radio.source is not None and hub.radio.source._proc is not None, "no radio started")
    proc = hub.radio.source._proc
    pages = ExitStack()

    def page():
        """(the browser's end, uvicorn's end) of a page's WebSocket."""
        before = set(srv.server_state.connections)
        ws = pages.enter_context(connect(f"ws://127.0.0.1:{port}/ws"))
        ws.recv()
        return ws, next(c for c in srv.server_state.connections - before if hasattr(c, "queue"))

    def stop(force=False):
        srv.force_exit = force
        srv.should_exit = True
        th.join(20)
        assert not th.is_alive(), "the server did not stop"
        return ended
    yield SimpleNamespace(srv=srv, port=port, calls=calls, on_stop=on_stop, app=app, proc=proc, page=page, stop=stop)
    srv.should_exit = srv.force_exit = True
    th.join(20)
    pages.close()
    hub_shutdown()      # so that a failing test leaves no process
    if proc.poll() is None:
        proc.kill()


def _closed(ws) -> bool:
    try:
        while True:
            ws.recv(timeout=5)
    except ConnectionClosed:
        return True
    except TimeoutError:
        return False


def test_a_normal_stop_closes_the_pages_and_ends_the_radio_once(running, caplog):
    ws, _ = running.page()
    assert running.stop() == []
    assert running.calls == ["simulations", "simulations", "hub"] and running.proc.poll() is not None
    assert _closed(ws) and ws.protocol.close_code == 1012
    assert not caplog.records


def test_a_connection_that_is_already_closing_does_not_keep_the_radio_running(running, caplog):
    """uvicorn's own error, as in #620: the WebSocket has begun to close, and its `shutdown` closes it again."""
    ws, conn = running.page()
    others = [running.page()[0] for _ in range(3)]
    running.on_stop.append(lambda: conn.conn.send_close(1000))     # not earlier: the hub's next message would end it
    assert running.stop() == []
    assert running.calls.count("hub") == 1 and running.proc.poll() is not None
    assert all(_closed(w) and w.protocol.close_code == 1012 for w in others) and _closed(ws)
    assert "could not be closed normally" in caplog.text and "InvalidState" in caplog.text


def test_open_responses_are_still_waited_for_when_a_connection_fails(running, caplog):
    _, conn = running.page()
    running.on_stop.append(lambda: conn.conn.send_close(1000))     # not earlier: the hub's next message would end it
    got = []

    def ask():
        with socket.create_connection(("127.0.0.1", running.port)) as s:
            s.sendall(b"GET /slow HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
            s.settimeout(20)
            while chunk := s.recv(4096):
                got.append(chunk)
    th = threading.Thread(target=ask, daemon=True)
    th.start()
    _until(lambda: running.calls, "the request did not arrive")
    assert running.stop() == []
    th.join(20)
    assert b"200 OK" in b"".join(got) and "could not be closed normally" in caplog.text
    assert running.calls == ["slow began", "simulations", "slow ended", "simulations", "hub"]


def test_a_second_ctrl_c_still_ends_the_radio(running):
    """`force_exit`: uvicorn then skips the app's shutdown."""
    running.page()
    assert running.stop(force=True) == []
    assert running.calls.count("hub") == 1 and running.proc.poll() is not None


def test_another_error_in_the_stop_is_raised_after_the_radio_ended(running, monkeypatch):
    async def broken():
        raise RuntimeError("broken wait")
    monkeypatch.setattr(running.srv, "_wait_tasks_to_complete", broken)
    assert [str(e) for e in running.stop()] == ["broken wait"]
    assert running.calls.count("hub") == 1 and running.proc.poll() is not None


def test_simulations_that_cannot_be_stopped_do_not_keep_the_radio_running(running, monkeypatch):
    def broken():
        raise RuntimeError("broken simulations")
    monkeypatch.setattr(running.app.state.simulations, "stop", broken)      # both times: before the wait and in the app's shutdown
    assert [str(e) for e in running.stop()] == ["broken simulations"]
    assert running.calls == ["hub"] and running.proc.poll() is not None
