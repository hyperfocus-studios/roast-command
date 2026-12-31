// Cuts page (cuts.html, spike #576): a drawn beef animal in sections. A section opens a card with its cuts, and for a cut the
// app has a profile for, the facts the profile already holds. Nothing about food is typed here: temperatures, method and the
// cuts the app knows come from GET /api/profiles (fixtures/profiles.json), the typical time from GET /api/plan_preview.
// What IS typed here is geometry and butcher names: which polygon is which section, and the names of the cuts in it.
import { FIXTURE } from './state.js';
import { getProfiles, planPreview } from './commands.js';
import { $, esc, durHM, withKey } from './util.js';

// A cut with `cut` is one the app may have a profile for (the cut id of roastcmd/profiles.py). The rest are names only.
// pts: the section's corners in the 600 x 310 drawing. Beef only for the spike.
const BEEF = [
  { id: 'chuck', name: 'Chuck', pts: '130,92 190,70 238,70 232,160 130,160', cuts: [{ name: 'Chuck roast' }, { name: 'Chuck eye roast' }, { name: 'Flat iron steak' }] },
  { id: 'rib', name: 'Rib', pts: '238,70 318,70 316,160 232,160', cuts: [{ name: 'Prime rib roast', cut: 'prime_rib' }, { name: 'Rib-eye steak' }, { name: 'Back ribs' }] },
  { id: 'short-loin', name: 'Short loin', label: 'Loin', pts: '318,70 380,70 378,160 316,160', cuts: [{ name: 'Top loin roast', cut: 'top_loin' }, { name: 'Strip steak' }, { name: 'T-bone steak' }, { name: 'Porterhouse steak' }] },
  { id: 'sirloin', name: 'Sirloin', pts: '380,70 452,70 450,160 378,160', cuts: [{ name: 'Top sirloin steak' }, { name: 'Tri-tip roast', cut: 'tri_tip' }] },
  { id: 'round', name: 'Round', pts: '452,70 525,72 562,105 568,170 552,215 540,290 478,290 462,215 446,210 450,160', cuts: [{ name: 'Top round roast' }, { name: 'Bottom round roast' }, { name: 'Eye of round roast' }], at: [512, 190] },
  { id: 'brisket', name: 'Brisket', pts: '130,160 205,160 200,215 150,215 130,200', cuts: [{ name: 'Brisket' }] },
  { id: 'shank', name: 'Shank', pts: '150,215 200,215 196,290 156,290', cuts: [{ name: 'Fore shank' }], at: [176, 258] },
  { id: 'plate', name: 'Plate', pts: '205,160 316,160 312,215 200,215', cuts: [{ name: 'Skirt steak' }, { name: 'Short ribs' }] },
  { id: 'flank', name: 'Flank', pts: '316,160 450,160 446,210 312,215', cuts: [{ name: 'Flank steak' }] },
];
const cap = s => s.charAt(0).toUpperCase() + s.slice(1);
const centre = r => r.at || r.pts.split(' ').map(p => p.split(',').map(Number)).reduce((a, [x, y], _, l) => [a[0] + x / l.length, a[1] + y / l.length], [0, 0]).map(Math.round);

let profiles = [], times = {}, open = null, pinned = null;   // open: the section shown; pinned: opened by click, tap or key
const byCut = c => profiles.filter(p => p.cut === c);
const section = id => BEEF.find(r => r.id === id);

function profileHtml(p) {
  const t = times[p.id];
  const safe = p.safe_temp_f != null ? `<p>Safe at ${p.safe_temp_f}°F in ${esc(p.safe_spot)}.</p>` : '';
  return `<div class="prof" data-profile="${esc(p.id)}"><span class="nm">${esc(p.name)}</span>` +
    `<p>Pull at ${p.pull_temp_f}°F.${t ? ` About ${durHM(t)} to the pull.` : ''}</p>${safe}<p>${esc(p.description)}</p>` +
    `<a href="${esc(withKey('setup.html?profile=' + encodeURIComponent(p.id)))}">Plan this cut</a></div>`;
}
function cutHtml(c) {
  const ps = c.cut ? byCut(c.cut) : [];
  return `<li data-cut="${esc(c.name)}"><b>${esc(c.name)}</b>` +
    (ps.length ? ps.map(profileHtml).join('') : '<div class="none">No profile in the app yet.</div>') + '</li>';
}
function drawCard() {
  const r = open && section(open), el = $('card');
  el.dataset.open = open || '';
  el.innerHTML = r ? `<h2>${esc(r.name)}</h2><ul>${r.cuts.map(cutHtml).join('')}</ul>`
    : '<p class="hint">Pick a section to see its cuts.</p>';
  document.querySelectorAll('#chart .reg').forEach(g => { g.classList.toggle('on', g.dataset.id === open); g.setAttribute('aria-expanded', String(g.dataset.id === pinned)); });
}
function show(id, pin) { open = id; if (pin) pinned = id; drawCard(); }
function close() { const had = pinned; open = pinned = null; drawCard(); if (had) document.querySelector(`#chart .reg[data-id="${had}"]`)?.focus(); }

function drawChart() {
  $('regions').innerHTML =
    '<path class="body" d="M130,92 Q92,96 52,138 Q36,160 52,176 Q92,174 130,160"/><circle cx="84" cy="130" r="3" fill="currentColor" class="body"/><path class="body" d="M568,110 Q588,120 590,160"/>' +
    BEEF.map(r => { const [x, y] = centre(r); const has = r.cuts.some(c => c.cut && byCut(c.cut).length);
      return `<g class="reg${has ? ' has' : ''}" data-id="${r.id}" role="button" tabindex="0" aria-expanded="false" aria-label="${esc(r.name)}${has ? ', has profiles' : ''}">` +
        `<path d="M${r.pts.replace(/ /g, ' L')}Z"/><text x="${x}" y="${y + 6}">${esc(r.label || r.name)}</text></g>`; }).join('');
  for (const g of document.querySelectorAll('#chart .reg')) {
    const id = g.dataset.id;
    g.addEventListener('pointerenter', e => { if (e.pointerType === 'mouse' && !pinned) show(id, false); });
    g.addEventListener('pointerleave', e => { if (e.pointerType === 'mouse' && !pinned) { open = null; drawCard(); } });
    g.addEventListener('click', () => (pinned === id ? close() : show(id, true)));
    g.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pinned === id ? close() : show(id, true); } });
  }
}
function drawList() {
  $('list').innerHTML = '<h2>Cuts by section</h2>' + BEEF.map(r => `<section data-id="${r.id}"><h3><button type="button" data-id="${r.id}">${esc(r.name)}</button></h3><ul>` +
    r.cuts.map(c => `<li data-cut="${esc(c.name)}">${esc(c.name)}${c.cut && byCut(c.cut).length ? ' <small>(has a profile)</small>' : ''}</li>`).join('') + '</ul></section>').join('');
  for (const b of document.querySelectorAll('#list button')) b.addEventListener('click', () => show(b.dataset.id, true));
}
function drawOther() {
  const placed = new Set(BEEF.flatMap(r => r.cuts.map(c => c.cut).filter(Boolean)));
  const rest = [...new Map(profiles.filter(p => !placed.has(p.cut)).map(p => [p.cut, cap(p.cut_name)]))];
  $('otherList').innerHTML = rest.map(([c, n]) => `<li data-cut-id="${esc(c)}">${esc(n)}</li>`).join('');
  $('other').hidden = !rest.length;
}

// The typical time to the pull is the planner's, for the profile's example size. The fixture holds one preview, so there it is left out.
async function loadTimes() {
  if (FIXTURE) return;
  const placed = new Set(BEEF.flatMap(r => r.cuts.map(c => c.cut).filter(Boolean)));
  await Promise.allSettled(profiles.filter(p => placed.has(p.cut)).map(async p => {
    const [weight_lb, length_in, girth_in] = p.example;
    times[p.id] = (await planPreview({ weight_lb, length_in, girth_in, profile: p.id })).prior_minutes.p50;
  }));
  drawCard();
}

document.addEventListener('keydown', e => { if (e.key === 'Escape' && (open || pinned)) close(); });
addEventListener('pointerdown', e => { if (pinned && !e.target.closest('#chart, #card, #list')) close(); });
(async () => {
  try { profiles = (await getProfiles()).profiles; }
  catch (e) { console.warn(e); $('msg').textContent = 'Could not load the cook profiles. Check that the server is running, then reload this page.'; }
  drawChart(); drawList(); drawOther(); drawCard();
  document.body.dataset.ready = '1';
  loadTimes();
})();
