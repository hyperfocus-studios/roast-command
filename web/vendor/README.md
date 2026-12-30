# Vendored third-party code

Everything here is served as-is from disk so the dashboard works offline (no CDN at runtime).

## three.js r187 (npm `three@0.187.0`, MIT, see `three/LICENSE`)

Source: https://cdn.jsdelivr.net/npm/three@0.187.0/ (the npm package files, unmodified except as noted).

| File | Why |
|---|---|
| `three/build/three.module.js`, `three/build/three.core.js` | core (module imports `./three.core.js`) |
| `three/examples/jsm/loaders/GLTFLoader.js` (+ `utils/BufferGeometryUtils.js`, `utils/SkeletonUtils.js`) | load `roast_retro.glb` |
| `three/examples/jsm/postprocessing/{EffectComposer,RenderPass,UnrealBloomPass,OutputPass,ShaderPass,MaskPass,Pass}.js` (+ `shaders/{CopyShader,LuminosityHighPassShader,OutputShader}.js`) | bloom |
| `three/examples/jsm/lines/{LineSegments2,LineMaterial,LineSegmentsGeometry}.js` | fat line-art twine |

**Local change:** in every file under `three/examples/jsm/`, the bare specifier `from 'three'` was
rewritten to the relative path `from '../../../build/three.module.js'`, so no import map is needed
by any page that imports `/roast3d/roast3d.js`. Re-apply with:

```sh
grep -rl "from 'three'" three/examples | xargs sed -i "s#from 'three'#from '../../../build/three.module.js'#"
```

To upgrade: download the same file list for the new version (each addon's relative imports
must come along), re-apply the rewrite, and check `web/roast3d/demo.html`.

## qrcode-generator 2.0.4 (npm `qrcode-generator@2.0.4`, MIT, see `qrcode-generator/LICENSE`)

Source: https://registry.npmjs.org/qrcode-generator/-/qrcode-generator-2.0.4.tgz, file `dist/qrcode.mjs`, unmodified.
Copyright (c) 2009 Kazuhiko Arase. Draws the "Open on phone" QR code in the browser (`web/js/phone-link.js`), so the link and
the control key never go to an outside service. The package has no license file; its license is the MIT notice in the header of
`qrcode.mjs`, and `LICENSE` holds the standard MIT text with that copyright. `tests/test_check_script.py` compares the SHA-256 of `qrcode.mjs` (LF line endings) with the published file, because
`scripts/check.py` does not guard this folder. To upgrade, replace `qrcode.mjs` with the new `dist/qrcode.mjs`, change the hash
in that test on purpose, and run the browser tests for Home.
