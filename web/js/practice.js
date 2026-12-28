// Practice cooks on the setup page: the planned roast simulated many times, to see how far the finish can move and whether
// to put the roast in earlier. Each cook can borrow the trouble of one of the cooking stories (scenarios/stories/), which can
// be read here. The cooks come from POST /api/practice_cooks and are drawn as they arrive.
import { practiceCooks, getStories } from './commands.js';
import { MIN, T, ampm, durHM, esc, withKey } from './util.js';

const COOKS = 42;                        // in a run, however many stories there are
const L = 54, R = 14, HOUR = 60 * MIN;   // side margins of the charts (px)
const TEMP_OFF = 5;                      // pulled this far from the pull temperature = not what was planned
const LONG_DELAY = 10;                   // min; a trouble that costs less is not worth a line

// Always on the panel, whatever the results (#283). What the numbers are not is in the FAQ. Never trim the last line.
const LIMITS = () => `<p>Simulated roasts, not a forecast. <a class="lnk" href="${esc(withKey('faq.html'))}#practice-cooks" target="_blank" rel="noopener">How practice cooks work</a></p>
  <p class="safety">Not a food-safety check. Before serving, confirm the final temperature in the thickest part with a thermometer you trust.</p>`;

// plan(): what Start would send, or null. off: no server to run them on, so no panel.
export function mountPractice(el, { plan, off }) {
  if (off) return { reset() {}, allow() {} };
  el.hidden = false;
  el.innerHTML = `<h2>Practice cooks</h2>
    <div class="seg" data-mode role="group" aria-label="Kind of practice cooks"><button type="button" data-v="stories">With a story</button><button type="button" data-v="everyday">Everyday</button></div>
    <p class="sub" data-lead></p>
    <div class="go"><button type="button" class="s" data-run>Run ${COOKS} practice cooks</button><small data-msg role="status"></small></div>
    <p class="girthWarn" data-notes role="status" hidden></p>
    <div data-out hidden>
      <div class="pcans" data-answer></div>
      <figure data-readyfig><figcaption data-cap="ready"></figcaption><svg data-svg="ready" role="img"></svg></figure>
      <div class="pcpick"><button type="button" data-step="-1" aria-label="Previous practice cook">‹</button>
        <div data-one aria-live="polite"></div><button type="button" data-step="1" aria-label="Next practice cook">›</button></div>
    </div>
    <div class="pclimits">${LIMITS()}</div>
    <details data-more><summary>Details</summary>
      <div data-stories hidden></div>
      <div data-all hidden>
        <figure><figcaption>Simulated center temperature</figcaption><svg data-svg="meat" role="img"></svg></figure>
        <figure data-ovenfig><figcaption>Oven set point</figcaption><svg data-svg="oven" role="img"></svg></figure>
        <h3>All practice cooks</h3><div class="pcscroll"><table class="tbl"><thead data-head></thead><tbody data-rows></tbody></table></div>
      </div>
    </details>
    <dialog class="story" aria-labelledby="storyTitle"></dialog>`;
  const q = s => el.querySelector(s), dlg = q('dialog');
  let mode = 'stories', stories = [], head = null, cooks = [], better = null, sel = null, abort = null, W = 640, can = false, busy = false, finished = false;
  let place = null;   // center temperature chart: (cook minute, temp) -> [x, y]

  const at = (c, min) => T(head.t_in) + (c.start_min + min) * MIN;
  const out = c => c.pull_min != null;
  // not_safe is the server's, from the rule behind the app's NOT SAFE warning
  const tempOff = c => (c.not_safe ? 'unsafe' : c.pull_f < head.pull_temp_f - TEMP_OFF ? 'under' : c.pull_f > head.pull_temp_f + TEMP_OFF ? 'over' : '');
  const onTime = c => c.early_min != null && c.early_min >= 0 && !c.not_safe;     // as presim.on_time
  const story = id => stories.find(s => s.id === id);

  function idle() {
    q('[data-mode]').querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', b.dataset.v === mode));
    q('[data-lead]').textContent = mode === 'stories' ? 'Each practice cook simulates your roast with the trouble from one story.'
      : 'Each practice cook simulates your roast with small differences in the meat and the oven.';
    gate(); list();
  }
  const say = t => { q('[data-msg]').textContent = t; };
  const WHY = ['This screen is view only. Open the control link to run practice cooks.', 'Finish or close the current cook first. Practice cooks are off so they can\'t slow it.'];
  const why = () => (!can ? WHY[0] : busy ? WHY[1] : '');
  function gate() {   // who may press the button, and why not
    const now = q('[data-msg]').textContent;
    q('[data-run]').disabled = !!abort || !!why(); q('[data-run]').hidden = finished;
    if (why() ? !abort && !finished : WHY.includes(now)) say(why());
  }
  function allow(canRun, cooking) { if (canRun !== can || cooking !== busy) { can = canRun; busy = cooking; gate(); } }
  function reset() {   // the plan changed: these cooks were for another one
    if (abort) abort.abort();
    abort = null; head = null; cooks = []; better = null; sel = null; finished = false;
    for (const k of ['out', 'all', 'notes']) q(`[data-${k}]`).hidden = true;
    q('[data-lead]').hidden = false;
    say(''); idle();
  }

  async function start() {
    if (abort || why()) return;
    const p = plan();
    if (!p) { say('Enter the weight and the pull temperature first.'); return; }
    if (mode === 'stories' && !p.plan.dinner_time) { say('Set a dinner time first, or choose Everyday.'); return; }
    reset();
    const mine = abort = new AbortController();
    gate(); say('Starting…');
    try {
      await practiceCooks({ roast: p.roast, plan: p.plan, n: COOKS, stories: mode === 'stories' }, x => {
        if (mine !== abort) return;
        if (!head) { head = x; q('[data-notes]').textContent = x.notes.join(' '); q('[data-notes]').hidden = !x.notes.length; return; }
        if (x.earlier_min) { better = x; return; }
        cooks.push(x);
        cooks.sort((a, b) => a.seed - b.seed);
        say(cooks.length < head.n ? `${cooks.length} of ${head.n} done` : 'Trying an earlier start…');
        draw();
      }, mine.signal);
      if (mine !== abort) return;
      // the same plan gives the same cooks, so there is nothing to run again until it changes
      finished = true; say('Change the plan to run them again.'); draw();
    } catch (e) {
      if (mine !== abort) return;   // replaced by a newer run, or the plan changed
      console.error(e); say(head ? `Practice cooks stopped: ${e.message}.`      // before the first line nothing has started: say only why
        : e instanceof TypeError ? 'Could not reach the server. Check that it is running, then try again.' : `${e.message}.`);
    }
    abort = null; gate();
  }

  // ---------------------------------------------------------------- the answer
  const mins = m => (m < 59.5 ? `${Math.round(m)} min` : durHM(m));
  const share = (xs, p) => xs[Math.round(p * (xs.length - 1))];
  function span(a, b) {   // minutes before dinner, the earliest and the latest
    const side = m => (Math.round(m) > 0 ? 'before' : 'after'), t = m => mins(Math.abs(m)), zero = m => !Math.round(m);
    if (zero(a) && zero(b)) return 'at dinner time';
    if (zero(b)) return `between ${t(a)} before dinner and dinner time`;
    if (zero(a)) return `between dinner time and ${t(b)} after it`;
    return side(a) === side(b) ? `between ${t(a)} and ${t(b)} ${side(a)} dinner` : `between ${t(a)} before and ${t(b)} after dinner`;
  }
  function answer() {
    const n = cooks.length, done = cooks.filter(c => out(c) && !c.not_safe), unsafe = cooks.filter(c => c.not_safe).length, lines = [];
    const who = `8 of 10 ${unsafe ? 'of the other cooks' : 'cooks'}`;
    if (unsafe) {
      lines.push(`<b>NOT SAFE:</b> ${unsafe} of ${n} were pulled too early and may never reach ${head.safe_temp_f}°F.${head.notes.length ? '' : ' Before you pull, check the center with a second thermometer.'}`);
    }
    if (done.length && !head.dinner) {
      const m = done.map(c => c.pull_min).sort((a, b) => a - b);
      lines.push(`<b>${who} reach ${head.pull_temp_f}°F in ${durHM(share(m, .1))} to ${durHM(share(m, .9))}.</b> Set a dinner time to see when to put the roast in.`);
    } else if (done.length) {
      const e = done.map(c => c.early_min).sort((a, b) => b - a), base = cooks.filter(onTime).length;
      lines.push(`<b>${who} finish ${span(share(e, .1), share(e, .9))}.</b>`);
      if (finished) {
        lines.push(better && better.on_time > base
          ? `Put the roast in at ${ampm(T(head.t_in) - better.earlier_min * MIN)}, ${mins(better.earlier_min)} earlier, and ${better.on_time} of ${n} finish by dinner instead of ${base}.`
          : `${base} of ${n} finish by dinner when the roast goes in ${head.starts_now ? 'now. The planned start has passed' : `at ${ampm(T(head.t_in))}`}.`);
        const cost = by(c => c.delay_min != null).map(([s, cs]) => [s, cs.reduce((a, c) => a + c.delay_min, 0) / cs.length]).sort((a, b) => b[1] - a[1])[0];
        if (cost && cost[1] >= LONG_DELAY) lines.push(`Biggest delay: ${esc(low(cost[0].trouble))}, ${mins(cost[1])} on average.`);
      }
    }
    const off = c => out(c) && ['under', 'over'].includes(tempOff(c)), nOff = cooks.filter(off).length;
    if (finished && nOff) {
      const top = by(off).sort((a, b) => b[1].length - a[1].length).slice(0, 2).map(([s]) => esc(low(s.trouble)));
      lines.push(`${nOff} of ${n} were pulled more than ${TEMP_OFF}°F off the plan${top.length ? `. Most often: ${top.join(', ')}` : ''}.`);
    }
    const never = cooks.filter(c => !out(c)).length;
    if (never) lines.push(`${never} of ${n} never reached ${head.pull_temp_f}°F.`);
    q('[data-answer]').innerHTML = lines.map(x => `<p>${x}</p>`).join('');
  }
  const low = s => s.replace(/^./, x => x.toLowerCase());
  const by = f => stories.map(s => [s, cooks.filter(c => c.story === s.id && f(c))]).filter(([, cs]) => cs.length);

  // ---------------------------------------------------------------- drawing
  function draw() {
    const all = cooks.filter(out), dinner = head.dinner != null;
    q('[data-lead]').hidden = true; q('[data-out]').hidden = false; q('[data-all]').hidden = !all.length;
    W = q('[data-out]').clientWidth || W;
    answer();
    q('[data-readyfig]').hidden = !dinner || !all.length;
    if (all.length) { if (dinner) drawReady(all); drawCurves(all, dinner); }
    list(); one(); table();
  }

  const svg = (k, h, body, label) => { const s = q(`[data-svg=${k}]`); s.setAttribute('viewBox', `0 0 ${W} ${h}`); s.setAttribute('aria-label', label); s.innerHTML = body; };
  const unit = y => `<text class="t" x="10" y="${y}" text-anchor="middle" transform="rotate(-90 10 ${y})">°F</text>`;   // up the side of a temperature chart
  function ticks(a, b, x, y0, y1) {   // hour (or half-hour) ticks between two times
    let s = '';
    const step = (b - a > 3.5 * HOUR ? (b - a > 7 * HOUR || W < 420 ? 2 : 1) * HOUR : HOUR / 2), d = new Date(a); d.setMinutes(0, 0, 0);
    for (let t = d.getTime(); t <= b; t += step) if (t >= a) s += `<line class="g" x1="${x(t)}" x2="${x(t)}" y1="${y0}" y2="${y1}"/><text class="t" x="${x(t)}" y="${y1 + 15}" text-anchor="middle">${ampm(t).replace(':00', '')}</text>`;
    return s;
  }

  // when each cook is finished, against its own dinner time (stories move it): one mark a cook, in 10 min columns
  function drawReady(all) {
    const BIN = 10, v = all.map(c => -c.early_min), a = Math.min(...v, 0) - 2 * BIN, b = Math.max(...v, 0) + 3 * BIN;
    const x = m => R + (m - a) / (b - a) * (W - 2 * R), cols = new Map();
    for (const c of all) { const i = Math.ceil(-c.early_min / BIN) - 1; cols.set(i, [...(cols.get(i) || []), c]); }
    const gap = Math.min(14, (W - 2 * R) * BIN / (b - a)), d = gap - 2, y = 12 + Math.max(...[...cols.values()].map(m => m.length)) * gap;
    let s = `<line class="g" x1="${R}" x2="${W - R}" y1="${y}" y2="${y}"/>`, g = '';
    for (const [bin, cs] of cols) cs.forEach((c, j) => {
      const cx = x((bin + .5) * BIN), cy = y - gap * (j + .5), t = `<title>${esc(summary(c))}</title>`;
      s += tempOff(c) ? `<rect class="d temp" data-c="${c.seed}" x="${cx - d / 2}" y="${cy - d / 2}" width="${d}" height="${d}">${t}</rect>`
        : `<circle class="d${c.early_min < 0 ? ' late' : ''}" data-c="${c.seed}" cx="${cx}" cy="${cy}" r="${d / 2}">${t}</circle>`;
    });
    const step = b - a > 200 || W < 420 ? 60 : 30;
    for (let m = Math.ceil(a / step) * step; m <= b; m += step) g += `<line class="${m ? 'g' : 'din'}" x1="${x(m)}" x2="${x(m)}" y1="${m ? 10 : 2}" y2="${y}"/><text class="t" x="${x(m)}" y="${y + 15}" text-anchor="middle">${m ? (m > 0 ? '+' : '−') + (Math.abs(m) % 60 ? Math.abs(m) + ' min' : Math.abs(m) / 60 + ' h') : 'dinner'}</text>`;
    svg('ready', y + 22, g + s, 'Finish time of each practice cook, compared with its dinner time');
    q('[data-cap=ready]').innerHTML = 'Finish time, compared with dinner <span>· <i class="k late"></i> late, <i class="k temp"></i> pulled at the wrong temperature</span>';
  }

  // center temperature and oven set point, on the same clock
  function drawCurves(all, steered) {
    const rs = all.map(c => [c, c]), a = T(head.t_in), b = Math.max(...rs.map(([c, r]) => at(c, r.pull_min))) + 10 * MIN;
    const x = t => L + (t - a) / (b - a) * (W - L - R), H = 190, top = 10, pull = head.pull_temp_f;
    const lo = Math.floor(Math.min(...rs.map(([, r]) => r.curve[0][1])) / 10) * 10, hi = Math.max(pull, ...rs.map(([, r]) => r.pull_f)) + 4;
    const y = f => H - (f - lo) / (hi - lo) * (H - top), pt = p => p.map(v => v.toFixed(1)).join(',');
    place = (c, m, f) => [x(at(c, m)), y(f)];
    let s = ticks(a, b, x, top, H);
    for (let f = lo + 20; f < pull - 9; f += 20) s += `<line class="g" x1="${L}" x2="${W - R}" y1="${y(f)}" y2="${y(f)}"/><text class="t" x="${L - 6}" y="${y(f) + 4}" text-anchor="end">${f}°</text>`;
    s += `<line class="pull" x1="${L}" x2="${W - R}" y1="${y(pull)}" y2="${y(pull)}"/><text class="t" x="${L - 6}" y="${y(pull) + 4}" text-anchor="end">${pull}°</text>`;
    for (const [c, r] of rs) s += `<polyline class="m" data-c="${c.seed}" points="${r.curve.map(([m, f]) => pt(place(c, m, f))).join(' ')}"/>`;
    s += unit((top + H) / 2);
    svg('meat', H + 22, s, 'Center temperature in each practice cook');

    q('[data-ovenfig]').hidden = !steered;
    if (!steered) return;
    const sps = rs.flatMap(([, r]) => r.sets.map(p => p[1])), h = 120, min = Math.min(...sps), max = Math.max(...sps), pad = Math.max(10, (max - min) * .1);
    const anyOff = rs.some(([, r]) => r.out), floor = anyOff ? h - 24 : h, yo = f => (f == null ? h - 6 : floor - (f - min + pad) / (max - min + 2 * pad) * (floor - 8));
    let o = ticks(a, b, x, 8, h), prev = Infinity;
    for (const f of [...new Set([min, rs[0][1].sets[0][1], max])].sort((p, r) => p - r)) {
      o += `<line class="g" x1="${L}" x2="${W - R}" y1="${yo(f)}" y2="${yo(f)}"/>`;
      if (prev - yo(f) > 13) { o += `<text class="t" x="${L - 6}" y="${yo(f) + 4}" text-anchor="end">${f}°</text>`; prev = yo(f); }
    }
    if (anyOff) o += `<text class="t" x="${L - 6}" y="${h - 2}" text-anchor="end">off</text>`;
    for (const [c, r] of rs) {
      const dial = m => r.sets.filter(p => p[0] <= m).pop()[1];
      let st = r.sets.filter(([m]) => m < r.pull_min);
      if (r.out && r.out[0] < r.pull_min) st = [...st.filter(([m]) => m < r.out[0] || m > r.out[2]), [r.out[0], null], ...(r.out[2] < r.pull_min ? [[r.out[2], dial(r.out[2])]] : [])].sort((p, v) => p[0] - v[0]);
      const pts = st.flatMap(([m, sp], i) => [[m, sp], [i + 1 < st.length ? st[i + 1][0] : r.pull_min, sp]]);
      o += `<polyline class="o" data-c="${c.seed}" points="${pts.map(([m, f]) => pt([x(at(c, m)), yo(f)])).join(' ')}"/>`;
    }
    o += unit(h / 2);
    svg('oven', h + 22, o, 'Oven set point in each practice cook');
  }

  // ---------------------------------------------------------------- one cook, in words
  const moved = by => (by ? `${mins(Math.abs(by))} ${by > 0 ? 'later' : 'earlier'} than first planned` : 'back to the first plan');
  const ACTS = { now: "You follow the app's advice right away.", late: "You follow the app's advice 15 min late.", missed: "You miss the app's advice." };
  function ending(c) {
    if (!out(c)) return `never reaches ${head.pull_temp_f}°F`;
    const o = tempOff(c), f = `pulled at ${Math.round(c.pull_f)}°F`;
    if (o === 'unsafe') return `${f}. NOT SAFE: it may never reach ${head.safe_temp_f}°F`;      // never "finished"
    return f + (o ? ` (${o}cooked)` : '') + (c.early_min == null ? '' : `, finished ${mins(Math.abs(c.early_min))} ${c.early_min < 0 ? 'after' : 'before'} dinner`);
  }
  const summary = c => `Cook ${c.seed + 1}${c.story ? ` · ${story(c.story)?.title}` : ''}: ${ending(c)}`;
  function events(c) {
    const e = [[0, `Roast goes in${c.start_min ? `, ${c.start_min} min late` : ''}`]];
    let sp = c.sets[0][1];
    if (c.door_min) e.push([c.door_min, 'Somebody opens the oven door']);
    if (c.out) {
      e.push([c.out[0], 'The oven loses its heat']);
      if (!c.did.some(d => d[1] === 'oven_found_off')) e.push([c.out[2], 'Somebody notices, and the oven is back on']);
    }
    for (const [m, kind, v] of c.did) {
      if (kind === 'dinner') e.push([m, `Dinner moves: ${moved(v)}`]);
      if (kind === 'turned_up') { e.push([m, `Somebody turns the oven up to ${v}°F`]); sp = v; }
      if (kind === 'slip') e.push([m, `The meat probe slips and reads ${v}°F too high`]);
      if (kind === 'check') e.push([m, `You check with another thermometer, as the app says: ${v}°F`]);
      if (kind === 'oven') e.push([m, `You ${v > sp ? 'raise' : 'lower'} the oven to ${v}°F, as the app says`]);
      if (kind === 'oven_found_off') e.push([m, `The app says to set the oven to ${v}°F. You find it off and turn it on`]);
      if (kind.startsWith('oven')) sp = v;
    }
    e.sort((p, v) => p[0] - v[0]);
    const seen = e.filter(([m]) => !out(c) || m <= c.pull_min);
    seen.push([c.pull_min, ending(c).replace(/^./, s => s.toUpperCase())]);
    return seen;
  }
  const timeline = c => `<ol class="tl">${events(c).map(([m, t]) => `<li><time>${m == null ? '--' : ampm(at(c, m))}</time><span>${esc(t)}</span></li>`).join('')}</ol>`;
  function one() {
    const c = cooks.find(x => x.seed === sel), s = c && story(c.story), off = c ? Math.round(c.oven_off_f) : 0;
    q('[data-one]').innerHTML = !c ? '<p>Tap a mark to follow one cook.</p>'
      : `<p><b>Cook ${c.seed + 1}</b>${s ? ` · <button type="button" class="lnk" data-story="${esc(s.id)}">${esc(s.title)}</button>` : ''} · ${Math.abs(off) < 3 ? 'oven within 3°F of its set point' : `oven runs ${Math.abs(off)}°F ${off > 0 ? 'hot' : 'cool'}`}</p>${c.response ? `<p>${ACTS[c.response]}</p>` : ''}${timeline(c)}`;
    el.querySelectorAll('svg .ev').forEach(m => m.remove());
    el.querySelectorAll('svg [data-c]').forEach(m => m.classList.toggle('on', Number(m.dataset.c) === sel));
    el.querySelectorAll('svg polyline.on').forEach(m => m.parentNode.append(m));   // on top of the others
    if (!c || !out(c)) return;
    const temp = m => { const i = c.curve.findIndex(p => p[0] >= m), [p, v] = [c.curve[Math.max(0, i - 1)], c.curve[i]]; return i < 1 ? c.curve[0][1] : p[1] + (v[1] - p[1]) * (m - p[0]) / (v[0] - p[0] || 1); };
    q('[data-svg=meat]').insertAdjacentHTML('beforeend', events(c).slice(1).filter(([m]) => m != null).map(([m, t]) => { const [cx, cy] = place(c, m, temp(m)); return `<circle class="ev" cx="${cx}" cy="${cy}" r="5"><title>${esc(t)}</title></circle>`; }).join(''));
  }
  function table() {
    q('[data-head]').innerHTML = '<tr><th>Cook</th><th>Result</th></tr>';
    q('[data-rows]').innerHTML = cooks.map(c => `<tr data-c="${c.seed}"><td>${c.seed + 1}${c.story ? ` ${esc(story(c.story)?.title)}` : ''}</td><td>${ending(c)}</td></tr>`).join('');
  }

  // ---------------------------------------------------------------- the stories
  function list() {
    const box = q('[data-stories]');
    box.hidden = !stories.length;
    if (box.hidden || box.childElementCount) return;
    box.innerHTML = `<h3>Stories <span>· tap one to read it</span></h3><div class="sts">${stories.map(s => `<button type="button" class="st" data-story="${esc(s.id)}"><b>${esc(s.title)}</b><span>${esc(s.trouble || "Can't be simulated yet")}</span></button>`).join('')}</div>`;
  }
  function open(id) {
    const s = story(id), ps = a => a.map(p => `<p>${esc(p)}</p>`).join(''), mine = cooks.filter(c => c.story === id && out(c));
    dlg.innerHTML = `<header><h2 id="storyTitle">${esc(s.title)}</h2><button type="button" data-close aria-label="Close">×</button></header>
      <p class="meta">${esc([s.fields.Food, s.fields.Cooker, `Skill: ${s.fields.Skill}`].join(' · '))}</p>
      <div class="txt">${ps(s.story)}</div>
      <h3>A good outcome</h3>${ps(s.good_outcome)}
      ${s.behind.length ? `<details><summary>Behind the scenes</summary>${ps(s.behind)}</details>` : ''}
      <h3>On your roast</h3><p>${esc(s.yours || `Not simulated. ${s.not_cooked}`)}</p>
      ${mine.map(c => `<section><h4>Cook ${c.seed + 1} <button type="button" class="lnk" data-show="${c.seed}">Show on the chart</button></h4>${timeline(c)}</section>`).join('')}
      ${s.yours && !mine.length ? '<p class="meta">Run the practice cooks to see how yours turns out.</p>' : ''}`;
    if (!dlg.open) dlg.showModal();
    dlg.scrollTop = 0;
  }

  const pick = seed => { sel = seed; one(); };
  el.addEventListener('click', e => {
    const on = a => e.target.closest(`[data-${a}]`), step = on('step'), m = on('c'), v = e.target.closest('[data-mode] button');
    if (e.target === dlg || on('close')) dlg.close();
    else if (on('show')) { dlg.close(); pick(Number(on('show').dataset.show)); q('[data-out]').scrollIntoView({ block: 'nearest' }); }
    else if (on('story')) open(on('story').dataset.story);
    else if (v) { mode = v.dataset.v; reset(); }
    else if (on('run')) start();
    else if (m) pick(Number(m.dataset.c));
    else if (step) {
      const ok = cooks.filter(out).map(c => c.seed), d = Number(step.dataset.step), i = ok.indexOf(sel);
      if (ok.length) pick(ok[i < 0 ? (d > 0 ? 0 : ok.length - 1) : (i + d + ok.length) % ok.length]);
    }
  });
  new ResizeObserver(() => { if (head && cooks.length && q('[data-out]').clientWidth !== W) draw(); }).observe(el);
  idle();
  getStories().then(s => { stories = s; }).catch(e => console.error(e)).then(() => {
    if (!stories.some(s => !s.not_cooked)) { mode = 'everyday'; q('[data-mode]').hidden = true; }   // no scenarios folder
    if (!head) idle();
  });
  return { reset, allow };
}
