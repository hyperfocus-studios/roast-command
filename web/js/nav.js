// The side menu (#56, docs/NAVIGATION.md, mockups/nav-rail.html): the one place that knows which pages the app has.
//
//   import { mountNav } from './nav.js';
//   mountNav('home' | 'start' | 'past');   // draws <nav class="rail"> at the left edge (a bottom bar on a phone)
//
// Home is the overview of every cook. The running cooks are listed under it, each with a dot for how it is
// going, and each links straight to that cook (the phone page at 600 px or less), so there is no question which
// cook a link means. Start is drawn only once the overview says this page may control, so a view-only link is
// never offered a page that would refuse it. The menu folds to icons (the panel key, or "[") and remembers it.
import { getOverview } from './state.js';
import { armUnlock } from './alerts.js';
import { withKey, esc, cookLabel, checkFirst } from './util.js';
import { armFullscreen } from './fullscreen.js';
import './theme.js';   // the saved look applies on every page that has the menu (it used to arrive with settings.js)
import { icon as svg } from './icons.js';   // the page also needs css/icons.css

const POLL_MS = 10000;      // the menu follows cooks starting and closing, like the cooks page does
const WAIT_MS = 2500;       // how long a slow server holds the first drawing
const FOLD = 'roastRail';
const SEEN = 'roastRailSeen';   // the last overview, so a new page draws the menu at once instead of after a fetch
// can_control is never trusted from the saved copy: a view-only link must not flash "Start a cook" because this browser once had control
const seen = () => { try { const v = JSON.parse(localStorage.getItem(SEEN)); if (v) delete v.can_control; return v; } catch (e) { return null; } };
const remember = ov => { try { localStorage.setItem(SEEN, JSON.stringify({ cooks: (ov.cooks || []).map(c => ({ cook_id: c.cook_id, name: c.name, status: c.status, check_f: c.check_f, attention: c.attention || null })) })); } catch (e) { /* storage blocked */ } };
const DOT = { behind: 'late', on_track: 'ok', ahead: 'ok' };
// An alarm or warning the server flagged on a cook shows in the menu until this browser has seen it: opening the
// cook counts as seeing it. What was seen is kept here, per browser.
const ACKED = 'roastRailAcked';
const acked = () => { try { return JSON.parse(localStorage.getItem(ACKED)) || {}; } catch (e) { return {}; } };
const ack = (cid, id) => { if (!cid || !id) return; try { const a = acked(); if (a[cid] !== id) { a[cid] = id; localStorage.setItem(ACKED, JSON.stringify(a)); } } catch (e) { /* storage blocked */ } };
const WORD = { alarm: 'alarm', warn: 'warning' };
const needs = (c, here) => c.attention && here !== 'cook:' + c.cook_id && acked()[c.cook_id] !== c.attention.id;
const SAID = { behind: 'behind', on_track: 'on track', ahead: 'ahead' };   // the dot's meaning, for anyone who cannot see its color
const said = c => esc(checkFirst(c)) || SAID[c.status] || '';   // never green or "ahead" while the meat is not confirmed safe (#725)

function folded() {
  try { const v = localStorage.getItem(FOLD); if (v) return v === 'icons'; } catch (e) { /* storage blocked */ }
  return matchMedia('(max-width: 900px)').matches;
}
function setFolded(on, save = true) {
  const root = document.documentElement;
  if (save) root.classList.add('rail-anim');   // the width eases only when a person folds it, never while a page loads
  root.classList.toggle('rail-icons', on);
  const b = document.querySelector('nav.rail .fold');
  if (b) { b.setAttribute('aria-expanded', String(!on)); b.setAttribute('aria-label', on ? 'Expand menu' : 'Collapse menu'); }
  if (save) { try { localStorage.setItem(FOLD, on ? 'icons' : 'open'); } catch (e) { /* storage blocked */ } }
}

// the page this menu is on: a section id, or 'cook:<id>' for a cook's own pages (set once the page knows its cook)
let HERE = '';
export function setHere(id) {
  HERE = id;
  const cid = id.startsWith('cook:') ? id.slice(5) : '';
  const seen0 = seen();
  const flagged = cid && (seen0?.cooks || []).find(c => c.cook_id === cid)?.attention;
  if (flagged) ack(cid, flagged.id);
  document.querySelectorAll('nav.rail a[data-section="cook:' + CSS.escape(cid) + '"] .attn, nav.rail a[data-section="cook:' + CSS.escape(cid) + '"] .attn-said').forEach(e => e.remove());
  document.querySelectorAll('nav.rail a[data-section]').forEach(a => {
    if (a.dataset.section === id) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
  });
}

function item(id, text, icon, href, here, extra = '', cls = '') {
  here = HERE;
  const cur = id === here ? ' aria-current="page"' : '';
  return `<a${cls ? ` class="${cls}"` : ''} data-section="${esc(id)}" href="${esc(withKey(href))}" title="${esc(text)}"${cur}>${svg(icon)}<span class="t">${esc(text)}</span>${extra}</a>`;
}

// Settings are global (saved per browser), so they sit at the foot of the menu
const tools = document.createElement('div');
tools.className = 'tools';

export function mountNav(here, mount = document.body) {
  if (document.querySelector('nav.rail')) return null;     // one menu, one "[" key
  HERE = here;
  armFullscreen();                                         // full screen is chosen in Settings and asked for again on each page
  armUnlock();                                             // a page with no alerts of its own still unlocks sound on the first tap
  // Settings are saved in this browser, so they belong to the menu, not to a cook. The cog is a link to the page (#292).
  tools.innerHTML = `<a class="item cog" href="${esc(withKey('settings.html'))}" title="Settings" aria-label="Settings"${here === 'settings' ? ' aria-current="page"' : ''}>${svg('settings')}<span class="t cog-t">Settings</span></a>`;
  if (here === 'settings') tools.querySelector('.cog').onclick = e => { e.preventDefault(); if (location.hash && matchMedia('(max-width: 760px)').matches) location.hash = ''; scrollTo({ top: 0 }); };   // already on the page; inside a phone's section it goes back to the list
  const nav = document.createElement('nav');
  nav.className = 'rail'; nav.setAttribute('aria-label', 'Sections');
  const draw = ov => {
    const cooks = ov?.cooks || [];
    for (const c of cooks) if (c.attention && HERE === 'cook:' + c.cook_id) ack(c.cook_id, c.attention.id);   // you are looking at it
    const running = cooks.map(c => item('cook:' + c.cook_id, c.name || cookLabel(c.cook_id) || c.cook_id, 'cook',
      './?cook=' + encodeURIComponent(c.cook_id), here,
      `<i class="dot ${checkFirst(c) ? 'late' : DOT[c.status] || ''}" aria-hidden="true"></i>${said(c) ? `<span class="vh">, ${said(c)}</span>` : ''}` +
      (needs(c, HERE) ? `<b class="attn ${c.attention.level}" aria-hidden="true">!</b><span class="vh attn-said">, ${WORD[c.attention.level] || 'needs a look'}</span>` : ''), c.tag ? 'tagged' : '')).join('');
    const anyNeeds = cooks.some(c => needs(c, HERE));
    const focus = nav.contains(document.activeElement) ? (document.activeElement.dataset.section || 'fold') : null;
    nav.innerHTML =
      `<button type="button" class="fold" aria-expanded="${!folded()}" aria-label="Collapse menu" title="Collapse or expand the menu ([)" aria-keyshortcuts="[">${svg('menu')}</button><hr>` +
      item('home', 'Home', 'home', 'cooks.html', here, cooks.length ? `<b class="badge${anyNeeds ? ' alert' : ''}" aria-hidden="true">${anyNeeds ? '!' : cooks.length}</b><span class="vh">, ${cooks.length} running${anyNeeds ? ', one needs a look' : ''}</span>` : '') +
      (cooks.length ? `<div class="grp">RUNNING NOW</div>${running}<div class="grp end"></div>` : '') +
      (ov?.can_control ? item('start', 'Start a cook', 'start', 'setup.html', here) : '') +
      item('past', 'Past cooks', 'past', 'debrief.html', here) +
      item('record', 'Record', 'record', 'record.html', here) +
      item('notifications', 'Notifications', 'bell', 'notifications.html', here) +
      item('probes', 'Probes', 'probes', 'probes.html', here) +
      item('cookers', 'Cookers', 'oven', 'cookers.html', here) +
      item('cuts', 'Cuts', 'cuts', 'cuts.html', here) +
      item('faq', 'FAQ', 'faq', 'faq.html', here) +
      `<span class="gap"></span>` +
      '';
    nav.append(tools);                                      // the tools row outlives every redraw: the sound key lives in it
    nav.querySelector('.fold').onclick = () => setFolded(!document.documentElement.classList.contains('rail-icons'));
    setFolded(document.documentElement.classList.contains('rail-icons'), false);   // sync the button
    if (focus) (nav.querySelector(focus === 'fold' ? '.fold' : `[data-section="${CSS.escape(focus)}"]`) || nav.querySelector('.fold')).focus();
  };
  // the width is settled before anything is fetched, so the page does not slide when the menu arrives
  document.documentElement.classList.add('has-rail');
  // full screen hides the menu only on the dashboard, the TV view; every other page keeps it so a person can still move around
  document.documentElement.classList.toggle('rc-tv', /(^|\/)(index\.html)?$/.test(location.pathname));
  document.documentElement.classList.toggle('rail-icons', folded());
  mount.prepend(nav);
  nav.addEventListener('click', e => {
    const a = e.target.closest('a[data-section]');
    if (!a || e.metaKey || e.ctrlKey || e.shiftKey || e.button) return;
    const to = new URL(a.href, location.href);
    const here = (u, k) => u.searchParams.get(k) || '';
    const same = to.pathname.replace(/index\.html$/, '') === location.pathname.replace(/index\.html$/, '') && here(to, 'cook') === here(new URL(location.href), 'cook');
    if (same) { e.preventDefault(); scrollTo({ top: 0 }); }   // already here: nothing to reload
  });
  let drawn = false;
  const show = ov => { drawn = true; draw(ov); };
  const poll = () => getOverview().then(ov => { remember(ov); show(ov); }, () => { if (!drawn) show(null); });   // a failed poll keeps what was drawn
  const last = seen();
  if (last) show(last);   // the menu is there on the first frame; the fetch then corrects it
  poll();
  setTimeout(() => { if (!drawn) show(null); }, WAIT_MS);   // a hung server: the menu without Start or running cooks
  setInterval(poll, POLL_MS);
  document.addEventListener('keydown', e => {
    if (e.key !== '[' || e.repeat || e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || e.target.isContentEditable) return;
    setFolded(!document.documentElement.classList.contains('rail-icons'));
  });
  return nav;
}
