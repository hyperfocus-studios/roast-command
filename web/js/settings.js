// Settings (#60, #292): one place for the options of this browser, drawn into settings.html by js/settingspage.js.
//   - sound on or off (the key in the header does the same), volume, which alert levels make a sound
//   - which sound set, with a preview button for each level
//   - appearance (night, day, high contrast, scanlines) and accessibility (reduce motion)
//   - the unit for typing a weight on the setup page
//   - phone vibration
// The options are split into sections (#511), each with its own address: settings.html#sound. A wide screen shows a list of the
// sections beside the open one; a phone shows the list first and then the section. The section ids are the addresses other pages link to.
// Everything is saved in this browser only (prefs.js); sound on/off and the sound set keep their own keys
// (alerts.js, soundsets.js).
//
//   import { fillSettings } from './settings.js';
//   fillSettings(element, { sound });
//   settingsHref('sound')   // 'settings.html#sound', for a link from another page
import { SETS, currentSet, chooseSet } from './soundsets.js';
import { prefs, save, ALARM_FLOOR } from './prefs.js';
import { fullscreenOffered, rememberFullscreen } from './fullscreen.js';
import { getAbout } from './state.js';
import { withKey } from './util.js';
import { THEMES, UNLOCKABLE, getTheme, setTheme, getFx, setFx, getMotion, setMotion } from './theme.js';

const LEVELS = [['info', 'Info', 'Something happened, nothing to do'], ['warn', 'Warning', 'Action needed soon, such as a pull in 15 min'], ['complete', 'Cook complete', 'A short finish sound when a cook is marked done']];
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

// The sections, in the order of the list. [id, name, what it holds]. An id is an address (settings.html#<id>) and never changes.
export const SECTIONS = [
  ['appearance', 'Appearance', 'Night, Day, High contrast, scanlines'],
  ['accessibility', 'Accessibility', 'Reduce motion, text size'],
  ['sound', 'Sound', 'On or off, volume, sound set'],
  ['alerts', 'Alerts', 'Which alerts make a sound or vibrate'],
  ['units', 'Units', 'Weight on the setup page'],
  ['record', 'Record', 'Hidden trophies'],
  ['display', 'Display', 'Full screen'],
  ['about', 'About', 'Version, source and license'],
];
export const settingsHref = id => withKey('settings.html' + (id ? '#' + id : ''));
const WIDE = '(min-width: 761px)';   // a side list and the open section together; narrower, the list is a page of its own

const sub = text => el('h3', { className: 'set-sub', textContent: text });
const note = (...kids) => el('p', { className: 'set-note' }, ...kids);
const link = (id, text) => el('a', { href: '#' + id, textContent: text });

const BUILD = {
  appearance(p) {
    const nowT = getTheme();
    for (const [k, name, hint] of THEMES) {
      const r = el('input', { type: 'radio', name: 'set-theme', checked: k === nowT });
      r.setAttribute('aria-label', name);
      r.onchange = () => setTheme(k);
      p.append(row(name, hint, el('div', { className: 'set-ctl' }, swatch(k), r), r));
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
      p.append(rw);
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
    p.append(row('Scanlines and glow', 'Turn off for a flatter, sharper screen. High contrast has neither.', fxc, fxc));
  },

  accessibility(p) {
    const mo = check(getMotion() === 'reduce', v => setMotion(v ? 'reduce' : 'auto'), 'Reduce motion');
    p.append(row('Reduce motion', 'No animation or fades. Off follows your device setting. An alarm still shows its banner, its words and its sound.', mo, mo));
    p.append(note('Text size: use your browser zoom (Ctrl or Cmd and +). Every page reflows. High contrast is in ', link('appearance', 'Appearance'), '.'));
  },

  sound(p, { sound }) {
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
      p.append(r);
    }
    const vol = el('input', { type: 'range', min: 0, max: 100, step: 5, value: prefs.volume });
    vol.setAttribute('aria-label', 'Volume');
    const out = el('output', { textContent: prefs.volume + '%' });
    vol.oninput = () => { prefs.volume = Number(vol.value); out.textContent = prefs.volume + '%'; save(); };
    vol.onchange = () => sound && sound.preview('warn');   // hear the level you picked
    p.append(row('Volume', 'Alerts and previews. An alarm never plays below ' + ALARM_FLOOR + '%.', el('div', { className: 'set-vol' }, vol, out), vol));
    p.append(note('An alarm always shows its banner. It sounds unless Sound is off.'));
    p.append(sub('Sound set'));
    const now = currentSet();
    for (const [k, s] of Object.entries(SETS)) {
      const r = el('input', { type: 'radio', name: 'set-sound', checked: k === now });
      r.setAttribute('aria-label', s.name);
      r.onchange = () => { chooseSet(k); sound && sound.preview('warn', k); };
      p.append(row(s.name, k === 'plain' ? 'The original tones' : '', el('div', { className: 'set-ctl' }, r), r));
    }
  },

  alerts(p, { sound }) {
    p.append(sub('Which alerts make a sound'));
    for (const [k, name, hint] of LEVELS) {
      const test = el('button', { type: 'button', className: 'set-test', textContent: 'Play' });
      test.setAttribute('aria-label', 'Play the ' + name.toLowerCase() + ' sound');
      test.onclick = () => sound && sound.preview(k);
      const c = check(prefs.levels[k], v => { prefs.levels[k] = v; save(); }, name + ' makes a sound');
      p.append(row(name, hint, el('div', { className: 'set-ctl' }, test, c), c));
    }
    p.append(note('An alarm always shows its banner. It sounds unless Sound is off.'));
    if (navigator.vibrate) {
      p.append(sub('Phone'));
      const vb = check(prefs.vibrate, v => { prefs.vibrate = v; save(); }, 'Vibrate on an alarm');
      p.append(row('Vibrate on an alarm', '', vb, vb));
    }
  },

  units(p) {
    for (const [k, name, hint] of [['lb', 'Weight in decimal pounds', 'Such as 4.75 lb.'], ['lb_oz', 'Weight in pounds and ounces', 'Such as 4 lb 12 oz.']]) {
      const r = el('input', { type: 'radio', name: 'set-weight', checked: k === prefs.weightUnit });
      r.setAttribute('aria-label', name);
      r.onchange = () => { prefs.weightUnit = k; save(); };
      p.append(row(name, hint, el('div', { className: 'set-ctl' }, r), r));
    }
    p.append(note('For typing the weight on the setup page. The buttons beside the weight there change this too.'));
  },

  record(p) {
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
    p.append(row('Reveal hidden trophies', 'Off by default. The Record page then shows what each hidden trophy asks for.', rv, rv), ask);
  },

  display(p) {
    // read the state when it is clicked: the button stays on screen, so a value read at draw time goes stale
    const go = Object.assign(el('button', { type: 'button', textContent: document.fullscreenElement ? 'Leave full screen' : 'Full screen' }), {
      onclick: () => {
        const on = !document.fullscreenElement;
        rememberFullscreen(on);   // the choice follows every page of this device
        (on ? document.documentElement.requestFullscreen() : document.exitFullscreen()).catch(() => {});
      } });
    go.setAttribute('data-fs-toggle', '');   // the page-wide "tap to enter" listener leaves a press on this button alone
    document.addEventListener('fullscreenchange', () => { go.textContent = document.fullscreenElement ? 'Leave full screen' : 'Full screen'; });   // Esc leaves it too; the page is drawn once, so this is added once
    p.append(row('Full screen', 'For a TV. Applies to every page on this device. The menu hides on the dashboard only. Each page asks for one tap to go full screen again, since the browser leaves it when the page changes. Esc turns it off.', go, go));
  },

  about(p) {
    // The AGPL asks a changed version that runs for other people to offer them its source (section 13): always on screen here.
    // The link works before the server answers (the repository), then opens this version's own tag.
    const src = el('a', { href: 'https://github.com/hyperfocus-studios/roast-command', textContent: 'Source and license', target: '_blank', rel: 'noopener' });
    const ver = el('span', { textContent: 'Roast Command' });
    p.append(note(ver, ' is free software under the AGPL-3.0. ', src, '.'));
    getAbout().then(a => { if (a.source) src.href = a.source; if (a.version) ver.textContent = 'Roast Command ' + a.version; }).catch(() => {});
  },
};

// The sections that exist on this screen: Display only where the browser has full screen and the screen is not a phone.
const available = id => id !== 'display' || fullscreenOffered();

// Settings, into `box`: a list of the sections (a nav, one link each, marked with aria-current) and one panel for each section.
// `sound` ({ isOn(), isWanted(), set(on), preview(level, set) }) comes from alerts.js, which owns the audio context.
// The open section is the address's hash. With none, a wide screen opens the first and a phone shows the list.
export function fillSettings(box, { sound } = {}) {
  soundOn = null;
  if (sound) window.addEventListener('rc-audio', () => { if (soundOn) soundOn.sync(); });   // the first tap unlocks sound, or another page changed the choice
  const list = SECTIONS.filter(s => available(s[0]));
  const ids = list.map(s => s[0]);
  const nav = el('nav', { className: 'rc-navlist set-nav' });
  nav.setAttribute('aria-label', 'Settings sections');
  const panels = el('div', { className: 'set-panels' });
  const links = new Map(), panelOf = new Map();
  for (const [id, name, hint] of list) {
    const a = el('a', { href: '#' + id }, el('span', { className: 'rc-navlist-t' }, el('b', { textContent: name }), el('small', { textContent: hint })));
    links.set(id, a);
    nav.append(a);
    const p = el('section', { className: 'set-panel', id: 'sec-' + id });   // not id=<hash>: the browser would scroll to it
    p.setAttribute('aria-labelledby', 'sec-' + id + '-h');
    const back = el('a', { className: 'set-back', href: '#', textContent: '‹ Settings' });   // a phone's way back to the list
    back.onclick = e => { if (fromList) { e.preventDefault(); history.back(); } };   // came from the list: step back instead of adding a step
    const h = el('h2', { id: 'sec-' + id + '-h', tabIndex: -1, textContent: name });
    p.append(back, h);
    BUILD[id](p, { sound });
    panelOf.set(id, p);
    panels.append(p);
  }
  box.append(nav, panels);

  const wide = matchMedia(WIDE);
  let shown = null, fromList = false;
  const route = (move) => {
    const want = location.hash.slice(1);
    const open = ids.includes(want) ? want : '';          // an unknown address is the same as none
    const id = open || (wide.matches ? ids[0] : '');       // what is on screen: a wide screen always has a section open
    box.dataset.view = id ? 'section' : 'list';
    const inside = panels.contains(document.activeElement);   // focus in the section that is about to close would fall to <body>
    for (const [k, p] of panelOf) p.hidden = k !== id;
    document.title = (id ? SECTIONS.find(s => s[0] === id)[1] + ' - ' : '') + 'Roast Command settings';
    for (const [k, a] of links) { if (k === id) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); }
    if (move && id !== shown) {
      if (!wide.matches) { scrollTo(0, 0); (id ? panelOf.get(id).querySelector('h2') : links.get(shown) || nav).focus({ preventScroll: true }); }
      else {
        if (inside) panelOf.get(id).querySelector('h2').focus({ preventScroll: true });   // a click in the side list keeps its focus
        if (panels.getBoundingClientRect().top < 0) panels.scrollIntoView();   // a short window: the new section's heading would sit above the top edge
      }
      fromList = shown === '' && !!id && !wide.matches;
    }
    shown = id;
  };
  window.addEventListener('hashchange', () => route(true));
  wide.addEventListener('change', () => route(false));
  route(false);
}
