// The kangaroo: sections and cuts. A novelty animal: no profile. Data for cuts3d.js, see "Cuts in 3D" in README.md.
// Section ids are the ones of the Cuts page spike (#576).
// Cuts: Table 2 (Spiegel and Greenwood, 2019) and the chart in Figure 5 of the South Australian kangaroo value report. As in the chart,
// the striploin and long fillet are parts of the loin, in front of the leg. The forequarter is one of the report's product names.
import { along, part } from './shape.js';

const BODY = along([[-0.62, 0, 2.86, 0.20, 0.17], [-0.50, 0, 2.62, 0.29, 0.26], [-0.36, 0, 2.34, 0.39, 0.35], [-0.18, 0, 2.02, 0.44, 0.40], [0.06, 0, 1.70, 0.47, 0.43],
  [0.34, 0, 1.40, 0.48, 0.43], [0.66, 0, 1.12, 0.42, 0.36], [0.96, 0, 0.88, 0.30, 0.26]]);
const TAIL = along([[0.96, 0, 0.88, 0.30, 0.26], [1.22, 0, 0.64, 0.24, 0.21], [1.52, 0, 0.42, 0.185, 0.17], [1.90, 0, 0.23, 0.14, 0.135], [2.32, 0, 0.12, 0.10, 0.10], [2.74, 0, 0.07, 0.06, 0.06], [3.02, 0, 0.06, 0.02, 0.02]]);
const ARM = along([[-0.42, 0.28, 2.36, 0.15, 0.10], [-0.44, 0.38, 2.14, 0.13, 0.10], [-0.50, 0.41, 1.93, 0.085, 0.075], [-0.66, 0.39, 1.80, 0.06, 0.055], [-0.82, 0.36, 1.74, 0.045, 0.045]]);
const THIGH = along([[0.56, 0.26, 1.46, 0.28, 0.17], [0.38, 0.38, 1.24, 0.42, 0.25], [0.12, 0.43, 1.03, 0.38, 0.25], [-0.16, 0.44, 0.86, 0.23, 0.17]]);
const SHANK = along([[-0.16, 0.44, 0.86, 0.23, 0.17], [0.06, 0.44, 0.67, 0.18, 0.14], [0.32, 0.43, 0.46, 0.115, 0.095], [0.52, 0.42, 0.28, 0.08, 0.075]]);
const FILLET = along([[-0.02, 0.13, 1.72, 0.03, 0.03], [0.14, 0.14, 1.54, 0.085, 0.075], [0.36, 0.15, 1.33, 0.10, 0.085], [0.62, 0.14, 1.12, 0.03, 0.03]]);
// what is in no cut
const BELLY = along([[-0.30, 0, 1.92, 0.24, 0.35], [-0.14, 0, 1.56, 0.27, 0.40], [0.12, 0, 1.23, 0.27, 0.40], [0.42, 0, 0.98, 0.18, 0.30], [0.66, 0, 0.86, 0.06, 0.14]]);
const HEAD = along([[-0.62, 0, 2.86, 0.20, 0.17], [-0.68, 0, 3.02, 0.20, 0.17], [-0.80, 0, 3.14, 0.205, 0.17], [-0.98, 0, 3.14, 0.17, 0.14], [-1.16, 0, 3.05, 0.12, 0.105], [-1.30, 0, 2.97, 0.095, 0.085], [-1.37, 0, 2.93, 0.04, 0.04]]);
const EAR = along([[-0.72, 0.10, 3.26, 0.06, 0.05], [-0.69, 0.16, 3.44, 0.085, 0.09], [-0.65, 0.21, 3.62, 0.075, 0.085], [-0.67, 0.25, 3.80, 0.008, 0.012]]);
const PAW = along([[-0.82, 0.36, 1.74, 0.045, 0.045], [-0.92, 0.35, 1.69, 0.055, 0.06], [-1.03, 0.34, 1.60, 0.012, 0.03]]);
const FOOT = along([[0.52, 0.42, 0.28, 0.08, 0.075], [0.50, 0.42, 0.13, 0.10, 0.085], [0.26, 0.42, 0.075, 0.075, 0.085], [-0.14, 0.42, 0.065, 0.06, 0.085], [-0.52, 0.42, 0.05, 0.045, 0.06], [-0.76, 0.42, 0.02, 0.012, 0.015]]);

export const KANGAROO = {
  id: 'kangaroo', name: 'Kangaroo', trunk: [], split: 0, skin: [[0.50, 0.235, 0.115], [0.50, 0.235, 0.115]],
  sections: [
    { id: 'kangaroo-shoulder', name: 'Shoulder', off: [-0.62, 0.10, 0.42] },
    { id: 'kangaroo-loin', name: 'Loin', off: [0.52, 0.10, 0.62] },
    { id: 'kangaroo-leg', name: 'Leg', off: [-0.10, 0.46, -0.02], up: false },
    { id: 'kangaroo-tail', name: 'Tail', off: [1.20, 0, 0.02], up: false },
  ],
  cuts: [
    { id: 'forequarter', name: 'Forequarter', in: 'kangaroo-shoulder', tube: part(BODY, 0, 3), a: [0, 180], more: [{ tube: ARM }], off: [-0.06, 0.12, 0.04], up: true },
    { id: 'loin', name: 'Loin', in: 'kangaroo-loin', tube: part(BODY, 3, 5), a: [48, 100], off: [0.10, 0.22, 0.10], up: true },
    { id: 'tenderloin', name: 'Tenderloin', in: 'kangaroo-loin', tube: FILLET, off: [-0.52, 0.36, 0.42], up: true },
    { id: 'long-fillet', name: 'Long fillet', in: 'kangaroo-loin', tube: part(BODY, 3, 5), a: [24, 48], off: [0.30, 0.14, 0.34], up: true },
    { id: 'striploin', name: 'Striploin', in: 'kangaroo-loin', tube: part(BODY, 3, 5), a: [0, 24], off: [0.62, 0.06, 0.58], up: true },
    { id: 'rump', name: 'Rump', in: 'kangaroo-leg', tube: part(BODY, 5, 7), a: [0, 180], off: [0.52, -0.24, 0.16], up: true },
    { id: 'silverside', name: 'Silverside', in: 'kangaroo-leg', tube: THIGH, a: [-20, 112], off: [0.24, 0.34, -0.04] },
    { id: 'knuckle', name: 'Knuckle', in: 'kangaroo-leg', tube: THIGH, a: [112, 222], off: [-0.48, 0.16, 0.14] },
    { id: 'topside', name: 'Topside', in: 'kangaroo-leg', tube: THIGH, a: [222, 340], off: [1.12, 0.10, -0.16] },
    { id: 'shank', name: 'Shank', in: 'kangaroo-leg', tube: SHANK, off: [-0.30, 0.28, 0] },
    { id: 'tail', name: 'Tail', in: 'kangaroo-tail', tube: TAIL, mid: true, off: [0.26, 0, 0] },
  ],
  ghosts: [
    { off: [-0.90, 0, 0.78], tubes: [[HEAD], [EAR], [EAR, -1]] },
    { off: [-0.90, 0.24, 0.40], both: true, tubes: [[PAW]] },
    { off: [-0.38, 0, 0.12], tubes: [[BELLY]] },
    { off: [-0.40, 0.74, -0.02], both: true, tubes: [[FOOT]] },
  ],
  view: { at: [0.72, 1.86], rise: 0.12, half: [2.45, 1.10], high: [2.05, 0.45], over: true, scan: [-1.6, 3.2], sheet: [0.85, 4.0], marks: [[-2.6, -1.4, 0], [4.5, 1.4, 4.7]] },
};
