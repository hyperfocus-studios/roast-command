// Roast Command: a steer that comes apart into its sections and cuts, in the look of the roast viewer and its phase-change clips.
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

const FPS = 30, END = 210;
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
const SPLIT = -8;                        // ring angle of the line between the upper and the lower sections
// off: where the section goes when the animal comes apart (y is away from the middle).
export const SECTIONS = [
  { id: 'chuck', name: 'Chuck', off: [-0.95, 0.10, 0.34] },
  { id: 'rib', name: 'Rib', off: [-0.38, 0.10, 0.50] },
  { id: 'short-loin', name: 'Short loin', off: [0.12, 0.10, 0.50] },
  { id: 'sirloin', name: 'Sirloin', off: [0.68, 0.10, 0.42] },
  { id: 'round', name: 'Round', off: [1.50, 0.14, 0.20] },
  { id: 'brisket', name: 'Brisket', off: [-1.00, 0.10, -0.16] },
  { id: 'plate', name: 'Plate', off: [-0.22, 0.10, -0.28] },
  { id: 'flank', name: 'Flank', off: [0.62, 0.10, -0.26] },
  { id: 'shank', name: 'Shank', off: [0, 0.10, 0] },
];
// The cuts, one per side of the animal. A steak that is a slice of a roast (rib-eye, strip, T-bone) is not a piece of its own.
//   x: ends along the trunk. a: ring angles in degrees, 90 = backbone, 0 = side, -90 = belly; four numbers taper from the first
//   end to the second. r: how deep it lies, 0 = middle, 1 = outside. off: its own move, on top of the section's. up: named above.
const TRUNK_CUTS = [
  { id: 'neck', name: 'Neck', in: 'chuck', x: [-2.42, -2.00], a: [-90, 90], r: [0.05, 1], off: [-0.26, 0, 0], up: true },
  { id: 'chuck-roast', name: 'Chuck roast', in: 'chuck', x: [-2.00, -1.46], a: [55, 90], r: [0.3, 1], off: [-0.07, 0.02, 0.30], up: true },
  { id: 'chuck-eye-roast', name: 'Chuck eye roast', in: 'chuck', x: [-1.46, -0.96], a: [55, 90], r: [0.3, 1], off: [0.09, 0.02, 0.30], up: true },
  { id: 'flat-iron', name: 'Flat iron', in: 'chuck', x: [-2.00, -1.40], a: [24, 55], r: [0.5, 1], off: [-0.07, 0.16, 0.12], up: true },
  { id: 'denver', name: 'Denver', in: 'chuck', x: [-1.40, -0.96], a: [24, 55], r: [0.5, 1], off: [0.09, 0.16, 0.12], up: true },
  { id: 'shoulder-clod', name: 'Shoulder clod', in: 'chuck', x: [-2.00, -0.96], a: [SPLIT, 24], r: [0.35, 1], off: [0, 0.22, -0.08] },
  { id: 'prime-rib', name: 'Prime rib', in: 'rib', x: [-0.96, -0.24], a: [SPLIT, 90], r: [0.52, 1], off: [0, 0.06, 0.14], up: true, eye: true },
  { id: 'back-ribs', name: 'Back ribs', in: 'rib', x: [-0.96, -0.24], a: [SPLIT, 70], r: [0.38, 0.5], off: [0, 0.10, -0.30] },
  { id: 'top-loin', name: 'Top loin', in: 'short-loin', x: [-0.24, 0.47], a: [SPLIT, 90], r: [0.54, 1], off: [0, 0.06, 0.14], up: true, eye: true },
  { id: 'tenderloin', name: 'Tenderloin', in: 'short-loin', x: [-0.20, 0.95], a: [52, 60, 22, 80], r: [0.22, 0.5], off: [0, 0.22, -0.42], up: true },
  { id: 'top-sirloin', name: 'Top sirloin', in: 'sirloin', x: [0.47, 1.05], a: [24, 88, 24, 50], r: [0.52, 1], off: [-0.03, 0.08, 0.10], up: true },
  { id: 'picanha', name: 'Picanha', in: 'sirloin', x: [0.47, 1.05], a: [88, 90, 50, 90], r: [0.6, 1], off: [0.10, 0.04, 0.36], up: true },
  { id: 'tri-tip', name: 'Tri-tip', in: 'sirloin', x: [0.47, 1.05], a: [22, 24, -7, 24], r: [0.55, 1], off: [0.10, 0.24, -0.10], up: true },
  { id: 'bavette', name: 'Bavette', in: 'sirloin', x: [0.47, 1.05], a: [SPLIT, 22, SPLIT, -7], r: [0.68, 1], off: [-0.04, 0.20, -0.30] },
  { id: 'rump-roast', name: 'Rump roast', in: 'round', x: [1.05, 1.94], a: [30, 90], r: [0.1, 1], off: [0, 0.02, 0.34], up: true },
  { id: 'brisket-point', name: 'Brisket point', in: 'brisket', x: [-2.00, -1.64], a: [-90, SPLIT], r: [0.45, 1], off: [-0.12, 0, 0.02] },
  { id: 'brisket-flat', name: 'Brisket flat', in: 'brisket', x: [-1.64, -1.22], a: [-90, SPLIT], r: [0.6, 1], off: [0.08, 0, 0] },
  { id: 'short-ribs', name: 'Short ribs', in: 'plate', x: [-1.22, 0.23], a: [-42, SPLIT], r: [0.66, 1], off: [0, 0.14, 0.08] },
  { id: 'skirt-steak', name: 'Skirt steak', in: 'plate', x: [-1.22, 0.23], a: [-90, -42], r: [0.8, 1], off: [0, 0.04, -0.16] },
  { id: 'hanger-steak', name: 'Hanger steak', in: 'plate', x: [-0.30, 0.23], a: [-62, -30], r: [0.4, 0.62], off: [0.14, 0.06, 0.20] },
  { id: 'flank-steak', name: 'Flank steak', in: 'flank', x: [0.23, 1.05], a: [-90, SPLIT], r: [0.8, 1], off: [0, 0, 0] },
];
// tubes: rings of [center x, y, z], half length, half width, tilt (0 = level ring, PI / 2 = upright, facing the nose)
const THIGH = [[1.47, 0.29, 2.02, 0.40, 0.25, 0], [1.47, 0.30, 1.74, 0.42, 0.285, 0], [1.48, 0.31, 1.44, 0.42, 0.285, 0], [1.54, 0.31, 1.18, 0.35, 0.24, 0], [1.60, 0.31, 0.94, 0.25, 0.18, 0]];
const HIND = [[1.60, 0.31, 0.94, 0.25, 0.18, 0], [1.67, 0.31, 0.78, 0.20, 0.135, 0], [1.75, 0.31, 0.62, 0.145, 0.10, 0], [1.79, 0.31, 0.50, 0.125, 0.09, 0]];
const FORE = [[-1.62, 0.29, 1.06, 0.25, 0.17, 0], [-1.61, 0.29, 0.86, 0.21, 0.15, 0], [-1.60, 0.29, 0.68, 0.145, 0.115, 0], [-1.60, 0.29, 0.50, 0.115, 0.10, 0]];
// wedges of a tube: a is the angle around it, 0 = tail end, 90 = outside, 180 = nose end, 270 = inside
const TUBE_CUTS = [
  { id: 'sirloin-tip', name: 'Sirloin tip', in: 'round', tube: THIGH, a: [122, 240], off: [-0.24, 0.06, -0.04] },
  { id: 'bottom-round', name: 'Bottom round', in: 'round', tube: THIGH, a: [28, 122], off: [0.02, 0.26, -0.10] },
  { id: 'eye-of-round', name: 'Eye of round', in: 'round', tube: THIGH, a: [-30, 28], off: [0.26, 0.10, -0.02], up: true },
  { id: 'top-round', name: 'Top round', in: 'round', tube: THIGH, a: [240, 330], off: [0.52, -0.08, -0.12] },
  { id: 'fore-shank', name: 'Fore shank', in: 'shank', tube: FORE, a: [0, 360], leg: [-1.00, 0.10, 0], off: [0, 0, -0.10] },
  { id: 'hind-shank', name: 'Hind shank', in: 'shank', tube: HIND, a: [0, 360], leg: [1.62, 0.10, 0], off: [0, 0, -0.14] },
];
export const CUTS = [...TRUNK_CUTS, ...TUBE_CUTS].map(c => ({ id: c.id, name: c.name, section: c.in }));
// what is in no cut
const HIND_FOOT = [[1.79, 0.31, 0.50, 0.125, 0.09, 0], [1.76, 0.31, 0.36, 0.08, 0.07, 0], [1.73, 0.31, 0.18, 0.075, 0.07, 0], [1.71, 0.31, 0.11, 0.10, 0.09, 0], [1.67, 0.31, 0, 0.14, 0.11, 0]];
const FORE_FOOT = [[-1.60, 0.29, 0.50, 0.115, 0.10, 0], [-1.60, 0.29, 0.34, 0.08, 0.075, 0], [-1.60, 0.29, 0.18, 0.075, 0.07, 0], [-1.62, 0.29, 0.11, 0.10, 0.09, 0], [-1.65, 0.29, 0, 0.14, 0.11, 0]];
const HEAD = [[-2.42, 0, 1.99, 0.37, 0.21, 1.57], [-2.58, 0, 2.06, 0.34, 0.215, 1.62], [-2.72, 0, 2.08, 0.34, 0.25, 1.85], [-2.86, 0, 1.96, 0.30, 0.235, 2.1],
  [-2.98, 0, 1.80, 0.235, 0.17, 2.2], [-3.08, 0, 1.66, 0.20, 0.155, 2.25], [-3.16, 0, 1.55, 0.20, 0.175, 2.25], [-3.21, 0, 1.49, 0.15, 0.13, 2.25]];
const EAR = [[-2.62, 0.20, 2.22, 0.05, 0.04, 0], [-2.59, 0.33, 2.21, 0.10, 0.05, 0], [-2.57, 0.47, 2.14, 0.085, 0.04, 0], [-2.56, 0.58, 2.05, 0.012, 0.012, 0]];
const HORN = [[-2.68, 0.13, 2.34, 0.06, 0.055, 0], [-2.70, 0.24, 2.45, 0.05, 0.045, 0], [-2.75, 0.31, 2.57, 0.035, 0.03, 0], [-2.82, 0.31, 2.69, 0.008, 0.008, 0]];
const TAIL = [[1.95, 0, 1.98, 0.05, 0.05, 0.4], [2.06, 0, 1.80, 0.035, 0.035, 0], [2.09, 0, 1.45, 0.028, 0.028, 0], [2.09, 0, 1.12, 0.028, 0.028, 0], [2.09, 0, 0.98, 0.06, 0.055, 0], [2.08, 0, 0.76, 0.01, 0.01, 0]];

// ---------------------------------------------------------------- geometry
const trunkAt = x => { const i = Math.max(1, TRUNK.findIndex(r => r[0] >= x - 1e-6)), [a, b] = [TRUNK[i - 1], TRUNK[i]], t = (x - a[0]) / (b[0] - a[0]); return a.map((v, k) => v + (b[k] - v) * t); };
const pow = (v, e) => Math.sign(v) * Math.abs(v) ** e;
const lerp = (a, b, t) => a + (b - a) * t, mix = (a, b, t) => a.map((v, i) => lerp(v, b[i], t));
// a point of the trunk: ring angle in degrees, depth 0..1, side -1 (near) or 1
function trunkPoint(x, deg, r, side) {
  const [, top, bot, w] = trunkAt(x), h = (top - bot) / 2, a = deg * Math.PI / 180;
  return [x, side * r * w * pow(Math.cos(a), 0.78) * (1 - 0.13 * Math.sin(a)), (top + bot) / 2 + r * h * pow(Math.sin(a), 0.86)];
}
function tubePoint([x, y, z, a, b, tilt], deg, r, side) {
  const t = deg * Math.PI / 180, u = r * a * pow(Math.cos(t), 0.9);
  return [x + u * Math.cos(tilt), side * (y + r * b * pow(Math.sin(t), 0.9)), z + u * Math.sin(tilt)];
}
const blank = () => ({ tri: [], col: [], seg: [], rim: [], rim2: [] });

// A solid block given by at(station 0..n, u 0..1 around, v 0..1 from inside to outside).
// out: { tri, col, seg (fine wire), rim (the bright cut edges), rim2 (seams in the meat) }
function block(at, n, nu, skin, out, { lean = true, closed = false } = {}) {
  const push = (c, ...ps) => ps.forEach(p => { out.tri.push(...p); out.col.push(...c); });
  const sheet = (p, ni, nj, color) => {
    for (let i = 0; i < ni; i++) for (let j = 0; j < nj; j++) { const [a, b, c, d] = [p(i, j), p(i + 1, j), p(i + 1, j + 1), p(i, j + 1)]; push(color(i, j), a, b, c, a, c, d); }
  };
  const wire = (p, ni, nj) => {
    for (let i = 0; i <= ni; i++) for (let j = 0; j < nj; j++) out.seg.push(...p(i, j), ...p(i, j + 1));
    for (let j = 0; j <= nj; j++) for (let i = 0; i < ni; i++) out.seg.push(...p(i, j), ...p(i + 1, j));
  };
  const V = [0, 0.3, 0.62, 0.88, 1], tone = j => (!lean ? skin : j === 3 ? FAT : LEAN[2 - j]);
  const skinAt = (i, j) => at(i, j / nu, 1);
  sheet(skinAt, n, nu, () => skin); wire(skinAt, n, nu);
  if (!closed) {
    sheet((i, j) => at(i, j / nu, 0), n, nu, () => LEAN[2]); wire((i, j) => at(i, j / nu, 0), n, nu);
    for (const u of [0, 1]) sheet((i, j) => at(i, u, V[j]), n, 4, (i, j) => tone(j));
  }
  for (const s of [0, n]) {
    sheet((i, j) => at(s, i / nu, V[j]), nu, 4, (i, j) => tone(j));
    if (!lean) continue;
    for (const v of closed ? [1] : [0, 1]) for (let j = 0; j < nu; j++) out.rim.push(...at(s, j / nu, v), ...at(s, (j + 1) / nu, v));
    for (let j = 0; j < nu; j++) out.rim2.push(...at(s, j / nu, 0.88), ...at(s, (j + 1) / nu, 0.88));
    if (!closed) for (const u of [0, 1]) out.rim.push(...at(s, u, 0), ...at(s, u, 1));
  }
  if (!closed) for (const u of [0, 1]) for (const v of [0, 1]) for (let i = 0; i < n; i++) out.rim.push(...at(i, u, v), ...at(i + 1, u, v));
  return out;
}

function buildPieces() {
  const pieces = [], sec = id => SECTIONS.find(s => s.id === id);
  const add = (c, side, geo) => pieces.push({ ...c, side, geo, sOff: c.leg || sec(c.in).off });   // a shank goes with its own leg
  for (const side of [-1, 1]) {
    for (const c of TRUNK_CUTS) {
      const [x0, x1] = c.x, xs = [x0, ...TRUNK.map(r => r[0]).filter(x => x > x0 + 1e-6 && x < x1 - 1e-6), x1];
      const [a0, a1, b0 = a0, b1 = a1] = c.a, nu = Math.max(3, Math.round(Math.max(a1 - a0, b1 - b0) / 11));
      const at = (i, u, v) => { const t = (xs[i] - x0) / (x1 - x0); return trunkPoint(xs[i], lerp(lerp(a0, b0, t), lerp(a1, b1, t), u), lerp(c.r[0], c.r[1], v), side); };
      const geo = block(at, xs.length - 1, nu, (a0 + a1) / 2 < SPLIT ? UNDER : HIDE, blank());
      if (c.eye) for (const [s, face] of [[0, -1], [xs.length - 1, 1]]) for (const k of [1, 0.68]) {       // the rib-eye muscle on the end faces
        const p = i => { const t = 2 * Math.PI * i / 20, q = at(s, 0.70 + 0.16 * k * Math.cos(t), 0.46 + 0.32 * k * Math.sin(t)); q[0] += face * (k < 1 ? 0.007 : 0.004); return q; };
        const m = at(s, 0.70, 0.46); m[0] += face * (k < 1 ? 0.007 : 0.004);
        for (let i = 0; i < 20; i++) {
          [p(i), p(i + 1), m].forEach(q => { geo.tri.push(...q); geo.col.push(...(k < 1 ? [0.72, 0.17, 0.11] : LEAN[0])); });
          if (k === 1) geo.rim2.push(...p(i), ...p(i + 1));
        }
      }
      add(c, side, geo);
    }
    for (const c of TUBE_CUTS) {
      const [a0, a1] = c.a, closed = a1 - a0 === 360;
      add(c, side, block((i, u, v) => tubePoint(c.tube[i], lerp(a0, a1, u), v, side), c.tube.length - 1, closed ? 12 : Math.max(3, Math.round((a1 - a0) / 26)), closed ? UNDER : HIDE, blank(), { closed }));
    }
  }
  const ghost = (sOff, side, ...tubes) => pieces.push({ ghost: true, sOff, side, geo: tubes.reduce((o, [t, s]) => block((i, u, v) => tubePoint(t[i], u * 360, v, s), t.length - 1, 12, [0, 0, 0], o, { lean: false, closed: true }), blank()) });
  ghost([-1.55, 0, 0.34], 1, [HEAD, 1], [EAR, 1], [EAR, -1], [HORN, 1], [HORN, -1]);
  ghost([2.20, 0, 0.20], 1, [TAIL, 1]);
  for (const s of [-1, 1]) { ghost([-1.00, 0.10, 0], s, [FORE_FOOT, s]); ghost([1.62, 0.10, 0], s, [HIND_FOOT, s]); }
  return pieces;
}

// ---------------------------------------------------------------- the clip: a scan turns the hologram into meat, then it comes
// apart, first into the sections and then into the cuts
const CLIP = {
  scan: track([[1, -3.6], [14, -3.6], [80, 2.5], [END, 2.5]]),
  apart: track([[1, 0], [92, 0], [128, 1.04], [136, 1], [END, 1]]),
  cuts: track([[1, 0], [132, 0], [170, 1.06], [180, 1], [END, 1]]),
  rim: track([[1, 0.9], [78, 0.9], [88, 2.1], [110, 0.85], [END, 0.85]]),
  yaw: track([[1, -0.30], [88, 0.10], [END, 0.42]]),
  marks: track([[1, 0], [168, 0], [186, 1], [END, 1]]),
};
export const COW_CLIP_S = (END - 1) / FPS;

// ---------------------------------------------------------------- the viewer
export function createCow(container, opts = {}) {
  const o = Object.assign({ autoRotate: true, play: true, quality: 'high', labels: true, onSelect: null, onFocus: null }, opts);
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
  const looks = Object.fromEntries(CUTS.map(({ id }) => {
    const wire = keep(new THREE.LineBasicMaterial({ clippingPlanes: [done], opacity: 0.3, ...glow }));
    return [id, { k: 0, dim: 1, wire, fill: keep(new THREE.MeshLambertMaterial({ vertexColors: true, flatShading: true, clippingPlanes: [done], ...back })), rim: fatMat(WHITE, 1, 2, { clippingPlanes: [done] }), seam: keep(new THREE.LineBasicMaterial({ clippingPlanes: [done], opacity: 0.5, transparent: true })) }];
  }));

  const targets = [], pieces = buildPieces().map(p => {
    const g = new THREE.Group(), geo = buffer(p.geo.tri), seg = buffer(p.geo.seg), look = looks[p.id];
    root.add(g);
    const box = new THREE.Box3().setFromBufferAttribute(geo.getAttribute('position'));
    if (p.ghost) { g.add(new THREE.Mesh(geo, ghostFill), new THREE.LineSegments(seg, ghostWire)); return { ...p, off: [0, 0, 0], g, box, holo: [] }; }
    buffer(p.geo.col, 'color', geo); geo.computeVertexNormals();
    const solid = new THREE.Mesh(geo, look.fill), holo = [new THREE.Mesh(geo, holoFill), new THREE.LineSegments(seg, holoWire)];
    solid.userData = { id: p.id, near: p.side < 0 }; targets.push(solid);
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
  const marksG = new THREE.Group(), lo = [-4.95, -1.25, 0], hi = [4.35, 1.25, 3.3], mk = [];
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
  const label = (id, name, up, of, onClick) => {
    const b = document.createElement('button'), line = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    b.type = 'button'; b.textContent = name; b.dataset.id = id; b.setAttribute('aria-pressed', 'false');
    line.setAttribute('fill', 'none'); line.setAttribute('opacity', '0.75');
    b.addEventListener('click', onClick);
    b.addEventListener('pointerenter', e => { if (e.pointerType === 'mouse') S.hover = of.map(p => p.id); });
    b.addEventListener('pointerleave', () => { S.hover = null; });
    svg.append(line); layer.append(b);
    return { id, of, b, line, up };
  };
  // the near side of the animal carries the names: every cut, or only the sections where a small view shows the whole animal
  const near = pieces.filter(p => !p.ghost && p.side < 0);
  const cutLabels = !o.labels ? [] : near.map(p => ({ ...label(p.id, p.name, !!p.up, [p], () => select(S.sel === p.id ? null : p.id)), section: p.in }));
  const sectionLabels = !o.labels ? [] : SECTIONS.map(s => label(s.id, s.name, s.off[2] > 0, near.filter(p => p.in === s.id), () => focus(s.id)));
  sectionLabels.forEach(l => { delete l.b.dataset.id; l.b.dataset.section = l.id; });
  container.appendChild(layer);

  // ---- state
  const S = { apart: 0, cuts: 0, want: 0, focus: null, cam: null, clip: null, hold: null, sel: null, hover: null, yaw: 0.5, spin: 0, W: 1, H: 1, reduced: false, until: 0 };
  const mq = window.matchMedia?.('(prefers-reduced-motion: reduce)');
  const readMotion = () => { S.reduced = !!mq?.matches || document.documentElement.getAttribute('data-motion') === 'reduce'; if (S.reduced && S.clip != null) finish(); };
  function finish() { S.clip = S.hold = null; S.apart = S.cuts = S.want; S.yaw = CLIP.yaw(END); S.spin = 0; }
  // id: a cut, or null
  function select(id) {
    const cut = CUTS.find(c => c.id === id);
    S.sel = cut ? id : null;
    if (cut) { if (S.clip != null) finish(); setApart(true); if (S.focus && S.focus !== cut.section) S.focus = cut.section; }
    cutLabels.forEach(l => l.b.setAttribute('aria-pressed', String(l.id === S.sel)));
    o.onSelect?.(S.sel, cut ? cut.section : null);
  }
  // id: a section to move in on, or null for the whole animal
  function focus(id) {
    S.focus = SECTIONS.some(s => s.id === id) ? id : null; S.hover = null;
    if (S.focus) { if (S.clip != null) finish(); setApart(true); }
    if (S.sel && CUTS.find(c => c.id === S.sel).section !== S.focus) select(null);
    o.onFocus?.(S.focus);
  }
  function setApart(v) { S.want = v ? 1 : 0; if (S.clip != null) finish(); if (S.reduced) S.apart = S.cuts = S.want; if (!v) { if (S.sel) select(null); if (S.focus) focus(null); } }
  function play() { select(null); focus(null); S.want = 1; if (S.reduced) finish(); else { S.clip = 1; S.hold = null; S.spin = 0; } }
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
      if (f >= END) { finish(); f = END; } else { S.apart = CLIP.apart(f); S.cuts = CLIP.cuts(f); }
    } else {
      const go = (x, to) => { const d = to - x, step = Math.sign(d) * Math.max(0.004, Math.abs(d) * 4.5 * dt); return Math.abs(step) >= Math.abs(d) ? to : x + step; };
      // apart: sections first, then cuts; back together the other way round
      if (S.want ? true : S.cuts < 0.15) S.apart = go(S.apart, S.want);
      if (S.want ? S.apart > 0.85 : true) S.cuts = go(S.cuts, S.want);
    }
    const clip = S.clip != null, e = S.apart, lit = S.hover || (S.sel ? [S.sel] : []), sway = S.focus ? 0.16 : 0.30;
    if (o.autoRotate && !clip && !S.reduced && !drag && !lit.length && performance.now() > S.until) S.spin += dt;
    stage.rotation.y = (clip ? CLIP.yaw(f) : S.yaw) + sway * Math.sin(S.spin * 0.35);          // sways: the labels stay readable

    for (const { id, section } of CUTS) {
      const l = looks[id], off = (S.sel && S.sel !== id) || (S.focus && S.focus !== section);
      const t = S.reduced ? 1 : Math.min(1, dt * 9);
      l.k += ((lit.includes(id) ? 1 : 0) - l.k) * t; l.dim += ((off ? 0.3 : 1) - l.dim) * t;
      l.fill.color.setScalar(l.dim * (1 + 0.35 * l.k));
      setC(l.wire, mix(WHITE, AMBER, l.k), l.dim * (1 + l.k)); l.wire.opacity = 0.2 + 0.4 * l.k;
      setC(l.rim, mix(WHITE, AMBER, l.k), l.dim * (CLIP.rim(f) + 1.4 * l.k));
      setC(l.seam, WHITE, l.dim * (1 + l.k));
    }
    for (const p of pieces) {
      const c = S.cuts * (1 + (p.ghost ? 0 : 0.25 * looks[p.id].k));
      p.g.position.set(p.sOff[0] * e + p.off[0] * c, p.side * (p.sOff[1] * e + p.off[1] * c), p.sOff[2] * e + p.off[2] * c);
      p.holo.forEach(h => { h.visible = clip && f < 82; });
    }
    ghostWire.opacity = 0.5 - 0.22 * e;
    const at = CLIP.scan(f);
    scanG.visible = clip && at > -3.55 && at < 2.45; scanG.position.x = at;
    const m = clip ? CLIP.marks(f) : S.cuts;
    marksG.visible = m > 0.01 && !S.focus; marksG.position.z = 1.5 * (1 - m); marksG.scale.setScalar(Math.max(0.001, m));

    // wide enough for the pieces at any angle of the sway, and room above and below for the names
    const tan = Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)), el = 0.27;
    const lanes = o.labels ? 0.34 * S.cuts * (S.W < 700 ? 1 : 2) : 0;
    const half = 3.15 + 1.45 * e + 0.25 * S.cuts, high = 1.65 + 0.35 * e + lanes;
    let goal = [-0.38, 1.38 + 0.12 * e, 0, Math.max(half / (tan * camera.aspect), high / tan) + 1.1];
    if (S.focus) {
      const b = new THREE.Box3();
      near.filter(p => p.in === S.focus).forEach(p => b.union(p.box.clone().translate(v.set(p.sOff[0] + p.off[0], -p.sOff[1] - p.off[1], p.sOff[2] + p.off[2]))));
      const size = b.getSize(new THREE.Vector3()), mid = b.getCenter(new THREE.Vector3());
      mid.set(mid.x, mid.z, -mid.y).applyAxisAngle(new THREE.Vector3(0, 1, 0), stage.rotation.y);
      goal = [mid.x, mid.y, mid.z, Math.max((size.x / 2 + 0.35) / (tan * camera.aspect), (size.z / 2 + 0.55) / tan) + size.y / 2];
    }
    S.cam = !S.cam || clip || S.reduced ? goal : mix(S.cam, goal, Math.min(1, dt * 5));
    const [tx, ty, tz, dist] = S.cam;
    camera.position.set(tx, ty + dist * Math.sin(el), tz + dist * Math.cos(el));
    camera.lookAt(tx, ty, tz);
    camera.updateMatrixWorld(); stage.updateMatrixWorld(true);
    nx.set(1, 0, 0).transformDirection(root.matrixWorld);
    v.set(clip && f < 82 ? at : 50, 0, 0).applyMatrix4(root.matrixWorld);
    todo.setFromNormalAndCoplanarPoint(nx, v); done.copy(todo).negate();

    placeLabels(clip ? CLIP.marks(f) : S.cuts);
    if (composer) composer.render(); else renderer.render(scene, camera);
  }
  const px = (p, x, y, z) => { v.set(x, y, z).applyMatrix4(p.g.matrixWorld).project(camera); return [(v.x + 1) / 2 * S.W, (1 - v.y) / 2 * S.H]; };
  // The upper cuts are named in rows above the animal and the lower ones below it, spread so that no two names overlap.
  function placeLabels(show) {
    layer.style.visibility = show > 0.6 ? 'visible' : 'hidden'; layer.style.opacity = Math.max(0, (show - 0.6) / 0.4);
    const bySection = !S.focus && S.W < 700;
    const live = bySection ? sectionLabels : cutLabels.filter(l => !S.focus || l.section === S.focus);
    for (const l of [...cutLabels, ...sectionLabels]) { const d = live.includes(l) ? '' : 'none'; if (l.b.style.display !== d) l.b.style.display = l.line.style.display = d; }
    if (show <= 0.6 || !live.length) return;
    // on the screen: the highest and the lowest point of the pieces on show
    let hiY = Infinity, loY = -Infinity;
    for (const l of live) for (const p of l.of) for (const z of [p.box.min.z, p.box.max.z]) { const y = px(p, (p.box.min.x + p.box.max.x) / 2, p.box.min.y, z)[1]; hiY = Math.min(hiY, y); loY = Math.max(loY, y); }
    for (const up of [true, false]) {
      const row = live.filter(l => l.up === up).map(l => {
        const ps = (l.id === 'shank' ? l.of.slice(0, 1) : l.of).map(p => { const c = p.box.getCenter(new THREE.Vector3()); return px(p, c.x, c.y, c.z); });
        return { l, x: ps.reduce((s, p) => s + p[0], 0) / ps.length, y: ps.reduce((s, p) => s + p[1], 0) / ps.length, w: (l.w ||= l.b.offsetWidth) + 8, h: l.b.offsetHeight };
      }).sort((a, b) => a.x - b.x);
      if (!row.length) continue;
      const lanes = Math.ceil(row.reduce((s, r) => s + r.w, 0) / (S.W * 0.86)), step = row[0].h + 5, room = row[0].h / 2 + 5 + (lanes - 1) * step, gap = 26;
      const lineY = up ? Math.max(room, hiY - gap) : Math.min(S.H - room, loY + gap);
      for (let lane = 0; lane < lanes; lane++) {
        const rs = row.filter((_, i) => i % lanes === lane);
        let edge = 4;
        rs.forEach(r => { r.cx = Math.max(edge + r.w / 2, r.x); edge = r.cx + r.w / 2; });
        edge = S.W - 4;
        [...rs].reverse().forEach(r => { r.cx = Math.min(edge - r.w / 2, r.cx); edge = r.cx - r.w / 2; });
        rs.forEach(r => { r.cy = lineY + (up ? -1 : 1) * lane * step; });
      }
      for (const { l, x, y, cx, cy, h } of row) {
        l.b.style.transform = `translate(${cx.toFixed(1)}px,${cy.toFixed(1)}px) translate(-50%,-50%)`;
        l.line.setAttribute('d', `M${cx.toFixed(1)} ${(cy + (up ? h : -h) / 2).toFixed(1)}L${x.toFixed(1)} ${y.toFixed(1)}m-2 0a2 2 0 1 0 4 0a2 2 0 1 0 -4 0`);
        l.line.setAttribute('stroke', S.sel === l.id ? '#ffb02e' : '#26ffe6');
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
    if (!drag) { if (ev.pointerType === 'mouse' && S.clip == null) { const id = pick(ev); S.hover = id && [id]; canvas.style.cursor = S.hover ? 'pointer' : 'grab'; } return; }
    if (Math.abs(ev.clientX - drag.x) > 6) { drag.moved = true; S.hover = null; if (S.clip != null) { finish(); drag.yaw = S.yaw; } }
    if (drag.moved) S.yaw = drag.yaw + (ev.clientX - drag.x) / Math.max(200, S.W) * 4;
  };
  const onUp = ev => {
    if (!drag) return;
    const d = drag; drag = null;
    if (d.moved) S.until = performance.now() + 8000;
    else if (ev.type === 'pointerup') { if (S.clip != null) finish(); else { const id = pick(ev); if (id && !S.focus && S.W < 700) focus(CUTS.find(c => c.id === id).section); else select(id === S.sel ? null : id); } }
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
    sections: SECTIONS, cuts: CUTS, play, seek, select, focus, setApart,
    get state() { return { apart: Math.min(S.apart, S.cuts), focus: S.focus, want: S.want, playing: S.clip != null, selected: S.sel }; },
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
