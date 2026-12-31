// The frog: sections and cuts. A novelty animal: no profile. Data for cuts3d.js, see "Cuts in 3D" in README.md.
// Section ids are the ones of the Cuts page spike (#576). There is no formal standard for its cuts: these follow kitchen use, where the
// legs are the meat and some are sold with the back still on ("saddle on").
import { along, part, ball } from './shape.js';

const BODY = along([[-0.86, 0, 1.30, 0.40, 0.56], [-0.56, 0, 1.24, 0.47, 0.66], [-0.20, 0, 1.10, 0.50, 0.70], [0.20, 0, 0.90, 0.46, 0.64], [0.58, 0, 0.68, 0.34, 0.48], [0.88, 0, 0.50, 0.17, 0.24], [1.00, 0, 0.44, 0.04, 0.06]]);
const FRONT = along([[-0.56, 0.52, 1.02, 0.17, 0.14], [-0.42, 0.74, 0.80, 0.15, 0.13], [-0.36, 0.84, 0.54, 0.115, 0.105], [-0.52, 0.86, 0.30, 0.095, 0.09], [-0.70, 0.86, 0.12, 0.06, 0.06]]);
const THIGH = along([[0.72, 0.28, 0.66, 0.20, 0.17], [0.50, 0.55, 0.74, 0.29, 0.24], [0.18, 0.80, 0.82, 0.29, 0.24], [-0.12, 0.95, 0.86, 0.19, 0.17], [-0.26, 1.00, 0.84, 0.10, 0.10]]);
const CALF = along([[-0.26, 1.02, 0.80, 0.09, 0.09], [-0.06, 1.05, 0.62, 0.17, 0.15], [0.24, 1.06, 0.46, 0.20, 0.17], [0.58, 1.04, 0.30, 0.13, 0.12], [0.88, 1.00, 0.18, 0.07, 0.07]]);
// what is in no cut
const HEAD = along([[-0.86, 0, 1.30, 0.40, 0.56], [-1.12, 0, 1.33, 0.35, 0.55], [-1.40, 0, 1.31, 0.26, 0.46], [-1.62, 0, 1.26, 0.16, 0.30], [-1.72, 0, 1.23, 0.03, 0.08]]);
const UNDER = along([[-0.86, 0, 1.12, 0.21, 0.50], [-0.56, 0, 0.98, 0.20, 0.61], [-0.20, 0, 0.82, 0.22, 0.65], [0.20, 0, 0.63, 0.19, 0.59], [0.56, 0, 0.49, 0.13, 0.42], [0.82, 0, 0.42, 0.04, 0.12]]);
const toes = (x, y, z, list, r) => list.map(([dx, dy]) => [along([[x, y, z, r, r], [x + dx * 0.55, y + dy * 0.55, 0.045, r * 0.6, r * 0.7], [x + dx, y + dy, 0.045, r * 0.75, r * 0.95], [x + dx * 1.08, y + dy * 1.08, 0.03, 0.01, 0.01]])]);
const HAND = toes(-0.70, 0.86, 0.12, [[-0.34, -0.16], [-0.38, 0.04], [-0.28, 0.22], [-0.10, 0.30]], 0.055);
const HEEL = [along([[0.88, 1.00, 0.18, 0.07, 0.07], [0.80, 1.05, 0.09, 0.075, 0.08], [0.50, 1.12, 0.07, 0.06, 0.08], [0.24, 1.17, 0.07, 0.055, 0.085]])];
const FOOT = [HEEL, ...toes(0.24, 1.17, 0.07, [[-0.52, -0.06], [-0.62, 0.10], [-0.56, 0.27], [-0.38, 0.38]], 0.05)];

export const FROG = {
  id: 'frog', name: 'Frog', trunk: [], split: 0, skin: [[0.13, 0.31, 0.06], [0.17, 0.37, 0.08]],
  tones: [[0.80, 0.47, 0.38], [0.72, 0.37, 0.29], [0.63, 0.29, 0.23], [0.54, 0.22, 0.17]],
  sections: [
    { id: 'frog-body', name: 'Body', off: [-0.10, 0, 0.62] },
    { id: 'frog-leg', name: 'Legs', off: [0.44, 0.46, 0], up: false },
  ],
  cuts: [
    { id: 'back', name: 'Back', in: 'frog-body', tube: part(BODY, 0, 6), a: [-92, 92], mid: true, off: [0.10, 0, 0.22], up: true },
    { id: 'front-leg', name: 'Front leg', in: 'frog-body', tube: FRONT, off: [-0.30, 0.56, -0.52], up: false },
    { id: 'thigh', name: 'Thigh', in: 'frog-leg', tube: THIGH, off: [0.26, 0.10, 0.36], up: true },
    { id: 'calf', name: 'Calf', in: 'frog-leg', tube: CALF, off: [0.20, 0.30, -0.02] },
  ],
  ghosts: [
    { off: [-0.62, 0, 0.42], tubes: [[HEAD], [ball(-1.10, 0.33, 1.68, 0.20)], [ball(-1.10, 0.33, 1.68, 0.20), -1]] },
    { off: [-0.10, 0, 0.16], tubes: [[UNDER]] },
    { off: [-0.40, 0.56, 0.10], both: true, tubes: HAND },
    { off: [0.64, 0.76, 0], both: true, tubes: FOOT },
  ],
  view: { at: [-0.16, 0.80], rise: 0.30, half: [2.05, 0.75], high: [1.50, 0.30], over: true, scan: [-2.0, 1.3], sheet: [1.7, 2.1], marks: [[-2.9, -2.1, 0], [2.4, 2.1, 2.9]] },
};
