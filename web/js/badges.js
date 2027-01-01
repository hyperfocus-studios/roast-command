// Badges for the Record page: one emblem per award, by award id. This file is the source: edit the art here.
// Emblems are drawn around 0,0 and stay within about 40 units of it. Every color is a class (css/badges.css), so a
// badge not yet earned can turn into a plain drawing in the theme's own ink. Text on the page carries the meaning.
//   c cream  g gold  r red  o orange  b blue  v green  s steel  k the field behind the emblem  (l* = the same as a line)
import { CUTS } from './icons.js';

const f1 = n => +n.toFixed(1);
const at = (x, y, art, rot = 0, s = 1) => `<g transform="translate(${x} ${y})${rot ? ` rotate(${rot})` : ''}${s !== 1 ? ` scale(${s})` : ''}">${art}</g>`;
const p = (c, d) => `<path class="${c}" d="${d}"/>`;
const ln = (c, w, d) => `<path class="l${c}" stroke-width="${w}" d="${d}"/>`;
const dot = (c, x, y, r) => `<circle class="${c}" cx="${x}" cy="${y}" r="${r}"/>`;
const hoop = (c, x, y, r, w) => `<circle class="l${c}" cx="${x}" cy="${y}" r="${r}" stroke-width="${w}"/>`;
const box = (c, x, y, w, h, r = 0) => `<rect class="${c}" x="${x}" y="${y}" width="${w}" height="${h}" rx="${r}"/>`;
const word = (c, x, y, size, t) => `<text class="${c} badge-word" x="${x}" y="${y}" font-size="${size}" text-anchor="middle">${t}</text>`;
const around = (n, r, art, from = 0) => Array.from({ length: n }, (_, i) => `<g transform="rotate(${f1(from + i * 360 / n)}) translate(0 ${-r})">${art}</g>`).join('');
const star = (c, x, y, r) => p(c, 'M' + Array.from({ length: 10 }, (_, i) => {
  const a = i * Math.PI / 5, q = i % 2 ? r * .42 : r;
  return `${f1(x + q * Math.sin(a))} ${f1(y - q * Math.cos(a))}`;
}).join('L') + 'Z');

// shared pieces
const probe = (len = 60, c = 'c') => p(c, `M-5 ${-len / 2 + 2}l2-2h6l2 2v${len * .36}h-10z`) + p(c, `M-2 ${-len / 2 + len * .36 + 4}h4V${len / 2 - 7}L0 ${len / 2}l-2-7z`) +
  ln('k', 1.6, `M-5 ${f1(-len / 2 + 7)}h10M-5 ${f1(-len / 2 + len * .36 - 3)}h10`);
const fork = c => p(c, 'M-7-34v14q0 6 5 7V32q0 3 2 3t2-3V-13q5-1 5-7v-14h-3v13h-2.5v-13h-3v13H-4v-13z');
const knife = c => p(c, 'M-3-35q9 8 8 30h-8zM-3-3h7v35q0 3-3.5 3T-3 32z');
const carver = c => p(c, 'M-6-36q12 12 11 38h-11z') + p(c, 'M-6 5h11v3h-11zM-4 10h7l1 22q-4.5 5-9 0z');
const flame = (c, inner) => p(c, 'M2-36C6-22 22-15 22 6 22 22 12 32 0 32S-22 22-22 7C-22-3-16-9-13-17-9-13-8-9-7-6 0-13 3-23 2-36z') +
  (inner ? p(inner, 'M1-6C4 3 11 6 11 16 11 23 6 28 0 28S-11 23-11 16C-11 10-7 8-6 3-3 5-2 7-2 9 1 5 2 0 1-6z') : '');
// the approved cut drawings, on a solid backing so the gaps in the drawing read as shadow
const MEAT = { prime_rib: 'M22 47q10-6 18 6 8 14 5 27-3 8-12 4Q22 78 18 64q-1-11 4-17z' };
const cut = (id, w, x = 0, y = 0) => `<g transform="translate(${x - w / 2} ${y - w / 2}) scale(${f1(w * 100 / 96) / 100})"><path class="k lk" stroke-width="7" d="${CUTS[id]}"/>` +
  (MEAT[id] ? p('r', MEAT[id]) : '') + `<path class="c" fill-rule="evenodd" d="${CUTS[id]}"/></g>`;
const rays = (n, r1, r2, w, c = 'g', from = 0) => around(n, 0, p(c, `M${-w} ${-r1}L0 ${-r2}L${w} ${-r1}z`), from);
const leafBranch = (side, c = 'g') => {
  let out = ln(c, 2, `M${side * 4} 36Q${side * 36} 28 ${side * 33}-10`);
  for (const [x, y, a] of [[14, 33, 70], [24, 26, 48], [31, 16, 28], [34, 4, 8], [33, -9, -8]]) out += at(side * x, y, p(c, 'M0 0Q-7-8 0-17 7-8 0 0z'), side * (a + 24), .8) + at(side * x, y, p(c, 'M0 0Q-6-7 0-15 6-7 0 0z'), side * (a - 55), .75);
  return out;
};
const page = (top = 'r') => box('c', -30, -28, 60, 58, 4) + p(top, 'M-30-14v-10q0-4 4-4h52q4 0 4 4v10z') + box('s', -19, -35, 5, 13, 2) + box('s', 14, -35, 5, 13, 2);
const ticket = (c, pts) => pts.map(([x, y]) => ln(c, 4.5, `M${x - 6} ${y}l4.5 5 8-10`)).join('');
const ovenBox = inside => box('c', -33, -33, 66, 66, 5) + box('k', -28, -17, 56, 43, 3) + dot('k', -23, -25, 3) + dot('k', -13, -25, 3) + box('r', 4, -28, 23, 6, 1) + inside;
const dial = (r, ticks = 12) => dot('c', 0, 0, r) + around(ticks, r - 6, box('k', -1.2, -3, 2.4, 6));
const ribbonBar = stripes => box('k', -29, 24, 58, 15, 2) + stripes.map((c, i) => box(c, f1(-27 + i * 54 / stripes.length), 26, f1(54 / stripes.length + .1), 11)).join('');
const campaign = (id, w, stripes) => cut(id, w, 0, -9) + ribbonBar(stripes);
const flakeArm = p('c', 'M-1.3-31L0-39l1.3 8v18h-2.6z') + box('c', -3, -19, 6, 12, 1) + ln('k', .9, 'M-3-16h6M-3-9h6') + ln('c', 2.6, 'M-7.5-26L0-21.5 7.5-26M-5-33L0-29.5 5-33');
const tulip = c => ln('v', 3, 'M0 0V34') + p('v', 'M0 30Q-13 24-13 10-2 16 0 30z') + p(c, 'M-10-15l5 5 5-9 5 9 5-5V-3Q10 6 0 6T-10-3z');

export const EMBLEMS = {
  // service
  'first-service': star('g', 0, -29, 9) + cut('prime_rib', 50, 0, 2) + p('c', 'M-36 25h72q-3 9-14 9h-44q-11 0-14-9z'),
  'service-medal': p('r', 'M-17-40h34v24L0-5l-17-11z') + p('c', 'M-6-40h12v31L0-5l-6-4z') + dot('g', 0, 15, 22) + hoop('k', 0, 15, 17.5, 1.6) + at(0, 15, fork('k'), 38, .4) + at(0, 15, knife('k'), -38, .4),
  'months-aboard': page('b') + hoop('k', 0, -5, 4, 3) + ln('k', 4, 'M0-1V22M-8 5H8') + ln('k', 4, 'M-15 11Q-13 23 0 24 13 23 15 11') + p('k', 'M-20 14l5-8 6 7zM20 14l-5-8-6 7z'),
  'weekly-streak': at(0, -9, flame('o', 'g'), 0, .84) + Array.from({ length: 7 }, (_, i) => dot('g', -30 + i * 10, 30, 3.8)).join(''),
  'double-header': at(-20, -27, dot('g', 0, 0, 7) + rays(8, 9, 14, 2.4)) + at(21, -27, p('c', 'M4-12A12 12 0 1 0 11 6 10 10 0 0 1 4-12z')) + [-19, 19].map(x => at(x, 15, dot('g', 0, -20, 3.4) + p('c', 'M-15 0Q-15-17 0-17T15 0z') + box('c', -18, 3, 36, 5, 2) + ln('k', 2, 'M-9-4Q-8-11-2-12'))).join('') + box('g', -38, 27, 76, 4, 1),
  'back-at-the-grill': ln('g', 5, 'M-25-17Q-18-35 2-35 22-35 27-20') + p('g', 'M18-22l18-4-6 15z') + p('c', 'M-26-3Q-24-24 0-24T26-3z') + box('k', -6, -29, 12, 3) + box('c', -6, -28, 12, 5, 2) + p('c', 'M-26 1h52Q24 17 9 19H-9Q-24 17-26 1z') + ln('c', 4, 'M-11 18l-10 19M11 18l10 19M-14 29h28') + ln('k', 2, 'M-12-9h9'),
  'intercalary-service': page('r') + word('k', 0, 20, 32, '29') + ln('g', 5, 'M-37 5Q-39-39-2-39 24-39 33-20') + p('g', 'M24-20l17-5-4 16z'),
  'ill-omened-service': dot('g', 0, -2, 37) + p('k', 'M-14 32Q-20 8-7-5L-12-28-2-20h8l9-9-1 20Q12-1 9 3 21 14 18 32z') + ln('k', 5, 'M-10 29Q-29 30-27 14-26 6-20 8') + p('g', 'M-5-14l6 3-5 2zM11-14l-6 3 5 2z') + word('c', 2, 27, 17, '13'),
  'long-weekend-campaign': star('g', -23, -25, 8) + star('g', 0, -32, 8) + star('g', 23, -25, 8) + p('c', 'M0-18L36 30h-72z') + p('k', 'M0-6L11 30h-22z') + at(0, 20, flame('o', 'g'), 0, .3) + ln('c', 3, 'M-39 32h78') + ln('k', 1.6, 'M0-18v12'),
  // accuracy
  'forecast-commendation': ln('c', 4, 'M-32-30V28H34') + ln('b', 4, 'M-28 23Q-14 20-6 7') + `<path class="lg" stroke-width="4" stroke-dasharray="6 4" d="M-6 7Q4-10 18-16"/>` + dot('c', -6, 7, 5) + star('g', 24, -19, 13) + ln('c', 2, 'M-18 28v5M-4 28v5M10 28v5M24 28v5'),
  'inside-the-window': box('c', -31, -35, 62, 62, 2) + box('b', -25, -29, 23, 23) + box('b', 2, -29, 23, 23) + box('b', -25, -2, 23, 23) + box('b', 2, -2, 23, 23) + box('c', -36, 27, 72, 7, 2) + hoop('k', 0, -4, 20, 3) + dot('g', 0, -4, 18.5) + ln('k', 3.4, 'M0-15V-4l8 5'),
  'prompt-pull': p('c', 'M-36-34h40v7h-33v50H4v7h-40z') + cut('prime_rib', 48, 5, -11) + p('g', 'M-20 16h32v-8l22 14-22 14v-8h-32z'),
  'early-call': p('o', 'M-22 21a22 22 0 0 1 44 0z') + at(0, 21, [-72, -48, 48, 72].map(a => `<g transform="rotate(${a})">${box('g', -2, -39, 4, 11, 1)}</g>`).join('')) + box('c', -38, 23, 76, 4, 1) + box('c', -24, 31, 48, 3, 1) +
    at(0, -9, p('k lk', 'M-28-3H4Q16-4 26-15v30Q16 4 4 3h-32z') + p('g', 'M-28-3H4Q16-4 26-15v30Q16 4 4 3h-32z') + box('g', -34, -6, 6, 12, 2) + ln('k', 8, 'M-15 3q-8 0-8 6t8 6H3q8 0 8-6T3 3') + ln('g', 4, 'M-15 2q-8 0-8 7t8 7H3q8 0 8-7T3 2') + ln('g', 3, 'M-12-3v-6M-5-3v-6M2-3v-6'), -14),
  'final-call': ln('k', 1, 'M0 0') + ln('c', 3, 'M0-40v9') + ln('s', 6.5, 'M17 25h13L0-27l-31 52H6') + at(16, 6, box('c', -2.5, -20, 5, 40, 2), 42) + ln('g', 3, 'M-34-10l-7-4M-28-20l-6-6M34-10l7-4M28-20l6-6'),
  'clean-sweep': `<g transform="rotate(28)">` + box('c', -2.5, -42, 5, 46, 2) + box('r', -8, 1, 16, 7, 2) + p('g', 'M-8 9H8l9 27h-34z') + ln('k', 1.8, 'M-4 14l-4 21M0 14v21M4 14l4 21') + '</g>' + ticket('c', [[-25, -21], [-20, -3]]) + ticket('c', [[26, 21]]),
  'punctuality': dot('c', 0, 0, 25) + hoop('k', 0, 0, 20, 1.6) + around(12, 15.5, box('k', -1, -2, 2, 4)) + ln('r', 3.6, 'M0-12V0h9') + dot('r', 0, 0, 3) + at(-34, 1, fork('c'), 0, .86) + at(34, 1, knife('c'), 0, .86),
  'two-ways-agree': at(-22, -3, probe(68)) + at(22, -3, box('c', -2, -8, 4, 40) + p('c', 'M-2 31h4L0 38z') + dot('g', 0, -20, 16) + dot('c', 0, -20, 11.5) + ln('k', 2.6, 'M0-20l5-6') + dot('k', 0, -20, 2.2)) + box('g', -9, -4, 18, 5, 1) + box('g', -9, 6, 18, 5, 1),
  'personal-best': p('g', 'M-20-31h40v14Q20 3 5 7v9h9v7h-28v-7h9V7Q-20 3-20-17z') + ln('g', 5, 'M-20-25h-11Q-31-7-16-3M20-25h11Q31-7 16-3') + box('c', -20, 25, 40, 8, 1) + star('k', 0, -13, 10),
  'steady-hand': at(3, 0, probe(80)) + p('k lk', 'M-14-17h27q8 0 8 8V9q0 8-8 8h-27z') + box('g', -12, -17, 33, 34, 8) + ln('k', 2.4, 'M3-8.5h18M3 0h18M3 8.5h18') + p('g lk', 'M-13-13H4a5.5 5.5 0 0 1 0 11H-13z') + box('r', -29, -16, 14, 32, 2) + ln('c', 2.6, 'M-24-15v30') + ln('c', 2.6, 'M29-13v26M35-7v14'),
  'on-the-minute': box('g', -5, -40, 10, 8, 2) + at(0, 0, box('g', -3, -38, 6, 7, 1), 42) + dot('g', 0, 2, 33) + at(0, 2, dial(27) + p('r', 'M0 0L-9-16A19 19 0 0 1 0-19z') + ln('k', 3.4, 'M0 5v-24') + dot('k', 0, 0, 3.6)),
  'bullseye': dot('c', 0, 2, 34) + dot('r', 0, 2, 27) + dot('c', 0, 2, 19.5) + dot('r', 0, 2, 12) + dot('g', 0, 2, 5) + at(18.5, -16.5, ln('k', 7, 'M0-24V22') + probe(52), 45),
  // completion
  'full-record': box('c', -26, -30, 52, 64, 4) + box('g', -13, -36, 26, 11, 3) + ln('k', 3, 'M0-14h18M0 3h18M0 20h18') + ticket('r', [[-12, -14], [-12, 3], [-12, 20]]),
  'field-notes': box('g', -29, -32, 47, 64, 4) + box('c', -21, -32, 39, 64, 3) + ln('k', 2.4, 'M-13-17h22M-13-7h22M-13 3h17M-13 13h12') + ln('s', 3, 'M-33-22h8M-33-11h8M-33 0h8M-33 11h8M-33 22h8') +
    `<g transform="translate(20 12) rotate(38)">` + p('k lk', 'M-5-32H5V16L0 26-5 16z') + box('r', -4.5, -32, 9, 7, 2) + box('o', -4.5, -25, 9, 40) + p('c', 'M-4.5 15h9L0 26z') + '</g>',
  'second-opinion': cut('prime_rib', 58, 0, 9) + at(-23, -14, ln('k', 8, 'M0-28V26') + probe(56, 'g'), -40) + at(23, -14, ln('k', 8, 'M0-28V26') + probe(56, 'g'), 40),
  'wireless-duty': cut('prime_rib', 52, 0, 16) + at(0, -6, ln('k', 9, 'M0-22V20') + probe(52, 'g')) + [1, -1].map(s => ln('c', 4, `M${s * 12}-31Q${s * 19}-23 ${s * 12}-14M${s * 21}-37Q${s * 33}-23 ${s * 21}-8`)).join(''),
  // craft
  'campaign-prime-rib': campaign('prime_rib', 66, ['r', 'c', 'r', 'g', 'r', 'c', 'r']),
  'campaign-chicken': campaign('chicken', 68, ['g', 'g', 'c', 'r', 'c', 'g', 'g']),
  'campaign-top-loin': campaign('top_loin', 74, ['b', 'c', 'b', 'b', 'b', 'c', 'b']),
  'campaign-pork-rib-roast': campaign('pork_rib_roast', 68, ['v', 'c', 'o', 'o', 'o', 'c', 'v']),
  'campaign-pork-loin': campaign('pork_loin', 72, ['o', 'c', 'c', 'b', 'c', 'c', 'o']),
  'campaign-tri-tip': campaign('tri_tip', 62, ['r', 'g', 'g', 'c', 'g', 'g', 'r']),
  'cold-start': ovenBox(at(0, 4, around(6, 0, flakeArm), 0, .52)),
  'preheated': ovenBox(at(-15, 11, flame('o', 'g'), 0, .4) + at(15, 11, flame('o', 'g'), 0, .4) + at(0, 7, flame('o', 'g'), 0, .52)),
  'heavy-lift': box('g', -11, -42, 22, 12, 3) + ln('s', 5.5, 'M0-31v6q9 2 9 9.5 0 8.5-9 8.5t-9-7') + ln('c', 2.6, 'M0-8L-19 10M0-8L21 8') + cut('prime_rib', 46, 0, 19),
  'dual-operations': cut('prime_rib', 42, -16, -15) + cut('chicken', 46, 17, 13) + ln('s', 3.4, 'M-38 6h42M-4 32h42') + ln('g', 4, 'M12-27h11q8 0 8 10M-12 24h-11q-8 0-8-9') + p('g', 'M24-18h14l-7 9zM-24 16h-14l7-9z'),
  'sear-discipline': cut('prime_rib', 50, -7, -12) + box('s', -34, 12, 54, 4, 1) + [-25, -7, 11].map(x => at(x, 27, flame('o', 'g'), 0, .36)).join('') + at(25, 2, dot('k', 0, 0, 17) + box('g', -3, -20, 6, 6, 1) + dot('g', 0, 0, 14.5) + dot('c', 0, 0, 10.5) + ln('r', 3, 'M0 0V-8') + dot('k', 0, 0, 2)),
  'quiet-door': ovenBox(ln('s', 2.4, 'M-28 4h56M-28 16h56')) + box('s', -25, -20, 50, 5, 2) + at(0, 3, p('k lk', 'M-17-25h34v44h-34z') + p('g', 'M-17-25h34v44h-34z') + dot('k', 0, -16, 6) + word('k', 0, 9, 16, 'SHH'), 7),
  'operation-whole-hog': ln('s', 3.6, 'M-41-2h82') + p('c', 'M-34-3Q-35-9-28-10q3-8 9-10l1-7 8 6Q4-26 16-21q12 4 13 15 6 0 6-6 4 10-6 12Q28 8 23 12l1 13h-9l-2-10H-7L-9 25h-9l-1-13Q-24 9-26 4q-8 0-8-7z') + dot('k', -21, -9, 2) + `<path class="lk" stroke-width="1.8" stroke-dasharray="4 3" d="M-9-19Q-4-4-9 13M9-22Q14-4 9 14"/>` + at(-12, 33, flame('o', 'g'), 0, .27) + at(0, 32, flame('o', 'g'), 0, .32) + at(12, 33, flame('o', 'g'), 0, .27),
  'heavy-ordnance': at(4, -8, p('c', 'M-25-10H22v-3h8v26h-8v-3h-47q-8-2-8-10t8-10z') + ln('k', 2.6, 'M-14-10v20M-6-10v20M14-10v20') + dot('c', -35, 0, 4.5), -28) + p('r', 'M-38 32L-8 6l14 10-22 18z') + dot('g', 0, 18, 18) + dot('k', 0, 18, 13) + around(8, 0, ln('g', 3, 'M0 0V-15')).replace(/^/, '<g transform="translate(0 18)">') + '</g>' + dot('g', 0, 18, 5) + ln('c', 3, 'M-38 37h76'),
  'light-duty': `<g transform="rotate(32)">` + p('c', 'M0-40Q17-24 14 0L6 5l7 1Q10 18 0 24-14 14-14-4l9-2-9-5Q-13-28 0-40z') + ln('k', 2, 'M0-28V24M0-14l8-7M0-3l9-7M0 9l8-7M0-10l-8-6M0 12l-8-6') + ln('c', 3, 'M0 22v18') + '</g>',
  'second-helping': dot('c', 0, 5, 33) + hoop('k', 0, 5, 26, 1.6) + at(-8, 2, p('r lk', 'M-14 4Q-16-14 0-15 15-14 14 1 12 14 0 14T-14 4z') + dot('c', 1, 0, 3.5), 0, 1.05) + at(9, 10, p('r lk', 'M-14 4Q-16-14 0-15 15-14 14 1 12 14 0 14T-14 4z') + dot('c', 1, 0, 3.5), 0, 1.05) + dot('k', 25, -23, 14) + dot('g', 25, -23, 12) + word('k', 25, -17, 17, '×2'),
  'full-muster': at(-3, 3, carver('c'), -42, .92) + at(3, 3, fork('c'), 42, .92) + around(6, 34, star('g', 0, 0, 7.5)),
  'made-it-work': cut('top_loin', 70, -4, 10) + ln('c', 2, 'M2-4Q2-20 14-24') + at(20, -19, p('k lk', 'M-13 0L-5-11H17V11H-5z') + p('g', 'M-13 0L-5-11H17V11H-5z') + dot('k', -5, 0, 2.4) + word('k', 7, 7, 19, '$'), -18) + ln('v', 6, 'M-34-22l7 8 12-16'),
  // discipline
  'safe-confirmed': p('c', 'M0-38Q14-29 30-29 32 14 0 36-32 14-30-29-14-29 0-38z') + p('v', 'M0-32Q13-24 25-24 26 11 0 29-26 11-25-24-13-24 0-32z') + box('c', -15, -22, 10, 32, 5) + dot('c', -10, 9, 8.5) + dot('r', -10, 9, 5) + box('r', -11.7, -8, 3.4, 16) + ln('c', 6, 'M1-2l7 8 11-15'),
  'every-probe-confirmed': [-24, 0, 24].map(x => at(x, 8, probe(58)) + ln('g', 4.5, `M${x - 8}-31l6 6 10-12`)).join(''),
  'full-rest': p('g', 'M23-39A14 14 0 1 0 36-19 12 12 0 0 1 23-39z') + cut('prime_rib', 48, -3, 8) + p('s', 'M-36 24L-29-4-15-18 1-21 14-12 25 4 32 24H22L14 7 1-6-13-4-22 9l-4 15z') + ln('k', 1.6, 'M-29-4l7 13M-15-18l2 14M1-21v15M14-12L14 7M25 4l-3 20') + box('c', -38, 26, 76, 7, 2),
  'rest-as-planned': at(-20, -4, box('c', -16, -34, 32, 6, 1) + box('c', -16, 28, 32, 6, 1) + p('c', 'M-13-28h26Q13-10 3 0 13 10 13 28h-26Q-13 10-3 0-13-10-13-28z') + p('g', 'M-8-15H8Q6-8 0-3-6-8-8-15zM-10 26Q-9 13 0 10 9 13 10 26z')) + cut('prime_rib', 42, 19, 4) + box('s', -2, 24, 42, 6, 2),
  // recurring
  'steady-month': page('b') + ln('k', 1.6, 'M-30 1h60M-30 16h60M-10-14v44M10-14v44') + dot('r', 0, 8, 14) + dot('c', 0, 8, 9) + dot('r', 0, 8, 4.5),
  'record-keepers-month': p('c', 'M-36 2q18-8 36 2 18-10 36-2v28q-18-8-36 2-18-10-36-2z') + ln('k', 2, 'M0 4v27M-29 10q11-3 22 1M-29 18q11-3 22 1M8 19q10-4 21-1') + `<g transform="translate(15 -12) rotate(32)">` + p('g lk', 'M0-32Q14-18 9 2L0 13-8 2Q-12-16 0-32z') + ln('k', 1.8, 'M0-22V14') + ln('g', 3, 'M0 10v13') + '</g>',
  'quarterly-muster': box('c', -30, -38, 5, 76, 2) + dot('g', -27.5, -38, 4.5) + p('r', 'M-25-31h62L24-10l13 21h-62z') + dot('c', -3, -10, 14) + p('g', 'M-3-10v-14a14 14 0 0 1 14 14z') + ln('k', 2, 'M-3-24v28M-17-10h28'),
  'annual-service': p('r', 'M-16 8l-8 32 12-5 7 7 5-26zM16 8l8 32-12-5-7 7-5-26z') + around(16, 0, p('b', 'M-6-20L0-31l6 11z')) .replace(/^/, '<g transform="translate(0 -8)">') + dot('b', 0, 0, 24) + dot('c', 0, 0, 18) + star('g', 0, 1, 14) + '</g>',
  'four-quarters': p('b', 'M-2-2V-36A34 34 0 0 0-36-2z') + p('v', 'M2-2V-36A34 34 0 0 1 36-2z') + p('g', 'M2 2V36A34 34 0 0 0 36 2z') + p('o', 'M-2 2V36A34 34 0 0 1-36 2z') + at(-15, -15, around(6, 0, ln('c', 2.6, 'M0 0V-11M-3-9.5L0-7 3-9.5'))) + at(15, -15, ln('c', 2.6, 'M0 11V-2') + p('c', 'M0 0Q-11 0-11-11 0-11 0 0zM0 3Q10 3 11-7 1-7 0 3z')) + at(15, 15, dot('c', 0, 0, 5.5) + rays(8, 7.5, 12, 2.2, 'c')) + at(-15, 15, p('c', 'M0-12Q12-2 0 9-12-2 0-12z') + ln('c', 2.4, 'M0 6v7') + ln('o', 1.6, 'M0-5V8M0 1l4-4M0 4l-4-4')),
  // holidays
  'new-years-table': rays(12, 5, 13, 1.6, 'g').replace(/^/, '<g transform="translate(0 -27)">') + '</g>' + [-1, 1].map(s => at(s * 14, 6, p('c', 'M-8-24H8L6-2Q4 6 0 6T-6-2z') + p('g', 'M-7-14H7L5.5-3Q4 3 0 3T-5.5-3z') + ln('c', 3, 'M0 5v18M-8 25h16') + dot('c', -2, -8, 1.3) + dot('c', 2, -4, 1.3), s * -16)).join(''),
  'valentines-table': at(0, 0, probe(94, 'g'), 58) + at(0, 2, p('k lk', 'M0 32C-20 16-34 3-34-12-34-24-26-31-17-31-9-31-3-26 0-20 3-26 9-31 17-31 26-31 34-24 34-12 34 3 20 16 0 32z') + p('c', 'M0 32C-20 16-34 3-34-12-34-24-26-31-17-31-9-31-3-26 0-20 3-26 9-31 17-31 26-31 34-24 34-12 34 3 20 16 0 32z'), 0, .78) + ln('r', 3, 'M12-17l8 12M-22 1l5 9'),
  'easter-table': p('c', 'M0-38C15-38 26-12 26 5 26 22 15 31 0 31S-26 22-26 5C-26-12-15-38 0-38z') + p('o', 'M-23.5-11h47l2 11h-51z') + ln('k', 2.8, 'M-25 6l6 6 6-6 6.5 6 6.5-6 6.5 6 6.5-6 6 6 6-6') + dot('b', -10, -20, 3.4) + dot('b', 2, -24, 3.4) + dot('b', 12, -18, 3.4) + p('v', 'M-36 35l4-15 6 9 5-13 7 12 6-9 8 9 7-12 6 12 6-11 5 9 6-7 4 16z'),
  'mothers-day-table': at(-13, -13, tulip('o'), -24) + at(13, -13, tulip('o'), 24) + at(0, -20, tulip('g')) + p('c', 'M-17 8L0 14 17 8 9 38H-9z') + p('r lk', 'M0 20l-13-7v14zM0 20l13-7v14z') + dot('r', 0, 20, 4),
  'memorial-day-table': ln('v', 4, 'M2 10Q8 24 2 38') + p('v', 'M5 29Q16 28 21 17 8 17 5 29z') + p('r', 'M0-36Q20-38 24-21 36-14 30 0 26 15 10 12 0 20-11 12-27 14-30 0-35-14-23-21-19-38 0-36z') + ln('k', 2.2, 'M-7-6Q-20-8-23-20M7-6Q20-8 24-21M-6 2Q-12 6-11 12M6 2Q11 6 10 12') + dot('k', 0, -7, 10) + around(8, 0, dot('g', 0, -7.5, 1.4)).replace(/^/, '<g transform="translate(0 -7)">') + '</g>',
  'fathers-day-table': p('c', 'M-28-37L0-29 28-37 24-18 8-15 0-24-8-15-24-18z') + p('r', 'M-7-23H7l3 9-4 5H-6l-4-5z') + p('r', 'M-6-7H6l9 33L0 40-15 26z') + `<path class="lg" stroke-width="3" d="M-7 5L9-2M-10 16L12 6M-13 27L15 15"/>`,
  'independence-day-table': rays(12, 9, 27, 2.6, 'c').replace(/^/, '<g transform="translate(0 -8)">') + rays(12, 11, 21, 2.6, 'r', 15) + around(12, 31, dot('g', 0, 0, 2.2)) + star('g', 0, 0, 12) + '</g>' + ln('c', 2.6, 'M0 24v14') + ln('r', 2.6, 'M-7 26l-5 10M7 26l5 10'),
  'labor-day-table': around(10, 0, box('g', -5, -36, 10, 11, 1)) + dot('g', 0, 0, 29) + dot('k', 0, 0, 21) + at(0, 0, ln('k', 11, 'M0-32V32') + p('c', 'M-9-34v11l5 5V32q0 4 4 4t4-4V-18l5-5v-11l-5-3v10h-8v-10z'), -40) + at(0, 0, ln('k', 9, 'M0-32V34') + fork('c'), 40),
  'thanksgiving-table': around(7, 0, p('r', 'M-7-13Q-10-36 0-38 10-36 7-13z') + p('g', 'M-5.5-29Q-5-36 0-37 5-36 5.5-29 0-26-5.5-29z'), -78).replace(/^/, '<g transform="translate(0 6)">') + '</g>' + p('k', 'M-19 14Q-19-9-7-13-9-29 0-29T7-13Q19-9 19 14 17 33 0 33T-19 14z') + p('c', 'M-16 14Q-16-7-4-11V-18Q-5-26 0-26T4-18V-11Q16-7 16 14 14 30 0 30T-16 14z') + dot('k', -2.4, -20, 1.4) + dot('k', 2.4, -20, 1.4) + p('o', 'M-3-17h6l-3 5z') + p('r', 'M1-13q5 5 1 8-4-2-1-8z') + ln('k', 2, 'M-9 6q0 13 7 16M9 6q0 13-7 16') + ln('o', 2.6, 'M-6 30v7M6 30v7M-10 37h8M2 37h8'),
  'christmas-table': around(6, 0, flakeArm) + p('c', 'M2-3.5L4 0 2 3.5h-4L-4 0l2-3.5z'),
  // limited
  'founding-table': star('g', 0, -29, 10) + star('g', -20, -23, 6) + star('g', 20, -23, 6) + cut('prime_rib', 36, 0, -5) + p('c', 'M-34 11h68v6h-68z') + p('r', 'M-29 17h58l-3 9-6-4-7 5-7-5-6 5-7-5-7 5-7-5-6 4z') + ln('c', 5, 'M-23 24l-3 14M23 24l3 14'),
};

// one plain outline per group, centered on 64,58
const seal = Array.from({ length: 24 }, (_, i) => { const a = i * Math.PI / 12, r = i % 2 ? 47 : 55; return `${f1(64 + r * Math.sin(a))},${f1(58 - r * Math.cos(a))}`; }).join(' ');
const SHAPE = {
  service: '<circle CLASS cx="64" cy="58" r="52"/>',
  accuracy: '<polygon CLASS points="64,3 113,30 113,86 64,113 15,86 15,30"/>',
  completion: '<polygon CLASS points="15,8 89,8 113,32 113,108 15,108"/>',
  craft: '<polygon CLASS points="42,6 86,6 116,36 116,80 86,110 42,110 12,80 12,36"/>',
  discipline: '<rect CLASS x="13" y="8" width="102" height="100" rx="22"/>',
  season: `<polygon CLASS points="${seal}"/>`,
  limited: '<polygon CLASS points="14,8 114,8 114,74 64,114 14,74"/>',
};
const ROMAN = ['', 'I', 'II', 'III', 'IV', 'V', 'VI'];

// o: group, levels (how many there are), got (the level reached), earned (ever; a recurring one may have no level this period), recurring, year (a holiday or limited edition's), veiled
export function badge(id, { group = 'service', levels = 1, got = 0, earned = got > 0, recurring = false, year = '', veiled = false } = {}) {
  const shape = cls => (SHAPE[group] || SHAPE.service).replace('CLASS', `class="${cls}"`);
  const tab = year || (levels > 1 && got ? ROMAN[got] : '');
  const art = veiled || !EMBLEMS[id] ? word('c', 0, 18, 52, '?') : EMBLEMS[id];
  const n = levels > 1 ? levels : 0, x0 = 64 - (n * 14 - 4) / 2;
  const bars = Array.from({ length: n }, (_, i) => `<rect class="bar${i < got ? '' : ' off'}" x="${x0 + i * 14}" y="132" width="10" height="6" rx="1"/>`).join('');
  const cls = `badge-art f-${group}${EMBLEMS[id] && !veiled ? ' b-' + id : ''}${earned ? '' : ' unearned'}${got && got >= levels && levels > 1 ? ' full' : ''}${veiled ? ' veiled' : ''}`;
  return `<svg class="${cls}" viewBox="0 0 128 142" aria-hidden="true" focusable="false">` +
    (recurring ? '<circle class="hanger" cx="64" cy="-1" r="6"/>' : '') + shape('badge-edge') + shape('badge-shape') +
    `<g transform="translate(64 ${tab || levels > 1 ? 54 : 58})${group === 'season' || group === 'limited' || group === 'accuracy' ? ' scale(.92)' : ''}">${art}</g>` +
    (tab ? `<path class="tab-tail" d="M20 106l9 9-9 9h20v-18zM108 106l-9 9 9 9H88v-18z"/><rect class="tab" x="32" y="100" width="64" height="24" rx="3"/><text class="tab-text" x="64" y="118.5" text-anchor="middle">${tab}</text>` : '') + bars + '</svg>';
}
