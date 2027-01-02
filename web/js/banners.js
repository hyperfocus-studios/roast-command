// One banner system for everything the app tells the cook (#70).
//   info      fades after about 15 seconds
//   warn      stays until dismissed (or 15 minutes, as long as a server warning stayed in the notes before banners),
//             or until the server says it is over
//   alarm     stays until silenced, here or on a screen with the control key (alerts.js raises it, with its sound)
//   complete  the cook is finished; stays until dismissed
// Color is never the only signal: each level has an icon and a word. At most two show at once, alarms
// first and then the newest; the rest are counted on a "+N more" button that opens the full list. Dismissing only affects this screen.
//
//   import { initBanners, showBanner, removeBanner } from './banners.js';
//   initBanners(store, { mount: element });   // the banners go at the top of `mount` (or `after: element`)
//   initBanners(store, { overlay: true });    // or float over the top of the page, so they never move the page's content
import { esc, hm, ampm, T, isMarker, noteList, notYetSafe } from './util.js';
import { noticeHtml, noticeText, alertKey } from './state.js';
import { confirmProbe, logDoorAt } from './commands.js';

const MAX_SHOWN = 2;
const EXPIRE_MS = { info: 15000, warn: 15 * 60000 };
const LEVEL = {
  info: { word: 'INFO', icon: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 7.5v.5"/>' },
  warn: { word: 'WARNING', icon: '<path d="M12 3l10 18H2L12 3z"/><path d="M12 10v5M12 18v.5"/>' },
  alarm: { word: 'ALARM', icon: '<circle cx="12" cy="12" r="9"/><path d="M12 7v6M12 16.5v.5"/>' },
  complete: { word: 'COMPLETE', icon: '<circle cx="12" cy="12" r="9"/><path d="M8 12.5l3 3 5-6"/>' },
};
const ORDER = { alarm: 0, warn: 1, complete: 2, info: 3 };   // a new warning must not go behind a finished-cook banner

const items = new Map();   // id -> { id, level, title, text, facts, actions, born }
const nodes = new Map();   // id -> its element, kept while the banner stays so a role=alert node is not replaced
let host = null, more = null, expanded = false, seq = 0;

function ensureHost() {
  if (!host) {
    host = document.createElement('div');
    host.className = 'banners';
    // Escape closes the open list from anywhere inside it, and focus goes back to the "+N more" button
    host.addEventListener('keydown', e => { if (e.key === 'Escape' && expanded) { expanded = false; render(); if (more) more.focus(); } });
    document.body.prepend(host);
  }
  return host;
}

// { id, level, text, title?, facts?: [string], actions?: [{ label, run }], sticky? (never expires), age? (ms it is old already) }. Showing an id again replaces it.
export function showBanner(b) {
  const id = b.id ?? 'b' + ++seq;
  const ttl = b.sticky || !EXPIRE_MS[b.level] ? 0 : EXPIRE_MS[b.level] - (b.age || 0);
  if (b.age && EXPIRE_MS[b.level] && ttl <= 0) return id;   // its time is over
  items.set(id, { ...b, id, born: Date.now(), n: seq++ });
  if (ttl) setTimeout(() => { const x = items.get(id); if (x && x.born && Date.now() - x.born >= ttl - 50) removeBanner(id); }, ttl);
  render();
  return id;
}
// Change the text of a banner that is up without rebuilding it, so a screen reader is not told again.
export function updateBanner(id, patch) {
  const it = items.get(id);
  if (!it) return;
  Object.assign(it, patch);
  const el = nodes.get(id);
  const t = el && el.querySelector('.banner-text');
  if (t && 'text' in patch) t.textContent = it.text || '';
}
export function removeBanner(id) { if (items.delete(id)) { nodes.delete(id); render(); } }

function moreButton() {
  if (more) return more;
  more = document.createElement('button');
  more.type = 'button';
  more.className = 'banner-more';
  more.onclick = () => { expanded = !expanded; render(); };
  return more;
}

function render() {
  const h = ensureHost();
  const all = [...items.values()].sort((a, b) => ORDER[a.level] - ORDER[b.level] || b.n - a.n);
  const hidden = all.length - MAX_SHOWN;
  if (hidden <= 0) expanded = false;
  const shown = expanded ? all : all.slice(0, MAX_SHOWN);
  for (const b of shown) if (!nodes.has(b.id) || nodes.get(b.id).__n !== b.n) nodes.set(b.id, Object.assign(node(b), { __n: b.n }));
  for (const id of [...nodes.keys()]) if (!shown.find(b => b.id === id)) nodes.delete(id);
  const want = shown.map(b => nodes.get(b.id));
  const hadFocus = more && document.activeElement === more;
  if (hidden > 0) {
    const m = moreButton();
    m.textContent = expanded ? 'Show fewer' : `+${hidden} more`;
    m.setAttribute('aria-expanded', String(expanded));
    m.setAttribute('aria-label', expanded ? 'Show fewer banners' : `Show ${hidden} more banner${hidden === 1 ? '' : 's'}`);
    want.push(m);
  }
  // only touch what changed: untouched nodes stay in place, so screen readers do not read them again
  for (const c of [...h.children]) if (!want.includes(c)) c.remove();
  want.forEach((n, i) => { if (h.children[i] !== n) h.insertBefore(n, h.children[i] || null); });
  // the button went away while it had focus (the last extra banner left): keep focus on the banners, not the page top
  if (hadFocus && hidden <= 0) { const b = h.querySelector('.banner button'); if (b) b.focus(); }
}

function node(b) {
  const L = LEVEL[b.level] || LEVEL.info;
  const e = document.createElement('div');
  e.className = 'banner banner-' + b.level;
  e.setAttribute('role', b.level === 'alarm' ? 'alert' : 'status');
  const tag = document.createElement('div');
  tag.className = 'banner-tag';
  tag.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${L.icon}</svg><b>${L.word}</b>`;
  const body = document.createElement('div');
  body.className = 'banner-body';
  if (b.title) { const t = document.createElement('div'); t.className = 'banner-title'; t.textContent = b.title; body.append(t); }
  const p = document.createElement('div');
  p.className = 'banner-text';
  if (b.quiet) p.setAttribute('aria-live', 'off');   // its text changes in place (updateBanner); do not read every change
  // b.html is for markup already escaped by its caller (noticeHtml); text is always set as text
  if (b.html) p.innerHTML = b.html; else p.textContent = b.text || '';
  body.append(p);
  if (b.facts && b.facts.length) {
    const ul = document.createElement('ul');
    for (const f of b.facts) { const li = document.createElement('li'); li.textContent = f; ul.append(li); }
    body.append(ul);
  }
  e.append(tag, body);
  const acts = b.actions || [{ label: 'Dismiss', run: () => {} }];
  for (const a of acts) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.textContent = a.label;
    btn.onclick = () => { removeBanner(b.id); a.run && a.run(); };
    e.append(btn);
  }
  return e;
}

// The facts of a finished cook, from its own events only. Nothing is guessed: a line is left out when its
// event is missing.
export function completeFacts(st) {
  const ev = st.events || [];
  const first = f => ev.find(e => f(e) && !isMarker(e));
  const inE = first(e => e.phase === 'low_roast'), pull = first(e => e.phase === 'rest' || e.phase === 'sear_preheat'), done = first(e => e.phase === 'done');
  const out = [];
  if (inE) out.push('In the oven at ' + ampm(T(inE.t)));
  if (pull) out.push('Pulled at ' + ampm(T(pull.t)) + (st.plan && st.plan.pull_temp_f ? ` (target ${Math.round(st.plan.pull_temp_f)}°F)` : ''));
  if (done) {
    const dinner = T(st.plan && st.plan.dinner_time), at = T(done.t);
    let s = 'Served at ' + ampm(at);
    if (dinner != null && at != null) {
      const m = Math.round((at - dinner) / 60000);
      s += m === 0 ? ', on the dinner target' : m < 0 ? `, ${-m} min before the ${ampm(dinner)} dinner target` : `, ${m} min after the ${ampm(dinner)} dinner target`;
    }
    out.push(s);
  }
  return out;
}

// Notice banners dismissed in this browser: the server sends recent warnings again to a page that connects (#470).
const DISMISSED = 'rc-dismissed';
const dismissed = () => { try { const v = JSON.parse(localStorage.getItem(DISMISSED)); return Array.isArray(v) ? v : []; } catch (e) { return []; } };
function markDismissed(id) {
  try { localStorage.setItem(DISMISSED, JSON.stringify([...dismissed().filter(x => x !== id), id].slice(-50))); } catch (e) { /* storage blocked */ }
}

// A server notice as a banner. The warning that a probe may have moved also has the button that confirms its position (#455).
function noticeBanner(n, canControl) {
  const id = 'notice-' + n.id + '|' + n.t;
  if (n.age_s != null && dismissed().includes(id)) return;
  const dismiss = { label: 'Dismiss', run: () => { if (n.level === 'warn') markDismissed(id); } };
  const b = { id, level: n.level, text: noticeText(n), html: noticeHtml(n), ends: alertKey(n) || 'notice|' + n.id + '|' + n.t, age: n.age_s != null ? Date.now() - n.rx : 0, actions: [dismiss] };
  if (n.moved_probe) {
    b.moved = { cook: n.cook_id, probe: n.moved_probe, at: T(n.moved_at) };
    if (canControl) b.actions = [{ label: 'Confirm probe position', run: () => confirmProbe(n.cook_id, n.moved_probe) }, dismiss];
  }
  if (n.door_dip && canControl) b.actions = [{ label: 'Yes, door opened', run: () => logDoorAt(n.cook_id, n.door_dip.at) }, { label: 'No', run: () => markDismissed(id) }];
  showBanner(b);
}
// Take down the warnings about moved probes for which settled(moved) is true.
function endMoved(settled) { for (const b of [...items.values()]) if (b.moved && settled(b.moved)) removeBanner(b.id); }

function showComplete(st) {
  showBanner({ id: 'complete', cook: st.cook_id, key: '', level: 'complete', title: 'Cook complete', text: 'The cook is marked done.', facts: completeFacts(st) });
}

const SEEN = 'rc-complete-seen';       // which banner was dismissed: the cook's id for "Cook complete", unsafeMark(id) for the warning
const OPENED = 'rc-complete-opened';   // the results were shown for this cook since it was last not safe
const unsafeMark = id => id + '|unsafe';
const RECENT_MS = 6 * 3600000;   // an old finished cook opened later is not news

const get = k => { try { return sessionStorage.getItem(k) || ''; } catch (e) { return ''; } };
const put = (k, id) => { try { sessionStorage.setItem(k, id); } catch (e) { /* storage blocked */ } };
const markOpened = id => put(OPENED, id);
const drop = (k, v) => { if (get(k) === v) { try { sessionStorage.removeItem(k); } catch (e) { /* storage blocked */ } } };
let results = null;   // done.js, once it has been loaded here
let opening = null;   // { id }: the cook whose results were asked for and are not drawn yet (done.js or the debrief is still loading)
export const openResults = (st, opts) => {
  const mine = opening = { id: st.cook_id };
  markOpened(st.cook_id);
  import('./done.js').then(m => { results = m; if (opening === mine) return m.openDone(st.cook_id, opts); })
    .catch(() => { if (opening === mine) showComplete(st); })
    .finally(() => { if (opening === mine) opening = null; });
};
const closeResults = id => { if (results && results.isOpen() && results.openCook() === id) results.closeDone(); };
// Give up on results that are still loading. They were never seen, so the cook gets its banner, and the way to them, once it is safe.
const cancelOpening = () => {
  const { id } = opening;
  opening = null;
  drop(OPENED, id);
  closeResults(id);
};

// The Results button (#559): shown while the cook on this page is done and safe, so the way back to the results stays
// after they are closed. A cook that is not safe yet keeps the warning as its message and has no button, and so does a
// cook with no forecast yet (after a restart), unless it has no safe temperature to wait for.
export function initResultsButton(store, btn) {
  let now = null;
  store.subscribe(view => {
    const st = view.state;
    const said = st && (st.prediction || !st.profile?.safe_temp_f);   // no forecast yet says nothing about the food
    now = st;
    btn.hidden = !(st && st.cook_id && st.phase === 'done' && said && !notYetSafe(st));
  });
  btn.addEventListener('click', () => {
    if (btn.hidden || !now) return;
    removeBanner('complete');
    openResults(now);
  });
}

export function initBanners(store, { mount, after, overlay } = {}) {
  const h = ensureHost();
  if (overlay) {
    h.classList.add('over');
    // the overlay starts under the page header, so it never covers the header's keys (COOKS, FULL, CONTROL...) however many rows the header has
    const top = document.querySelector('header.top');
    if (top) {
      // the header's own offset and height, not its place on the screen: that is negative once the page is scrolled (#727)
      const place = () => h.style.setProperty('--over-top', Math.round(top.offsetTop + top.offsetHeight + 6) + 'px');
      place();
      if (window.ResizeObserver) new ResizeObserver(place).observe(top);
      window.addEventListener('resize', place);
    }
  }
  else if (after) after.after(h); else if (mount) mount.prepend(h);
  const seen = () => get(SEEN), markSeen = id => put(SEEN, id);
  const opened = () => get(OPENED);
  let prev = null;   // the cook and phase last drawn, to tell a cook marked done from one that was already done when the page opened
  store.subscribe((view, why) => {
    if (why === 'seek') {
      prev = null;
      // a seek (the demo's scrub bar) rebuilds the banners from the notices up to the new position: they come at
      // their time, a warning goes after its 15 minutes, and a dismissed one is back. Alarms are alerts.js's.
      for (const id of [...items.keys()]) if (id === 'complete' || id.startsWith('notice-')) { items.delete(id); nodes.delete(id); }
      try { sessionStorage.removeItem(SEEN); } catch (e) { /* storage blocked */ }
      const at = view.now();
      for (const n of view.notices) {
        if (n.level === 'warn' && !n.relink && at - T(n.t) < EXPIRE_MS.warn) noticeBanner(n, view.canControl);
      }
      render();
      return;
    }
    if (why === 'missing') {   // the cook is gone: nothing of it stays up, but another cook's alarm does
      if (opening) cancelOpening();
      for (const id of [...items.keys()]) if (!id.startsWith('alarm-') || id === 'alarm-' + view.cookId) removeBanner(id);
      return;
    }
    if (why === 'notice') {
      const n = view.notices[view.notices.length - 1];
      // alarms are raised by alerts.js with their sound; command results already show a toast
      if (n && (n.level === 'info' || n.level === 'warn') && !n.relink && !String(n.id).startsWith('local-')) {
        noticeBanner(n, view.canControl);
      }
      if (n && n.confirmed_probe) endMoved(m => m.cook === n.cook_id && m.probe === n.confirmed_probe);
    }
    // the next step is marked: its warnings go (alerts.js takes down an alarm, with its sound)
    if (why === 'over') for (const b of [...items.values()]) if (b.ends && view.over.has(b.ends)) removeBanner(b.id);
    const st = view.state;
    if (!st || (why !== 'state' && why !== 'snapshot')) return;
    // settled another way: a hand check agreed, or the sear began
    if (st.moved_probes) endMoved(m => m.cook === st.cook_id && !st.moved_probes.some(x => x.probe_id === m.probe && T(x.t) === m.at));
    const doneEv = (st.events || []).find(e => e.phase === 'done');
    const recent = !!doneEv && (T(st.now) ?? Date.now()) - T(doneEv.t) < RECENT_MS;   // a laptop that slept through "done" is not news when it wakes
    const justDone = !!prev && prev.cook === st.cook_id && prev.phase !== 'done' && st.phase === 'done' && recent;
    const unsafeNote = noteList(st.prediction?.notes).find(n => n.unsafe)?.text || '';
    const unsafeNow = !!unsafeNote;
    const same = !!prev && prev.cook === st.cook_id;
    const turnedUnsafe = same && prev.phase === 'done' && prev.unsafe === false && unsafeNow;
    prev = { cook: st.cook_id, phase: st.phase, unsafe: st.prediction ? unsafeNow : same ? prev.unsafe : null };   // null: no forecast has said yet
    if (items.has('complete') && items.get('complete').cook !== st.cook_id) removeBanner('complete');   // another cook's
    // no forecast yet (the server has just restarted) says nothing about the food: a warning, or its dismissal, stays as it is
    if (st.phase === 'done' && !st.prediction && ((items.get('complete') || {}).level === 'warn' || seen() === unsafeMark(st.cook_id))) return;
    const fits = id => id === st.cook_id && st.phase === 'done' && !unsafeNow;   // results are only for the cook on the page, while it is done and safe
    if (opening && !fits(opening.id)) cancelOpening();
    if (results && results.isOpen() && !fits(results.openCook())) results.closeDone();
    // A change between safe, not safe and undone is news: what was dismissed or opened before it no longer counts.
    if (!fits(st.cook_id)) { drop(SEEN, st.cook_id); drop(OPENED, st.cook_id); }
    if (st.phase !== 'done' || !unsafeNow) drop(SEEN, unsafeMark(st.cook_id));
    if (justDone && !unsafeNow && seen() !== st.cook_id && opened() !== st.cook_id && ![...items.values()].some(b => b.level === 'alarm')) {
      // marked done on this screen: the results open on their own, with the finish sound. An alarm that is up, or a cook
      // that is not safe yet, keeps the plain banner instead (it stays on top of the results anyway).
      removeBanner('complete');
      openResults(st, { sound: true });
      return;
    }
    if (st.phase === 'done' && st.cook_id) {
      // a cook marked done before its food is safe must not read as good news, even if its results were shown while it was safe
      const unsafe = unsafeNote, mark = unsafe ? unsafeMark(st.cook_id) : st.cook_id;
      const cur = items.get('complete');
      // however old the cook is, a banner that is already up follows the food, and turning unsafe on this screen is news
      if ((recent || cur || turnedUnsafe) && seen() !== mark && opened() !== st.cook_id) {
        if (cur && unsafe && cur.level === 'warn' && cur.key !== unsafe) {
          // "peak so far N F" moved: change the words in place instead of announcing a new banner
          updateBanner('complete', { key: unsafe, text: unsafe });
        } else if (!cur || cur.key !== unsafe) {
          const actions = [{ label: 'Dismiss', run: () => markSeen(mark) }];
          if (!unsafe) actions.unshift({ label: 'See the results', run: () => openResults(st) });
          showBanner(unsafe
            ? { id: 'complete', cook: st.cook_id, key: unsafe, sticky: true, quiet: true, level: 'warn', title: 'Cook marked done, but not safe yet', text: unsafe, actions }
            : { id: 'complete', cook: st.cook_id, key: unsafe, level: 'complete', title: 'Cook complete', text: 'The cook is marked done.', facts: completeFacts(st), actions });
        }
      }
    } else if (items.has('complete')) removeBanner('complete');   // undone
  });
}
