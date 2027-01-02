# Roast Command

[![Tests](https://github.com/hyperfocus-studios/roast-command/actions/workflows/tests.yml/badge.svg)](https://github.com/hyperfocus-studios/roast-command/actions/workflows/tests.yml)
[![Lint](https://github.com/hyperfocus-studios/roast-command/actions/workflows/lint.yml/badge.svg)](https://github.com/hyperfocus-studios/roast-command/actions/workflows/lint.yml)
[![Release](https://img.shields.io/github/v/release/hyperfocus-studios/roast-command)](https://github.com/hyperfocus-studios/roast-command/releases)
[![License: AGPL-3.0](https://img.shields.io/github/license/hyperfocus-studios/roast-command)](LICENSE)
[![Python 3.14](https://img.shields.io/badge/python-3.14-blue)](https://www.python.org/)

Mission control for a reverse-seared prime rib. Roast Command predicts when the roast will hit
its pull temperature, plans back from your dinner time, and recommends oven changes when you're
running early or late. It reads wireless ThermoPro probes live, or you can type readings in.

**[Try the demo in your browser](https://hyperfocus-studios.github.io/roast-command/demo/index.html?fixture=1&play=1)**, a simulated cook where nothing is saved. More: the [website](https://hyperfocus-studios.github.io/roast-command/) and [Discussions](https://github.com/hyperfocus-studios/roast-command/discussions).

It also has experimental profiles for top loin, tri-tip, bottom round, pork rib roast, pork loin and chicken.

The demo needs only Python and a browser; live probes need an RTL-SDR USB dongle. It is developed and live-tested
on Windows 11 with Python 3.14, and CI also runs the tests on Ubuntu. See [Supported hardware and cuts](#supported-hardware-and-cuts).

![Command center during a demo cook](web/screens/index-live.png)

## Try it (no hardware needed)

**With Docker** (nothing to install but Docker):

```
docker run --rm -p 127.0.0.1:8433:8433 ghcr.io/hyperfocus-studios/roast-command:latest --demo --loop
```

Then open <http://localhost:8433/>. It plays a simulated cook on repeat and saves nothing. That address is
view only. To control the demo, open the control link the server prints, with `localhost` in place of
`<this machine's address>`. To leave it running on a home server, see [Self-host it](#self-host-it).

**With Python:** you need Python; it's developed and tested on 3.14.

```
git clone https://github.com/hyperfocus-studios/roast-command.git
cd roast-command
python -m pip install -r requirements.txt
python -m roastcmd.server --demo --open
```

That opens Home with a simulated cook running at 60x speed. Press the cook to open its dashboard. Add `--host 127.0.0.1` to keep it off
your network, and `--history` to start with a year of simulated past cooks and awards.

## Cook with it

| How | Command |
|---|---|
| In the browser, with live probes | `python -m roastcmd.server --radio --open` |
| In the browser, typing readings in | `python -m roastcmd.server --open` |
| Terminal only, typing readings in | `python -m roastcmd.cli new` |

`--open` opens Home in your browser. On Windows, double-clicking `Roast Command.cmd` does the same with
live probes, and offers to resume an unfinished cook. It expects Python 3.14.

The server prints two links: a view link for any TV, laptop or phone on your Wi-Fi, and a control
link with a key that can change the cook. It uses plain HTTP and is meant for a home network, so
don't expose it to the internet. Anyone on the network can open the view link and read the cook, so
use `--host 127.0.0.1` to keep the server on this machine. The server also refuses requests that come from
other web sites (it checks the `Host` and `Origin` headers; see
[docs/SERVER.md](docs/SERVER.md#what-the-server-refuses)).

### Self-host it

To leave it running on a home server, in an empty folder:

```
curl -LO https://github.com/hyperfocus-studios/roast-command/releases/latest/download/compose.yaml
curl -LO https://github.com/hyperfocus-studios/roast-command/releases/latest/download/example.env
cp example.env .env        # set ROAST_KEY (openssl rand -hex 16) and TZ
docker compose up -d
```

In Windows PowerShell 5.1, `curl` is another command: use `curl.exe -LO ...`, or download both files from the
[latest release](https://github.com/hyperfocus-studios/roast-command/releases/latest).

Then open <http://localhost:8433/>. That address is view only. To start a cook, open `http://localhost:8433/?key=<your ROAST_KEY>`.
If you leave `ROAST_KEY` empty, the key changes on every restart, and `docker compose logs` prints the current one.

This runs the published image (amd64 and arm64, from `ghcr.io/hyperfocus-studios/roast-command`);
it is checked on a clean machine before each release. It shows the dashboard with typed readings. Live radio probes need the
Python install instead, because the image has no `rtl_433`; that is tested on Windows 11 only. To use it from your phone, and for the control key, time zone, backups and updating, see
[docs/SELF_HOSTING.md](docs/SELF_HOSTING.md). In a checkout, `docker compose up -d --build` builds from the folder. How releases
are made: [docs/RELEASING.md](docs/RELEASING.md).

### Probe hardware

Live readings need an RTL-SDR USB dongle and [rtl_433](https://github.com/merbanan/rtl_433).
Tested by the maintainers on Windows 11 with a Nooelec NESDR Smart v5 and a ThermoPro TP-08S (two meat probes),
and a TP-07S (oven air). Both have been used in real cooks, the TP-07S has the weaker signal, and few other people have reported on these models; see the table below. Setup steps are in [docs/RADIO_SETUP.md](docs/RADIO_SETUP.md).

### Supported hardware and cuts

| Status | Hardware and software | Cuts |
|---|---|---|
| **Tested** by the maintainers | ThermoPro TP-08S, two meat probes (used in real cooks; the decoder is rated Medium in [RADIO_SETUP](docs/RADIO_SETUP.md), a rating written before the hardware arrived: the TP-08 it is based on is well reported, but few others have reported on the "S"). ThermoPro TP-07S, oven air (used in real cooks, with the weaker signal of the two; rated Medium-low there, also before the hardware arrived: it decodes as a TP11, and the one outside report covers a TP07B, not the S). Nooelec NESDR Smart v5. Windows 11 for the live radio. CI runs the tests on Windows and Ubuntu (tests only, no radio). Docker with typed readings, on macOS and on a Linux server with the published image ([experimental](docs/SELF_HOSTING.md#what-is-and-is-not-tested)). The demo, also run on macOS (without a radio). | Prime rib, low and slow (one real cook). The rare, medium-rare and medium variants are not experimental, but have not been checked against a real cook yet. |
| **Expected to work**, not tried | RTL-SDR Blog V3 and V4 dongles (the radio guide marks the V4 steps "not tried"). The server without a radio (demo, typed readings) on Linux. | |
| **Untested** (not "unsupported") | Live radio on Linux and macOS. Docker with a radio (Docker cannot pass USB through on Windows or macOS). | |
| **Experimental cuts** | | Top loin (checked against one real cook), bone-in pork rib roast (one), boneless pork loin (one), tri-tip (two), bottom round (none), roast chicken (none). Go by the probe for timing. Before serving, check with a separate thermometer that pork has reached 145 F and chicken 165 F, in more than one place. |
| **Not supported** | ThermoPro TP-829B, TP828B and any other model with no decoder in the app. Bluetooth probes, except the TempPro TP930 and the Combustion Predictive Thermometer through an [experimental bridge](docs/BLE_BRIDGE.md) (the Combustion one has not been tried on a real probe). Smokers and grills: you can save one and name it in a cook, but the forecast treats it as an oven. Any cooker other than an oven. | |

The models the app reads are also listed on the probes page (`/probes.html`).

## How it works

A radial heat-conduction model of the roast, paired with an oven air model, is refitted to your
probe readings as they arrive. Each forecast gives a pull time with an 80% window, and the planner
compares it with your dinner target, allowing for the rest and the sear.

**Most accuracy figures are from simulation.** On 40 synthetic cooks, made by a separate 2D
simulator, 87% of predictions from the halfway point on were within 10 minutes of the true pull
time. Early predictions are much looser: in the first quarter the average miss was 45 minutes.
Reproduce it with `python -m roastcmd.backtest`.

**The starting assumption follows real roasts, not the simulator.** Five roasts from three cook days
(a beef top loin, a pork rib roast, a pork loin and two tri-tips) all heated slower than the model
first assumed, so its default surface heat was lowered from 14 to 10 W/m2K in December 2026. Replayed
through the app, the average miss over the first fifth of those cooks fell from 21 minutes to 6. The
value was chosen from the same five roasts, so expect less on the next one: choosing it without the
cook day being scored gave an average miss of 9 minutes, against 20 before, given the measured oven
air. The synthetic cooks heat faster than these roasts did, and score a little worse for it.

**The first real cook, in detail, before that change.** It was a 4.8 lb boneless top loin, started in a cold
oven at 190 F and logged with radio probes. The oven dial was changed three times: to 170 F at +24
minutes, back to 190 F at +46 and to 205 F at +67. The roast was pulled at +166 minutes. The table
compares the forecasts shown on the day with a replay of the same log through the code at commit
`c28abf3`, in which each forecast sees only the readings and dial changes up to its own time:

| Part of the cook | Average miss, shown on the day | Average miss, replayed at `c28abf3` | Average miss, 40 synthetic cooks, at `c28abf3` |
|---|---|---|---|
| First quarter | 28 min, nearly always too early | 27 min, always too early | 34 min |
| Second quarter | 9 min | 3 min | 13 min |
| Third quarter | 8 min, mostly too late | 4 min | 6 min |
| Last quarter | 1 min | 2 min | 2 min |

Early in the cook the replay is no better than what was shown on the day. In the first quarter the
80% window held the true pull time in 6 of 9 replayed forecasts, and in 48 of 83 on the day.

Limits of these figures:

- The code was changed after that cook, partly because of what it showed, so the replay is not an
  independent test. The gains in the middle of the cook may not carry over to the next one.
- The cook log is private, so the real-cook figures cannot be reproduced from this repository. The
  synthetic figures can.
- They are for commit `c28abf3`, measured on Windows 11 with Python 3.14, and will drift as the
  engine changes.
- On the day a forecast was saved about every 30 seconds; the replay makes one every 5 minutes.

Score your own cook with `python -m roastcmd.backtest --cook <cook_id>`, and compare what the model
learned from several with `--fitted <cook_id> <cook_id> ...`.

## Safety: roast at your own risk

Roast Command is a planning aid, not a food-safety device.

- **Times are estimates.** They come from a heat model and your probe readings, and they can be
  wrong, most of all early in a cook.
- **It never decides that food is safe to eat.** A note that a probe reached a temperature reports
  that one reading. A probe can sit in the wrong spot, touch bone, or read off.
- **Check the final temperature yourself** with a thermometer you trust, in the thickest part and
  in more than one place, before carving or serving.
- **Follow official guidance** for safe minimum temperatures and holding times, such as the USDA's
  in the United States or your local food-safety authority's.

The software comes with no warranty; see the [license](LICENSE).

It runs on your own computer and saves cook data there, in the `data/` folder by default. It doesn't
send cook data to any online service. While the server is running, any device on your network that
opens the view link can see the cook; start it with `--host 127.0.0.1` to prevent that.

## Find your way around

| Path | What |
|---|---|
| `roastcmd/` | Heat model, fitter, planner, simulator, CLI |
| `roastcmd/ingest/` | rtl_433 probe reader |
| `roastcmd/server/` | Local web server, demo and replay modes ([docs](docs/SERVER.md)) |
| `web/` | The pages (home, dashboard, phone, setup, past cooks and more, listed in [docs/NAVIGATION.md](docs/NAVIGATION.md)) and the three.js roast |
| `assets/` | 3D roast models and the Blender scripts that build them |
| `mockups/` | Early design directions |
| `site/` | The public landing page ([how to build it](site/README.md)) |
| `scenarios/` | Cooking stories and simulated cooks for testing the app ([docs](scenarios/README.md)) |
| `scripts/` | `check.py` (lint, tests and repo rules, as CI runs them), `rules_comment.py` (the repo rules comment on a pull request), `post_roast.py` (the post-roast report), `real_cooks.py` (the local list of real cooks it uses) and `build_tokens.py` (the design token build) |
| `scripts/hooks/` | Git hooks that `python scripts/check.py --install-hooks` installs: checks before a push, and a limit on commit subject length |
| `tests/` | The unit tests (`python -m pytest`) and `tests/browser/`, the browser tests |
| `Dockerfile`, `compose.yaml` | Run it in a container ([docs/SELF_HOSTING.md](docs/SELF_HOSTING.md)) |
| `docs/COPY_STYLE.md` | How to write the text on pages, alerts and charts |
| `docs/VIEW_STATE.md` | Server-to-browser data format |
| `docs/SELF_HOSTING.md` | Docker or plain Python on a home server: key, backups, updating |
| `docs/MCP.md` | Ask your own AI agent about a cook (read-only tools) |
| `docs/RADIO_SETUP.md` | Setting up the RTL-SDR dongle and rtl_433 |
| `docs/NEW_PROFILE.md` | How to add a cook profile and its 3D model |
| `docs/POST_ROAST.md` | What to do after a roast: report, questions, write-up |
| `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md` | How to help, how to report a vulnerability, and how we behave |

Run the tests with `python -m pytest`. Cook logs and your probe map stay in `data/`, which git
ignores.

## Contributing

Most of the code can be worked on without any hardware. Read [CONTRIBUTING.md](CONTRIBUTING.md) first, then open an
issue or a pull request. Questions and ideas go in [Discussions](https://github.com/hyperfocus-studios/roast-command/discussions); bugs go in issues. Everyone taking part is asked to follow the [code of conduct](CODE_OF_CONDUCT.md).

## Security

Please do not report a vulnerability in a public issue. Use GitHub's private report, as [SECURITY.md](SECURITY.md)
describes. It also says what is and is not in scope for a server that is plain HTTP and meant for a home network.

## License

Copyright (c) 2026 Roast Command contributors. Roast Command is free software under the
[GNU Affero General Public License, version 3 only](LICENSE) (AGPL-3.0-only). Run it, change it and share it. If you run a
changed version for other people over a network, you must offer them its source code: change `SOURCE_URL` in
`roastcmd/__init__.py` to point at your copy, and the "Source and license" link in Settings follows it. The FAQ
links to our repository too (`web/faq.html`); point that at your copy as well. If `/api/about` fails, the Settings
link falls back to our repository (`web/js/settings.js`), so change it there too. v0.3.0 is the first
release under the AGPL-3.0. Releases before v0.3.0 were published under the MIT license and stay available under it. The bundled third-party parts and their licenses
are listed in [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md). The name and logo are covered by
[TRADEMARK.md](TRADEMARK.md). This project isn't affiliated with ThermoPro.
