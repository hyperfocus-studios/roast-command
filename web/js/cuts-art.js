// Drawings for the Cuts page (cuts.html, spike #576). One block per drawing, each a plain object:
//   placeholder: true  -> the page says "placeholder drawing" under it
//   body:  decorative SVG (head, tail, legs). Not interactive, drawn in the 600 x 310 box.
//   regions: { <section id>: { pts: 'x,y x,y ...', at?: [x, y] } }  one closed polygon per section, same box.
//            `at` is where the section's name is written; without it, the middle of the corners.
// The section ids are the contract with cuts.js (see the list at the top of that file): each id below is the id of a section in
// that animal's entry in cuts-data.js. A new drawing replaces a block here and keeps its ids. Sections with no polygon still
// show in the list. Draw outlines only: the page colors them from the design tokens (css/cuts.css).
// The page ships beef, pork, lamb, chicken and turkey (#576). The drawings of the other animals are in the history of the
// spike-butchers-guide branch, for when a model is ready.
export const ART = {
  // The first drawing: a steer in profile facing left, head at the left, drawn with curves; the far legs are the lighter ones.
  // The regions follow the body outline (they are the body cut along the usual butcher lines).
  beef: {
    placeholder: false,
    body: '<path d="M146,66C166,62 184,60 206,64C250,74 306,74 358,72C406,70 446,60 484,58C512,58 536,70 542,94C548,120 546,150 540,176C538,192 544,210 540,228C536,244 530,256 528,268L526,284L532,296L502,296L504,284L506,258C500,246 486,238 470,226C462,218 456,208 452,198C420,204 380,212 330,212C290,212 246,212 214,206L200,216L198,258L196,284L200,296L154,296L160,284L160,254L160,226C158,210 146,202 142,184C138,168 142,154 152,144C152,114 150,90 146,66Z"/><g opacity="0.55"><path d="M218,208 L224,240 L226,284 L222,296 L252,296 L250,284 L252,244 L256,212"/><path d="M454,200 C460,222 470,236 478,246 L480,284 L474,296 L504,296 L500,284 L498,252"/></g><path d="M146,66 C130,84 112,110 98,134 C88,148 82,158 82,170 C82,182 90,190 102,190 C116,190 132,178 144,162 C150,154 152,148 152,144"/><path d="M86,176 C94,182 106,182 114,176"/><path d="M100,150 C108,146 116,142 122,136"/><path d="M148,68 C132,60 114,60 100,68 C112,78 130,80 148,80"/><path d="M154,62 C162,50 174,46 184,50 C178,60 168,66 158,68"/><circle cx="128" cy="100" r="3.5" fill="currentColor"/><circle cx="90" cy="172" r="2" fill="currentColor"/><path d="M542,96 C562,102 568,140 564,196 C562,226 560,246 558,258"/><path d="M552,258 C546,276 550,292 558,292 C568,290 568,274 562,258"/><path d="M158,290 H196 M504,290 H530"/><path d="M177,290 V296 M517,290 V296"/><path d="M206,64 C214,84 224,104 226,128"/><path d="M214,206 C222,192 232,178 236,164"/><path d="M452,198 C444,186 442,174 446,162"/><path d="M478,60 C486,70 488,82 484,92"/>',
    regions: {
      'chuck': { pts: '146,66 151,108 152,144 146,151 142,160 246,160 248,70 226,68 197,63 179,62 163,63', at: [196, 116] },
      'rib': { pts: '321,73 279,72 248,70 246,160 320,160', at: [286, 114] },
      'short-loin': { pts: '391,69 358,72 321,73 320,160 390,160', at: [356, 114] },
      'sirloin': { pts: '454,61 391,69 390,160 446,158', at: [424, 110] },
      'round': { pts: '452,198 460,213 468,224 492,242 502,252 532,252 539,231 541,220 540,179 543,159 545,141 545,111 542,94 538,84 529,73 517,65 507,61 490,58 476,59 454,61 446,158', at: [504, 150] },
      'brisket': { pts: '142,160 141,174 143,188 147,197 156,214 159,222 200,222 200,216 214,206 222,207 222,160', at: [188, 192] },
      'shank': { pts: '159,222 160,284 154,296 200,296 196,284 200,222', at: [180, 262] },
      'plate': { pts: '222,207 252,210 286,212 330,212 362,211 362,160 222,160', at: [292, 186] },
      'flank': { pts: '362,211 406,206 452,198 446,158 362,160', at: [404, 186] },
    },
  },
  // PLACEHOLDER: a dummy pig.
  pork: {
    placeholder: true,
    body: '<path d="M130,105 Q92,108 60,140 Q48,160 62,172 Q96,170 128,165"/><circle cx="92" cy="132" r="3" fill="currentColor"/><path d="M148,200 L144,262 L186,262 L192,200"/><path d="M526,176 Q548,170 550,150"/>',
    regions: {
      'pork-whole': { pts: '60,140 130,100 175,86 400,86 480,84 522,110 540,175 512,205 504,272 442,272 430,206 236,204 192,262 142,262 148,204 128,166 70,172', at: [100, 214] },
      'pork-shoulder': { pts: '130,105 175,88 240,88 236,200 140,200 128,165' },
      'pork-rib': { pts: '240,88 310,88 308,150 236,150' },
      'pork-loin': { pts: '310,88 400,88 398,150 308,150' },
      'pork-belly': { pts: '236,150 398,150 398,200 236,200' },
      'pork-leg': { pts: '400,88 480,86 520,112 530,175 512,205 502,270 444,270 430,205 398,200', at: [470, 160] },
    },
  },
  // PLACEHOLDER: a dummy sheep.
  lamb: {
    placeholder: true,
    body: '<path d="M130,105 Q100,100 72,118 Q56,138 74,156 Q100,160 128,150"/><circle cx="96" cy="124" r="3" fill="currentColor"/><path d="M82,106 Q62,92 68,80"/><path d="M526,150 Q546,150 548,130"/>',
    regions: {
      'lamb-whole': { pts: '60,120 100,100 175,86 392,86 470,84 508,112 520,175 500,205 490,262 436,262 424,205 232,200 190,262 146,262 140,200 128,176 70,160', at: [104, 196] },
      'lamb-shoulder': { pts: '130,105 175,88 235,88 232,150 130,150' },
      'lamb-rack': { pts: '235,88 312,88 310,150 232,150' },
      'lamb-loin': { pts: '312,88 392,88 390,150 310,150' },
      'lamb-leg': { pts: '392,88 470,86 508,112 516,175 500,205 490,262 436,262 424,205 390,200', at: [458, 160] },
      'lamb-breast': { pts: '130,150 310,150 308,200 140,200 128,175' },
      'lamb-shank': { pts: '146,200 190,200 186,262 150,262', at: [168, 236] },
    },
  },
  // PLACEHOLDER: a dummy chicken (comb, short tail).
  chicken: {
    placeholder: true,
    body: '<circle cx="150" cy="112" r="20"/><path d="M130,108 L108,116 L130,124"/><path d="M142,92 Q146,80 152,90 Q158,80 162,94"/><circle cx="146" cy="106" r="3" fill="currentColor"/><path d="M405,120 Q440,100 452,70 M405,135 Q450,130 466,108"/><path d="M372,285 L360,298 M382,285 L384,300"/>',
    regions: {
      'bird-breast': { pts: '170,125 250,92 320,92 320,150 180,160' },
      'bird-body': { pts: '180,160 320,150 320,205 240,208 176,182' },
      'bird-wing': { pts: '320,92 395,100 405,150 320,150' },
      'bird-thigh': { pts: '320,150 405,150 408,205 350,210 320,205', at: [364, 184] },
      'bird-drumstick': { pts: '350,210 408,205 420,225 395,285 365,285 350,240', at: [385, 250] },
    },
  },
  // PLACEHOLDER: a dummy turkey (wattle, fan tail, big body).
  turkey: {
    placeholder: true,
    body: '<circle cx="146" cy="104" r="17"/><path d="M129,100 L110,108 L129,116"/><path d="M150,120 Q144,140 156,146"/><circle cx="142" cy="98" r="3" fill="currentColor"/><path d="M410,110 Q470,40 520,60 M410,120 Q480,70 540,100 M412,132 Q490,110 548,146 M410,146 Q480,160 530,194"/><path d="M366,298 L352,306 M376,298 L378,308"/>',
    regions: {
      'bird-breast': { pts: '170,114 250,77 320,77 320,142 180,153' },
      'bird-body': { pts: '180,153 320,142 320,203 240,207 176,177' },
      'bird-wing': { pts: '320,77 395,86 405,142 320,142' },
      'bird-thigh': { pts: '320,142 405,142 408,203 350,209 320,203', at: [364, 180] },
      'bird-drumstick': { pts: '350,209 408,203 420,226 395,293 365,293 350,242', at: [385, 254] },
    },
  },
};
