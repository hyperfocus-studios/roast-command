# Third-party notices

Roast Command is under the [AGPL-3.0](LICENSE). It includes or uses the following. Each is open source, and none is
closed-source or proprietary. Versions are the ones pinned in `requirements.txt` and `web/vendor/`.

## Bundled in the repository and the image

| Part | License | Where |
|---|---|---|
| three.js r187 (the 3D oven and roast view) | MIT | `web/vendor/three/`, license text in `web/vendor/three/LICENSE` |
| B612 Mono (Airbus, ENAC) | SIL Open Font License 1.1 | `web/fonts/`, text in `web/fonts/B612-OFL.txt` |
| Share Tech Mono (Carrois Apps) | SIL Open Font License 1.1 | `web/fonts/`, text in `web/fonts/ShareTechMono-OFL.txt` |

## Python packages (installed from PyPI, not copied into the repository)

| Package | License |
|---|---|
| numpy | BSD-3-Clause (its wheels also carry 0BSD, MIT, Zlib and CC0 parts) |
| scipy | BSD-3-Clause |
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

## Used, but not part of this software

- **rtl_433** (GPL-2.0-or-later) reads the radio. Roast Command starts it as a separate program and reads its output.
  It is not included in the repository or in the container image.
- The container image is based on `python:3.14-slim` (Debian 13), whose own packages carry their own licenses.

If you find something missing or wrongly described here, please open an issue.
