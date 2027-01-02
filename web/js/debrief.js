// Past cooks: the list (GET /api/cooks) and one cook's debrief (?cook=<id>, GET /api/cooks/<id>/debrief).
// Labels, notes and file contents are untrusted: everything goes in as text nodes, never as HTML.
import { loadFailed } from './words.js';
import { KEY, FIXTURE } from './state.js';   // also moves ?key= into sessionStorage
import { MIN, T, $, hm, ampm, isoLocal, f0, durHM, PHASE_NAME, roastName, hasSear, withKey } from './util.js';

const NS = 'http://www.w3.org/2000/svg';
const edits = [];   // [part of the page, whether it has unsaved changes]: an export holds only what is saved
function add(el, attrs, kids) {
  for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, v);
  el.append(...kids.flat().filter(k => k != null));   // strings become text nodes
  return el;
}
const h = (tag, attrs, ...kids) => add(document.createElement(tag), attrs, kids);
const s = (tag, attrs, ...kids) => add(document.createElementNS(NS, tag), attrs, kids);

const cookHref = id => withKey('debrief.html?cook=' + encodeURIComponent(id));
const day = (iso, utc) => iso ? new Date(iso).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric', ...(utc ? { timeZone: 'UTC' } : {}) }) : 'Date unknown';
// A cook never put in the oven only has `created`: the clock time in its id, sent as UTC (roastcmd/debrief.py),
// so it is shown in UTC to read as it was on the clock that set it up.
const cookDay = c => c.start ? day(c.start) : day(c.created, true);
const cookTime = c => c.start ? ampm(T(c.start)) : c.created
  ? new Date(c.created).toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit', timeZone: 'UTC' }) : null;
const mins = m => { const a = Math.round(Math.abs(m)); return a < 90 ? a + ' min' : durHM(a); };
const deg = v => v == null ? '--' : f0(v) + '°F';
const title = t => t ? t.replace(/^\w/, x => x.toUpperCase()) : '';
const probeName = id => /^manual-/.test(id) ? `Typed in, ${id.replace(/^manual-/, '').replace('ambient', 'oven').replace(/-/g, ' ')}` : id;
// error = forecast - actual; late = actual - target. Both are in minutes.
const errText = e => e == null ? '--' : Math.abs(e) < .5 ? 'exact' : `${mins(e)} ${e > 0 ? 'late' : 'early'}`;

async function get(path, fixture) {
  if (FIXTURE) return fixture(await (await fetch('fixtures/debrief.json')).json());
  const r = await fetch(path, { headers: KEY ? { 'X-Roast-Key': KEY } : {} });
  const j = await r.json().catch(() => null);
  if (!r.ok || !j) throw Object.assign(new Error((j && j.message) || `the server answered ${r.status}`), { said: !!(j && j.message) });
  return j;
}
function status(text, err) { $('status').textContent = text; $('status').className = 'status' + (err ? ' err' : ''); }

// ---------------------------------------------------------------- list
function renderList(cooks, canControl) {
  const boxes = [];   // one per cook that can be picked
  $('cooks').append(...cooks.map(c => {
    const what = [title(c.cut_name), c.weight_lb != null ? c.weight_lb + ' lb' : null].filter(Boolean).join(', ');
    const at = cookTime(c), when = cookDay(c) + (at ? ', ' + at : '');
    const state = c.finished ? null : c.phase === 'setup' ? 'Never put in the oven' : `Not finished: ${(PHASE_NAME[c.phase] || '--').toLowerCase()}`;
    const kids = [
      h('div', {}, h('b', {}, title(c.label) || when), c.label ? h('span', {}, when) : null),
      h('div', {}, h('span', {}, c.problem || what), state && !c.problem ? h('div', {}, h('span', {}, state)) : null,
        c.imported ? h('div', {}, h('span', {}, 'Imported')) : null),
      h('div', { class: 'e' }, h('b', {}, errText(c.error_min)), h('span', {}, 'forecast')),
    ];
    if (c.problem) return h('li', {}, h('div', { class: 'bad' }, ...kids));
    const name = title(c.label) || when;
    const box = h('input', { type: 'checkbox', 'aria-label': `Select ${name}, ${when}` }), link = h('a', { class: 'row', href: cookHref(c.id) }, ...kids);
    boxes.push({ c, name, box, link });
    return h('li', {}, h('label', { class: 'pick' }, box), link);
  }));
  if (canControl && boxes.length) picker(boxes);
  status(cooks.length ? '' : 'No cooks are saved yet.');
  $('list').hidden = false;
}

// Pick several cooks and download them as one zip. While picking, a row is not a link: a tap on it ticks its box.
function picker(boxes) {
  const all = boxes.filter(b => b.c.finished && !b.c.imported);
  const say = (text, err) => { $('pickMsg').textContent = text; $('pickMsg').className = 'why' + (err ? ' err' : ''); };
  const picked = () => boxes.filter(b => b.box.checked);
  const allOn = () => all.length > 0 && all.every(b => b.box.checked);
  let going = null;   // the download under way, so that Cancel can stop it
  function show() {
    const n = picked().length;
    $('pickGo').textContent = n ? `Download ${n} cook${n === 1 ? '' : 's'}` : 'Download cooks';
    $('pickGo').disabled = !!going || !n;
    $('pickAll').textContent = allOn() ? 'Select none' : 'Select all';
    $('pickAll').disabled = !!going || !all.length;
    for (const b of boxes) b.box.disabled = !!going;
  }
  function mode(on) {
    if (going) { going.abort(); going = null; }
    $('list').classList.toggle('picking', on);
    $('pickBar').hidden = !on; $('pickStart').parentElement.hidden = on;
    for (const b of boxes) { b.box.checked = false; if (on) b.link.removeAttribute('href'); else b.link.href = cookHref(b.c.id); }
    say(''); show();
    $(on ? 'pickAll' : 'pickStart').focus();
  }
  $('pick').hidden = false;
  $('pickStart').addEventListener('click', () => mode(true));
  $('pickCancel').addEventListener('click', () => mode(false));
  $('pickAll').addEventListener('click', () => {
    const on = !allOn();
    for (const b of on ? all : boxes) b.box.checked = on;
    say(''); show();
  });
  for (const b of boxes) {
    b.box.addEventListener('change', () => { say(''); show(); });
    b.link.addEventListener('click', e => { if (!b.link.hasAttribute('href')) { e.preventDefault(); b.box.click(); } });
  }
  $('pickGo').addEventListener('click', async () => {
    if (FIXTURE) { say('Fixture mode: not downloaded'); return; }
    const sent = picked();
    const mine = going = new AbortController();
    show(); say('Preparing…');
    try {
      const r = await fetch('/api/cooks/export', { method: 'POST', signal: mine.signal, headers: { 'X-Roast-Key': KEY, 'Content-Type': 'application/json' },
        body: JSON.stringify({ cook_ids: sent.map(b => b.c.id) }) });
      if (r.ok) {
        await saveZip(r);
        const out = (r.headers.get('X-Roast-Skipped') || '').split(',').filter(Boolean).map(i => sent[i].name);   // places in the list sent
        say(out.length ? `Download started without ${out.join(', ')}: ${out.length === 1 ? 'it' : 'they'} could not be exported. The reason is in skipped.txt in the zip.` : 'Download started', out.length > 0);
      } else say(await refusal(r), true);
    } catch (err) { if (going === mine) say('Not downloaded: server unreachable', true); }
    if (going === mine) { going = null; show(); }
  });
}

// ---------------------------------------------------------------- debrief
// One figure: name, value, and an optional line under it that explains it or says why it is missing.
const row = (name, value, note) => h('div', {}, h('dt', {}, name), h('dd', {}, value ?? '--'), note ? h('dd', { class: 'x' }, note) : null);

// Hand checks before the pull that did not count, because a probe that read the same then went on to the safe temperature.
function skippedChecks(fs) {
  if (!fs || !fs.length) return '';
  const one = fs.length === 1;
  return `. The ${fs.map(deg).join(' and ')} hand ${one ? 'check' : 'checks'} before the pull ${one ? 'was' : 'were'} not counted.`;
}

let redrawOnTheme = null;
function renderDebrief(d) {
  const a = d.accuracy, name = title(d.label) || cookDay(d);
  document.title = `${name}: Roast Command debrief`;
  $('hdr').textContent = 'Debrief';
  $('title').textContent = name;
  $('subtitle').textContent = [cookDay(d), `${d.weight_lb} lb ${d.cut_name}`, d.profile.name,
    d.finished ? null : d.phase === 'setup' ? 'never put in the oven' : `not finished: ${PHASE_NAME[d.phase].toLowerCase()}`].filter(Boolean).join(' · ');
  $('again').hidden = !d.setup;   // no settings to copy until it is pulled
  $('againLink').href = withKey('setup.html?from=' + encodeURIComponent(d.id));
  $('resultsLink').href = withKey('done.html?cook=' + encodeURIComponent(d.id));
  $('problems').append(...d.problems.map(p => h('li', {}, p)));

  if (a.error_min == null) $('accP').textContent = a.why;
  else {
    const e = a.error_min, f = a.forecast;
    $('acc').replaceChildren(Math.abs(e) < .5 ? 'Exact' : mins(e), h('small', {}, Math.abs(e) < .5 ? 'to the minute' : `too ${e > 0 ? 'late' : 'early'}`));
    $('accP').textContent = `Halfway through, at ${ampm(T(a.halfway))}, the forecast pull was ${ampm(T(f.pull_time))}. The roast came out at ${ampm(T(d.pull.t))}`
      + (a.in_window == null ? '.' : `, ${a.in_window ? 'inside' : 'outside'} the 80% window of ${hm(T(f.pull_time_lo))}–${ampm(T(f.pull_time_hi))}.`)
      + (T(a.halfway) - T(f.computed_at) > 10 * MIN ? ` The last forecast before halfway was made at ${ampm(T(f.computed_at))}.` : '');
  }

  const pts = d.forecast.points;
  $('chartWhy').textContent = d.forecast.why || (d.pull.t ? '' : 'No pull was logged, so only the forecast is shown.');
  $('chart').hidden = $('legend').hidden = !pts.length;
  $('legAct').hidden = !d.pull.t;
  if (pts.length) chart($('chart'), d);
  const cps = d.forecast.checkpoints;
  $('points').hidden = !cps.length;
  $('points').tBodies[0].append(...cps.map(c => h('tr', c.fraction === .5 ? { class: 'half' } : {},
    h('td', {}, { 0: 'At the start', .5: 'Halfway', 1: 'Just before pull' }[c.fraction] || `${c.fraction * 100}% through`, ' ', h('small', {}, ampm(T(c.computed_at)))),
    h('td', {}, hm(T(c.pull_time))), h('td', {}, c.pull_time_lo && c.pull_time_hi ? `${hm(T(c.pull_time_lo))}–${hm(T(c.pull_time_hi))}` : '--'), h('td', {}, errText(c.error_min)))));

  const p = d.pull, din = d.dinner, plan = d.plan;
  const after = p.reached && Math.round((T(p.t) - T(p.reached)) / MIN);
  const pullNote = changedNote(d, 'pull_temp_f', p.temp_target_f, p.t);
  $('times').append(
    row('Pull', p.t ? ampm(T(p.t)) : null, p.why || (p.target ? `Planned for ${ampm(T(p.target))}, ${plan.buffer_min ? `${f0(plan.buffer_min)} min ahead of the latest pull` : 'the latest pull for dinner on time'}` : 'No dinner time was set, so there was no planned pull.')),
    ...(p.late_min != null ? [row('Pull against the plan', errText(p.late_min))] : []),
    row(`Meat reached ${f0(p.temp_target_f)}°F`, p.reached ? ampm(T(p.reached)) : null, p.reached_why || (p.t ? after > 0 ? `Pull logged ${after} min later` : 'Pull logged right then' : null)),
    ...(pullNote ? [row('Pull temperature', deg(p.temp_target_f), title(pullNote.slice(2)))] : []),
    row(hasSear(plan) ? 'Done' : 'Done resting', din.t ? ampm(T(din.t)) : null, din.target ? `Dinner target ${ampm(T(din.target))}${changedNote(d, 'dinner_time', din.target, din.t)}` : null),
    row('Done against dinner', din.late_min == null ? null : errText(din.late_min), din.why));

  $('phases').append(...d.phases.map(x => row(x.phase === 'low_roast' ? roastName(plan) : PHASE_NAME[x.phase] || x.phase, x.minutes == null ? null : mins(x.minutes),
    `${ampm(T(x.start))} – ${x.end ? ampm(T(x.end)) : 'no end logged'}` + (x.phase === 'sear' ? ` · plan ${f0(plan.sear_min)} min` : ''))));
  const restEnd = (d.phases.find(x => x.phase === 'sear') || {}).start || din.t;
  if (d.rest.minutes != null) $('phases').append(row(hasSear(plan) ? 'Out of the oven, pull to sear' : 'Pull to done', mins(d.rest.minutes), `Plan ${f0(d.rest.planned_min)} min of rest${changedNote(d, 'rest_min', d.rest.planned_min, restEnd)}`));
  if (!d.phases.length) $('phaseNote').textContent = 'No phases were logged.';

  const t = d.temps;
  $('temps').append(...t.probes.map(x => row(probeName(x.probe_id), deg(x.peak_f),
    x.why || `Highest in the rest, at ${ampm(T(x.peak_t))}${x.still_rising ? ' and still rising when it ended' : ''}. Read ${deg(x.at_pull_f)} at the pull: ${x.carryover_f >= 0 ? '+' : '−'}${f0(Math.abs(x.carryover_f))}°F.`)));
  if (t.forecast_peak_f != null) $('temps').append(row(hasSear(plan) && d.phases.some(x => x.phase === 'sear') ? 'Forecast peak without the sear' : 'Forecast peak', deg(t.forecast_peak_f), 'The last forecast before the pull, for the coolest probe'));
  if (t.safe_temp_f != null) $('temps').append(row(`Reached ${f0(t.safe_temp_f)}°F`, t.reached_safe == null ? null : t.reached_safe ? 'Yes' : 'No',
    t.safe_why || (t.reached_safe == null ? 'No meat readings around the pull or in the rest' : t.reached_safe ? 'At every meat probe, at the pull or in the rest' + skippedChecks(t.safe_skipped_f) : 'At least one meat probe never read that high at the pull or in the rest')));
  $('tempNote').textContent = t.why || (hasSear(plan) ? 'Sear readings are left out.' : '');

  const o = d.oven;
  if (o.offset_f != null) $('oven').append(row('Against the set point', Math.round(o.offset_f) ? `${f0(Math.abs(o.offset_f))}°F ${o.offset_f > 0 ? 'hotter' : 'cooler'}` : 'Same', 'Median once settled'));
  $('oven').append(...o.periods.map(x => row(`Set to ${f0(x.setpoint_f)}°F`, x.read_f == null ? null : `read ${deg(x.read_f)}`, `${ampm(T(x.start))} – ${ampm(T(x.end))}` + (x.why ? `. ${x.why}` : ''))));
  if (o.heatup_min != null || o.heatup_why) $('oven').append(row('Cold oven to temperature', o.heatup_min == null ? null : mins(o.heatup_min), o.heatup_why || `To within 10°F of the ${f0(o.heatup_setpoint_f)}°F set point`));
  if (o.sear_setpoint_f != null) $('oven').append(row('Hottest for the sear', deg(o.sear_highest_f), `Set to ${f0(o.sear_setpoint_f)}°F`));
  $('ovenNote').textContent = o.why || '';

  $('probes').append(
    row(`Silent for more than ${f0(d.stale_after_min)} min`, d.radio_probes ? String(d.gaps.length) : null, d.radio_probes ? null : 'No radio probes were logged'),
    ...d.gaps.map(g => row(probeName(g.probe_id), mins(g.minutes), `${ampm(T(g.start))} – ${ampm(T(g.end))}`)),
    row('Typed-in readings', String(d.manual_readings)), row('Door openings logged', String(d.door_openings)));
  $('probeNote').textContent = '';
  log(d);
  const alerts = d.alerts || [];
  $('alertLink').href = withKey('notifications.html?cook=' + encodeURIComponent(d.id));
  $('alertLink').hidden = !alerts.length;
  $('alertNote').textContent = alerts.length ? 'Only that each alert was raised is kept, not whether it was silenced.'
    : 'No alerts were kept for this cook. A cook from before alerts were saved has none.';

  crew(d);
  notes(d);
  exporter(d);
  status('');
  $('debrief').hidden = false;
}

// ---------------------------------------------------------------- log
// The filter each kind of entry is under (a plan change is only under All: one more button does not fit a phone), and what the page says when a filter leaves nothing.
const LOG_FILTER = { alert: 'alerts', phase: 'phases', reading: 'readings', gap: 'readings', setpoint: 'oven', door: 'oven', note: 'notes' };
const LOG_NONE = { all: 'Nothing was logged.', alerts: 'No warnings or alarms.', phases: 'No phases.', readings: 'No typed-in readings or silent probes.', oven: 'No set points or door openings.', notes: 'No notes in the log.' };
const LOG_LEVEL = { alarm: 'Alarm', warn: 'Warning' };
const typedName = id => /^manual-ambient/.test(id) ? 'Oven' : id.replace(/^manual-meat-/, 'Meat ');

function phaseText(x, plan) {
  if (x.phase === 'done') return x.from === 'done' ? 'Served marked again' : 'Served';
  const name = x.phase === 'low_roast' ? roastName(plan) : PHASE_NAME[x.phase] || x.phase;
  if (x.from === x.phase) return `${name} marked again`;
  return x.from === 'low_roast' && (x.phase === 'rest' || x.phase === 'sear_preheat') ? `Roast pulled, ${name.toLowerCase()} started` : `${name} started`;
}
// Both values of a plan change as text, or null for one that was not set.
function planValues(x) {
  const { old, new: now } = x, both = old != null && now != null;
  if (x.field === 'dinner_time') {
    const days = both && day(old) !== day(now);
    return [old, now].map(v => v == null ? null : (days ? day(v) + ', ' : '') + ampm(T(v)));
  }
  const near = both && f0(old) === f0(now);   // 122.4 to 121.9: a whole number would show no change
  return [old, now].map(v => v == null ? null : (near ? v.toFixed(1) : f0(v)) + (x.field === 'rest_min' ? ' min' : '°F'));
}
const PLAN_NAME = { dinner_time: 'Dinner time', pull_temp_f: 'Pull temperature', serve_temp_f: 'Serving temperature', rest_min: 'Planned rest', low_oven_f: 'Planned oven temperature' };
function planText(x) {
  const [old, now] = planValues(x), name = PLAN_NAME[x.field] || x.field;
  return now == null ? `${name} removed, was ${old}` : old == null ? `${name} set to ${now}` : `${name} changed from ${old} to ${now}`;
}
// ", changed from 6:00 PM at 4:12 PM" for a target the cook changed with the roast in, before the moment `by` it is judged at.
function changedNote(d, field, value, by) {
  const same = v => v === value || (field === 'dinner_time' && v && value && T(v) === T(value));
  const x = d.log.filter(x => x.kind === 'plan' && x.field === field && d.start && T(x.t) >= T(d.start) && (!by || T(x.t) <= T(by))).pop();
  if (!x || !same(x.new)) return '';
  const [old] = planValues(x);
  return `, ${old == null ? 'set' : `changed from ${old}`} at ${ampm(T(x.t))}`;
}
// [label, text, a line under it]
function logText(x, plan) {
  switch (x.kind) {
    case 'phase': return ['Phase', phaseText(x, plan)];
    case 'setpoint': return ['Oven', `Set to ${deg(x.setpoint_f)}`];
    case 'door': return ['Oven', 'Door opened'];
    case 'reading': return ['Reading', `${typedName(x.probe_id)}: ${deg(x.temp_f)}`];
    case 'plan': return ['Plan', planText(x)];
    case 'note': return ['Note', x.text];
    case 'gap': return ['Probe', `No reading from ${typedName(x.probe_id)} for ${mins(x.minutes)}`, `Until ${ampm(T(x.end))}`];
    default: return [LOG_LEVEL[x.level] || x.level, x.text, x.count > 1 ? `Sounded ${x.count} times${x.last_t ? `, last at ${ampm(T(x.last_t))}` : ''}` : null];
  }
}

function log(d) {
  const dayOf = x => x.t ? day(x.t) : 'Time unknown';
  let all = d.log, edit = null;   // edit(entry) opens a note, for a page that may change it
  const draw = f => {
    const days = new Set(all.map(dayOf)).size > 1;
    const shown = all.filter(x => f === 'all' || LOG_FILTER[x.kind] === f), out = [];
    let last = null, list = null;
    for (const x of shown) {
      if (!list || dayOf(x) !== last) {   // a cook past midnight gets a heading for each day
        last = dayOf(x);
        if (days) out.push(h('h3', {}, last));
        out.push(list = h('ol', {}));
      }
      const [label, text, more] = logText(x, d.plan);
      const change = x.kind === 'note' && edit ? h('button', { type: 'button', 'data-note': x.id, 'aria-label': `Edit note, ${ampm(T(x.t))}: ${x.text.slice(0, 60)}` }, 'Edit') : null;
      if (change) change.addEventListener('click', () => edit(x));
      list.append(h('li', change ? { class: 'has-edit' } : {}, h('span', { class: 't' }, ampm(T(x.t))), h('span', { class: 'k' + (x.kind === 'alert' ? ' ' + x.level : '') }, label),
        h('span', { class: x.kind === 'note' ? 'w n' : 'w' }, text, more ? h('small', {}, more) : null), change));
    }
    $('log').replaceChildren(...out);
    const n = shown.length;
    $('logCount').textContent = !n ? LOG_NONE[f] : f === 'all' ? `${n} ${n === 1 ? 'entry' : 'entries'}` : `${n} of ${all.length} ${all.length === 1 ? 'entry' : 'entries'}`;
  };
  const keys = [...$('logFilter').children];
  let filter = 'all';
  const show = f => {
    filter = f;
    keys.forEach(k => k.setAttribute('aria-pressed', String(k.dataset.f === f)));
    draw(f);
  };
  keys.forEach(b => b.addEventListener('click', () => show(b.dataset.f)));
  if (d.can_control) edit = timedNotes(d, () => all, fresh => {
    // in the server's order (_log in roastcmd/debrief.py): by time, a note after what has the same time, no time last
    all = all.filter(x => x.kind !== 'note').concat(fresh);
    all.sort((a, b) => (T(a.t) ?? Infinity) === (T(b.t) ?? Infinity) ? 0 : (T(a.t) ?? Infinity) - (T(b.t) ?? Infinity));
    draw(filter);
  }, () => { if (filter !== 'all' && filter !== 'notes') show('all'); });
  draw('all');
}

// ---------------------------------------------------------------- notes with a time
const dateOf = ms => isoLocal(ms).slice(0, 10), timeOf = ms => isoLocal(ms).slice(11, 16);
// Not crypto.randomUUID: a phone opens this page over plain http, where browsers leave it out.
const newId = () => 'n-' + [...crypto.getRandomValues(new Uint8Array(12))].map(b => b.toString(16).padStart(2, '0')).join('');

// The form that adds, corrects and deletes the log's notes. `entries()` is the log on screen, `replace(notes)` puts the server's
// notes in it and `reveal()` leaves a filter that hides them. Returns what opens a note.
function timedNotes(d, entries, replace, reveal) {
  const form = $('noteForm'), fields = $('noteFields'), time = $('noteTime'), date = $('noteDay'), text = $('noteText'), msg = $('noteMsg');
  let id = null, was = null, start = '', keepT = null, dayTouched = false, busy = false;
  const say = (t, err) => { msg.textContent = t; msg.className = err ? 'why err' : 'why'; };
  const typed = () => JSON.stringify([time.value, date.value, text.value.trim()]);
  const dirty = () => !form.hidden && typed() !== start;
  const same = x => ({ t: x.t, text: x.text });
  edits.push(['log', dirty]);
  const editBtn = nid => $('log').querySelector(`[data-note="${CSS.escape(nid)}"]`);

  // The cook's own times, to tell which day a clock time belongs to when the cook ran past midnight. Not the alerts:
  // an old cook opened again can raise one days later. Nor the plan changes, which can be made before or after the cook.
  function span() {
    const ts = entries().filter(x => x.kind !== 'note' && x.kind !== 'alert' && x.kind !== 'plan' && x.t).map(x => T(x.t));
    if (ts.length) return [Math.min(...ts), Math.max(...ts)];
    const t = d.created ? new Date(d.created.slice(0, 19)).getTime() : Date.now();   // `created` is a clock time sent as UTC
    return [t, t];
  }
  function cookDate() {   // the day on which the typed time fits the cook, or null
    const [lo, hi] = span(), end = new Date(hi); end.setDate(end.getDate() + 1);
    let best = null, far = Infinity;
    for (const c = new Date(lo), stop = (c.setDate(c.getDate() - 1), end.getTime()); c.getTime() <= stop; c.setDate(c.getDate() + 1)) {
      const t = new Date(`${dateOf(c.getTime())}T${time.value}`).getTime(), off = t > Date.now() ? Infinity : Math.max(lo - t, t - hi, 0);
      if (off < far) { far = off; best = t; }
    }
    return best == null ? null : dateOf(best);
  }

  function open(x) {
    if (busy) return;
    if (dirty()) { say('Save or cancel this note first.', true); text.focus(); return; }
    id = x ? x.id : newId(); was = x ? same(x) : null;
    time.value = x ? timeOf(T(x.t)) : ''; date.value = dateOf(x ? T(x.t) : span()[0]); text.value = x ? x.text : '';
    dayTouched = !!x && date.value !== cookDate();   // a note put on another day than the cook's stays on it
    keepT = x && { t: x.t, shown: time.value + date.value };
    $('noteFormH').textContent = x ? 'Edit note' : 'Add a note';
    $('noteDelete').hidden = !x;
    $('noteAdd').hidden = true; form.hidden = false; say('');
    start = typed();
    (x ? text : time).focus();
  }
  function close(focusId) {
    form.hidden = true; $('noteAdd').hidden = false;
    ((focusId && editBtn(focusId)) || $('noteAddBtn')).focus();
  }
  // The time in the fields. An unchanged one goes back as it was saved: with its seconds, and its own zone.
  const when = () => keepT && keepT.shown === time.value + date.value ? keepT.t : isoLocal(new Date(`${date.value}T${time.value}`).getTime());

  async function send(path, body, done) {
    if (busy) return;
    if (FIXTURE) { say('Fixture mode: not saved'); return; }
    const back = document.activeElement;
    busy = fields.disabled = true; say(done.doing);
    let j = {}, r = null;
    try {
      r = await fetch(`/api/cooks/${encodeURIComponent(d.id)}/${path}`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Roast-Key': KEY }, body: JSON.stringify(body), signal: AbortSignal.timeout(15000) });
      j = await r.json().catch(() => ({}));
    } catch (err) { r = null; }
    busy = fields.disabled = false;
    if (j.timed_notes) replace(j.timed_notes);
    if (r && r.ok && j.ok) { done.then(); say(done.said); return; }
    if (r && r.status === 409 && j.timed_notes) {   // changed elsewhere: what is typed stays, and doing it again goes ahead
      const now = j.timed_notes.find(x => x.id === id);
      was = now ? same(now) : null;
      $('noteDelete').hidden = !now;
      say(now ? `Not ${done.verb}: this note has changed since you opened it and now reads as in the log. ${done.again}` : 'Not saved: this note was deleted since you opened it. Save it to add it again.', true);
    } else say(`Not ${done.verb}: ${!r ? 'server unreachable' : j.message || `the server answered ${r.status}`}`, true);
    (back && form.contains(back) && !back.hidden ? back : text).focus();
  }

  time.addEventListener('input', () => { if (!dayTouched && time.value) date.value = cookDate() ?? date.value; });
  date.addEventListener('input', () => { dayTouched = true; });
  form.addEventListener('input', () => say(''));
  form.addEventListener('submit', e => {
    e.preventDefault();
    if (!text.value.trim()) { say('Not saved: the note is empty', true); text.focus(); return; }
    const nid = id;
    send('timed_notes', { note: { id, t: when(), text: text.value }, was }, { verb: 'saved', doing: 'Saving…', said: 'Note saved', again: 'Save it again to replace that.', then: () => { reveal(); close(nid); } });
  });
  $('noteDelete').addEventListener('click', () => send('timed_notes/delete', { id, was }, { verb: 'deleted', doing: 'Deleting…', said: 'Note deleted', again: 'Delete it again to go ahead.', then: () => close() }));
  $('noteCancel').addEventListener('click', () => { const x = was && id; say(''); close(x); });
  $('noteAddBtn').addEventListener('click', () => open(null));
  window.addEventListener('beforeunload', e => { if (dirty()) e.preventDefault(); });
  $('noteAdd').hidden = false;
  return open;
}

// ---------------------------------------------------------------- crew (#221)
// Who took part. The names are the user's own text: they go in as text nodes and as input values only.
function crew(d) {
  const list = (d.roast && d.roast.crew) || [], msg = $('crewMsg');
  let unsaved = false;
  const say = (text, err) => { msg.textContent = text; msg.className = err ? 'err' : ''; unsaved = text === 'Not saved' || !!err; };
  const show = people => {
    $('crewText').textContent = people.length ? people.map(p => p.name).join(', ') : 'No one is credited on this cook.' + (d.can_control ? '' : ' Open the control link to add people.');
    $('crewText').classList.toggle('none', !people.length);
    $('crewText').hidden = false;
  };
  show(list);
  if (!d.can_control || !d.finished) return;   // the server refuses a cook that was not served
  const rows = $('crewRows');
  const fill = names => $('crewNames').replaceChildren(...names.map(n => h('option', { value: n })));
  const row = (p = { name: '' }) => {
    const name = h('input', { type: 'text', maxlength: '40', list: 'crewNames', 'aria-label': 'Name', autocomplete: 'off' });
    name.value = p.name;
    const del = h('button', { type: 'button', class: 'plain' }, 'Remove');
    const el = h('div', { class: 'crewrow' }, name, del);
    del.addEventListener('click', () => { el.remove(); say('Not saved'); });
    rows.append(el);
    return name;
  };
  fill(d.crew_names || []);
  list.forEach(row);
  $('crewForm').hidden = false;
  window.addEventListener('beforeunload', e => { if (unsaved) e.preventDefault(); });
  $('crewAdd').addEventListener('click', () => { if (rows.children.length < 12) row().focus(); say('Not saved'); });
  rows.addEventListener('input', () => say('Not saved'));
  $('crewForm').addEventListener('submit', async e => {
    e.preventDefault();
    if (FIXTURE) { say('Fixture mode: not saved'); return; }
    const people = [...rows.children].map(r => ({ name: r.querySelector('input').value.trim() })).filter(p => p.name);
    $('crewSave').disabled = true; say('Saving…');
    try {
      const r = await fetch(`/api/cooks/${encodeURIComponent(d.id)}/crew`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Roast-Key': KEY }, body: JSON.stringify({ crew: people }) });
      const j = await r.json().catch(() => ({}));
      if (r.ok && j.ok) { show(j.crew); fill(j.crew_names || []); say('Saved'); } else say(`Not saved: ${j.message || `the server answered ${r.status}`}`, true);
    } catch (err) { say('Not saved: server unreachable', true); }
    $('crewSave').disabled = false;
  });
}

function notes(d) {
  const box = $('notes'), msg = $('saveMsg');
  let saved = d.notes;
  if (!d.can_control) {
    $('notesText').textContent = saved || 'No notes. Open the control link to add some.';
    $('notesText').classList.toggle('none', !saved);
    $('notesText').hidden = false;
    return;
  }
  box.value = saved;
  $('notesForm').hidden = false;
  const dirty = () => box.value.trim() !== saved;
  const say = (text, err) => { msg.textContent = text; msg.className = err ? 'err' : ''; };
  box.addEventListener('input', () => say(dirty() ? 'Not saved' : ''));
  edits.push(['notes', dirty]);
  window.addEventListener('beforeunload', e => { if (dirty()) e.preventDefault(); });
  $('notesForm').addEventListener('submit', async e => {
    e.preventDefault();
    if (FIXTURE) { say('Fixture mode: not saved'); return; }
    $('saveBtn').disabled = true; say('Saving…');
    try {
      const r = await fetch(`/api/cooks/${encodeURIComponent(d.id)}/notes`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Roast-Key': KEY }, body: JSON.stringify({ text: box.value }) });
      const j = await r.json().catch(() => ({}));
      if (r.ok && j.ok) { saved = j.notes; say(dirty() ? 'Not saved' : 'Saved'); } else say(`Not saved: ${j.message || `the server answered ${r.status}`}`, true);
    } catch (err) { say('Not saved: server unreachable', true); }
    $('saveBtn').disabled = false;
  });
}

// Hand a fetched zip to the browser to save. The page is not told whether the file was saved.
async function saveZip(r) {
  const url = URL.createObjectURL(await r.blob());
  const name = /filename="([^"]+)"/.exec(r.headers.get('Content-Disposition') || '');
  h('a', { href: url, download: name ? name[1] : 'cook.zip' }).click();
  setTimeout(() => URL.revokeObjectURL(url), 60e3);   // some browsers read it after the click
}
async function refusal(r) {
  const j = await r.json().catch(() => null);
  return `Not downloaded: ${(j && j.message) || `the server answered ${r.status}`}`;
}

// The zip is fetched, not linked to: a link would put the control key in the address and the browser's history.
function exporter(d) {
  if (!d.can_control) return;   // the server gives the zip only to a page with the control key
  const msg = $('exportMsg'), say = (text, err) => { msg.textContent = text; msg.className = err ? 'err' : ''; };
  $('exportBox').hidden = false;
  $('shareLink').href = withKey('faq.html#share-cook');
  $('exportForm').addEventListener('submit', async e => {
    e.preventDefault();
    if (FIXTURE) { say('Fixture mode: not downloaded'); return; }
    const open = edits.filter(([, dirty]) => dirty()).map(([part]) => part);
    if (open.length) { say(`Not downloaded: save changes to ${open.join(' and ')} first`, true); return; }
    $('exportBtn').disabled = true; say('Preparing…');
    try {
      const r = await fetch(`/api/cooks/${encodeURIComponent(d.id)}/export?names=0`, { headers: { 'X-Roast-Key': KEY } });
      if (r.ok) { await saveZip(r); say('Download started'); } else say(await refusal(r), true);
    } catch (err) { say('Not downloaded: server unreachable', true); }
    $('exportBtn').disabled = false;
  });
}

// ---------------------------------------------------------------- chart
// Forecast pull time (y) against when the forecast was made (x), with its 80% window and the actual pull.
const STEPS = [5, 10, 15, 30, 60, 120, 240, 480];
function ticks(lo, hi, n) {
  const step = (STEPS.find(m => (hi - lo) / (m * MIN) <= n) || 720) * MIN, off = new Date(lo).getTimezoneOffset() * MIN, out = [];
  for (let t = Math.ceil((lo - off) / step) * step + off; t <= hi; t += step) out.push(t);
  return out;
}
function chart(box, d) {
  const pull = T(d.pull.t), half = T(d.accuracy.forecast && d.accuracy.forecast.computed_at);
  const pts = d.forecast.points.map(p => ({ t: T(p.computed_at), y: T(p.pull_time), lo: T(p.pull_time_lo) ?? T(p.pull_time), hi: T(p.pull_time_hi) ?? T(p.pull_time), err: p.error_min }));
  const x0 = T(d.start), x1 = Math.max(pull ?? 0, pts[pts.length - 1].t, x0 + 10 * MIN);
  const ys = pts.flatMap(p => [p.lo, p.hi]).concat(pull ?? []), pad = Math.max(5 * MIN, (Math.max(...ys) - Math.min(...ys)) * .06);
  const y0 = Math.min(...ys) - pad, y1 = Math.max(...ys) + pad;
  // a hole in the record (server off) is left open, not drawn across
  const runs = [];
  pts.forEach((p, i) => { if (!i || p.t - pts[i - 1].t > 15 * MIN) runs.push([]); runs[runs.length - 1].push(p); });
  box.setAttribute('aria-label', `Forecast pull time through the cook, from ${ampm(pts[0].y)} at the start to ${ampm(pts[pts.length - 1].y)} at the end`
    + (pull ? `. The actual pull was ${ampm(pull)}.` : '.') + ' Use the left and right arrow keys to read each point.');
  const tip = h('div', { class: 'tip', hidden: '' });
  let X, Y, cross, sel = -1;

  function draw() {
    const W = box.clientWidth, H = box.clientHeight, L = 46, R = 12, TOP = 10, B = 24;
    if (!W) return;
    X = t => L + (t - x0) / (x1 - x0) * (W - L - R); Y = v => TOP + (y1 - v) / (y1 - y0) * (H - TOP - B);
    const at = (p, k) => `${X(p.t).toFixed(1)},${Y(p[k]).toFixed(1)}`;
    const svg = s('svg', { 'aria-hidden': 'true' });
    for (const v of ticks(y0, y1, 5)) svg.append(s('line', { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: 'var(--grid)' }), s('text', { x: L - 8, y: Y(v) + 4, 'text-anchor': 'end' }, hm(v)));
    for (const v of ticks(x0, x1, W < 480 ? 4 : 8)) if (X(v) > L + 10 && X(v) < W - R - 14) svg.append(s('text', { x: X(v), y: H - 5, 'text-anchor': 'middle' }, hm(v)));
    for (const r of runs) svg.append(s('path', { d: 'M' + r.map(p => at(p, 'hi')).join('L') + 'L' + r.slice().reverse().map(p => at(p, 'lo')).join('L') + 'Z', fill: 'var(--rc-status-info)', 'fill-opacity': .22 }));
    if (pull) svg.append(s('line', { x1: L, x2: W - R, y1: Y(pull), y2: Y(pull), stroke: 'var(--ink2)', 'stroke-width': 1.5, 'stroke-dasharray': '6 4' }));
    for (const r of runs) svg.append(s('path', { d: 'M' + r.map(p => at(p, 'y')).join('L'), fill: 'none', stroke: 'var(--p1)', 'stroke-width': 2, 'stroke-linejoin': 'round', 'stroke-linecap': 'round' }));
    if (pts.length === 1) svg.append(dot(pts[0]));
    const hp = half && pts.find(p => p.t === half);
    if (hp) {
      // the label goes on the side of the line away from the actual pull, so neither covers the other
      const up = hp.y >= (pull ?? hp.y), edge = up ? hp.hi : hp.lo;
      svg.append(dot(hp), s('text', { x: X(hp.t), y: Y(edge) + (up ? -8 : 18), 'text-anchor': 'middle', style: 'fill:var(--ink)' }, 'Halfway'));
    }
    cross = s('line', { y1: TOP, y2: H - B, stroke: 'var(--ink3)', visibility: 'hidden' });
    svg.append(cross);
    box.replaceChildren(svg, tip);
    if (sel >= 0) show(sel);
  }
  const dot = p => s('circle', { cx: X(p.t), cy: Y(p.y), r: 5, fill: 'var(--p1)', stroke: 'var(--panel)', 'stroke-width': 2 });
  function show(i) {
    sel = i;
    tip.hidden = i < 0;
    cross.setAttribute('visibility', i < 0 ? 'hidden' : 'visible');
    if (i < 0) return;
    const p = pts[i], x = X(p.t);
    cross.setAttribute('x1', x); cross.setAttribute('x2', x);
    tip.replaceChildren(h('b', {}, `Pull ${ampm(p.y)}`), `Window ${hm(p.lo)}–${ampm(p.hi)}`, h('br'), ...(p.err == null ? [] : [`Error: ${errText(p.err)}`, h('br')]), `Made at ${ampm(p.t)}`);
    const w = tip.offsetWidth, W = box.clientWidth;
    tip.style.left = Math.max(0, x + 12 + w > W ? x - 12 - w : x + 12) + 'px';
    tip.style.top = Y(p.y) > box.clientHeight / 2 ? '8px' : box.clientHeight - tip.offsetHeight - 30 + 'px';
  }
  const near = e => { const x = e.clientX - box.getBoundingClientRect().left; let b = 0; pts.forEach((p, i) => { if (Math.abs(X(p.t) - x) < Math.abs(X(pts[b].t) - x)) b = i; }); show(b); };
  box.addEventListener('pointermove', near); box.addEventListener('pointerdown', near);
  box.addEventListener('pointerleave', () => show(-1)); box.addEventListener('blur', () => show(-1));
  box.addEventListener('keydown', e => {
    const to = { ArrowLeft: Math.max(0, sel - 1), ArrowRight: Math.min(pts.length - 1, sel + 1), Home: 0, End: pts.length - 1, Escape: -1 }[e.key];
    if (to != null) { e.preventDefault(); show(to); }
  });
  new ResizeObserver(draw).observe(box);
  if (redrawOnTheme) window.removeEventListener('rc-theme', redrawOnTheme);   // one listener, for the chart now on screen
  redrawOnTheme = draw; window.addEventListener('rc-theme', draw);   // the chart takes the new theme's colors at once
}

// ---------------------------------------------------------------- start
$('allLink').href = withKey('debrief.html');
const id = new URLSearchParams(location.search).get('cook');
(async () => {
  try {
    if (!id) { const r = await get('/api/cooks', f => f); renderList(r.cooks, r.can_control); return; }
    $('allLink').hidden = false;
    const d = await get(`/api/cooks/${encodeURIComponent(id)}/debrief`, f => f.debriefs[id]);
    if (!d) throw new Error('this cook is not in the fixture');
    renderDebrief(d);
  } catch (e) {
    console.warn(e);
    const what = id ? 'this cook' : 'the past cooks';
    status(e.said ? `Could not load ${what}: ${e.message}` : loadFailed(what), true);
  }
})();
