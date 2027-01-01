// Data layer: WebSocket /ws (or fixtures), reading history, local clock, subscribe API.
//
//   import { store } from './state.js';
//   store.subscribe((view, why) => ...);   // why: 'snapshot'|'state'|'readings'|'notice'|'over'|'silenced'|'conn'
//   store.start();
//
// view = { state, series: {probe_id: [[ms, temp_f], ...]}, notices: [...], conn, mode,
//          canControl, key, now() }
//
// Several cooks (docs/VIEW_STATE.md "Several cooks"): a page opened with ?cook=<id> follows that cook.
// Without it, it follows the only active cook, as before; once two are active the server sends the
// list of cooks and closes the socket, and the page goes to the overview (cooks.html).
import { T, esc, withKey } from './util.js';

const q = new URLSearchParams(location.search);
// The key arrives as ?key=<key> (the control URL the server prints) or as #key=<key> (the link of the "Open on phone" QR on
// Home, docs/SERVER.md). A fragment is never sent to the server, so it stays out of its logs. Either way it is saved for the tab
// and taken out of the address bar (and out of screenshots of the TV).
const frag = new URLSearchParams(location.hash.slice(1));
const arrived = q.get('key') || frag.get('key');
// A control link opened in a tab that is already on this page changes only the fragment, so nothing reloads: save the key,
// take it out of the address bar and reload so the page starts with it.
addEventListener('hashchange', () => {
  const k = new URLSearchParams(location.hash.slice(1)).get('key');
  if (!k) return;
  sessionStorage.setItem('roastKey', k);
  const f = new URLSearchParams(location.hash.slice(1)); f.delete('key');
  history.replaceState(null, '', location.pathname + location.search + (f.toString() ? '#' + f : ''));
  location.reload();
});
if (arrived) {
  sessionStorage.setItem('roastKey', arrived);
  q.delete('key');
  let hash = location.hash;
  if (frag.has('key')) { frag.delete('key'); hash = frag.toString() ? '#' + frag : ''; }   // any other fragment (a page anchor) is left as it was
  history.replaceState(null, '', location.pathname + (q.toString() ? '?' + q : '') + hash);
}
// fetch() throws before sending when a header has a character outside Latin-1 (an emoji, or a curly
// quote from a phone keyboard), and the key travels in the X-Roast-Key header. Such a key cannot
// match anyway, so treat it as no key: the pages load and are view-only, like with any wrong key.
// A space or tab at either end of a copied link is dropped by the browser in a header, but not in the WebSocket's URL, so
// trim it here and every request sends the same key (#309).
const stored = (sessionStorage.getItem('roastKey') || '').replace(/^[ \t]+|[ \t]+$/g, '');
export const KEY = /^[\t\x20-\x7e\x80-\xff]*$/.test(stored) ? stored : '';
export const FIXTURE = q.get('fixture') === '1';
export const PLAY = FIXTURE && q.get('play') === '1';
// the cook this page follows; '' = the only active cook
export const COOK = q.get('cook') || '';
const PLAY_SPEED = Math.max(1, parseFloat(q.get('speed')) || 600);
// The dashboard in a ?play=1 demo is scrubbed, not played (#430): one replay clock, view.player, that the visitor moves.
// Other pages (the phone) keep the timed replay.
export const SCRUB = PLAY && /(^|\/)(index\.html)?$/.test(location.pathname);
const OPEN_MIN = 112;   // the demo opens this many minutes into the cook: low roast under way, the radio-dropout warning up
let muted = false;      // while a seek rebuilds the page, nothing is announced until it is done

const subs = new Set();
const view = {
  state: null, series: {}, roles: {}, notices: [], conn: 'connecting', mode: FIXTURE ? (PLAY ? 'play' : 'fixture') : 'live',
  key: KEY, cookId: COOK, missing: false, overview: null, get canControl() { return !!(this.state && this.state.can_control); },
  player: null,      // SCRUB only: { t0, from, to, pos, seek(ms) }; the replay clock, the same place however it was reached
  over: new Set(),   // alerts that are over, as alertKey(): their notices are gone; alerts.js and banners.js take down the rest
  silenced: null,    // the last `silenced` message: an alarm that a screen with the control key silenced (alerts.js)
  lastMsgAt: 0, lastReadingAt: 0,
  // server clock now, ticking locally at state.speed
  now() {
    if (this.player) return this.player.pos;
    if (!this.state) return Date.now();
    return this._now0 + (performance.now() - this._recv) * (this.state.speed || 1);
  },
  _now0: Date.now(), _recv: performance.now(),
};

function emit(why) { if (muted) return; for (const f of subs) { try { f(view, why); } catch (e) { console.error(e); } } }

function setState(st, withReadings) {
  if (PLAY) st.speed = SCRUB ? 1 : PLAY_SPEED;
  view.state = st;
  view._now0 = T(st.now); view._recv = performance.now();
  if (withReadings) {
    const again = view.lastReadingAt > 0;
    view.series = {}; view.roles = {}; view.lastReadingAt = 0;   // nothing of a reading that was undone stays (#649)
    addReadings(st.readings || []);
    // sent again, not new: it came as long ago as it was taken, so old data is still called stale
    if (again) view.lastReadingRx = view.lastReadingAt && Date.now() - Math.max(0, view._now0 - view.lastReadingAt) / (st.speed || 1);
  }
  delete st.readings;
}

function addReadings(rs) {
  for (const r of rs) {
    const s = view.series[r.probe_id] || (view.series[r.probe_id] = []);
    const t = T(r.t);
    view.roles[r.probe_id] = r.role;
    if (s.length && s[s.length - 1][0] > t) { s.push([t, r.temp_f]); s.sort((a, b) => a[0] - b[0]); }
    else s.push([t, r.temp_f]);
    view.lastReadingAt = Math.max(view.lastReadingAt, t); view.lastReadingRx = Date.now();
  }
}

export const pullAlarmKey = n => (n.cook_id || '') + '|' + n.pull_alarm;
// What the server ends an alert by: a pull alarm's id, or the kind of a step alert ("sear-out"). null: it is never ended.
export const alertKey = n => n.pull_alarm ? pullAlarmKey(n) : n.step_alert ? (n.cook_id || '') + '|step|' + n.step_alert : null;
// Take down the alerts for which done(notice) is true: answered with a reading, the next step marked, or replaced by another.
function endAlerts(done) {
  const gone = view.notices.filter(n => alertKey(n) && done(n));
  if (!gone.length) return;
  gone.forEach(n => view.over.add(alertKey(n)));
  view.notices = view.notices.filter(n => !gone.includes(n));
  emit('over');
}
// This cook's own State says which ones still hold, for a page that missed the message. A State made before the notice cannot.
const holds = (n, st) => n.pull_alarm ? n.pull_alarm === st.pull_alarm : !st.step_alerts || st.step_alerts.includes(n.step_alert);
// The cook's list of active alerts (#561), from its State or an `alerts` message. An alert on this page that is not on a list
// at least as new as itself is over. One on the list that this page does not have was raised while it was away: it comes as a
// notice with its age, so without sound, for this page's own cook only. Not a `pending` one: its own notice, with the sound, is next.
const listed = new Map();   // cook id -> the number of its newest list; an older list that comes late is ignored
const nid = n => n.id + '|' + n.t;
function setAlerts(cook, rev, list) {
  if (!cook || !list || rev < (listed.get(cook) ?? 0)) return;
  listed.set(cook, rev);
  const up = new Set(list.map(nid)), keys = new Set(list.map(alertKey));
  const gone = view.notices.filter(n => n.cook_id === cook && n.alerts_rev <= rev && !up.has(nid(n)));
  if (gone.length) {
    for (const n of gone) { view.over.add('notice|' + nid(n)); if (alertKey(n) && !keys.has(alertKey(n))) view.over.add(alertKey(n)); }
    view.notices = view.notices.filter(n => !gone.includes(n));
    emit('over');
  }
  for (const a of list) if (a.silenced) for (const n of view.notices) if (nid(n) === nid(a)) n.silenced = true;
  if (view.state?.cook_id === cook) for (const a of list) if (!a.pending && !view.notices.some(n => nid(n) === nid(a))) handle({ type: 'notice', ...a });
}
const overByState = st => endAlerts(n => n.cook_id === st.cook_id && !holds(n, st) && T(st.now) >= T(n.t));

function handle(msg) {
  view.lastMsgAt = Date.now();
  switch (msg.type) {
    case 'snapshot': setState(msg.state, true); overByState(msg.state); emit('snapshot'); setAlerts(msg.state.cook_id, msg.state.alerts_rev, msg.state.alerts); break;
    case 'state': setState(msg.state, false); overByState(msg.state); emit('state'); setAlerts(msg.state.cook_id, msg.state.alerts_rev, msg.state.alerts); break;
    case 'readings': addReadings(msg.readings || []); emit('readings'); break;
    case 'cooks': sentAway = true; break;   // the socket closes next; see ws.onclose
    case 'alerts': setAlerts(msg.cook_id, msg.alerts_rev, msg.alerts); break;
    case 'alarm_over': endAlerts(n => alertKey(n) === alertKey(msg)); break;
    case 'notice_over':   // a warning that no longer holds, for example a probe that is back
      // by id and t: ids start again after a server restart, so an older warning may have the same id
      view.notices = view.notices.filter(n => !(n.id === msg.id && n.t === msg.t));
      view.over.add('notice|' + msg.id + '|' + msg.t); emit('over'); break;
    case 'silenced': view.silenced = msg; emit('silenced'); break;   // the notice stays: the alarm was heard, not answered
    case 'notice':
      // age_s: a warning from before this page connected (#470). After a reconnect the page may have it already
      if (msg.age_s != null && view.notices.some(n => n.id === msg.id && n.t === msg.t)) break;
      view.over.delete(alertKey(msg));   // the same alert again
      view.over.delete('notice|' + msg.id + '|' + msg.t);
      // a pull alarm that repeats replaces the one before it: its reading is out of date
      view.notices = view.notices.filter(n => nid(n) !== nid(msg) && !(msg.pull_alarm && n.pull_alarm && n.cook_id === msg.cook_id));
      view.notices.push({ ...msg, rx: Date.now() - (msg.age_s || 0) * 1000, other: isOther(msg) });
      if (view.notices.length > 40) view.notices.shift();
      emit('notice'); break;
    default: break;
  }
}

// A notice about another cook than the one on this page (notices from every cook reach every page).
function isOther(n) {
  const mine = view.state ? view.state.cook_id : COOK;
  return !!n.cook_id && !!mine && n.cook_id !== mine;
}
// Link to a cook's page of the same kind as this one (dashboard or phone).
export function cookHref(cookId) {
  const page = /phone\.html$/.test(location.pathname) ? 'phone.html' : './';
  return withKey(page + '?cook=' + encodeURIComponent(cookId));
}
// Which cook a notice starts with: another cook's name, or this page's own cook's tag while another cook has the same
// name ("Rib 1"). '' when the page already says it. The server makes names and tags (Hub.tag_of). A cook with the same name
// may have started after the notice came, so a tag in a newer overview wins over what the notice says.
function noticeWho(n) {
  const c = n.cook_id && (view.overview?.cooks || []).find(x => x.cook_id === n.cook_id);
  const now = c && c.tag && (!n.cook_tag || view.overviewAsked >= n.rx);
  if (n.other) return (now ? c.name : n.cook_name) || n.cook_id;
  return (now ? c.tag : n.cook_tag) || '';
}
// Notice text as HTML; a notice about another cook starts with that cook's name, linked to its page.
export function noticeHtml(n) {
  const who = noticeWho(n);
  if (!who) return esc(n.text);
  return `${n.other ? `<a class="othercook" href="${esc(cookHref(n.cook_id))}">${esc(who)}</a>` : esc(who)}: ${esc(n.text)}`;
}
// The same as plain text, for places that cannot hold a link.
export const noticeText = n => { const who = noticeWho(n); return (who ? who + ': ' : '') + n.text; };

// The overview page lists every cook. Pages go there when the server says they must pick one.
export function toOverview() { location.href = withKey('cooks.html'); }

// Local notices (command results, connection) share the notices list.
export function localNotice(level, text) {
  handle({ type: 'notice', id: 'local-' + Math.random().toString(36).slice(2), level, text, t: new Date(view.now()).toISOString() });
}

function setConn(c) { if (view.conn !== c) { view.conn = c; emit('conn'); } }

// ---------------------------------------------------------------- live
// A page that names a cook, and the server says that cook is not active (4404): say so on the page and stop, instead of sending
// the person away without a word. With no cook named, or with several active (4409), the overview is where to pick one.
// Whatever the page still held of the cook goes, so nothing on it looks live (alerts.js, banners.js and wake.js end their parts).
const cookMissing = code => { if (code === 4404 && COOK) { view.missing = true; view.state = null; view.notices = []; emit('missing'); } else toOverview(); };
let ws = null, backoff = 1000, sentAway = false, onCooks = cookMissing;
function connect() {
  const p = new URLSearchParams();
  if (KEY) p.set('key', KEY);
  if (COOK) p.set('cook', COOK);
  const url = (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws' + (p.toString() ? '?' + p : '');
  try { ws = new WebSocket(url); } catch (e) { retry(); return; }
  ws.onopen = () => { listed.clear(); backoff = 1000; setConn('live'); };
  ws.onmessage = ev => { try { handle(JSON.parse(ev.data)); } catch (e) { console.error('bad message', e); } };
  ws.onclose = ev => {
    ws = null;
    // 4409: several cooks and this page named none; 4404: this cook is not active (closed, or a wrong id)
    if (sentAway || ev.code === 4409 || ev.code === 4404) { sentAway = false; onCooks(ev.code); return; }
    retry();
  };
  ws.onerror = () => { try { ws && ws.close(); } catch (e) { /* ignore */ } };
}
function retry() {
  setConn('lost');
  setTimeout(connect, backoff);
  backoff = Math.min(15000, backoff * 2);
}

// ---------------------------------------------------------------- overview
// GET /api/overview (fixture: fixtures/overview.json): every active cook, resumable cooks and probes.
export async function getOverview() {
  const r = await fetch(FIXTURE ? 'fixtures/overview.json' : '/api/overview', { headers: KEY ? { 'X-Roast-Key': KEY } : {} });
  if (!r.ok) throw new Error('HTTP ' + r.status);
  return r.json();
}
// GET /api/radio/heard (fixture: fixtures/heard.json): every device the radio hears, ours first (#114), and
// GET /api/radio/models (fixture: fixtures/models.json): the probe models the app supports.
const getJson = async (live, fixture) => {
  const r = await fetch(FIXTURE ? fixture : live, { headers: KEY ? { 'X-Roast-Key': KEY } : {} });
  if (!r.ok) throw new Error('HTTP ' + r.status);
  return r.json();
};
export const getHeard = () => getJson('/api/radio/heard', 'fixtures/heard.json');
export const getModels = () => getJson('/api/radio/models', 'fixtures/models.json');
export const getAbout = () => getJson('/api/about', 'fixtures/about.json');
// GET /api/cookers/profiles (fixture: fixtures/cookers.json): every saved cooker with its measured runs (#135)
export const getCookerProfiles = () => getJson('/api/cookers/profiles', 'fixtures/cookers.json');
// Keep view.overview fresh (for the "all cooks" link and cook names); emits 'cooks'.
let watching = false;
export function watchCooks(everyMs = 30000) {
  if (watching) return; watching = true;
  const once = async () => {
    const asked = Date.now();
    try { view.overview = await getOverview(); view.overviewAsked = asked; emit('cooks'); } catch (e) { /* server busy or gone: try later */ }
  };
  once();
  if (!FIXTURE) setInterval(once, everyMs);
}

// ---------------------------------------------------------------- fixtures
async function fixture() {
  const st = await (await fetch('fixtures/state.json')).json();
  if (COOK && st.cook_id && COOK !== st.cook_id) {
    // The fixtures hold one cook's timeline. Another cook (the overview's second one) gets its page with no cook
    // running, not the first cook's replay under its name (#385).
    const first = ((await (await fetch('fixtures/cook_timeline.json')).json()).messages || [])[0];
    setConn('fixture');
    if (first) handle(JSON.parse(JSON.stringify(first.msg)));
    return;
  }
  if (!PLAY) {
    setConn('fixture');
    handle({ type: 'snapshot', state: st });
    return;
  }
  const tl = await (await fetch('fixtures/cook_timeline.json')).json();
  const msgs = tl.messages || [];
  if (SCRUB) { scrubber(msgs); setConn('fixture'); view.player.seek(view.player.t0 + OPEN_MIN * 60000); return; }
  setConn('fixture');
  const loop = async () => {
    for (let i = 0; i < msgs.length; i++) {
      handle(JSON.parse(JSON.stringify(msgs[i].msg)));
      const next = msgs[i + 1];
      const dt = next ? (T(next.at) - T(msgs[i].at)) / PLAY_SPEED : 8000;
      await new Promise(r => setTimeout(r, Math.min(Math.max(dt, 50), 8000)));
    }
    view.notices = [];
    loop();
  };
  loop();
}

// A seek starts from the first message and replays up to the position, so a place looks the same reached forward
// or backward. Subscribers hear 'seek' (banners and alarms follow the position), then 'snapshot' (the page redraws).
function scrubber(msgs) {
  const at = msgs.map(m => T(m.at));
  const first = msgs.findIndex(m => m.msg.state && m.msg.state.cook_id);   // before it there is no cook to show
  const t0 = at[0];
  const p = view.player = {
    t0, from: at[Math.max(first, 0)], to: at[at.length - 1], pos: t0,
    seek(ms) {
      p.pos = Math.min(p.to, Math.max(p.from, ms));
      muted = true;
      try {
        view.state = null; view.series = {}; view.roles = {}; view.notices = []; view.over = new Set(); listed.clear(); view.lastReadingAt = 0;
        for (let i = 0; i < msgs.length && at[i] <= p.pos; i++) handle(JSON.parse(JSON.stringify(msgs[i].msg)));
      } finally { muted = false; }
      // the recording has a reading only every few minutes: a probe the server did not call lost was heard as of now (#449)
      const heard = new Date(p.pos).toISOString();
      for (const q of (view.state && view.state.probes) || []) if (q.last_seen && !q.stale && q.source !== 'manual') q.last_seen = heard;
      // a notice is as old as the replay clock says, not as the page's own
      for (const n of view.notices) n.rx = Date.now() - Math.max(0, p.pos - T(n.t));
      view.lastReadingRx = Infinity;   // the replay is not waiting for a reading
      emit('seek'); emit('snapshot');
    },
  };
}

let started = false;
export const store = {
  view,
  subscribe(fn) { subs.add(fn); if (view.state) fn(view, 'snapshot'); return () => subs.delete(fn); },
  // opts.onCooks(code): what to do when the server says to pick a cook (default: go to the overview)
  start(opts = {}) {
    if (started) return; started = true;
    if (opts.onCooks) onCooks = opts.onCooks;
    if (FIXTURE) fixture().catch(e => { console.error(e); setConn('lost'); });
    else connect();
  },
};
