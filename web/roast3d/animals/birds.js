// Chicken and turkey: one set of cuts on two bodies. Data for cuts3d.js, see "Cuts in 3D" in README.md.
// Section ids are the ones of the Cuts page spike (#576), the same five for every bird. The whole bird is on bird-body.
// Cut places: 9 CFR 381.170 (breast, wishbone, back, neck, thigh, drumstick, drummette) and the Canadian meat cuts manual (tender, winglet).
const WHITE = [[0.80, 0.42, 0.31], [0.72, 0.32, 0.23], [0.64, 0.25, 0.18], [0.54, 0.19, 0.14]];     // breast and wing
const DARK = [[0.66, 0.17, 0.11], [0.56, 0.11, 0.07], [0.46, 0.07, 0.05], [0.38, 0.05, 0.04]];      // leg, back and neck

// one flat feather from `a` to `b`: half width w, spread along `side`
function feather(a, b, w, side, bend = [0, 0, 0]) {
  const dir = b.map((v, i) => v - a[i]), n = [dir[1] * side[2] - dir[2] * side[1], dir[2] * side[0] - dir[0] * side[2], dir[0] * side[1] - dir[1] * side[0]], len = Math.hypot(...n);
  return [[0, 0.45], [0.35, 0.8], [0.7, 1], [0.9, 0.8], [1, 0.12]].map(([t, k]) => ({
    c: a.map((v, i) => v + dir[i] * t + bend[i] * 4 * t * (1 - t)), p: side.map(v => v * w * k), q: n.map(v => v / len * 0.016 * k) }));
}

const SECTIONS = [
  { id: 'bird-breast', name: 'Breast', off: [-0.62, 0.10, 0.06], up: false },
  { id: 'bird-body', name: 'Body', off: [0, 0, 0.74] },
  { id: 'bird-wing', name: 'Wing', off: [-0.10, 0.60, 0.40] },
  { id: 'bird-thigh', name: 'Thigh', off: [0.66, 0.34, 0.22] },
  { id: 'bird-drumstick', name: 'Drumstick', off: [0.66, 0.34, 0.06], up: false },
];
// neck: its rings. wide: how much further out the wings and legs sit than on the chicken.
const cuts = (neck, wide, drum) => {
  const out = rings => rings.map(([x, y, ...r]) => [x, y + wide, ...r]);
  const THIGH = out([[0.56, 0.36, 1.66, 0.26, 0.17, 0], [0.50, 0.42, 1.46, 0.38, 0.25, 0], [0.38, 0.45, 1.24, 0.36, 0.25, 0], [0.26, 0.46, 1.04, 0.26, 0.20, 0]]);
  const DRUMETTE = out([[-0.94, 0.46, 1.71, 0.05, 0.05, 1.57], [-0.86, 0.50, 1.72, 0.12, 0.10, 1.57], [-0.62, 0.62, 1.745, 0.155, 0.125, 1.57], [-0.28, 0.67, 1.755, 0.14, 0.11, 1.57], [0.06, 0.67, 1.76, 0.10, 0.09, 1.57]]);
  const FLAT = out([[-0.88, 0.55, 1.51, 0.035, 0.04, 1.57], [-0.78, 0.60, 1.495, 0.09, 0.08, 1.57], [-0.52, 0.68, 1.47, 0.12, 0.10, 1.57], [-0.18, 0.71, 1.50, 0.115, 0.09, 1.57], [0.14, 0.70, 1.56, 0.095, 0.08, 1.57]]);
  const TIP = out([[-0.80, 0.59, 1.37, 0.02, 0.03, 1.57], [-0.70, 0.63, 1.33, 0.06, 0.06, 1.57], [-0.48, 0.69, 1.27, 0.08, 0.06, 1.57], [-0.14, 0.72, 1.31, 0.07, 0.05, 1.57], [0.16, 0.70, 1.38, 0.03, 0.025, 1.57]]);
  return [
    { id: 'neck', name: 'Neck', in: 'bird-body', tube: neck, mid: true, tones: DARK, off: [-0.34, 0, 0.12], up: true },
    { id: 'back', name: 'Back', in: 'bird-body', x: [-1.02, 1.32], a: [30, 90], r: [0.62, 1], more: [{ x: [0.62, 1.32], a: [-90, 30], r: [0.5, 1] }], tones: DARK, off: [0.12, 0.02, 0.12], up: true },
    { id: 'wishbone', name: 'Wishbone', in: 'bird-breast', x: [-1.22, -1.02], a: [-90, 90], r: [0.2, 1], tones: WHITE, off: [-0.34, 0.02, 0.06] },
    { id: 'breast', name: 'Breast', in: 'bird-breast', x: [-1.02, 0.62], a: [-90, 30], r: [0.55, 1], tones: WHITE, off: [-0.02, 0.10, 0] },
    { id: 'tender', name: 'Tender', in: 'bird-breast', x: [-0.72, 0.36], a: [-84, -66, -70, -20], r: [0.24, 0.5], tones: WHITE, off: [0.04, 0.42, -0.66] },
    { id: 'drumette', name: 'Drumette', in: 'bird-wing', tube: DRUMETTE, tones: WHITE, off: [-0.36, 0.04, 0.12], up: true },
    { id: 'flat', name: 'Flat', in: 'bird-wing', tube: FLAT, tones: WHITE, off: [0.30, 0.10, 0.10], up: true },
    { id: 'wing-tip', name: 'Wing tip', in: 'bird-wing', tube: TIP, tones: WHITE, off: [0.92, 0.14, 0.34], up: true },
    { id: 'thigh', name: 'Thigh', in: 'bird-thigh', tube: THIGH, tones: DARK, off: [0.12, 0.04, 0.02], up: true },
    { id: 'drumstick', name: 'Drumstick', in: 'bird-drumstick', tube: [[0.26, 0.46, 1.04, 0.26, 0.20, 0], ...drum].map(([x, y, ...r]) => [x, y + wide, ...r]), tones: DARK, off: [0.12, 0.04, -0.02] },
  ];
};
// shank and toes, from the hock down
const foot = (x, y, z, k) => {
  const toe = (dx, dy) => [[x - 0.12, y, 0.05, 0.05 * k, 0.05 * k, 0], { c: [x - 0.12 + dx / 2, y + dy / 2, 0.05], p: [0, 0, 0.045 * k], q: [0, 0.045 * k, 0] }, { c: [x - 0.12 + dx, y + dy, 0.02], p: [0, 0, 0.012], q: [0, 0.012, 0] }];
  return [[[[x, y, z, 0.085 * k, 0.08 * k, 0], [x - 0.04, y, z * 0.6, 0.05 * k, 0.05 * k, 0], [x - 0.11, y, 0.10, 0.05 * k, 0.05 * k, 0], [x - 0.12, y, 0.02, 0.065 * k, 0.065 * k, 0]]],
    ...[[-0.36, 0], [-0.28, 0.20], [-0.28, -0.20], [0.20, 0]].map(([a, b]) => [toe(a * k, b * k)])];
};
// the long feathers of a folded wing
const wingFeathers = y => [0, 1, 2, 3].map(i => [feather([0.02, y, 1.72 - 0.11 * i], [0.98 - 0.13 * i, y - 0.10, 1.70 - 0.13 * i], 0.10, [0.05, 0, 1])]);

const CHICKEN_NECK = [[-0.98, 0, 1.90, 0.27, 0.23, 0.35], [-1.06, 0, 2.12, 0.21, 0.18, 0.25], [-1.12, 0, 2.34, 0.165, 0.14, 0.15], [-1.16, 0, 2.54, 0.14, 0.12, 0.1]];
const CHICKEN_DRUM = [[0.33, 0.46, 0.88, 0.215, 0.17, 0], [0.42, 0.46, 0.70, 0.135, 0.115, 0], [0.48, 0.46, 0.56, 0.085, 0.08, 0]];
const CHICKEN_HEAD = [
  [[[-1.16, 0, 2.54, 0.14, 0.12, 0.1], [-1.19, 0, 2.66, 0.165, 0.13, 0.05], [-1.21, 0, 2.77, 0.15, 0.12, 0], [-1.21, 0, 2.86, 0.08, 0.07, 0]]],
  [[[-1.33, 0, 2.73, 0.055, 0.05, 1.57], [-1.42, 0, 2.71, 0.035, 0.03, 1.57], [-1.51, 0, 2.67, 0.006, 0.006, 1.57]]],                       // beak
  ...[[-1.31, 2.95, 0.05], [-1.23, 3.01, 0.06], [-1.13, 3.00, 0.06], [-1.04, 2.93, 0.05]].map(([x, z, w]) => [[[-1.20 + (x + 1.18) * 0.7, 0, 2.80, w, 0.03, 0], [x, 0, (z + 2.80) / 2 + 0.03, w * 0.9, 0.028, 0], [x, 0, z, 0.012, 0.012, 0]]]),   // comb
  [[[-1.29, 0.035, 2.64, 0.03, 0.02, 0], [-1.31, 0.04, 2.54, 0.05, 0.025, 0], [-1.31, 0.04, 2.47, 0.015, 0.012, 0]]],                       // wattles
];
const CHICKEN_TAIL = [[1.98, 3.02, 0], [2.12, 2.86, 0.10], [2.12, 2.86, -0.10], [2.16, 2.62, 0.16], [2.16, 2.62, -0.16], [2.06, 2.36, 0.18], [2.06, 2.36, -0.18]]
  .map(([x, z, y]) => [feather([1.12, y * 0.4, 1.94], [x, y, z], 0.13, [-0.6, 0, 0.8], [-0.10, 0, 0.16])]);

export const CHICKEN = {
  id: 'chicken', name: 'Chicken', split: 0, skin: [[0.60, 0.33, 0.17], [0.60, 0.33, 0.17]],
  trunk: [
    [-1.22, 2.02, 1.60, 0.20], [-1.02, 2.13, 1.27, 0.42], [-0.84, 2.16, 1.10, 0.52], [-0.60, 2.16, 0.96, 0.61], [-0.32, 2.13, 0.88, 0.66], [0, 2.09, 0.86, 0.66],
    [0.32, 2.06, 0.92, 0.62], [0.62, 2.04, 1.05, 0.55], [0.90, 2.04, 1.26, 0.43], [1.14, 2.06, 1.52, 0.29], [1.32, 2.09, 1.76, 0.15],
  ],
  sections: SECTIONS, cuts: cuts(CHICKEN_NECK, 0, CHICKEN_DRUM),
  ghosts: [
    { off: [-0.46, 0, 1.06], tubes: CHICKEN_HEAD }, { off: [0.44, 0, 0.86], tubes: CHICKEN_TAIL },
    { off: [0.78, 0.38, 0], both: true, tubes: foot(0.48, 0.46, 0.56, 1) },
    { off: [1.02, 0.70, 0.52], both: true, tubes: wingFeathers(0.69) },
  ],
  view: { at: [0.20, 1.62], rise: 0.45, half: [2.05, 0.75], high: [1.75, 0.45], over: true, scan: [-1.7, 2.3], sheet: [0.95, 3.2], marks: [[-2.6, -1.5, 0], [3.0, 1.5, 4.2]] },
};

const TURKEY_NECK = [[-0.98, 0, 1.88, 0.29, 0.25, 0.45], [-1.12, 0, 2.06, 0.21, 0.18, 0.55], [-1.27, 0, 2.24, 0.15, 0.13, 0.45], [-1.36, 0, 2.44, 0.115, 0.10, 0.15], [-1.37, 0, 2.62, 0.10, 0.09, 0]];
const TURKEY_DRUM = [[0.33, 0.46, 0.86, 0.235, 0.185, 0], [0.43, 0.46, 0.66, 0.15, 0.125, 0], [0.50, 0.46, 0.50, 0.09, 0.085, 0]];
const TURKEY_HEAD = [
  [[[-1.37, 0, 2.62, 0.10, 0.09, 0], [-1.40, 0, 2.72, 0.125, 0.095, 0], [-1.42, 0, 2.81, 0.12, 0.09, 0], [-1.42, 0, 2.88, 0.06, 0.05, 0]]],
  [[[-1.51, 0, 2.77, 0.05, 0.045, 1.57], [-1.60, 0, 2.75, 0.033, 0.03, 1.57], [-1.70, 0, 2.70, 0.006, 0.006, 1.57]]],                        // beak
  [[[-1.52, 0, 2.83, 0.03, 0.03, 0], [-1.60, 0.03, 2.80, 0.03, 0.025, 0.5], [-1.65, 0.05, 2.68, 0.03, 0.025, 0], [-1.65, 0.05, 2.54, 0.012, 0.012, 0]]],     // snood
  [[[-1.44, 0, 2.66, 0.05, 0.035, 0], [-1.49, 0, 2.52, 0.07, 0.04, 0], [-1.48, 0, 2.36, 0.055, 0.035, 0], [-1.42, 0, 2.24, 0.015, 0.015, 0]]],               // wattle
];
const FAN = Array.from({ length: 15 }, (_, i) => { const a = (-98 + 14 * i) * Math.PI / 180, s = Math.sin(a), c = Math.cos(a);
  return [feather([1.16, 0.10 * s, 1.96 + 0.06 * c], [1.62, 1.36 * s, 1.98 + 1.36 * c], 0.155, [0, c, -s])]; });

export const TURKEY = {
  id: 'turkey', name: 'Turkey', split: 0, skin: [[0.44, 0.20, 0.095], [0.44, 0.20, 0.095]],
  trunk: [
    [-1.22, 2.00, 1.46, 0.27], [-1.02, 2.14, 1.10, 0.52], [-0.84, 2.20, 0.93, 0.64], [-0.60, 2.24, 0.80, 0.74], [-0.32, 2.25, 0.74, 0.79], [0, 2.23, 0.75, 0.78],
    [0.32, 2.19, 0.83, 0.72], [0.62, 2.14, 0.98, 0.63], [0.90, 2.09, 1.20, 0.50], [1.14, 2.06, 1.48, 0.34], [1.32, 2.05, 1.72, 0.18],
  ],
  sections: SECTIONS, cuts: cuts(TURKEY_NECK, 0.12, TURKEY_DRUM),
  ghosts: [
    { off: [-0.46, 0, 1.06], tubes: TURKEY_HEAD }, { off: [0.62, 0, 0.80], tubes: FAN },
    { off: [0.78, 0.38, 0], both: true, tubes: foot(0.50, 0.58, 0.50, 1.15) },
    { off: [1.02, 0.70, 0.52], both: true, tubes: wingFeathers(0.81) },
  ],
  view: { at: [0.10, 1.70], rise: 0.45, half: [2.15, 0.75], high: [1.85, 0.45], over: true, scan: [-1.9, 1.9], sheet: [1.45, 3.45], marks: [[-2.7, -1.75, 0], [3.0, 1.75, 4.4]] },
};
