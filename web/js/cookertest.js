// The guided empty-oven test on the Cookers page (#432): start it, walk through its steps, save the run.
// The server keeps the test (GET /api/cookers/test, docs/SERVER.md "Empty-oven test"), so a reload, a locked phone or a second
// screen changes nothing: this file shows what the server says, and sends which step was done.
import { getCookerTest, getOverview, FIXTURE } from './state.js';
import { cookerTest, cookerError } from './commands.js';
import { $, esc, T, ampm, f0, MIN } from './util.js';

const POLL_MS = 5000, QUIET_MIN = 2, AGO = [1, 2, 3, 5, 10, 15, 20, 30, 45, 60];
const NAME = { on: 'Oven is on', preheated: 'Oven is preheated', door: 'Door is open', door_closed: 'Door is closed', off: 'Oven is off' };
const SKIP = { door: 'Skip the door', off: 'Skip cooling' };
// What to do now, by the next step to mark
const STAGE = {
  on: t => ['Turn oven on', `Set it to ${f0(t.setpoint_f)}°F, then tap "Oven is on".`],
  preheated: t => ['Let oven preheat', `Keep the door closed. When oven beeps, or its air reaches ${f0(t.setpoint_f)}°F, tap "Oven is preheated".`],
  door: t => [`Hold at ${f0(t.setpoint_f)}°F`, `Keep the door closed for ${t.wait_min} min. Then stand back, open it fully, and tap "Door is open".`],
  door_closed: () => ['Close the door', 'Leave it open for 30 seconds. Then close it and tap "Door is closed".'],
  off: t => ['Turn oven off', skipped(t, 'door') ? 'Turn it off, then tap "Oven is off".' : `Keep the door closed for ${t.wait_min} min. Then turn oven off and tap "Oven is off".`],
  save: t => (skipped(t, 'off') ? ['Save the run', 'Turn oven off now, unless you are cooking in it. Then save.']
    : ['Let oven cool', `Check that oven is off. Keep the door closed for ${t.wait_min} min, then save.`]),
};
const skipped = (t, step) => t.steps.some(s => s.step === step && s.skipped);
const maybeOn = t => t.steps.some(s => s.step === 'on') && !t.steps.some(s => s.step === 'off' && !s.skipped);
const OFF = 'This app cannot turn oven off.';
// Said when a test ends: it may have been turned on before "Oven is on" was tapped
const turnOff = t => {
  const unless = t.cook || skipped(t, 'off') ? ', unless you are cooking in it' : '';   // a roast may be in it by now
  return maybeOn(t) ? ` Turn oven off${unless}. ${OFF}` : t.next === 'on' ? ` If oven is on, turn it off${unless}. ${OFF}` : '';
};

// `page`: { cooker(): the cooker on show or null, can(): may this page change things, busy(): close the page's other forms,
//           reload(cooker id): load the runs again and show that cooker }
export function cookerTestPanel(page) {
  let test = null, skew = 0, starting = false, sent = 0, off = false;   // skew: server clock minus this one; off: the server did not answer

  const now = () => Date.now() + skew;
  const say = text => { $('testSaid').textContent = text; };
  const probeName = () => test.probe_label || 'Oven probe';

  function signal() {
    const seen = T(test.last_seen), quiet = Math.floor((now() - seen) / MIN);
    if (off) return ['Server cannot be reached. Check that it is running. Retrying.', true];
    if (test.cook) return [`${probeName()} is also in use by ${test.cook}. If that roast is in this oven, cancel the test.`, true];
    if (!test.recording) return skipped(test, 'off') ? ['Cooling is skipped. Recording has stopped.', false]
      : test.next === 'save' ? ['Cooling is recorded. Save the run.', false] : ['This test is over 12 hours old. Cancel it, or skip the steps left and save.', true];
    if (!test.radio) return ['Radio is off, so no readings arrive. Restart the server with the radio on.', true];
    if (seen == null || quiet >= QUIET_MIN) return [`Check ${probeName()}: plug, distance, and batteries. No reading for ${quiet} min. The test goes on.`, true];
    return [`${probeName()}: ${f0(test.last_temp_f)}°F at ${ampm(seen)}`, false];
  }

  function chart() {
    const a = test.air, s = $('testAir'), t0 = T(test.started);
    s.parentElement.hidden = a.length < 2;
    if (a.length < 2) return;
    const x1 = Math.max(10, a.at(-1)[0]), top = Math.max(test.setpoint_f, ...a.map(p => p[1])) + 15, low = Math.min(60, ...a.map(p => p[1]));
    const x = m => (Math.max(0, m) / x1 * 600).toFixed(1), y = f => (120 - (f - low) / (top - low) * 120).toFixed(1);
    s.innerHTML = `<path class="sp" d="M0 ${y(test.setpoint_f)}H600"/>` + test.steps.filter(p => !p.skipped).map(p => `<path class="st" d="M${x((T(p.t) - t0) / MIN)} 0V120"/>`).join('')
      + `<path class="air" d="M${a.map(p => `${x(p[0])} ${y(p[1])}`).join('L')}"/>`;
    s.setAttribute('aria-label', `Oven air over ${f0(x1)} min: now ${f0(a.at(-1)[1])}°F, highest ${f0(Math.max(...a.map(p => p[1])))}°F`);
    $('testKey').textContent = `Oven air, ${f0(x1)} min. Dashed: ${f0(test.setpoint_f)}°F. Upright lines: steps.`;
  }

  function draw() {
    const c = page.cooker(), can = page.can(), mine = !!(test && c && test.cooker_id === c.id);
    if (!c) return;
    if (test || c.kind !== 'oven' || !can) starting = false;
    $('testBtn').hidden = !can || !!test || c.kind !== 'oven';
    $('testBtn').setAttribute('aria-expanded', starting);
    $('noRunsT').hidden = $('testBtn').hidden;
    $('testF').hidden = !starting; $('testP').hidden = !mine;
    $('testElse').hidden = !test || mine;
    if (test && !mine) $('testElse').innerHTML = `An empty-oven test is running in <a href="#${esc(test.cooker_id)}">${esc(test.cooker_name)}</a>.`;
    if (!mine) { $('testAsk').hidden = true; return; }
    const step = test.next, [head, text] = STAGE[step](test), after = { off: 'door', save: 'off' }[step];
    const wait = after && skipped(test, after) ? null : test.wait_min;    // nothing to wait for after a skipped step
    const past = Math.max(0, Math.floor((now() - T(test.since)) / MIN));
    if ($('testH').textContent !== head) $('testH').textContent = head;   // it is read aloud when it changes
    $('testT').textContent = text;
    $('testWait').hidden = !wait;
    if (wait) { $('testBar').max = wait; $('testBar').value = Math.min(past, wait); $('testLeft').textContent = past < wait ? `${past} of ${wait} min` : `${wait} min done`; }
    const [sig, bad] = signal();
    $('testSig').textContent = sig; $('testSig').classList.toggle('bad', bad);
    $('testOff').textContent = maybeOn(test) ? `Do not leave a hot oven unattended. ${OFF}` : '';
    chart();
    const left = Object.keys(NAME).filter(s => !test.steps.some(d => d.step === s) && !(s === 'door_closed' && skipped(test, 'door')));
    $('testSteps').innerHTML = test.steps.map(s => `<li class="done"><span>${NAME[s.step]}</span><span>${s.skipped ? 'skipped' : ampm(T(s.t))}</span></li>`).join('')
      + left.map(s => `<li><span>${NAME[s]}</span><span>${s === step ? 'next' : ''}</span></li>`).join('');
    const asking = !$('testAsk').hidden;
    $('testActs').hidden = !can || asking;
    $('testDo').textContent = step === 'save' ? 'Save run' : NAME[step];
    $('testSkip').hidden = !test.can_skip; $('testSkip').textContent = SKIP[step] || '';
    const last = test.steps.at(-1);
    $('testUndo').hidden = !last; $('testUndo').textContent = last ? `Undo "${NAME[last.step]}"` : '';
    // rebuilt only when it differs, so an open list is not closed by the next poll
    const agos = step === 'save' ? [] : AGO.filter(m => m <= (now() - T(test.since)) / MIN), key = `${step}:${agos}`;
    $('testAgoL').hidden = !agos.length;
    if ($('testAgo').dataset.key !== key) {
      const same = ($('testAgo').dataset.key || '').startsWith(step + ':'), was = $('testAgo').value;
      $('testAgo').dataset.key = key;
      $('testAgo').innerHTML = '<option value="0">Now</option>' + agos.map(m => `<option value="${m}">${m} min ago</option>`).join('');
      $('testAgo').value = same && was ? was : '0';
    }
  }

  function take(got) {
    const was = test;
    off = false; skew = T(got.now) - Date.now(); test = got.test;
    draw();
    return was && (!test || test.id !== was.id) ? was : null;             // the test that ended
  }

  async function poll() {
    const mark = sent;
    try {
      const got = await getCookerTest();
      if (mark !== sent) return;                                          // a step was sent meanwhile: its answer is newer
      const ended = take(got);
      if (ended) { await page.reload(page.cooker()?.id); say('The test ended on another screen.'); }
    } catch (e) { off = true; draw(); }
  }

  async function send(body, failed) {
    const b = [...document.querySelectorAll('#testF button, #testP button')], from = document.activeElement, id = test?.cooker_id || page.cooker().id;
    b.forEach(x => { x.disabled = true; });
    sent++;
    const r = await cookerTest(id, { test: test?.id, ...body });
    sent++;
    b.forEach(x => { x.disabled = false; });
    say(r.ok && 'test' in r ? '' : `${failed}: ${cookerError(r)}`);
    if ('test' in r) take(r);
    if (from?.offsetParent) from.focus(); else if (test) $('testDo').focus();
    return r.ok && 'test' in r ? r : null;
  }

  async function openStart() {
    page.busy(); say(''); starting = true; draw();
    $('testSp').focus();
    try {
      const o = await getOverview(), air = o.probes.filter(p => p.role === 'ambient');
      const holder = p => o.cooks.find(c => p.cook_ids.includes(c.cook_id) && c.phase !== 'done');
      $('testProbe').innerHTML = air.map(p => `<option value="${esc(p.probe_id)}"${holder(p) ? ' disabled' : ''}>${esc(p.label || p.probe_id)}${holder(p) ? `, in use by ${esc(holder(p).name)}` : p.last_temp_f == null ? ', no signal yet' : `, ${f0(p.last_temp_f)}°F`}</option>`).join('');
      const why = !o.radio.enabled ? 'Radio is off. Start the server with the radio on, then reload this page.' : !air.length ? 'No oven probe yet. Add one on the Probes page.' : air.every(holder) ? 'Every oven probe is in use by a cook. Start the test when that cook is done.' : '';
      $('testWhy').textContent = why; $('testGo').disabled = !!why;
    } catch (e) { $('testWhy').textContent = 'Could not load your probes. Check that the server is running, then reload this page.'; }
  }
  const closeStart = () => { starting = false; draw(); };

  $('testBtn').onclick = () => (starting ? closeStart() : openStart());
  $('testX').onclick = () => { closeStart(); $('testBtn').focus(); };
  $('testF').onkeydown = e => { if (e.key === 'Escape') { e.preventDefault(); $('testX').onclick(); } };
  $('testF').onsubmit = e => {
    e.preventDefault();
    send({ do: 'start', probe_id: $('testProbe').value, setpoint_f: $('testSp').valueAsNumber }, 'Not started');
  };
  $('testDo').onclick = async () => {
    const step = test.next, was = test;
    if (step !== 'save') return send({ do: 'mark', step, ago_min: +$('testAgo').value }, 'Not marked');
    const r = await send({ do: 'save' }, 'Not saved');
    if (!r) return;
    await page.reload(was.cooker_id);
    say(`${r.message}.${turnOff(was)}`);
    $('testBtn').focus();
  };
  $('testSkip').onclick = () => send({ do: 'skip', step: test.next }, 'Not skipped');
  $('testUndo').onclick = () => send({ do: 'undo', step: test.steps.at(-1).step }, 'Not undone');
  const ask = on => { $('testAsk').hidden = !on; draw(); $(on ? 'testKeep' : 'testCancel').focus(); };
  $('testCancel').onclick = () => { $('testAskT').textContent = `Cancel this test? No run is saved.${turnOff(test)}`; ask(true); };
  $('testKeep').onclick = () => ask(false);
  $('testSure').onclick = async () => {
    const was = test, r = await send({ do: 'cancel' }, 'Not canceled');
    if (r) { say(`${r.message}.${turnOff(was)}`); $('testBtn').focus(); }
  };

  poll();
  if (!FIXTURE) {
    setInterval(poll, POLL_MS);
    document.addEventListener('visibilitychange', () => { if (!document.hidden) poll(); });   // a phone that was locked
  }
  return { draw, closeStart, clear: () => say('') };
}
