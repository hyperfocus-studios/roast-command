"""The probe models the app knows (#114): how each connects, what it reports, and how well it has been tried.

One row per model. A new model is one entry here (plus its decoder), not a change to a screen. `tested` is the
honest part: it says what has actually been done with it, so the probes page can say so.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

REAL_COOKS = "real cooks"         # read in cooks by a person, readings logged
DECODER_ONLY = "decoder only"     # decodes in recordings or on the bench, not yet used in a cook
ONE_UNIT = "one thermometer, no cook yet"   # tried on one real unit (reads decoded), not yet used in a cook
UNTESTED = "untested"


@dataclass(frozen=True)
class DeviceModel:
    transport: str                # "rtl_433" (radio) or "ble" (Bluetooth)
    model: str                    # what the receiver calls it (rtl_433's `model`)
    name: str                     # what people call it
    band: str                     # "433.92 MHz", "2.4 GHz" (Bluetooth)
    probes: int
    battery_reported: bool        # does it say how full its battery is? (the ThermoPro radio probes do not)
    tested: str
    note: str = ""


MODELS: tuple[DeviceModel, ...] = (
    DeviceModel("rtl_433", "Thermopro-TP12", "ThermoPro TP-08S", "433.92 MHz", 2, False, REAL_COOKS,
                "Two meat probes. Decoded by rtl_433 as the TP12. The id changes when the battery does."),
    DeviceModel("ble", "TP930", "TempPro TP930", "2.4 GHz", 4, True, ONE_UNIT,
                "Four probes, Bluetooth. Experimental bridge: the TempPro app must be closed. Battery percent is read from the frame "
                "(matched the app once). Signal is the advertisement strength in dBm, measured just before it connects."),
    DeviceModel("ble", "Combustion", "Combustion Predictive Thermometer", "2.4 GHz", 3, False, UNTESTED,
                "One probe with eight sensors, Bluetooth. Experimental bridge: it only listens, so the maker's app can stay open. "
                "Probe 1 is the core, 2 the air next to the meat, 3 the surface."),
    DeviceModel("rtl_433", "Thermopro-TP11", "ThermoPro TP-07S", "433.92 MHz", 1, False, REAL_COOKS,
                "One probe, used for oven air. Decoded as the TP11. The id changes when the battery does."),
)


def lookup(transport: str, model: str) -> DeviceModel | None:
    return next((m for m in MODELS if m.transport == transport and m.model == model), None)


def by_model(model: str) -> DeviceModel | None:
    """The entry for a model name, whatever it connects by (names do not repeat across transports)."""
    return next((m for m in MODELS if m.model == model), None)


def catalog() -> list[dict]:
    return [asdict(m) for m in MODELS]
