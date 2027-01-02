// Cuts page (cuts.html, spike #576): pick a group, an animal, then a section to see its cuts and what the app can plan.
// Nothing about food is typed here: temperatures, method and which cuts have a profile come from GET /api/profiles
// (fixtures/profiles.json), the typical time from GET /api/plan_preview. What IS typed here is butcher names: the groups,
// the animals, the sections and the names of the cuts in them. A cut with no profile says "No profile yet".
//
// REPLACING A DRAWING (for whoever draws the final art)
// The drawings are in js/cuts-art.js, one block per drawing, and nothing else needs to change:
//   * A drawing is a 600 x 310 box with one closed polygon per section (`regions`), plus decorative lines (`body`).
//   * Each polygon is keyed by a SECTION ID. The ids are the contract with the ANIMALS table below: the section with that
//     id there holds the cuts that a click on the polygon shows. Every drawing has a polygon for every section, and every
//     section lists its cuts. Section ids by drawing:
//       beef: chuck, rib, short-loin, sirloin, round, brisket, shank, plate, flank
//       pork: pork-shoulder, pork-rib, pork-loin, pork-belly, pork-leg, and pork-whole, the entire pig, drawn first so the others sit on top
//       lamb: lamb-shoulder, lamb-rack, lamb-loin, lamb-leg, lamb-breast, lamb-shank, and lamb-whole, the entire animal, drawn first
//       chicken, turkey, the same five ids: bird-breast, bird-body (the whole bird is cut from here), bird-wing, bird-thigh, bird-drumstick
//     The groups, animals, sections and cuts themselves are typed in js/cuts-data.js. The two birds are one silhouette
//     adapted (see cuts-art.js); each has its own block and can be redrawn alone.
//   * A section in the table with no polygon still shows in the plain list; a polygon with no section is ignored.
//   * Set `placeholder: false` in the block when the art is final, and the "placeholder drawing" note goes away.
//   * To give an animal its own drawing, add a block and set `art` on the animal (in cuts-data.js); to add cuts, edit the section's `cuts`.
//     A cut with `cut: '<id>'` (a cut id of roastcmd/profiles.py) shows the profiles for that cut, read from the app.
//
// CUT PICTURES
// Every cut the page lists has one picture: web/img/cuts/<cut-id>.svg.
//   * <cut-id> is <animal key>-<the cut's name in lower case, words joined by hyphens>, e.g. beef-prime-rib-roast,
//     pork-baby-back-ribs, chicken-whole-chicken, chicken-bone-in-thigh. The page shows the id as data-cut-id in the list.
//     Renaming a cut in the ANIMALS table means renaming its file. A new cut needs a new file (a test checks every cut has one).
//   * viewBox="0 0 96 96", no width or height. Drawn with strokes and fills of currentColor only (the page inlines the file,
//     so the picture takes the theme's colors). No <script>, no event attributes, no external links or images, no id attributes
//     (several pictures share a page), and at most 4096 bytes.
//   * A missing or broken file falls back to a plain generic picture, so the page never breaks.
import { FIXTURE } from './state.js';
import { getProfiles, planPreview } from './commands.js';
import { $, esc, durHM, withKey } from './util.js';
import { carveCheck } from './words.js';
import { ART } from './cuts-art.js';
import { ANIMALS, GROUPS, MODEL_3D } from './cuts-data.js';

const slug = t => t.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
for (const [key, a] of Object.entries(ANIMALS)) for (const r of a.regions) for (const c of r.cuts) c.id = `${key}-${slug(c.name)}`;
export const cutIds = () => Object.values(ANIMALS).flatMap(a => a.regions.flatMap(r => r.cuts.map(c => c.id)));
const GENERIC = '<svg viewBox="0 0 96 96"><path d="M20 62 Q16 40 38 30 Q62 22 76 38 Q84 56 66 68 Q40 76 20 62Z" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linejoin="round"/></svg>';
const svgCache = new Map();
// The picture's file, cleaned of anything that could run, or the generic one when the file is missing or not an SVG.
function getSvg(id) {
  if (!svgCache.has(id)) svgCache.set(id, fetch(`img/cuts/${encodeURIComponent(id)}.svg`).then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.text(); })
    .catch(() => GENERIC).then(t => {
      let el = new DOMParser().parseFromString(t, 'image/svg+xml').documentElement;
      if (el.localName !== 'svg' || el.querySelector('parsererror')) el = new DOMParser().parseFromString(GENERIC, 'image/svg+xml').documentElement;
      el.querySelectorAll('script, foreignObject, image, use').forEach(n => n.remove());
      for (const n of [el, ...el.querySelectorAll('*')]) for (const a of [...n.attributes]) if (/^on|href/i.test(a.name)) n.removeAttribute(a.name);
      el.removeAttribute('width'); el.removeAttribute('height'); el.setAttribute('aria-hidden', 'true'); el.setAttribute('focusable', 'false');
      return el;
    }));
  return svgCache.get(id);
}
const pic = c => `<span class="pic" role="img" data-pic="${esc(c.id)}" aria-label="Picture of ${esc(c.name.toLowerCase())}"></span>`;
function fillPics(root) { for (const sp of root.querySelectorAll('[data-pic]')) getSvg(sp.dataset.pic).then(el => sp.replaceChildren(el.cloneNode(true))); }
const cap = s => s.charAt(0).toUpperCase() + s.slice(1);
const centre = r => r.at || r.pts.split(' ').map(p => p.split(',').map(Number)).reduce((a, [x, y], _, l) => [a[0] + x / l.length, a[1] + y / l.length], [0, 0]).map(Math.round);

let profiles = [], profilesFailed = false, times = {}, open = null, pinned = null, group = GROUPS[0], animalId = 'beef';
const animal = () => ANIMALS[animalId];
const art = () => ART[animal().art];
const poly = r => art()?.regions[r.id];
const byCut = c => profiles.filter(p => p.cut === c);
const section = id => animal().regions.find(r => r.id === id);
const allCuts = () => Object.values(ANIMALS).flatMap(a => a.regions.flatMap(r => r.cuts.map(c => c.cut).filter(Boolean)));

const timeText = p => times[p.id] ? ` Estimated ${durHM(times[p.id])} to the pull, for a ${p.example[0]} lb roast.` : '';
function profileHtml(p) {
  // The check before carving, in the shared words (COPY_STYLE rule 5): the page never says a cut is safe. A cut with no safe temperature in
  // the app gets the check without a number.
  const check = p.safe_temp_f != null ? carveCheck(p.safe_spot, p.safe_temp_f, !!p.safe_two_spots)
    : `Before carving, check ${p.safe_spot} with a thermometer you trust.`;
  return `<div class="prof" data-profile="${esc(p.id)}"><span class="nm">${esc(p.name)}</span>` +
    `<p>Pull at ${p.pull_temp_f}°F.<span class="est">${timeText(p)}</span></p><p class="check">${esc(check)}</p><p>${esc(p.description)}</p>` +
    `<a href="${esc(withKey('setup.html?profile=' + encodeURIComponent(p.id)))}">Plan this cut</a></div>`;
}
function cutHtml(c) {
  const ps = c.cut ? byCut(c.cut) : [];
  return `<li data-cut="${esc(c.name)}" data-cut-id="${esc(c.id)}">${pic(c)}<b>${esc(c.name)}</b>` +
    (ps.length ? ps.map(profileHtml).join('') : profilesFailed ? '' : '<div class="none">No profile yet.</div>') + '</li>';
}
function drawCard() {
  const r = open && section(open), el = $('card');
  el.dataset.open = open || '';
  el.innerHTML = r ? `<h2>${esc(r.name)}</h2><ul>${r.cuts.map(cutHtml).join('')}</ul>` : '<p class="hint">Pick a section to see its cuts.</p>';
  el.scrollTop = 0;
  el.tabIndex = open ? 0 : -1;   // on a PC it scrolls by itself, so the keyboard has to reach it even when it holds no link
  fillPics(el);
  loadTimes();
  document.querySelectorAll('#chart .reg').forEach(g => { g.classList.toggle('on', g.dataset.id === open); g.setAttribute('aria-expanded', String(g.dataset.id === pinned)); });
}
// One column (a phone): the card sits under the picture and above the list, so a tap on either can open it off screen (#577 review).
// A tap on the picture brings in enough of the card to read, with the model still above it; a tap in the list or the search puts it near the top.
const oneColumn = () => matchMedia('(max-width:900px)').matches;
// Beside the model the card and the list scroll inside their own boxes: this moves only the box, never the page and the model with it.
function reveal(box, el) {
  if (!el || oneColumn()) return;
  const b = box.getBoundingClientRect(), r = el.getBoundingClientRect();
  if (r.top < b.top || r.bottom > b.bottom) box.scrollTop += r.top - b.top - 12;
}
function bringCard(from) {
  if (!open) return;
  if (!oneColumn()) { reveal($('list'), $('list').querySelector(`section[data-id="${open}"]`)); return; }
  const r = $('card').getBoundingClientRect(), vh = innerHeight, at = from === 'picture' ? vh - 260 : 80;
  if (from === 'picture' ? r.top > at : r.top < 0 || r.top > vh - 120) scrollBy({ top: r.top - at, behavior: reduced() ? 'auto' : 'smooth' });
}
let lastFrom = null;   // where the open card was asked for, so it can be brought in again when the model arrives and moves it
function show(id, pin, from) { open = id; if (pin) pinned = id; drawCard(); if (pin && id) viewer?.focus(id); if (pin && id && from) bringCard(lastFrom = from); }
function close(giveFocus = true) {
  const had = pinned; open = pinned = null; drawCard(); viewer?.focus(null);
  if (!had || !giveFocus) return;
  if (!$('model3d').hidden) {   // the model's own section name takes the focus back: the drawing is hidden, and focus on nothing drops to the top of the page
    requestAnimationFrame(() => { const b = [...$('view3d').querySelectorAll(`button[data-section="${had}"]`)].find(x => x.offsetParent) || [...$('view3d').querySelectorAll('button')].find(x => x.offsetParent); b?.focus(); });
    return;
  }
  document.querySelector(`#chart .reg[data-id="${had}"]`)?.focus();
}

function drawChart() {
  const a = art(), regs = animal().regions.filter(poly);
  $('chart').setAttribute('aria-label', `${animal().name} sections`); $('chart').querySelector('title').textContent = `${animal().name} sections`;
  $('regions').innerHTML = (a ? `<g class="body">${a.body}</g>` : '') + regs.map(r => {
    const g = poly(r), [x, y] = centre(g), has = r.cuts.some(c => c.cut && byCut(c.cut).length);
    return `<g class="reg${has ? ' has' : ''}" data-id="${r.id}" role="button" tabindex="0" aria-expanded="false" aria-label="${esc(r.name)}${has ? ', has profiles' : ''}">` +
      `<path d="M${g.pts.replace(/ /g, ' L')}Z"/><text x="${x}" y="${y + 6}">${esc(r.label || r.name)}</text></g>`;
  }).join('');
  for (const g of document.querySelectorAll('#chart .reg')) {
    const id = g.dataset.id;
    g.addEventListener('pointerenter', e => { if (e.pointerType === 'mouse' && !pinned) show(id, false); });
    g.addEventListener('pointerleave', e => { if (e.pointerType === 'mouse' && !pinned) { open = null; drawCard(); } });
    g.addEventListener('click', () => (pinned === id ? close() : show(id, true, 'picture')));
    g.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pinned === id ? close() : show(id, true, 'picture'); } });
  }
}
function drawList() {
  $('list').innerHTML = '<h2>Cuts by section</h2>' + animal().regions.map(r => `<section data-id="${r.id}"><h3><button type="button" data-id="${r.id}">${esc(r.name)}</button></h3><ul>` +
    r.cuts.map(c => `<li data-cut="${esc(c.name)}" data-cut-id="${esc(c.id)}">${pic(c)}${esc(c.name)}${c.cut && byCut(c.cut).length ? ' <small>(has a profile)</small>' : ''}</li>`).join('') + '</ul></section>').join('');
  fillPics($('list'));
  for (const b of document.querySelectorAll('#list button')) b.addEventListener('click', () => show(b.dataset.id, true, 'list'));
}
function drawOther() {
  const placed = new Set(allCuts());
  const rest = [...new Map(profiles.filter(p => !placed.has(p.cut)).map(p => [p.cut, cap(p.cut_name)]))];
  $('otherList').innerHTML = rest.map(([c, n]) => `<li data-cut-id="${esc(c)}">${esc(n)}</li>`).join('');
  $('other').hidden = !rest.length;
}

// The typical time to the pull is the planner's, for the profile's example size. Only for the profiles in the card that is open, and once
// each (#577 review: nine previews on every page load). The fixture holds one preview, so there it is left out.
const askedTimes = new Set();
function loadTimes() {
  if (FIXTURE || !open) return;
  const todo = (section(open)?.cuts || []).flatMap(c => c.cut ? byCut(c.cut) : []).filter(p => !askedTimes.has(p.id));
  if (!todo.length) return;
  todo.forEach(p => askedTimes.add(p.id));
  Promise.allSettled(todo.map(async p => {
    const [weight_lb, length_in, girth_in] = p.example;
    times[p.id] = (await planPreview({ weight_lb, length_in, girth_in, profile: p.id })).prior_minutes.p50;
  })).then(() => {   // fill the time in where it is: a redraw would drop the marked cut and the focus (#577 review)
    for (const p of todo) document.querySelectorAll(`#card [data-profile="${p.id}"] .est`).forEach(e => { e.textContent = timeText(p); });
  });
}

function drawTabs() {
  $('groups').innerHTML = GROUPS.map(g => `<button type="button" data-group="${g.id}" aria-pressed="${g === group}">${esc(g.name)}</button>`).join('');
  $('animals').innerHTML = group.animals.map(id => `<button type="button" data-animal="${id}" aria-pressed="${id === animalId}">${esc(ANIMALS[id].name)}</button>`).join('');
  $('animals').hidden = group.animals.length < 2;   // one animal in the group: nothing to choose
  for (const b of document.querySelectorAll('#groups button')) b.addEventListener('click', () => pick(GROUPS.find(g => g.id === b.dataset.group), null));
  for (const b of document.querySelectorAll('#animals button')) b.addEventListener('click', () => pick(group, b.dataset.animal));
}
// A cut found in the search lights up in the card and the list, and in the model once it has one (#577 review). `quiet`: the model's own
// answer to this is not a press, so it moves nothing on the page.
let pendingCut = null, quiet = false;
const markPicked = page => {
  document.querySelectorAll('[data-cut-id].picked').forEach(e => e.classList.remove('picked'));
  if (page) document.querySelectorAll(`[data-cut-id="${page}"]`).forEach(e => { e.classList.add('picked'); reveal(e.closest('#card, #list'), e); });
};
function lightCut() {
  if (!pendingCut) return;
  markPicked(pendingCut);
  const model = Object.entries(MODEL_3D[animalId] || {}).find(([, v]) => `${animalId}-${v}` === pendingCut)?.[0];
  if (!model) { pendingCut = null; return; }   // a cut the model has no piece for: the card and the list say it
  if (viewer) { quiet = true; try { viewer.select(model); } finally { quiet = false; } pendingCut = null; }   // else mount3d does it
}
const norm = t => t.toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
// The search box: every cut of every animal whose animal, section or name has the words typed. The results open over the page, so they move
// nothing on it. A choice goes to the cut's animal and section, and to its card.
function drawSearch() {
  const q = norm($('search').value), box = $('found');
  const hits = !q ? [] : GROUPS.flatMap(g => g.animals.flatMap(id => ANIMALS[id].regions.flatMap(r => r.cuts
    .filter(c => q.split(' ').every(w => norm(`${ANIMALS[id].name} ${r.name} ${c.name}`).includes(w))).map(c => ({ g, id, r, c }))))).slice(0, 40);
  box.hidden = !q;
  box.innerHTML = !q ? '' : hits.length ? hits.map((h, i) => `<li><button type="button" data-i="${i}"><span>${esc(h.c.name)}</span> <small>${esc(ANIMALS[h.id].name)}, ${esc(h.r.name)}</small></button></li>`).join('') : '<li class="none">No cut matches.</li>';
  box.scrollTop = 0;
  box.querySelectorAll('button').forEach(b => b.addEventListener('click', () => {
    const h = hits[+b.dataset.i]; if (h.g !== group || h.id !== animalId) pick(h.g, h.id); show(h.r.id, true, 'list');
    pendingCut = h.c.id; lightCut();
    $('card').focus({ preventScroll: true });   // the button pressed is about to go
    box.hidden = true;
  }));
}
$('search').addEventListener('input', drawSearch);
$('search').addEventListener('click', () => { if ($('found').hidden) drawSearch(); });   // the words are still there: show their results again
$('search').addEventListener('keydown', e => { if (e.key === 'ArrowDown' && $('found').hidden) { e.preventDefault(); drawSearch(); } });
$('search').parentElement.addEventListener('focusout', e => { if (e.relatedTarget && !e.currentTarget.contains(e.relatedTarget)) $('found').hidden = true; });
function pick(g, id) { group = g; animalId = id || g.animals[0]; open = pinned = pendingCut = null; drawTabs(); drawAll(); }
function drawAll() {
  const a = art();
  $('chart').toggleAttribute('hidden', !a); $('placeholder').hidden = !a?.placeholder;
  drawChart(); drawList(); drawCard();
  mount3d();
}

// The 3D model (roast3d/cuts3d.js, Mike's) goes where the drawing goes, for an animal that has one and a browser that can draw it.
// Anything else keeps the drawing and the list: no WebGL (then there is no "Show the 3D model" either), a viewer that failed, a context the
// browser took back (the drawing returns, and the button tries again), an animal with no model, or a cut the model has no piece for.
// Reduced motion, the device's or the app's own setting, gets the model's still version: the viewer skips the clip and every move.
let viewer = null, want3d = !/[?&]3d=0\b/.test(location.search), tried = 0, broken3d = false;   // ?3d=0 starts on the drawing
const reduced = () => matchMedia('(prefers-reduced-motion: reduce)').matches || document.documentElement.getAttribute('data-motion') === 'reduce';
const hasWebgl = () => { try { const c = document.createElement('canvas'); return !!(c.getContext('webgl2') || c.getContext('webgl')); } catch { return false; } };
function show3d(on) {
  const a = art();
  $('model3d').hidden = !on; $('to3d').hidden = on || !MODEL_3D[animalId] || broken3d;
  $('chart').toggleAttribute('hidden', on || !a); $('placeholder').hidden = on || !a?.placeholder
}
function unmount3d() { viewer?.dispose(); viewer = null; $('view3d').replaceChildren(); show3d(false); }
async function mount3d() {
  const id = animalId, n = ++tried;
  unmount3d();
  if (!MODEL_3D[id] || !want3d || broken3d) return;
  if (!hasWebgl()) { broken3d = true; show3d(false); return; }
  try {
    const [{ createCuts }, { ANIMALS_3D }] = await Promise.all([import('../roast3d/cuts3d.js'), import('../roast3d/animals/index.js')]);
    if (n !== tried) return;
    show3d(true);   // the box needs its size before the viewer measures it
    if (pinned) bringCard(lastFrom || 'picture');   // the model came in above the card and pushed it down
    const model = ANIMALS_3D[id], map = MODEL_3D[id];
    const v = createCuts($('view3d'), model, {
      quality: 'auto', play: true,
      onSelect: (cutId, sectionId) => {
        const page = cutId && map[cutId] && `${id}-${map[cutId]}`;
        const sec = animal().regions.find(r => page ? r.cuts.some(c => c.id === page) : r.id === sectionId);
        if (sec) show(sec.id, true, quiet ? null : 'picture');
        markPicked(page);
        if (page && !quiet && oneColumn()) document.querySelector(`#card li[data-cut-id="${page}"]`)?.scrollIntoView({ block: 'nearest' });
      },
      onFocus: sectionId => { if (sectionId) { if (open !== sectionId && animal().regions.some(r => r.id === sectionId)) show(sectionId, true, 'picture'); } else if (pinned) close(); },
    });
    if (n !== tried) { v.dispose(); return; }
    viewer = v;
    $('model3d').dataset.animal = id;
    $('view3d').querySelector('canvas')?.addEventListener('webglcontextlost', () => { if (viewer === v) { console.warn('3D context lost, back to the drawing'); unmount3d(); } });
    lightCut();   // a cut found in the search before the model was here
  } catch (e) { console.warn('3D view not available, keeping the drawing', e); broken3d = true; unmount3d(); }
}
$('to2d').addEventListener('click', () => { want3d = false; unmount3d(); });
$('to3d').addEventListener('click', () => { want3d = true; mount3d(); });

document.addEventListener('keydown', e => {
  if (e.key !== 'Escape') return;
  if (!$('found').hidden) { e.preventDefault(); $('search').focus(); $('found').hidden = true; }   // the results first, and the words stay
  else if (open || pinned) close();
});
addEventListener('pointerdown', e => {
  const searching = e.target.closest('.cuts-search');
  if (!searching) $('found').hidden = true;
  if (pinned && !e.target.closest('#chart, #model3d, #card, #list')) close(!searching);   // the model is part of the picture (#577); a press in the search keeps the focus there
});
(async () => {
  try { profiles = (await getProfiles()).profiles; }
  catch (e) { console.warn(e); profilesFailed = true; $('msg').textContent = 'Could not load the cook profiles. Check that the server is running, then reload this page.'; }
  drawTabs(); drawAll(); drawOther();
  document.body.dataset.ready = '1';
})();
