"""The Combustion thermometer: the advertisement decoder, its lines through the radio's probe map, and the listener on a fake
Bluetooth library. No real probe has been captured yet, so the bytes here are built from the maker's specification."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from types import SimpleNamespace as NS

import pytest

from roastcmd import ble_bridge as bb
from roastcmd.ingest import ble_combustion as cb
from roastcmd.ingest.rtl433 import ProbeAssignment, ProbeMap, parse_line
from roastcmd.models import ProbeRole

T = datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc)
RAW = [500, 520, 560, 640, 900, 1800, 2400, 2800]   # T1..T8: 5, 6, 8, 12, 25, 70, 100, 120 C


def packet(raw=RAW, mode=0, status=0, kind=1, serial="cdab0010") -> bytes:
    """An advertisement written out bit by bit as the specification draws it, without using the module's own encoder."""
    bits = "".join(f"{r:013b}" for r in reversed(raw))   # T8 first: the field is little-endian
    temps = bytes(int(bits[i:i + 8], 2) for i in range(0, 104, 8))[::-1]
    return bytes([kind]) + bytes.fromhex(serial) + temps + bytes([mode, status, 0, 0, 0])


def maker(b: bytes) -> list[float]:
    """The maker's own shifts (combustion-ios-ble, ProbeTemperatures.swift), T1 first."""
    b = b[::-1]
    r = [b[0] << 5 | b[1] >> 3, (b[1] & 7) << 10 | b[2] << 2 | b[3] >> 6, (b[3] & 0x3F) << 7 | b[4] >> 1,
         (b[4] & 1) << 12 | b[5] << 4 | b[6] >> 4, (b[6] & 15) << 9 | b[7] << 1 | b[8] >> 7, (b[8] & 0x7F) << 6 | b[9] >> 2,
         (b[9] & 3) << 11 | b[10] << 3 | b[11] >> 5, (b[11] & 0x1F) << 8 | b[12]]
    return [x * 0.05 - 20 for x in reversed(r)]


def test_the_serial_and_the_eight_temperatures():
    a = cb.decode(packet())
    assert a.serial == "1000ABCD" and a.normal and not a.battery_low
    assert a.sensors_c == (5, 6, 8, 12, 25, 70, 100, 120)


def test_the_temperatures_agree_with_the_makers_own_decoder():
    field = bytes(range(7, 20))   # no pattern that would hide a swapped bit
    assert cb.decode(b"\x01" + bytes(4) + field + bytes(2)).sensors_c == pytest.approx(maker(field))


def test_the_picked_sensors_and_the_battery_bit():
    a = cb.decode(packet(status=0b10_01_010_1))   # ambient T7, surface T5, core T3, battery low
    assert (a.core, a.surface, a.ambient, a.battery_low) == (2, 4, 6, True)
    obj = json.loads(cb.to_line(a, T, -60.0))
    assert (obj["temperature_1_C"], obj["temperature_2_C"]) == (8, 100)
    assert (obj["core_sensor"], obj["ambient_sensor"], obj["surface_sensor"]) == (3, 7, 5) and len(obj["sensors_c"]) == 8


def test_the_surface_is_logged_but_is_not_a_probe_that_could_count_as_a_second_spot():
    obj = json.loads(cb.to_line(cb.decode(packet()), T))
    assert [k for k in obj if k.startswith("temperature_")] == ["temperature_1_C", "temperature_2_C"] and obj["surface_sensor"] == 4


def test_when_the_core_pick_changes_the_line_follows_it_and_says_which_sensor():
    a, b = (json.loads(cb.to_line(cb.decode(packet(status=s)), T)) for s in (0b000_0, 0b011_0))
    assert (a["core_sensor"], a["temperature_1_C"]) == (1, 5) and (b["core_sensor"], b["temperature_1_C"]) == (4, 12)


def test_a_serial_with_a_leading_zero_survives_saving_the_probe_list(tmp_path):
    line = cb.to_line(cb.decode(packet(serial="10000001")), T)   # 01000010
    pm = ProbeMap([ProbeAssignment("Combustion", "01000010", 1, "c", ProbeRole.MEAT)])
    pm.save(tmp_path / "probes.json")
    assert [len(parse_line(line, m)) for m in (pm, ProbeMap.load(tmp_path / "probes.json"))] == [1, 1]


def test_too_hot_sensors_are_logged_and_said_once():
    p = bytearray(packet())
    p[21] = 0b1000_0001   # T8 is the top bit, T1 the lowest
    out, logs = listen([[bytes(p)] * 3])
    assert out[0]["overheating"] == [1, 8] and [s for s in logs if "too hot" in s] == ["Combustion probe 1000ABCD: too hot at sensor T1, T8"]


def test_a_long_silence_is_said_once():
    _, logs = listen([[], [], []])
    assert sum("Scanning again" in s for s in logs) == 1


def test_the_simulators_encoder_writes_the_same_bytes():
    b = packet(status=0b10_01_010_1)[:20]
    assert cb.encode(cb.decode(b)) == b


@pytest.mark.parametrize("data", [b"", packet()[:19], packet(kind=0), packet(kind=2), packet(kind=4), packet(status=0b1110)])
def test_what_is_not_a_probes_own_advertisement_is_ignored(data):
    assert cb.decode(data) is None


@pytest.mark.parametrize("mode", [1, 2, 3])
def test_instant_read_and_error_give_no_reading(mode):
    assert cb.to_line(cb.decode(packet([1500] + [0] * 7, mode=mode)), T) is None


def test_the_probes_color_and_number_are_not_the_mode():
    assert cb.decode(packet(mode=0b111_111_00)).normal


def test_a_sensor_without_a_reading_is_left_out_not_sent_as_a_temperature():
    obj = json.loads(cb.to_line(cb.decode(packet([0] + RAW[1:])), T))
    assert "temperature_1_C" not in obj and obj["temperature_2_C"] == 25
    assert cb.to_line(cb.decode(packet([0] * 8)), T) is None


def test_the_lines_become_readings_and_a_neighbors_probe_does_not():
    pm = ProbeMap([ProbeAssignment("Combustion", "1000ABCD", 1, "c-core", "meat"), ProbeAssignment("Combustion", "1000ABCD", 2, "c-air", "ambient")])
    got = {r.probe_id: r for r in parse_line(cb.to_line(cb.decode(packet()), T, -60.0), pm)}
    assert got["c-core"].temp_f == pytest.approx(41) and got["c-air"].temp_f == pytest.approx(77)
    assert got["c-core"].signal.scale == "dbm" and got["c-core"].signal.rssi_db == -60.0
    assert parse_line(cb.to_line(cb.decode(packet(serial="01000010")), T), pm) == []


def listen(scans, every=0.0, stale_s=0.03):
    """Runs the listener; `scans` says what each scan hears: a list of packets, or an error."""
    out, logs, stop, started = [], [], asyncio.Event(), []

    class Scanner:   # no connect and no write: using either would fail here
        def __init__(self, cb_):
            self.cb = cb_

        async def __aenter__(self):
            started.append(1)
            plan = scans.pop(0) if scans else []
            if isinstance(plan, Exception):
                raise plan
            self.cb(None, NS(manufacturer_data={0x004C: b"\x01" * 24}, rssi=-40))   # another maker's device
            for p in plan:
                self.cb(None, NS(manufacturer_data={cb.COMPANY_ID: p}, rssi=-60))

        async def __aexit__(self, *a):
            pass

    async def go():
        task = asyncio.create_task(bb.run_combustion(out.append, NS(BleakScanner=Scanner), stop, logs.append, (0.01,), every, stale_s))
        while scans or len(started) < 2:
            await asyncio.sleep(0.005)
        stop.set()
        await asyncio.wait_for(task, 5)
    asyncio.run(asyncio.wait_for(go(), 10))
    return [json.loads(x) for x in out], logs


def test_two_probes_are_spaced_apart_from_each_other():
    other = packet(serial="01000010")
    out, logs = listen([[packet(), packet(), other, other]], every=12.0)
    assert [o["id"] for o in out] == ["1000ABCD", "10000001"]
    assert sum("heard" in s and s.startswith("Combustion probe") for s in logs) == 2


def test_an_instant_read_packet_does_not_use_up_the_turn():
    out, _ = listen([[packet(mode=1), packet()]], every=12.0)
    assert len(out) == 1 and out[0]["temperature_1_C"] == 5


def test_silence_starts_the_scan_again_and_prints_nothing():
    out, logs = listen([[], [packet()]])
    assert len(out) == 1 and any("Scanning again" in s for s in logs)


def test_a_bluetooth_error_is_said_and_tried_again():
    out, logs = listen([OSError("Bluetooth is off"), [packet()]])
    assert len(out) == 1 and any("Bluetooth is off" in s for s in logs)


def test_battery_low_is_said_once():
    _, logs = listen([[packet(status=1)] * 3])
    assert sum("battery low" in s for s in logs) == 1


def test_the_serial_on_the_command_line():
    assert bb.combustion_serial("1000abcd") == "1000ABCD" and bb.combustion_serial("1") == "00000001"
    for bad in ("probe", "123456789"):
        with pytest.raises(ValueError):
            bb.combustion_serial(bad)


def test_the_simulator_prints_lines_the_radio_can_read():
    out, stop = [], asyncio.Event()

    async def go():
        task = asyncio.create_task(bb.run_sim_combustion("1000ABCD", out.append, 50, stop))
        while len(out) < 2:
            await asyncio.sleep(0.01)
        stop.set()
        await task
    asyncio.run(asyncio.wait_for(go(), 10))
    pm = ProbeMap([ProbeAssignment("Combustion", "1000ABCD", 1, "c-core", "meat")])
    assert [r.probe_id for line in out for r in parse_line(line, pm)][:1] == ["c-core"]
