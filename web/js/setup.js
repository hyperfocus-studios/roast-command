// Setup page: new-cook form, live plan preview (GET /api/plan_preview), start / resume.
import { loadFailed as couldNotLoad } from './words.js';
import { store, KEY, FIXTURE, getOverview } from './state.js';
import { startCook, resumeCook, planPreview, getProfiles, getCookers, addCooker, cookerError, getPastCooks, dataFolder } from './commands.js';
import { MIN, T, $, esc, ampm, durHM, nextClock, isoLocal, withKey, postPullMin, hasSear, cookLabel, noteList } from './util.js';
import { prefs, save } from './prefs.js';
import { mountSimulations } from './simulations.js';
import { choice } from './choice.js';
import { mountSystemsCheck } from './systems-check.js';

// Example measurements, replaced by the chosen cut's until the cook enters their own. The method fields (METHOD) are filled in from the chosen cook profile.
const st = { weight: 9.6, ribs: 4, length: 9.5, girth: 23, start: 38, quality: 'unstated' };   // quality: what the cook says about the cut; saved with the roast, never sent to the planner
const METHOD = { bone: 'bone_in', pull: 'pull_temp_f', cold: 'cold_start', oven: 'low_oven_f', rest: 'rest_min', uncovered: 'rest_uncovered', searF: 'sear_oven_f', pre: 'sear_preheat_min', sear: 'sear_min', buffer: 'buffer_min', conv: 'convection' };
const SIZE = ['weight', 'length', 'girth'], typed = new Set();   // typed: measurements the cook has entered
const NUM = ['weight', 'length', 'girth', 'start', 'oven', 'rest', 'searF', 'pre', 'sear', 'buffer'];
// Each number box but the weight, in words. While one on the page is empty or holds no number its st is null: no plan is shown and
// Start waits, so no earlier value stands in for it (#663). It can be a number half typed, so the page asks for it only after a pause.
const WORDS = { length: 'length', girth: 'girth', start: 'starting core temperature', oven: 'oven set point', rest: 'rest time', searF: 'sear oven temperature', pre: 'sear preheat time', sear: 'sear time', buffer: 'buffer before dinner' };
const SEAR = ['searF', 'pre', 'sear'], ASK_AFTER_MS = 1000;   // SEAR: hidden for a cut with no sear, where they hold nothing up
const missing = () => (prof ? Object.keys(WORDS).filter(k => !Number.isFinite(st[k]) && !(SEAR.includes(k) && !hasSear(prof))) : []);
let typing = '', askTimer = 0;   // typing: the box the page waits to ask for
// Show what is missing, if anything. Then no plan stays, and none on its way comes back.
function ask() { clearTimeout(askTimer); typing = ''; if (!ready()) { seq++; lastPreview = null; } render(lastPreview, true); gate(); }
NUM.forEach(k => { $(k).value = st[k] ?? ''; if (k !== 'weight') {
  $(k).addEventListener('input', () => {
    const asked = st[k] == null && typing !== k;
    st[k] = $(k).value === '' ? null : Number($(k).value);
    if (st[k] == null && SIZE.includes(k)) typed.delete(k); else typed.add(k);   // an emptied measurement: another cut fills in its example again
    if (!missing().includes(k)) { changed(); return; }
    if (asked) return;
    simulations.reset(); clearTimeout(timer); seq++; waitForCheck();   // the old plan stays, dimmed, until the page asks
    clearTimeout(askTimer); typing = k; askTimer = setTimeout(ask, ASK_AFTER_MS);
    document.querySelector('.big').style.opacity = .6; gate();
  });
  $(k).addEventListener('blur', () => { if (typing === k) ask(); });
} });
// Weight: decimal pounds in one box, or pounds and ounces in two (the toggle, saved with the settings of this browser).
// st.weight is always pounds. Until the boxes hold a weight the server takes (limits.ROAST_LIMITS) it is null: no plan
// is shown and Start waits, so no earlier weight stands in for it.
const WEIGHT_LB = [0.5, 60], weightOk = () => st.weight != null, to = (v, d) => Number(v.toFixed(d));
const lbOz = lb => { const oz = to(lb * 16, 1), whole = Math.floor(oz / 16); return [whole, to(oz - whole * 16, 1)]; };
const lbOzText = (lb, oz) => [[lb, 'lb'], [oz, 'oz']].filter(([v]) => Number(v)).map(([v, u]) => `${v} ${u}`).join(' ');
let unit = prefs.weightUnit, entered = { lb: String(st.weight), oz: '', unit: 'lb' };   // entered: what was typed, and with which unit chosen
const weightText = () => (weightOk() ? lbOzText($('weight').value, $('weightOz').value) : '-- lb');
function readWeight() {
  const els = unit === 'lb_oz' ? [$('weight'), $('weightOz')] : [$('weight')], [lb, oz = 0] = els.map(el => Number(el.value));
  const total = oz ? to(lb + oz / 16, 2) : lb, blank = els.every(el => el.value === '' && !el.validity.badInput);
  const ok = els.every(el => !el.validity.badInput) && lb >= 0 && oz >= 0 && total >= WEIGHT_LB[0] && total <= WEIGHT_LB[1];
  entered = { lb: $('weight').value, oz: $('weightOz').value, unit };
  st.weight = ok ? total : null;
  if (blank) typed.delete('weight'); else typed.add('weight');   // empty: another cut fills in its example again
  changed();
}
// The weight in the chosen unit. Going back to the unit it was typed in shows what was typed, so switching never drifts.
function showWeight() {
  const split = unit === 'lb_oz';
  [$('weight').value, $('weightOz').value] = unit === entered.unit ? [entered.lb, entered.oz] : split ? lbOz(st.weight) : [st.weight, ''];
  document.querySelectorAll('[data-oz]').forEach(el => { el.hidden = !split; });
  choice($('weightUnit'), b => b.dataset.u === unit);
}
function followUnit() {
  if (prefs.weightUnit === unit) return;
  unit = prefs.weightUnit;
  if (weightOk()) { showWeight(); render(lastPreview, false); gate(); return; }
  entered = { lb: entered.lb, oz: '', unit }; showWeight(); readWeight();   // nothing to convert: keep the pounds box as it is
}
function weightWords() {
  const [lb, oz] = weightOk() ? lbOz(st.weight) : [];
  $('weightHint').textContent = !weightOk() ? `Enter a weight from ${WEIGHT_LB.join(' to ')} lb` : !oz ? '' : unit === 'lb_oz' ? `= ${st.weight} lb` : `= ${lbOzText(lb, oz)}`;
  ['weight', 'weightOz'].forEach(id => $(id).setAttribute('aria-invalid', !weightOk()));
}
[['weight', 'weightOz'], ['weightOz', 'weight']].forEach(([id, other]) => $(id).addEventListener('input', () => {
  if (!typed.has('weight')) $(other).value = '';   // the other box still holds the example's part: don't mix it with the cook's
  readWeight();
}));
$('weightUnit').addEventListener('click', e => { const b = e.target.closest('button'); if (b) { prefs.weightUnit = b.dataset.u; save(); } });
window.addEventListener('rc-prefs', followUnit);   // the toggle, the settings, or another tab
showWeight();
$('dinner').addEventListener('input', changed);
// button groups: the element id is also the st key
const press = id => choice($(id), b => parseFloat(b.dataset.v) === st[id]);
const fillSeg = (id, opts, unit = '') => { $(id).innerHTML = opts.map(v => `<button type="button" data-v="${esc(v)}">${esc(v)}${unit}</button>`).join(''); };
fillSeg('ribs', [2, 3, 4, 5, 6, 7]);
['ribs', 'bone', 'cold', 'uncovered', 'conv'].forEach(press);   // roles and a tab stop now, with or without the cook profiles
['ribs', 'bone', 'conv', 'cold', 'uncovered'].forEach(id => $(id).addEventListener('click', e => {
  const b = e.target.closest('button'); if (!b) return;
  st[id] = parseFloat(b.dataset.v); press(id);
  if (id === 'ribs' && prof) { typed.add('ribs'); fillLength(prof); }
  changed();
}));

// Cut quality is the cook's own word about the roast. It is saved with the cook and kept out of the preview and the plan.
const pressQuality = () => choice($('quality'), b => b.dataset.v === st.quality);
pressQuality();
$('quality').addEventListener('click', e => { const b = e.target.closest('button'); if (b) { st.quality = b.dataset.v; pressQuality(); } });

// ---------------------------------------------------------------- cook profiles
let profiles = [], prof = null, loading = false, loadFailed = false;  // prof: the chosen profile, null until loaded
const doneness = () => ((prof ? prof.pull_options : []).find(o => o[0] === st.pull) || [])[1] || '';
// Pull temperature: a preset, or Custom with a number field (#125). Until the field holds a whole number within its
// min and max (limits.PULL_TEMP_F) st.pull is null: no plan is shown and Start waits, so no other value stands in for it.
let custom = false;
// Or plan from a serving temperature (#357), for a cut that can have one: the server works out the pull. st.serve is null
// until the field holds a whole number within its limits; the lowest is the cut's safe temperature.
let serving = false;
const pullOk = () => !prof || (serving ? st.serve : st.pull) != null;
const serveRange = () => `a whole number from ${$('serveIn').min} to ${$('serveIn').max} °F`;
function showBy() {
  $('byFld').hidden = !(prof && prof.serve_rise_share != null);
  $('serveFld').hidden = !serving; $('pullFld').hidden = serving;
  $('by').querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', (b.dataset.v === 'serve') === serving));
}
$('by').addEventListener('click', e => {
  const b = e.target.closest('button'); if (!b || (b.dataset.v === 'serve') === serving) return;
  serving = !serving; showBy(); changed();
  if (serving) $('serveIn').focus();
});
function readServe() {
  const el = $('serveIn'), v = Number(el.value);
  st.serve = el.value !== '' && Number.isInteger(v) && v >= Number(el.min) && v <= Number(el.max) ? v : null;
}
$('serveIn').addEventListener('input', () => { readServe(); changed(); });
// The pull the server worked out for the serving temperature on the page, or null.
const servePull = pv => (pv && pv.pullKey === pullKey() && pv.pull_temp_f != null ? Math.round(pv.pull_temp_f) : null);
// The pull temperature in words, for the plan texts.
const pullText = pv => (!serving ? `${st.pull}°F` : servePull(pv) != null ? `${servePull(pv)}°F` : 'the pull temperature');
function serveWords(pv) {
  const el = $('serveIn'), safe = prof && prof.safe_temp_f, bad = st.serve == null && (el.value !== '' || el.validity.badInput);
  const pull = servePull(pv), warn = bad ? [`Enter ${serveRange()}.${safe && Number(el.value) < safe ? ` This cut must reach ${safe}°F.` : ''}`] : pull != null ? noteList(pv.notes).map(n => n.text) : [];
  if (st.serve != null && st.oven != null && st.serve >= st.oven) warn.push(`The oven is set to ${st.oven}°F, so the center can't reach ${st.serve}°F.`);
  el.setAttribute('aria-invalid', bad);
  $('serveHint').textContent = bad ? '' : st.serve == null ? `Enter ${serveRange()}.`
    : pull == null ? (offline ? 'The planner did not answer, so the pull temperature is not known yet.' : 'Working out the pull…')
    : `Pull at ${pull}°F, serve at ${st.serve}°F after the rest${st.sear > 0 ? ' and the sear' : ''}. The app updates the pull during the cook.${safe ? ' Go by the probe.' : ''}`;
  if ($('serveWarn').textContent !== warn.join(' ')) $('serveWarn').textContent = warn.join(' ');
}
const PULL_RANGE = `a whole number from ${$('pullIn').min} to ${$('pullIn').max} °F`;
function showPull() {
  $('pullCustom').hidden = !custom;
  $('pull').querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', custom ? b.dataset.v === 'custom' : Number(b.dataset.v) === st.pull));
}
$('pull').addEventListener('click', e => {
  const b = e.target.closest('button'); if (!b) return;
  if (b.dataset.v !== 'custom') { custom = false; $('pullIn').value = ''; st.pull = Number(b.dataset.v); }
  else if (!custom) { custom = true; st.pull = null; }
  showPull(); changed();
  if (custom) $('pullIn').focus();
});
$('pullIn').addEventListener('input', () => {
  const el = $('pullIn'), v = Number(el.value);
  st.pull = el.value !== '' && Number.isInteger(v) && v >= Number(el.min) && v <= Number(el.max) ? v : null;
  changed();
});
// The words under the pull temperature. A custom value never borrows a nearby preset's doneness: it could make an
// unsafe pull look fine. The NOT SAFE warning is the server's, shown only for the pull and profile it was made for.
function pullWords(pv) {
  const el = $('pullIn'), safe = prof && prof.safe_temp_f, bad = custom && st.pull == null && (el.value !== '' || el.validity.badInput);
  const checked = pv && pv.pullKey === pullKey() ? pv.notes : null, warn = bad ? [`Enter ${PULL_RANGE}.`] : noteList(checked).map(n => n.text);
  if (custom && st.pull != null && st.oven != null && st.pull >= st.oven) warn.push(`The oven is set to ${st.oven}°F, so the center can't reach ${st.pull}°F.`);
  let hint = doneness();
  if (custom && st.pull == null) hint = bad ? '' : `Enter ${PULL_RANGE}.`;
  else if (custom && !hint) hint = 'Custom temperature: no doneness note.' + (safe ? ` Check for ${safe}°F before carving.` : '')
    + (checking() ? ' Checking this pull…' : safe && (offline || gaveUp) && !checked ? ' The planner did not answer, so this pull has not been checked against that.' : '');
  el.setAttribute('aria-invalid', bad);
  $('pullHint').textContent = hint;
  if ($('pullWarn').textContent !== warn.join(' ')) $('pullWarn').textContent = warn.join(' ');
}
const pullKey = () => `${prof && prof.id} ${serving ? 'serve ' + st.serve : st.pull}`;
// For a cut with a safe temperature, Start waits for the server's check of a custom pull, so a NOT SAFE warning is on
// the page first. It never waits on the result: an unsafe pull warns only, and a check that fails or takes too long lets go.
const CHECK_WAIT_MS = 10000;
let gaveUp = false, checkTimer = 0;
const checking = () => !!(custom && !serving && weightOk() && !missing().length && prof && prof.safe_temp_f && st.pull != null && !gaveUp && !(lastPreview && lastPreview.pullKey === pullKey()));
function waitForCheck() {
  clearTimeout(checkTimer); gaveUp = false;
  if (checking()) checkTimer = setTimeout(() => { gaveUp = true; render(lastPreview, true); gate(); }, CHECK_WAIT_MS);
}
const restStyle = () => (st.uncovered ? 'uncovered' : 'tented');
// Fill in the method from a cook profile, or from a past cook's `setup`: both use the same field names.
function useMethod(from) {
  for (const [k, f] of Object.entries(METHOD)) { st[k] = Number(from[f]); if (NUM.includes(k)) $(k).value = st[k]; else if (k !== 'pull') press(k); }
  custom = !prof.pull_options.some(o => o[0] === st.pull);
  if (custom) st.pull = Math.round(st.pull);   // the box takes whole degrees
  $('pullIn').value = custom ? st.pull : '';
  showPull();
}
// The length, until the cook types one: from the ribs they chose, on a cut that has them, else the cut's example. An emptied box is filled again.
function fillLength(p) {
  if ($('length').value === '') typed.delete('length');
  if (typed.has('length')) return;
  st.length = p.has_ribs && typed.has('ribs') ? Math.round(st.ribs * 2.25 * 2 + 2) / 2 : p.example[1];
  $('length').value = st.length;
}
function useProfile(p) {
  prof = p;
  fillSeg('pull', p.pull_options.map(o => o[0]), '°');
  $('pull').insertAdjacentHTML('beforeend', '<button type="button" data-v="custom">Custom</button>');
  serving = false; st.serve = null; $('serveIn').value = ''; $('serveIn').min = Math.max(90, Math.ceil(p.safe_temp_f || 0)); showBy();
  useMethod(p);   // a custom pull belongs to the cut it was typed for: this clears it
  SIZE.forEach((k, i) => { if (k === 'length') fillLength(p); else if (!typed.has(k)) { st[k] = p.example[i]; if (k === 'weight') { entered = { lb: String(st.weight), oz: '', unit: 'lb' }; showWeight(); } else $(k).value = st[k]; } });
  $('probeHint').textContent = `Insert it ${p.probe_hint}.`;
  $('ovenLabel').textContent = hasSear(p) ? 'Low oven set point' : 'Oven set point';
  document.querySelectorAll('[data-sear]').forEach(el => el.toggleAttribute('hidden', !hasSear(p)));
  $('lengthHint').textContent = p.length_hint ? `: ${p.length_hint}` : '';
  $('girthHint').textContent = p.girth_hint ? `Measure ${p.girth_hint}. ` : '';
  $('profile').value = p.id; $('profileHint').textContent = p.description;
  $('oven').min = p.oven_min_f; $('oven').max = p.oven_max_f;
  $('ovenHint').textContent = `Planner range: ${p.oven_min_f}–${p.oven_max_f}°F`;
  document.querySelectorAll('[data-ribs]').forEach(el => el.toggleAttribute('hidden', !p.has_ribs));
  document.querySelectorAll('[data-noribs]').forEach(el => el.toggleAttribute('hidden', p.has_ribs));
  showCopy();
}
$('profile').addEventListener('change', () => { const p = profiles.find(x => x.id === $('profile').value); if (p) { wanted = null; copyNote = ''; useProfile(p); changed(); } });

// ---------------------------------------------------------------- copy a past cook's settings
// Lists the past cooks of the chosen profile that were pulled (`setup` in GET /api/cooks). Only the method is copied:
// the measurements, starting temperature, dinner time and probes belong to the new roast. ?from=<cook id> (the debrief's
// "Cook this again") picks one as the page opens, and Start waits for it so the cook can't start with other settings.
let past = null, wanted = new URLSearchParams(location.search).get('from');   // past: null until loaded
let copyNote = wanted ? 'Loading the settings of that cook…' : '';   // shown while no cook is copied; stays through a profile load
const copyable = () => (past || []).filter(c => c.setup && prof && c.setup.profile === prof.id);
const pastName = c => {
  const d = c.start || c.created;
  return [c.label, d && new Date(d).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' }), `${c.weight_lb} lb`].filter(Boolean).join(', ');
};
function showCopy(id = '') {
  const list = copyable(), c = list.find(x => x.id === id);
  $('copyFrom').innerHTML = `<option value="">${list.length ? 'None: use the cook profile' : 'No past cooks'}</option>` + list.map(x => `<option value="${esc(x.id)}">${esc(pastName(x))}</option>`).join('');
  $('copyFrom').value = c ? id : ''; $('copyFrom').disabled = !list.length;
  $('copyFld').hidden = !list.length && !copyNote;
  const steps = c ? c.setup.oven_changes_f.map(f => `${Math.round(f)}°F`) : [];
  $('copyHint').innerHTML = !c ? esc(copyNote) : `Copied the ${c.setup.serve_temp_f != null ? 'serving' : 'pull'} temperature, oven, convection, rest` + (hasSear(prof) ? ', sear' : '') + ' and buffer. Enter the measurements and dinner time for this roast.'
    + (prof.has_ribs ? ` Bone is set to ${c.setup.bone_in ? 'bone-in' : 'boneless'}, as in that cook. Change it if this roast is different.` : '')
    + (steps.length ? ` During that cook the oven was changed from ${Math.round(c.setup.low_oven_f)}°F to ${esc(steps.join(', then '))}. Changes are not copied.` : '')
    + ` <a href="${esc(withKey('debrief.html?cook=' + encodeURIComponent(c.id)))}" target="_blank" rel="noopener">See that cook (opens in a new tab)</a>`;
}
function copyCook(c) {
  copyNote = '';
  useProfile(profiles.find(p => p.id === c.setup.profile));
  useMethod(c.setup);
  // Planned from a serving temperature: so is the new cook, and it gets its own pull. The value is read from the box like a typed one.
  if (c.setup.serve_temp_f != null) { serving = true; $('serveIn').value = Math.round(c.setup.serve_temp_f); readServe(); showBy(); }
  showCopy(c.id); changed();
}
$('copyFrom').addEventListener('change', () => {
  const c = copyable().find(x => x.id === $('copyFrom').value);
  if (c) copyCook(c); else { useProfile(prof); changed(); }
});
function copyWanted() {
  if (!wanted || !past || !prof) return;
  const c = past.find(x => x.id === wanted && x.setup && profiles.some(p => p.id === x.setup.profile));
  wanted = null;
  if (c) copyCook(c); else { copyNote = 'Settings not copied: that cook has none to copy, or could not be found. These are the cook profile\'s settings.'; showCopy(); gate(); }
}
async function loadPast() {
  try { past = await getPastCooks(wanted ? CHECK_WAIT_MS : 0); }   // Start is waiting only when a cook was asked for
  catch (e) { console.warn(e); past = []; copyNote = couldNotLoad('your past cooks') + (wanted ? ' No settings were copied.' : ''); wanted = null; }
  if (wanted) copyWanted(); else showCopy($('copyFrom').value);
  showDataFolder();
  gate();
}
// Where the cooks are kept (#591): the full path under the heading, and a note, not a block, when the folder is new.
function showDataFolder() {
  const d = dataFolder;
  $('dataFolder').hidden = !d;
  $('dataNew').hidden = !(d && d.new);
  if (!d) return;
  $('dataPath').textContent = d.path;
  const where = d.container ? 'the data volume' : d.path;
  $('dataNew').textContent = `No earlier cooks, awards, or saved ovens were found in ${where}. If you expected them, ` +
    (d.container ? 'check that this container uses the same data volume as before (--data /data/cooks).'
      : 'you may be running a different copy of the app, or one with a different --data folder.');
}
async function loadProfiles() {
  if (loading || prof) return;
  loading = true;
  try {
    const c = await getProfiles();
    profiles = c.profiles;
    $('profile').innerHTML = profiles.map(p => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join('');
    const asked = new URLSearchParams(location.search).get('profile');   // "Plan this cut" on the Cuts page (#577)
    useProfile(profiles.find(p => p.id === asked) || profiles.find(p => p.id === c.default) || profiles[0]);
    $('profile').disabled = false;
    if (loadFailed) { loadFailed = false; msg(''); }
    render(null); fetchPreview(); copyWanted();
  } catch (e) {
    console.error(e); prof = null; loadFailed = true;
    $('profile').innerHTML = '<option>Not available</option>';
    msg(couldNotLoad('the cook profiles'), true);
  }
  loading = false;
  gate();
}

// dinner "HH:MM" -> ms (today, or tomorrow if already past), from the server clock when known
function dinnerMs() {
  const v = $('dinner').value; if (!v) return null;
  return nextClock(v, store.view.state ? store.view.now() : Date.now());
}
// rough stand-in when the planner endpoint is unreachable (fixture / static hosting)
function localPreview(din) {
  const R = st.girth / (2 * Math.PI), to = serving ? st.serve : st.pull;   // a serving temperature: a little long, as the pull comes first
  const est = oven => { const p50 = 41 * R * R * Math.log((oven - st.start) / Math.max(1, oven - to)) * (st.conv ? 0.85 : 1) * (st.bone ? 1 : 0.93) + (st.cold ? 15 : 0); return [p50 * 0.88, p50, p50 * 1.15]; };
  const tgt = din != null ? din - (postPullMin(body().plan) + st.buffer) * MIN : null;
  const row = oven => { const [p10, p50, p90] = est(oven); return { oven_f: oven, p10, p50, p90, put_in_by: tgt != null ? new Date(tgt - (p50 + 0.5 * (p90 - p50)) * MIN).toISOString() : null }; };
  const main = row(st.oven);
  const table = []; for (let o = prof.oven_min_f; o <= prof.oven_max_f; o += 10) table.push(row(o));
  return { prior_minutes: { p10: main.p10, p50: main.p50, p90: main.p90 }, put_in_by: main.put_in_by, table };
}

let timer = 0, seq = 0;
function changed() {
  simulations.reset();
  clearTimeout(timer);
  if (ready()) timer = setTimeout(fetchPreview, 350);
  waitForCheck();
  ask();
}
// The boxes a plan needs all hold a value.
const ready = () => pullOk() && weightOk() && !missing().length;
let lastPreview = null, offline = false;
async function fetchPreview() {
  if (!prof || !ready()) return;
  const my = ++seq, din = dinnerMs(), key = pullKey();
  const b = body();  // same fields as Start cook, so the estimate is for the cook you'd get
  const { cut_quality, ...measured } = b.roast;   // the cook's word about the cut is saved with the cook, never sent to the planner
  const params = { ...measured, ...b.plan, cookers: null, dinner_time: din != null ? isoLocal(din) : '' };
  let pv;
  try { if (FIXTURE) throw new Error('fixture'); pv = await planPreview(params); offline = false; }
  catch (e) { pv = localPreview(din); offline = true; }
  if (my !== seq) return;
  pv.pullKey = key; pv.dinner = din; lastPreview = pv; render(pv, false); gate();
}

// Girth check (#122). A roast of the same shape as the cut's example has a girth proportional to
// sqrt(weight / length), so the example scaled to this weight and length is what the tape should read.
// For top loin and the pork cuts the example agrees with the 3D model's outline within 4%; for prime rib
// and chicken the example follows how those are taped. Off by more than GIRTH_TOL: probably a tape over
// bone tips, or a typo in one of the three. It is a warning only; the cook can still start.
const GIRTH_TOL = 0.15;
function expectedGirth() {
  if (!prof || !prof.example || !(st.weight > 0 && st.length > 0)) return null;
  const [w0, l0, g0] = prof.example;
  return g0 * Math.sqrt((st.weight / st.length) / (w0 / l0));
}
function checkGirth() {
  const g = expectedGirth(), el = $('girthWarn');
  // only once the cook has typed a girth: the box comes last, so earlier it still holds the example
  const off = g != null && st.girth != null && typed.has('girth') && Math.abs(st.girth / g - 1) > GIRTH_TOL;
  el.hidden = !off;
  if (!off) { el.textContent = ''; return; }
  const usual = `Estimated girth: ${g.toFixed(1)} in.`;
  el.textContent = st.girth > g && prof.bone_in
    ? `Measure around the meat only, not over bone ends. Check the weight and length. ${usual}`
    : `Check the girth, weight, and length. ${usual}`;
}

// Dinner too soon (#587). The same plan shifts minute for minute with dinner, so the shortfall is also how much later
// dinner has to be. Two cases: every put-in time is already past at every set point ("too soon"), or only the 30 min
// preheat before it does not fit, which matters only if the oven is not hot yet (said as a condition).
// Only for the preview of the dinner time now in the box: after an edit its numbers belong to the old time.
const FIVE = 5 * MIN, minsWords = m => m < 90 ? `${m} min` : durHM(m);
function dinnerWarn(pv, din, stale) {
  const el = $('dinnerWarn'), now = store.view.state ? store.view.now() : Date.now();
  const rows = [...(pv?.table || []), { oven_f: st.oven, put_in_by: pv?.put_in_by }].filter(r => r.put_in_by);
  let text = '';
  if (!stale && pv && din != null && pv.dinner === din && rows.length) {
    const lead = (st.cold ? 0 : 30) * MIN, best = rows.reduce((a, r) => T(r.put_in_by) > T(a.put_in_by) ? r : a);
    const put = T(best.put_in_by), shift = ms => Math.ceil(Math.ceil((din + ms) / FIVE) * FIVE);   // up to the next 5 min, the box's step
    if (put < now) {
      const short = Math.ceil((now - put + lead) / MIN);
      text = `Dinner at ${ampm(din)} is too soon at any set point: ${minsWords(short)} short. Earliest dinner that works: ${ampm(shift(short * MIN))} at ${best.oven_f}°F.`;
    } else if (put - lead < now) {
      text = `If the oven is not hot yet, earliest dinner is ${ampm(shift(now - put + lead))} at ${best.oven_f}°F.`;
    }
  }
  el.hidden = !text;
  el.textContent = text;
}
function render(pv, stale) {
  const none = missing();
  if (none.length) pv = null;
  dinnerWarn(pv, dinnerMs(), stale);
  weightWords();
  if (serving) serveWords(pv); else pullWords(pv);
  checkGirth();
  $('restLabel').textContent = prof ? `Rest (${restStyle()})` : 'Rest';
  drawPic();
  Object.keys(WORDS).forEach(k => $(k).setAttribute('aria-invalid', none.includes(k)));
  if (prof && !pv) {   // a value is missing, or its plan is still on the way
    document.querySelector('.big').style.opacity = 1;
    $('ans').textContent = '--'; $('ansP').textContent = !weightOk() ? 'Enter the weight to see the plan.' : none.length ? `Enter the ${WORDS[none[0]]} to see the plan.` : pullOk() ? '' : `Enter a ${serving ? 'serving' : 'pull'} temperature to see the plan.`;
    ['stats', 'range', 'rl', 'tbl', 'rangeNote', 'sched'].forEach(id => { $(id).innerHTML = ''; });
  }
  if (!pv || !prof) return;
  $('offline').hidden = !offline;
  document.querySelector('.big').style.opacity = stale ? .6 : 1;
  const din = dinnerMs();
  const { p10, p50, p90 } = pv.prior_minutes || {};
  const put = T(pv.put_in_by);
  const latest = din != null ? din - postPullMin(body().plan) * MIN : null;
  const seared = st.sear > 0, roast = seared ? 'low roast' : 'roast';
  const how = st.cold ? 'Put the roast in the cold oven, then turn it on.' : 'Put the roast in the preheated oven.'
  if (put != null) {
    $('ans').innerHTML = `${ampm(put)} <span>at ${st.oven}°F</span>`;
    $('ansP').textContent = how;
  } else {
    $('ans').innerHTML = `${durHM(p50)} <span>at ${st.oven}°F</span>`;
    $('ansP').innerHTML = `Expected ${roast} <b>${durHM(p50)}</b> to ${pullText(pv)}. Set a dinner time to get a put-in time.`;
  }
  $('stats').innerHTML = `<div>${seared ? 'Low roast' : 'Roast'}<b>${durHM(p50)}</b></div><div>Latest pull<b>${latest != null ? ampm(latest) : '--'}</b></div><div>80% range<b>${durHM(p10).replace(/m$/, '')}–${durHM(p90)}</b></div>`;
  const base = put ?? Date.now();
  if (p10 != null) {
    const a = base + p10 * MIN - 20 * MIN, b = Math.max(base + p90 * MIN, latest ?? 0) + 20 * MIN, x = v => ((v - a) / (b - a) * 100).toFixed(1) + '%';
    $('range').innerHTML = `<div class="track"></div><div class="band" style="left:${x(base + p10 * MIN)};width:calc(${x(base + p90 * MIN)} - ${x(base + p10 * MIN)})"></div><div class="med" style="left:${x(base + p50 * MIN)}"></div>` + (latest != null ? `<div class="med" style="left:${x(latest)};background:var(--warn)"></div>` : '');
    $('rl').innerHTML = `<span>Pull likely ${ampm(base + p10 * MIN)} – ${ampm(base + p90 * MIN)} (80%)</span>` + (latest != null ? `<span style="color:var(--warn)">| latest ${ampm(latest)}</span>` : '');
  }
  $('tbl').innerHTML = (pv.table || []).map(r => `<tr data-o="${r.oven_f}" class="${r.oven_f === st.oven ? 'sel' : ''}"><td>${r.oven_f}°F</td><td>${durHM(r.p50)}</td><td>${durHM(r.p10)}–${durHM(r.p90)}</td><td>${r.put_in_by ? ampm(T(r.put_in_by)) : '--'}</td></tr>`).join('');
  $('rangeNote').textContent = offline ? '' : put != null ? "The 80% range assumes you follow the app's oven advice during the cook."
    : 'The 80% range assumes the oven stays at one temperature. Set a dinner time to include oven advice.';
  if (put != null) {
    const pull = put + p50 * MIN;
    const rows = [['key', put, seared ? 'Roast goes in' : 'Into the oven', st.cold ? `Probes in, roast into the cold oven, turn it on to ${st.oven}°F` : `Oven at ${st.oven}°F, oven probe clipped at roast height, meat probe ${esc(prof.probe_hint)}${prof.probe2_hint ? `; second probe ${esc(prof.probe2_hint)}` : ''}`],
      ['key', pull, 'Planned pull', `Core reaches ${pullText(pv)}${!serving && doneness() ? ` · ${esc(doneness())}` : ''}`]];
    if (latest != null) rows.push(['dl', latest, 'Latest pull for on-time dinner', '']);
    rows.push(['', pull, `Rest, ${restStyle()}`, `${st.rest} min in a warm spot. Leave meat probe in.`]);
    if (seared) rows.push(['', pull, 'Sear preheat', `Oven to ${st.searF}°F · planned ${st.pre} min`],
      ['', pull + Math.max(st.rest, st.pre) * MIN, 'Sear', `${st.sear} min at ${st.searF}°F for the crust`]);
    if (!seared || prof.safe_temp_f) rows.push(['', pull + postPullMin(body().plan) * MIN, 'Carve', prof.safe_temp_f ? `Only once ${esc(prof.safe_spot || 'the thickest part')} reached ${prof.safe_temp_f}°F` : 'After the rest']);
    if (!st.cold) rows.push(['', put - 30 * MIN, 'Preheat the oven', `Set ${st.oven}°F so the air is stable`]);
    if (din != null) rows.push(['din', din, 'Dinner', 'Carve and serve']);
    // One entry per minute, as the times are shown to the minute (#126). Within an entry the events keep the order above,
    // and it carries the class of each, so a deadline or dinner still stands out.
    const minute = r => Math.floor(r[1] / MIN), entries = [];
    rows.sort((p, q) => minute(p) - minute(q));
    for (const r of rows) { const last = entries.at(-1); if (last && minute(last[0]) === minute(r)) last.push(r); else entries.push([r]); }
    $('sched').innerHTML = entries.map(evs => `<div class="row ${evs.map(r => r[0]).filter(Boolean).join(' ')}"><time>${ampm(evs[0][1])}</time><i class="dot"></i><div>${evs.map(([c, , n, d]) => `<div class="ev ${c}"><b>${n}</b> <span>${d}</span></div>`).join('')}</div></div>`).join('');
  } else $('sched').innerHTML = '<p class="sub">Set a dinner time to back-plan the day.</p>';
}
$('tbl').addEventListener('click', e => { const tr = e.target.closest('tr'); if (!tr) return; st.oven = parseFloat(tr.dataset.o); $('oven').value = st.oven; changed(); });

window.addEventListener('rc-theme', () => { try { drawPic(); } catch (e) { /* no picture yet */ } });   // the diagram takes the new theme's colors at once
// An emptied length or girth is drawn as the cut's example, with no number on it.
const drawn = k => st[k] ?? (prof ? prof.example[SIZE.indexOf(k)] : 0), inches = k => (st[k] == null ? '--' : Number(st[k]));
function drawPic() {
  const ribs = prof && prof.has_ribs ? st.ribs : 0, L = Math.min(300, 60 + drawn('length') * 15), H = 30 + drawn('girth') * 2.6;
  const rack = prof && prof.cut === 'pork_rib_roast', top = 130 - H - (rack ? 22 : 0);   // the length goes above the bone tips
  let s = `<ellipse cx="${60 + L / 2}" cy="150" rx="${L / 2 + 30}" ry="10" fill="#000" opacity=".4"/>
  <rect x="60" y="${140 - H}" width="${L}" height="${H}" rx="${H / 2.2}" fill="#8a4a28"/>
  <rect x="64" y="${144 - H}" width="${L - 8}" height="${H * .35}" rx="${H / 5}" fill="#a5673d" opacity=".6"/>`;
  if (st.bone) for (let i = 0; i < ribs; i++) { const x = 60 + (i + .5) * L / ribs; s += `<path d="M${x - 5},${140 - H * .2} q2,30 -4,34 q-6,2 -6,-4 q1,-14 -2,-28z" fill="#efe4cc" stroke="#8a7656" transform="translate(6,0)"/>`; }
  s += `<g stroke="var(--ink2)" fill="var(--ink2)" font-size="14"><line x1="60" y1="${top}" x2="${60 + L}" y2="${top}"/><path d="M60,${top} l7,-4 v8z M${60 + L},${top} l-7,-4 v8z"/></g>
  <text x="${60 + L / 2}" y="${top - 8}" text-anchor="middle" fill="var(--rc-text-hi)" font-size="15" font-weight="600">${inches('length')} in${ribs ? ` · ${ribs} ribs` : ''}</text>
  <ellipse cx="${60 + L * .55}" cy="${140 - H / 2}" rx="7" ry="${H / 2 + 6}" fill="none" stroke="var(--rc-status-warn)" stroke-width="2.5" stroke-dasharray="6 4"/>
  <text x="${70 + L}" y="${140 - H / 2 + 24}" fill="var(--rc-status-warn)" font-size="15" font-weight="600">girth ${inches('girth')} in</text>
  <text x="${70 + L}" y="${140 - H / 2 + 5}" fill="var(--rc-text-hi)" font-size="15" font-weight="600">${esc(weightText())}</text>`;
  $('pic').innerHTML = prof && prof.cut === 'chicken' ? chickenPic(L, H) : rack ? rackPic(L) + s : s;
}

// bare rib tips behind the meat, about one per inch; the roast is drawn over them
function rackPic(L) {
  const n = Math.max(2, Math.round(drawn('length'))), H = 30 + drawn('girth') * 2.6;
  return Array.from({ length: n }, (_, i) => { const x = 60 + (i + .5) * L / n; return `<path d="M${x},${140 - H * .6} q-2,${-H * .4} 7,${-H * .4 - 20}" fill="none" stroke="#efe4cc" stroke-width="7" stroke-linecap="round"/>`; }).join('');
}

// whole bird from the side, breast up, neck on the right; same box and labels as the roast
function chickenPic(L, H) {
  const x0 = 60, y0 = 140 - H, X = f => (x0 + f * L).toFixed(1), Y = f => (y0 + f * H).toFixed(1);
  return `<ellipse cx="${x0 + L / 2}" cy="150" rx="${L / 2 + 30}" ry="10" fill="#000" opacity=".4"/>
  <path d="M${X(0)},${Y(.72)} C${X(.1)},${Y(.2)} ${X(.35)},${Y(0)} ${X(.66)},${Y(0)} C${X(.9)},${Y(.02)} ${X(1.04)},${Y(.3)} ${X(1)},${Y(.6)} C${X(.96)},${Y(.95)} ${X(.75)},${Y(1)} ${X(.45)},${Y(1)} C${X(.2)},${Y(1)} ${X(.03)},${Y(.95)} ${X(0)},${Y(.72)}Z" fill="#b06a35"/>
  <path d="M${X(.5)},${Y(.52)} C${X(.56)},${Y(.86)} ${X(.3)},${Y(.98)} ${X(.18)},${Y(.74)} L${X(-.1)},${Y(.5)} q-9,2 -9,-6 q0,-7 8,-6 q1,-9 8,-6 q5,3 2,9 L${X(.22)},${Y(.46)} C${X(.34)},${Y(.34)} ${X(.46)},${Y(.36)} ${X(.5)},${Y(.52)}Z" fill="#8f4f26"/>
  <path d="M${X(.86)},${Y(.48)} C${X(.8)},${Y(.36)} ${X(.64)},${Y(.46)} ${X(.6)},${Y(.6)} C${X(.66)},${Y(.74)} ${X(.84)},${Y(.72)} ${X(.86)},${Y(.48)}Z" fill="#9b5a2c"/>
  <g stroke="var(--ink2)" fill="var(--ink2)"><line x1="${x0}" y1="${y0 - 10}" x2="${x0 + L}" y2="${y0 - 10}"/><path d="M${x0},${y0 - 10} l7,-4 v8z M${x0 + L},${y0 - 10} l-7,-4 v8z"/></g>
  <text x="${x0 + L / 2}" y="${y0 - 18}" text-anchor="middle" fill="var(--rc-text-hi)" font-size="15" font-weight="600">${inches('length')} in, neck to tail</text>
  <ellipse cx="${x0 + L * .55}" cy="${140 - H / 2}" rx="7" ry="${H / 2 + 6}" fill="none" stroke="var(--rc-status-warn)" stroke-width="2.5" stroke-dasharray="6 4"/>
  <text x="${80 + L}" y="${140 - H / 2 + 24}" fill="var(--rc-status-warn)" font-size="15" font-weight="600">girth ${inches('girth')} in</text>
  <text x="${80 + L}" y="${140 - H / 2 + 5}" fill="var(--rc-text-hi)" font-size="15" font-weight="600">${esc(weightText())}</text>`;
}

// ---------------------------------------------------------------- the cooker (#22, #432)
// The cooker the cook will be in: a saved one, or a new one saved from here. Managing them is on the Cookers page.
// Only a label for now, so it never holds up Start. It starts with the last one used, and the hint says so.
let cookers = null, cooker = 'none', cookersFailed = false;   // cookers: null until asked, [] when there are none; cooker: an id, 'none' or 'add'
let cookerPicked = false;                                     // chosen on this page, so it is not replaced by the last one used
function cookerHint() {
  if (cookersFailed && cooker === 'none') return 'Could not load your saved cookers. Your entries are kept, and you can start without one.';
  if (cooker === 'add') return 'A name you will recognize, such as "Top oven"';
  const kind = cookers.find(c => c.id === cooker)?.kind, as = kind && kind !== 'oven' ? ' The forecast treats it as an oven.' : '';   // no estimate depends on the cooker yet
  if (kind && !cookerPicked) return 'The last one used. Change it if this cook is in another.' + as;
  if (as) return 'Saved with the cook.' + as;
  return cookers.length ? 'Saved with the cook' : 'Add your cooker to save it with each cook';
}
function showCookers() {
  const opt = (v, t) => `<option value="${esc(v)}">${esc(t)}</option>`;
  $('cooker').innerHTML = opt('none', 'Not recorded') + cookers.map(c => opt(c.id, c.name)).join('') + opt('add', 'Add a cooker\u2026');
  $('cooker').value = cooker;
  $('cookerAdd').hidden = cooker !== 'add';
  $('cookerHint').textContent = cookerHint();
}
async function loadCookers() {
  try {
    const got = await getCookers();
    cookers = got.cookers; cookersFailed = false;
    if (!cookerPicked && cookers.some(c => c.id === got.last_used)) cooker = got.last_used;
  } catch (e) { console.warn(e); cookers = []; cookersFailed = true; }   // the page says so, and the cook can start without one
  $('cookerFld').hidden = false;
  showCookers();
}
$('cooker').addEventListener('change', () => {
  cooker = $('cooker').value; cookerPicked = true; showCookers();
  if (cooker === 'add') $('cookerName').focus();
});
async function saveCooker() {
  if ($('cookerSave').disabled) return;
  $('cookerSave').disabled = true;
  const r = await addCooker($('cookerName').value, $('cookerKind').value);
  $('cookerSave').disabled = false;
  if (!r.ok || !r.cooker) { $('cookerHint').textContent = `Not saved: ${cookerError(r)}`; return; }
  cookers = [...cookers, r.cooker].sort((a, b) => a.name.localeCompare(b.name));
  if (cooker === 'add') { cooker = r.cooker.id; $('cooker').focus(); }   // unless another was chosen meanwhile
  $('cookerName').value = '';
  showCookers();
}
$('cookerSave').addEventListener('click', saveCooker);
$('cookerName').addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); saveCooker(); } });

// the same cooker for the roast and the sear, as plan.json has it
const cookerPlan = () => (cookers?.some(c => c.id === cooker) ? { cookers: { low_roast: cooker, ...(st.sear > 0 ? { sear: cooker } : {}) } } : {});

// ---------------------------------------------------------------- probes (#100)
// With other cooks running, this cook must name its radio probes (docs/VIEW_STATE.md, POST /api/cook).
// Each mapped probe is a row: check it to use it. A probe another cook holds is moved here when checked;
// an oven air probe can instead be shared, for two roasts in one oven. Moving is the default (a second
// oven); sharing an oven is a deliberate choice.
// With no other cook running and one oven air probe in the map (one oven's worth of probes), every probe
// is checked and, left that way, the request names none: the cook gets every probe, as before. With more
// than one oven air probe nothing starts checked, so a first cook can't take the other oven's probes by
// default. Start then waits until a probe is checked or "no radio probes" is chosen.
let ov = null, noProbes = false, pickerSig = '';
// The systems check (#603): the radio and each probe selected here. It only warns; gate() decides when Start works.
const systems = mountSystemsCheck(() => ({ mode: ov?.mode, probes: ov ? ov.probes || [] : null, on: id => !!pick[id]?.on, none: noProbes }), () => loadOverview());
// probe_id -> {on, how: 'share' | 'move', touched: the user set it, heldAt: who held it then}
const pick = {};
const ovens = () => (ov?.probes || []).filter(p => p.role === 'ambient').length;
// a probe is checked, or the cook says it takes typed readings (or there is no picker at all)
const probesChosen = () => !(ov?.probes || []).length || noProbes || (ov.probes || []).some(p => pick[p.probe_id]?.on);
const running = () => (ov?.cooks || []).filter(c => c.phase !== 'done');
const cookName = id => { const c = (ov?.cooks || []).find(x => x.cook_id === id); return c ? c.name || cookLabel(id) || id : cookLabel(id) || id; };
const heldBy = p => (p.cook_ids || []).filter(id => running().some(c => c.cook_id === id));
const defaultOn = p => (running().length ? !heldBy(p).length : ovens() <= 1);
// Checkboxes follow the server until the user sets them: a probe that another cook took meanwhile is unchecked,
// so Start never moves it without asking. A probe the user checked while it was free, and that another cook
// took since, is unchecked too, with a message.
async function loadOverview() {
  try { ov = await getOverview(); } catch (e) { return; }   // older server or offline: no picker
  const taken = [];
  for (const p of ov.probes || []) {
    const k = pick[p.probe_id], held = heldBy(p);
    if (!k) pick[p.probe_id] = { on: defaultOn(p), how: 'move', touched: false, heldAt: [] };
    else if (!k.touched) k.on = defaultOn(p);
    else if (k.on && held.some(c => !k.heldAt.includes(c))) {
      Object.assign(k, { on: false, touched: false, heldAt: held });
      taken.push(`${p.label || p.probe_id} is now in ${held.map(cookName).join(' and ')}`);
    }
  }
  if (taken.length) msg(`${taken.join('; ')}, so it is no longer selected here. Select it again to move it to this cook.`, true);
  renderPicker(); gate(); header();
}
function renderPicker() {
  const ps = ov?.probes || [], others = running();
  $('probeSec').hidden = !ps.length;
  if (!ps.length) { systems.render(); return; }
  $('probeSub').textContent = others.length
    ? `${others.map(c => c.name || c.cook_id).join(' and ')} ${others.length > 1 ? 'are' : 'is'} running. Select the probes in this roast and its oven. A probe in another cook moves here when you select it; an oven air probe can be shared when both roasts are in the same oven.`
    : ovens() > 1 ? 'The probe map has probes for more than one oven. Select this roast\'s meat probes and its oven\'s air probe; leave the others free for the next cook.'
    : 'No other cook is running, so this cook gets every probe. Deselect any you are not using.';
  // Rebuild the rows only when the probes or who holds them changed; otherwise update them in place,
  // so keyboard focus and an open menu stay where they are.
  const sig = JSON.stringify(ps.map(p => [p.probe_id, p.role, p.label, heldBy(p).map(cookName)]));
  if (sig !== pickerSig) {
    const focus = document.activeElement?.closest?.('#picker') ? document.activeElement.id : '';
    pickerSig = sig;
    const row = (p, kind) => {
      const held = heldBy(p), id = 'pk-' + p.probe_id;
      const where = held.length ? `in ${held.map(cookName).join(' and ')}` : 'free';
      let extra = '';
      if (held.length && kind === 'ambient') {
        extra = `<select id="how-${esc(p.probe_id)}" data-how="${esc(p.probe_id)}" aria-label="How to use ${esc(p.label || p.probe_id)}">
          <option value="move">Move it here from ${esc(cookName(held[0]))}</option>
          <option value="share">Shared with ${esc(cookName(held[0]))} (same oven)</option></select>`;
      } else if (held.length) extra = `<span class="mv" data-mv="${esc(p.probe_id)}">Moves here from ${esc(cookName(held[0]))}</span>`;
      return `<div class="pk${held.length ? ' held' : ''}"><input type="checkbox" id="${esc(id)}" data-pick="${esc(p.probe_id)}">
        <label for="${esc(id)}"><b>${esc(p.label || p.probe_id)}</b><small>${esc(p.probe_id)} · <span data-temp="${esc(p.probe_id)}"></span> · ${esc(where)}</small></label>${extra}</div>`;
    };
    const meat = ps.filter(p => p.role !== 'ambient'), air = ps.filter(p => p.role === 'ambient');
    $('picker').innerHTML = `<h3>Meat probes</h3>${meat.map(p => row(p, 'meat')).join('') || '<p class="sub">None mapped</p>'}
      <h3>Oven air</h3>${air.map(p => row(p, 'ambient')).join('') || '<p class="sub">None mapped</p>'}
      <div class="pk none"><input type="checkbox" id="pk-none" data-none><label for="pk-none"><b>No radio probes</b><small>I'll type the readings in</small></label></div>`;
    if (focus && $(focus)) $(focus).focus();
  }
  syncPicker();
}
// Checkboxes, menus and temperatures from `pick` and the overview, without replacing any element.
function syncPicker() {
  for (const p of ov?.probes || []) {
    const k = pick[p.probe_id], q = a => $('picker').querySelector(`[${a}="${CSS.escape(p.probe_id)}"]`);
    const box = q('data-pick'), how = q('data-how'), mv = q('data-mv'), temp = q('data-temp');
    if (box) box.checked = k.on;
    if (how) { how.disabled = !k.on; how.value = k.how; }
    if (mv) mv.hidden = !k.on;
    if (temp) temp.textContent = p.last_temp_f != null ? `${Math.round(p.last_temp_f)}°F` : 'not heard yet';
  }
  if ($('pk-none')) $('pk-none').checked = noProbes;
  $('probeNeed').hidden = probesChosen();
  systems.render();
  startFromProbe();
}
// The starting temperature follows the coldest selected meat probe that is reporting (seen in the last two minutes, by the
// server's clock) and reads 30 to 45 F, which a cold roast could. A warmer probe may be lying in room air, so the default stays.
// It stops following when the cook types one; when no probe qualifies any more, a number that came from a probe goes back.
const START_HINT = 'Probe it before it goes in', START_DEFAULT = 38, START_MAX_F = 45, START_STEP_F = 2;
let startFromProbeOn = false;
function startFromProbe() {
  const now = ov?.now ? Date.parse(ov.now) : Date.now();
  const live = (ov?.probes || []).filter(p => p.role === 'meat' && pick[p.probe_id]?.on && !heldBy(p).length && p.last_temp_f != null
    && p.last_temp_f >= 30 && p.last_temp_f <= START_MAX_F && now - Date.parse(p.last_seen) < 120000);
  if (typed.has('start')) { startFromProbeOn = false; $('startHint').textContent = START_HINT; return; }
  if (!live.length) {
    $('startHint').textContent = START_HINT;
    if (startFromProbeOn) { startFromProbeOn = false; st.start = START_DEFAULT; $('start').value = START_DEFAULT; changed(); }
    return;
  }
  const p = live.reduce((a, b) => (b.last_temp_f < a.last_temp_f ? b : a)), t = Math.round(p.last_temp_f);
  $('startHint').textContent = `From the ${p.label || p.probe_id} probe, reading ${t}°F now. Type a number to use your own.`;
  // a reading that hovers between two degrees must not keep stopping the simulations
  if (st.start !== t && !(startFromProbeOn && Math.abs(t - st.start) < START_STEP_F)) { startFromProbeOn = true; st.start = t; $('start').value = t; changed(); }
}
$('picker').addEventListener('change', e => {
  const t = e.target, set = id => { Object.assign(pick[id], { touched: true, heldAt: heldBy((ov.probes || []).find(p => p.probe_id === id) || {}) }); };
  if (t.dataset.pick) { set(t.dataset.pick); pick[t.dataset.pick].on = t.checked; if (t.checked) noProbes = false; }
  if (t.dataset.how) { set(t.dataset.how); pick[t.dataset.how].how = t.value; }
  if (t.matches('[data-none]')) {
    noProbes = t.checked;
    if (noProbes) for (const id of Object.keys(pick)) { set(id); pick[id].on = false; }
  }
  syncPicker(); gate();
});
// {probes, move, share} for POST /api/cook, or {} for "every probe" (no other cook, all checked)
function probeBody() {
  const ps = ov?.probes || [];
  if (!ps.length) return {};
  const on = ps.filter(p => pick[p.probe_id]?.on);
  if (!running().length && on.length === ps.length && !noProbes) return {};
  const held = on.filter(p => heldBy(p).length);
  return {
    probes: on.map(p => p.probe_id),
    move: held.filter(p => p.role !== 'ambient' || pick[p.probe_id].how === 'move').map(p => p.probe_id),
    share: held.filter(p => p.role === 'ambient' && pick[p.probe_id].how === 'share').map(p => p.probe_id),
  };
}
// Why the cook was not started or resumed, in plain words: in the server's refusal, cook ids become names.
function plainError(r, not = 'Not started') {
  if (!r.status) return `${not}: ${cookerError(r)}`;   // the request never got there (#665)
  let s = String(r.message || 'failed').replace(/^probes: /, '');
  for (const c of ov?.cooks || []) s = s.split(c.cook_id).join(`"${c.name || c.cook_id}"`);
  s = s[0].toUpperCase() + s.slice(1);
  if (r.status === 409) return `Not started: ${s}. Select it again and choose to move or share it, or deselect it.`;
  if (r.status === 400) return `Not started: ${s}.`;
  if (r.status === 403) return 'Not started: this page has no control key. Open the control URL printed by the server.';
  return s;
}

// ---------------------------------------------------------------- start / resume
let failed = '';   // why the last Start or Resume failed: it gives way when a box is emptied after it
function msg(t, err) { $('msg').textContent = t; $('msg').className = 'msg' + (err ? ' err' : ''); }
function body() {
  const label = $('label').value.trim();
  return {
    roast: { weight_lb: st.weight, length_in: st.length, girth_in: st.girth, bone_in: !!st.bone, ribs: prof.has_ribs ? st.ribs : null, start_temp_f: st.start, cut: prof.cut, cut_quality: st.quality },
    plan: { profile: prof.id, ...(serving ? { serve_temp_f: st.serve } : { pull_temp_f: st.pull }), dinner_time: dinnerMs() != null ? isoLocal(dinnerMs()) : null, low_oven_f: st.oven, cold_start: !!st.cold, rest_min: st.rest, rest_uncovered: !!st.uncovered, sear_oven_f: st.searF, sear_preheat_min: st.pre, sear_min: st.sear, buffer_min: st.buffer, convection: !!st.conv, ...cookerPlan() },
    ...(label ? { label } : {}),
    ...probeBody(),
  };
}
// A new cook runs alongside the others (a cook already done is closed); then open its dashboard.
$('weightFaq').href = withKey('faq.html') + '#weight';
$('qualityFaq').href = withKey('faq.html') + '#cut-quality';   // keeps the fixture parameters, like the menu
const cookPage = id => withKey('./?cook=' + encodeURIComponent(id));
$('startBtn').addEventListener('click', async () => {
  $('startBtn').textContent = 'Starting…'; $('startBtn').disabled = true;
  // check the probes against the server once more: another cook may have taken some since the last look
  const before = JSON.stringify(probeBody());
  await loadOverview();
  if (JSON.stringify(probeBody()) !== before) {
    $('startBtn').textContent = 'Start cook'; gate();
    if (!$('msg').textContent) msg('The probes changed. Check your selection, then tap Start cook.', true);
    return;
  }
  if (!ready() || checking()) { $('startBtn').textContent = 'Start cook'; gate(); return; }   // edited while the probes were checked
  const r = await startCook(body());
  // the dashboard asks once whether the dinner time the plan got is right (#130)
  if (r.ok) sessionStorage.setItem('roastCheckDinner', r.cook_id);
  if (r.ok && !FIXTURE) { location.href = cookPage(r.cook_id); return; }
  $('startBtn').textContent = 'Start cook'; gate();
  msg(r.ok ? r.message || 'ok' : (failed = plainError(r)), !r.ok);
  if (!r.ok) loadOverview();
});
$('resumeBtn').addEventListener('click', async () => {
  const r = await resumeCook();
  if (r.ok && !FIXTURE) { location.href = cookPage(r.cook_id); return; }
  msg(r.ok ? r.message || 'ok' : (failed = plainError(r, 'Not resumed')), !r.ok);
});
// Start needs control and a loaded profile; resume only control.
const NEED_PROBES = 'Choose this cook\'s probes under "Probes for this cook" first, or "No radio probes".';
const NEED_WEIGHT = 'Enter the weight of the roast first.';
const NEED_COPY = 'Wait: loading the settings of the cook you chose.';
const needPull = () => (serving ? `Enter ${serveRange()} for the serving temperature first.` : `Enter ${PULL_RANGE} for the pull temperature first.`);
const needNumber = k => `Enter the ${WORDS[k]} first.`;
const NEEDS = [NEED_COPY, NEED_WEIGHT, NEED_PROBES, ...Object.keys(WORDS).map(needNumber)];
function gate() {
  const v = store.view, can = v.canControl || !!ov?.can_control;
  $('startBtn').disabled = !can || !prof || !!wanted || !ready() || checking() || !probesChosen(); $('resumeBtn').disabled = !can;
  $('ctlChip').textContent = can ? 'Control' : 'View only';
  if ((v.state || ov) && !can && !$('msg').textContent) msg(KEY ? 'This key does not grant control.' : 'Open the control URL (…/?key=…) printed by the server to start a cook.', true);
  // Start waits for the pull temperature and the probe choice; say so beside the button too, since the picker is in the other column
  const none = missing().filter(k => k !== typing);
  const need = wanted && prof ? NEED_COPY : !weightOk() ? NEED_WEIGHT : none.length ? needNumber(none[0]) : !pullOk() ? needPull() : !probesChosen() ? NEED_PROBES : '', now = $('msg').textContent;
  if (now !== need && (NEEDS.includes(now) || / temperature first\.$/.test(now) || (can && need && (!now || (now === failed && (!weightOk() || none.length)))))) msg(can ? need : '', !!need);
}
function header() {
  simulations.allow(store.view.canControl || !!ov?.can_control, running().length > 0);
  const v = store.view, s = v.state, n = ov ? running().length : 0;
  $('hdr').textContent = 'Pre-cook setup · ' + new Date(v.now()).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' }) + (n > 1 ? ` · ${n} cooks running` : s && s.cook_id ? ` · active cook ${s.cook_id} (${s.phase})` : n ? ' · 1 cook running' : '');
}
// Simulations run on the server, so not from fixtures. They take what Start would send; null: the form is not ready.
const simulations = mountSimulations($('simulations'), { off: FIXTURE, plan: () => (prof && ready() ? body() : null),
  need: () => (prof && weightOk() && missing().length ? needNumber(missing()[0]) : '') });
store.subscribe((v, why) => {
  gate(); header();
  if (why === 'conn' && v.conn === 'live') { loadProfiles(); if (cookersFailed && cooker === 'none') loadCookers(); }  // retry once the server is back
});
// With several cooks the bare socket is closed; this page stays (it lists them through the overview).
store.start({ onCooks: () => loadOverview() });
render(null); loadProfiles(); loadCookers(); loadPast(); loadOverview(); systems.load();
if (!FIXTURE) setInterval(() => { loadOverview(); systems.load(); }, 10000);
