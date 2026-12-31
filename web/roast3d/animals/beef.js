// The steer: sections and cuts of beef. Data for cuts3d.js, see "Cuts in 3D" in README.md.
// Section ids are the ones of the Cuts page spike (#576): chuck, rib, short-loin, sirloin, round, brisket, shank, plate, flank.
const HIDE = [0.36, 0.062, 0.046], UNDER = [0.36, 0.009, 0.006];                 // surface above and below the split, linear
const EYE = [0.72, 0.17, 0.11];
// trunk rings: x, top, bottom, half width
const TRUNK = [
  [-2.42, 2.36, 1.62, 0.21], [-2.20, 2.36, 1.38, 0.27], [-2.00, 2.37, 1.12, 0.35], [-1.72, 2.41, 0.94, 0.46], [-1.46, 2.41, 0.85, 0.52],
  [-1.22, 2.36, 0.81, 0.56], [-0.96, 2.31, 0.79, 0.59], [-0.72, 2.28, 0.78, 0.62], [-0.48, 2.265, 0.78, 0.64], [-0.24, 2.26, 0.79, 0.64],
  [0, 2.26, 0.81, 0.63], [0.23, 2.27, 0.84, 0.615], [0.47, 2.29, 0.88, 0.60], [0.76, 2.34, 0.94, 0.60], [1.05, 2.38, 1.02, 0.60],
  [1.30, 2.38, 1.12, 0.58], [1.55, 2.33, 1.25, 0.53], [1.78, 2.22, 1.42, 0.43], [1.94, 2.06, 1.58, 0.27],
];
const SPLIT = -8;                        // ring angle of the line between the upper and the lower sections
// off: where the section goes when the animal comes apart (y is away from the middle).
const SECTIONS = [
  { id: 'chuck', name: 'Chuck', off: [-0.95, 0.10, 0.34] },
  { id: 'rib', name: 'Rib', off: [-0.38, 0.10, 0.50] },
  { id: 'short-loin', name: 'Short loin', off: [0.12, 0.10, 0.50] },
  { id: 'sirloin', name: 'Sirloin', off: [0.68, 0.10, 0.42] },
  { id: 'round', name: 'Round', off: [1.50, 0.14, 0.20] },
  { id: 'brisket', name: 'Brisket', off: [-1.00, 0.10, -0.16] },
  { id: 'plate', name: 'Plate', off: [-0.22, 0.10, -0.28] },
  { id: 'flank', name: 'Flank', off: [0.62, 0.10, -0.26] },
  { id: 'shank', name: 'Shank', off: [0, 0.10, 0], apart: true },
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
  { id: 'prime-rib', name: 'Prime rib', in: 'rib', x: [-0.96, -0.24], a: [SPLIT, 90], r: [0.52, 1], off: [0, 0.06, 0.14], up: true, eye: EYE },
  { id: 'back-ribs', name: 'Back ribs', in: 'rib', x: [-0.96, -0.24], a: [SPLIT, 70], r: [0.38, 0.5], off: [0, 0.10, -0.30] },
  { id: 'top-loin', name: 'Top loin', in: 'short-loin', x: [-0.24, 0.47], a: [SPLIT, 90], r: [0.54, 1], off: [0, 0.06, 0.14], up: true, eye: EYE },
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
// what is in no cut
const HIND_FOOT = [[1.79, 0.31, 0.50, 0.125, 0.09, 0], [1.76, 0.31, 0.36, 0.08, 0.07, 0], [1.73, 0.31, 0.18, 0.075, 0.07, 0], [1.71, 0.31, 0.11, 0.10, 0.09, 0], [1.67, 0.31, 0, 0.14, 0.11, 0]];
const FORE_FOOT = [[-1.60, 0.29, 0.50, 0.115, 0.10, 0], [-1.60, 0.29, 0.34, 0.08, 0.075, 0], [-1.60, 0.29, 0.18, 0.075, 0.07, 0], [-1.62, 0.29, 0.11, 0.10, 0.09, 0], [-1.65, 0.29, 0, 0.14, 0.11, 0]];
const HEAD = [[-2.42, 0, 1.99, 0.37, 0.21, 1.57], [-2.58, 0, 2.06, 0.34, 0.215, 1.62], [-2.72, 0, 2.08, 0.34, 0.25, 1.85], [-2.86, 0, 1.96, 0.30, 0.235, 2.1],
  [-2.98, 0, 1.80, 0.235, 0.17, 2.2], [-3.08, 0, 1.66, 0.20, 0.155, 2.25], [-3.16, 0, 1.55, 0.20, 0.175, 2.25], [-3.21, 0, 1.49, 0.15, 0.13, 2.25]];
const EAR = [[-2.62, 0.20, 2.22, 0.05, 0.04, 0], [-2.59, 0.33, 2.21, 0.10, 0.05, 0], [-2.57, 0.47, 2.14, 0.085, 0.04, 0], [-2.56, 0.58, 2.05, 0.012, 0.012, 0]];
const HORN = [[-2.68, 0.13, 2.34, 0.06, 0.055, 0], [-2.70, 0.24, 2.45, 0.05, 0.045, 0], [-2.75, 0.31, 2.57, 0.035, 0.03, 0], [-2.82, 0.31, 2.69, 0.008, 0.008, 0]];
const TAIL = [[1.95, 0, 1.98, 0.05, 0.05, 0.4], [2.06, 0, 1.80, 0.035, 0.035, 0], [2.09, 0, 1.45, 0.028, 0.028, 0], [2.09, 0, 1.12, 0.028, 0.028, 0], [2.09, 0, 0.98, 0.06, 0.055, 0], [2.08, 0, 0.76, 0.01, 0.01, 0]];

export const BEEF = {
  id: 'beef', name: 'Beef', trunk: TRUNK, split: SPLIT, skin: [HIDE, UNDER], sections: SECTIONS, cuts: [...TRUNK_CUTS, ...TUBE_CUTS],
  ghosts: [
    { off: [-1.55, 0, 0.34], tubes: [[HEAD], [EAR], [EAR, -1], [HORN], [HORN, -1]] },
    { off: [2.20, 0, 0.20], tubes: [[TAIL]] },
    { off: [-1.00, 0.10, 0], both: true, tubes: [[FORE_FOOT]] },
    { off: [1.62, 0.10, 0], both: true, tubes: [[HIND_FOOT]] },
  ],
  view: { at: [-0.38, 1.38], half: [3.15, 1.45], high: [1.65, 0.35], scan: [-3.6, 2.5], sheet: [0.95, 2.65], marks: [[-4.95, -1.25, 0], [4.35, 1.25, 3.3]] },
};
