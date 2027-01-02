// Opens an award from the Record page in a dialog, as a large picture. An award or a level not yet earned shows REDACTED and loads
// no picture.
import { MEDALS, metalOf, pictureOf, topReached } from './badges.js';
import { redact, burst } from './redact.js';
import { hiddenName, hiddenRule } from './redact-words.js';
import { esc } from './util.js';

const fmt = (s, month) => new Date(s + 'T12:00:00').toLocaleDateString(undefined, { month, day: 'numeric', year: 'numeric' });
const GROUP = { season: 'Holiday edition', limited: 'Limited edition', hidden: 'Classified', honor: 'Top honor' };
const info = new Map();   // award id: name, rule, group, levels, got, dates (by level), next, note, needs

function learn(a) {
  info.clear();
  for (const t of a.trophies) {
    info.set(t.id, { name: t.veiled ? 'Hidden trophy' : t.name, rule: t.rule_text, group: t.veiled ? 'hidden' : t.group, levels: t.levels.length, got: t.earned.length,
      needs: t.veiled ? null : t.levels.map(l => l.need), dates: t.earned.map(e => e.earned_on), next: t.progress?.detail });
  }
  for (const c of a.recurring) {
    const dates = [];
    for (const h of c.history) dates[h.level - 1] = h.earned_on;      // oldest first, so the last time each level was reached
    const now = c.this_period.earned ? '' : `${c.period.label}: ${c.this_period.detail}.`;
    info.set(c.id, { name: c.name, rule: c.rule_text, group: c.group || 'service', levels: c.top, got: topReached(c), dates,
      note: [c.periods_earned ? `Earned in ${c.periods_earned} ${c.period.kind}${c.periods_earned === 1 ? '' : 's'} so far.` : '', now].filter(Boolean).join(' ') });
  }
  for (const c of a.seasonal || []) {
    const ed = c.editions[c.editions.length - 1];
    info.set(c.id, { name: c.name, rule: c.rule_text, group: c.kind === 'limited' ? 'limited' : 'season', levels: 1, got: ed ? 1 : 0, dates: ed ? [ed.earned_on] : [] });
  }
  const p = a.platinum;
  if (p) info.set('platinum', { name: p.name, rule: p.rule_text, group: 'honor', levels: 1, got: p.earned ? 1 : 0, dates: [p.earned_on], next: `${p.groups_gold} of ${p.groups_total} groups at Gold` });
}

const dlg = document.createElement('dialog');
dlg.className = 'trophy-dlg';
dlg.setAttribute('aria-labelledby', 'tdName');
dlg.innerHTML = `<div class="td-stage"><img class="td-pic" alt="" hidden><canvas class="redact" role="img" aria-label="Redacted: not yet earned"></canvas></div>
<div class="td-info"><p class="td-group" id="tdGroup"></p><h2 id="tdName" tabindex="-1" autofocus aria-live="polite"></h2><div class="td-levels" id="tdLevels" role="group" aria-label="Levels"></div><p class="td-state" id="tdState" aria-live="polite"></p><p class="td-rule" id="tdRule"></p>
<div class="td-acts"><button type="button" class="btn" id="tdPrev">Previous</button><button type="button" class="btn" id="tdNext">Next</button><button type="button" class="btn" id="tdClose">Close</button></div></div>`;
document.body.append(dlg);
const $ = id => document.getElementById(id);
const pic = dlg.querySelector('.td-pic'), secret = dlg.querySelector('.redact');
let cur = null, from = null, opener = null;   // cur: the award on show, {id, level, date: the day, when it is not the last one}

function draw() {
  const { id, level } = cur, t = info.get(id), earned = level <= t.got, hidden = t.group === 'hidden', date = cur.date || t.dates[level - 1];
  $('tdGroup').textContent = GROUP[t.group] || t.group[0].toUpperCase() + t.group.slice(1);
  if (hidden) { $('tdName').innerHTML = hiddenName(id); $('tdRule').innerHTML = hiddenRule(id); } else { $('tdName').textContent = t.name; $('tdRule').textContent = t.rule; }
  $('tdLevels').innerHTML = t.levels > 1 && !hidden ? Array.from({ length: t.levels }, (_, i) =>
    `<button type="button" class="td-lv ${i < t.got ? metalOf(t.levels, i + 1) : ''}" data-l="${i + 1}" aria-pressed="${i + 1 === level}"><i></i>Level ${i + 1}${t.needs ? `<small>${esc(t.needs[i])}</small>` : ''}</button>`).join('') : '';
  $('tdState').textContent = (earned ? [date ? `Earned ${fmt(date, 'long')}.` : 'Earned.', t.note]
    : ['Not yet earned.', t.next && level === t.got + 1 ? `Progress: ${t.next}.` : '', t.note]).filter(Boolean).join(' ');
  dlg.classList.toggle('secret', !earned);
  dlg.classList.toggle('classified', hidden);
  pic.hidden = !earned;
  if (!earned) { redact(secret, { every: [3000, 4600], first: 0 }); burst(secret); return; }
  pic.classList.toggle('medal', MEDALS.has(id));
  pic.src = pictureOf(id, t.levels, level);
}

function open(btn) {
  const t = info.get(btn.dataset.award);
  if (!t) return;
  cur = { id: btn.dataset.award, level: +btn.dataset.level || 1, date: btn.dataset.date };
  from = btn;
  draw();                                // first, so the dialog opens with its name and the focus has somewhere to stay
  if (!dlg.open) { opener = btn; dlg.showModal(); }
}
// Previous and Next follow the page, and an award that is also in "Latest" comes once
const buttons = () => [...document.querySelectorAll('main .coin')].filter((b, i, all) => all.findIndex(x => x.dataset.award === b.dataset.award) === i);
const move = n => { const all = buttons(), i = all.findIndex(b => b.dataset.award === cur.id); if (all.length) open(all[(i + n + all.length) % all.length]); };

document.addEventListener('click', e => { const b = e.target.closest('main .coin'); if (b) open(b); });
$('tdLevels').addEventListener('click', e => {
  const b = e.target.closest('[data-l]');
  if (!b) return;
  cur = { id: cur.id, level: +b.dataset.l };
  draw();
  $('tdLevels').querySelector(`[data-l="${cur.level}"]`)?.focus();   // the buttons were drawn again
});
$('tdPrev').onclick = () => move(-1);
$('tdNext').onclick = () => move(1);
$('tdClose').onclick = () => dlg.close();
dlg.addEventListener('click', e => { if (e.target === dlg) dlg.close(); });
dlg.addEventListener('close', () => {
  if (dlg.open) return;   // this event comes late: another award may be open by now
  cur = null;
  // the browser has given the focus back to the button that opened the dialog; go on to the award last shown, unless the person moved first
  if (document.activeElement === opener || document.activeElement === document.body) from?.focus({ preventScroll: true });
});

// called each time the page is drawn: what the dialog says, and the glitch on the awards not yet earned
export function attach(a) {
  learn(a);
  document.documentElement.dataset.awards = 'ready';
  if (dlg.open && !info.has(cur?.id)) dlg.close();
  for (const b of document.querySelectorAll('main .coin')) {
    const c = b.querySelector('.redact');
    if (!c) continue;
    redact(c);
    for (const k of ['pointerenter', 'focus']) b.addEventListener(k, () => burst(c));
  }
}
