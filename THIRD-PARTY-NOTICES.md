# Third-party notices

Copyright (c) 2026 Roast Command contributors. Roast Command is under the [GNU Affero General Public License, version 3
only](LICENSE) (AGPL-3.0-only), from v0.3.0 on; releases before it are under the MIT license. It includes or uses the following. Each is open source, and none is
closed-source or proprietary. Versions are the ones pinned in `requirements.txt` and `web/vendor/`.

## Bundled in the repository and the image

| Part | License | Where |
|---|---|---|
| three.js r187 (the 3D oven and roast view) | MIT | `web/vendor/three/`, license text in `web/vendor/three/LICENSE` |
| qrcode-generator 2.0.4 (the "Open on phone" QR code) | MIT | `web/vendor/qrcode-generator/`, license text in `web/vendor/qrcode-generator/LICENSE` |
| B612 Mono (Airbus, ENAC) | SIL Open Font License 1.1 | `web/fonts/`, text in `web/fonts/B612-OFL.txt` |
| Share Tech Mono (Carrois Apps) | SIL Open Font License 1.1 | `web/fonts/`, text in `web/fonts/ShareTechMono-OFL.txt` |

## Python packages (installed from PyPI, not copied into the repository)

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
| pytest, httpx (tests only, not in the image) | MIT, BSD-3-Clause |

The full list for the image is the output of `pip list` inside it, and the license of each package is in its
`*.dist-info` folder under `site-packages`.

The scipy wheel bundles runtime libraries from GCC: **libgfortran** (GPL-3.0-or-later with the GCC Runtime Library
Exception) and **libquadmath** (LGPL-2.1-or-later). The numpy and scipy wheels both bundle **OpenBLAS** (BSD-3-Clause)
and **LAPACK** (BSD), and libgfortran code is built into the OpenBLAS library rather than shipped as a separate file. All are shipped
unchanged. The exception allows this use, and we know of no conflict with the AGPL-3.0.

## Models, sounds, icons and drawings

- **3D models** (`assets/`): made by us, from the Blender scripts in the repository.
- **Sounds**: generated in code. There are no recorded samples.
- **Interface icons, the favicon and the tri-tip cut**: drawn by hand. The favicon is a simplified copy of the app icon.
- **The other cuts and the roast in the app icon**: traced from drawings made with FLUX.2 klein 4B (the weights are Apache-2.0).

## Used, but not part of this software

- **rtl_433** (GPL-2.0-or-later) reads the radio. Roast Command starts it as a separate program and reads its output.
  It is not included in the repository or in the container image.
- The container image is based on `python:3.14-slim` (Debian 13), whose own packages carry their own licenses.

If you find something missing or wrongly described here, please open an issue.
