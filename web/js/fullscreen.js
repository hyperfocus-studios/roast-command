// Full screen for the whole app (docs/NAVIGATION.md). Settings is the only switch; this module remembers it for
// this device and brings full screen back after a page load. A browser leaves full screen when the page navigates and
// only enters it from a tap or key press, so each page shows a small hint and enters on the first one.
const KEY = 'rc-fullscreen';
const wide = () => matchMedia('(min-width: 601px)').matches;   // phones do not offer it
const can = () => !!document.documentElement.requestFullscreen;

export function wantsFullscreen() {
  try { return localStorage.getItem(KEY) === 'on'; } catch (e) { return false; }   // storage blocked
}
export function rememberFullscreen(on) {
  try { if (on) localStorage.setItem(KEY, 'on'); else localStorage.removeItem(KEY); } catch (e) { /* storage blocked */ }
  if (!on) hideHint();
}
export const fullscreenOffered = () => can() && wide();

let hint = null, leaving = false;
function hideHint() { hint?.remove(); hint = null; }
// the browser drops full screen while the page unloads; that is not the person turning it off
addEventListener('pagehide', () => { leaving = true; });
// Esc (or the browser) left full screen on this page: the person turned it off, so do not ask again on the next page
document.addEventListener('fullscreenchange', () => {
  if (document.fullscreenElement) { hideHint(); return; }
  if (!leaving && wantsFullscreen()) rememberFullscreen(false);
});

export function armFullscreen() {
  if (!fullscreenOffered() || !wantsFullscreen() || document.fullscreenElement || hint) return;
  hint = document.createElement('div');
  hint.className = 'fs-hint'; hint.setAttribute('role', 'status');
  hint.textContent = 'Tap anywhere to go full screen';
  document.body.append(hint);
  const go = () => {
    removeEventListener('pointerdown', go, true); removeEventListener('keydown', go, true);
    hideHint();
    if (wantsFullscreen() && !document.fullscreenElement) document.documentElement.requestFullscreen().catch(() => {});
  };
  addEventListener('pointerdown', go, true); addEventListener('keydown', go, true);
}
