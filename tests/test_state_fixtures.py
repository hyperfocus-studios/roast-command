"""web/fixtures/state.json, state_safety.json and overview.json are what make_fixtures.py writes, with the fields the server sends (#483).
cook_timeline.json is only checked for its top-level and radio fields and its expected peak (#505), and profiles.json is the
server's profile list (#504)."""
import importlib.util
import json
from pathlib import Path

import pytest

from roastcmd.engine import CookEngine
from roastcmd.profiles import catalog
from roastcmd.server.app import Hub
from roastcmd.server.demo import SimRadio
from roastcmd.session import CookSession
from roastcmd.store import CookStore, signal_from_dict, signal_to_dict

FIXTURES = Path(__file__).resolve().parents[1] / "web" / "fixtures"
_spec = importlib.util.spec_from_file_location("make_fixtures", FIXTURES / "make_fixtures.py")
fx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fx)

AGAIN = "run python web/fixtures/make_fixtures.py and commit state.json, state_safety.json, overview.json, profiles.json and cook_timeline.json"
NOW = fx.at(16, 12)

# What the engine forecast, and the times worked out from it. They move with every engine change and a little between
# machines (#42), so only their fields are compared, not their values.
FORECAST = {"prediction", "prediction_history", "schedule", "status", "pull_time", "dinner_ready_time", "peak_temp_f", "ends_at", "rest_end"}


def read(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def differences(new, old, at="", values=True):
    """Where two JSON values differ. Without `values`: only fields that one side lacks, or has as null."""
    if isinstance(new, dict) and isinstance(old, dict):
        out = [f"{at}.{k}" for k in sorted(set(new) ^ set(old))]
        for k in sorted(set(new) & set(old)):
            out += differences(new[k], old[k], f"{at}.{k}", values and k not in FORECAST)
        return out
    if isinstance(new, list) and isinstance(old, list):
        same = len(new) == len(old) if values else bool(new) == bool(old)
        return ([] if same else [at]) + [d for i, (a, b) in enumerate(zip(new, old)) for d in differences(a, b, f"{at}[{i}]", values)]
    if (new is None) != (old is None):
        return [at]
    if not values:
        return []
    if type(new) in (int, float) and type(old) in (int, float):
        return [] if abs(new - old) <= 0.11 else [at]     # one step of a rounded number, for a tie in the rounding
    return [] if new == old else [at]


def other_fields(server, fixture, at=""):
    """Fields that only one of them has. Every item of a fixture's list is held against the server's first.
    A value that is null or empty on one side is skipped: there are no fields in it to compare."""
    if isinstance(server, dict) and isinstance(fixture, dict):
        return [f"{at}.{k}" for k in sorted(set(server) ^ set(fixture))] + [
            d for k in sorted(set(server) & set(fixture)) for d in other_fields(server[k], fixture[k], f"{at}.{k}")]
    if isinstance(server, list) and isinstance(fixture, list) and server:
        return [d for i, x in enumerate(fixture) for d in other_fields(server[0], x, f"{at}[{i}]")]
    return []


@pytest.fixture(scope="module")
def made():
    st = json.loads(json.dumps(fx.mid_cook()))
    return {"state.json": st, "overview.json": json.loads(json.dumps(fx.overview(st)))}


class Stopped:
    speed = 1.0

    def now(self):
        return NOW


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    """What the real server answers for the cook in state.json, with a warning raised."""
    hub = Hub(CookStore(tmp_path_factory.mktemp("fixture") / "cooks"), mode="demo", clock=Stopped())
    hub.radio = SimRadio({p["probe_id"]: p["role"] for p in fx.probes(NOW)}, fx.LABELS)
    cid = hub.store.create(fx.roast, fx.plan, fx.SETUP_T, "rib")
    s = CookSession(hub.store, cid, CookEngine(fx.roast, fx.plan), clock=hub.clock)
    hub.add_session(s)
    for e in fx.events_all:
        if e.t <= NOW:
            s.eng.add_event(e)
    for r in fx.ALL_READ:
        if r.t <= NOW:
            s.ingest_reading(r)
    s.predict(NOW)
    s.notice("a warning", "warn")
    out = {"state.json": hub.state(), "overview.json": hub.overview()}
    hub.set_session(None)
    return {**out, "no cook": hub.state()}


@pytest.mark.parametrize("name", ["state.json", "overview.json"])
def test_the_generator_still_makes_the_committed_file(made, name):
    assert differences(made[name], read(name)) == [], AGAIN


@pytest.mark.parametrize("name", ["state.json", "overview.json"])
def test_the_committed_file_has_the_fields_the_server_sends(server, name):
    assert name != "overview.json" or server[name]["cooks"][0]["attention"]     # so that its fields are compared too
    assert other_fields(server[name], read(name)) == [], f"change make_fixtures.py to match the server, then {AGAIN}"


def test_the_safety_examples_are_what_the_server_sends():
    made, saved = json.loads(json.dumps(fx.safety_states())), read("state_safety.json")
    assert differences(made, saved) == [], AGAIN
    for name, code in (("not_yet", "not-safe-yet"), ("reached", "safe-temp-reached")):   # a forecast's values are not compared above
        for st in (made[name], saved[name]):
            p = st["prediction"]
            assert st["phase"] == "rest" and st["profile"]["safe_temp_f"] == 145 and p["safety"] == name
            assert p["notes"][0]["code"] == code and [n["unsafe"] for n in p["notes"]].count(True) == (name == "not_yet")
    for st in (made["one_spot"], saved["one_spot"]):   # #647
        assert st["phase"] == "done" and st["profile"]["safe_two_spots"] and st["prediction"]["fitted_params"]["one_spot"] == "one"
    assert read("state.json")["prediction"]["safety"] is None            # beef: no safe temperature to check


def test_the_sample_signals_are_as_the_server_sends_them():
    # the simulated radio above has no signal strengths, so the server's answer has none to compare with
    for signal in fx.SIGNALS.values():
        assert signal_to_dict(signal_from_dict(signal)) == signal


def test_the_timeline_has_the_fields_the_server_sends(server):
    states = [m["msg"]["state"] for m in read("cook_timeline.json")["messages"] if "state" in m["msg"]]
    assert states
    for st in states:
        want = server["state.json"] if st["cook_id"] else server["no cook"]
        assert set(st) | {"readings"} == set(want), st["now"]      # only a snapshot has the readings
        assert set(st["radio"]) == set(want["radio"]), st["now"]


def test_the_profile_list_is_what_the_server_sends():
    assert read("profiles.json") == json.loads(json.dumps(catalog())), AGAIN


def test_the_expected_peak_is_the_engines_as_the_server_sends_it(server):
    """Compared inside each state, not with a new forecast: that differs a little between machines (#42)."""
    def engines(st):
        return st["prediction"]["fitted_params"].get("peak_temp_f") if st["prediction"] else None

    assert server["state.json"]["peak_temp_f"] == engines(server["state.json"]) is not None
    timeline = [m["msg"]["state"] for m in read("cook_timeline.json")["messages"] if "state" in m["msg"]]
    assert {st["phase"] for st in timeline if st["peak_temp_f"] is not None} == {"low_roast", "rest", "sear_preheat", "sear", "done"}
    for st in [read("state.json"), *timeline]:
        assert st["peak_temp_f"] == engines(st), f"{st['now']}: {AGAIN}"


@pytest.mark.parametrize("name,path,value", [
    ("state.json", ("radio", "relink"), "gone"), ("state.json", ("probes", 1, "signal"), None),
    ("state.json", ("prediction", "pull_time_lo"), "gone"), ("state.json", ("prediction", "core_forecast"), []),
    ("state.json", ("peak_temp_f",), None),
    ("overview.json", ("cooks", 1, "attention"), None), ("overview.json", ("cooks", 0, "attention"), "gone"),
    ("overview.json", ("cooks", 1, "profile", "safe_spot"), "gone"), ("overview.json", ("cooks", 1, "meat_f"), 90.0)])
def test_a_stale_part_of_the_file_is_noticed(made, name, path, value):
    stale = json.loads(json.dumps(made[name]))
    part = stale
    for k in path[:-1]:
        part = part[k]
    if value == "gone":
        del part[path[-1]]
    else:
        part[path[-1]] = value
    assert len(differences(made[name], stale)) == 1


def test_another_machines_forecast_is_not_a_difference(made):
    other = json.loads(json.dumps(made["state.json"]))
    other["prediction"]["pull_time"] = "2026-12-24T18:03:00-08:00"
    other["prediction"]["core_forecast"].pop()
    other["schedule"][1]["start"] = "2026-12-24T18:03:00-08:00"
    other["peak_temp_f"] += 0.4
    assert differences(made["state.json"], other) == []
    assert differences(made["overview.json"], json.loads(json.dumps(fx.overview(other)))) == []


def test_the_catalog_says_which_cuts_need_two_probe_spots():   # #577: the Cuts page reads it instead of matching the wording
    two = {p["id"]: p["safe_two_spots"] for p in catalog()["profiles"]}
    assert two["roast-chicken"] is True and two["prime-rib-medium"] is False
