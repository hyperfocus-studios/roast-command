// Sound for cook alerts (#51). The server raises notices; this plays them.
//   warn  -> the chosen sound set's warning phrase
//   alarm -> its alarm phrase, repeated, and a banner, until silenced (or 3 min pass)
// SILENCE on a page with the control key also tells the server, which stops that alarm on every screen (#487). Without
// the key it is for this browser only. The server raises a missed pull alarm again every few minutes, with the same
// `pull_alarm` id (#196): this browser remembers the id, so its repeats stay quiet too.
// The sets are in soundsets.js; pick one on sounds.html.
// Browsers only allow sound after a tap on the page, so the SOUND key has to be pressed once
// per page load; turning it on plays a test chime. The choice is remembered per browser.
//
//   import { initAlerts } from './alerts.js';
//   initAlerts(store, { mount: element, keyClass: 'tbtn' });   // group: true puts the key in the shared .keys container
import { keyGroup } from './util.js';
import { prefs } from './prefs.js';
import { showBanner, removeBanner } from './banners.js';
import { play, stopAll } from './soundsets.js';
import { noticeText, pullAlarmKey, alertKey, store as live, FIXTURE } from './state.js';
import { silenceAlarm, snoozeAlarm, command } from './commands.js';

const PREF = 'rc-sound';
const ALARM_EVERY_MS = 6000;
const ALARM_FOR_MS = 3 * 60000;
const FRESH_MS = 10000;   // older notices (e.g. replayed after a reconnect) stay silent

let ctx = null;
let want = true;
try { want = localStorage.getItem(PREF) !== 'off'; } catch (e) { /* storage blocked */ }
let alarmTimer = null, alarmUntil = 0;
const alarmIds = new Map();   // alarm banners up -> their notice: one per cook, so two roasts due together both show
const heard = new Set();
const late = new Set();    // alarms shown without sound because they were raised while this page was away, as nid()
const hushed = new Set();   // alarms silenced, on this page or for every screen, as nid()
const nid = n => n.id + '|' + n.t;   // ids restart with each server session, so id alone can repeat
let keyEl = null;
let canControl = () => false;

// Pull alarms silenced in this browser, so its other pages and a reload keep quiet too.
const SILENCED = 'rc-silenced';
let silenced = [];
const readSilenced = () => { try { silenced = JSON.parse(localStorage.getItem(SILENCED)) || silenced; } catch (e) { /* storage blocked: this page's own list */ } return silenced; };
function silencePull(n) {
  silenced = [...readSilenced().filter(k => k !== pullAlarmKey(n)), pullAlarmKey(n)].slice(-20);
  try { localStorage.setItem(SILENCED, JSON.stringify(silenced)); } catch (e) { /* storage blocked */ }
}
// Keep this alarm quiet from now on. `n` is its notice, or the server's `silenced` message about it.
function hush(n) {
  if (n.id) hushed.add(nid(n));
  if (n.pull_alarm) silencePull(n);
}
// SILENCE was pressed on another screen, or a battery-change question was answered (`answered`): then an alarm that the
// question had replaced comes back. Only that alarm: this page's banner may be up for a newer one.
function silencedElsewhere(m) {
  if (m.snooze) {   // Not yet (#586): this notice only. The alarm asks again, so neither the alarm nor its repeats are hushed
    hushed.add(nid(m));
    for (const [id, n] of [...alarmIds]) if (nid(n) === nid(m)) silence(id);
    return;
  }
  hush(m);
  for (const [id, n] of [...alarmIds]) if ((m.id && nid(n) === nid(m)) || (m.pull_alarm && alertKey(n) === alertKey(m))) { silence(id); if (m.answered) bringBack(live.view, id); }
}
let askAt = null;   // where the key shows while sound is wanted but still locked (nowhere else: Settings has the switch)

function audio() {
  if (!ctx) {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    ctx = new AC();
    ctx.onstatechange = () => {   // it starts a moment after the tap, and iOS can interrupt it
      render();
      window.dispatchEvent(new Event('rc-audio'));   // the Settings switch follows
    };
  }
  if (ctx.state !== 'running' && ctx.state !== 'closed') ctx.resume();   // Safari says 'interrupted' after a call
  return ctx;
}
const ready = () => !!ctx && ctx.state === 'running';

export const isSounding = () => alarmTimer !== null;   // an alarm is repeating its phrase
export function chime() { const a = audio(); if (a) play(a, 'warn'); }
// The finish sound of a cook (the completion screen). 'played'; 'locked' when the browser has not allowed sound yet (it needs a tap,
// and armUnlock() brings it back); 'off' when sound, the volume or the Cook complete switch in Settings is off; 'alarm' while an alarm is sounding.
export function celebrate() {
  if (!want || prefs.volume <= 0 || !prefs.levels.complete) return 'off';
  if (isSounding()) return 'alarm';   // never play over an alarm
  const a = audio();
  if (!a) return 'off';
  if (!ready()) return 'locked';
  play(a, 'complete');
  return 'played';
}
function alarmBurst() { const a = audio(); if (a) play(a, 'alarm'); }

// Compact icon key: a speaker whose mark says the state (waves = on, cross = off, "!" = tap to enable), so the
// state isn't carried by color alone and the key stays small in a crowded header.
const ICON = {
  on: '<path d="M4 9v6h4l5 4V5L8 9H4z"/><path d="M16 9a4 4 0 010 6M18.5 6.5a8 8 0 010 11"/>',
  off: '<path d="M4 9v6h4l5 4V5L8 9H4z"/><path d="M16.5 9.5l5 5M21.5 9.5l-5 5"/>',
  ask: '<path d="M4 9v6h4l5 4V5L8 9H4z"/><path d="M18 8v5M18 16.5v.5"/>',
};

// The key is on the page only while sound is wanted but locked: browsers block sound until the page is tapped,
// and without it nothing says so. After the first tap it goes away again; full screen keeps it (see index.js).
export function placeKey() {
  if (!keyEl || !askAt) return;
  const ask = want && !ready();
  if (ask && keyEl.parentNode !== askAt) askAt.append(keyEl);
  else if (!ask && keyEl.parentNode === askAt && !document.fullscreenElement) keyEl.remove();
}

function render() {
  if (!keyEl) return;
  placeKey();
  const on = want && ready();
  const state = !want ? 'off' : on ? 'on' : 'ask';
  // volume 0 or the Warning switch off leaves pull warnings silent; the alarm still sounds (never below ALARM_FLOOR)
  const alarmOnly = on && (prefs.volume <= 0 || !prefs.levels.warn);
  const label = !want ? 'Sound off. Alerts are silent. Tap to turn sound on.'
    : alarmOnly ? 'Sound on, but only the alarm sounds: ' + (prefs.volume <= 0 ? 'volume is 0' : 'warnings are switched off in settings') + '. Tap to turn sound off.'
    : on ? 'Sound on. Alerts play a sound. Tap to turn sound off.' : 'Sound not enabled yet. Tap once so this screen can play alert sounds.';
  keyEl.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${ICON[state]}</svg>`;
  keyEl.classList.toggle('snd-on', on);
  keyEl.classList.toggle('snd-ask', want && !on);
  keyEl.classList.toggle('snd-alarm', alarmOnly);
  keyEl.setAttribute('aria-pressed', String(on));
  keyEl.setAttribute('aria-label', label);
  keyEl.title = label;
}

// Another page of this browser (Settings, or this page restored by the Back button, which does not run it again)
// changed the choice: follow it, so the key asks for a tap or goes quiet without a reload.
window.addEventListener('storage', e => {
  if (e.key !== PREF && e.key !== null) return;
  let v = true;
  try { v = localStorage.getItem(PREF) !== 'off'; } catch (err) { /* storage blocked */ }
  if (v === want) return;
  want = v;
  if (!want) stopAll(ctx);
  render();
  window.dispatchEvent(new Event('rc-audio'));   // the Settings switch follows
});

function setWant(v) {
  want = v;
  try { localStorage.setItem(PREF, v ? 'on' : 'off'); } catch (e) { /* storage blocked */ }
  if (!v) stopAll(ctx);   // the key mutes sound only; the alarm banner stays until SILENCE or its 3 minutes (#131)
}

const EARLIER_MIN = [2, 5, 10];
const SNOOZE_MIN = 5;   // Not yet: quiet this long, on every screen, then the server asks again
const earlierOpen = new Set();   // alarms showing the Earlier choices: a repeat must not put the first question back
// The question at the pull temp (#586): Yes (starts what this question says: its `pull_next.preheat` goes back with the
// answer, #644), Earlier (the pull was a few minutes ago: the pull is backdated, a preheat is marked now) and Not yet.
// The prompt goes away only when the server says ok: with the request blocked it comes back with the reason, so the alarm
// is not lost on this screen. `error`: that reason.
function pullPrompt(id, n, error = '') {
  earlierOpen.delete(id);
  const answer = async back => {
    const r = FIXTURE ? { ok: true } : await command('pull', { prompt: true, preheat: n.pull_next.preheat }, back ? Date.now() - back * 60000 : null, n.cook_id || undefined);
    if (r && r.ok) { silence(id); hush(n); }   // answered here, and through the server on every other screen
    else pullPrompt(id, n, r && r.status && r.message ? r.message : 'the server cannot be reached.');   // no status: the request never got there, and the browser's own error text is not for the cook
  };
  const notYet = () => { silence(id); hushed.add(nid(n)); if (!FIXTURE) snoozeAlarm(n, SNOOZE_MIN); };
  showBanner({ id, level: 'alarm', text: noticeText(n), facts: [n.pull_next.ask, ...(error ? [`Not sent: ${error}`] : [])], actions: [
    { label: 'Yes', run: () => answer(0) },
    { label: 'Earlier', run: () => { earlierOpen.add(id); showBanner({ id, level: 'alarm', text: noticeText({ ...n, text: 'Pulled how long ago?' }), facts: [n.pull_next.ask],
      actions: [...EARLIER_MIN.map(m => ({ label: m + ' min', run: () => answer(m) })), { label: 'Back', run: () => pullPrompt(id, n) }] }); } },
    { label: 'Not yet', run: notYet },
  ] });
}

function startAlarm(n, quiet = false) {
  if (hushed.has(nid(n))) return;   // silenced on another screen while this page was away
  if (n.pull_alarm && readSilenced().includes(pullAlarmKey(n))) return;
  const id = 'alarm' + (n.cook_id ? '-' + n.cook_id : '');
  alarmIds.set(id, n);
  // The probe is at the pull temp: ask, and name what Yes starts (#586). Nothing starts before the tap, and only a screen
  // with the control key can answer; the others show the question and SILENCE. A reading in doubt or one that has stopped
  // comes without the question (`pull_next`).
  if (n.pull_next && canControl()) {
    if (earlierOpen.has(id)) return;   // the cook is choosing: a repeat of the alarm waits
    pullPrompt(id, n);
  } else {
    earlierOpen.delete(id);
    showBanner({ id, level: 'alarm', text: noticeText(n), facts: n.pull_next ? [n.pull_next.ask] : undefined,
      actions: [{ label: 'SILENCE', run: () => { silence(id); hush(n); if (canControl() && !FIXTURE) silenceAlarm(n); } }] });   // another cook's alarm starts with its name
  }
  if (quiet) return;   // put back by a seek: the banner only, the sound is for an alarm that just came
  alarmUntil = Date.now() + ALARM_FOR_MS;
  if (prefs.vibrate && navigator.vibrate) navigator.vibrate([300, 150, 300, 150, 300]);
  if (want && ready()) alarmBurst();
  clearInterval(alarmTimer);
  alarmTimer = setInterval(() => {
    if (Date.now() > alarmUntil) { clearInterval(alarmTimer); alarmTimer = null; return; }
    if (want && ready()) alarmBurst();
    if (prefs.vibrate && navigator.vibrate) navigator.vibrate([300, 150, 300]);
  }, ALARM_EVERY_MS);
}

// What the settings panel needs from here: the on/off state, and a way to hear a level.
export const soundApi = {
  isWanted: () => want,   // the saved choice, which Settings shows
  isOn: () => want && ready(),   // what the key shows: before the first tap it asks to be enabled, so the switch is off too
  set: v => { if (!v) { setWant(false); render(); return; } setWant(true); audio(); setTimeout(() => { if (ready()) chime(); render(); }, 60); },
  preview: (level, set) => { const a = audio(); if (a && ready()) play(a, level, set); else if (a) setTimeout(() => { if (ready()) play(a, level, set); }, 80); },
};

// With an id: that alarm only, and the sound goes on while another cook's alarm is still up. Without: all of them.
export function silence(id) {
  for (const x of id ? [id] : ['alarm', ...alarmIds.keys()]) { removeBanner(x); alarmIds.delete(x); earlierOpen.delete(x); }
  if (alarmIds.size) return;
  stopAll(ctx);
  clearInterval(alarmTimer);
  alarmTimer = null;
}

// The alarm on a cook's banner is over. One it had replaced may still hold (a mark undone, then put back with another
// time, or a pull alarm under a question): show that again, the newest that nobody silenced. A moment later, because one
// mark can end several alarms, each with its own message.
function bringBack(view, id) {
  setTimeout(() => {
    if (alarmIds.has(id)) return;
    const quiet = x => x.silenced || hushed.has(nid(x)) || (x.pull_alarm && readSilenced().includes(pullAlarmKey(x)));
    const n = view.notices.filter(x => x.level === 'alarm' && alertKey(x) && 'alarm-' + x.cook_id === id && !quiet(x)).pop();
    if (n) startAlarm(n, late.has(nid(n)) && !heard.has(nid(n)));   // one this page never sounded comes back without sound too
  }, 500);
}

// Show an alarm from before this page connected, without sound, unless it was silenced or the cook's banner has a newer one.
function raiseLate(n) {
  const up = alarmIds.get('alarm-' + n.cook_id);
  if (!n.silenced && !(up && Date.parse(up.t) > Date.parse(n.t))) startAlarm(n, true);
}

function onNotice(view) {
  for (const n of view.notices) {
    if (heard.has(nid(n))) continue;
    if (n.age_s != null && n.alerts_rev != null) {   // from the list of active alerts. Not heard: if its own notice is still on the way, that one sounds
      if (n.level === 'alarm' && !late.has(nid(n))) { late.add(nid(n)); raiseLate(n); }
      continue;
    }
    heard.add(nid(n));
    if (String(n.id).startsWith('local-') || n.age_s != null || Date.now() - n.rx > FRESH_MS) continue;   // age_s: raised before this page connected
    if (n.level === 'alarm') startAlarm(n);
    else if (n.level === 'warn' && want && ready() && prefs.levels.warn) chime();
    else if (n.level === 'info' && want && ready() && prefs.levels.info) { const a = audio(); if (a) play(a, 'info'); }
  }
}

// the key itself: kept off the page except where nothing else can reach the setting (full screen hides the menu)
export const soundKey = () => keyEl;

// Any first tap on the page unlocks audio if sound is wanted. Pages with no alerts of their own (Home, setup) arm
// this too, so Settings there shows the real state of the sound instead of "off" until something is tapped.
// The key handles its own press: if this ran first for a press on the key, the audio would already be
// running by the time the key's click handler looked, and the click would turn sound off.
// `click`, not `pointerdown`: unlocking takes the key off the page, and a header that moves between press and
// release loses the click. A touch only counts as a tap for the browser once it ends, too.
// It never stops listening: a call or a locked screen can interrupt sound later, and a tap anywhere should bring
// it back (#327). While sound runs, or is not wanted, a tap does nothing here.
let armed = false;
export function armUnlock() {
  if (armed) return;
  armed = true;
  const unlock = (e) => {
    if (keyEl && keyEl.contains(e.target)) return;
    if (e.type === 'keydown' && e.key === ' ' && e.target.matches?.('input[type=checkbox]')) return;   // Space on a switch: its click brings sound back
    if (want && !ready()) { audio(); setTimeout(render, 60); }
  };
  document.addEventListener('click', unlock, true);
  document.addEventListener('keydown', unlock, true);
}

export function initAlerts(store, { mount, askMount = null, keyClass = '', group = false } = {}) {
  askAt = askMount;
  canControl = () => store.view.canControl;
  window.addEventListener('rc-prefs', render);   // volume or Warning changed in the settings: the key's label follows
  keyEl = document.createElement('button');
  keyEl.type = 'button';
  keyEl.className = (keyClass + ' snd').trim();
  keyEl.onclick = () => soundApi.set(!(want && ready()));   // turning on plays a test chime once the context runs
  if (mount) (group ? keyGroup(mount) : mount).append(keyEl);
  armUnlock();
  // notices already on screen when the page loads are not new
  store.subscribe((view, why) => {
    if (why === 'notice') onNotice(view);
    else if (why === 'over') { for (const [id, n] of [...alarmIds]) if (view.over.has(alertKey(n)) || view.over.has('notice|' + nid(n))) { silence(id); bringBack(view, id); } }
    else if (why === 'silenced') silencedElsewhere(view.silenced);
    else if (why === 'seek') {
      // the demo's scrub bar moved the clock: the alarms up are those raised by then, dismissed ones included, without sound
      silence();
      hushed.clear();
      view.notices.forEach(n => heard.add(nid(n)));
      const last = new Map();
      for (const n of view.notices) if (n.level === 'alarm') last.set(n.cook_id || '', n);
      last.forEach(n => startAlarm(n, true));
    }
    else if (why === 'snapshot') view.notices.forEach(n => { if (n.age_s == null) heard.add(nid(n)); });
    else if (why === 'missing') for (const id of ['alarm', 'alarm-' + view.cookId]) silence(id);   // this cook is gone: its alarm ends, another cook's goes on
  });
  render();
}
