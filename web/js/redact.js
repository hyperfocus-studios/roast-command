// The "REDACTED" glitch shown in place of a trophy that is not earned yet. The app's name flashes up, breaks apart like a bad
// video signal (strips of it are swapped for strips of REDACTED, nothing slides or resizes) and the letters lock in from left to right.
// REDACTED then holds still until the next burst. Nothing moves when the device or Settings asks for reduced motion.
const WORD = 'REDACTED', NAME = 'ROASTCMD', ABC = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', FRAME = 70;
const IN = 350, HOLD = 450, RESOLVE = 850, LENGTH = IN + HOLD + RESOLVE + 100; // milliseconds: glitch in, hold the name, resolve, settle
const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches || document.documentElement.dataset.motion === 'reduce';
const rnd = (a, b) => a + Math.random() * (b - a), any = () => ABC[Math.floor(Math.random() * 26)], all = new Map();

const font = px => `700 ${px}px Arial, Helvetica, sans-serif`;
// a line of text across the panel, always as tall as REDACTED: [letter, x, size, height stretch]; the first `known` are right, the rest random
function line(g, text, w, known = 99) {
  g.font = font(100); const size = 86 * w / g.measureText(text).width, tall = 130 * .86 * w / g.measureText(WORD).width / size;
  g.font = font(size); const x0 = (w - g.measureText(text).width) / 2;
  return [...text].map((ch, i) => [i < known ? ch : any(), x0 + g.measureText(text.slice(0, i)).width, size, tall]);
}

// what to draw: the letters, how strongly the picture tears (0 to 1), and the share of strips taken from a second picture
function scene(g, w, ms) {
  const word = known => line(g, WORD, w, known);
  if (ms == null) return [word(), 0];
  if (ms < IN * .45) return [word(0), 1];
  if (ms < IN) return [line(g, NAME, w, (ms / IN - .45) * 1.5 * NAME.length), .9];
  const r = (ms - IN - HOLD) / RESOLVE;
  if (r <= 0) return [line(g, NAME, w), Math.random() < .12 ? .25 : 0];
  if (r < .35) return [line(g, NAME, w), 1, word(0), .25 + r * 1.8];
  return [word(Math.floor((r - .35) / .55 * 9)), r < 1 ? 1.15 - r : 0];
}

function picture(w, h, list, split) { // the letters in red and cyan, which overlap as near white
  const c = new OffscreenCanvas(w, h), g = c.getContext('2d'); g.globalCompositeOperation = 'lighter';
  for (const [color, dx] of [['#e01818', -split], ['#16d4dc', split]]) for (const [ch, x, size, tall] of list) {
    g.setTransform(1, 0, 0, tall, x + dx, h / 2 + size * tall * .36); g.font = font(size); g.fillStyle = color; g.fillText(ch, 0, 0);
  }
  return c;
}

function paint(c, ms) { // ms into a burst, null at rest
  const k = Math.min(3, devicePixelRatio || 1), w = Math.round(c.clientWidth * k), h = Math.round(c.clientHeight * k); if (!w || !h) return;
  if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }
  const out = c.getContext('2d'), [list, tear, other, share] = scene(out, w, ms);
  const cap = list[0][2] * list[0][3] * .72, top = (h - cap) / 2, split = Math.max(.5 * k, tear ? rnd(.002, .007) * w : .0016 * w), word = picture(w, h, list, split);
  out.clearRect(0, 0, w, h); out.drawImage(word, 0, 0);
  if (other) { // whole strips of the next picture, each a little out of place
    const next = picture(w, h, other, split);
    for (let y = Math.floor(top - cap * .2), sh; y < top + cap * 1.3; y += sh) { sh = Math.max(2, Math.round(cap * rnd(.07, .24))); if (Math.random() < share) { out.clearRect(0, y, w, sh); out.drawImage(next, 0, y, w, sh, rnd(-.05, .05) * w, y, w, sh); } }
  }
  for (let n = Math.round(rnd(2, 6) * tear); n > 0; n--) { // slices that slip sideways
    const sh = Math.max(2, cap * rnd(.06, .2)), sy = top + rnd(0, cap - sh), sx = w * rnd(-.03, .82), sw = rnd(.15, .5) * w, dx = rnd(-.11, .11) * w;
    out.clearRect(sx, sy, sw, sh); out.drawImage(word, sx, sy, sw, sh, sx + dx, sy, sw, sh);
  }
  out.globalCompositeOperation = 'destination-out'; out.fillStyle = 'rgba(0,0,0,.34)'; const row = Math.max(2, Math.round(h * (w > 300 * k ? .012 : .018)));
  for (let y = 0; y < h; y += row) out.fillRect(0, y, w, Math.max(1, row * .4)); out.globalCompositeOperation = 'source-over';
}

const seen = new IntersectionObserver(es => { for (const e of es) { const s = all.get(e.target); if (!s) continue; s.on = e.isIntersecting; if (s.on) paint(e.target, null); } });
export function burst(c) { const s = all.get(c); if (s && !still()) { const t = performance.now(); if (t < s.from) s.from = t; } }
export function redact(c, { every = [5000, 12000], first = rnd(200, 3000) } = {}) {
  if (!all.has(c)) { all.set(c, { on: false, from: performance.now() + first, every }); seen.observe(c); }
}
setInterval(() => {
  if (document.hidden) return; const now = performance.now();
  for (const [c, s] of all) {
    if (!c.isConnected) { all.delete(c); seen.unobserve(c); continue; }   // the page was drawn again
    if (!s.on || still() || now < s.from) continue;
    const ms = now - s.from; if (ms < LENGTH) paint(c, ms); else { paint(c, null); s.from = now + rnd(...s.every); }
  }
}, FRAME);
new ResizeObserver(() => { for (const [c, s] of all) if (s.on) paint(c, null); }).observe(document.documentElement);
