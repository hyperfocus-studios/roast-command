// Full screen for the whole app (docs/NAVIGATION.md). Settings is the only switch; this module remembers it for
// this device and brings full screen back after a page load. A browser leaves full screen when the page navigates and
// only enters it from a completed tap (click) or a key press other than Esc, so each page shows a small hint and enters
// on the first one. Not pointerdown: a touch only counts once the finger lifts, and the browser refuses before that.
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

let hint = null, leaving = false, stopListening = () => {};
function hideHint() { hint?.remove(); hint = null; stopListening(); }
// the browser drops full screen while the page unloads; that is not the person turning it off
addEventListener('pagehide', () => { leaving = true; });
// Back can restore this page from the browser's cache: it is live again, so Esc counts again and the hint comes back
addEventListener('pageshow', (e) => { if (e.persisted) { leaving = false; armFullscreen(); } });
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
  const go = (e) => {
    if (e.type === 'keydown' && e.key === 'Escape') return;   // Esc is a refused gesture and means "leave", not "enter"
    // Settings' own button enters or leaves by itself; a menu link is about to change the page; Home's Open on phone button shows a code
    // (it is hidden in full screen, so entering on that press would remove the button and the code)
    if (e.target.closest?.('[data-fs-toggle], [data-act="phone"], a[href]')) return;
    hideHint();
    if (wantsFullscreen() && !document.fullscreenElement) document.documentElement.requestFullscreen().catch(() => {});
  };
  stopListening = () => { removeEventListener('click', go, true); removeEventListener('keydown', go, true); stopListening = () => {}; };
  addEventListener('click', go, true); addEventListener('keydown', go, true);
}
