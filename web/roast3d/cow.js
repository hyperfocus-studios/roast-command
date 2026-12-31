// Roast Command: a steer that comes apart into its beef cuts, in the look of the roast viewer and its phase-change clips.
// Built in code, with no model file. See "Beef cuts" in README.md.
//
// Section ids are the ones of the Cuts page spike (#576): chuck, rib, short-loin, sirloin, round, brisket, shank, plate, flank.
// The colors only tell surface, fat and lean apart. They are not temperatures, so no number or color scale goes beside them.
//
// Model coordinates: X = nose (-) to tail (+), -Y = the near side, Z = up, hooves on 0 (`root` turns them to Y up).
import * as THREE from '../vendor/three/build/three.module.js';
import { EffectComposer } from '../vendor/three/examples/jsm/postprocessing/EffectComposer.js';
import { RenderPass } from '../vendor/three/examples/jsm/postprocessing/RenderPass.js';
import { UnrealBloomPass } from '../vendor/three/examples/jsm/postprocessing/UnrealBloomPass.js';
import { OutputPass } from '../vendor/three/examples/jsm/postprocessing/OutputPass.js';
import { LineSegments2 } from '../vendor/three/examples/jsm/lines/LineSegments2.js';
import { LineSegmentsGeometry } from '../vendor/three/examples/jsm/lines/LineSegmentsGeometry.js';
import { LineMaterial } from '../vendor/three/examples/jsm/lines/LineMaterial.js';
import { track } from './transitions.js';

const FPS = 30, END = 180;
const CYAN = [0.15, 1, 0.9], WHITE = [0.8, 0.85, 1], AMBER = [1, 0.42, 0.03];
const HIDE = [0.36, 0.062, 0.046], UNDER = [0.36, 0.009, 0.006];                 // surface above and below the split, linear
const FAT = [0.86, 0.62, 0.44], LEAN = [[0.62, 0.10, 0.07], [0.52, 0.045, 0.035], [0.43, 0.022, 0.02], [0.34, 0.012, 0.014]];

// ---------------------------------------------------------------- the animal
// trunk rings: x, top, bottom, half width
const TRUNK = [
  [-2.42, 2.36, 1.62, 0.21], [-2.20, 2.36, 1.38, 0.27], [-2.00, 2.37, 1.12, 0.35], [-1.72, 2.41, 0.94, 0.46], [-1.46, 2.41, 0.85, 0.52],
  [-1.22, 2.36, 0.81, 0.56], [-0.96, 2.31, 0.79, 0.59], [-0.72, 2.28, 0.78, 0.62], [-0.48, 2.265, 0.78, 0.64], [-0.24, 2.26, 0.79, 0.64],
  [0, 2.26, 0.81, 0.63], [0.23, 2.27, 0.84, 0.615], [0.47, 2.29, 0.88, 0.60], [0.76, 2.34, 0.94, 0.60], [1.05, 2.38, 1.02, 0.60],
  [1.30, 2.38, 1.12, 0.58], [1.55, 2.33, 1.25, 0.53], [1.78, 2.22, 1.42, 0.43], [1.94, 2.06, 1.58, 0.27],
];
const SPLIT = 1.42, ARC = 9;             // height of the line between the upper and the lower cuts; quads per side of a ring
// from, to: ends along X. part: which side of SPLIT. off: where the piece goes when the animal comes apart.
const TRUNK_CUTS = [
  { id: 'chuck', name: 'Chuck', from: -2.42, to: -0.96, part: 'up', off: [-0.62, 0, 0.28] },
  { id: 'rib', name: 'Rib', from: -0.96, to: -0.24, part: 'up', off: [-0.27, 0, 0.42], eye: true },
  { id: 'short-loin', name: 'Short loin', from: -0.24, to: 0.47, part: 'up', off: [0.10, 0, 0.42], eye: true },
  { id: 'sirloin', name: 'Sirloin', from: 0.47, to: 1.05, part: 'up', off: [0.47, 0, 0.36] },
  { id: 'round', name: 'Round', from: 1.05, to: 1.94, part: 'all', off: [0.98, 0, 0.14] },
  { id: 'brisket', name: 'Brisket', from: -2.00, to: -1.22, part: 'down', off: [-0.62, 0, -0.10] },
  { id: 'plate', name: 'Plate', from: -1.22, to: 0.23, part: 'down', off: [-0.10, 0, -0.16] },
  { id: 'flank', name: 'Flank', from: 0.23, to: 1.05, part: 'down', off: [0.42, 0, -0.14] },
];
// tubes: rings of [center x, y, z], half length, half width, tilt (0 = level ring, PI / 2 = upright, facing the nose)
const THIGH = [[1.52, 0.28, 1.74, 0.36, 0.27, 0], [1.49, 0.31, 1.42, 0.42, 0.285, 0], [1.54, 0.31, 1.16, 0.37, 0.24, 0], [1.60, 0.31, 0.94, 0.27, 0.18, 0]];
const HIND = [[1.60, 0.31, 0.94, 0.27, 0.18, 0], [1.67, 0.31, 0.78, 0.20, 0.135, 0], [1.75, 0.31, 0.62, 0.145, 0.10, 0], [1.79, 0.31, 0.50, 0.125, 0.09, 0]];
const HIND_FOOT = [[1.79, 0.31, 0.50, 0.125, 0.09, 0], [1.76, 0.31, 0.36, 0.08, 0.07, 0], [1.73, 0.31, 0.18, 0.075, 0.07, 0], [1.71, 0.31, 0.11, 0.10, 0.09, 0], [1.67, 0.31, 0, 0.14, 0.11, 0]];
const FORE = [[-1.62, 0.29, 1.06, 0.25, 0.17, 0], [-1.61, 0.29, 0.86, 0.21, 0.15, 0], [-1.60, 0.29, 0.68, 0.145, 0.115, 0], [-1.60, 0.29, 0.50, 0.115, 0.10, 0]];
const FORE_FOOT = [[-1.60, 0.29, 0.50, 0.115, 0.10, 0], [-1.60, 0.29, 0.34, 0.08, 0.075, 0], [-1.60, 0.29, 0.18, 0.075, 0.07, 0], [-1.62, 0.29, 0.11, 0.10, 0.09, 0], [-1.65, 0.29, 0, 0.14, 0.11, 0]];
const HEAD = [[-2.42, 0, 1.99, 0.37, 0.21, 1.57], [-2.58, 0, 2.06, 0.34, 0.215, 1.62], [-2.72, 0, 2.08, 0.34, 0.25, 1.85], [-2.86, 0, 1.96, 0.30, 0.235, 2.1],
  [-2.98, 0, 1.80, 0.235, 0.17, 2.2], [-3.08, 0, 1.66, 0.20, 0.155, 2.25], [-3.16, 0, 1.55, 0.20, 0.175, 2.25], [-3.21, 0, 1.49, 0.15, 0.13, 2.25]];
const EAR = [[-2.62, 0.20, 2.22, 0.05, 0.04, 0], [-2.59, 0.33, 2.21, 0.10, 0.05, 0], [-2.57, 0.47, 2.14, 0.085, 0.04, 0], [-2.56, 0.58, 2.05, 0.012, 0.012, 0]];
const HORN = [[-2.68, 0.13, 2.34, 0.06, 0.055, 0], [-2.70, 0.24, 2.45, 0.05, 0.045, 0], [-2.75, 0.31, 2.57, 0.035, 0.03, 0], [-2.82, 0.31, 2.69, 0.008, 0.008, 0]];
const TAIL = [[1.95, 0, 1.98, 0.05, 0.05, 0.4], [2.06, 0, 1.80, 0.035, 0.035, 0], [2.09, 0, 1.45, 0.028, 0.028, 0], [2.09, 0, 1.12, 0.028, 0.028, 0], [2.09, 0, 0.98, 0.06, 0.055, 0], [2.08, 0, 0.76, 0.01, 0.01, 0]];
const SHANK_OFF = { fore: [-0.62, 0.16, 0], hind: [0.98, 0.16, 0] };
export const SECTIONS = [...TRUNK_CUTS.map(({ id, name }) => ({ id, name })), { id: 'shank', name: 'Shank' }];

// ---------------------------------------------------------------- geometry
const trunkAt = x => { const i = Math.max(1, TRUNK.findIndex(r => r[0] >= x - 1e-6)), [a, b] = [TRUNK[i - 1], TRUNK[i]], t = (x - a[0]) / (b[0] - a[0]); return a.map((v, k) => v + (b[k] - v) * t); };
const pow = (v, e) => Math.sign(v) * Math.abs(v) ** e;
// A ring as { p: points, cut: is the edge after point i a cut face, or the outside of the animal }
function trunkRing(x, part) {
  const [, top, bot, w] = trunkAt(x), zc = (top + bot) / 2, h = (top - bot) / 2;
  const at = a => [x, w * pow(Math.cos(a), 0.78) * (1 - 0.13 * Math.sin(a)), zc + h * pow(Math.sin(a), 0.86)];
  const s = Math.asin(pow(Math.max(-1, Math.min(1, (SPLIT - zc) / h)), 1 / 0.86));
  const [a0, a1] = part === 'up' ? [s, Math.PI - s] : part === 'down' ? [-Math.PI - s, s] : [-Math.PI / 2, Math.PI * 1.5];
  const n = part === 'all' ? ARC * 4 - 4 : ARC * 2, p = [], cut = [];
  for (let i = 0; i <= n; i++) { p.push(at(a0 + (a1 - a0) * i / n)); cut.push(false); }
  if (part === 'all') { p.pop(); cut.pop(); return { p, cut }; }
  const [e, b] = [p[n], p[0]];
  cut[n] = true;
  for (let i = 1; i < 8; i++) { p.push(e.map((v, k) => v + (b[k] - v) * i / 8)); cut.push(true); }
  return { p, cut };
}
const tubeRing = ([x, y, z, a, b, tilt], side, n = 12) => {
  const p = [];
  for (let i = 0; i < n; i++) { const t = 2 * Math.PI * i / n, u = a * Math.cos(t); p.push([x + u * Math.cos(tilt), side * y + b * Math.sin(t), z + u * Math.sin(tilt)]); }
  return { p, cut: p.map(() => false) };
};
const mid = p => p[0].map((_, k) => p.reduce((s, q) => s + q[k], 0) / p.length);
const mix = (a, b, t) => a.map((v, i) => v + (b[i] - v) * t);

// Skins the rings and closes both ends. out: { tri, col, seg (fine wire), rim (the bright cut edges) }
function loft(rings, skin, out, { caps = [true, true], lean = true, rim = true } = {}) {
  const push = (c, ...ps) => ps.forEach(p => { out.tri.push(...p); out.col.push(...c); });
  const n = rings[0].p.length;
  rings.forEach((r, j) => {
    for (let i = 0; i < n; i++) {
      const k = (i + 1) % n, a = r.p[i], b = r.p[k];
      out.seg.push(...a, ...b);
      if (j === rings.length - 1) continue;
      const c = rings[j + 1].p[k], d = rings[j + 1].p[i];
      out.seg.push(...a, ...d);
      push(r.cut[i] ? LEAN[1] : skin, a, b, c, a, c, d);
      if (rim && r.cut[i] !== r.cut[(i + n - 1) % n]) out.rim.push(...a, ...d);
    }
  });
  [0, rings.length - 1].forEach((j, e) => {
    if (!caps[e]) return;
    const p = rings[j].p, c = mid(p), STEPS = [1, 0.93, 0.80, 0.60, 0.36, 0];
    for (let s = 0; s + 1 < STEPS.length; s++) {           // fat around the outside, then bands of lean
      const color = !lean ? skin : s ? LEAN[s - 1] : FAT;
      for (let i = 0; i < n; i++) {
        const [a, b] = [p[i], p[(i + 1) % n]], [a0, b0, a1, b1] = [mix(c, a, STEPS[s]), mix(c, b, STEPS[s]), mix(c, a, STEPS[s + 1]), mix(c, b, STEPS[s + 1])];
        push(color, a0, b0, b1, a0, b1, a1);
        if (lean && s === 1) out.rim2.push(...a0, ...b0);
      }
    }
    if (rim) for (let i = 0; i < n; i++) out.rim.push(...p[i], ...p[(i + 1) % n]);
  });
  return out;
}
const blank = () => ({ tri: [], col: [], seg: [], rim: [], rim2: [] });

// The two rib-eye muscles beside the backbone, drawn on the end faces of the rib and the short loin
function eyes(x, face, out) {
  const [, top, , w] = trunkAt(x), z = top - 0.33;
  for (const s of [-1, 1]) for (const k of [1, 0.72]) {
    const at = i => { const t = 2 * Math.PI * i / 20; return [x + face * (0.004 + 0.002 * (k < 1)), s * (w * 0.40 + 0.185 * k * Math.cos(t)), z + 0.125 * k * Math.sin(t) - 0.03 * Math.cos(t)]; };
    for (let i = 0; i < 20; i++) {
      const c = [x + face * 0.004, s * w * 0.40, z];
      if (k === 1) out.rim2.push(...at(i), ...at(i + 1));
      [at(i), at(i + 1), c].forEach(p => { out.tri.push(...p); out.col.push(...(k === 1 ? LEAN[0] : [0.72, 0.17, 0.11])); });
    }
  }
}

function buildPieces() {
  const pieces = [];
  const stations = (a, b) => [a, ...TRUNK.map(r => r[0]).filter(x => x > a + 1e-6 && x < b - 1e-6), b];
  for (const c of TRUNK_CUTS) {
    const out = loft(stations(c.from, c.to).map(x => trunkRing(x, c.part)), c.part === 'down' ? UNDER : HIDE, blank());
    if (c.eye) { eyes(c.from, -1, out); eyes(c.to, 1, out); }
    if (c.id === 'round') for (const s of [-1, 1]) loft(THIGH.map(r => tubeRing(r, s)), HIDE, out, { caps: [false, true], rim: false });
    pieces.push({ ...c, geo: out });
  }
  for (const s of [-1, 1]) for (const [k, rings] of [['fore', FORE], ['hind', HIND]]) {
    const [x, y, z] = SHANK_OFF[k];
    pieces.push({ id: 'shank', name: 'Shank', off: [x, s * y, z], label: k === 'fore' && s < 0, geo: loft(rings.map(r => tubeRing(r, s)), UNDER, blank()) });
  }
  // what is not one of the nine sections stays a hologram
  const ghost = (off, ...lofts) => pieces.push({ ghost: true, off, geo: lofts.reduce((o, [rings, side]) => loft(rings.map(r => tubeRing(r, side)), [0, 0, 0], o, { lean: false, rim: false }), blank()) });
  ghost([-0.95, 0, 0.28], [HEAD, 1], [EAR, 1], [EAR, -1], [HORN, 1], [HORN, -1]);
  ghost([1.30, 0, 0.14], [TAIL, 1]);
  for (const s of [-1, 1]) { ghost([-0.62, s * 0.16, 0], [FORE_FOOT, s]); ghost([0.98, s * 0.16, 0], [HIND_FOOT, s]); }
  return pieces;
}

// ---------------------------------------------------------------- the clip: a scan turns the hologram into meat, then it comes apart
const CLIP = {
  scan: track([[1, -3.6], [16, -3.6], [88, 2.5], [END, 2.5]]),
  apart: track([[1, 0], [100, 0], [142, 1.05], [152, 1], [END, 1]]),
  rim: track([[1, 0.9], [86, 0.9], [96, 3.4], [118, 0.85], [END, 0.85]]),
  yaw: track([[1, -0.30], [96, 0.16], [END, 0.50]]),
  marks: track([[1, 0], [140, 0], [156, 1], [END, 1]]),
};
export const COW_CLIP_S = (END - 1) / FPS;

// ---------------------------------------------------------------- the viewer
export function createCow(container, opts = {}) {
  const o = Object.assign({ autoRotate: true, play: true, quality: 'high', labels: true, onSelect: null }, opts);
  const trash = [], keep = x => { trash.push(x); return x; };
  const renderer = new THREE.WebGLRenderer({ antialias: o.quality === 'low', powerPreference: 'high-performance' });
  renderer.setClearColor(0x000000, 1);
  renderer.localClippingEnabled = true;
  const canvas = renderer.domElement;
  canvas.style.cssText = 'display:block;width:100%;height:100%;touch-action:pan-y;cursor:grab';
  canvas.setAttribute('aria-hidden', 'true');          // the labels are the buttons
  if (getComputedStyle(container).position === 'static') container.style.position = 'relative';
  container.appendChild(canvas);

  const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(26, 1, 0.1, 80), stage = new THREE.Group(), root = new THREE.Group();
  root.rotation.x = -Math.PI / 2;
  stage.add(root); scene.add(stage);
  scene.add(new THREE.AmbientLight(0xffffff, 1.25));
  const sun = new THREE.DirectionalLight(0xffffff, 2.2);
  sun.position.set(-0.35, 0.9, 0.75);
  scene.add(sun);

  const setC = (m, c, k = 1) => m.color.setRGB(c[0] * k, c[1] * k, c[2] * k);
  const buffer = (pos, n = 'position', g = keep(new THREE.BufferGeometry())) => g.setAttribute(n, new THREE.Float32BufferAttribute(pos, 3));
  const done = new THREE.Plane(), todo = new THREE.Plane();             // meat behind the scan, hologram ahead of it
  const back = { polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1, side: THREE.DoubleSide };
  const glow = { transparent: true, blending: THREE.AdditiveBlending, depthWrite: false, toneMapped: false };
  const holoFill = keep(new THREE.MeshBasicMaterial({ color: new THREE.Color(0.002, 0.012, 0.014), clippingPlanes: [todo], ...back }));
  const ghostFill = keep(new THREE.MeshBasicMaterial({ color: new THREE.Color(0.002, 0.012, 0.014), ...back }));
  const holoWire = keep(new THREE.LineBasicMaterial({ clippingPlanes: [todo], opacity: 0.55, ...glow })), ghostWire = keep(new THREE.LineBasicMaterial({ opacity: 0.45, ...glow }));
  setC(holoWire, CYAN, 1.2); setC(ghostWire, CYAN, 1);
  const fatMats = [];
  const fatMat = (c, k, px, extra) => { const m = keep(new LineMaterial({ linewidth: px, toneMapped: false, polygonOffset: true, polygonOffsetFactor: -1, polygonOffsetUnits: -2, ...extra })); setC(m, c, k); fatMats.push({ m, px }); return m; };
  const fat = (pos, m, parent) => { const l = new LineSegments2(keep(new LineSegmentsGeometry()).setPositions(pos), m); l.frustumCulled = false; parent.add(l); return l; };

  // one set of materials per section, so that it lights up on its own
  const looks = Object.fromEntries(SECTIONS.map(({ id }) => {
    const wire = keep(new THREE.LineBasicMaterial({ clippingPlanes: [done], opacity: 0.3, ...glow }));
    return [id, { k: 0, dim: 1, wire, fill: keep(new THREE.MeshLambertMaterial({ vertexColors: true, flatShading: true, clippingPlanes: [done], ...back })), rim: fatMat(WHITE, 1, 2, { clippingPlanes: [done] }), seam: keep(new THREE.LineBasicMaterial({ clippingPlanes: [done], opacity: 0.5, transparent: true })) }];
  }));

  const targets = [], pieces = buildPieces().map(p => {
    const g = new THREE.Group(), geo = buffer(p.geo.tri), seg = buffer(p.geo.seg), look = looks[p.id];
    root.add(g);
    const box = new THREE.Box3().setFromBufferAttribute(geo.getAttribute('position'));
    if (p.ghost) { g.add(new THREE.Mesh(geo, ghostFill), new THREE.LineSegments(seg, ghostWire)); return { ...p, g, box, holo: [] }; }
    buffer(p.geo.col, 'color', geo); geo.computeVertexNormals();
    const solid = new THREE.Mesh(geo, look.fill), holo = [new THREE.Mesh(geo, holoFill), new THREE.LineSegments(seg, holoWire)];
    solid.userData.id = p.id; targets.push(solid);
    g.add(solid, ...holo, new THREE.LineSegments(seg, look.wire), new THREE.LineSegments(buffer(p.geo.rim2), look.seam));
    fat(p.geo.rim, look.rim, g);
    return { ...p, g, box, holo };
  });

  // floor grid that fades with distance, scan plane, corner brackets
  const gp = [], gc = [], G = 7, N = 40;
  for (let i = 0; i <= N; i++) for (let j = 0; j < N; j++) for (const flip of [0, 1]) for (const e of [0, 1]) {
    const u = -G + 2 * G * i / N, v = -G + 2 * G * (j + e) / N, [x, y] = flip ? [v, u] : [u, v], k = 0.34 * Math.min(1, Math.max(0, 1 - (Math.hypot(x, y) - 2.2) / 4.6));
    gp.push(x, y, -0.004); gc.push(0.1 * k, k, 0.35 * k);
  }
  const gridG = buffer(gp); buffer(gc, 'color', gridG);
  root.add(new THREE.LineSegments(gridG, keep(new THREE.LineBasicMaterial({ vertexColors: true, ...glow }))));
  const scanG = new THREE.Group(), Q = [[0, -0.95, 0], [0, 0.95, 0], [0, 0.95, 2.65], [0, -0.95, 2.65]];
  scanG.add(new THREE.Mesh(buffer([Q[0], Q[1], Q[2], Q[0], Q[2], Q[3]].flat()), keep(new THREE.MeshBasicMaterial({ color: new THREE.Color(0.015, 0.1, 0.09), side: THREE.DoubleSide, ...glow }))));
  fat(Q.flatMap((q, i) => [...q, ...Q[(i + 1) % 4]]), fatMat(CYAN, 5, 2.5), scanG);
  root.add(scanG);
  const marksG = new THREE.Group(), lo = [-4.35, -1.0, 0], hi = [3.45, 1.0, 3.0], mk = [];
  for (let k = 0; k < 8; k++) for (let a = 0; a < 3; a++) { const c = lo.map((v, i) => (k >> i & 1 ? hi[i] : v)); mk.push(...c, ...c.map((v, i) => (i === a ? v + (k >> a & 1 ? -0.42 : 0.42) : v))); }
  fat(mk, fatMat(WHITE, 1.5, 1.6), marksG);
  root.add(marksG);

  // labels: real buttons, so that touch, keyboard and screen readers can use them
  const layer = document.createElement('div');
  layer.className = 'cow-labels'; layer.setAttribute('role', 'group'); layer.setAttribute('aria-label', 'Beef sections');
  const style = document.createElement('style');
  style.textContent = '.cow-labels{position:absolute;inset:0;overflow:hidden;pointer-events:none}.cow-labels svg{position:absolute;inset:0;width:100%;height:100%}'
    + '.cow-labels button{position:absolute;left:0;top:0;min-height:0;margin:0;padding:5px 9px;background:#020c0ccc;border:1px solid #26ffe6;border-radius:0;color:#e8fffb;font:15px/1.2 Consolas,"Cascadia Mono",monospace;white-space:nowrap;cursor:pointer;pointer-events:auto;text-shadow:0 0 6px #26ffe688}'
    + '.cow-labels button:hover,.cow-labels button[aria-pressed=true]{border-color:#ffb02e;color:#ffd27a;text-shadow:0 0 6px #ffb02e88}.cow-labels button:focus-visible{outline:2px solid #fff;outline-offset:2px}'
    + '.cow-labels.small button{font-size:12px;padding:7px 5px}';
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('aria-hidden', 'true');
  layer.append(style, svg);
  const labels = !o.labels ? [] : pieces.filter(p => !p.ghost && p.label !== false).map(p => {
    const b = document.createElement('button'), line = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    b.type = 'button'; b.textContent = p.name; b.dataset.id = p.id; b.setAttribute('aria-pressed', 'false');
    line.setAttribute('stroke', '#26ffe6'); line.setAttribute('fill', 'none'); line.setAttribute('opacity', '0.75');
    b.addEventListener('click', () => select(S.sel === p.id ? null : p.id));
    b.addEventListener('pointerenter', () => { S.hover = p.id; });
    b.addEventListener('pointerleave', () => { S.hover = null; });
    svg.append(line); layer.append(b);
    return { p, b, line, up: p.part === 'up' || p.part === 'all' };
  });
  container.appendChild(layer);

  // ---- state
  const S = { apart: 0, want: 0, clip: null, hold: null, sel: null, hover: null, yaw: 0.5, spin: 0, W: 1, H: 1, reduced: false, until: 0 };
  const mq = window.matchMedia?.('(prefers-reduced-motion: reduce)');
  const readMotion = () => { S.reduced = !!mq?.matches || document.documentElement.getAttribute('data-motion') === 'reduce'; if (S.reduced && S.clip != null) finish(); };
  function finish() { S.clip = S.hold = null; S.apart = S.want; S.yaw = CLIP.yaw(END); S.spin = 0; }
  function select(id) {
    S.sel = SECTIONS.some(s => s.id === id) ? id : null;
    if (S.sel) { if (S.clip != null) finish(); setApart(true); }
    labels.forEach(l => l.b.setAttribute('aria-pressed', String(l.p.id === S.sel)));
    o.onSelect?.(S.sel);
  }
  function setApart(v) { S.want = v ? 1 : 0; if (S.clip != null) finish(); if (S.reduced) S.apart = S.want; if (!v && S.sel) select(null); }
  function play() { select(null); S.want = 1; if (S.reduced) finish(); else { S.clip = 1; S.hold = null; S.spin = 0; } }
  function seek(f) { S.want = 1; S.clip = S.hold = Math.max(1, Math.min(END, f)); S.spin = 0; }

  let composer = null, bloom = null;
  if (o.quality !== 'low') {
    composer = new EffectComposer(renderer, new THREE.WebGLRenderTarget(4, 4, { type: THREE.HalfFloatType, samples: 4 }));
    composer.addPass(new RenderPass(scene, camera));
    composer.addPass(bloom = new UnrealBloomPass(new THREE.Vector2(4, 4), 0.45, 0.35, 0.85));
    composer.addPass(new OutputPass());
  }
  function resize() {
    S.W = Math.max(1, container.clientWidth | 0); S.H = Math.max(1, container.clientHeight | 0);
    const pr = Math.min(window.devicePixelRatio || 1, 2);
    renderer.setPixelRatio(pr); renderer.setSize(S.W, S.H, false);
    if (composer) { composer.setPixelRatio(pr); composer.setSize(S.W, S.H); }
    camera.aspect = S.W / S.H; camera.updateProjectionMatrix();
    const thin = Math.max(0.55, Math.min(1.3, S.W / 1100));
    fatMats.forEach(({ m, px }) => { m.linewidth = px * thin; });
    layer.classList.toggle('small', S.W < 700);
    draw(0);
  }

  // ---- one frame
  const v = new THREE.Vector3(), inv = new THREE.Matrix4(), nx = new THREE.Vector3();
  function draw(dt) {
    let f = END;
    if (S.clip != null) {
      if (S.hold == null) S.clip += dt * FPS;
      f = S.clip;
      if (f >= END) { finish(); f = END; } else S.apart = CLIP.apart(f);
    } else if (S.apart !== S.want) {
      const d = S.want - S.apart, step = Math.sign(d) * Math.max(0.004, Math.abs(d) * 4.5 * dt);
      S.apart = Math.abs(step) >= Math.abs(d) ? S.want : S.apart + step;
    }
    const clip = S.clip != null, e = S.apart, lit = S.hover || S.sel;
    if (o.autoRotate && !clip && !S.reduced && !drag && !lit && performance.now() > S.until) S.spin += dt;
    stage.rotation.y = (clip ? CLIP.yaw(f) : S.yaw) + 0.34 * Math.sin(S.spin * 0.35);          // sways: the labels stay readable

    for (const [id, l] of Object.entries(looks)) {
      const t = S.reduced ? 1 : Math.min(1, dt * 9);
      l.k += ((lit === id ? 1 : 0) - l.k) * t; l.dim += ((S.sel && S.sel !== id ? 0.34 : 1) - l.dim) * t;
      l.fill.color.setScalar(l.dim * (1 + 0.35 * l.k));
      setC(l.wire, mix(WHITE, AMBER, l.k), l.dim * (1 + l.k)); l.wire.opacity = 0.2 + 0.4 * l.k;
      setC(l.rim, mix(WHITE, AMBER, l.k), l.dim * (CLIP.rim(f) + 1.4 * l.k));
      setC(l.seam, WHITE, l.dim * (1 + l.k));
    }
    for (const p of pieces) {
      const pop = p.ghost ? 0 : looks[p.id].k * (S.sel === p.id ? 0.16 : 0.05) * e, s = p.part === 'down' ? -1 : p.id === 'shank' ? 0 : 1;
      p.g.position.set(p.off[0] * e, p.off[1] * e + (p.id === 'shank' ? Math.sign(p.off[1]) * pop : 0), p.off[2] * e + s * pop);
      p.holo.forEach(h => { h.visible = f < 90; });
    }
    ghostWire.opacity = 0.5 - 0.22 * e;
    const at = CLIP.scan(f);
    scanG.visible = clip && at > -3.55 && at < 2.45; scanG.position.x = at;
    const m = clip ? CLIP.marks(f) : e;
    marksG.visible = m > 0.01; marksG.position.z = 1.5 * (1 - m); marksG.scale.setScalar(Math.max(0.001, m));

    // wide enough for the pieces at any angle of the sway, and room above and below for the labels
    const half = 3.15 + 1.0 * e, high = 1.65 + 0.42 * e, tan = Math.tan(THREE.MathUtils.degToRad(camera.fov / 2));
    const dist = Math.max(half / (tan * camera.aspect), high / tan) + 1.1, el = 0.27;
    camera.position.set(-0.42, 1.38 + dist * Math.sin(el), dist * Math.cos(el));
    camera.lookAt(-0.42, 1.38, 0);
    camera.updateMatrixWorld(); stage.updateMatrixWorld(true);
    nx.set(1, 0, 0).transformDirection(root.matrixWorld);
    v.set(at, 0, 0).applyMatrix4(root.matrixWorld);
    todo.setFromNormalAndCoplanarPoint(nx, v); done.copy(todo).negate();

    placeLabels(clip ? CLIP.marks(f) : e);
    if (composer) composer.render(); else renderer.render(scene, camera);
  }
  const px = (p, x, y, z) => { v.set(x, y, z).applyMatrix4(p.g.matrixWorld).project(camera); return [(v.x + 1) / 2 * S.W, (1 - v.y) / 2 * S.H]; };
  // The upper cuts are named in a row above the animal and the lower ones below it, spread so that no two names overlap.
  function placeLabels(show) {
    layer.style.visibility = show > 0.6 ? 'visible' : 'hidden'; layer.style.opacity = Math.max(0, (show - 0.6) / 0.4);
    if (show <= 0.6) return;
    for (const up of [true, false]) {
      const row = labels.filter(l => l.up === up).map(l => {
        const { min, max } = l.p.box, [x, y] = px(l.p, (min.x + max.x) / 2, l.p.id === 'shank' ? (min.y + max.y) / 2 : 0, up ? max.z : min.z);
        return { l, x, y, w: (l.w ||= l.b.offsetWidth) + 8, h: l.b.offsetHeight, cx: x };
      }).sort((a, b) => a.x - b.x);
      const gap = S.H * 0.055, lineY = up ? Math.max(row[0].h / 2 + 4, Math.min(...row.map(r => r.y)) - gap) : Math.min(S.H - row[0].h / 2 - 4, Math.max(...row.map(r => r.y)) + gap * 1.9);
      // too narrow for one line: every second name moves one line out
      const tight = row.reduce((s, r) => s + r.w, 0) > S.W - 8;
      for (const lane of tight ? [0, 1] : [0]) {
        const rs = tight ? row.filter((_, i) => i % 2 === lane) : row;
        let edge = 4;
        rs.forEach(r => { r.cx = Math.max(edge + r.w / 2, r.x); edge = r.cx + r.w / 2; });
        edge = S.W - 4;
        [...rs].reverse().forEach(r => { r.cx = Math.min(edge - r.w / 2, r.cx); edge = r.cx - r.w / 2; });
        rs.forEach(r => { r.cy = lineY + (up ? -1 : 1) * lane * (r.h + 4); });
      }
      for (const { l, x, y, cx, cy, h } of row) {
        l.b.style.transform = `translate(${cx.toFixed(1)}px,${cy.toFixed(1)}px) translate(-50%,-50%)`;
        l.line.setAttribute('d', `M${cx.toFixed(1)} ${(cy + (up ? h : -h) / 2).toFixed(1)}L${x.toFixed(1)} ${y.toFixed(1)}`);
        l.line.setAttribute('stroke', S.sel === l.p.id ? '#ffb02e' : '#26ffe6');
      }
    }
  }

  // ---- pointer: drag turns it, a tap picks a cut
  let drag = null;
  const ray = new THREE.Raycaster(), at = new THREE.Vector2();
  function pick(ev) {
    const r = canvas.getBoundingClientRect();
    at.set((ev.clientX - r.left) / r.width * 2 - 1, 1 - (ev.clientY - r.top) / r.height * 2);
    ray.setFromCamera(at, camera);
    return ray.intersectObjects(targets, false)[0]?.object.userData.id || null;
  }
  const onDown = ev => { drag = { x: ev.clientX, yaw: S.yaw, moved: false }; canvas.setPointerCapture?.(ev.pointerId); };
  const onMove = ev => {
    if (!drag) { if (ev.pointerType === 'mouse' && S.clip == null) { S.hover = pick(ev); canvas.style.cursor = S.hover ? 'pointer' : 'grab'; } return; }
    if (Math.abs(ev.clientX - drag.x) > 6) { drag.moved = true; S.hover = null; if (S.clip != null) { finish(); drag.yaw = S.yaw; } }
    if (drag.moved) S.yaw = drag.yaw + (ev.clientX - drag.x) / Math.max(200, S.W) * 4;
  };
  const onUp = ev => {
    if (!drag) return;
    const d = drag; drag = null;
    if (d.moved) S.until = performance.now() + 8000;
    else if (ev.type === 'pointerup') { if (S.clip != null) finish(); else { const id = pick(ev); select(id === S.sel ? null : id); } }
  };
  const onLeave = () => { S.hover = null; };
  const on = [[canvas, 'pointerdown', onDown], [canvas, 'pointermove', onMove], [canvas, 'pointerup', onUp], [canvas, 'pointercancel', onUp], [canvas, 'pointerleave', onLeave], [window, 'rc-theme', readMotion]];
  on.forEach(([t, k, fn]) => t.addEventListener(k, fn));
  mq?.addEventListener?.('change', readMotion);

  let raf = 0, last = 0, seen = true;
  const loop = t => { raf = requestAnimationFrame(loop); const dt = Math.min(0.1, (t - last) / 1000 || 0); last = t; if (seen && !document.hidden) draw(dt); };
  const ro = new ResizeObserver(resize), io = new IntersectionObserver(es => { seen = es[es.length - 1].isIntersecting; });
  readMotion();
  if (o.play) play(); else { S.want = S.apart = 1; }
  resize(); ro.observe(container); io.observe(container);
  raf = requestAnimationFrame(loop);

  return {
    sections: SECTIONS, play, seek, select, setApart,
    get state() { return { apart: S.apart, want: S.want, playing: S.clip != null, selected: S.sel }; },
    get stats() { return { triangles: pieces.reduce((s, p) => s + p.geo.tri.length / 9, 0), calls: renderer.info.render.calls }; },
    setAutoRotate(b) { o.autoRotate = !!b; },
    dispose() {
      cancelAnimationFrame(raf); ro.disconnect(); io.disconnect();
      on.forEach(([t, k, fn]) => t.removeEventListener(k, fn)); mq?.removeEventListener?.('change', readMotion);
      trash.forEach(d => d.dispose());
      if (composer) { composer.passes.forEach(p => p.dispose?.()); composer.dispose(); }
      renderer.dispose(); canvas.remove(); layer.remove();
    },
  };
}
