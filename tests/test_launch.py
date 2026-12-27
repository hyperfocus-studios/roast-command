import socket
from datetime import datetime, timedelta

from roastcmd.models import Phase, PhaseEvent, Roast
from roastcmd.profiles import plan_for
from roastcmd.server.launch import base_url, port_in_use, unfinished_cook
from roastcmd.store import CookStore

NOW = datetime.now().astimezone()


def test_unfinished_cook(tmp_path):
    store = CookStore(tmp_path)
    assert unfinished_cook(store, NOW) is None
    cid = store.create(Roast(9, 8, 22), plan_for(), NOW)
    assert unfinished_cook(store, NOW) is None  # never went in the oven
    store.append_event(cid, PhaseEvent(NOW - timedelta(hours=2), Phase.LOW_ROAST, 250))
    assert unfinished_cook(store, NOW) == cid
    assert unfinished_cook(store, NOW + timedelta(days=2)) is None
    store.append_event(cid, PhaseEvent(NOW, Phase.DONE))
    assert unfinished_cook(store, NOW) is None


def test_port_in_use():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        port = s.getsockname()[1]
        assert port_in_use(port)
    assert not port_in_use(port)


def test_links_use_the_lan_address_outside_a_container():
    assert base_url("0.0.0.0", 8433, "192.168.1.23", container=False) == "http://192.168.1.23:8433/"
    assert base_url("127.0.0.1", 8433, "", container=False) == "http://127.0.0.1:8433/"


def test_links_in_a_container_do_not_print_the_container_address():
    # Docker's own network address (172.x) is not reachable from a phone, so print a placeholder instead
    url = base_url("0.0.0.0", 8433, "", container=True)
    assert "172." not in url and "<this machine's address>" in url and url.endswith(":8433/")


def test_a_public_url_wins_and_ends_with_one_slash():
    assert base_url("0.0.0.0", 8433, "", container=True, public="http://roast.home:8433") == "http://roast.home:8433/"
    assert base_url("0.0.0.0", 8433, "192.168.1.23", container=False, public=" https://r.example.com// ") == "https://r.example.com/"
