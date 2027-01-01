// Commands: POST /api/command etc. with X-Roast-Key (docs/VIEW_STATE.md "Commands").
// A page opened with ?cook=<id> sends its commands to that cook (/api/cooks/<id>/command).
import { KEY, FIXTURE, COOK, store, localNotice, toOverview } from './state.js';
import { esc } from './util.js';

async function post(path, body) {
  if (FIXTURE) {
    localNotice('info', `Fixture mode: ${path} ${body && body.cmd ? body.cmd : ''} not sent`);
    return { ok: true, message: 'fixture mode: not sent' };
  }
  try {
    const r = await fetch(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Roast-Key': KEY },
      body: JSON.stringify(body ?? {}),
    });
    let j = null;
    try { j = await r.json(); } catch (e) { /* non-JSON */ }
    if (!j) j = { ok: r.ok, message: r.ok ? 'ok' : `HTTP ${r.status}` };
    if (!r.ok && j.ok == null) j.ok = false;
    j.status = r.status;
    // the server pushes its own warn notice for failed commands; only report transport errors here
    return j;
  } catch (e) {
    localNotice('alarm', 'Command not sent: server unreachable');
    return { ok: false, message: String(e) };
  }
}

// t: optional Date/ms/iso to backdate the command
export function command(cmd, args = {}, t = null, cookId = COOK) {   // cookId: another cook's (an alarm raised for it)
  let iso = null;
  if (t != null) {  // local time with offset, matching the server's aware datetimes
    const d = new Date(t), o = -d.getTimezoneOffset(), p = n => String(Math.floor(Math.abs(n))).padStart(2, '0');
    iso = `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}${o >= 0 ? '+' : '-'}${p(o / 60)}:${p(o % 60)}`;
  }
  const path = cookId ? `/api/cooks/${encodeURIComponent(cookId)}/command` : '/api/command';
  return post(path, { cmd, args, t: iso }).then(r => {
    // 409: several cooks are active and this page named none; 404: this cook is no longer active
    if (r.status === 409 || (COOK && r.status === 404)) toOverview();
    return r;
  });
}
// The saved cookers and the last one used (docs/VIEW_STATE.md "Cookers"): {cookers: [{id, name, kind, ...}], last_used: id or null}.
export async function getCookers() {
  if (FIXTURE) return { cookers: [], last_used: null };
  const r = await fetch('/api/cookers');
  if (!r.ok) throw new Error('HTTP ' + r.status);
  return r.json();
}
export const addCooker = (name, kind) => post('/api/cookers', { name, kind });
export const editCooker = (id, name, kind) => post(`/api/cookers/${encodeURIComponent(id)}`, { name, kind });
// Its cooks and runs are kept: moved to the cooker `to`, or with null left for later
export const deleteCooker = (id, to) => post(`/api/cookers/${encodeURIComponent(id)}/delete`, { move_to: to });
export const moveCooker = (id, to) => post(`/api/cookers/${encodeURIComponent(id)}/move`, { to });
// The finished cooks a cooker can be recorded on (docs/SERVER.md "Cooker profiles"), and recording it: {cook id: {low_roast, sear}}
export async function getCookerCooks() {
  if (FIXTURE) return { cooks: [] };
  const r = await fetch('/api/cookers/cooks');
  if (!r.ok) throw new Error('HTTP ' + r.status);
  return r.json();
}
export const setCookerCooks = (id, cooks) => post(`/api/cookers/${encodeURIComponent(id)}/cooks`, { cooks });
// Why a cooker was not saved or deleted, for the line under its form
export const cookerError = r => (r.status === 403 ? 'this page has no control key.' : r.status ? `${r.message}.` : r.ok ? 'this is a sample page.' : 'the server cannot be reached. Try again when it is running.');
export const startCook = body => post('/api/cook', body);

// After a battery change the radio asks before following a new transmitter id: an alarm notice
// with `relink` {model, old_id, new_id}, and the open question in State `radio.relink`
// (docs/VIEW_STATE.md). Pages show the questions from State, so a reloaded page still has them
// and two cooks' pages show one question once; these add its two answer buttons.
export function relinkQuestions(st) { return (st && st.radio && st.radio.relink) || []; }
export function relinkButtons(q, canControl) {
  if (!canControl) return '';
  const b = (ok, label) => `<button type="button" class="relink-btn" data-model="${esc(q.model)}" data-old="${esc(q.old_id)}" data-new="${esc(q.new_id)}" data-ok="${ok}">${label}</button>`;
  return `<span class="relink">${b(1, 'Accept')}${b(0, 'Not mine')}</span>`;
}
// The server stops the question's own alarms on every screen (the `silenced` message, alerts.js); all others go on (#507).
export function bindRelinkButtons(el) {
  el.addEventListener('click', async e => {
    const btn = e.target.closest('.relink-btn');
    if (!btn) return;
    const { model, old: old_id, new: new_id } = btn.dataset;
    el.querySelectorAll('.relink-btn').forEach(x => { if (x.dataset.new === new_id && x.dataset.model === model) x.disabled = true; });
    const j = await post('/api/radio/relink', { model, old_id, new_id, accept: btn.dataset.ok === '1' });
    localNotice(j.ok ? 'info' : 'warn', j.message || (j.ok ? 'answered' : 'not answered'));
  });
}
// SILENCE on an alarm: the server stops it on every screen, and stops repeating a pull alarm. It may be another cook's
// than this page's, or about no cook (the radio).
export const silenceAlarm = n =>
  post(n.cook_id ? `/api/cooks/${encodeURIComponent(n.cook_id)}/command` : '/api/command',
    { cmd: 'silence', args: { id: n.id, t: n.t, ...(n.pull_alarm ? { pull_alarm: n.pull_alarm } : {}) }, t: null });
// Not yet at the question at the pull temp: the alarm is quiet on every screen for `min` minutes, then asks again (#586).
export const snoozeAlarm = (n, min) =>
  post(n.cook_id ? `/api/cooks/${encodeURIComponent(n.cook_id)}/command` : '/api/command',
    { cmd: 'silence', args: { id: n.id, t: n.t, pull_alarm: n.pull_alarm, snooze_min: min }, t: null });
// The cook checked a probe that may have moved: its position is right. It may be another cook's than this page's.
export const confirmProbe = (cookId, probeId) =>
  post(`/api/cooks/${encodeURIComponent(cookId)}/command`, { cmd: 'confirm_probe', args: { probe_id: probeId }, t: null });
// The oven air dipped and the cook says the door was opened: logged at the start of the dip, not now (#590).
export const logDoorAt = (cookId, at) =>
  post(`/api/cooks/${encodeURIComponent(cookId)}/command`, { cmd: 'door', args: {}, t: at });
// The probes in doubt, from State (`moved_probes`), each with its button: they stay after the warning's banner is gone.
// Drawn again only when they change, so the button keeps its focus and a press is not lost.
const WARN_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10" fill="none" stroke="var(--rc-status-warn)" stroke-width="2"/><path d="M12 7v6M12 16v.5" stroke="var(--rc-status-warn)" stroke-width="2.4" stroke-linecap="round"/></svg>';
export function drawMoved(el, st) {
  const html = (st.moved_probes || []).map(m => {
    const name = esc((st.probes || []).find(p => p.probe_id === m.probe_id)?.label || m.probe_id);   // as the warning names it
    return `<div class="note warn moved">${WARN_ICON}<span>Check that the tip of ${name} is in the center. Probe move suspected.</span>`
      + (st.can_control ? `<button type="button" data-probe="${esc(m.probe_id)}" aria-label="Confirm probe position: ${name}">Confirm probe position</button>` : '') + '</div>';
  }).join('');
  if (el.__html === html) return;
  el.__html = html; el.innerHTML = html;
}
export function bindMoved(el) {
  el.addEventListener('click', async e => {
    const btn = e.target.closest('button[data-probe]');
    if (!btn) return;
    btn.disabled = true;
    await confirmProbe(store.view.state.cook_id, btn.dataset.probe);   // refused or not sent: the notice says why
    btn.disabled = false;
  });
}
export const resumeCook = cookId => post('/api/cook/resume', cookId ? { cook_id: cookId } : {});
export const closeCook = cookId => post(`/api/cooks/${encodeURIComponent(cookId)}/close`, {});
// Name a probe of a heard transmitter: { model, device_id, probe, confirm, and name + role, or probe_id }
export const nameProbe = body => post('/api/radio/name', body);
// action: 'move' | 'share' | 'remove' (cook_id null with remove: from every cook)
export const assignProbe = (probeId, cookId, action) => post('/api/probes/assign', { probe_id: probeId, cook_id: cookId, action });

// Cook profiles and their defaults: {default, profiles: [...]} (roastcmd/profiles.py catalog()).
export async function getProfiles() {
  const r = await fetch(FIXTURE ? 'fixtures/profiles.json' : '/api/profiles');
  if (!r.ok) throw new Error('HTTP ' + r.status);
  return r.json();
}

// Past cooks, newest first (docs/VIEW_STATE.md "Past cooks"). waitMs: give up after this long (0: never).
// The data folder in use (`data_folder` in the same reply): {path, cooks, cookers, container, new}, or null (a fixture from before #591).
export let dataFolder = null;
export async function getPastCooks(waitMs = 0) {
  const r = await fetch(FIXTURE ? 'fixtures/debrief.json' : '/api/cooks', { headers: KEY ? { 'X-Roast-Key': KEY } : {}, ...(waitMs ? { signal: AbortSignal.timeout(waitMs) } : {}) });
  if (!r.ok) throw new Error('HTTP ' + r.status);
  const body = await r.json();
  dataFolder = body.data_folder || null;
  return body.cooks;
}

export async function planPreview(params) {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v != null && v !== '') u.set(k, v);
  const r = await fetch('/api/plan_preview?' + u, { headers: KEY ? { 'X-Roast-Key': KEY } : {} });
  if (!r.ok) throw new Error('HTTP ' + r.status);
  return r.json();
}

// The cooking stories the simulations can borrow from (roastcmd/presim_stories.py).
export async function getStories() {
  const r = await fetch('/api/stories');
  if (!r.ok) throw new Error('HTTP ' + r.status);
  return r.json();
}

// Simulations (POST /api/simulations): calls onLine for the plan they share, then for each cook as it finishes.
export async function runSimulations(body, onLine, signal) {
  const r = await fetch('/api/simulations', { method: 'POST', signal, headers: { 'Content-Type': 'application/json', 'X-Roast-Key': KEY }, body: JSON.stringify(body) });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).message || 'HTTP ' + r.status);
  const rd = r.body.pipeThrough(new TextDecoderStream()).getReader();
  for (let buf = ''; ;) {
    const { done, value } = await rd.read();
    if (done) return;
    const parts = (buf + value).split('\n');
    buf = parts.pop();
    for (const p of parts) {
      const x = JSON.parse(p);
      if (x.error) throw new Error(x.error);
      onLine(x);
    }
  }
}

// Show/enable elements marked [data-control] only when the server grants control.
export function bindControlVisibility(root = document) {
  const apply = v => {
    const on = v.canControl && v.conn !== 'lost';
    root.querySelectorAll('[data-control]').forEach(el => {
      el.hidden = !v.canControl;
      el.querySelectorAll('button,input,select').forEach(b => { b.disabled = !on; });
      if (el.matches('button,input,select')) el.disabled = !on;
    });
  };
  store.subscribe(apply);
}
