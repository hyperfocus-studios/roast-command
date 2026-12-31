// The lamb: sections and cuts. Data for cuts3d.js, see "Cuts in 3D" in README.md.
// Section ids are the ones of the Cuts page spike (#576). Its lamb-whole is the whole lamb, so no piece has it.
// Cut places: USDA IMPS 200. The rack is ribs 5 to 12, the shoulder in front of it and the loin behind; the sirloin comes off the leg.
const EYE = [0.74, 0.20, 0.15], SPLIT = 12;
const TRUNK = [
  [-1.72, 2.34, 1.80, 0.22], [-1.58, 2.28, 1.52, 0.28], [-1.40, 2.21, 1.24, 0.37], [-1.16, 2.15, 1.01, 0.47], [-0.84, 2.12, 0.88, 0.55],
  [-0.50, 2.11, 0.81, 0.60], [-0.15, 2.10, 0.79, 0.62], [0.20, 2.10, 0.82, 0.615], [0.55, 2.10, 0.90, 0.60], [0.90, 2.09, 1.01, 0.58],
  [1.18, 2.03, 1.13, 0.53], [1.40, 1.92, 1.28, 0.43], [1.56, 1.75, 1.45, 0.26],
];
const ARM = [[-1.10, 0.29, 1.24, 0.25, 0.20, 0], [-1.11, 0.29, 1.08, 0.235, 0.185, 0], [-1.12, 0.29, 0.94, 0.19, 0.15, 0]];
const FORE = [[-1.12, 0.29, 0.94, 0.19, 0.15, 0], [-1.13, 0.29, 0.78, 0.145, 0.115, 0], [-1.13, 0.29, 0.64, 0.105, 0.09, 0], [-1.12, 0.29, 0.52, 0.085, 0.08, 0]];
const LEG = [[1.10, 0.27, 1.80, 0.34, 0.22, 0], [1.10, 0.28, 1.56, 0.36, 0.25, 0], [1.13, 0.29, 1.34, 0.34, 0.235, 0]];
const LEG_LOW = [[1.13, 0.29, 1.34, 0.34, 0.235, 0], [1.18, 0.29, 1.14, 0.265, 0.19, 0], [1.25, 0.29, 0.95, 0.185, 0.14, 0]];
const HIND = [[1.25, 0.29, 0.95, 0.185, 0.14, 0], [1.33, 0.29, 0.78, 0.13, 0.105, 0], [1.38, 0.29, 0.62, 0.095, 0.08, 0]];
const CUTS = [
  { id: 'neck', name: 'Neck', in: 'lamb-shoulder', x: [-1.72, -1.40], a: [-90, 90], r: [0.05, 1], off: [-0.24, 0, 0.12], up: true },
  { id: 'shoulder-roast', name: 'Shoulder roast', in: 'lamb-shoulder', x: [-1.40, -0.84], a: [-24, 90], r: [0.25, 1], more: [{ tube: ARM }], off: [0, 0.04, 0.10], up: true },
  { id: 'rack', name: 'Rack of lamb', in: 'lamb-rack', x: [-0.84, 0.12], a: [16, 90], r: [0.5, 1], off: [0, 0.06, 0.08], up: true, eye: EYE },
  { id: 'loin', name: 'Loin roast', in: 'lamb-loin', x: [0.12, 0.74], a: [16, 90], r: [0.54, 1], off: [0, 0.06, 0.14], up: true, eye: EYE },
  { id: 'tenderloin', name: 'Tenderloin', in: 'lamb-loin', x: [0.16, 0.90], a: [54, 62, 26, 80], r: [0.22, 0.5], off: [0, 0.22, -0.24], up: true },
  { id: 'sirloin', name: 'Sirloin', in: 'lamb-leg', x: [0.74, 1.04], a: [16, 90], r: [0.4, 1], off: [-0.14, 0.02, 0.22], up: true },
  { id: 'leg-butt', name: 'Leg, butt half', in: 'lamb-leg', tube: LEG, more: [{ x: [1.04, 1.56], a: [16, 90], r: [0.12, 1] }], off: [0.10, 0.06, 0.06], up: true },
  { id: 'leg-shank', name: 'Leg, shank half', in: 'lamb-leg', tube: LEG_LOW, off: [0.10, 0.06, -0.10] },
  { id: 'breast', name: 'Breast', in: 'lamb-breast', x: [-1.40, 0.30], a: [-90, -24, -90, -44], r: [0.62, 1], off: [-0.04, 0.02, -0.14] },
  { id: 'riblets', name: 'Riblets', in: 'lamb-breast', x: [-0.84, 0.30], a: [-36, 14, -44, 14], r: [0.68, 1], off: [0, 0.20, 0.08] },
  { id: 'flank', name: 'Flank', in: 'lamb-breast', x: [0.30, 1.00], a: [-90, 14], r: [0.8, 1], off: [0.16, 0.04, -0.04] },
  { id: 'fore-shank', name: 'Fore shank', in: 'lamb-shank', tube: FORE, leg: [-0.72, 0.10, 0], off: [0, 0, -0.14] },
  { id: 'hind-shank', name: 'Hind shank', in: 'lamb-shank', tube: HIND, leg: [1.06, 0.12, 0.04], off: [0.10, 0.04, -0.28] },
];
// what is in no cut
const HEAD = [[-1.72, 0, 2.07, 0.27, 0.22, 1.57], [-1.81, 0, 2.19, 0.25, 0.21, 1.72], [-1.92, 0, 2.27, 0.225, 0.19, 1.95], [-2.05, 0, 2.24, 0.19, 0.16, 2.2],
  [-2.14, 0, 2.15, 0.15, 0.125, 2.35], [-2.21, 0, 2.07, 0.125, 0.105, 2.35], [-2.25, 0, 2.03, 0.085, 0.075, 2.35]];
const EAR = [[-1.88, 0.16, 2.36, 0.05, 0.045, 0], [-1.88, 0.29, 2.37, 0.105, 0.035, 0], [-1.89, 0.42, 2.30, 0.09, 0.03, 0], [-1.90, 0.53, 2.20, 0.01, 0.01, 0]];
const TAIL = [[1.53, 0, 1.70, 0.07, 0.08, 0.5], [1.64, 0, 1.56, 0.065, 0.075, 0.2], [1.69, 0, 1.36, 0.055, 0.065, 0], [1.70, 0, 1.18, 0.02, 0.025, 0]];
const FORE_FOOT = [[-1.12, 0.29, 0.52, 0.085, 0.08, 0], [-1.12, 0.28, 0.36, 0.055, 0.055, 0], [-1.12, 0.28, 0.18, 0.055, 0.055, 0], [-1.13, 0.28, 0.09, 0.08, 0.07, 0], [-1.16, 0.28, 0, 0.10, 0.08, 0]];
const HIND_FOOT = [[1.38, 0.29, 0.62, 0.095, 0.08, 0], [1.37, 0.29, 0.44, 0.06, 0.055, 0], [1.33, 0.29, 0.18, 0.055, 0.055, 0], [1.31, 0.29, 0.09, 0.08, 0.07, 0], [1.28, 0.29, 0, 0.10, 0.08, 0]];

export const LAMB = {
  id: 'lamb', name: 'Lamb', trunk: TRUNK, split: SPLIT, skin: [[0.50, 0.33, 0.235], [0.44, 0.255, 0.175]],
  sections: [
    { id: 'lamb-shoulder', name: 'Shoulder', off: [-0.72, 0.10, 0.22] },
    { id: 'lamb-rack', name: 'Rack', off: [-0.24, 0.10, 0.44] },
    { id: 'lamb-loin', name: 'Loin', off: [0.20, 0.10, 0.44] },
    { id: 'lamb-leg', name: 'Leg', off: [0.98, 0.12, 0.14] },
    { id: 'lamb-breast', name: 'Breast', off: [-0.06, 0.10, -0.16] },
    { id: 'lamb-shank', name: 'Shank', off: [0, 0.10, 0], apart: true },
  ],
  cuts: CUTS,
  ghosts: [
    { off: [-1.18, 0, 0.42], tubes: [[HEAD], [EAR], [EAR, -1]] },
    { off: [1.46, 0, 0.16], tubes: [[TAIL]] },
    { off: [-0.72, 0.10, 0], both: true, tubes: [[FORE_FOOT]] },
    { off: [1.16, 0.16, 0], both: true, tubes: [[HIND_FOOT]] },
  ],
  view: { at: [-0.25, 1.30], half: [2.65, 1.05], high: [1.50, 0.40], scan: [-2.8, 2.0], sheet: [0.85, 2.7], marks: [[-4.0, -1.15, 0], [3.2, 1.15, 3.35]] },
};
