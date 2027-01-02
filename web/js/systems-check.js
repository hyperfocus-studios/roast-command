// The systems check on the setup page (#603): is the radio running, and is each selected probe heard? From
// GET /api/radio/heard. It warns and never blocks: readings can be typed in, so Start does not depend on it.
import { getHeard } from './state.js';
import { $, LINK, ageText, probeBase } from './util.js';
import { RADIO_STOPPED, RADIO_SILENT } from './words.js';

const WORD = { ok: 'OK', warn: 'Needs attention', off: 'Not used' }, SHAPE = { ok: '●', warn: '▲', off: '○' };
const row = (name, state, text) => ({ name, state, text });
const forTime = s => (s < 120 ? `${Math.round(s)} s` : `${Math.round(s / 60)} min`);
const isBle = d => d.transport === 'ble';
const wasRead = src => !!src && src.d.status !== 'not_heard' && src.p.temp_f != null;
const fresh = (src, more) => wasRead(src) && probeBase(src.d, src.p) + more < LINK.lostGapS;

// The transmitter that feeds a probe, the most recently read first (an entry without an id can match several)
function source(heard, id) {
  const all = [...heard.devices.filter(d => d.ours), ...(heard.unheard || [])].flatMap(d => d.probes.filter(p => p.probe_id === id).map(p => ({ d, p })));
  return all.sort((a, b) => probeBase(a.d, a.p) - probeBase(b.d, b.p))[0] || null;
}

function radioLine(heard, probes, chosen, more) {
  const sm = heard.summary, bleOnly = chosen.length > 0 && chosen.every(c => c.src && isBle(c.src.d));
  if (!heard.running) {
    // a probe list that does not load leaves no probes to select, and the radio off
    const text = sm.start_error ? `The radio did not start: ${sm.start_error}`
      : bleOnly ? 'Check the Bluetooth bridge, then restart the server.'
        : probes && !probes.length ? 'Check that rtl_433 is installed and the probe list loads, then restart the server.' : RADIO_STOPPED;
    return row('Radio', 'warn', text);
  }
  if (bleOnly) {
    // The bridge runs in place of rtl_433 (docs/BLE_BRIDGE.md), so when it is the bridge that keeps ending, the server's receiver
    // message is about it. While a probe is read the bridge works, and a missing USB receiver does not matter.
    if (sm.receiver_message && !chosen.some(c => fresh(c.src, more))) return row('Radio', 'warn', `Check the Bluetooth bridge, then restart the server. The bridge said: ${sm.receiver_error}`);
    return row('Radio', 'off', 'Every selected probe uses Bluetooth.');
  }
  if (sm.receiver_message) return row('Radio', 'warn', sm.receiver_message);
  // The server counts silence only while a cook waits on its probes, so before the first cook the ages say it. Without the
  // control key the neighbors' ages are not sent, only how many were ever heard, so they never prove that the radio receives now.
  const radio = heard.devices.filter(d => !isBle(d)), newest = Math.min(...radio.map(d => d.seconds_since + more));
  if (sm.radio_silent || (radio.length && newest >= LINK.lostGapS)) return row('Radio', 'warn', RADIO_SILENT);
  if (!radio.length) return heard.full || !sm.others ? row('Radio', 'warn', 'Switch on each transmitter. Nothing heard yet.') : row('Radio', 'ok', 'Running. None of your radio transmitters heard yet.');
  return row('Radio', 'ok', 'Running and receiving.');
}

function probeLine({ name, src }, heard, radioOk, more) {
  if (!fresh(src, more)) {
    const reason = !wasRead(src) ? 'No reading yet.' : `No reading for ${forTime(probeBase(src.d, src.p) + more)}.`;
    // When the radio line already says what to do, the probe is not blamed too. A Bluetooth probe does not need the USB receiver.
    if (src && isBle(src.d)) return row(name, 'warn', heard.running ? `Check ${src.d.model === 'Combustion' ? 'power and distance' : 'power, distance, and TempPro app closed'}. ${reason}` : reason);
    return row(name, 'warn', radioOk ? `Check plug, distance, and batteries. ${reason}` : reason);
  }
  const reads = `${Math.round(src.p.temp_f)}°F, read ${ageText(Math.round(probeBase(src.d, src.p) + more))}`;
  // the limit is for rtl_433's own scale (LINK, util.js)
  if (src.d.signal_scale === 'dbfs' && src.d.snr_db != null && src.d.snr_db < LINK.weakSnrDb) return row(name, 'warn', `Move the transmitter closer to the receiver. Weak signal: ${reads}.`);
  return row(name, 'ok', reads);
}

// One line per item. `probes`: the overview's (null: not loaded). `on(id)`: selected for this cook. `none`: "No radio probes".
// `mode`: the overview's: live, demo or replay.
// `more`: seconds since `heard` was fetched, so an answer that is not renewed goes old instead of staying OK.
export function checkLines(heard, { mode, probes, on, none }, more = 0) {
  if (none) return [row('Radio and probes', 'off', 'You chose "No radio probes". Type the readings in.')];
  if (!heard) return [row('Radio and probes', 'warn', 'Could not load the radio status. Check that the server is running. Your entries are kept.')];
  // The simulated radio of the demo delivers readings but receives nothing, so there is no equipment to check
  if ((mode === 'demo' || mode === 'replay') && !heard.devices.length && !(heard.unheard || []).length) return [row('Radio and probes', 'off', 'This is a simulation. Its readings do not come from a radio.')];
  if (!heard.radio) return [row('Radio and probes', 'off', 'The server runs without a radio. Type the readings in.')];
  const chosen = (probes || []).filter(p => on(p.probe_id)).map(p => ({ name: p.label || p.probe_id, src: source(heard, p.probe_id) }));
  const radio = radioLine(heard, probes, chosen, more), lines = [radio];
  if (probes && !probes.length) { if (heard.running) lines.push(row('Probes', 'warn', 'Name your probes on the Probes page. None has a name yet.')); }
  else if (probes && !chosen.length) lines.push(row('Probes', 'warn', 'Select this roast\'s probes, or "No radio probes".'));
  return [...lines, ...chosen.map(c => probeLine(c, heard, radio.state !== 'warn', more))];
}

export function mountSystemsCheck(choices, recheck) {
  let heard = null, at = 0, asked = 0, shown = 0;
  const put = (el, text) => { if (el.textContent !== text) el.textContent = text; };   // the summary is read aloud: only when it changes
  function render() {
    if (!shown) return;   // no answer yet: the page says "Checking…"
    const lines = checkLines(heard, choices(), heard ? (Date.now() - at) / 1000 : 0), n = lines.filter(l => l.state === 'warn').length;
    put($('sysSum'), n ? `${n} ${n === 1 ? 'item needs' : 'items need'} attention` : lines.some(l => l.state === 'ok') ? 'Radio and probes OK' : 'No radio probes in use');
    $('sysSum').className = 'sum ' + (n ? 'warn' : lines.some(l => l.state === 'ok') ? 'ok' : 'off');
    $('sysList').replaceChildren(...lines.map(l => {
      const li = document.createElement('li'), add = (tag, text, cls = '') => { const e = document.createElement(tag); e.textContent = text; e.className = cls; li.append(e); return e; };
      li.className = l.state;
      add('b', l.name);
      add('span', `${SHAPE[l.state]} ${WORD[l.state]}`, 'state');
      add('small', l.text);
      return li;
    }));
  }
  // A slow answer never replaces a newer one
  async function load() {
    const mine = ++asked;
    render();
    let got = null;
    try { got = await getHeard(); } catch (e) { /* said in the list; the next check tries again */ }
    if (mine < shown) return;
    shown = mine; heard = got; at = Date.now();
    render();
  }
  $('sysAgain').addEventListener('click', async () => {
    const b = $('sysAgain');
    if (b.getAttribute('aria-disabled')) return;
    b.setAttribute('aria-disabled', 'true'); b.textContent = 'Checking…';   // not `disabled`, which would drop the focus
    await Promise.all([load(), recheck()]);
    b.removeAttribute('aria-disabled'); b.textContent = 'Check again';
  });
  return { load, render };
}
