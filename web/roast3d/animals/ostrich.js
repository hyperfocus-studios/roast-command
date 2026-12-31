// The ostrich: sections and cuts. A novelty animal: no profile. Data for cuts3d.js, see "Cuts in 3D" in README.md.
// Section ids are the ones the Cuts page spike (#576) gives every bird. No piece has bird-breast: the breast plate is taken off the carcass
// and has no cut. Cuts: the Canadian Food Inspection Agency's ostrich nomenclature. Its pearl, a very small thigh muscle, is left out.
import { along, part } from './shape.js';

const NECK = along([[-0.80, 0, 2.62, 0.25, 0.20], [-1.02, 0, 2.86, 0.17, 0.15], [-1.12, 0, 3.16, 0.125, 0.115], [-1.12, 0, 3.52, 0.10, 0.095], [-1.13, 0, 3.86, 0.085, 0.08], [-1.20, 0, 4.12, 0.08, 0.075]]);
const THIGH = along([[0.34, 0.40, 2.52, 0.30, 0.16], [0.22, 0.52, 2.26, 0.44, 0.25], [0.04, 0.57, 1.98, 0.42, 0.26], [-0.12, 0.57, 1.74, 0.31, 0.22], [-0.24, 0.56, 1.56, 0.21, 0.17]]);
const SHIN = along([[-0.24, 0.56, 1.56, 0.21, 0.17], [-0.10, 0.55, 1.38, 0.23, 0.18], [0.08, 0.52, 1.17, 0.17, 0.14], [0.24, 0.50, 0.99, 0.095, 0.085]]);
const OYSTER = along([[-0.12, 0.44, 2.44, 0.03, 0.03], [-0.02, 0.47, 2.50, 0.13, 0.07], [0.14, 0.47, 2.58, 0.15, 0.08], [0.28, 0.42, 2.64, 0.03, 0.03]]);
const FAN = along([[0.30, 0.42, 2.40, 0.25, 0.06], [0.18, 0.47, 2.18, 0.30, 0.08], [0.05, 0.50, 1.97, 0.20, 0.08], [-0.06, 0.52, 1.80, 0.07, 0.05]]);
const TENDER = along([[0.10, 0.10, 2.30, 0.03, 0.03], [0.30, 0.12, 2.32, 0.09, 0.07], [0.62, 0.12, 2.34, 0.09, 0.07], [0.92, 0.10, 2.36, 0.03, 0.03]]);
const WING = along([[-0.56, 0.50, 2.58, 0.13, 0.10], [-0.38, 0.60, 2.50, 0.13, 0.09], [-0.18, 0.66, 2.42, 0.09, 0.07], [-0.02, 0.68, 2.38, 0.06, 0.05]]);
// what is in no cut
const BODY = along([[-0.98, 0, 2.44, 0.12, 0.12], [-0.80, 0, 2.38, 0.36, 0.32], [-0.46, 0, 2.32, 0.50, 0.46], [0, 0, 2.32, 0.54, 0.50], [0.46, 0, 2.38, 0.48, 0.43], [0.84, 0, 2.46, 0.33, 0.29], [1.10, 0, 2.54, 0.12, 0.12]]);
const HEAD = along([[-1.20, 0, 4.12, 0.08, 0.075], [-1.27, 0, 4.23, 0.125, 0.11], [-1.40, 0, 4.24, 0.11, 0.095], [-1.52, 0, 4.20, 0.055, 0.075], [-1.72, 0, 4.15, 0.03, 0.055], [-1.78, 0, 4.14, 0.008, 0.02]]);
const LOWER = along([[0.24, 0.50, 0.99, 0.095, 0.085], [0.20, 0.50, 0.80, 0.075, 0.07], [0.10, 0.50, 0.44, 0.065, 0.06], [0.02, 0.50, 0.12, 0.08, 0.075]]);
const toe = (dx, dy, r) => along([[0.04, 0.50, 0.10, r, r], [0.02 + dx * 0.5, 0.50 + dy * 0.5, 0.075, r * 0.9, r * 0.9], [dx, 0.50 + dy, 0.02, 0.015, 0.015]]);
// soft plumes, three rings each
const plume = (a, b, w) => [along([[...a, 0.03, w * 0.5], [...a.map((v, i) => v + (b[i] - v) * 0.55 + (i === 2 ? 0.10 : 0)), 0.05, w], [...b, 0.012, w * 0.35]])];
const TAIL = [[1.62, 2.98], [1.76, 2.76], [1.80, 2.52], [1.72, 2.28]].flatMap(([x, z], i) => [-0.16, 0, 0.16].map(y => plume([0.98, y * 0.6, 2.62 - 0.07 * i], [x - Math.abs(y), y * 2, z], 0.10)));
const WING_PLUMES = [0, 1, 2, 3, 4].map(i => plume([-0.22 + 0.05 * i, 0.68, 2.52 - 0.05 * i], [0.70 + 0.03 * i, 0.72, 2.72 - 0.15 * i], 0.05));

export const OSTRICH = {
  id: 'ostrich', name: 'Ostrich', trunk: [], split: 0, skin: [[0.46, 0.155, 0.115], [0.48, 0.20, 0.15]],
  sections: [
    { id: 'bird-body', name: 'Body', off: [-0.36, 0, 0.42], apart: true },
    { id: 'bird-wing', name: 'Wing', off: [-0.62, 0.50, 0.14] },
    { id: 'bird-thigh', name: 'Thigh', off: [0.72, 0.66, 0.02] },
    { id: 'bird-drumstick', name: 'Drumstick', off: [0.10, 0.54, -0.12], up: false },
  ],
  cuts: [
    { id: 'neck', name: 'Neck', in: 'bird-body', tube: NECK, mid: true, off: [-0.24, 0, 0.12], up: true },
    { id: 'back-tender', name: 'Back tender', in: 'bird-body', tube: TENDER, off: [0.10, 0.20, 1.00], up: true },
    { id: 'wing', name: 'Wing', in: 'bird-wing', tube: WING, off: [-0.14, 0.10, 0], up: true },
    { id: 'oyster', name: 'Oyster', in: 'bird-thigh', tube: OYSTER, off: [-0.36, 0.10, 0.60], up: true },
    { id: 'top-strip', name: 'Top strip', in: 'bird-thigh', tube: part(THIGH, 0, 3), a: [142, 215], off: [-0.36, 0.20, 0], up: true },
    { id: 'outside-thigh', name: 'Outside thigh', in: 'bird-thigh', tube: part(THIGH, 0, 3), a: [40, 142], off: [0.12, 0.34, 0], up: true },
    { id: 'fan', name: 'Fan', in: 'bird-thigh', tube: FAN, off: [0.36, 0.10, 0.86], up: true },
    { id: 'outside-strip', name: 'Outside strip', in: 'bird-thigh', tube: part(THIGH, 0, 3), a: [-40, 40], off: [0.70, 0.14, 0], up: true },
    { id: 'inside-strip', name: 'Inside strip', in: 'bird-thigh', tube: part(THIGH, 0, 3), a: [215, 320], off: [1.30, 0, -0.06], up: false },
    { id: 'tip', name: 'Tip', in: 'bird-thigh', tube: part(THIGH, 3, 4), off: [-0.20, 0.20, -0.16], up: false },
    { id: 'mid-leg', name: 'Mid leg', in: 'bird-drumstick', tube: SHIN, a: [130, 230], off: [-0.42, 0.08, -0.12] },
    { id: 'outside-leg', name: 'Outside leg', in: 'bird-drumstick', tube: SHIN, a: [20, 130], off: [0.10, 0.22, -0.14] },
    { id: 'inside-leg', name: 'Inside leg', in: 'bird-drumstick', tube: SHIN, a: [230, 380], off: [0.56, 0, -0.14] },
  ],
  ghosts: [
    { off: [-0.62, 0, 0.62], tubes: [[HEAD]] }, { off: [-0.10, 0, 0.16], tubes: [[BODY]] }, { off: [0.24, 0, 0.44], tubes: TAIL },
    { off: [-0.40, 0.60, 0.20], both: true, tubes: WING_PLUMES },
    { off: [0.16, 0.62, 0], both: true, tubes: [[LOWER], [toe(-0.48, 0.02, 0.075)], [toe(-0.28, 0.20, 0.05)]] },
  ],
  view: { at: [0.18, 2.14], rise: 0.22, half: [2.10, 0.90], high: [2.35, 0.40], over: true, scan: [-1.95, 2.0], sheet: [0.95, 4.6], marks: [[-2.6, -1.6, 0], [3.0, 1.6, 5.2]] },
};
