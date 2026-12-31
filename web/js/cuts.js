// Cuts page (cuts.html, spike #576): pick a group, an animal, then a section to see its cuts and what the app can plan.
// Nothing about food is typed here: temperatures, method and which cuts have a profile come from GET /api/profiles
// (fixtures/profiles.json), the typical time from GET /api/plan_preview. What IS typed here is butcher names: the groups,
// the animals, the sections and the names of the cuts in them. A cut with no profile says "Coming soon".
//
// REPLACING A DRAWING (for whoever draws the final art)
// The drawings are in js/cuts-art.js, one block per drawing, and nothing else needs to change:
//   * A drawing is a 600 x 310 box with one closed polygon per section (`regions`), plus decorative lines (`body`).
//   * Each polygon is keyed by a SECTION ID. The ids are the contract with the ANIMALS table below: the section with that
//     id there holds the cuts that a click on the polygon shows. Every drawing has a polygon for every section, and every
//     section lists its cuts. Section ids by drawing:
//       beef: chuck, rib, short-loin, sirloin, round, brisket, shank, plate, flank
//       veal: veal-shoulder, veal-rib, veal-loin, veal-sirloin, veal-leg, veal-breast, veal-shank, veal-plate, veal-flank
//       pork, wild boar: <p>-shoulder, <p>-rib, <p>-loin, <p>-belly, <p>-leg (p = pork or boar); pork also has pork-whole,
//         the entire pig, drawn first so the others sit on top
//       lamb, mutton, goat: <p>-shoulder, <p>-rack, <p>-loin, <p>-leg, <p>-breast, <p>-shank (p = lamb, mutton or goat);
//         lamb and goat also have <p>-whole, the entire animal, drawn first
//       every bird (chicken, turkey, duck, goose, guinea fowl, quail, pheasant, partridge, squab, ostrich, emu), the same five
//         ids: bird-breast, bird-body (the whole bird is cut from here), bird-wing, bird-thigh, bird-drumstick
//       venison, elk, moose, caribou, antelope: <p>-neck, <p>-shoulder, <p>-rib, <p>-loin, <p>-leg
//       bison, yak, buffalo (water buffalo): <p>-front, <p>-rib, <p>-loin, <p>-round
//       rabbit, hare: <p>-foreleg, <p>-body (the whole animal), <p>-saddle, <p>-hind
//       alligator: alligator-head, alligator-neck, alligator-back, alligator-ribs, alligator-tail, alligator-leg
//       kangaroo: kangaroo-shoulder, kangaroo-loin, kangaroo-leg, kangaroo-tail
//       frog: frog-body, frog-leg
//       fish (seafood, whole fish): fish-head, fish-collar, fish-fillet (also the whole roasted fish), fish-belly, fish-tail
//       side (sides and loins of fish): side-thick, side-center
//       Variety meats (beef, pork, lamb and goat, poultry) are lists: one section each, <key>-all, no drawing.
//     The groups, animals, sections and cuts themselves are typed in js/cuts-data.js. Several drawings are one silhouette
//     adapted (see cuts-art.js); each has its own block and can be redrawn alone.
//   * A section in the table with no polygon still shows in the plain list; a polygon with no section is ignored.
//   * Set `placeholder: false` in the block when the art is final, and the "placeholder drawing" note goes away.
//   * To give an animal its own drawing, add a block and set `art` on the animal (in cuts-data.js); to add cuts, edit the section's `cuts`.
//     A cut with `cut: '<id>'` (a cut id of roastcmd/profiles.py) shows the profiles for that cut, read from the app.
//
// CUT PICTURES (placeholders, for whoever draws the final ones)
// Every cut the page lists has one picture: web/img/cuts/<cut-id>.svg.
//   * <cut-id> is <animal key>-<the cut's name in lower case, words joined by hyphens>, e.g. beef-prime-rib-roast,
//     pork-baby-back-ribs, chicken-whole-chicken, seafood-thick-salmon-side. The page shows the id as data-cut-id in the list.
//     Renaming a cut in the ANIMALS table means renaming its file. A new cut needs a new file (a test checks every cut has one).
//   * viewBox="0 0 96 96", no width or height. Drawn with strokes and fills of currentColor only (the page inlines the file,
//     so the picture takes the theme's colors). No <script>, no event attributes, no external links or images, no id attributes
//     (several pictures share a page), and at most 4096 bytes.
//   * A missing or broken file falls back to a plain generic picture, so the page never breaks.
//   * The page says "placeholder picture" under every card until a picture is final. When all are, drop that note.
import { FIXTURE } from './state.js';
import { getProfiles, planPreview } from './commands.js';
import { $, esc, durHM, withKey } from './util.js';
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
const pic = c => `<span class="pic" role="img" data-pic="${esc(c.id)}" aria-label="Placeholder picture of ${esc(c.name.toLowerCase())}"></span>`;
function fillPics(root) { for (const sp of root.querySelectorAll('[data-pic]')) getSvg(sp.dataset.pic).then(el => sp.replaceChildren(el.cloneNode(true))); }
const cap = s => s.charAt(0).toUpperCase() + s.slice(1);
const centre = r => r.at || r.pts.split(' ').map(p => p.split(',').map(Number)).reduce((a, [x, y], _, l) => [a[0] + x / l.length, a[1] + y / l.length], [0, 0]).map(Math.round);

let profiles = [], times = {}, open = null, pinned = null, group = GROUPS[0], animalId = 'beef';
const animal = () => ANIMALS[animalId];
const art = () => ART[animal().art];
const poly = r => art()?.regions[r.id];
const byCut = c => profiles.filter(p => p.cut === c);
const section = id => animal().regions.find(r => r.id === id);
const allCuts = () => Object.values(ANIMALS).flatMap(a => a.regions.flatMap(r => r.cuts.map(c => c.cut).filter(Boolean)));

function profileHtml(p) {
  const t = times[p.id];
  const safe = p.safe_temp_f != null ? `<p>Safe at ${p.safe_temp_f}°F in ${esc(p.safe_spot)}.</p>` : '';
  return `<div class="prof" data-profile="${esc(p.id)}"><span class="nm">${esc(p.name)}</span>` +
    `<p>Pull at ${p.pull_temp_f}°F.${t ? ` About ${durHM(t)} to the pull.` : ''}</p>${safe}<p>${esc(p.description)}</p>` +
    `<a href="${esc(withKey('setup.html?profile=' + encodeURIComponent(p.id)))}">Plan this cut</a></div>`;
}
function cutHtml(c) {
  const ps = c.cut ? byCut(c.cut) : [];
  return `<li data-cut="${esc(c.name)}" data-cut-id="${esc(c.id)}">${pic(c)}<b>${esc(c.name)}</b>` +
    (ps.length ? ps.map(profileHtml).join('') : '<div class="none" title="Coming soon">Coming soon. No profile in the app yet.</div>') + '</li>';
}
function drawCard() {
  const r = open && section(open), el = $('card');
  el.dataset.open = open || '';
  el.innerHTML = r ? `<h2>${esc(r.name)}</h2><ul>${r.cuts.map(cutHtml).join('')}</ul><p class="ph-note">Placeholder pictures. The final ones will replace them.</p>` : '<p class="hint">Pick a section to see its cuts.</p>';
  fillPics(el);
  document.querySelectorAll('#chart .reg').forEach(g => { g.classList.toggle('on', g.dataset.id === open); g.setAttribute('aria-expanded', String(g.dataset.id === pinned)); });
}
function show(id, pin) { open = id; if (pin) pinned = id; drawCard(); if (pin && id) viewer?.focus(id); }
function close() { const had = pinned; open = pinned = null; drawCard(); viewer?.focus(null); if (had) document.querySelector(`#chart .reg[data-id="${had}"]`)?.focus(); }

function drawChart() {
  const a = art(), regs = animal().regions.filter(poly);
  $('regions').innerHTML = (a ? `<g class="body">${a.body}</g>` : '') + regs.map(r => {
    const g = poly(r), [x, y] = centre(g), has = r.cuts.some(c => c.cut && byCut(c.cut).length);
    return `<g class="reg${has ? ' has' : ''}" data-id="${r.id}" role="button" tabindex="0" aria-expanded="false" aria-label="${esc(r.name)}${has ? ', has profiles' : ''}">` +
      `<path d="M${g.pts.replace(/ /g, ' L')}Z"/><text x="${x}" y="${y + 6}">${esc(r.label || r.name)}</text></g>`;
  }).join('');
  for (const g of document.querySelectorAll('#chart .reg')) {
    const id = g.dataset.id;
    g.addEventListener('pointerenter', e => { if (e.pointerType === 'mouse' && !pinned) show(id, false); });
    g.addEventListener('pointerleave', e => { if (e.pointerType === 'mouse' && !pinned) { open = null; drawCard(); } });
    g.addEventListener('click', () => (pinned === id ? close() : show(id, true)));
    g.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pinned === id ? close() : show(id, true); } });
  }
}
function drawList() {
  $('list').innerHTML = '<h2>Cuts by section</h2>' + animal().regions.map(r => `<section data-id="${r.id}"><h3><button type="button" data-id="${r.id}">${esc(r.name)}</button></h3><ul>` +
    r.cuts.map(c => `<li data-cut="${esc(c.name)}" data-cut-id="${esc(c.id)}">${pic(c)}${esc(c.name)}${c.cut && byCut(c.cut).length ? ' <small>(has a profile)</small>' : ''}</li>`).join('') + '</ul></section>').join('');
  fillPics($('list'));
  for (const b of document.querySelectorAll('#list button')) b.addEventListener('click', () => show(b.dataset.id, true));
}
function drawOther() {
  const placed = new Set(allCuts());
  const rest = [...new Map(profiles.filter(p => !placed.has(p.cut)).map(p => [p.cut, cap(p.cut_name)]))];
  $('otherList').innerHTML = rest.map(([c, n]) => `<li data-cut-id="${esc(c)}">${esc(n)}</li>`).join('');
  $('other').hidden = !rest.length;
}

// The typical time to the pull is the planner's, for the profile's example size. The fixture holds one preview, so there it is left out.
async function loadTimes() {
  if (FIXTURE) return;
  const placed = new Set(allCuts());
  await Promise.allSettled(profiles.filter(p => placed.has(p.cut)).map(async p => {
    const [weight_lb, length_in, girth_in] = p.example;
    times[p.id] = (await planPreview({ weight_lb, length_in, girth_in, profile: p.id })).prior_minutes.p50;
  }));
  drawCard();
}

function drawTabs() {
  $('groups').innerHTML = GROUPS.map(g => `<button type="button" data-group="${g.id}" aria-pressed="${g === group}">${esc(g.name)}</button>`).join('');
  $('animals').innerHTML = group.animals.map(id => `<button type="button" data-animal="${id}" aria-pressed="${id === animalId}">${esc(ANIMALS[id].name)}</button>`).join('');
  $('animals').hidden = group.animals.length < 2;   // one animal in the group: nothing to choose
  $('groupNote').textContent = group.note || '';
  $('groupNote').hidden = !group.note;
  for (const b of document.querySelectorAll('#groups button')) b.addEventListener('click', () => pick(GROUPS.find(g => g.id === b.dataset.group), null));
  for (const b of document.querySelectorAll('#animals button')) b.addEventListener('click', () => pick(group, b.dataset.animal));
}
const norm = t => t.toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
// The search box: every cut of every animal whose animal, section or name has the words typed. A click goes to its animal and section.
function drawSearch() {
  const q = norm($('search').value), box = $('found');
  const hits = !q ? [] : GROUPS.flatMap(g => g.animals.flatMap(id => ANIMALS[id].regions.flatMap(r => r.cuts
    .filter(c => q.split(' ').every(w => norm(`${ANIMALS[id].name} ${r.name} ${c.name}`).includes(w))).map(c => ({ g, id, r, c }))))).slice(0, 40);
  box.hidden = !q;
  box.innerHTML = !q ? '' : hits.length ? hits.map((h, i) => `<li><button type="button" data-i="${i}">${esc(h.c.name)} <small>${esc(ANIMALS[h.id].name)}, ${esc(h.r.name)}</small></button></li>`).join('') : '<li class="none">No cut matches.</li>';
  box.querySelectorAll('button').forEach(b => b.addEventListener('click', () => {
    const h = hits[+b.dataset.i]; pick(h.g, h.id); show(h.r.id, true);
    document.querySelector(`#list li[data-cut-id="${h.c.id}"]`)?.scrollIntoView({ block: 'nearest' });
  }));
}
$('search').addEventListener('input', drawSearch);
function pick(g, id) { group = g; animalId = id || g.animals[0]; open = pinned = null; drawTabs(); drawAll(); }
function drawAll() {
  const a = art();
  $('chart').toggleAttribute('hidden', !a); $('noDrawing').hidden = !!a; $('placeholder').hidden = !a?.placeholder;
  drawChart(); drawList(); drawCard();
  mount3d();
}

// The 3D model (roast3d/cuts3d.js, Mike's) goes where the drawing goes, for an animal that has one and a browser that can draw it.
// Anything else keeps the drawing and the list: no WebGL, reduced motion, an animal with no model, or a cut the model has no piece for.
let viewer = null, want3d = !/[?&]3d=0\b/.test(location.search), tried = 0;   // ?3d=0 starts on the drawing
const reduced = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
function show3d(on) {
  const a = art();
  $('model3d').hidden = !on; $('to3d').hidden = on || !MODEL_3D[animalId] || reduced();
  $('chart').toggleAttribute('hidden', on || !a); $('placeholder').hidden = on || !a?.placeholder; $('noDrawing').hidden = on || !!a;
}
function unmount3d() { viewer?.dispose(); viewer = null; $('view3d').replaceChildren(); show3d(false); }
async function mount3d() {
  const id = animalId, n = ++tried;
  unmount3d();
  if (!MODEL_3D[id] || reduced() || !want3d) return;
  try {
    const [{ createCuts }, { ANIMALS_3D }] = await Promise.all([import('../roast3d/cuts3d.js'), import('../roast3d/animals/index.js')]);
    if (n !== tried) return;
    show3d(true);   // the box needs its size before the viewer measures it
    const model = ANIMALS_3D[id], map = MODEL_3D[id];
    const v = createCuts($('view3d'), model, {
      quality: 'auto', play: true,
      onSelect: (cutId, sectionId) => {
        const page = cutId && map[cutId] && `${id}-${map[cutId]}`;
        const sec = animal().regions.find(r => page ? r.cuts.some(c => c.id === page) : r.id === sectionId);
        if (sec) show(sec.id, true);
        document.querySelectorAll('[data-cut-id].picked').forEach(e => e.classList.remove('picked'));
        if (page) document.querySelectorAll(`[data-cut-id="${page}"]`).forEach(e => e.classList.add('picked'));
        if (page) document.querySelector(`#card li[data-cut-id="${page}"]`)?.scrollIntoView({ block: 'nearest' });
      },
      onFocus: sectionId => { if (sectionId) { if (open !== sectionId && animal().regions.some(r => r.id === sectionId)) show(sectionId, true); } else if (pinned) close(); },
    });
    if (n !== tried) { v.dispose(); return; }
    viewer = v;
    $('model3d').dataset.animal = id;
  } catch (e) { console.warn('3D view not available, keeping the drawing', e); unmount3d(); }
}
$('to2d').addEventListener('click', () => { want3d = false; unmount3d(); });
$('to3d').addEventListener('click', () => { want3d = true; mount3d(); });

document.addEventListener('keydown', e => { if (e.key === 'Escape' && (open || pinned)) close(); });
addEventListener('pointerdown', e => { if (pinned && !e.target.closest('#chart, #model3d, #card, #list')) close(); });   // the model is part of the picture (#577)
(async () => {
  try { profiles = (await getProfiles()).profiles; }
  catch (e) { console.warn(e); $('msg').textContent = 'Could not load the cook profiles. Check that the server is running, then reload this page.'; }
  drawTabs(); drawAll(); drawOther();
  document.body.dataset.ready = '1';
  loadTimes();
})();
