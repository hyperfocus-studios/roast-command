// Cookers (cookers.html, #135): what each saved cooker's runs show. Data: GET /api/cookers/profiles (docs/SERVER.md,
// "Cooker profiles"; fixture: fixtures/cookers.json). Loaded once, and again after adding, editing or deleting a cooker (#432):
// a run is added only when a cook is closed.
// The page's text is worked out from the numbers. Names are typed by people, so they are escaped or set as text.
import { getCookerProfiles, getOverview } from './state.js';
import { addCooker, editCooker, deleteCooker, moveCooker, getCookerCooks, setCookerCooks, cookerError } from './commands.js';
import { $, esc } from './util.js';
import { choice } from './choice.js';
import { cookerTestPanel } from './cookertest.js';

const RETRY_MS = 5000, ROOM_F = 70, NEAR_F = 10;
const C = { view: 'var(--view)', cmp: 'var(--compare)', model: 'var(--model)', plain: 'var(--ink3)' };
const CHAR_W = 7.3;                    // width of one 13px chart character, with a little room
const HOW = { cold: 'cold start to ', in: 'roast in at ', up: 'turned up to ', down: 'turned down to ' };

let cookers = [], orphans = [], can = false;   // orphans: deleted cookers whose runs have no cooker; can: this page may change things
let here = '', cmp = '', band = 0, bandBefore = 0, run = null, test = 0, when = 0;   // cmp: the cooker compared with, or ''

// ---------------------------------------------------------------- numbers
const sgn = v => (v > 0 ? '+' : v < 0 ? '\u2212' : '') + Math.abs(v);
const med = a => { a = [...a].sort((p, q) => p - q); const n = a.length; return n % 2 ? a[n >> 1] : (a[n / 2 - 1] + a[n / 2]) / 2; };
const mean = a => a.reduce((s, v) => s + v, 0) / a.length;
const up = (v, st) => Math.ceil(v / st) * st, down = (v, st) => Math.floor(v / st) * st;
const ticks = (a, b, st) => { const o = []; for (let v = up(a, st); v <= b; v += st) o.push(v); return o; };
const count = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
const span = (a, unit) => { const p = Math.round(Math.min(...a)), q = Math.round(Math.max(...a)); return p === q ? p + unit : `${p} to ${q}${unit}`; };
const day = r => new Date(r.date + 'T12:00').toLocaleDateString('en-US', { month: 'short', day: 'numeric' });

const cooker = id => cookers.find(c => c.id === id), nameOf = id => cooker(id).name, has = id => cooker(id).runs.length > 0;
const fade = r => (run && r.cooker === here && run !== r.id ? .14 : 1);       // a picked run dims the others
const each = (kind, id = here) => cooker(id).runs.flatMap(r => r[kind].map(e => ({ ...e, r })));
const both = kind => [...each(kind), ...(cmp ? each(kind, cmp) : [])];
const tests = () => cooker(here).forecast, runOf = t => cooker(here).runs.find(r => r.id === t.run);

// Temperature ranges come from the cooker's own set points: a gap of more than 50 F starts a new range, busiest first
function ranges(id = here) {
  const g = [];
  for (const v of each('changes', id).map(e => e.setpoint_f).sort((a, b) => a - b)) {
    const q = g.at(-1);
    if (q && v - q.hi <= 50) { q.hi = v; q.n++; } else g.push({ lo: v, hi: v, n: 1 });
  }
  return g.map(q => ({ ...q, text: q.lo === q.hi ? q.lo + '°F' : `${q.lo} to ${q.hi}°F`, holds: v => v >= q.lo && v <= q.hi }))
    .sort((a, b) => b.n - a.n || b.lo - a.lo);
}
const inBand = v => band === 'all' || !ranges()[band] || ranges()[band].holds(v);

// ---------------------------------------------------------------- text
const SAY = {
  state: ({ status: s }) => `${s.ready ? 'Ready' : 'Still learning'}: ${count(s.runs, 'run')}, ${s.with_roast ? s.with_roast + ' with a roast' : 'no roast yet'}`,
  lede() {
    const full = each('changes').filter(e => !e.at_least), back = full.map(e => e.settle_min).filter(v => v != null);
    if (!full.length) return '';
    const over = full.map(e => e.overshoot_f), top = Math.max(...over);
    const first = top <= 20 ? 'Stays close to the set point.' : med(over) >= 20 ? 'Runs hot after a change.' : `Peaks up to ${top}°F over after a change.`;
    return first + (back.length ? ` Allow ${up(Math.max(...back), 5)} minutes to settle.` : '');
  },
  peak() {
    const a = each('changes');
    if (a.some(e => e.how === 'down' && e.overshoot_f > NEAR_F)) return 'It overshoots even when you turn it down.';
    return a.length ? `Highest first peak: ${sgn(Math.max(...a.map(e => e.overshoot_f)))}°F.` : '';
  },
  hold() {
    const a = each('holds').map(e => e.offset_f);
    if (!a.length) return '';
    if (a.every(v => Math.abs(v) <= NEAR_F)) return `Within ${Math.ceil(Math.max(...a.map(Math.abs)))}°F of the set point.`;
    return `Median offset: ${sgn(Math.round(med(a)))}°F. Range: ${sgn(Math.round(Math.min(...a)))} to ${sgn(Math.round(Math.max(...a)))}°F.`;
  },
  door() {
    const a = shownDoors(here), e = a.filter(x => x.logged && x.r.empty).at(-1) || a.filter(x => x.logged).at(-1);
    return e ? `Opening the door drops it ${e.from_f - e.to_f}°F.` + (e.back_min == null ? '' : ` Back ${e.back_min} minutes after opening.`) : '';
  },
  cool() { const a = each('cooldowns').map(e => e.tau_min * Math.LN2); return a.length ? `Half the heat is gone in ${span(a, '')} minutes.` : ''; },
  forecast() {
    const L = tests(); if (!L.length) return '';
    const a = Math.round(mean(L.map(t => t.with_f))), b = Math.round(mean(L.map(t => t.without_f)));
    if (a < b) return `Off by ${a}°F on average, down from ${b}°F.`;
    return `Off by ${a}°F on average, against ${b}°F without the profile. It needs more runs.`;
  },
};

// ---------------------------------------------------------------- a small chart kit: axes, lines, a nearest-point tooltip
const hits = new Map();
const hideTip = () => { $('tip').hidden = true; for (const id of hits.keys()) $(id).lastElementChild?.setAttribute('visibility', 'hidden'); };
function chart(id, h, x0, x1, y0, y1, xt, yt, xl, yl, m = {}) {
  const s = $(id), w = Math.max(260, s.clientWidth), L = m.l ?? 58, R = m.r ?? 12, T = m.t ?? 12, B = 40, pts = [];
  const X = v => L + (v - x0) / (x1 - x0) * (w - L - R), Y = v => T + (y1 - v) / (y1 - y0) * (h - T - B);
  s.setAttribute('viewBox', `0 0 ${w} ${h}`); s.style.height = h + 'px';
  s.setAttribute('aria-label', m.label + (m.table ? '. The set-point change table at the end of the page lists these changes.' : '.'));
  let q = '';
  for (const v of yt) q += `<line x1="${L}" x2="${w - R}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--grid)"/><text x="${L - 8}" y="${Y(v) + 4}" text-anchor="end">${m.fy ? m.fy(v) : v}</text>`;
  for (const v of xt) q += `<text x="${X(v)}" y="${h - B + 18}" text-anchor="middle">${m.fx ? m.fx(v) : v}</text>`;
  q += `<text x="${(L + w - R) / 2}" y="${h - 3}" text-anchor="middle">${xl}</text><text transform="translate(12 ${(T + h - B) / 2}) rotate(-90)" text-anchor="middle">${yl}</text>`;
  return {
    X, Y, w, L, R, T, bottom: h - B,
    add: t => { q += t; },
    line(a, stroke, wd = 2, op = 1, extra = '') {
      if (a.length) q += `<path d="M${a.map(p => X(p[0]).toFixed(1) + ' ' + Y(Math.min(y1, Math.max(y0, p[1]))).toFixed(1)).join('L')}" fill="none" stroke="${stroke}" stroke-width="${wd}" stroke-linejoin="round" opacity="${op}" ${extra}/>`;
    },
    text(x, y, t, a = 'start', cl = 'l') { q += `<text class="${cl}" x="${x}" y="${y}" text-anchor="${a}" paint-order="stroke" stroke="var(--panel)" stroke-width="4">${esc(t)}</text>`; },
    pt(x, y, t) { pts.push([X(x), Y(y), t]); },
    done() { s.innerHTML = q + '<circle r="5" fill="none" stroke="var(--rc-text-hi)" stroke-width="2" visibility="hidden"/>'; hits.set(id, pts); },
  };
}
const CHARTS = ['sig', 'peak', 'hold', 'door', 'cool', 'fc'];
for (const id of CHARTS) {
  const s = $(id);
  const show = e => {
    const b = s.getBoundingClientRect(), k = s.viewBox.baseVal.width / b.width, x = (e.clientX - b.left) * k, y = (e.clientY - b.top) * k;
    let n = null, d = 1600;
    for (const p of hits.get(id) || []) { const z = (p[0] - x) ** 2 + (p[1] - y) ** 2; if (z < d) { d = z; n = p; } }
    const ring = s.lastElementChild, t = $('tip');
    if (!n) { t.hidden = true; ring?.setAttribute('visibility', 'hidden'); return; }
    ring.setAttribute('cx', n[0]); ring.setAttribute('cy', n[1]); ring.setAttribute('visibility', 'visible');
    t.textContent = n[2]; t.hidden = false;
    t.style.left = Math.min(e.clientX + 14, innerWidth - t.offsetWidth - 8) + 'px';
    t.style.top = Math.max(4, e.clientY - t.offsetHeight - (e.pointerType === 'touch' ? 30 : 12)) + 'px';
  };
  s.addEventListener('pointermove', show);
  s.addEventListener('pointerdown', e => { hideTip(); show(e); });
  s.addEventListener('pointerleave', e => { if (e.pointerType !== 'touch') hideTip(); });
}
addEventListener('pointerdown', e => { if (!e.target.closest('.ck svg[role=img]')) hideTip(); });
addEventListener('scroll', hideTip, { passive: true });

const MARK = {
  dot: c => `<circle cx="11" cy="6" r="5" fill="${c}"/>`,
  ring: c => `<circle cx="11" cy="6" r="4" fill="none" stroke="${c}" stroke-width="2"/>`,
  tri: c => `<path d="M11 1l6 10H5z" fill="${c}"/>`,
  line: c => `<path d="M0 6h22" stroke="${c}" stroke-width="3"/>`,
  thin: c => `<path d="M0 6h22" stroke="${c}" stroke-width="1.5"/>`,
  dash: c => `<path d="M0 6h22" stroke="${c}" stroke-width="3" stroke-dasharray="5 4"/>`,
};
const legend = (id, a) => { $(id).innerHTML = a.map(([t, c, mark, o = 1]) => `<span><svg opacity="${o}" viewBox="0 0 22 12" aria-hidden="true">${MARK[mark](c)}</svg>${esc(t)}</span>`).join(''); };
const who = e => `${nameOf(e.r.cooker)}, ${e.r.name}\n`;
const NEAR_FILL = 'fill="var(--panel2)"', NEAR_LINE = 'stroke="var(--ink3)" stroke-dasharray="2 4"';

// ---------------------------------------------------------------- the charts
function sig() {
  // a cold start is drawn from 60 F under the set point; at least a few readings, or there is no line to see
  const cut = e => { const i = e.air.findLastIndex(p => p[1] <= -60); return e.air.slice(i + 1).filter(p => p[0] <= x1); };
  const long = e => e.air.length > 8, all = both('changes').filter(long);
  const x1 = Math.max(0, ...all.map(e => e.settle_min ?? 0)) > 20.5 ? 60 : 30;
  const y1 = Math.min(150, up(Math.max(20, ...all.flatMap(e => cut(e).map(p => p[1]))) + 8, 20));
  const mine = each('changes').filter(e => inBand(e.setpoint_f) && long(e)), other = cmp ? each('changes', cmp).filter(e => inBand(e.setpoint_f) && long(e)) : [];
  const c = chart('sig', 390, 0, x1, -60, y1, ticks(0, x1, x1 / 6), ticks(-50, y1, y1 > 70 ? 50 : 25), 'Minutes after the change', 'Deviation from set point, °F',
    { fy: sgn, r: 16, table: 1, label: 'Air temperature after each set-point change' });
  c.add(`<rect x="${c.L}" width="${c.w - c.L - c.R}" y="${c.Y(NEAR_F)}" height="${c.Y(-NEAR_F) - c.Y(NEAR_F)}" ${NEAR_FILL}/><path d="M${c.L} ${c.Y(NEAR_F)}H${c.w - c.R}M${c.L} ${c.Y(-NEAR_F)}H${c.w - c.R}" ${NEAR_LINE}/><line x1="${c.L}" x2="${c.w - c.R}" y1="${c.Y(0)}" y2="${c.Y(0)}" stroke="var(--ink2)"/>`);
  const draw1 = (e, color, width, op) => {
    const t = cut(e); c.line(t, color, width, op);
    if (op > .2) for (const p of t) c.pt(p[0], p[1], `${who(e)}${HOW[e.how]}${e.setpoint_f}°F\n${Math.round(p[0])} min: ${sgn(Math.round(p[1]))}°F from the set point`);
  };
  other.forEach(e => draw1(e, C.cmp, 1.5, .75));
  mine.forEach(e => { const on = !run || run === e.r.id; draw1(e, C.view, run && on ? 2.5 : 1.5, on ? (run ? 1 : .8) : .1); });
  const top = mine.filter(e => !e.at_least && (!run || run === e.r.id)).sort((p, q) => q.overshoot_f - p.overshoot_f)[0];
  if (top) { const t = `Highest first peak: ${sgn(top.overshoot_f)}°F`; c.text(Math.max(c.L, Math.min(c.X(top.peak_min) + 10, c.w - t.length * CHAR_W)), Math.max(11, c.Y(Math.min(y1, top.overshoot_f)) - 10), t); }
  if (run && !mine.some(e => e.r.id === run)) c.text((c.L + c.w - c.R) / 2, c.Y(y1 / 2), 'No set-point changes in this run', 'middle');
  c.text(c.w - c.R - 4, c.Y(-NEAR_F) + 17, 'Within 10°F of set point', 'end', ''); c.done();
  legend('sigK', [[nameOf(here), C.view, 'thin', .8], ...(cmp ? [[nameOf(cmp) + (other.length ? '' : ': no changes in this range'), C.cmp, 'thin', .75]] : [])]);
}

function peak() {
  const all = both('changes'), sp = all.map(e => e.setpoint_f), x0 = down(Math.min(...sp) - 10, 50), x1 = up(Math.max(...sp) + 10, 50);
  const y1 = up(Math.max(20, ...all.map(e => e.overshoot_f)) + 6, 20), y0 = Math.min(-10, down(Math.min(...all.map(e => e.overshoot_f)), 10));
  const c = chart('peak', 300, x0, x1, y0, y1, ticks(x0, x1, x1 - x0 > 200 ? 100 : 50), ticks(0, y1, y1 > 70 ? 50 : 20), 'Set point, °F', 'Overshoot, °F', { fy: sgn, table: 1, label: 'Peak overshoot by set point' });
  const go = (a, color, op) => {
    for (const e of a) {
      const x = c.X(e.setpoint_f), y = c.Y(e.overshoot_f), o = op * fade(e.r);
      c.add(e.at_least ? `<path d="M${x} ${y - 7}l7 12h-14z" fill="${color}" opacity="${o}"/>`
        : e.roast ? `<circle cx="${x}" cy="${y}" r="5" fill="var(--panel)" stroke="${color}" stroke-width="2.5" opacity="${o}"/>`
          : `<circle cx="${x}" cy="${y}" r="6" fill="${color}" stroke="var(--panel)" stroke-width="2" opacity="${o}"/>`);
      if (o > .2) c.pt(e.setpoint_f, e.overshoot_f, `${who(e)}${HOW[e.how]}${e.setpoint_f}°F\npeaked ${e.at_least ? 'at least ' : ''}${e.overshoot_f}°F over`);
    }
  };
  if (cmp) go(each('changes', cmp), C.cmp, .75);
  go(each('changes'), C.view, 1); c.done();
  legend('peakK', [...(all.some(e => !e.roast && !e.at_least) ? [['Empty', C.view, 'dot']] : []), ...(all.some(e => e.roast && !e.at_least) ? [['With a roast', C.view, 'ring']] : []),
    ...(all.some(e => e.at_least) ? [['Cut short, a minimum', C.view, 'tri']] : []), ...(cmp ? [[nameOf(cmp), C.cmp, 'dot', .75]] : [])]);
}

function hold() {
  const a = both('holds').sort((p, q) => p.setpoint_f - q.setpoint_f || (p.r.cooker !== here) - (q.r.cooker !== here) || p.r.date.localeCompare(q.r.date));
  const h = 62 + a.length * 38, small = $('hold').clientWidth < 430, M = Math.max(14, ...a.map(e => Math.abs(e.offset_f) + e.swing_f)) + 3;
  const c = chart('hold', h, -M, M, 0, a.length, ticks(-M, M, M > 40 ? 20 : 10), [], 'Deviation from set point, °F', '', { l: small ? 74 : 84, r: small ? 64 : 104, t: 22, fx: sgn, label: 'Average offset and swing of each hold' });
  c.add(`<rect x="${c.X(-NEAR_F)}" width="${c.X(NEAR_F) - c.X(-NEAR_F)}" y="${c.T}" height="${c.bottom - c.T}" ${NEAR_FILL}/><path d="M${c.X(-NEAR_F)} ${c.T}V${c.bottom}M${c.X(NEAR_F)} ${c.T}V${c.bottom}" ${NEAR_LINE}/><line x1="${c.X(0)}" x2="${c.X(0)}" y1="${c.T}" y2="${c.bottom}" stroke="var(--ink2)"/>`);
  c.text(0, 12, 'Set point', 'start', ''); c.text(c.w, 12, small ? 'Period' : 'Cycle period', 'end', '');
  a.forEach((e, i) => {
    const row = a.length - i - .5, y = c.Y(row), other = e.r.cooker !== here, o = fade(e.r) * (other ? .8 : 1), color = other ? C.cmp : C.view;
    c.add(`<g opacity="${o}"><line x1="${c.X(e.offset_f - e.swing_f)}" x2="${c.X(e.offset_f + e.swing_f)}" y1="${y}" y2="${y}" stroke="${color}" stroke-width="8" stroke-linecap="round" opacity=".75"/><circle cx="${c.X(e.offset_f)}" cy="${y}" r="6" fill="${color}" stroke="var(--panel)" stroke-width="2"/></g>`);
    c.text(0, y + 4, e.setpoint_f + '°F'); c.text(c.w, y + 4, e.period_min + ' min', 'end');
    if (o > .2) c.pt(e.offset_f, row, `${who(e)}set to ${e.setpoint_f}°F, held ${sgn(e.offset_f)}°F on average\nswings ±${e.swing_f}°F every ${e.period_min} min (${count(e.cycles, 'cycle')})`);
  });
  c.done();
  legend('holdK', [['Average', C.view, 'dot'], ['Swing', C.view, 'line', .75], ...(cmp ? [[nameOf(cmp), C.cmp, 'dot', .8]] : [])]);
}

// Doors opened at searing heat would flatten every other line. A door nobody logged counts only in a cook: in an empty test it was not meant.
const shownDoors = id => each('doors', id).filter(e => e.from_f < 450 && (e.logged || !e.r.empty));
function door() {
  const a = shownDoors(here), b = cmp ? shownDoors(cmp).filter(e => e.logged && e.r.empty) : [], all = [...a, ...b];
  const x1 = Math.max(6, up(Math.max(0, ...all.filter(e => e.logged).map(e => e.back_min ?? 0)) + 2, 2)), y0 = Math.min(-30, ...all.map(e => e.to_f - e.from_f)) - 12;
  const c = chart('door', 290, -1, x1, y0, 30, ticks(0, x1, x1 > 8 ? 4 : 2), ticks(y0, 30, y0 < -70 ? 50 : 20), 'Minutes after the door opens', 'Change in air temperature, °F', { fy: sgn, label: 'Air temperature after the door opens' });
  c.add(`<line x1="${c.L}" x2="${c.w - c.R}" y1="${c.Y(0)}" y2="${c.Y(0)}" stroke="var(--ink2)"/>`);
  const go = (e, color, o) => {
    const t = e.air.filter(p => p[0] <= x1 && p[1] <= 30); c.line(t, color, e.r.empty ? 3 : 1.8, o);
    if (o > .2) for (const p of t) c.pt(p[0], p[1], `${who(e)}${e.from_f} to ${e.to_f}°F, ${Math.round(e.share * 100)}% of its heat${e.logged ? '' : '\nnot logged, found in the readings'}`);
  };
  b.forEach(e => go(e, C.cmp, .75)); a.forEach(e => go(e, C.view, (e.r.empty ? 1 : .75) * fade(e.r))); c.done();
  legend('doorK', [...(a.some(e => e.r.empty) ? [['Timed test', C.view, 'line']] : []), ...(a.some(e => !e.r.empty) ? [['During a cook', C.view, 'thin', .75]] : []),
    ...(cmp ? [[nameOf(cmp) + (b.length ? ', timed test' : ': no timed test'), C.cmp, 'line', .75]] : [])]);
}

function cool() {
  const a = both('cooldowns'), at = (e, x) => ROOM_F + (e.from_f - ROOM_F) * Math.exp(-x / e.tau_min);
  const y0 = down(Math.min(...a.map(e => at(e, 30))) - 5, 50), y1 = up(Math.max(...a.map(e => e.from_f)) + 5, 50);
  const c = chart('cool', 290, 0, 30, y0, y1, [0, 10, 20, 30], ticks(y0, y1, 50), 'Minutes of cooling', 'Air temperature, °F', { r: 64, label: 'Cooling after shutoff' });
  for (const e of a) {
    const o = fade(e.r), curve = []; for (let i = 0; i <= 30; i++) curve.push([i, at(e, i)]);
    const out = e.air.findIndex(p => Math.abs(p[1] - at(e, p[0])) > 12), t = out < 0 ? e.air : e.air.slice(0, out);   // the door opened: no longer cooling on its own
    c.line(curve, C.model, 2, o, 'stroke-dasharray="5 4"');
    for (const p of t) {
      c.add(`<circle cx="${c.X(p[0])}" cy="${c.Y(p[1])}" r="2.6" fill="${e.r.cooker === here ? C.view : C.cmp}" opacity="${o}"/>`);
      if (o > .2) c.pt(p[0], p[1], `${who(e)}${Math.round(p[0])} min: ${Math.round(p[1])}°F`);
    }
  }
  let last = -Infinity;
  for (const e of a.filter(x => x.r.cooker === here).sort((p, q) => at(q, 30) - at(p, 30))) {   // dates beside the curves, never on top of each other
    last = Math.max(c.Y(at(e, 30)) + 4, last + 16);
    if (fade(e.r) > .2) c.text(c.w - c.R + 5, last, day(e.r));
  }
  c.done();
  legend('coolK', [['Measured', C.view, 'dot'], ['Learned curve', C.model, 'dash'], ...(cmp ? [[nameOf(cmp) + (a.some(e => e.r.cooker === cmp) ? '' : ': no cooldown'), C.cmp, 'dot']] : [])]);
}

function forecast() {
  const L = tests(), t = L[test], r = runOf(t), f = t.points[when], n = f.now_min, a0 = Math.max(t.start_min, n - 45), a1 = n + 60;
  const real = r.air.filter(p => p[0] >= a0 - 1 && p[0] <= Math.min(a1, t.end_min)), z = k => f.t_min.map((x, i) => [x, f[k][i]]);
  const all = [...real.map(p => p[1]), ...f.with_f, ...f.without_f], lo = down(Math.min(...all) - 10, 50), hi = up(Math.max(...all) + 10, 50);
  const c = chart('fc', 320, a0, a1, lo, hi, [-45, -30, -15, 0, 15, 30, 45, 60].filter(v => n + v >= a0 - 1).map(v => n + v), ticks(lo, hi, hi - lo > 250 ? 100 : 50), 'Minutes from the forecast', 'Air temperature, °F',
    { t: 22, label: 'Measured and forecast air temperature', fx: v => (Math.abs(v - n) < .1 ? 'now' : sgn(Math.round(v - n))) });
  c.add(`<rect x="${c.X(n)}" width="${c.X(a1) - c.X(n)}" y="${c.T}" height="${c.bottom - c.T}" ${NEAR_FILL}/><line x1="${c.X(n)}" x2="${c.X(n)}" y1="${c.T}" y2="${c.bottom}" stroke="var(--ink2)"/>`);
  c.line(z('without_f'), C.plain, 2.5, 1, 'stroke-dasharray="6 5"'); c.line(real, C.view, 2); c.line(z('with_f'), C.model, 3);
  const rows = [];     // set-point labels: one that would cover another goes on the next row
  for (const k of r.commands.filter(k => k.kind === 'setpoint' && k.setpoint_f && k.at_min > a0 && k.at_min < a1)) {
    const x = c.X(k.at_min), text = `Set ${k.setpoint_f}°F`, tw = text.length * CHAR_W, left = x + 5 + tw > c.w, l = left ? x - 5 - tw : x + 5;
    c.add(`<line x1="${x}" x2="${x}" y1="${c.T}" y2="${c.bottom}" ${NEAR_LINE}/>`);
    let i = 0; while (rows[i]?.some(q => l < q[1] && l + tw > q[0])) i++;
    (rows[i] ??= []).push([l, l + tw]); c.text(x + (left ? -5 : 5), 36 + i * 16, text, left ? 'end' : 'start');
  }
  for (const p of real) c.pt(p[0], p[1], `${sgn(Math.round(p[0] - n))} min\nMeasured: ${Math.round(p[1])}°F`);
  f.t_min.forEach((x, i) => { c.pt(x, f.with_f[i], `+${Math.round(x - n)} min\nWith the profile: ${f.with_f[i]}°F`); c.pt(x, f.without_f[i], `+${Math.round(x - n)} min\nWithout the profile: ${f.without_f[i]}°F`); });
  c.done();
  legend('fcK', [['Measured', C.view, 'line'], ['With the profile', C.model, 'line'], ['Without the profile', C.plain, 'dash']]);
  const into = Math.round(n - t.start_min);
  $('when').max = t.points.length - 1; $('when').value = when; $('when').setAttribute('aria-valuetext', `${into} min in`);
  $('whenT').textContent = `${r.name}, ${into} min in: off by ${Math.round(f.with_err_f)}°F with the profile, ${Math.round(f.without_err_f)}°F without`;
}

function testList() {
  const L = tests(), most = Math.max(...L.flatMap(q => [q.with_f, q.without_f]));
  $('tests').innerHTML = L.map((x, i) => `<button type="button" data-i="${i}" aria-pressed="${i === test}"><span>${esc(runOf(x).name)}</span><span>${[['with_f', C.model, 'With'], ['without_f', C.plain, 'Without']].map(([k, color, said]) =>
    `<span class="ck-bar"><i style="width:${x[k] / most * 96}%;background:${color}"></i><span><span class="vh">${said} the profile </span>${Math.round(x[k])}°F</span></span>`).join('')}</span></button>`).join('');
}

// ---------------------------------------------------------------- key figures, runs, table
function facts() {
  const g = ranges();
  const over = (id, q) => {
    const e = each('changes', id).filter(x => q.holds(x.setpoint_f)), full = e.filter(x => !x.at_least).map(x => x.overshoot_f);
    return full.length ? [span(full, '°F'), count(full.length, 'change')] : e.length ? [Math.max(...e.map(x => x.overshoot_f)) + '°F or more', count(e.length, 'change') + ', cut short'] : null;
  };
  const back = (id, q) => { const b = each('changes', id).filter(x => q.holds(x.setpoint_f) && x.settle_min != null).map(x => x.settle_min); return b.length ? [span(b, ' min'), `${count(b.length, 'change')} at ${q.text}`] : null; };
  const off = id => { const h = each('holds', id).map(x => x.offset_f); return h.length ? [sgn(Math.round(med(h))) + '°F', `${count(h.length, 'hold')}, ${sgn(Math.round(Math.min(...h)))} to ${sgn(Math.round(Math.max(...h)))}`] : null; };
  const L = [...g.slice(0, 2).map(q => [`Peak overshoot, ${q.text}`, id => over(id, q)]), ['Settling time, to within 10°F', id => back(id, g[0])], ['Median steady-state offset', off]];
  $('facts').innerHTML = L.map(([t, f]) => {
    const v = f(here) || ['No data', ''];
    return `<div><dt>${t}</dt><dd>${v[0]}</dd>${v[1] ? `<dd class="ck-n"><small>${v[1]}</small></dd>` : ''}${cmp ? `<dd class="ck-n"><small class="cmp">${esc(nameOf(cmp))}: ${(f(cmp) || ['no data'])[0]}</small></dd>` : ''}</div>`;
  }).join('');
}

function runs() {
  $('runs').innerHTML = cooker(here).runs.map(r => {
    const end = Math.max(r.air.at(-1)[0], 1), X = v => v / end * 300, Y = v => 76 - (Math.max(50, Math.min(v, 600)) - 50) / 550 * 74;
    let d = '', on = null;             // the set point, as steps
    for (const k of r.commands.filter(k => k.kind === 'setpoint' || k.kind === 'load' || k.kind === 'off')) {
      if (on != null) d += `H${X(k.at_min)}`;
      if (k.setpoint_f != null) d += on == null ? `M${X(k.at_min)} ${Y(k.setpoint_f)}` : `V${Y(k.setpoint_f)}`;
      on = k.setpoint_f;
    }
    if (on != null) d += 'H300';
    const has1 = [[r.changes.length, 'set-point change'], [r.holds.length, 'steady hold'], [r.doors.length, 'door opening'], [r.cooldowns.length, 'cooldown']].filter(x => x[0]).map(x => count(...x)).join(', ');
    const h = Math.floor(r.minutes / 60), line = 'fill="none" stroke-width="1.5" vector-effect="non-scaling-stroke"';
    return `<button type="button" data-r="${esc(r.id)}" aria-pressed="${run === r.id}"><strong>${esc(r.name)}</strong><svg viewBox="0 0 300 80" preserveAspectRatio="none" aria-hidden="true"><path d="M${r.air.map(p => X(p[0]).toFixed(1) + ' ' + Y(p[1]).toFixed(1)).join('L')}" ${line} stroke="${C.view}"/><path d="${d}" ${line} stroke="var(--ink)"/></svg>` +
      `<small>${r.empty ? 'Empty' : 'With a roast'}, ${h ? h + ' h ' : ''}${r.minutes % 60} min, ${r.readings.toLocaleString('en-US')} readings</small><small>${has1}</small></button>`;
  }).join('');
}

function table() {
  $('tab').innerHTML = '<thead><tr>' + ['Run', 'Change', 'Load', 'Overshoot', 'Time to peak', 'Settling time'].map(t => `<th scope="col">${t}</th>`).join('') + '</tr></thead><tbody>' +
    each('changes').map(e => `<tr${run === e.r.id ? ' class="on"' : ''}><th scope="row">${esc(e.r.name)}</th><td>${HOW[e.how]}${e.setpoint_f}°F</td><td>${e.roast ? 'with a roast' : 'empty'}</td><td>${e.at_least ? 'at least ' : ''}${e.overshoot_f}°F</td><td>${e.peak_min} min</td><td>${e.settle_min == null ? 'not seen' : e.settle_min + ' min'}</td></tr>`).join('') + '</tbody>';
}

// ---------------------------------------------------------------- the page
// Up to three cookers are tabs, more are a dropdown. Comparing needs a second cooker with runs.
function chooser() {
  const tabs = cookers.length > 1 && cookers.length < 4, opt = (c, on) => `<option value="${esc(c.id)}"${on ? ' selected' : ''}>${esc(c.name)}</option>`;
  $('pick').hidden = cookers.length < 2;
  $('pick').innerHTML = tabs
    ? `<span class="rc-choice wrap" role="tablist" aria-label="Cooker">${cookers.map(c => `<button type="button" role="tab" id="t-${esc(c.id)}" data-c="${esc(c.id)}" aria-controls="panel" aria-selected="${c.id === here}" tabindex="${c.id === here ? 0 : -1}">${esc(c.name)}</button>`).join('')}</span>`
    : `<label>Cooker<select id="ck">${cookers.map(c => opt(c, c.id === here)).join('')}</select></label>`;
  $('panel').setAttribute('role', tabs ? 'tabpanel' : 'region'); $('panel').setAttribute('aria-labelledby', tabs ? 't-' + here : 'name');
  const others = cookers.filter(c => c.id !== here && c.runs.length);
  $('cmpL').hidden = !others.length || !has(here);
  $('cmp').innerHTML = '<option value="">None</option>' + others.map(c => opt(c, c.id === cmp)).join('');
}

function draw() {
  if (!here) return;
  hideTip(); testing.draw();
  const c = cooker(here), any = has(here);
  $('name').textContent = c.name; $('lede').textContent = SAY.lede();
  $('state').hidden = !any; $('state').className = 'ck-state' + (c.status.ready ? '' : ' learning');
  $('state').innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><path d="${c.status.ready ? 'm7 12 3.5 3.5L17 9' : 'M12 7v6M12 16v.5'}"/></svg><span>${SAY.state(c)}</span>`;
  chooser();
  $('body').hidden = !any; $('noRuns').hidden = any;
  if (!any) return;
  // a section with nothing measured in this cooker is left out
  const g = ranges(), show = { sigP: each('changes').length, peakP: each('changes').length, tabP: each('changes').length, holdP: each('holds').length, doorP: shownDoors(here).length, coolP: each('cooldowns').length, fcP: tests().length };
  for (const [k, v] of Object.entries(show)) $(k).hidden = !v;
  for (const [k, f] of [['peakS', SAY.peak], ['holdS', SAY.hold], ['doorS', SAY.door], ['coolS', SAY.cool], ['fcS', SAY.forecast]]) $(k).textContent = f();
  $('bands').hidden = g.length < 2;
  $('bands').innerHTML = [...g.map((q, i) => [i, q.text]), ['all', 'All']].map(([k, t]) => `<button type="button" data-b="${k}">${t}</button>`).join('');
  choice($('bands'), b => b.dataset.b === String(band));
  $('sel').hidden = !run; if (run) $('selT').textContent = 'Highlighting ' + c.runs.find(r => r.id === run).name;
  if (show.sigP) { facts(); table(); }
  if (show.fcP) testList();
  runs();
  charts();
}
// The charts alone, for a new width: rebuilding the buttons too would drop the keyboard focus
function charts() {
  hideTip();
  if (!here || !has(here)) return;
  for (const [panel, f] of [['sigP', sig], ['peakP', peak], ['holdP', hold], ['doorP', door], ['coolP', cool], ['fcP', forecast]]) if (!$(panel).hidden) f();
}

function open(id) {
  if (editing) form(null);                // it was for the cooker left behind, and so was the list
  closeCooks(); $('cooksSaid').textContent = ''; testing.closeStart(); testing.clear();
  if (id === cmp) cmp = here && has(here) ? here : '';
  here = id; run = null; band = bandBefore = 0;
  test = Math.max(0, tests().length - 1); when = 0;
  const t = tests()[test];
  if (t) {   // open the forecast where a set-point change is coming up
    const at = runOf(t).commands.filter(k => k.kind === 'setpoint').map(k => k.at_min), i = t.points.findIndex(f => at.some(v => v - f.now_min > 4 && v - f.now_min < 16));
    when = i < 0 ? Math.min(2, t.points.length - 1) : i;
  }
  if (cmp && !has(id)) cmp = '';
  draw();
}
const go = id => { history.replaceState(null, '', '#' + id); open(id); ($('t-' + id) || $('ck')).focus(); };
const fromHash = () => { const id = location.hash.slice(1); return cooker(id) ? id : ''; };   // ids are plain a-z, 0-9 and hyphens: nothing to decode

$('pick').onclick = e => { const id = e.target.dataset.c; if (id) go(id); };
$('pick').onchange = e => go(e.target.value);
$('pick').onkeydown = e => {
  const n = cookers.length, i = cookers.findIndex(c => c.id === here), j = { ArrowLeft: (i + n - 1) % n, ArrowRight: (i + 1) % n, Home: 0, End: n - 1 }[e.key];
  if (j != null && e.target.dataset.c) { e.preventDefault(); go(cookers[j].id); }
};
$('cmp').onchange = e => { cmp = e.target.value; if (cmp && !each('changes', cmp).some(x => inBand(x.setpoint_f))) band = bandBefore = 'all'; draw(); $('cmp').focus(); };
$('bands').onclick = e => { const b = e.target.dataset.b; if (b) { band = bandBefore = b === 'all' ? b : +b; draw(); $('bands').querySelector(`[data-b="${b}"]`).focus(); } };
const focusRun = id => $('runs').querySelector(`[data-r="${CSS.escape(id)}"]`).focus({ preventScroll: true });
$('selX').onclick = () => { const r = run; run = null; band = bandBefore; draw(); focusRun(r); };
$('selC').onclick = () => $('body').querySelector('section:not([hidden])').scrollIntoView();
$('runs').onclick = e => {
  const id = e.target.closest('button')?.dataset.r; if (!id) return;
  run = run === id ? null : id;
  if (run) {
    if (band !== 'all') bandBefore = band;
    band = 'all';
    const i = tests().findIndex(t => t.run === run); if (i >= 0) { test = i; when = Math.min(2, tests()[i].points.length - 1); }
  } else band = bandBefore;
  draw(); focusRun(id);
};
$('tests').onclick = e => { const b = e.target.closest('button'); if (b) { test = +b.dataset.i; when = Math.min(2, tests()[test].points.length - 1); forecast(); testList(); $('tests').children[test].focus(); } };
$('when').oninput = e => { when = +e.target.value; forecast(); };
addEventListener('hashchange', () => { const id = fromHash(); if (id && id !== here) open(id); });

// ---------------------------------------------------------------- adding, editing and deleting a cooker
let editing = null;                    // the form is open for: a cooker's id, '' for a new one, or null when closed
function form(id) {
  if (id !== null) { closeCooks(); testing.closeStart(); }
  editing = id;
  $('form').hidden = id === null;
  $('addBtn').setAttribute('aria-expanded', id === ''); $('editBtn').setAttribute('aria-expanded', !!id);
  $('formMsg').textContent = '';
  if (id === null) return;
  const c = id ? cooker(id) : { name: '', kind: 'oven', moved_in: [] };
  $('formH').textContent = id ? 'Edit ' + c.name : 'Add a cooker';
  $('fName').value = c.name; $('fKind').value = c.kind;
  $('fDelete').hidden = !id;
  ask(false);
  $('fMoved').hidden = !c.moved_in.length;
  $('fMoved').innerHTML = c.moved_in.map(m => `<div class="ck-moves"><span>Includes the runs of ${esc(m.name)} (deleted)</span><button type="button" data-out="${esc(m.id)}">Take them out</button></div>`).join('');
  $('fName').focus();
}
const closeForm = () => { const back = editing ? 'editBtn' : 'addBtn'; form(null); $(back).focus(); };
// What a cooker holds: "2 cooks and 6 runs", or '' for nothing
const holds = (cooks, runs) => [cooks && count(cooks, 'cook'), runs && count(runs, 'run')].filter(Boolean).join(' and ');
// Delete is asked about first, in the form: the question takes the place of its buttons
function ask(on) {
  $('fActs').hidden = on; $('fAsk').hidden = !on;
  if (!on) return;
  const c = cooker(editing), has1 = holds(c.cooks, c.runs.length), others = cookers.filter(x => x.id !== editing);
  $('fAskT').textContent = `Delete ${c.name}? ` + (has1 ? `Its ${has1} are kept.` : 'It has no cooks or runs.');
  $('fToL').hidden = !has1 || !others.length;
  $('fTo').innerHTML = '<option value="">No cooker for now</option>' + others.map(x => `<option value="${esc(x.id)}">${esc(x.name)}</option>`).join('');
  $('fKeep').focus();
}
async function change(send, then, failed = 'Not saved', done = null) {   // done: what to do instead of giving the focus back
  const b = [...$('form').querySelectorAll('button')], from = document.activeElement;
  b.forEach(x => { x.disabled = true; });
  const r = await send();
  b.forEach(x => { x.disabled = false; });
  if (!r.ok || !r.cooker) {
    $('formMsg').textContent = `${failed}: ${cookerError(r)}`;
    from.focus();                      // a disabled button loses it
    return;
  }
  form(null);
  history.replaceState(null, '', then(r.cooker) || location.pathname + location.search);
  await load();
  if (done) return done();
  $($('editBtn').offsetParent ? 'editBtn' : 'addBtn').focus();
}
$('addBtn').onclick = () => (editing === '' ? closeForm() : form(''));
$('editBtn').onclick = () => (editing ? closeForm() : form(here));
$('fCancel').onclick = closeForm;
$('form').onkeydown = e => { if (e.key === 'Escape') { e.preventDefault(); closeForm(); } };
$('form').onsubmit = e => {
  e.preventDefault();
  if ($('fActs').hidden) return;       // Enter in a field while the delete question is open
  const id = editing, name = $('fName').value, kind = $('fKind').value;
  change(() => (id ? editCooker(id, name, kind) : addCooker(name, kind)), c => '#' + c.id, 'Not saved', id ? null : () => openCooks(true));
};
$('fDelete').onclick = () => ask(true);
$('fKeep').onclick = () => { ask(false); $('fDelete').focus(); };
$('fSure').onclick = () => { const id = editing, to = $('fTo').value || null; change(() => deleteCooker(id, to), () => (to ? '#' + to : ''), 'Not deleted'); };
$('fMoved').onclick = e => { const id = e.target.dataset.out, back = editing; if (id) change(() => moveCooker(id, null), () => '#' + back, 'Not taken out'); };

// ---------------------------------------------------------------- the past cooks that were in this cooker
// Offered after adding a cooker, and by its button. Only the boxes that were changed are sent, so a cook in another cooker,
// or a sear nobody answered for, stays as it is.
let past = [], asked = 0;              // asked: a slow answer for a list that was closed or replaced is dropped
const PARTS = [['low_roast', 'Roast'], ['sear', 'Sear']];
const closeCooks = () => { asked++; $('cooksF').hidden = true; $('cooksBtn').setAttribute('aria-expanded', false); };
const when1 = c => (c.start ? new Date(c.start.slice(0, 16)).toLocaleString('en-US', { month: 'short', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit' }) : '');   // the clock where it was cooked
function cookRow(c, i) {
  const mine = ph => c.cookers[ph]?.id === here, by = new Map();
  for (const [ph, t] of PARTS) if (c.cookers[ph] && !mine(ph)) by.set(c.cookers[ph].name, [...(by.get(c.cookers[ph].name) || []), t.toLowerCase()]);
  const notes = [
    c.busy === 'running' ? 'Still open. Close the cook first.' : c.busy ? 'Not finished. Mark it served first.' : '',
    by.size ? `Recorded: ${[...by].map(([n, t]) => `${t.join(' and ')} in ${n}`).join(', ')}.` : '',
    ...[...new Set(c.saved_runs.map(r => `${r.cooker} already has a run from that day: ${r.run}.`))],
    c.run || c.busy === 'running' ? '' : 'Adds no run: no usable oven air readings.',
  ].filter(Boolean);
  const name = `${c.name}${c.start ? ', ' + when1(c) : ''}`;
  const box = ([ph, t]) => `<label><input type="checkbox" data-i="${i}" data-ph="${ph}" aria-label="${t}: ${esc(name)}" aria-describedby="cn${i}"${mine(ph) ? ' checked' : ''}${c.busy ? ' disabled' : ''}>${t}</label>`;
  return `<div class="ck-cook${c.busy ? ' busy' : ''}"><span>${esc(name)}<span id="cn${i}">${notes.map(n => `<small>${esc(n)}</small>`).join('')}</span></span>` +
    `<div>${PARTS.filter(([ph]) => ph === 'low_roast' || c.seared || c.cookers.sear).map(box).join('')}</div></div>`;
}
async function openCooks(added = false) {
  form(null); closeCooks(); testing.closeStart();
  const mine = asked;
  let got;
  $('cooksSaid').textContent = '';
  $('cooksBtn').disabled = true;       // measuring every cook the first time can take a moment
  try { got = (await getCookerCooks()).cooks; } catch (e) { got = null; }
  $('cooksBtn').disabled = false;
  if (mine !== asked) return;
  if (added && !got?.length) { $('editBtn').focus(); return; }   // nothing to offer yet
  past = got || [];
  $('cooksH').textContent = `Which cooks were in ${nameOf(here)}?`;
  $('cooksS').textContent = !got ? 'Could not load the past cooks. Check that the server is running, then try again.'
    : !past.length ? 'No past cooks yet. Finished cooks are listed here.'
      : past.some(c => c.seared || c.cookers.sear) ? 'Tick Sear only if the sear was in this cooker too.' : '';
  $('cooksL').innerHTML = past.map(cookRow).join('');
  $('cooksSave').hidden = !past.length; $('cooksX').textContent = past.length ? 'Cancel' : 'Close';
  $('cooksMsg').textContent = '';
  $('cooksF').hidden = false; $('cooksBtn').setAttribute('aria-expanded', true);
  $('cooksH').focus();
}
$('cooksBtn').onclick = () => ($('cooksF').hidden ? openCooks() : ($('cooksX').onclick()));
$('cooksX').onclick = () => { closeCooks(); $('cooksBtn').focus(); };
$('cooksF').onkeydown = e => { if (e.key === 'Escape') { e.preventDefault(); $('cooksX').onclick(); } };
$('cooksF').onsubmit = async e => {
  e.preventDefault();
  const boxes = [...$('cooksL').querySelectorAll('input')].filter(b => b.checked !== b.defaultChecked), send = {};
  for (const b of boxes) (send[past[b.dataset.i].id] ??= {})[b.dataset.ph] = b.checked;
  const n = Object.keys(send).length, id = here;
  if (!n) { $('cooksX').onclick(); return; }
  $('cooksSave').disabled = true;
  const r = await setCookerCooks(id, send);
  $('cooksSave').disabled = false;
  if (!r.ok || !r.cooker) { $('cooksMsg').textContent = `Not saved: ${cookerError(r)}`; $('cooksSave').focus(); return; }
  const none = boxes.filter(b => b.dataset.ph === 'low_roast' && b.checked && !past[b.dataset.i].run).length;
  if (here === id) history.replaceState(null, '', '#' + id);
  await load();
  if (here !== id) return;             // another cooker was opened meanwhile
  $('cooksSaid').textContent = `Saved ${count(n, 'cook')}.` + (none ? ` ${none} without a run: no usable oven air readings.` : '');
  $('cooksBtn').focus();
};

// The runs of deleted cookers, at the foot of the page until they are moved
function lost() {
  $('lostP').hidden = !can || !orphans.length;
  $('lostMsg').textContent = cookers.length ? '' : 'Add a cooker first.';
  $('lostL').innerHTML = orphans.map(o => `<div class="ck-moves"><span>${esc(o.name)} (deleted): ${holds(o.cooks, o.runs)}</span>` + (cookers.length
    ? `<select aria-label="Move the runs of ${esc(o.name)} to">${cookers.map(c => `<option value="${esc(c.id)}">${esc(c.name)}</option>`).join('')}</select><button type="button" data-move="${esc(o.id)}">Move</button>` : '') + '</div>').join('');
}
$('lostL').onclick = async e => {
  const b = e.target.closest('[data-move]'); if (!b) return;
  const to = b.previousElementSibling.value;
  b.disabled = true;
  const r = await moveCooker(b.dataset.move, to);
  if (!r.ok || !r.cooker) { b.disabled = false; b.focus(); $('lostMsg').textContent = `Not moved: ${cookerError(r)}`; return; }
  history.replaceState(null, '', '#' + to);
  await load();
  $('name').scrollIntoView({ block: 'center' }); $('editBtn').focus();
};

// The empty-oven test (cookertest.js)
const testing = cookerTestPanel({
  cooker: () => (here ? cooker(here) : null), can: () => can,
  busy: () => { closeCooks(); if (editing !== null) form(null); },
  reload: async id => { if (id) history.replaceState(null, '', '#' + id); await load(); },
});

let watching = false;
async function load() {
  try {
    const got = await getCookerProfiles();
    orphans = got.orphans;
    cookers = got.cookers.map(c => ({ ...c, runs: c.runs.map(r => ({ ...r, cooker: c.id })) }));
  } catch (e) { $('lost').hidden = false; setTimeout(load, RETRY_MS); return; }
  $('lost').hidden = $('wait').hidden = true;
  $('none').hidden = cookers.length > 0; $('page').hidden = !cookers.length; $('top').hidden = false;
  lost();
  if (!cookers.length) { here = cmp = ''; $('pick').hidden = $('cmpL').hidden = true; return; }
  open(fromHash() || cookers.reduce((a, b) => (b.runs.length > a.runs.length ? b : a)).id);   // the one with the most to show
  if (watching) return;
  watching = true;
  // redraw when any chart changes width, not only the first
  const widths = () => CHARTS.map(i => $(i).clientWidth).join();
  let last = widths();
  const ro = new ResizeObserver(() => requestAnimationFrame(() => { const w = widths(); if (w !== last) { last = w; charts(); } }));
  for (const i of CHARTS) ro.observe($(i));
}
load();
// a view-only link is not offered buttons the server would refuse
async function controls() {
  try { can = !!(await getOverview()).can_control; $('addBtn').hidden = $('editBtn').hidden = $('cooksBtn').hidden = !can; lost(); testing.draw(); } catch (e) { setTimeout(controls, RETRY_MS); }
}
controls();
