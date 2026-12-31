// Drawings for the Cuts page (cuts.html, spike #576). One block per drawing, each a plain object:
//   placeholder: true  -> the page says "placeholder drawing" under it
//   body:  decorative SVG (head, tail, legs). Not interactive, drawn in the 600 x 310 box.
//   regions: { <section id>: { pts: 'x,y x,y ...', at?: [x, y] } }  one closed polygon per section, same box.
//            `at` is where the section's name is written; without it, the middle of the corners.
// The section ids are the contract with cuts.js: each id below is the id of a section in that file's ANIMALS table,
// and the cuts shown for a click on it come from that section. A new drawing replaces a block here and keeps its ids
// (or renames them together with the table in cuts.js). Sections with no polygon still show in the list.
// Draw in `fill: none` outlines only: the page colors them from the design tokens (css/cuts.css).
export const ART = {
  // The first drawing: facing left, head at the left. Sections: chuck, rib, short loin, sirloin, round, brisket, shank, plate, flank.
  beef: {
    placeholder: false,
    body: '<path d="M130,92 Q92,96 52,138 Q36,160 52,176 Q92,174 130,160"/><circle cx="84" cy="130" r="3" fill="currentColor"/><path d="M568,110 Q588,120 590,160"/>',
    regions: {
      chuck: { pts: '130,92 190,70 238,70 232,160 130,160' },
      rib: { pts: '238,70 318,70 316,160 232,160' },
      'short-loin': { pts: '318,70 380,70 378,160 316,160' },
      sirloin: { pts: '380,70 452,70 450,160 378,160' },
      round: { pts: '452,70 525,72 562,105 568,170 552,215 540,290 478,290 462,215 446,210 450,160', at: [512, 190] },
      brisket: { pts: '130,160 205,160 200,215 150,215 130,200' },
      shank: { pts: '150,215 200,215 196,290 156,290', at: [176, 258] },
      plate: { pts: '205,160 316,160 312,215 200,215' },
      flank: { pts: '316,160 450,160 446,210 312,215' },
    },
  },
  // PLACEHOLDER: a dummy pig, to be redrawn. Sections: shoulder, rib, loin, belly, leg.
  pork: {
    placeholder: true,
    body: '<path d="M130,105 Q92,108 60,140 Q48,160 62,172 Q96,170 128,165"/><circle cx="92" cy="132" r="3" fill="currentColor"/><path d="M148,200 L144,262 L186,262 L192,200"/><path d="M526,176 Q548,170 550,150"/>',
    regions: {
      'pork-shoulder': { pts: '130,105 175,88 240,88 236,200 140,200 128,165' },
      'pork-rib': { pts: '240,88 310,88 308,150 236,150' },
      'pork-loin': { pts: '310,88 400,88 398,150 308,150' },
      'pork-belly': { pts: '236,150 398,150 398,200 236,200' },
      'pork-leg': { pts: '400,88 480,86 520,112 530,175 512,205 502,270 444,270 430,205 398,200', at: [470, 160] },
    },
  },
  // PLACEHOLDER: a dummy sheep, to be redrawn. Sections: shoulder, rack, loin, leg, breast, shank.
  lamb: {
    placeholder: true,
    body: '<path d="M130,105 Q100,100 72,118 Q56,138 74,156 Q100,160 128,150"/><circle cx="96" cy="124" r="3" fill="currentColor"/><path d="M82,106 Q62,92 68,80"/><path d="M526,150 Q546,150 548,130"/>',
    regions: {
      'lamb-shoulder': { pts: '130,105 175,88 235,88 232,150 130,150' },
      'lamb-rack': { pts: '235,88 312,88 310,150 232,150' },
      'lamb-loin': { pts: '312,88 392,88 390,150 310,150' },
      'lamb-leg': { pts: '392,88 470,86 508,112 516,175 500,205 490,262 436,262 424,205 390,200', at: [458, 160] },
      'lamb-breast': { pts: '130,150 310,150 308,200 140,200 128,175' },
      'lamb-shank': { pts: '146,200 190,200 186,262 150,262', at: [168, 236] },
    },
  },
  // PLACEHOLDER: a dummy bird, to be redrawn. Used for chicken, turkey, and duck and goose.
  // Sections: breast, wing, thigh, drumstick (the whole bird has no polygon: it is the list's first row).
  poultry: {
    placeholder: true,
    body: '<circle cx="150" cy="112" r="20"/><path d="M130,108 L108,116 L130,124"/><circle cx="146" cy="106" r="3" fill="currentColor"/><path d="M405,120 Q440,100 452,70 M405,135 Q450,130 466,108"/><path d="M372,285 L360,298 M382,285 L384,300"/>',
    regions: {
      'bird-breast': { pts: '175,175 170,125 250,92 320,92 320,205 240,208', at: [245, 160] },
      'bird-wing': { pts: '320,92 395,100 405,150 320,150' },
      'bird-thigh': { pts: '320,150 405,150 408,205 350,210 320,205', at: [364, 184] },
      'bird-drumstick': { pts: '350,210 408,205 420,225 395,285 365,285 350,240', at: [385, 250] },
    },
  },
};
