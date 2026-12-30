// Settings (#60, #292): one place for the options of this browser, drawn into settings.html by js/settingspage.js.
//   - sound on or off (the key in the header does the same), volume, which alert levels make a sound
//   - which sound set, with a preview button for each level
//   - look (night, day, high contrast, scanlines) and comfort (reduce motion)
//   - the unit for typing a weight on the setup page
//   - phone vibration
// Everything is saved in this browser only (prefs.js); sound on/off and the sound set keep their own keys
// (alerts.js, soundsets.js).
//
//   import { fillSettings } from './settings.js';
//   fillSettings(element, { sound });
import { SETS, currentSet, chooseSet } from './soundsets.js';
import { prefs, save, ALARM_FLOOR } from './prefs.js';
import { fullscreenOffered, rememberFullscreen } from './fullscreen.js';
import { getAbout } from './state.js';
import { THEMES, UNLOCKABLE, getTheme, setTheme, getFx, setFx, getMotion, setMotion } from './theme.js';

const LEVELS = [['info', 'Info', 'Something happened, nothing to do'], ['warn', 'Warning', 'Action needed soon, such as a pull in 15 min']];
let uid = 0;

function el(tag, props = {}, ...kids) {
  const e = Object.assign(document.createElement(tag), props);
  e.append(...kids);
  return e;
}

// the whole row is a label for its main control, so tapping the name checks the box or picks the set
function row(label, hint, control, target) {
  const l = el('label', { className: 'set-row' }, el('span', { className: 'set-l' }, el('b', { textContent: label }), hint ? el('small', { textContent: hint }) : ''), control);
  if (target) { target.id = target.id || 'set-c' + (++uid); l.htmlFor = target.id; }
  return l;
}
function check(checked, onchange, label) {
  const i = el('input', { type: 'checkbox', checked });
  i.setAttribute('aria-label', label);
  i.onchange = () => onchange(i.checked);
  return i;
}


let soundOn = null;   // the Sound on box now showing, so a tap that unlocks the audio can tick it

// A theme's colors in a small sample (`data-preview` is defined in css/tokens.css): Match this device shows Night and Day side by side.
function swatch(k) {
  const one = () => el('span', { className: 'set-sw-one' }, el('b', { textContent: 'Aa 129\u00b0' }), el('i', { className: 'g' }), el('i', { className: 'w' }), el('i', { className: 'c' }));
  const mk = t => { const x = one(); x.setAttribute('data-preview', t); return x; };
  const w = el('span', { className: 'set-sw' }, ...(k === 'auto' ? [mk('night'), mk('day')] : [mk(k)]));
  w.setAttribute('aria-hidden', 'true');
  return w;
}

// Which looks the Record has unlocked, from the same awards the Record page reads (null when it cannot be read).
async function unlockedLooks() {
  try {
    const fixture = new URLSearchParams(location.search).get('fixture') === '1';
    const r = await fetch(fixture ? 'fixtures/awards.json' : '/api/awards');
    return r.ok ? (await r.json()).themes || [] : null;
  } catch (e) { return null; }
}

// The sections of Settings, into `box`: h2 headings, and each theme shows a sample of its colors.
// `sound` ({ isOn(), isWanted(), set(on), preview(level, set) }) comes from alerts.js, which owns the audio context.
export function fillSettings(box, { sound } = {}) {
  const H = 'h2';
  soundOn = null;
  if (sound) window.addEventListener('rc-audio', () => { if (soundOn) soundOn.sync(); });   // the first tap unlocks sound, or another page changed the choice
  box.append(el(H, { textContent: 'Look' }));
  const nowT = getTheme();
  for (const [k, name, hint] of THEMES) {
    const r = el('input', { type: 'radio', name: 'set-theme', checked: k === nowT });
    r.setAttribute('aria-label', name);
    r.onchange = () => setTheme(k);
    box.append(row(name, hint, el('div', { className: 'set-ctl' }, swatch(k), r), r));
  }
  // Looks the Record unlocks: shown from the start, with how to earn them. The server says which are open; until it answers they cannot be
  // picked. A look already saved is never changed here, whatever the server says: the choice belongs to the user.
  const locks = new Map();
  for (const [k, name, hint] of UNLOCKABLE) {
    const r = el('input', { type: 'radio', name: 'set-theme', checked: k === nowT, disabled: true });
    r.setAttribute('aria-label', name);
    r.onchange = () => setTheme(k);
    const rw = row(name, hint, el('div', { className: 'set-ctl' }, swatch(k), r), r);
    const how = el('small', { className: 'set-how', textContent: 'Checking the Record…' });
    rw.querySelector('.set-l').append(how);
    locks.set(k, { r, how, hint });
    box.append(rw);
  }
  unlockedLooks().then(list => {
    for (const [k, { r, how }] of locks) {
      const t = list && list.find(x => x.id === k);
      r.disabled = !(t && t.unlocked);
      how.textContent = !t ? 'Could not check the Record. Locked for now.'
        : t.unlocked ? 'Unlocked.' : `Locked. ${t.how}${t.left ? ` ${t.left} to go.` : ''}`;
    }
  });
  const fxc = check(getFx(), setFx, 'Scanlines and glow');
  box.append(row('Scanlines and glow', 'Turn off for a flatter, sharper screen. High contrast has neither.', fxc, fxc));

  box.append(el(H, { textContent: 'Comfort' }));
  const mo = check(getMotion() === 'reduce', v => setMotion(v ? 'reduce' : 'auto'), 'Reduce motion');
  box.append(row('Reduce motion', 'No animation or fades. Off follows your device setting. An alarm still shows its banner, its words and its sound.', mo, mo));
  box.append(el('p', { className: 'set-note', textContent: 'Text size: use your browser zoom (Ctrl or Cmd and +). Every page reflows. High contrast is in Look.' }));

  box.append(el(H, { textContent: 'Sound' }));
  if (sound) {
    // The box shows the saved choice. Before the first tap on this page nothing can play yet, and the note says so.
    // While the note shows, the first tap (even on this box) only unlocks sound: it must not save sound off. A second tap does.
    const on = check(sound.isWanted(), v => { sound.set(v || !tap.hidden); setTimeout(() => on.sync(), 150); }, 'Sound on');   // in place: a re-render would drop keyboard focus
    const tap = el('small', { className: 'set-tap', textContent: 'Sound is on, but this page needs one tap before it can play.' });
    on.sync = () => { on.checked = sound.isWanted(); tap.hidden = !(sound.isWanted() && !sound.isOn()); };
    on.sync();
    soundOn = on;
    const r = row('Sound on', 'Turning it on plays a test chime. Browsers need one tap before they allow sound.', on, on);
    r.querySelector('.set-l').append(tap);
    box.append(r);
  }
  const vol = el('input', { type: 'range', min: 0, max: 100, step: 5, value: prefs.volume });
  vol.setAttribute('aria-label', 'Volume');
  const out = el('output', { textContent: prefs.volume + '%' });
  vol.oninput = () => { prefs.volume = Number(vol.value); out.textContent = prefs.volume + '%'; save(); };
  vol.onchange = () => sound && sound.preview('warn');   // hear the level you picked
  box.append(row('Volume', 'Alerts and previews. An alarm never plays below ' + ALARM_FLOOR + '%.', el('div', { className: 'set-vol' }, vol, out), vol));

  box.append(el(H, { textContent: 'Which alerts make a sound' }));
  for (const [k, name, hint] of LEVELS) {
    const test = el('button', { type: 'button', className: 'set-test', textContent: 'Play' });
    test.setAttribute('aria-label', 'Play the ' + name.toLowerCase() + ' sound');
    test.onclick = () => sound && sound.preview(k);
    const c = check(prefs.levels[k], v => { prefs.levels[k] = v; save(); }, name + ' makes a sound');
    box.append(row(name, hint, el('div', { className: 'set-ctl' }, test, c), c));
  }
  box.append(el('p', { className: 'set-note', textContent: 'An alarm always shows its banner. It sounds unless Sound is off.' }));

  box.append(el(H, { textContent: 'Sound set' }));
  const now = currentSet();
  for (const [k, s] of Object.entries(SETS)) {
    const r = el('input', { type: 'radio', name: 'set-sound', checked: k === now });
    r.setAttribute('aria-label', s.name);
    r.onchange = () => { chooseSet(k); sound && sound.preview('warn', k); };
    box.append(row(s.name, k === 'plain' ? 'The original tones' : '', el('div', { className: 'set-ctl' }, r), r));
  }

  box.append(el(H, { textContent: 'Units' }));
  for (const [k, name, hint] of [['lb', 'Weight in decimal pounds', 'Such as 4.75 lb.'], ['lb_oz', 'Weight in pounds and ounces', 'Such as 4 lb 12 oz.']]) {
    const r = el('input', { type: 'radio', name: 'set-weight', checked: k === prefs.weightUnit });
    r.setAttribute('aria-label', name);
    r.onchange = () => { prefs.weightUnit = k; save(); };
    box.append(row(name, hint, el('div', { className: 'set-ctl' }, r), r));
  }
  box.append(el('p', { className: 'set-note', textContent: 'For typing the weight on the setup page. The buttons beside the weight there change this too.' }));

  box.append(el(H, { textContent: 'Record' }));
  // Hidden trophies stay hidden until earned. Showing them is a spoiler, so turning it on asks once, in place (not a dialog on a dialog).
  const ask = el('div', { className: 'set-ask', hidden: true, role: 'group' });
  ask.setAttribute('aria-label', 'Reveal hidden trophies?');
  ask.setAttribute('aria-describedby', 'revealWhy');
  const yes = el('button', { type: 'button', textContent: 'Show them' }), no = el('button', { type: 'button', textContent: 'Keep them hidden' });
  const rv = check(prefs.revealHidden, v => {
    if (!v) { prefs.revealHidden = false; save(); ask.hidden = true; return; }
    rv.checked = false;        // not on until it is confirmed
    ask.hidden = false; yes.focus();
  }, 'Reveal hidden trophies');
  yes.onclick = () => { prefs.revealHidden = true; save(); rv.checked = true; ask.hidden = true; rv.focus(); };
  no.onclick = () => { ask.hidden = true; rv.focus(); };
  ask.append(el('p', { id: 'revealWhy', textContent: 'This shows the name and the rule of every hidden trophy you have not found yet. It is a spoiler. You can hide them again here at any time.' }), el('div', { className: 'set-ctl' }, yes, no));
  box.append(row('Reveal hidden trophies', 'Off by default. The Record page then shows what each hidden trophy asks for.', rv, rv), ask);

  if (fullscreenOffered()) {
    box.append(el(H, { textContent: 'Display' }));
    // read the state when it is clicked: the button stays on screen, so a value read at draw time goes stale
    const go = Object.assign(el('button', { type: 'button', textContent: document.fullscreenElement ? 'Leave full screen' : 'Full screen' }), {
      onclick: () => {
        const on = !document.fullscreenElement;
        rememberFullscreen(on);   // the choice follows every page of this device
        (on ? document.documentElement.requestFullscreen() : document.exitFullscreen()).catch(() => {});
      } });
    go.setAttribute('data-fs-toggle', '');   // the page-wide "tap to enter" listener leaves a press on this button alone
    document.addEventListener('fullscreenchange', () => { go.textContent = document.fullscreenElement ? 'Leave full screen' : 'Full screen'; });   // Esc leaves it too; the page is drawn once, so this is added once
    box.append(row('Full screen', 'For a TV. Applies to every page on this device. The menu hides on the dashboard only. Each page asks for one tap to go full screen again, since the browser leaves it when the page changes. Esc turns it off.', go, go));
  }

  if (navigator.vibrate) {
    box.append(el(H, { textContent: 'Phone' }));
    const vb = check(prefs.vibrate, v => { prefs.vibrate = v; save(); }, 'Vibrate on an alarm');
    box.append(row('Vibrate on an alarm', '', vb, vb));
  }

  // The AGPL asks a changed version that runs for other people to offer them its source (section 13): always on screen here.
  // The link works before the server answers (the repository), then opens this version's own tag.
  box.append(el(H, { textContent: 'About' }));
  const src = el('a', { href: 'https://github.com/hyperfocus-studios/roast-command', textContent: 'Source and license', target: '_blank', rel: 'noopener' });
  const ver = el('span', { textContent: 'Roast Command' });
  box.append(el('p', { className: 'set-note' }, ver, ' is free software under the AGPL-3.0. ', src, '.'));
  getAbout().then(a => { if (a.source) src.href = a.source; if (a.version) ver.textContent = 'Roast Command ' + a.version; }).catch(() => {});
}
