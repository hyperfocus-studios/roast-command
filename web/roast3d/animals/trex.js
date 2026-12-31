// T. rex: a joke. A bird's cuts on the largest bird relative that comes to mind. Data for cuts3d.js, see "Cuts in 3D" in README.md.
// Section ids are the ones the Cuts page spike (#576) gives every bird. No butcher has checked any of it, so there is no source.
import { along, part, spike, ball } from './shape.js';

const WHITE = [[0.80, 0.42, 0.31], [0.72, 0.32, 0.23], [0.64, 0.25, 0.18], [0.54, 0.19, 0.14]], DARK = [[0.66, 0.17, 0.11], [0.56, 0.11, 0.07], [0.46, 0.07, 0.05], [0.38, 0.05, 0.04]];
const TRUNK = [
  [-1.20, 2.68, 1.98, 0.30], [-1.02, 2.72, 1.78, 0.42], [-0.74, 2.74, 1.60, 0.52], [-0.36, 2.74, 1.50, 0.58], [0.06, 2.72, 1.52, 0.57], [0.46, 2.68, 1.62, 0.52], [0.84, 2.62, 1.78, 0.43], [1.14, 2.56, 1.90, 0.34],
];
const NECK = along([[-1.68, 0, 2.98, 0.27, 0.22], [-1.44, 0, 2.72, 0.31, 0.26], [-1.16, 0, 2.38, 0.35, 0.30]]);
const TAIL = along([[1.14, 0, 2.23, 0.33, 0.34], [1.60, 0, 2.17, 0.27, 0.26], [2.14, 0, 2.16, 0.195, 0.18], [2.72, 0, 2.22, 0.125, 0.11], [3.24, 0, 2.32, 0.065, 0.06], [3.60, 0, 2.42, 0.012, 0.012]]);
const LEG = along([[0.40, 0.36, 2.40, 0.36, 0.20], [0.24, 0.48, 2.08, 0.50, 0.30], [0.02, 0.52, 1.74, 0.42, 0.28], [-0.18, 0.52, 1.44, 0.26, 0.20], [0.02, 0.51, 1.16, 0.27, 0.20], [0.26, 0.50, 0.86, 0.17, 0.14], [0.42, 0.50, 0.64, 0.105, 0.095]]);
// the wing that made it famous
const ARM = along([[-0.98, 0.38, 2.02, 0.085, 0.07], [-0.96, 0.45, 1.88, 0.085, 0.07], [-0.95, 0.48, 1.74, 0.05, 0.05], [-1.06, 0.48, 1.68, 0.05, 0.045], [-1.18, 0.47, 1.65, 0.035, 0.035], [-1.25, 0.47, 1.61, 0.035, 0.035], [-1.31, 0.47, 1.55, 0.01, 0.01]]);
// what is in no cut
const SKULL = along([[-1.62, 0, 3.10, 0.24, 0.24], [-1.80, 0, 3.24, 0.31, 0.31], [-2.06, 0, 3.26, 0.29, 0.30], [-2.36, 0, 3.20, 0.24, 0.23], [-2.68, 0, 3.13, 0.20, 0.19], [-2.90, 0, 3.08, 0.14, 0.14], [-2.98, 0, 3.05, 0.04, 0.05]]);
const JAW = along([[-1.68, 0, 2.90, 0.13, 0.22], [-1.94, 0, 2.77, 0.13, 0.24], [-2.28, 0, 2.66, 0.10, 0.19], [-2.62, 0, 2.58, 0.085, 0.15], [-2.80, 0, 2.55, 0.03, 0.06]]);
const TEETH = [-2.10, -2.24, -2.38, -2.52, -2.66, -2.80].flatMap((x, i) => { const y = 0.21 - 0.02 * i, z = 3.02 - 0.012 * i; return [[spike([x, y, z], [x + 0.02, y, z - 0.15], 0.04, 0.03)], [spike([x, -y, z], [x + 0.02, -y, z - 0.15], 0.04, 0.03)]]; })
  .concat([-2.16, -2.30, -2.44, -2.58].flatMap((x, i) => { const y = 0.16 - 0.015 * i, z = 2.76 - 0.035 * i; return [[spike([x, y, z], [x, y, z + 0.11], 0.035, 0.025)], [spike([x, -y, z], [x, -y, z + 0.11], 0.035, 0.025)]]; }));
const EYE = ball(-1.98, 0.25, 3.44, 0.08);
const LOWER = along([[0.42, 0.50, 0.64, 0.105, 0.095], [0.34, 0.50, 0.42, 0.09, 0.085], [0.20, 0.50, 0.14, 0.12, 0.11]]);
const toe = (dx, dy) => [along([[0.20, 0.50, 0.12, 0.10, 0.10], [0.20 + dx * 0.55, 0.50 + dy * 0.55, 0.09, 0.08, 0.075], [0.20 + dx * 0.85, 0.50 + dy * 0.85, 0.07, 0.055, 0.05], [0.20 + dx, 0.50 + dy, 0.015, 0.01, 0.01]])];

export const TREX = {
  id: 'trex', name: 'T. rex', trunk: TRUNK, split: 0, skin: [[0.36, 0.135, 0.045], [0.36, 0.135, 0.045]],
  sections: [
    { id: 'bird-breast', name: 'Breast', off: [-0.62, 0.10, -0.12], up: false },
    { id: 'bird-body', name: 'Body', off: [0.10, 0, 0.66] },
    { id: 'bird-wing', name: 'Wing', off: [-0.98, 0.46, 0.02], up: false },
    { id: 'bird-thigh', name: 'Thigh', off: [0.62, 0.46, 0.08] },
    { id: 'bird-drumstick', name: 'Drumstick', off: [0.62, 0.46, -0.04], up: false },
  ],
  cuts: [
    { id: 'neck', name: 'Neck', in: 'bird-body', tube: NECK, mid: true, tones: DARK, off: [-0.60, 0, 0.02], up: true },
    { id: 'back', name: 'Back', in: 'bird-body', x: [-1.20, 1.14], a: [26, 90], r: [0.6, 1], more: [{ x: [0.46, 1.14], a: [-90, 26], r: [0.5, 1] }], tones: DARK, off: [0.02, 0.04, 0.14], up: true },
    { id: 'parsons-nose', name: "Parson's nose", in: 'bird-body', tube: TAIL, mid: true, tones: DARK, off: [0.60, 0, -0.18], up: true },
    { id: 'wishbone', name: 'Wishbone', in: 'bird-breast', x: [-1.20, -0.98], a: [-90, 26], r: [0.2, 1], tones: WHITE, off: [-0.30, 0.02, 0.10], up: true },
    { id: 'breast', name: 'Breast', in: 'bird-breast', x: [-0.98, 0.46], a: [-90, 26], r: [0.55, 1], tones: WHITE, off: [0, 0.08, 0] },
    { id: 'tender', name: 'Tender', in: 'bird-breast', x: [-0.72, 0.26], a: [-80, -60, -66, -20], r: [0.24, 0.5], tones: WHITE, off: [0.06, 0.40, -0.62] },
    { id: 'drumette', name: 'Drumette', in: 'bird-wing', tube: part(ARM, 0, 2), tones: WHITE, off: [0.08, 0.10, -0.12] },
    { id: 'flat', name: 'Flat', in: 'bird-wing', tube: part(ARM, 2, 4), tones: WHITE, off: [-0.10, 0.10, -0.20] },
    { id: 'wing-tip', name: 'Wing tip', in: 'bird-wing', tube: part(ARM, 4, 6), tones: WHITE, off: [-0.30, 0.10, -0.26] },
    { id: 'thigh', name: 'Thigh', in: 'bird-thigh', tube: part(LEG, 0, 3), tones: DARK, off: [0.14, 0.06, 0.02], up: true },
    { id: 'drumstick', name: 'Drumstick', in: 'bird-drumstick', tube: part(LEG, 3, 6), tones: DARK, off: [0.14, 0.06, -0.06] },
  ],
  ghosts: [
    { off: [-0.86, 0, 0.92], tubes: [[SKULL], [JAW], ...TEETH, [EYE], [EYE, -1]] },
    { off: [0.80, 0.54, 0], both: true, tubes: [[LOWER], toe(-0.62, 0), toe(-0.48, 0.32), toe(-0.48, -0.32), toe(0.26, 0)] },
  ],
  view: { at: [0.22, 1.78], rise: 0.30, half: [3.25, 0.95], high: [1.85, 0.45], over: true, scan: [-3.2, 3.8], sheet: [1.0, 3.8], marks: [[-4.2, -1.5, 0], [4.7, 1.5, 4.7]] },
};
