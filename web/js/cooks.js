// Overview of every cook (GET /api/overview, docs/VIEW_STATE.md "Several cooks"): a card per active cook
// with links to its pages, cooks that can be resumed, and which cook holds each radio probe. Pages that
// are told to pick a cook (409, or the socket's `cooks` message) come here. Polls; no WebSocket.
import { KEY, FIXTURE, getOverview } from './state.js';
import { resumeCook, closeCook, assignProbe, relinkQuestions, relinkButtons, bindRelinkButtons } from './commands.js';
import { phonePanelHtml, isFullscreen, onFullscreenChange } from './phone-link.js';
import { carveCheck, oneSpot } from './words.js';
import { pullTemp, T, $, esc, ampm, f0, f1, PHASE_NAME, withKey, cookLabel, pastPull, checkFirst } from './util.js';

const POLL_MS = 5000;
let ov = null, lastOk = 0, lost = false, confirming = '', busy = false, phoneFor = '';   // phoneFor: the cook whose "Open on phone" code is open

// At phone width "Open on phone" opens the phone page itself (a phone cannot scan its own screen); on a computer it shows the code.
// The code is not offered in full screen: a TV shows the page to the room.
const narrow = () => matchMedia('(max-width: 600px)').matches;
const phoneButton = c => {
  const who = esc(c.name || c.cook_id);
  if (narrow()) return `<a class="btn" href="${esc(cookLink('phone.html', c.cook_id))}" aria-label="Open ${who} on phone">Open on phone</a>`;
  return isFullscreen() ? '' : `<button type="button" data-act="phone" data-id="${esc(c.cook_id)}" aria-expanded="${phoneFor === c.cook_id}" aria-label="Open ${who} on phone">Open on phone</button>`;
};

const MARKED = 'Marked done';   // a done cook that is not confirmed safe: never "Served"
const STATUS = { on_track: ['On track', 'good'], ahead: ['Ahead', 'good'], behind: ['Behind', 'warn'], insufficient_data: ['Learning', ''] };
// A silent meat probe is left out of "Coolest meat", so the card says so, in the words of the dashboard's note (#728).
const silentLine = p => {
  const min = p.last_seen ? Math.round((T(ov.now) - T(p.last_seen)) / 60000) : null;
  return `Check the meat at ${p.label || p.probe_id} with a thermometer and enter reading. ` + (min == null || p.last_temp_f == null ? 'No reading yet.' : `No reading for ${min} min. Last ${f1(p.last_temp_f)}°F.`);
};
// The safe temperature was reached, but maybe at one spot only: what the dashboard and the phone say about the other one.
const spotLine = c => !c.one_spot ? '' : c.phase === 'done' ? oneSpot(c.one_spot) : carveCheck(c.profile.safe_spot, c.profile.safe_temp_f, c.profile.safe_two_spots);
const nameOf = id => { const c = (ov?.cooks || []).find(x => x.cook_id === id); return c ? c.name || cookLabel(id) || id : cookLabel(id) || id; };
const cookLink = (page, id) => withKey(page + '?cook=' + encodeURIComponent(id));

// Replace an element's content only when it changed, and put keyboard focus back on the same control
// (matched by data-act and data-id, or a link's href): the page refreshes every few seconds.
function setHtml(el, html) {
  if (el.dataset.html === html) return;
  const f = document.activeElement, inside = f && f !== document.body && el.contains(f);
  const key = inside ? (f.dataset.act ? `[data-act="${CSS.escape(f.dataset.act)}"]${f.dataset.id ? `[data-id="${CSS.escape(f.dataset.id)}"]` : ''}` : f.getAttribute('href') ? `a[href="${CSS.escape(f.getAttribute('href'))}"]` : '') : '';
  el.innerHTML = html; el.dataset.html = html;
  if (key) el.querySelector(key)?.focus();
}

function msg(text, err) { $('msg').textContent = text || ''; $('msg').className = 'msg' + (err ? ' err' : ''); }

async function load() {
  try {
    ov = await getOverview();
    lastOk = Date.now(); lost = false;
  } catch (e) {
    lost = true;
  }
  render();
}

function render() {
  $('lost').hidden = !lost;
  if (!ov) return;
  const can = !!ov.can_control;
  $('ctlChip').textContent = can ? 'Control' : 'View only';
  const now = T(ov.now);
  $('hdr').textContent = 'Home · ' + new Date(now).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' }) + (ov.mode !== 'live' ? ` · ${ov.mode}` : '');
  document.querySelectorAll('[data-control]').forEach(el => { el.hidden = !can; });
  // the radio's battery-change questions, here too when no cook holds those probes (#102)
  setHtml($('relinkQ'), relinkQuestions(ov).map(q => `<div class="ask">${esc(q.text)}${relinkButtons(q, can)}</div>`).join(''));
  renderCards(can);
  renderResumable(can);
  renderProbes(can);
  tickUpd();
}

function stat(label, value, sub) {
  return `<div class="stat"><span>${label}</span><b>${value}</b>${sub ? `<small>${sub}</small>` : ''}</div>`;
}

function renderCards(can) {
  const cooks = ov.cooks || [];
  $('empty').hidden = cooks.length > 0;
  const labels = Object.fromEntries((ov.probes || []).map(p => [p.probe_id, p.label || p.probe_id]));
  setHtml($('cards'), cooks.map(c => {
    const check = checkFirst(c);   // food safety: it takes the place of the status, and there are no results to celebrate yet (#725)
    const st = check ? [check, 'warn'] : STATUS[c.status] || null;
    const due = c.pull_due;
    const phase = c.phase ? (check && c.phase === 'done' ? MARKED : PHASE_NAME[c.phase] || c.phase) : 'Starting';
    const label = cookLabel(c.cook_id);
    const probes = (c.probe_ids || []).map(id => esc(labels[id] || id)).join(', ');
    const sure = confirming === c.cook_id;
    const actions = sure
      ? `<div class="confirm" role="group" aria-label="Confirm close"><p>Close <b>${esc(c.name || c.cook_id)}</b>? The server stops following it. Its files stay, and you can resume it later.</p>
         <div class="row"><button type="button" class="danger" data-act="close-yes" data-id="${esc(c.cook_id)}">Close cook</button><button type="button" data-act="close-no" data-id="${esc(c.cook_id)}">Cancel</button></div></div>`
      : `<div class="row"><a class="btn pri" href="${esc(cookLink('./', c.cook_id))}" aria-label="Dashboard for ${esc(c.name || c.cook_id)}">Dashboard</a>${phoneButton(c)}${c.phase === 'done' && !check ? `<a class="btn" href="${esc(withKey('done.html?cook=' + encodeURIComponent(c.cook_id)))}" aria-label="Results for ${esc(c.name || c.cook_id)}">Results</a>` : ''}${can ? `<button type="button" class="quiet" data-act="close" data-id="${esc(c.cook_id)}">Close…</button>` : ''}</div>`;
    return `<article class="card" data-cook="${esc(c.cook_id)}" aria-label="${esc(c.name || c.cook_id)}">
      <div class="top"><h3>${esc(c.name || c.cook_id)}</h3><span class="ph rc-chip">${esc(phase)}</span></div>
      <div class="id">${label ? esc(label) + ' · ' : ''}${esc(c.cook_id)}</div>
      <div class="stats">
        ${stat('Coolest meat', f1(c.meat_f) + '°F', c.pull_temp_f != null ? 'pull at ' + pullTemp(c) : '')}
        ${stat('Oven air', f0(c.oven_f) + '°F', c.oven_setpoint_f != null ? 'set ' + f0(c.oven_setpoint_f) + '°F' : 'oven off')}
        ${due ? stat('Pull', due.doubt ? 'Check the probe' : 'Due now', due.since ? 'since ' + ampm(T(due.since)) + ' (estimated)' : '') : stat('Pull', ampm(T(c.pull_time)), '')}
        ${stat(c.phase === 'done' ? (check ? MARKED : 'Served') : 'Roast ready', ampm(T(c.dinner_ready_time)), '')}
      </div>
      <div class="status ${st ? st[1] : ''}">${pastPull(due) || (st ? esc(st[0]) : 'No forecast yet')}</div>
      ${[c.unsafe_note, spotLine(c), ...(c.silent_meat || []).map(silentLine)].filter(Boolean).map(t => `<div class="note">${esc(t)}</div>`).join('')}
      <div class="pl">${probes ? 'Probes: ' + probes : 'No radio probes'}</div>
      ${actions}
      ${phoneFor === c.cook_id && !sure && !isFullscreen() && !narrow() ? `<div class="rc-qr-panel" role="group" aria-label="Open on phone">${phonePanelHtml({ cookId: c.cook_id, cookName: c.name, can, key: KEY, href: cookLink('phone.html', c.cook_id) })}</div>` : ''}
    </article>`;
  }).join(''));
}

function renderResumable(can) {
  const r = ov.resumable || [];
  $('resSec').hidden = !r.length;
  setHtml($('res'), r.map(id => `<li><div><b>${esc(cookLabel(id) || id)}</b><small>${esc(id)}</small></div>${can ? `<button type="button" data-act="resume" data-id="${esc(id)}">Resume</button>` : ''}</li>`).join(''));
}

// One <select> per probe: move it to a cook, share an oven air probe with a cook, or take it from a cook.
function changeOptions(p) {
  const held = p.cook_ids || [], opts = [];
  for (const c of ov.cooks || []) {
    if (held.includes(c.cook_id)) continue;
    opts.push([`move|${c.cook_id}`, `Move to ${c.name || c.cook_id}`]);
    if (p.role === 'ambient' && held.length) opts.push([`share|${c.cook_id}`, `Share with ${c.name || c.cook_id} (same oven)`]);
  }
  for (const id of held) opts.push([`remove|${id}`, `Take it from ${nameOf(id)}`]);
  return opts;
}

function renderProbes(can) {
  const ps = ov.probes || [];
  $('probeSec').hidden = !ps.length;
  const now = T(ov.now);
  // keep what someone is choosing while the list refreshes
  if (document.activeElement?.matches?.('#probes select')) return;
  const chosen = Object.fromEntries([...document.querySelectorAll('#probes select')].map(s => [s.dataset.id, s.value]));
  setHtml($('probes'), ps.map(p => {
    const held = p.cook_ids || [];
    const who = held.length ? held.map(id => `<a href="${esc(cookLink('./', id))}">${esc(nameOf(id))}</a>`).join(' and ') : '<span class="un">Not in any cook</span>';
    const age = p.last_seen ? Math.round((now - T(p.last_seen)) / 1000) : null;
    const seen = p.last_temp_f == null ? 'not heard yet' : `${f1(p.last_temp_f)}°F · ${age < 120 ? age + 's ago' : Math.round(age / 60) + ' min ago'}`;
    const opts = changeOptions(p);
    const ctl = can && opts.length ? `<div class="chg"><label class="vh" for="chg-${esc(p.probe_id)}">Change ${esc(p.label || p.probe_id)}</label><select id="chg-${esc(p.probe_id)}" data-id="${esc(p.probe_id)}"><option value="">Change…</option>${opts.map(([v, t]) => `<option value="${esc(v)}"${chosen[p.probe_id] === v ? ' selected' : ''}>${esc(t)}</option>`).join('')}</select><button type="button" data-act="assign" data-id="${esc(p.probe_id)}">Apply</button></div>` : '';
    return `<div class="probe${held.length ? '' : ' free'}" data-probe="${esc(p.probe_id)}">
      <div class="pn"><b>${esc(p.label || p.probe_id)}</b><small>${esc(p.probe_id)} · ${p.role === 'ambient' ? 'oven air' : 'meat'}</small></div>
      <div class="pt">${seen}</div>
      <div class="pw">${who}</div>
      ${ctl}
    </div>`;
  }).join(''));
}

function tickUpd() {
  if (FIXTURE) { $('upd').textContent = 'fixture data'; return; }
  const age = lastOk ? Math.round((Date.now() - lastOk) / 1000) : null;
  $('upd').textContent = lost ? 'offline' : age == null ? 'connecting…' : 'updated ' + age + 's ago';
}

// The server's messages name cooks by id; show their names instead.
function plain(m) {
  let s = String(m || '').replace(/^probes: /, '');
  for (const c of ov?.cooks || []) s = s.split(c.cook_id).join(`"${c.name || c.cook_id}"`);
  return s ? s[0].toUpperCase() + s.slice(1) : s;
}

document.addEventListener('click', async e => {
  const b = e.target.closest('button[data-act]'); if (!b || busy) return;
  const id = b.dataset.id, act = b.dataset.act;
  if (act === 'phone') { phoneFor = phoneFor === id ? '' : id; render(); document.querySelector(`[data-act="phone"][data-id="${CSS.escape(id)}"]`)?.focus(); return; }
  if (act === 'close') { confirming = id; render(); document.querySelector('[data-act="close-no"]')?.focus(); return; }
  if (act === 'close-no') { confirming = ''; render(); document.querySelector(`[data-act="close"][data-id="${CSS.escape(id)}"]`)?.focus(); return; }
  busy = true; b.disabled = true;
  try {
    let r;
    if (act === 'close-yes') { confirming = ''; r = await closeCook(id); if (r.ok) msg(`Closed ${nameOf(id)}. It is listed under "Can be resumed" while it is from the last 24 hours.`); }
    else if (act === 'resume') { r = await resumeCook(id); if (r.ok) msg(`Resumed ${cookLabel(id) || id}.`); }
    else if (act === 'assign') {
      const v = document.querySelector(`#probes select[data-id="${CSS.escape(id)}"]`)?.value || '';
      if (!v) { msg('Choose what to do with the probe first.', true); return; }
      const [action, cid] = v.split('|');
      r = await assignProbe(id, cid, action);
      if (r.ok) msg(plain(r.message) + '.');
    }
    if (r && !r.ok) msg(plain(r.message) || 'Not changed. Try again.', true);
  } finally {
    busy = false; b.disabled = false;
    await load();
  }
});

onFullscreenChange(render);   // the code is not shown in full screen, the page's or the window's
matchMedia('(max-width: 600px)').addEventListener?.('change', render);
$('newLink').href = withKey('setup.html'); $('emptyLink').href = withKey('setup.html');
if (!KEY && !FIXTURE) msg('View only. Open the control URL (…/?key=…) printed by the server to close, resume or move probes.');
bindRelinkButtons($('relinkQ'));
load();
if (!FIXTURE) setInterval(load, POLL_MS);
setInterval(tickUpd, 1000);
