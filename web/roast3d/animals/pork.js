// The pig: sections and cuts of pork. Data for cuts3d.js, see "Cuts in 3D" in README.md.
// Section ids are the ones of the Cuts page spike (#576). Its pork-whole is the whole pig, so no piece has it.
// Cut places: the National Pork Board chart (butt over picnic, loin over side, leg) and USDA IMPS 400 for what bounds each cut.
const EYE = [0.80, 0.34, 0.27], SPLIT = 14;
const TRUNK = [
  [-2.05, 1.74, 1.00, 0.36], [-1.84, 1.82, 0.80, 0.45], [-1.55, 1.89, 0.66, 0.53], [-1.15, 1.94, 0.57, 0.58], [-0.80, 1.98, 0.53, 0.61],
  [-0.40, 2.01, 0.50, 0.63], [0, 2.02, 0.49, 0.64], [0.40, 2.01, 0.50, 0.63], [0.80, 1.98, 0.56, 0.62], [1.15, 1.93, 0.66, 0.60],
  [1.45, 1.84, 0.80, 0.55], [1.70, 1.69, 0.95, 0.46], [1.88, 1.48, 1.12, 0.29],
];
const FORE = [[-1.44, 0.33, 0.92, 0.29, 0.19, 0], [-1.43, 0.33, 0.70, 0.23, 0.17, 0], [-1.42, 0.33, 0.52, 0.165, 0.135, 0]];
const FORE_HOCK = [[-1.42, 0.33, 0.52, 0.165, 0.135, 0], [-1.42, 0.33, 0.40, 0.135, 0.115, 0], [-1.42, 0.33, 0.27, 0.105, 0.095, 0]];
const FORE_TROTTER = [[-1.42, 0.33, 0.27, 0.105, 0.095, 0], [-1.43, 0.33, 0.15, 0.085, 0.08, 0], [-1.45, 0.33, 0.08, 0.11, 0.095, 0], [-1.49, 0.33, 0, 0.13, 0.10, 0]];
const HAM = [[1.36, 0.30, 1.62, 0.37, 0.24, 0], [1.36, 0.32, 1.38, 0.41, 0.285, 0], [1.38, 0.33, 1.12, 0.41, 0.28, 0], [1.43, 0.33, 0.88, 0.33, 0.235, 0], [1.50, 0.33, 0.66, 0.23, 0.175, 0]];
const HAM_HOCK = [[1.50, 0.33, 0.66, 0.23, 0.175, 0], [1.56, 0.33, 0.52, 0.165, 0.135, 0], [1.60, 0.33, 0.38, 0.125, 0.105, 0]];
const HIND_TROTTER = [[1.60, 0.33, 0.38, 0.125, 0.105, 0], [1.58, 0.33, 0.24, 0.09, 0.085, 0], [1.55, 0.33, 0.09, 0.115, 0.095, 0], [1.51, 0.33, 0, 0.135, 0.10, 0]];
const CUTS = [
  { id: 'jowl', name: 'Jowl', in: 'pork-shoulder', x: [-2.05, -1.72], a: [-90, 12], r: [0.25, 1], off: [-0.30, 0.04, -0.16] },
  { id: 'boston-butt', name: 'Boston butt', in: 'pork-shoulder', x: [-2.05, -1.15], a: [14, 90], r: [0.22, 1], off: [-0.08, 0.02, 0.30], up: true },
  { id: 'picnic', name: 'Picnic shoulder', in: 'pork-shoulder', x: [-1.72, -1.15], a: [-90, 14], r: [0.3, 1], more: [{ tube: FORE }], off: [-0.02, 0.14, -0.08] },
  { id: 'fore-hock', name: 'Shoulder hock', in: 'pork-shoulder', tube: FORE_HOCK, off: [-0.02, 0.14, -0.20] },
  { id: 'front-trotter', name: 'Front trotter', in: 'pork-shoulder', tube: FORE_TROTTER, off: [-0.02, 0.14, -0.32] },
  { id: 'country-ribs', name: 'Country-style ribs', in: 'pork-rib', x: [-1.15, -0.80], a: [24, 90], r: [0.45, 1], off: [-0.12, 0.04, 0.16], up: true },
  { id: 'rib-roast', name: 'Rib roast', in: 'pork-rib', x: [-0.80, 0.02], a: [24, 90], r: [0.54, 1], off: [0, 0.06, 0.20], up: true, eye: EYE },
  { id: 'back-ribs', name: 'Baby back ribs', in: 'pork-rib', x: [-0.80, 0.02], a: [14, 76], r: [0.40, 0.51], off: [0, 0.16, -0.18], up: true },
  { id: 'loin-roast', name: 'Loin roast', in: 'pork-loin', x: [0.02, 0.72], a: [24, 90], r: [0.54, 1], off: [0, 0.06, 0.20], up: true, eye: EYE },
  { id: 'tenderloin', name: 'Tenderloin', in: 'pork-loin', x: [0.06, 1.00], a: [54, 62, 26, 80], r: [0.24, 0.5], off: [0, 0.24, -0.28], up: true },
  { id: 'sirloin-roast', name: 'Sirloin roast', in: 'pork-loin', x: [0.72, 1.08], a: [24, 90], r: [0.5, 1], off: [0.12, 0.06, 0.16], up: true },
  // IMPS 416A: St. Louis ribs are the spare ribs without the strip along the breastbone, so the strip is the spare ribs' own piece
  { id: 'st-louis-ribs', name: 'St. Louis ribs', in: 'pork-belly', x: [-1.15, 0.36], a: [-28, 20, -18, 20], r: [0.66, 0.79], off: [-0.06, 0.06, 0.36] },
  { id: 'spare-ribs', name: 'Spare ribs', in: 'pork-belly', x: [-1.15, 0.36], a: [-58, -28, -58, -18], r: [0.66, 0.79], also: ['st-louis-ribs'], off: [-0.06, 0.16, 0.30] },
  { id: 'belly', name: 'Belly', in: 'pork-belly', x: [-1.15, 1.08], a: [-90, 22], r: [0.81, 1], off: [0, 0.30, -0.30] },
  // the leg's three muscles, taken apart at the seams (IMPS 402G); the outside one carries the top of the rump
  { id: 'inside-ham', name: 'Inside ham', in: 'pork-leg', tube: HAM, a: [240, 340], off: [0.46, -0.06, -0.10] },
  { id: 'outside-ham', name: 'Outside ham', in: 'pork-leg', tube: HAM, a: [-20, 122], more: [{ x: [1.08, 1.88], a: [20, 90], r: [0.15, 1] }], off: [0.06, 0.16, 0.16], up: true },
  { id: 'ham-tip', name: 'Ham tip', in: 'pork-leg', tube: HAM, a: [122, 240], off: [-0.20, 0.08, -0.06] },
  { id: 'ham-hock', name: 'Ham hock', in: 'pork-leg', tube: HAM_HOCK, off: [0.04, 0.08, -0.22] },
  { id: 'hind-trotter', name: 'Hind trotter', in: 'pork-leg', tube: HIND_TROTTER, off: [0.04, 0.08, -0.34] },
];
// what is in no cut
const HEAD = [[-2.05, 0, 1.37, 0.37, 0.35, 1.57], [-2.22, 0, 1.40, 0.36, 0.34, 1.66], [-2.38, 0, 1.37, 0.35, 0.32, 1.78], [-2.53, 0, 1.27, 0.29, 0.255, 1.92],
  [-2.70, 0, 1.17, 0.185, 0.165, 1.95], [-2.84, 0, 1.10, 0.145, 0.135, 1.90], [-2.90, 0, 1.08, 0.16, 0.15, 1.88], [-2.94, 0, 1.065, 0.15, 0.14, 1.88]];
// broad ears that lean forward over the eyes
const EAR = [{ c: [-2.24, 0.19, 1.68], p: [0.10, -0.03, 0.03], q: [0.02, 0.13, -0.05] }, { c: [-2.31, 0.25, 1.80], p: [0.035, 0, 0.03], q: [0.03, 0.165, -0.06] },
  { c: [-2.42, 0.31, 1.84], p: [0.012, 0, 0.03], q: [0.02, 0.125, -0.05] }, { c: [-2.58, 0.36, 1.76], p: [0.004, 0, 0.008], q: [0, 0.015, -0.005] }];
// a curl: one turn and a half, seen from the side
const TAIL = Array.from({ length: 16 }, (_, i) => { const t = i / 15, a = 0.4 + t * 3 * Math.PI, r = 0.11 * (1 - 0.35 * t); return [1.90 + 0.10 * t + 0.10 + r * Math.sin(a - 1.4), 0.10 * t - 0.03, 1.56 + r * Math.cos(a - 1.4) + 0.03 * t, 0.036 * (1 - 0.7 * t), 0.036 * (1 - 0.7 * t), Math.PI / 2 - a + 1.4]; });

export const PORK = {
  id: 'pork', name: 'Pork', trunk: TRUNK, split: SPLIT, skin: [[0.56, 0.215, 0.165], [0.50, 0.15, 0.115]],
  tones: [[0.74, 0.27, 0.21], [0.62, 0.17, 0.13], [0.52, 0.11, 0.085], [0.42, 0.08, 0.065]],
  sections: [
    { id: 'pork-shoulder', name: 'Shoulder', off: [-0.90, 0.10, 0.10] },
    { id: 'pork-rib', name: 'Rib', off: [-0.32, 0.10, 0.46] },
    { id: 'pork-loin', name: 'Loin', off: [0.36, 0.10, 0.46] },
    { id: 'pork-belly', name: 'Belly', off: [0.02, 0.10, -0.18] },
    { id: 'pork-leg', name: 'Leg', off: [1.14, 0.12, 0.12] },
  ],
  cuts: CUTS,
  ghosts: [{ off: [-1.45, 0, 0.12], tubes: [[HEAD], [EAR], [EAR, -1]] }, { off: [1.62, 0, 0.30], tubes: [[TAIL]] }],
  view: { at: [-0.35, 1.14], half: [2.95, 1.30], high: [1.45, 0.45], scan: [-3.2, 2.5], sheet: [0.95, 2.35], marks: [[-4.6, -1.25, 0], [3.8, 1.25, 3.0]] },
};
