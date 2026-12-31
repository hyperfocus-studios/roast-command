// Probes (probes.html): every device the radio hears, ours first, with each one's health, signal and probes
// (GET /api/radio/heard, #114; fixture: fixtures/heard.json), and the supported models (GET /api/radio/models).
// With the control link, a heard probe without a name can be given one (name-probe.js). Names and ids come from the radio and are untrusted: they go in as text nodes, never as HTML.
import { RADIO_SILENT, RADIO_STOPPED } from './words.js';
import { FIXTURE, getOverview, getHeard, getModels } from './state.js';
import { $, f1, ageText, withKey, cookLabel, LINK } from './util.js';
import { icon } from './icons.js';   // the page also needs css/icons.css
import { openNaming, refreshNaming } from './name-probe.js';

const POLL_MS = 5000;
// An icon from our own table (never from the device): the SVG text is static, so it is safe as markup.
const ico = name => { const s = h('span', { class: 'ico', 'aria-hidden': 'true' }); s.innerHTML = icon(name); return s; };
const connectsBy = d => d.transport === 'ble' ? 'bluetooth' : 'radio';   // every row has its transport, even before the models table loads
const ROLE_ICON = { meat: 'probe-meat', ambient: 'probe-oven' };
const h = (tag, attrs, ...kids) => { const el = document.createElement(tag); for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, v); el.append(...kids.flat().filter(k => k != null && k !== false)); return el; };
// Health is a word and a shape, never color alone (the same words as the phone page: connected, weak, lost)
const SHAPE = { connected: '●', weak: '◐', lost: '○', not_heard: '✕' };
const WORD = { not_heard: 'not heard' };
const ROLE = { meat: 'meat', ambient: 'oven air' };
let heard = null, models = null, cooks = new Map(), finished = new Set(), fetchedAt = 0, lost = false;

// Ages tick every second without rebuilding the page: each age element remembers how old it was when fetched.
const clocks = new WeakMap();
const secs = c => Math.round(c.base + (Date.now() - c.at) / 1000);
function clocked(el, base) { clocks.set(el, { base, at: fetchedAt }); return el; }
const ago = d => { const el = h('span', { class: 'age' }); el.textContent = ageText(Math.round(d.seconds_since)); return clocked(el, d.seconds_since); };
// A probe's own age: when the device was last heard, minus how long before that this probe was read. A probe unplugged
// from a working transmitter keeps its last number but stops being read.
// Without a timestamp for the probe, the device's own age is the best that is known (never "no age", which would look fresh).
const probeBase = (d, p) => p.read_at && d.last_heard ? Math.max(0, d.seconds_since + (Date.parse(d.last_heard) - Date.parse(p.read_at)) / 1000) : d.seconds_since;
// Fresh, old (dimmed, with the word "old"), or too old to show (the number is replaced). Never color alone.
function paintProbe(li) {
  const c = clocks.get(li), t = li.querySelector('.prl-t'), a = li.querySelector('.prl-age');
  if (!c) return;
  const age = c.base == null ? null : secs(c), temp = c.temp;
  const state = temp == null ? 'none' : age == null ? 'fresh' : age >= LINK.lostGapS ? 'lost' : age >= LINK.weakGapS ? 'old' : 'fresh';
  li.classList.toggle('prl-old', state === 'old' || state === 'lost');
  t.textContent = state === 'none' ? 'no reading' : state === 'lost' ? 'not read lately' : f1(temp) + '°';
  a.textContent = state === 'none' ? '' : age == null ? '' : state === 'fresh' ? `read ${ageText(age)}` : state === 'old' ? `old: read ${ageText(age)}` : `last ${f1(temp)}°, read ${ageText(age)}`;
}
const db = (v, unit = 'dB') => v == null ? 'not known' : `${v.toFixed(1).replace('-', '\u2212')} ${unit}`;
const status = s => h('span', { class: 'st h-' + s }, h('i', { 'aria-hidden': 'true' }, SHAPE[s] || '?'), WORD[s] || s);

// signal-to-noise as a bar: 0 to 30 dB, the weak limit (10 dB) marked. The number is always beside it.
function bar(snr) {
  const w = snr == null ? 0 : Math.max(0, Math.min(100, snr / 30 * 100));
  return h('span', { class: 'bar' + (snr != null && snr < 10 ? ' lowsnr' : ''), 'aria-hidden': 'true' }, h('i', { style: `width:${w}%` }));
}

// Bluetooth signal is in dBm and has its own scale, so it never goes on the dBFS bar above: -100 to -40 dBm across the bar,
// strong at -70 or more, weak under -85 (a guess for a thermometer a few meters away, not yet from data)
const DBM_WEAK = -85, DBM_STRONG = -70;
const dbmWord = v => v >= DBM_STRONG ? 'strong' : v >= DBM_WEAK ? 'fair' : 'weak';
function dbmBar(v) {
  const w = Math.max(0, Math.min(100, (v + 100) / 60 * 100));
  return h('span', { class: 'bar' + (v < DBM_WEAK ? ' lowsnr' : ''), 'aria-hidden': 'true' }, h('i', { style: `width:${w}%` }));
}
const sinceWords = s => s < 90 ? `${Math.round(s)} s` : s < 5400 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`;
// The advertisement is the only strength the thermometer gives, and it stops advertising once connected: one value taken
// just before connecting, so its age is said, never shown as live.
// After 10 minutes it says nothing about the link now: the number and its age stay, the bar and the word go.
const DBM_OLD_S = 600;
const signalFacts = d => d.signal_scale === 'dbm' && d.rssi_db != null
  ? [...(d.rssi_age_s != null && d.rssi_age_s >= DBM_OLD_S ? [] : [dbmBar(d.rssi_db), ' ']),
     `Bluetooth signal ${db(d.rssi_db, 'dBm')}${d.rssi_age_s != null && d.rssi_age_s >= DBM_OLD_S ? '' : ', ' + dbmWord(d.rssi_db)}`,
     h('small', { class: 'sub' }, d.rssi_age_s != null ? ` · measured ${sinceWords(d.rssi_age_s)} ago, just before it connected` : ' · measured just before it connected')]
  : [bar(d.snr_db), ' ', d.rssi_db == null && d.snr_db == null ? 'no signal reading' : `signal-to-noise ${db(d.snr_db)}, strength ${db(d.rssi_db, 'dBFS')}`];

// Replace only the children that changed, so selected text and announcements survive a refresh
function swap(box, next) {
  const old = [...box.children];
  if (old.length === next.length && old.every((o, i) => o.isEqualNode(next[i]))) return;
  next.forEach((n, i) => { if (!old[i] || !old[i].isEqualNode(n)) old[i] ? old[i].replaceWith(n) : box.append(n); });
  old.slice(next.length).forEach(o => o.remove());
}
// Counts of zero are calm gray; only a count above zero takes its color
const count = (n, word) => h('span', { class: 'cnt' + (n ? ' h-' + word : '') }, `${n} ${WORD[word] || word}`);
const counts = sm => [count(sm.connected, 'connected'), count(sm.weak, 'weak'), count(sm.lost, 'lost'), ...(sm.not_heard ? [count(sm.not_heard, 'not_heard')] : [])];

function fact(label, ...value) { return [h('dt', {}, label), h('dd', {}, ...value)]; }

function holders(p) {
  if (!p.cook_ids.length) return 'not held by a cook';
  return p.cook_ids.map(id => cooks.get(id) || cookLabel(id) || id).join(', ');
}

// ---- probes without a name: a reading and a button, only with the control link and while the transmitter is on the air
const jackKey = (model, id, probe) => JSON.stringify([model, id, probe]);
const canName = d => heard.full && heard.running && d.status !== 'lost';
function jacks(d) {
  return (d.unnamed || []).map(u => {
    const li = h('li', { class: 'jack' }, h('div', { class: 'prl-n' }, h('b', {}, `Probe ${u.probe}`), ' ', h('small', {}, 'no name yet')),
      h('div', { class: 'prl-r' }, h('span', { class: 'prl-t' }), h('small', { class: 'prl-age' })),
      canName(d) && u.temp_f != null ? h('button', { type: 'button', class: 'quiet', 'data-jack': jackKey(d.model, d.device_id, u.probe), 'aria-label': `Name probe ${u.probe} of id ${d.device_id}` }, `Name probe ${u.probe}`) : null);
    clocks.set(li, { base: probeBase(d, u), at: fetchedAt, temp: u.temp_f });
    paintProbe(li);
    return li;
  });
}
const focusJack = key => { const b = [...document.querySelectorAll('[data-jack]')].find(x => x.dataset.jack === key); if (b) b.focus({ preventScroll: true }); return !!b; };
const everyTx = () => [...(heard.unheard || []), ...heard.devices.filter(d => d.ours)];
const runningCook = p => p.cook_ids.filter(id => !finished.has(id)).map(id => cooks.get(id)).find(Boolean);

// The server refuses these too: a new id may be a running cook's transmitter with new batteries, unless that one was heard
// after this one appeared. Gives the cook's probe, or null.
function maybeACooks(d) {
  if (d.ours) return null;
  for (const t of everyTx()) {
    if (t.model !== d.model || (t.last_heard && Date.parse(t.last_heard) > Date.parse(d.first_heard))) continue;
    const p = t.probes.find(runningCook);
    if (p) return { name: p.label || p.probe_id, cook: runningCook(p) };
  }
  return null;
}

function nameJack(key) {
  const [model, device_id, probe] = JSON.parse(key);
  const lookup = () => {
    const d = heard.devices.find(x => x.model === model && x.device_id === device_id), u = d && (d.unnamed || []).find(x => x.probe === probe);
    return u ? { d, u, age: probeBase(d, u) + (Date.now() - fetchedAt) / 1000, held: maybeACooks(d) } : null;
  };
  const f = lookup();
  if (!f) return;
  const all = everyTx().flatMap(d => d.probes.map(p => ({ d, p })));
  const names = all.map(({ d, p }) => ({ probe_id: p.probe_id, name: p.label || p.probe_id, dev: d.device_id, probe: p.probe, cook: runningCook(p) }));
  openNaming({ model, device_id, probe }, { d: f.d, names, lookup, closed: async message => {
    if (message == null) { focusJack(key); return; }
    $('msg').textContent = message;
    await load();
    $('msg').focus();
  } });
}
document.addEventListener('click', e => { const b = e.target.closest('[data-jack]'); if (b) nameJack(b.dataset.jack); });

// An empty probe list is a new setup: say what to do in place of "none of ours has been heard"
function setupNote(others) {
  const sm = heard.summary, fresh = heard.radio && heard.running && !sm.ours;
  $('ours').hidden = fresh;
  $('setup').hidden = !fresh;
  const say = sm.receiver_message ? `${sm.receiver_message} rtl_433 said: ${sm.receiver_error}`
    : heard.full === false ? 'No probes are set up yet. Open the control link to name them.'
      : others.length ? 'No probes are set up yet. Find your transmitter below and name its probes.'
        : 'No probes are set up yet. Switch on a transmitter and it appears here.';
  if ($('setup').textContent !== say) $('setup').textContent = say;
}

function tx(d) {
  const battery = d.battery_pct != null ? `${Math.round(d.battery_pct)}%` : d.battery_reported === false ? 'not reported by this model' : 'not known';
  return h('article', { class: 'tx h-' + d.status, 'aria-label': (d.name || d.model) + ' ' + d.device_id },
    h('div', { class: 'top' }, h('div', {}, h('h3', {}, ico(connectsBy(d)), d.name || d.model), h('p', { class: 'id' }, `${d.model} · id ${d.device_id}${d.band ? ' · ' + d.band : ''}`)), status(d.status)),
    d.status === 'not_heard'
      ? h('dl', { class: 'facts' }, fact('Last heard', 'not since the server started'), fact('Battery', battery), fact('Tried', d.tested || 'not in the models table'))
      : h('dl', { class: 'facts' },
        fact('Last heard', ago(d)),
        fact('Packets', `${d.packets_per_min} a minute`),
        fact('Signal', ...signalFacts(d)),
        fact('Battery', battery),
        fact('Tried', d.tested || 'not in the models table')),
    d.hint ? h('p', { class: 'hint', role: 'note' }, d.hint) : null,
    d.status === 'not_heard' && connectsBy(d) === 'bluetooth' ? h('p', { class: 'hint', role: 'note' }, 'Close the TempPro app: only one can connect.') : null,
    h('ul', { class: 'prl' }, ...d.probes.map(p => {
      const li = h('li', {}, h('div', { class: 'prl-n' }, ROLE_ICON[p.role] ? ico(ROLE_ICON[p.role]) : '', h('b', {}, p.label || p.probe_id), ' ', h('small', {}, `${p.probe_id} · probe ${p.probe} · ${ROLE[p.role] || p.role}`)),
        h('div', { class: 'prl-r' }, h('span', { class: 'prl-t' }), h('small', { class: 'prl-age' })), h('span', { class: 'prl-by' }, holders(p)));
      clocks.set(li, { base: d.status === 'not_heard' ? null : probeBase(d, p), at: fetchedAt, temp: p.temp_f });
      paintProbe(li);
      return li;
    }), ...jacks(d)));
}

function other(d) {
  return h('li', {}, h('b', {}, d.name || d.model), ' ', h('small', {}, `${d.model} · id ${d.device_id}`),
    h('span', {}, status(d.status), ' heard ', ago(d)), h('span', {}, `${d.packets_per_min} a minute`), h('span', {}, d.signal_scale === 'dbm' && d.rssi_db != null ? `Bluetooth signal ${db(d.rssi_db, 'dBm')}` : d.snr_db == null ? 'no signal reading' : `signal-to-noise ${db(d.snr_db)}`),
    heard.full && (d.unnamed || []).length ? h('ul', { class: 'prl' }, ...jacks(d)) : null);
}

function render() {
  $('lost').hidden = !lost;
  if (!heard) return;
  // not heard first: a transmitter in the probe map that nothing has been heard from since the server started
  const ours = [...(heard.unheard || []), ...heard.devices.filter(d => d.ours)], others = heard.devices.filter(d => !d.ours), sm = heard.summary;
  const stopped = heard.radio && !heard.running, silent = heard.radio && heard.running && sm.radio_silent;
  const at = document.activeElement && document.activeElement.dataset.jack;   // a refresh replaces the button that has the focus
  setupNote(others);
  // The radio's own state comes first: a stopped radio hears nothing, so "not heard, check the battery" would blame the probes
  const sum = !heard.radio ? '' : stopped ? 'the radio is not running' : sm.receiver_message ? "the radio can't hear anything" : silent ? 'the radio is silent' : null;
  // always elements, never a bare text node: swap() only sees children, so a text node left by an earlier state would stay
  swap($('oursSum'), sum !== null || !ours.length ? (sum ? [h('span', { class: 'sumw' }, sum)] : []) : counts(sm));
  const box = $('ours');
  if (!heard.radio) swap(box, [h('p', { class: 'rc-empty' }, 'No radio is running, so there is nothing to show here. Readings can still be typed in during a cook. Start the server with ', h('code', {}, '--radio'), ' to hear the probes.')]);
  else if (stopped) swap(box, [h('p', { class: 'rc-empty', role: 'status' }, sm.start_error ? `The radio did not start: ${sm.start_error}` : RADIO_STOPPED)]);
  else if (!ours.length) swap(box, [h('p', { class: 'rc-empty' }, 'The radio is running but none of our transmitters has been heard yet. Check that the probes are on, and that their batteries are in.')]);
  else swap(box, [...(sm.receiver_message ? [h('p', { class: 'rc-empty', role: 'status' }, `${sm.receiver_message} rtl_433 said: ${sm.receiver_error}`)] : []), ...(silent && !sm.receiver_message ? [h('p', { class: 'rc-empty', role: 'status' }, RADIO_SILENT)] : []), ...ours.map(tx)]);
  // Neighbors' ids come only with the control key; without it the page says how many there are
  $('otherSec').hidden = !others.length && !(sm.others && !heard.full);
  swap($('others'), heard.full === false && sm.others ? [h('li', {}, `${sm.others} other transmitter${sm.others === 1 ? '' : 's'} heard nearby. Their ids are shown only with the control link.`)] : others.map(other));
  if (at && document.activeElement === document.body) focusJack(at);
  refreshNaming();
  $('modelsSec').hidden = !models || !models.length || !heard.radio;
  if (models && !$('models').firstChild) $('models').replaceChildren(
    h('thead', {}, h('tr', {}, ...['Model', 'Connects by', 'Probes', 'Battery', 'Tried'].map(t => h('th', { scope: 'col' }, t)))),
    h('tbody', {}, ...models.map(m => h('tr', {}, h('th', { scope: 'row' }, m.name, h('small', {}, ' ' + m.model)), h('td', {}, `${m.transport === 'rtl_433' ? 'radio' : m.transport === 'ble' ? 'Bluetooth' : m.transport}, ${m.band}`), h('td', {}, String(m.probes)),
      h('td', {}, m.battery_reported ? 'reported' : 'not reported'), h('td', {}, m.tested)))));
  $('upd').textContent = lost ? 'offline' : 'updated ' + Math.round((Date.now() - fetchedAt) / 1000) + 's ago';
}

async function load() {
  try {
    const [hd, ov] = await Promise.all([getHeard(), getOverview().catch(() => null)]);
    heard = hd; fetchedAt = Date.now(); lost = false;
    if (ov) finished = new Set((ov.cooks || []).filter(c => c.phase === 'done').map(c => c.cook_id));
    if (ov) cooks = new Map((ov.cooks || []).map(c => [c.cook_id, c.name || cookLabel(c.cook_id) || c.cook_id]));
    if (!models) { models = await getModels().catch(() => null); }
  } catch (e) { lost = true; }
  render();
}

load();
if (!FIXTURE) setInterval(load, POLL_MS);
else window.__probesRefresh = load;   // fixture mode only: lets a test serve a second response without waiting 5 s
// every second only the ages move, so selected text stays selected
setInterval(() => {
  $('lost').hidden = !lost;
  $('upd').textContent = lost ? 'offline' : 'updated ' + Math.round((Date.now() - fetchedAt) / 1000) + 's ago';
  document.querySelectorAll('.age').forEach(el => { const c = clocks.get(el); if (c) el.textContent = ageText(secs(c)); });
  document.querySelectorAll('.prl > li').forEach(paintProbe);
  refreshNaming();
}, 1000);
