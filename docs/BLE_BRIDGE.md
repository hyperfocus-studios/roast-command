# Bluetooth bridge for the TempPro TP930 (experimental)

**Experimental.** It was checked on one real TP930 on macOS and has not been run with a real TP930 on Windows. On Windows the job object and `--sim` have been tested (see below). Use RF probes
for a cook you depend on until it has been. It is not a food-safety check. See #266 for the background.

The bridge (`python -m roastcmd.ble_bridge`) connects to a TP930 over Bluetooth, sends the thermometer's one handshake,
and prints each frame as an rtl_433-style JSON line. Roast Command reads it the way it reads the radio, so the server,
the probe map, the "heard devices" list and the spike filter need no change.

## One connection only

A Bluetooth thermometer serves one connection at a time. **Close the TempPro app (and switch off Bluetooth on the phone)
before you start the bridge**, or the bridge cannot connect. While the bridge holds the thermometer, the app cannot.

## Set up

```
python -m pip install -r requirements-ble.txt
```

`bleak` is optional: CI and cooks without Bluetooth do not need it. Allow Bluetooth for the terminal on macOS the first
time. See `docs/BLE_SURVEY.md` for scanning and for what the thermometer advertises.

## Run it

Without hardware, a simulated thermometer (`--sim ID`):

```
python -m roastcmd.server --radio --exe python --radio-args "-m roastcmd.ble_bridge --sim 1" --probes probes.json
```

`--exe` is the program the server runs and `--radio-args` is everything after it, so the bridge takes the place of
`rtl_433`. Use the Python from the virtual environment that has `bleak`.

With a real thermometer, `--ble NAME[=ID]` (repeat for more thermometers):

```
python -m roastcmd.server --radio --exe python --radio-args "-m roastcmd.ble_bridge --ble TP930=1" --probes probes.json
```

Together with an RF receiver, the bridge runs `rtl_433` next to the Bluetooth reader and passes its lines through:

```
python -m roastcmd.server --radio --exe python --probes probes.json \
  --radio-args "-m roastcmd.ble_bridge --ble TP930=1 --rtl433 rtl_433 -- -f 433.92M -R 84 -R 97"
```

Bluetooth only is the safe choice until the combined run has been tried on real hardware. In `probes.json` a Bluetooth
probe is an ordinary entry in the `probes` list, as for the radio (the file is a JSON object, not a bare list):

```
{"probes": [{"model": "TP930", "id": "1", "probe": 1, "probe_id": "tp930-1", "role": "meat"}]}
```

There is no `transport` field. `probe` is the socket number, 1 to 4.

If the link drops, or no frame arrives for 10 s, the bridge reconnects with a growing wait and prints nothing meanwhile,
so a lost probe shows as lost, never as a stale number. An empty socket reads as unplugged.

The thermometer sends a frame about every 1.5 s. The bridge prints at most one line per thermometer about every 12 s
(`READING_EVERY_S`, the spacing the app expects; `--sim` does the same), but every frame counts for the 10 s link check.
If the server goes away (a print to stdout fails) the bridge ends, so the thermometer is released and, on Windows, the
job object ends `rtl_433`.

## Safe-write rule

The bridge writes only the handshake, once per connection, and only to `fff1`. It never writes to the `fe59` service,
which looks like the maker's firmware update service: writing there puts the thermometer into update mode.

## Known limits

- Readings still carry `source="rtl_433"` (a `"ble"` source comes with the later refactor). The heard list does label the
  TP930 as Bluetooth, by its model.
- Battery and signal (#447): the line has three extra keys that an older rtl_433 reader ignores. `battery_pct` is the first
  payload byte of the frame: it read 93 and the TempPro app showed 93 % at the same time. That is one reading from one
  thermometer, not certified; it needs another after the battery has dropped a point or two. The next two header bytes are
  unexplained and unused. The thermometer has no standard Battery or Device Information service. `ble_rssi_dbm` is the
  advertisement strength in dBm, taken by the scan just before connecting, and `ble_rssi_age_s` is how old that value is.
  The thermometer stops advertising while connected and bleak on macOS has no live strength for a connected device, so the
  Probes page shows one value and its age, on its own dBm scale (never the dBFS bar). If the scan gives no strength, or the
  frame's byte is above 100, the page says "no signal reading" or "not known".
- The bridge restarts its own `rtl_433` after 120 s with no line from it (counted from its first line). On Windows the
  child is tied to the bridge by a job object; on macOS and Linux a normal stop ends it, but a `kill -9` of the bridge
  can leave `rtl_433` running and holding the USB receiver.

## Tested on Windows

- The job object: a stand-in for `rtl_433` was gone within half a second after `terminate()`, after `taskkill /F`, and
  after `terminate()` from a venv; with the job object off the child stayed.
- `--sim` through the server: it shows on the Probes page and in a cook, and a normal stop leaves nothing running.

## Not tested yet

- A real TP930 from CI: it needs a Mac (or PC) with the thermometer.
- A real TP930 on Windows, and the real `rtl_433` there.
- Linux.
- Two thermometers at once.
- Range and dropouts at distance.
- RF and Bluetooth in one cook (`--rtl433`).
- The TempPro app and the bridge competing for the thermometer.
