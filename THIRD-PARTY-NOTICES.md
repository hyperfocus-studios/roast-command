# Third-party notices

Copyright (c) 2026 Roast Command contributors. Roast Command is under the [GNU Affero General Public License, version 3
only](LICENSE) (AGPL-3.0-only), from v0.3.0 on; releases before it are under the MIT license. It includes or uses the following. Each is open source, and none is
closed-source or proprietary. Versions are the ones pinned in the `requirements*.txt` files and `web/vendor/`.

## Bundled in the repository and the image

| Part | License | Where |
|---|---|---|
| three.js r187 (the 3D oven and roast view) | MIT | `web/vendor/three/`, license text in `web/vendor/three/LICENSE` |
| qrcode-generator 2.0.4 (the "Open on phone" QR code) | MIT | `web/vendor/qrcode-generator/`, license text in `web/vendor/qrcode-generator/LICENSE` |
| B612 Mono (Airbus, ENAC) | SIL Open Font License 1.1 | `web/fonts/`, text in `web/fonts/B612-OFL.txt` |
| Share Tech Mono (Carrois Apps) | SIL Open Font License 1.1 | `web/fonts/`, text in `web/fonts/ShareTechMono-OFL.txt` |

## Python packages (installed from PyPI, not copied into the repository)

In the container image, from `requirements.txt`:

| Package | License |
|---|---|
| numpy | BSD-3-Clause (its wheels also carry 0BSD, MIT, Zlib and CC0 parts, and libgfortran code, below) |
| scipy | BSD-3-Clause (its wheels also carry OpenBLAS, LAPACK, libgfortran and libquadmath, below) |
| fastapi, starlette | MIT, BSD-3-Clause |
| uvicorn | BSD-3-Clause |
| pydantic, pydantic-core, annotated-types, annotated-doc, typing-inspection | MIT |
| anyio, h11, httptools, idna, click, python-dotenv, PyYAML, watchfiles, websockets | MIT or BSD-3-Clause |
| uvloop | MIT or Apache-2.0 |
| opentelemetry-api | Apache-2.0 |
| typing-extensions | PSF-2.0 |

Optional or for development. None of these is in the container image:

| Package | License | Used for |
|---|---|---|
| pytest, pytest-xdist | MIT | tests (`requirements.txt`) |
| httpx | BSD-3-Clause | tests (`requirements.txt`). It installs certifi, which is MPL-2.0 |
| bleak | MIT | Bluetooth thermometers and the Bluetooth survey (`requirements-ble.txt`) |
| mcp | MIT | the tools for AI agents (`requirements-mcp.txt`) |
| playwright | Apache-2.0 | browser tests and drawing the icon files (`requirements-browser.txt`) |
| coverage | Apache-2.0 | test coverage (`requirements-dev.txt`) |
| pillow | MIT-CMU | marking changes in screenshots, making the trophy pictures (`requirements-dev.txt`) |

bleak uses the Bluetooth of the operating system through the winrt packages on Windows, pyobjc on macOS and dbus-fast on Linux, all
MIT. mcp also installs mcp-types, jsonschema and PyJWT (MIT); cffi (MIT-0); httpx2 (BSD-3-Clause and MIT); sse-starlette (BSD-3-Clause);
cryptography (Apache-2.0 or BSD-3-Clause); python-multipart (Apache-2.0); on Windows, pywin32 (PSF);
and others under MIT or BSD-3-Clause.

The full list for the image is the output of `pip list` inside it, and the license of each package is in its
`*.dist-info` folder under `site-packages`.

The scipy wheel bundles runtime libraries from GCC: **libgfortran** (GPL-3.0-or-later with the GCC Runtime Library
Exception) and **libquadmath** (LGPL-2.1-or-later). The numpy and scipy wheels both bundle **OpenBLAS** (BSD-3-Clause)
and **LAPACK** (BSD), and libgfortran code is built into the OpenBLAS library rather than shipped as a separate file. All are shipped
unchanged. The exception allows this use, and we know of no conflict with the AGPL-3.0.

## Bluetooth protocol of the TP930

What `roastcmd/ingest/ble_tp930.py` knows about the TP930 thermometer comes from two open-source projects and from our own captures.
We use their facts about the protocol: the service and characteristic IDs, the 12 handshake bytes and the layout of a frame. The code
is our own.

- [thermopro-tp930-cook-monitor](https://github.com/tylerstraub/thermopro-tp930-cook-monitor), MIT, Copyright (c) 2026 Cook Monitor
  contributors: the frame layout.
- [thermopro-cli](https://github.com/daniel-corbett/thermopro-cli), MIT, Copyright (c) 2025 Daniel Corbett: the source of the
  handshake.

## Bluetooth protocol of the Combustion Predictive Thermometer

What `roastcmd/ingest/ble_combustion.py` knows comes from two public sources of Combustion Inc. We use their facts about the
protocol: the company ID and the layout of an advertisement. The code is our own. This project isn't affiliated with Combustion Inc.

- [combustion-documentation](https://github.com/combustion-inc/combustion-documentation): the Bluetooth specification of the probe.
- [combustion-ios-ble](https://github.com/combustion-inc/combustion-ios-ble), MIT: the byte order, checked against its decoder.

## Models, sounds, icons and drawings

- **3D models** (`assets/`): made by us, from the Blender scripts in the repository.
- **3D animal cuts** (`web/roast3d/animals/`): shapes made by us, in code. Where each cut sits follows published references (National
  Pork Board, USDA, the US poultry regulations and the Canadian meat cuts manual), listed with links in
  [web/roast3d/README.md](web/roast3d/README.md). No drawing from them is included. The beef cuts follow no published chart yet.
- **Sounds**: generated in code. There are no recorded samples.
- **Interface icons, the favicon and the tri-tip cut**: drawn by hand. The favicon is a simplified copy of the app icon.
- **The coins and medals on the Record page** (`web/trophies/`): made by us. The shapes are sculpted in code and rendered in Blender. No
  image model, downloaded model or texture was used. The lettering is set in Copperplate Gothic and Garamond; the fonts are not included.
- **The other cuts and the roast in the app icon**: traced from drawings made with FLUX.2 klein 4B (the weights are Apache-2.0).

## Used, but not part of this software

- **rtl_433** (GPL-2.0-or-later) reads the radio. Roast Command starts it as a separate program and reads its output.
  It is not included in the repository or in the container image.
- The container image is based on `python:3.14-slim` (Debian 13), whose own packages carry their own licenses.

If you find something missing or wrongly described here, please open an issue.
