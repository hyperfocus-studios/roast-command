// The completed-cook screen (#206): what a cook came to, drawn from its own debrief and the Record (one renderer, two places).
//   openDone(cookId, { sound })   a full-screen dialog over the dashboard (banners.js opens it when a cook is marked done)
//   done.html?cook=<id>           the same page on its own, for Home and Past cooks
// Numbers come from GET /api/cooks/<id>/debrief (roastcmd/debrief.py) and GET /api/awards?cook=<id> (`this_cook`, roastcmd/awards.py);
// nothing is recomputed here. It says what happened and what was earned. A miss is never shown as a loss, a missing figure says why
// it is missing, and a cook whose safe temperature is not confirmed gets the warning in place of the celebration.
import { loadFailed, carveCheck, oneSpot } from './words.js';
import { KEY, FIXTURE } from './state.js';
import { $, esc, ampm, f0, durHM, withKey, PHASE_NAME } from './util.js';
import { latestBadge, insignia, previous } from './record.js';
import { prefs } from './prefs.js';
import { celebrate, armUnlock } from './alerts.js';
import './theme.js';

const title = t => (t ? t.replace(/^\w/, x => x.toUpperCase()) : '');
const mins = m => { const a = Math.round(Math.abs(m)); return a < 90 ? a + ' min' : durHM(a); };
const T = s => (s == null ? null : new Date(s).getTime());
const deg = v => (v == null ? '--' : f0(v) + '°F');
const reduced = () => document.documentElement.dataset.motion === 'reduce' || matchMedia('(prefers-reduced-motion: reduce)').matches;
const num = n => Number(n).toLocaleString();

async function getJson(url, fixture) {
  const r = FIXTURE ? await fetch(fixture) : await fetch(url, { headers: KEY ? { 'X-Roast-Key': KEY } : {} });
  if (!r.ok) throw new Error('HTTP ' + r.status);
  return r.json();
}
export async function loadDebrief(id) {
  if (FIXTURE) {
    const j = await (await fetch('fixtures/debrief.json')).json();
    return j.debriefs[id] || Object.values(j.debriefs).find(d => d.finished) || null;   // the fixture holds a few cooks, not every id
  }
  return getJson(`/api/cooks/${encodeURIComponent(id)}/debrief`);
}
export async function loadThisCook(id) {
  const all = await getJson(`/api/awards?cook=${encodeURIComponent(id)}`, 'fixtures/awards.json');
  // the badges need to know which awards are holiday editions and which come around again
  return all.this_cook ? { ...all.this_cook, seasonal: all.seasonal, recurring: all.recurring } : null;
}

// ---------------------------------------------------------------- what the page says
// Not safe until the profile's safe temperature is confirmed: the same test as the banner and the debrief.
export const safeState = d => {
  const t = d.temps || {};
  return t.safe_temp_f == null ? 'none' : t.reached_safe === true ? 'safe' : t.reached_safe === false ? 'not' : 'unknown';
};

export function headline(d) {
  const din = d.dinner || {};
  if (!din.t) return din.why || 'No serve time was logged for this cook.';
  const at = 'Served at ' + ampm(T(din.t));
  if (!din.target) return at + '. No dinner time was set.';
  const m = Math.round(din.late_min ?? (T(din.t) - T(din.target)) / 60000), at2 = ampm(T(din.target));
  return at + (m === 0 ? `, on the ${at2} dinner target` : `, ${Math.abs(m)} min ${m < 0 ? 'before' : 'after'} the ${at2} dinner target`);
}

const peak = d => {
  const ps = ((d.temps || {}).probes || []).filter(p => !p.manual && p.peak_f != null);
  return ps.length ? ps.reduce((a, b) => (b.peak_f > a.peak_f ? b : a)) : null;
};

function results(d) {
  const p = d.pull || {}, din = d.dinner || {}, a = d.accuracy || {}, pk = peak(d);
  const tile = (name, big, small, i) => `<div class="tile rv" style="--i:${i}"><dt>${esc(name)}</dt><dd>${big}</dd><dd class="x">${small}</dd></div>`;
  const pulled = p.t
    ? tile('Pulled', esc(ampm(T(p.t))), esc(`Target ${deg(p.temp_target_f ?? d.plan?.pull_temp_f)}${p.reached ? `, reached at ${ampm(T(p.reached))}` : ''}`), 3)
    : tile('Pulled', '--', esc(p.why || 'No pull was logged.'), 3);
  let served;
  if (!din.t) served = tile('Served', '--', esc(din.why || 'No serve time was logged.'), 4);
  else {
    const m = din.late_min == null ? null : Math.round(din.late_min);
    const vs = !din.target ? 'No dinner time was set.' : m == null ? `Dinner target ${ampm(T(din.target))}`
      : m === 0 ? `On the ${ampm(T(din.target))} dinner target` : `${Math.abs(m)} min ${m < 0 ? 'before' : 'after'} the ${ampm(T(din.target))} target`;
    served = tile('Served', esc(ampm(T(din.t))), esc(vs), 4);
  }
  let fc;
  if (a.error_min == null) fc = tile('Forecast', '--', esc(a.why || 'No forecast was kept for this cook.'), 5);
  else {
    const e = a.error_min;
    const w = Math.abs(e) < .5 ? 'Pull matched the halfway forecast' : `Pull ${mins(e)} ${e > 0 ? 'before' : 'after'} the halfway forecast`;
    fc = tile('Forecast against the pull', esc(Math.abs(e) < .5 ? 'Exact' : mins(e)), esc(w + (a.in_window == null ? '' : a.in_window ? ', inside the 80% window' : ', outside the 80% window')), 5);
  }
  const hi = pk
    ? tile('Highest probe temperature', esc(deg(pk.peak_f)), esc(pk.carryover_f != null ? `${f0(pk.carryover_f)}°F of carryover after the pull` : 'Carryover not measured'), 6)
    : tile('Highest probe temperature', '--', esc((d.temps || {}).why || 'No probe readings after the pull.'), 6);
  return `<dl class="tiles">${pulled}${served}${fc}${hi}</dl>`;
}

function stats(d) {
  const phases = (d.phases || []).filter(x => x.minutes != null && x.minutes > 0.05);
  const total = phases.reduce((s, x) => s + x.minutes, 0);
  const plan = d.plan || {};
  const nm = x => (x.phase === 'low_roast' ? ((plan.sear_min ?? 10) > 0 ? 'Low roast' : 'Roast') : PHASE_NAME[x.phase] || x.phase);
  const bar = phases.length ? `<div class="pbar" role="img" aria-label="Time in each phase: ${esc(phases.map(x => nm(x) + ' ' + mins(x.minutes)).join(', '))}">` +
    phases.map((x, i) => `<i style="flex:${x.minutes} 1 0;--k:${i}"></i>`).join('') + '</div>' +
    `<ul class="plegend">${phases.map((x, i) => `<li style="--k:${i}"><span class="sw" aria-hidden="true"></span>${esc(nm(x))} <b>${esc(mins(x.minutes))}</b></li>`).join('')}</ul>` : `<p class="x">No phase times were logged.</p>`;
  const o = d.oven || {}, lh = o.longest_hold;
  const hold = lh ? `<b class="cnt" data-to="${Math.round(lh.minutes)}" data-unit=" min">${Math.round(lh.minutes)} min</b><small>${esc(`at the ${f0(lh.setpoint_f)}°F set point (oven probe reading ${f0(lh.read_f)}°F, within ${f0(lh.within_f)}°F)`)}</small>`
    : `<b>--</b><small>${esc(o.hold_why || 'No oven probe readings.')}</small>`;
  const al = d.alerts || [], alarms = al.filter(x => x.level === 'alarm').length, warns = al.length - alarms;
  const split = [alarms && `${alarms} ${alarms === 1 ? 'alarm' : 'alarms'}`, warns && `${warns} ${warns === 1 ? 'warning' : 'warnings'}`].filter(Boolean).join(', ');
  const rr = d.readings_received;
  return `<div class="statgrid">
    <div class="stat rv" style="--i:8"><span>Readings received</span>${rr == null ? '<b>--</b>' : `<b class="cnt" data-to="${rr}">${num(rr)}</b>`}<small>${rr ? `from ${d.radio_probes || 'the'} radio probe${d.radio_probes === 1 ? '' : 's'}` : 'No radio readings were kept.'}</small></div>
    <div class="stat rv" style="--i:9"><span>Longest steady oven temperature</span>${hold}</div>
    <div class="stat rv" style="--i:10"><span>Alerts raised</span><b>${al.length ? num(al.length) : 'None'}</b><small>${al.length ? esc(split) : 'Nothing needed attention.'}</small></div>
  </div>
  <div class="phases rv" style="--i:11"><h3>Time in each phase</h3>${bar}</div>`;
}

function accomplishments(a, d) {
  if (!a) return '<p class="x">The Record has nothing for this cook.</p>';
  const out = [];
  if (!a.counted) return `<p class="x">This cook is not counted in the Record: ${esc(a.why || 'it was not finished').replace(/\.+$/, '')}.</p>`;
  const earned = a.earned || [];
  if (earned.length) {
    out.push(`<ul class="earned">${earned.map((e, i) => `<li class="award" style="--i:${14 + i}">${latestBadge(a, e)}<b>${esc(e.name)}</b><span>${esc(e.levels > 1 ? `Level ${e.level} of ${e.levels}` : 'Earned')}${e.period ? ' · ' + esc(e.period) : ''}</span></li>`).join('')}</ul>`);
  } else out.push('<p class="x">No new awards this cook. It still counts toward your rank.</p>');
  const r = a.rank, nx = r && r.next;
  if (r) {
    const base = previous(r);
    const pct = nx ? Math.max(0, Math.min(100, Math.round(100 * (nx.have - base) / Math.max(1, nx.need - base)))) : 100;
    out.push(`<div class="rankline rv" style="--i:${16 + earned.length}">${insignia(r.insignia.kind, r.insignia.count)}<div><h3>${esc(r.name)}${a.rank_up ? ' <i class="tag">Promoted</i>' : ''}</h3>` +
      (a.rank_up && a.rank_before ? `<p>Up from ${esc(a.rank_before.name)}.</p>` : '') +
      (nx ? `<p>${nx.left} more counted cook${nx.left === 1 ? '' : 's'} to ${esc(nx.name)}.</p><div class="meter" role="img" aria-label="${pct}% of the way to ${esc(nx.name)}"><i style="width:${pct}%"></i></div>` : '<p>Highest rank.</p>') + '</div></div>');
  }
  return out.join('');
}

function notSafe(d, st) {
  const t = d.temps || {}, pr = d.profile || {};
  const head = st === 'not' ? 'NOT SAFE YET' : 'Safe temperature not confirmed';
  const spot = pr.safe_spot || 'the thickest part';
  return `<section class="warnbox" aria-labelledby="warnH"><h2 id="warnH">${esc(head)}</h2>` +
    `<p>${esc(t.safe_why || (st === 'not' ? 'The meat has not reached its safe temperature.' : 'There is no reading to show it reached its safe temperature.'))}</p>` +
    `<p>${esc(carveCheck(spot, t.safe_temp_f, !!pr.safe_two_spots))}</p></section>`;
}

// The whole page body. `a` is the this_cook record, a promise, or null while it is still loading.
export function pageHtml(d, { close, canControl }) {
  const st = safeState(d), what = [title(d.cut_name), d.weight_lb != null ? d.weight_lb + ' lb' : ''].filter(Boolean).join(', ');
  const name = title(d.label) || what || 'This cook';
  const done = d.finished || d.phase === 'done';
  const id = encodeURIComponent(d.id);
  const unsafe = st === 'not' || st === 'unknown';
  const next = [
    `<a class="btn pri" href="${esc(withKey('debrief.html?cook=' + id))}">Open the full debrief</a>`,
    canControl ? `<a class="btn" href="${esc(withKey('debrief.html?cook=' + id + '#notesH'))}">Add a note</a>` : '',
    canControl ? `<a class="btn" href="${esc(withKey('setup.html'))}">Start another cook</a>` : '',
    d.setup && canControl ? `<a class="btn" href="${esc(withKey('setup.html?from=' + id))}">Cook this again</a>` : '',
    !unsafe && done && prefs.levels.complete && prefs.volume > 0 ? '<button type="button" class="btn" id="doneSound">Play the finish sound</button>' : '',
    close,
  ].join('');
  return `<p class="eyebrow rv" style="--i:0">${unsafe ? 'Cook marked done' : done ? 'Cook complete' : 'Cook in progress'}</p>
    <h1 id="doneT" tabindex="-1" class="rv" style="--i:1">${esc(name)}</h1>
    <p class="sub rv" style="--i:2">${done ? esc(headline(d)) : 'This cook is not marked done yet, so there is no result to show.'}</p>
    ${done && st === 'safe' && oneSpot(d.temps.one_spot) ? `<p class="sub rv" style="--i:2">${esc(oneSpot(d.temps.one_spot))}</p>` : ''}
    ${unsafe && done ? notSafe(d, st) : ''}
    ${done ? `<section aria-labelledby="doneR"><h2 id="doneR">Result</h2>${results(d)}</section>
    <section aria-labelledby="doneS"><h2 id="doneS">Stats</h2>${stats(d)}</section>
    <section aria-labelledby="doneA"><h2 id="doneA">Accomplishments</h2><div id="doneAcc" role="status">${unsafe ? '<p class="x">Awards for this cook show once its safe temperature is confirmed.</p>' : '<p class="x">Loading accomplishments…</p>'}</div></section>` : ''}
    <nav class="next" aria-label="Next step">${next}</nav>`;
}

// numbers count up once, unless motion is reduced; at rest the page holds one copy of each figure
function countUp(root) {
  if (reduced()) return;
  for (const el of root.querySelectorAll('.cnt[data-to]')) {
    const to = Number(el.dataset.to), unit = el.dataset.unit || '', final = el.textContent;
    const said = document.createElement('span');
    said.className = 'vh'; said.textContent = final;
    el.setAttribute('aria-hidden', 'true'); el.after(said);
    const t0 = performance.now(), dur = 1100;
    const step = now => {
      const k = Math.min(1, (now - t0) / dur), e = 1 - (1 - k) ** 3;
      el.textContent = k < 1 ? num(Math.round(to * e)) + unit : final;
      if (k < 1) requestAnimationFrame(step); else { el.removeAttribute('aria-hidden'); said.remove(); }
    };
    requestAnimationFrame(step);
  }
}

async function fillAccomplishments(root, d, cookId) {
  const box = root.querySelector('#doneAcc');
  if (!box || safeState(d) === 'not' || safeState(d) === 'unknown') return;
  try { box.innerHTML = accomplishments(await loadThisCook(cookId), d); }
  catch (e) { console.warn(e); box.innerHTML = `<p class="x">${esc(loadFailed('the accomplishments'))}</p>`; }
}

function wireSound(root, auto) {
  const btn = root.querySelector('#doneSound');
  const say = t => { const s = root.querySelector('#doneAcc'); if (s && t) s.dataset.sound = t; };
  const play = () => {
    const r = celebrate();
    if (btn) { btn.textContent = r === 'locked' ? 'Tap the page, then play the finish sound' : 'Play the finish sound'; }
    return r;
  };
  if (btn) btn.onclick = play;
  armUnlock();
  if (auto && btn) say(play());
}

// ---------------------------------------------------------------- the dialog over the dashboard
let current = null, currentCook = null;
export function isOpen() { return !!current; }
export const openCook = () => currentCook;

// The banners go to the top of <body> while the results are open. On the phone they sit inside the page column, which is made
// inert and lies under the results; at the top level they stay above the results and can be pressed. Returns the way back.
function liftBanners() {
  const host = document.querySelector('.banners');
  if (!host || host.parentNode === document.body) return () => {};
  const mark = document.createComment('banners'), was = host.className;
  host.before(mark);
  host.classList.add('over');
  document.body.append(host);
  return () => { host.className = was; if (mark.isConnected) mark.replaceWith(host); else host.remove(); };
}
export function closeDone() { if (current) current(); }

export async function openDone(cookId, { sound = false } = {}) {
  if (current) return current;
  const opener = document.activeElement;
  const el = document.createElement('div');
  el.className = 'results-screen';
  el.setAttribute('role', 'dialog');
  el.setAttribute('aria-modal', 'true');
  el.setAttribute('aria-labelledby', 'doneT');
  el.innerHTML = '<div class="done-in"><p class="x" role="status">Loading the results…</p></div>';
  document.body.append(el);
  const lowerBanners = liftBanners();
  const hidden = [...document.body.children].filter(c => c !== el && !c.classList.contains('banners') && !c.inert);
  for (const c of hidden) c.inert = true;   // the page behind is not reachable by keyboard or screen reader; banners stay, so an alarm is never hidden
  const close = () => {
    document.removeEventListener('keydown', onKey, true);
    for (const c of hidden) c.inert = false;
    el.remove(); current = null; currentCook = null;
    lowerBanners();
    if (opener && opener.isConnected && opener.focus) opener.focus();
  };
  const onKey = e => { if (e.key === 'Escape' && !e.target.closest?.('.banners')) { e.preventDefault(); close(); } };
  document.addEventListener('keydown', onKey, true);
  current = close; currentCook = cookId;
  const inner = el.firstElementChild;
  try {
    const d = await loadDebrief(cookId);
    if (!d) throw new Error('no such cook');
    if (!el.isConnected) return close;
    inner.innerHTML = '<div class="done-top"><span class="done-tag">Roast Command</span><button type="button" class="btn" data-close>Close</button></div>' +
      pageHtml(d, { canControl: d.can_control !== false, close: '' });
    inner.querySelectorAll('[data-close]').forEach(b => { b.onclick = close; });
    el.scrollTop = 0;
    const h = $('doneT');
    if (h) h.focus({ preventScroll: true });
    countUp(inner);
    wireSound(inner, sound && safeState(d) !== 'not' && safeState(d) !== 'unknown');
    fillAccomplishments(inner, d, cookId);
  } catch (e) {
    console.warn(e);
    inner.innerHTML = `<p class="x" role="status">${esc(loadFailed('the results'))}</p><button type="button" class="btn" data-close>Close</button>`;
    inner.querySelector('[data-close]').onclick = close;
    inner.querySelector('[data-close]').focus();
  }
  return close;
}

// ---------------------------------------------------------------- done.html
if (document.getElementById('doneRoot')) {
  const root = $('doneRoot'), id = new URLSearchParams(location.search).get('cook') || (FIXTURE ? 'fixture' : null);   // the fixture has no cook of its own to name
  const back = () => { if (history.length > 1 && document.referrer) history.back(); else location.href = withKey('cooks.html'); };
  (async () => {
    try {
      if (!id) throw new Error('no cook');
      const d = await loadDebrief(id);
      if (!d) throw new Error('no such cook');
      document.title = `${title(d.label) || 'Cook'}: Roast Command results`;
      root.innerHTML = pageHtml(d, { canControl: d.can_control !== false, close: '<button type="button" class="btn" data-close>Back</button>' });
      root.querySelectorAll('[data-close]').forEach(b => { b.onclick = back; });
      $('doneT').focus({ preventScroll: true });
      countUp(root);
      wireSound(root, false);
      fillAccomplishments(root, d, d.id || id);
    } catch (e) {
      console.warn(e);
      root.innerHTML = `<p class="x" role="status">${esc(id ? loadFailed('this cook') : 'Open a cook from Home or Past cooks to see its results.')}</p>`;
    }
  })();
}
