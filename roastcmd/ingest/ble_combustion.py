"""The Combustion Inc. Predictive Thermometer (one probe, eight sensors, Bluetooth LE): decode what it advertises.

Out of its charger the probe advertises about four times a second, and each advertisement holds all eight temperatures.
So nothing connects to it and nothing is ever written to it, and the maker's app can stay open.

The layout is the maker's own public specification (combustion-inc/combustion-documentation,
``probe_ble_specification.rst``), checked against their MIT-licensed iOS decoder. It has not been tried on a real probe.
The manufacturer data, after the company id 0x09C7 (bleak takes that off)::

    type 1 | serial 4 | temperatures 13 | mode, color and id 1 | battery and virtual sensors 1 |
    network 1 (not used) | overheating sensors 1 | preferences 1 (not used)

Everything is little-endian. The temperatures are eight 13-bit numbers, T1 (the tip) in the lowest bits:
C = raw * 0.05 - 20. The probe also says which sensor it takes for the middle of the meat (core), its surface and the air
(ambient). It can pick another sensor in the middle of a cook.

``to_line`` writes the same kind of rtl_433-style line as ``ble_tp930``. Its two numbered temperatures are the ones a cook
maps: 1 = core, 2 = ambient. The surface is left out on purpose: as a second meat probe it would count as a second spot in the
meat ("Reached 165 F at all 2 meat probes"), and it is the same spot. All eight sensors go along in ``sensors_c`` for the raw log.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime

MODEL = "Combustion"
COMPANY_ID = 0x09C7
_TYPE_PROBE = 1          # 2 is a repeater passing on a probe's data: not read, since how old that data is is not known
_MODE_NORMAL = 0         # 1 is Instant Read: only T1 is real then
_MIN_LEN, _SENSORS, _BITS = 20, 8, 13
_SURFACE_FROM, _AMBIENT_FROM = 3, 4   # the surface is one of T4 to T7, the ambient one of T5 to T8


@dataclass(frozen=True)
class Advert:
    serial: str                            # eight hex digits
    normal: bool                           # False in Instant Read, or when the probe reports an error: no cook readings
    sensors_c: tuple[float | None, ...]    # T1 (tip) to T8 (handle); None = no reading
    core: int                              # indexes into sensors_c
    surface: int
    ambient: int
    battery_low: bool
    overheating: tuple[int, ...] = ()      # the sensors (1 to 8) the probe says are too hot for it


def decode(data: bytes) -> Advert | None:
    """One advertisement's manufacturer data (without the company id), or None if it is not from a probe."""
    b = bytes(data)
    if len(b) < _MIN_LEN or b[0] != _TYPE_PROBE:
        return None
    packed, mode, status = int.from_bytes(b[5:18], "little"), b[18], b[19]
    raw = [packed >> (_BITS * i) & 0x1FFF for i in range(_SENSORS)]
    hot = b[21] if len(b) > 21 else 0
    core = status >> 1 & 7
    if core > 5:   # only T1 to T6 are defined
        return None
    return Advert(f"{int.from_bytes(b[1:5], 'little'):08X}", mode & 3 == _MODE_NORMAL,
                  tuple(None if r in (0, 0x1FFF) else round(r * 0.05 - 20, 2) for r in raw),   # the ends of the range: taken as no reading (our choice)
                  core, _SURFACE_FROM + (status >> 4 & 3), _AMBIENT_FROM + (status >> 6 & 3), bool(status & 1),
                  tuple(i + 1 for i in range(_SENSORS) if hot >> i & 1))


def encode(a: Advert) -> bytes:
    """The advertisement for `a`, for the simulator and the tests."""
    packed = sum((0 if c is None else round((c + 20) / 0.05)) << (_BITS * i) for i, c in enumerate(a.sensors_c))
    status = a.battery_low | a.core << 1 | (a.surface - _SURFACE_FROM) << 4 | (a.ambient - _AMBIENT_FROM) << 6
    return bytes([_TYPE_PROBE]) + int(a.serial, 16).to_bytes(4, "little") + packed.to_bytes(13, "little") + bytes([not a.normal, status])


def to_line(a: Advert, t: datetime, rssi_dbm: float | None = None) -> str | None:
    """The advertisement as one rtl_433-style JSON line, or None when it holds no cook reading. A sensor without a reading is
    left out, so that probe goes quiet and shows as lost."""
    temps = {f"temperature_{n}_C": a.sensors_c[i] for n, i in ((1, a.core), (2, a.ambient)) if a.sensors_c[i] is not None}
    if not a.normal or not temps:
        return None
    obj = {"time": t.isoformat(timespec="microseconds"), "model": MODEL, "id": a.serial, **temps, "sensors_c": a.sensors_c,
           "core_sensor": a.core + 1, "surface_sensor": a.surface + 1, "ambient_sensor": a.ambient + 1, "battery_low": a.battery_low,
           "overheating": a.overheating}
    if rssi_dbm is not None:
        obj |= {"ble_rssi_dbm": rssi_dbm, "ble_rssi_age_s": 0.0}   # the strength of this very advertisement
    return json.dumps(obj)
