// Record (record.html): rank, latest, trophies and the monthly ribbons, from GET /api/awards (fixture: fixtures/awards.json).
// Shape, text and bar counts carry the meaning, color is only decoration. docs/VIEW_STATE.md "Awards".
import { loadFailed } from './words.js';
import { KEY, FIXTURE } from './state.js';
import { $, esc, withKey } from './util.js';
import { prefs } from './prefs.js';
import { badge } from './badges.js';

const GROUPS = ['service', 'accuracy', 'completion', 'craft', 'discipline'];
export function insignia(kind, count) {
  const marks = kind === 'bars'
    ? Array.from({ length: count }, (_, i) => `<rect class="rank-mark" x="16" y="${58 - i * 13 - 8}" width="52" height="8" rx="2"/>`).join('')
    : Array.from({ length: count }, (_, i) => `<polygon class="rank-mark" points="42,${60 - i * 22 - 18} 54,${60 - i * 22 - 8} 42,${60 - i * 22 + 2} 30,${60 - i * 22 - 8}"/>`).join('');
  return `<svg viewBox="0 0 84 84" aria-hidden="true"><circle cx="42" cy="42" r="40" fill="none" stroke="var(--line)" stroke-width="2"/>${kind === 'bars' ? marks : `<g transform="translate(0 ${count === 1 ? -4 : count === 2 ? 4 : 10})">${marks}</g>`}</svg>`;
}

const day = s => (s ? new Date(s + 'T12:00:00').toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' }) : '');
const lvlText = (t, n) => (t.levels.length > 1 ? `Level ${n} of ${t.levels.length}` : 'Earned');

function trophyCard(t) {
  const got = t.earned.length, top = t.levels.length;
  if (t.veiled) {
    return `<li class="trophy locked hiddenone">${badge(t.id, { group: t.group, veiled: true })}` +
      `<b>Hidden trophy</b><span class="lvl">Not yet earned</span><span class="rule">${esc(t.rule_text)}</span></li>`;
  }
  const last = t.earned[got - 1];
  const state = got ? (got === top ? (top > 1 ? `Complete: level ${top} of ${top}` : 'Earned') : `${lvlText(t, got)} earned`) : 'Not yet earned';
  const extra = t.progress ? `Next: ${esc(t.progress.detail)}` : '';
  return `<li class="trophy${got ? '' : ' locked'}">${badge(t.id, { group: t.group, levels: top, got })}<b>${esc(t.name)}${t.provisional ? ' <i class="tag">Provisional</i>' : ''}${t.hidden && !got ? ' <i class="tag">Hidden</i>' : ''}</b>` +
    `<span class="lvl">${esc(state)}${last ? ' · ' + esc(day(last.earned_on)) : ''}${extra && got < top ? '<br>' + extra : ''}</span>` +
    `<span class="rule">${esc(t.rule_text)}${t.provisional ? ' Its cut is still experimental.' : ''}${!got && t.progress ? ' ' + esc(t.progress.detail) + '.' : ''}</span></li>`;
}

const when = iso => new Date(iso + 'T12:00:00').toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' });
function seasonCard(c) {
  const lim = c.kind === 'limited', cur = c.current, got = c.editions.length;
  const latest = got ? c.editions[got - 1] : null;
  const span = cur.from === cur.to ? when(cur.from) : `${when(cur.from)} to ${when(cur.to)}`;
  const state = cur.state === 'earned' ? `Earned for ${esc(cur.label)}`
    : cur.state === 'open' ? `Open now: ${esc(span)}`
    : cur.state === 'closed' ? `Closed on ${esc(day(cur.to))}. It does not come back.`
    : `${lim ? 'Opens' : 'Next'}: ${esc(span)}`;
  const years = got ? `Earned ${c.editions.map(e => esc(e.label)).join(', ')}.` : (cur.state === 'closed' ? '' : 'Not yet earned.');
  return `<div class="card rec"><div class="trophy${got ? '' : ' locked'}" style="border:0;padding:0;background:none">` +
    `${badge(c.id, { group: lim ? 'limited' : 'season', got, year: latest ? latest.year : '' })}<b>${esc(c.name)} ${lim ? '<i class="tag">Limited edition</i>' : ''}</b>` +
    `<span class="period">${state}</span><span class="rule">${esc(c.rule_text)}</span></div><span class="hist">${years}</span></div>`;
}

const num = n => Number(n).toLocaleString(undefined, { maximumFractionDigits: 1 });
const plural = (n, one, many = one + 's') => `${num(n)} ${n === 1 ? one : many}`;

// Totals, cooks by cut and by month, and personal records. Only bests: nothing here says a cook fell short.
function renderStats(s) {
  const st = s || { totals: { cooks: 0, hours: 0, pounds: 0 }, by_cut: [], by_month: [], records: [] };
  const t = st.totals;
  $('tiles').innerHTML = [[num(t.cooks), 'counted cooks'], [num(t.hours), 'hours from roast in to pull'], [num(t.pounds), 'pounds roasted']]
    .map(([v, l]) => `<div><dt>${esc(l)}</dt><dd>${esc(v)}</dd></div>`).join('');
  // quiet: the run that is going, and the best one. Nothing says a run ended; with no current run only the best shows.
  const sk = st.streak || { best: 0, current: 0 };
  $('streakLine').hidden = !sk.best;
  $('streakLine').textContent = sk.best ? (sk.current ? `Weekly streak: ${plural(sk.current, 'week')} now. Best: ${plural(sk.best, 'week')}.` : `Weekly streak, best: ${plural(sk.best, 'week')}.`) : '';
  $('byCut').innerHTML = st.by_cut.length ? st.by_cut.map(c => `<li><b>${esc(c.name)}</b><span class="cut-n">${plural(c.cooks, 'cook')} · ${num(c.pounds)} lb</span>` +
    (c.avg_error_min == null ? '' : `<span class="cut-d">forecast: average miss ${num(c.avg_error_min)} min (${plural(c.forecast_cooks, 'cook')})</span>`) + '</li>').join('')
    : '<li class="rc-empty">No counted cooks yet.</li>';
  $('byMonth').innerHTML = st.by_month.length ? [...st.by_month].reverse().map(m => `<li><b>${esc(m.label)}</b><span>${plural(m.cooks, 'cook')}</span></li>`).join('')
    : '<li class="rc-empty">No counted cooks yet.</li>';
  $('bests').innerHTML = st.records.length ? st.records.map(r => {
    const link = r.cook_id ? ` <a href="${esc(withKey('debrief.html?cook=' + encodeURIComponent(r.cook_id)))}">${esc(r.label || 'See the cook')}</a>` : '';
    return `<li><b>${esc(r.name)}</b><em>${esc(r.text)}${link}</em><span>${esc(r.id === 'busiest-month' ? '' : day(r.earned_on))}</span></li>`;
  }).join('') : '<li class="rc-empty">Records appear after your first counted cook.</li>';
}

// Each group's share of its trophy levels, with its tier in words (Bronze, Silver, Gold) and what is left for the next one. Platinum is Gold in all five.
function renderGroups(groups, pl) {
  $('groups').innerHTML = groups.map(g => {
    const tier = g.tier ? ` <i class="tag">${esc(g.tier.name)}</i>` : '';
    const next = g.next ? `${plural(g.next.left, 'more level')} to ${esc(g.next.name)}.` : (g.levels_earned >= g.levels_total ? 'All levels earned.' : 'Gold reached.');
    return `<li><b>${esc(g.name)}${tier}</b><span class="gn">${num(g.levels_earned)} of ${plural(g.levels_total, 'level')}</span>` +
      `<div class="meter" role="img" aria-label="${esc(g.name)}: ${g.percent}% of levels earned"><i style="width:${g.percent}%"></i></div><span class="gnext">${next}</span></li>`;
  }).join('');
  $('platinum').textContent = !pl ? '' : pl.earned ? `Platinum earned ${day(pl.earned_on)}. Gold in all five groups.`
    : `Platinum: ${pl.rule_text} ${pl.groups_gold} of ${pl.groups_total} groups at Gold so far.`;
}

// a holiday or limited edition is drawn with its own shape and the year of the edition that cook earned
export function latestBadge(a, e) {
  const s = (a.seasonal || []).find(c => c.id === e.id), ed = s && s.editions.find(x => x.cook_id === e.cook_id);
  return badge(e.id, { group: s ? (s.kind === 'limited' ? 'limited' : 'season') : e.group, levels: e.levels, got: e.level, recurring: (a.recurring || []).some(c => c.id === e.id), year: ed ? ed.year : '' });
}

export function render(a) {
  $('msg').textContent = '';
  for (const id of ['rankSec', 'groupSec', 'numSec', 'bestSec', 'latestSec', 'progSec', 'permSec', 'recSec', 'seaSec', 'whySec']) $(id).hidden = false;
  const r = a.rank;
  const nxt = r.next;
  const pct = nxt ? Math.min(100, Math.round(100 * (a.counted_cooks - (previous(r, a))) / Math.max(1, nxt.need - previous(r, a)))) : 100;
  $('rank').innerHTML = `<div class="rankcard">${insignia(r.insignia.kind, r.insignia.count)}<div><h3>${esc(r.name)}</h3>` +
    `<p>${a.counted_cooks} counted cook${a.counted_cooks === 1 ? '' : 's'}. ${r.insignia.count} ${r.insignia.kind === 'bars' ? 'bar' : 'diamond'}${r.insignia.count === 1 ? '' : 's'}.</p>` +
    (nxt ? `<p>${nxt.left} more counted cook${nxt.left === 1 ? '' : 's'} to ${esc(nxt.name)}.</p><div class="meter" role="img" aria-label="${pct}% of the way to ${esc(nxt.name)}"><i style="width:${pct}%"></i></div>` : '<p>Highest rank.</p>') +
    '</div></div>' + (a.counted_cooks ? '' : '<p class="rc-empty">See "How a cook counts" below.</p>');
  renderGroups(a.groups || [], a.platinum);
  renderStats(a.stats);
  $('latest').innerHTML = a.latest.length ? a.latest.map(e =>
    `<li class="withbadge">${latestBadge(a, e)}<b>${esc(e.name)}</b><em>${e.levels > 1 ? 'Level ' + e.level + ' of ' + e.levels : 'Earned'}${e.period ? ' · ' + esc(e.period) : ''}</em><span>${esc(day(e.earned_on))}</span></li>`).join('')
    : '<li class="rc-empty">Nothing earned yet.</li>';
  $('prog').innerHTML = a.in_progress.length ? a.in_progress.map(t =>
    `<li><b>${esc(t.name)}</b><em>${esc(t.progress.detail)}</em><span>${lvlText(t, t.progress.level)}</span></li>`).join('')
    : '<li class="rc-empty">Nothing in progress yet.</li>';
  $('perm').innerHTML = GROUPS.map(g => {
    const mine = a.trophies.filter(t => t.group === g);
    return mine.length ? `<div class="group"><h3>${g}</h3><ul class="trophies">${mine.map(trophyCard).join('')}</ul></div>` : '';
  }).join('');
  $('rec').innerHTML = a.recurring.map(c => {
    const done = c.this_period.earned;
    return `<div class="card rec"><div class="trophy${c.periods_earned ? '' : ' locked'}" style="border:0;padding:0;background:none">${badge(c.id, { group: c.group || 'service', levels: c.top, got: c.this_period.level, earned: c.periods_earned > 0, recurring: true })}` +
      `<b>${esc(c.name)}</b><span class="period">${esc(c.period.label)}: ${done ? 'earned' : esc(c.this_period.detail)}</span>` +
      `<span class="rule">${esc(c.rule_text)}</span></div><span class="hist">Earned in ${c.periods_earned} ${c.period.kind}${c.periods_earned === 1 ? '' : 's'} so far.</span></div>`;
  }).join('');
  $('sea').innerHTML = (a.seasonal || []).map(seasonCard).join('');
  const cp = a.custom_pull || [];
  $('customPull').hidden = !cp.length;
  $('customPullSum').textContent = `${cp.length} counted cook${cp.length === 1 ? '' : 's'} with a custom pull temperature`;
  $('customPullWhy').textContent = cp.length ? cp[0].why : '';
  $('customPullList').innerHTML = cp.map(c => `<li>${esc(c.label || c.cook_id)}</li>`).join('');
  const sk = a.skipped;
  $('skipped').hidden = !sk.length;
  $('skippedSum').textContent = `${sk.length} cook${sk.length === 1 ? '' : 's'} did not count`;
  $('skippedList').innerHTML = sk.map(s => `<li>${esc(s.label || s.cook_id)}: ${esc(s.why)}</li>`).join('');
}

// the cooks needed for the rank we are on, to draw the bar from this rank to the next
const RANK_NEED = { cadet: 0, cook: 3, 'senior-cook': 8, 'roast-officer': 15, lieutenant: 25, commander: 40, 'fleet-commander': 60 };
export const previous = r => RANK_NEED[r.id] ?? 0;

async function load() {
  const r = FIXTURE ? await fetch('fixtures/awards.json') : await fetch('/api/awards' + (prefs.revealHidden ? '?reveal=hidden' : ''), { headers: KEY ? { 'X-Roast-Key': KEY } : {} });
  if (!r.ok) throw new Error('HTTP ' + r.status);
  return r.json();
}

let shown = null, asked = 0;        // the reveal setting the page on screen was fetched with, and which fetch is the latest
function refresh() {
  const seq = ++asked;
  load().then(a => { if (seq === asked) render(a); }, e => { if (seq === asked) $('msg').textContent = loadFailed('the record'); });
}
if (document.getElementById('rank')) {
  shown = prefs.revealHidden;
  refresh();
  // Settings opened on this page, or another tab, turns reveal on or off: fetch the awards again so the names follow without a reload
  window.addEventListener('rc-prefs', () => { if (prefs.revealHidden !== shown) { shown = prefs.revealHidden; refresh(); } });
}
