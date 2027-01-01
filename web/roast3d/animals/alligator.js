// The alligator: sections and cuts. A novelty animal: no profile. Data for cuts3d.js, see "Cuts in 3D" in README.md.
// Section ids are the ones of the Cuts page spike (#576).
// Cut groups: University of Florida, AN137 (tail meat, tail tender, tenderloin, backstrap, rib, jowl).
// It names the groups and does not draw them, so the exact places here are ours. The neck, wing (front leg) and back leg are not in it:
// they follow kitchen use.
import { along, spike, ball } from './shape.js';

const TRUNK = [
  [-1.30, 0.84, 0.32, 0.34], [-1.10, 0.86, 0.27, 0.39], [-0.88, 0.91, 0.21, 0.48], [-0.60, 0.97, 0.16, 0.59], [-0.20, 1.02, 0.13, 0.66], [0.20, 1.02, 0.13, 0.66],
  [0.60, 0.98, 0.16, 0.58], [0.95, 0.92, 0.20, 0.45], [1.35, 0.85, 0.22, 0.35], [1.80, 0.76, 0.22, 0.26], [2.25, 0.66, 0.21, 0.18], [2.70, 0.55, 0.20, 0.12],
];
const WING = along([[-0.72, 0.44, 0.56, 0.17, 0.15], [-0.70, 0.66, 0.54, 0.17, 0.15], [-0.64, 0.88, 0.44, 0.13, 0.12], [-0.70, 0.98, 0.26, 0.095, 0.09], [-0.76, 1.00, 0.13, 0.075, 0.075]]);
const LEG = along([[0.70, 0.40, 0.56, 0.23, 0.18], [0.66, 0.64, 0.56, 0.25, 0.19], [0.58, 0.90, 0.46, 0.18, 0.15], [0.72, 1.02, 0.27, 0.12, 0.11], [0.80, 1.04, 0.13, 0.085, 0.085]]);
const JOWL = along([[-1.86, 0.27, 0.42, 0.07, 0.07], [-1.70, 0.31, 0.43, 0.13, 0.10], [-1.50, 0.32, 0.45, 0.17, 0.12], [-1.30, 0.27, 0.48, 0.13, 0.10]]);
// what is in no cut
const SKULL = along([[-1.30, 0, 0.62, 0.22, 0.34], [-1.52, 0, 0.72, 0.20, 0.37], [-1.76, 0, 0.72, 0.17, 0.33], [-2.04, 0, 0.67, 0.11, 0.25], [-2.40, 0, 0.64, 0.085, 0.215], [-2.70, 0, 0.64, 0.09, 0.21], [-2.84, 0, 0.62, 0.03, 0.09]]);
const JAW = along([[-1.30, 0, 0.44, 0.10, 0.28], [-1.60, 0, 0.36, 0.085, 0.28], [-2.00, 0, 0.29, 0.065, 0.225], [-2.40, 0, 0.25, 0.055, 0.19], [-2.66, 0, 0.23, 0.05, 0.17], [-2.78, 0, 0.23, 0.02, 0.07]]);
const TEETH = [-1.98, -2.12, -2.26, -2.40, -2.54, -2.67].flatMap((x, i) => [[spike([x, 0.19, 0.58], [x, 0.20, 0.43], 0.035, 0.025)], [spike([x + 0.07, 0.17, 0.28], [x + 0.07, 0.18, 0.42 - 0.01 * i], 0.032, 0.022)]]);
const both = tubes => tubes.flatMap(([t]) => [[t], [t, -1]]);
const TAIL_END = along([[2.70, 0, 0.375, 0.175, 0.12], [3.05, 0, 0.32, 0.12, 0.08], [3.36, 0, 0.27, 0.06, 0.045], [3.54, 0, 0.25, 0.01, 0.01]]);
const topAt = x => { const i = TRUNK.findIndex(r => r[0] >= x), [a, b] = [TRUNK[i - 1], TRUNK[i]]; return a[1] + (b[1] - a[1]) * (x - a[0]) / (b[0] - a[0]); };
const scute = (x, y, k) => [spike([x, y, topAt(x) - 0.03 - y * 0.12], [x + 0.05, y, topAt(x) - y * 0.12 + 0.13 * k], 0.085, 0.03)];
const BACK_SCUTES = [-0.82, -0.60, -0.38, -0.16, 0.06, 0.28, 0.50].flatMap(x => both([scute(x, 0.09, 1), scute(x, 0.26, 0.8)]));
const TAIL_SCUTES = [0.92, 1.12, 1.32, 1.52, 1.72, 1.92, 2.12, 2.32, 2.52].flatMap((x, i) => (i < 4 ? both([scute(x, 0.08, 1.1)]) : [scute(x, 0, 1.4)]));
const claws = (x, y) => [[-0.30, -0.10], [-0.33, 0.05], [-0.27, 0.19], [-0.12, 0.28]].map(([dx, dy]) => [along([[x, y, 0.12, 0.075, 0.075], [x + dx * 0.5, y + dy * 0.5, 0.055, 0.05, 0.045], [x + dx, y + dy, 0.02, 0.012, 0.012]])]);

export const ALLIGATOR = {
  id: 'alligator', name: 'Alligator', trunk: TRUNK, split: 0, skin: [[0.065, 0.12, 0.03], [0.10, 0.16, 0.045]],
  tones: [[0.80, 0.44, 0.35], [0.70, 0.33, 0.26], [0.60, 0.25, 0.19], [0.50, 0.18, 0.14]],
  sections: [
    { id: 'alligator-head', name: 'Head', off: [-0.86, 0.06, 0.06], up: false },
    { id: 'alligator-neck', name: 'Neck', off: [-0.50, 0, 0.30], up: true },
    { id: 'alligator-back', name: 'Back', off: [0, 0.06, 0.66] },
    { id: 'alligator-ribs', name: 'Ribs', off: [0, 0.10, 0.04], up: false },
    { id: 'alligator-tail', name: 'Tail', off: [0.72, 0.06, 0.16] },
    { id: 'alligator-leg', name: 'Legs', off: [0, 0.62, -0.02], up: false, apart: true },
  ],
  cuts: [
    { id: 'jowl', name: 'Jowl', in: 'alligator-head', tube: JOWL, off: [0.06, 0.30, -0.12] },
    { id: 'neck', name: 'Neck', in: 'alligator-neck', x: [-1.30, -0.88], a: [-90, 90], r: [0.05, 1], off: [-0.04, 0.06, 0.06], up: true },
    { id: 'backstrap', name: 'Backstrap', in: 'alligator-back', x: [-0.88, 0.75], a: [22, 90], r: [0.5, 1], off: [0, 0.06, 0.20], up: true },
    { id: 'tenderloin', name: 'Tenderloin', in: 'alligator-back', x: [-0.30, 0.72], a: [46, 58, 30, 72], r: [0.2, 0.46], off: [0.02, 0.26, -0.10], up: true },
    { id: 'ribs', name: 'Ribs', in: 'alligator-ribs', x: [-0.88, 0.75], a: [-90, 22], r: [0.72, 1], off: [0, 0.08, 0] },
    { id: 'tail-meat', name: 'Tail meat', in: 'alligator-tail', x: [0.75, 2.70], a: [-90, 90], r: [0.42, 1], off: [0.10, 0.10, 0.02], up: true },
    { id: 'tail-tender', name: 'Tail tender', in: 'alligator-tail', x: [0.80, 2.10], a: [-40, 50], r: [0.06, 0.38], off: [0.10, 0.62, -0.16], up: false },
    { id: 'wing', name: 'Wing (front leg)', in: 'alligator-leg', tube: WING, off: [-0.10, 0.20, 0] },
    { id: 'back-leg', name: 'Back leg', in: 'alligator-leg', tube: LEG, off: [-0.10, 0.20, 0] },
  ],
  ghosts: [
    { off: [-1.06, 0, 0.14], tubes: [[SKULL], [JAW], ...both(TEETH), ...both([[ball(-1.72, 0.20, 0.92, 0.09)]])] },
    { off: [0, 0, 1.12], tubes: BACK_SCUTES }, { off: [0.80, 0, 0.42], tubes: TAIL_SCUTES }, { off: [1.10, 0, 0.16], tubes: [[TAIL_END]] },
    { off: [-0.12, 0.98, -0.02], both: true, tubes: [...claws(-0.76, 1.00)] }, { off: [-0.12, 0.98, -0.02], both: true, tubes: [...claws(0.80, 1.04)] },
  ],
  view: { at: [0.30, 0.60], rise: 0.28, half: [3.15, 0.85], high: [1.10, 0.55], over: true, scan: [-3.0, 3.7], sheet: [1.55, 1.5], marks: [[-4.1, -2.0, 0], [4.8, 2.0, 2.3]] },
};
