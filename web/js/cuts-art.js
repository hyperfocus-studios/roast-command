// Drawings for the Cuts page (cuts.html, spike #576). One block per drawing, each a plain object:
//   placeholder: true  -> the page says "placeholder drawing" under it
//   body:  decorative SVG (head, tail, legs). Not interactive, drawn in the 600 x 310 box.
//   regions: { <section id>: { pts: 'x,y x,y ...', at?: [x, y] } }  one closed polygon per section, same box.
//            `at` is where the section's name is written; without it, the middle of the corners.
// The section ids are the contract with cuts.js (see the list at the top of that file): each id below is the id of a section in
// that animal's entry in cuts-data.js. A new drawing replaces a block here and keeps its ids. Sections with no polygon still
// show in the list. Draw outlines only: the page colors them from the design tokens (css/cuts.css).
// Several drawings are the same silhouette changed a little (the veal from the beef, the goat and mutton from the lamb, the boar
// from the pig, the elk, moose, caribou and antelope from the deer, the yak and water buffalo from the bison, the hare from the
// rabbit, and the small and large birds from one bird). Each is its own block, so each can be redrawn alone.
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
  // PLACEHOLDER: a dummy calf, the beef drawing made smaller. Sections: shoulder, rib, loin, sirloin, leg, breast, shank, plate, flank.
  veal: {
    placeholder: true,
    body: '<path d="M130,92 Q92,96 52,138 Q36,160 52,176 Q92,174 130,160"/><circle cx="84" cy="130" r="3" fill="currentColor"/><path d="M568,110 Q588,120 590,160"/>',
    regions: {
      'veal-shoulder': { pts: '147,112 201,92 244,92 239,173 147,173' },
      'veal-rib': { pts: '244,92 316,92 314,173 239,173' },
      'veal-loin': { pts: '316,92 372,92 370,173 314,173' },
      'veal-sirloin': { pts: '372,92 437,92 435,173 370,173' },
      'veal-leg': { pts: '437,92 502,94 536,124 541,182 527,222 516,290 460,290 446,222 431,218 435,173', at: [491, 200] },
      'veal-breast': { pts: '147,173 214,173 210,222 165,222 147,209' },
      'veal-shank': { pts: '165,222 210,222 206,290 170,290', at: [188, 261] },
      'veal-plate': { pts: '214,173 314,173 311,222 210,222' },
      'veal-flank': { pts: '314,173 435,173 431,218 311,222' },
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
  // PLACEHOLDER: a dummy wild boar: the pig with tusks and a bristled back.
  boar: {
    placeholder: true,
    body: '<path d="M130,105 Q92,108 60,140 Q48,160 62,172 Q96,170 128,165"/><circle cx="92" cy="132" r="3" fill="currentColor"/><path d="M70,150 Q58,138 66,126 M80,160 Q70,176 82,182"/><path d="M148,200 L144,262 L186,262 L192,200"/><path d="M150,88 L158,76 L168,88 L180,76 L190,88 L204,78 L216,88"/><path d="M526,176 Q548,170 550,150"/>',
    regions: {
      'boar-whole': { pts: '60,140 130,100 175,86 400,86 480,84 522,110 540,175 512,205 504,272 442,272 430,206 236,204 192,262 142,262 148,204 128,166 70,172', at: [100, 214] },
      'boar-shoulder': { pts: '130,105 175,88 240,88 236,200 140,200 128,165' },
      'boar-rib': { pts: '240,88 310,88 308,150 236,150' },
      'boar-loin': { pts: '310,88 400,88 398,150 308,150' },
      'boar-belly': { pts: '236,150 398,150 398,200 236,200' },
      'boar-leg': { pts: '400,88 480,86 520,112 530,175 512,205 502,270 444,270 430,205 398,200', at: [470, 160] },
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
  // PLACEHOLDER: a dummy older sheep: the lamb drawing with horns.
  mutton: {
    placeholder: true,
    body: '<path d="M130,105 Q100,100 72,118 Q56,138 74,156 Q100,160 128,150"/><circle cx="96" cy="124" r="3" fill="currentColor"/><path d="M82,106 Q62,92 68,80"/><path d="M526,150 Q546,150 548,130"/><path d="M88,104 Q70,84 86,76 Q98,84 92,100"/>',
    regions: {
      'mutton-whole': { pts: '42,120 84,100 162,86 388,86 469,84 508,112 521,175 500,205 490,262 433,262 421,205 221,200 178,262 132,262 126,200 113,176 53,160', at: [88, 196] },
      'mutton-shoulder': { pts: '115,105 162,88 224,88 221,150 115,150' },
      'mutton-rack': { pts: '224,88 304,88 302,150 221,150' },
      'mutton-loin': { pts: '304,88 388,88 386,150 302,150' },
      'mutton-leg': { pts: '388,88 469,86 508,112 517,175 500,205 490,262 433,262 421,205 386,200', at: [456, 160] },
      'mutton-breast': { pts: '115,150 302,150 300,200 126,200 113,175' },
      'mutton-shank': { pts: '132,200 178,200 173,262 136,262', at: [155, 236] },
    },
  },
  // PLACEHOLDER: a dummy goat: the lamb drawing with straight horns and a beard.
  goat: {
    placeholder: true,
    body: '<path d="M130,105 Q100,100 72,118 Q56,138 74,156 Q100,160 128,150"/><circle cx="96" cy="124" r="3" fill="currentColor"/><path d="M92,106 L84,70 M104,104 L108,66"/><path d="M76,152 Q72,172 80,178"/><path d="M526,150 Q546,150 548,130"/>',
    regions: {
      'goat-whole': { pts: '60,120 100,100 175,86 392,86 470,84 508,112 520,175 500,205 490,262 436,262 424,205 232,200 190,262 146,262 140,200 128,176 70,160', at: [104, 196] },
      'goat-shoulder': { pts: '130,105 175,88 235,88 232,150 130,150' },
      'goat-rack': { pts: '235,88 312,88 310,150 232,150' },
      'goat-loin': { pts: '312,88 392,88 390,150 310,150' },
      'goat-leg': { pts: '392,88 470,86 508,112 516,175 500,205 490,262 436,262 424,205 390,200', at: [458, 160] },
      'goat-breast': { pts: '130,150 310,150 308,200 140,200 128,175' },
      'goat-shank': { pts: '146,200 190,200 186,262 150,262', at: [168, 236] },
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
  // PLACEHOLDER: a dummy duck (flat bill, low and round).
  duck: {
    placeholder: true,
    body: '<circle cx="168" cy="118" r="18"/><path d="M152,122 Q126,120 122,130 Q140,134 152,130"/><circle cx="164" cy="112" r="3" fill="currentColor"/><path d="M200,150 Q190,134 176,134"/><path d="M406,150 Q430,140 440,124"/><path d="M360,270 L342,288 H368 M384,270 L388,288 H410"/>',
    regions: {
      'bird-breast': { pts: '170,146 250,118 320,118 320,167 180,176' },
      'bird-body': { pts: '180,176 320,167 320,214 240,216 176,194' },
      'bird-wing': { pts: '320,118 395,124 405,167 320,167' },
      'bird-thigh': { pts: '320,167 405,167 408,214 350,218 320,214', at: [364, 196] },
      'bird-drumstick': { pts: '350,218 408,214 420,231 395,282 365,282 350,244', at: [385, 252] },
    },
  },
  // PLACEHOLDER: a dummy goose (long neck, big bill).
  goose: {
    placeholder: true,
    body: '<circle cx="120" cy="52" r="15"/><path d="M106,50 L84,54 L106,60"/><circle cx="116" cy="47" r="3" fill="currentColor"/><path d="M130,62 Q170,70 176,110 M118,66 Q150,86 168,128"/><path d="M406,140 Q432,134 444,116"/><path d="M366,288 L348,304 H374 M388,288 L392,304 H414"/>',
    regions: {
      'bird-breast': { pts: '164,139 248,108 321,108 321,162 174,171' },
      'bird-body': { pts: '174,171 321,162 321,212 237,215 170,191' },
      'bird-wing': { pts: '321,108 400,116 410,162 321,162' },
      'bird-thigh': { pts: '321,162 410,162 413,212 352,217 321,212', at: [367, 193] },
      'bird-drumstick': { pts: '352,217 413,212 426,231 400,286 368,286 352,244', at: [389, 254] },
    },
  },
  // PLACEHOLDER: a dummy guinea fowl (small head, round body).
  guineafowl: {
    placeholder: true,
    body: '<circle cx="152" cy="116" r="14"/><path d="M138,114 L122,120 L138,126"/><circle cx="148" cy="111" r="2.5" fill="currentColor"/><path d="M142,102 L152,96 L160,104"/><path d="M405,130 Q430,128 440,150"/><path d="M366,286 L356,298 M380,286 L382,298"/>',
    regions: {
      'bird-breast': { pts: '183,142 255,112 318,112 318,164 192,173' },
      'bird-body': { pts: '192,173 318,164 318,214 246,216 188,193' },
      'bird-wing': { pts: '318,112 386,119 394,164 318,164' },
      'bird-thigh': { pts: '318,164 394,164 397,214 345,218 318,214', at: [358, 195] },
      'bird-drumstick': { pts: '345,218 397,214 408,232 386,286 358,286 345,245', at: [376, 254] },
    },
  },
  // PLACEHOLDER: a dummy quail (small, round, plume on the head).
  quail: {
    placeholder: true,
    body: '<circle cx="160" cy="124" r="13"/><path d="M147,122 L134,128 L147,132"/><circle cx="156" cy="120" r="2.5" fill="currentColor"/><path d="M158,111 Q154,96 164,92"/><path d="M405,140 Q424,138 430,152"/><path d="M366,286 L358,296 M378,286 L380,296"/>',
    regions: {
      'bird-breast': { pts: '219,169 281,143 336,143 336,188 226,196' },
      'bird-body': { pts: '226,196 336,188 336,231 273,234 223,213' },
      'bird-wing': { pts: '336,143 394,149 402,188 336,188' },
      'bird-thigh': { pts: '336,188 402,188 404,231 359,235 336,231', at: [370, 215] },
      'bird-drumstick': { pts: '359,235 404,231 414,247 394,294 371,294 359,259', at: [386, 266] },
    },
  },
  // PLACEHOLDER: a dummy pheasant (small head, very long tail).
  pheasant: {
    placeholder: true,
    body: '<circle cx="152" cy="116" r="13"/><path d="M139,114 L124,120 L139,126"/><circle cx="148" cy="111" r="2.5" fill="currentColor"/><path d="M406,126 Q500,120 560,168 M406,138 Q490,150 548,196"/><path d="M366,286 L356,298 M380,286 L382,298"/>',
    regions: {
      'bird-breast': { pts: '183,146 255,117 318,117 318,168 192,177' },
      'bird-body': { pts: '192,177 318,168 318,217 246,219 188,197' },
      'bird-wing': { pts: '318,117 386,124 394,168 318,168' },
      'bird-thigh': { pts: '318,168 394,168 397,217 345,221 318,217', at: [358, 198] },
      'bird-drumstick': { pts: '345,221 397,217 408,234 386,287 358,287 345,248', at: [376, 256] },
    },
  },
  // PLACEHOLDER: a dummy partridge (small and round).
  partridge: {
    placeholder: true,
    body: '<circle cx="158" cy="122" r="14"/><path d="M144,120 L130,126 L144,132"/><circle cx="154" cy="117" r="2.5" fill="currentColor"/><path d="M405,138 Q428,136 436,152"/><path d="M366,286 L358,298 M378,286 L380,298"/>',
    regions: {
      'bird-breast': { pts: '207,161 273,134 330,134 330,182 216,190' },
      'bird-body': { pts: '216,190 330,182 330,227 265,229 212,208' },
      'bird-wing': { pts: '330,134 392,141 400,182 330,182' },
      'bird-thigh': { pts: '330,182 400,182 403,227 355,231 330,227', at: [366, 209] },
      'bird-drumstick': { pts: '355,231 403,227 412,243 392,292 367,292 355,255', at: [384, 264] },
    },
  },
  // PLACEHOLDER: a dummy squab (small head, plump breast).
  squab: {
    placeholder: true,
    body: '<circle cx="158" cy="120" r="12"/><path d="M146,118 L134,122 L146,126"/><circle cx="154" cy="116" r="2.5" fill="currentColor"/><path d="M405,140 Q426,142 432,160"/><path d="M366,286 L360,296 M378,286 L380,296"/>',
    regions: {
      'bird-breast': { pts: '217,163 279,136 334,136 334,184 224,192' },
      'bird-body': { pts: '224,192 334,184 334,229 271,231 221,210' },
      'bird-wing': { pts: '334,136 392,143 400,184 334,184' },
      'bird-thigh': { pts: '334,184 400,184 402,229 357,233 334,229', at: [368, 211] },
      'bird-drumstick': { pts: '357,233 402,229 412,245 392,294 369,294 357,257', at: [384, 266] },
    },
  },
  // PLACEHOLDER: a dummy ostrich (very long neck, long legs).
  ostrich: {
    placeholder: true,
    body: '<circle cx="132" cy="26" r="14"/><path d="M118,24 L96,28 L118,34"/><circle cx="128" cy="22" r="3" fill="currentColor"/><path d="M142,36 Q170,70 176,126 M128,40 Q152,76 168,150"/><path d="M406,126 Q440,110 452,90 M406,140 Q444,140 458,120"/><path d="M372,285 L368,306 M386,285 L392,306"/>',
    regions: {
      'bird-breast': { pts: '157,126 245,96 322,96 322,148 168,157' },
      'bird-body': { pts: '168,157 322,148 322,198 234,200 164,177' },
      'bird-wing': { pts: '322,96 404,103 416,148 322,148' },
      'bird-thigh': { pts: '322,148 416,148 419,198 355,202 322,198', at: [370, 179] },
      'bird-drumstick': { pts: '355,202 419,198 432,216 404,270 372,270 355,229', at: [394, 238] },
    },
  },
  // PLACEHOLDER: a dummy emu (long neck, shaggy body, long legs).
  emu: {
    placeholder: true,
    body: '<circle cx="136" cy="40" r="13"/><path d="M123,38 L104,42 L123,46"/><circle cx="132" cy="36" r="3" fill="currentColor"/><path d="M146,50 Q172,80 176,130 M132,54 Q154,84 168,150"/><path d="M406,150 Q420,142 430,156"/><path d="M372,285 L368,306 M386,285 L392,306"/>',
    regions: {
      'bird-breast': { pts: '164,129 248,98 321,98 321,152 174,161' },
      'bird-body': { pts: '174,161 321,152 321,202 237,205 170,181' },
      'bird-wing': { pts: '321,98 400,106 410,152 321,152' },
      'bird-thigh': { pts: '321,152 410,152 413,202 352,207 321,202', at: [367, 183] },
      'bird-drumstick': { pts: '352,207 413,202 426,221 400,276 368,276 352,234', at: [389, 244] },
    },
  },
  // PLACEHOLDER: a dummy deer.
  venison: {
    placeholder: true,
    body: '<path d="M128,84 Q110,60 92,62 Q70,66 62,84 Q64,96 90,98 Q112,98 128,104"/><circle cx="84" cy="76" r="3" fill="currentColor"/><path d="M96,62 L92,30 M92,44 L72,34 M96,58 L112,32 M108,44 L128,38"/><path d="M236,200 L232,272 M262,200 L262,272"/><path d="M484,206 L480,274 M456,200 L452,274"/><path d="M526,128 Q540,118 542,132"/>',
    regions: {
      'venison-neck': { pts: '128,84 178,92 222,112 216,180 168,168' },
      'venison-shoulder': { pts: '222,112 292,108 290,200 214,196 216,180' },
      'venison-rib': { pts: '292,108 372,108 370,196 290,200' },
      'venison-loin': { pts: '372,108 440,110 438,198 370,196' },
      'venison-leg': { pts: '440,110 500,108 530,140 526,200 506,262 470,262 456,200 438,198' },
    },
  },
  // PLACEHOLDER: a dummy elk: the deer with a large antler rack.
  elk: {
    placeholder: true,
    body: '<path d="M128,84 Q110,60 92,62 Q70,66 62,84 Q64,96 90,98 Q112,98 128,104"/><circle cx="84" cy="76" r="3" fill="currentColor"/><path d="M96,62 L84,26 M90,44 L66,38 M90,36 L72,18 M100,58 L116,22 M108,40 L134,34 M110,32 L128,12"/><path d="M236,200 L232,272 M262,200 L262,272"/><path d="M484,206 L480,274 M456,200 L452,274"/><path d="M526,128 Q540,118 542,132"/>',
    regions: {
      'elk-neck': { pts: '118,84 171,92 217,112 211,180 160,168' },
      'elk-shoulder': { pts: '217,112 292,108 289,200 209,196 211,180' },
      'elk-rib': { pts: '292,108 376,108 374,196 289,200' },
      'elk-loin': { pts: '376,108 448,110 446,198 374,196' },
      'elk-leg': { pts: '448,110 512,108 544,140 540,200 518,262 480,262 465,200 446,198' },
    },
  },
  // PLACEHOLDER: a dummy moose: the deer, heavier, with broad antlers.
  moose: {
    placeholder: true,
    body: '<path d="M128,84 Q110,60 92,62 Q70,66 62,84 Q64,96 90,98 Q112,98 128,104"/><circle cx="84" cy="76" r="3" fill="currentColor"/><path d="M96,62 L70,40 L52,46 L60,26 L78,30 M104,60 L130,38 L150,44 L142,24 L124,28"/><path d="M236,200 L232,272 M262,200 L262,272"/><path d="M484,206 L480,274 M456,200 L452,274"/><path d="M526,128 Q540,118 542,132"/>',
    regions: {
      'moose-neck': { pts: '118,69 171,78 217,99 211,173 160,160' },
      'moose-shoulder': { pts: '217,99 292,95 289,194 209,190 211,173' },
      'moose-rib': { pts: '292,95 376,95 374,190 289,194' },
      'moose-loin': { pts: '376,95 448,97 446,192 374,190' },
      'moose-leg': { pts: '448,97 512,95 544,130 540,194 518,261 480,261 465,194 446,192' },
    },
  },
  // PLACEHOLDER: a dummy caribou: the deer with branching antlers.
  caribou: {
    placeholder: true,
    body: '<path d="M128,84 Q110,60 92,62 Q70,66 62,84 Q64,96 90,98 Q112,98 128,104"/><circle cx="84" cy="76" r="3" fill="currentColor"/><path d="M96,62 L90,24 M90,40 L70,30 M90,30 L84,10 M100,58 L116,22 M110,40 L134,34"/><path d="M236,200 L232,272 M262,200 L262,272"/><path d="M484,206 L480,274 M456,200 L452,274"/><path d="M526,128 Q540,118 542,132"/>',
    regions: {
      'caribou-neck': { pts: '131,84 180,92 224,112 218,180 171,168' },
      'caribou-shoulder': { pts: '224,112 292,108 290,200 216,196 218,180' },
      'caribou-rib': { pts: '292,108 371,108 369,196 290,200' },
      'caribou-loin': { pts: '371,108 437,110 435,198 369,196' },
      'caribou-leg': { pts: '437,110 496,108 525,140 521,200 502,262 467,262 453,200 435,198' },
    },
  },
  // PLACEHOLDER: a dummy antelope: the deer with two straight horns.
  antelope: {
    placeholder: true,
    body: '<path d="M128,84 Q110,60 92,62 Q70,66 62,84 Q64,96 90,98 Q112,98 128,104"/><circle cx="84" cy="76" r="3" fill="currentColor"/><path d="M92,64 L82,22 M104,62 L112,24"/><path d="M236,200 L232,272 M262,200 L262,272"/><path d="M484,206 L480,274 M456,200 L452,274"/><path d="M526,128 Q540,118 542,132"/>',
    regions: {
      'antelope-neck': { pts: '128,95 178,103 222,121 216,185 168,174' },
      'antelope-shoulder': { pts: '222,121 292,118 290,204 214,200 216,185' },
      'antelope-rib': { pts: '292,118 372,118 370,200 290,204' },
      'antelope-loin': { pts: '372,118 440,120 438,202 370,200' },
      'antelope-leg': { pts: '440,120 500,118 530,148 526,204 506,262 470,262 456,204 438,202' },
    },
  },
  // PLACEHOLDER: a dummy bison.
  bison: {
    placeholder: true,
    body: '<path d="M124,150 Q96,130 70,146 Q54,166 70,184 Q96,190 124,176"/><circle cx="88" cy="154" r="3" fill="currentColor"/><path d="M80,140 Q66,120 78,112"/><path d="M168,205 L164,274 H196 L196,205"/><path d="M450,215 L452,278 H486"/><path d="M522,134 Q542,150 540,190"/>',
    regions: {
      'bison-front': { pts: '124,150 150,92 200,66 260,72 262,205 150,205 124,176', at: [200, 150] },
      'bison-rib': { pts: '260,72 335,90 338,200 262,205' },
      'bison-loin': { pts: '335,90 410,98 408,205 338,200' },
      'bison-round': { pts: '410,98 485,104 522,134 526,190 508,215 498,280 450,280 440,215 408,205', at: [474, 180] },
    },
  },
  // PLACEHOLDER: a dummy yak: the bison with long horns and a long skirt of hair.
  yak: {
    placeholder: true,
    body: '<path d="M124,150 Q96,130 70,146 Q54,166 70,184 Q96,190 124,176"/><circle cx="88" cy="154" r="3" fill="currentColor"/><path d="M80,140 Q60,126 56,108 M90,138 Q104,120 100,102"/><path d="M168,205 Q150,230 160,262 M200,205 Q214,232 204,262"/><path d="M168,205 L164,274 H196 L196,205"/><path d="M450,215 L452,278 H486"/><path d="M522,134 Q542,150 540,190"/>',
    regions: {
      'yak-front': { pts: '124,155 150,99 200,74 260,80 262,208 150,208 124,180', at: [200, 155] },
      'yak-rib': { pts: '260,80 335,97 338,203 262,208' },
      'yak-loin': { pts: '335,97 410,105 408,208 338,203' },
      'yak-round': { pts: '410,105 485,111 522,139 526,193 508,217 498,280 450,280 440,217 408,208', at: [474, 184] },
    },
  },
  // PLACEHOLDER: a dummy water buffalo: the bison without the hump and with swept horns.
  buffalo: {
    placeholder: true,
    body: '<path d="M124,150 Q96,130 70,146 Q54,166 70,184 Q96,190 124,176"/><circle cx="88" cy="154" r="3" fill="currentColor"/><path d="M78,146 Q50,134 52,114 M92,142 Q116,128 110,106"/><path d="M168,205 L164,274 H196 L196,205"/><path d="M450,215 L452,278 H486"/><path d="M522,134 Q542,150 540,190"/>',
    regions: {
      'buffalo-front': { pts: '124,159 150,105 200,80 260,86 262,211 150,211 124,184', at: [200, 159] },
      'buffalo-rib': { pts: '260,86 335,103 338,206 262,211' },
      'buffalo-loin': { pts: '335,103 410,110 408,211 338,206' },
      'buffalo-round': { pts: '410,110 485,116 522,144 526,197 508,220 498,281 450,281 440,220 408,211', at: [474, 187] },
    },
  },
  // PLACEHOLDER: a dummy rabbit.
  rabbit: {
    placeholder: true,
    body: '<circle cx="128" cy="150" r="30"/><circle cx="116" cy="144" r="3" fill="currentColor"/><path d="M122,122 Q108,60 126,56 Q140,66 136,122 M140,120 Q148,64 166,66 Q172,80 156,126"/><path d="M98,152 L88,156"/><circle cx="508" cy="190" r="12"/>',
    regions: {
      'rabbit-foreleg': { pts: '160,196 222,190 226,268 166,270', at: [194, 236] },
      'rabbit-body': { pts: '222,180 404,176 402,268 226,268 222,190' },
      'rabbit-saddle': { pts: '215,128 400,120 404,176 222,180 215,150' },
      'rabbit-hind': { pts: '404,120 470,126 504,170 498,250 470,272 402,268 404,176', at: [452, 200] },
    },
  },
  // PLACEHOLDER: a dummy hare: the rabbit with longer ears.
  hare: {
    placeholder: true,
    body: '<circle cx="128" cy="150" r="30"/><circle cx="116" cy="144" r="3" fill="currentColor"/><path d="M122,122 Q96,50 118,40 Q138,52 136,122 M140,120 Q152,48 174,52 Q182,72 156,126"/><path d="M98,152 L88,156"/><circle cx="508" cy="190" r="12"/>',
    regions: {
      'hare-foreleg': { pts: '154,203 219,197 223,272 161,274', at: [190, 241] },
      'hare-body': { pts: '219,188 408,184 406,272 223,272 219,197' },
      'hare-saddle': { pts: '212,138 404,130 408,184 219,188 212,159' },
      'hare-hind': { pts: '408,130 477,136 512,178 506,255 477,276 406,272 408,184', at: [458, 207] },
    },
  },
  // PLACEHOLDER: a dummy alligator in profile.
  alligator: {
    placeholder: true,
    body: '<circle cx="118" cy="146" r="4" fill="currentColor"/><path d="M70,190 L78,182 L88,190 L98,182 L108,190 L118,182 L128,190 L138,182 L148,190"/><path d="M232,136 L240,126 L250,136 L262,124 L272,136 L284,122 L296,134 L310,122 L322,134 L334,124 L346,134"/><path d="M204,206 L198,244 H232 M262,206 L258,242"/><path d="M360,206 L356,246"/>',
    regions: {
      'alligator-head': { pts: '60,170 72,150 130,140 176,142 180,206 100,206 66,192' },
      'alligator-neck': { pts: '176,142 226,138 228,206 180,206' },
      'alligator-back': { pts: '226,138 358,134 358,170 228,172' },
      'alligator-ribs': { pts: '228,172 358,170 356,206 228,206' },
      'alligator-tail': { pts: '358,134 470,148 560,182 470,194 356,206' },
      'alligator-leg': { pts: '340,206 392,202 400,246 346,250', at: [370, 232] },
    },
  },
  // PLACEHOLDER: a dummy kangaroo, upright.
  kangaroo: {
    placeholder: true,
    body: '<circle cx="140" cy="62" r="22"/><circle cx="132" cy="56" r="3" fill="currentColor"/><path d="M122,48 L110,22 M140,42 L150,16"/><path d="M160,74 Q166,90 168,100"/><path d="M172,160 L150,190 L170,196 M170,160 L178,194"/><path d="M330,268 L300,272 H356"/>',
    regions: {
      'kangaroo-shoulder': { pts: '165,100 235,92 245,160 172,160' },
      'kangaroo-loin': { pts: '235,92 320,100 330,170 245,160' },
      'kangaroo-leg': { pts: '320,100 380,120 400,200 384,262 330,268 318,200 330,170', at: [356, 200] },
      'kangaroo-tail': { pts: '396,196 470,224 560,262 536,282 420,262 398,240', at: [470, 250] },
    },
  },
  // PLACEHOLDER: a dummy frog, crouched.
  frog: {
    placeholder: true,
    body: '<circle cx="190" cy="140" r="26"/><circle cx="178" cy="124" r="6"/><circle cx="198" cy="122" r="6"/><circle cx="178" cy="124" r="2" fill="currentColor"/><path d="M150,200 L196,200 L220,236 L184,270 L148,250Z"/><path d="M148,250 L128,266 M184,270 L170,286"/>',
    regions: {
      'frog-body': { pts: '200,160 290,140 380,150 384,232 220,236 196,200' },
      'frog-leg': { pts: '380,150 460,130 520,170 530,250 470,272 384,232', at: [460, 214] },
    },
  },
  // PLACEHOLDER: a dummy fish.
  fish: {
    placeholder: true,
    body: '<path d="M440,128 L498,98 Q484,155 498,212 L440,184"/><path d="M270,102 Q300,70 340,100"/><path d="M300,214 Q320,240 350,212"/><circle cx="130" cy="150" r="5" fill="currentColor"/><path d="M184,130 Q196,156 184,184"/>',
    regions: {
      'fish-head': { pts: '84,160 130,118 180,102 186,212 128,204' },
      'fish-collar': { pts: '180,102 228,100 230,214 186,212' },
      'fish-fillet': { pts: '228,100 400,110 398,160 230,160' },
      'fish-belly': { pts: '230,160 398,160 396,208 230,214' },
      'fish-tail': { pts: '400,110 440,128 442,184 396,208 398,160' },
    },
  },
  // PLACEHOLDER: a dummy thick side of fish seen from above, in two pieces.
  side: {
    placeholder: true,
    body: '<path d="M120,120 Q96,160 120,208"/><path d="M480,118 Q510,156 478,192"/><path d="M130,150 Q300,130 470,150"/>',
    regions: {
      'side-thick': { pts: '120,120 300,100 304,200 120,208', at: [210, 160] },
      'side-center': { pts: '304,100 480,118 478,192 304,200', at: [392, 156] },
    },
  },
};
