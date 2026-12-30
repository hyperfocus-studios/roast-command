// "Open on phone" (#512): a QR code for a cook's phone page, drawn here with the vendored qrcode-generator
// (web/vendor/qrcode-generator/, MIT), so no outside service ever sees the address or the key.
//
// The link is <origin>/phone.html?cook=<id>. A viewer who can control the cook gets the key too, in the part after "#":
// a fragment is not sent to the server (the server's own log has none; a reverse proxy sees the /ws?key= request the page
// makes afterwards, as it does for ?key=), and js/state.js saves it and takes it out of the address bar, like ?key=.
// A view-only viewer's code carries no key.
import qrcode from '../vendor/qrcode-generator/qrcode.mjs';
import { esc } from './util.js';

// A phone cannot reach the computer's own name, so a code made on one points nowhere.
export const isLoopback = host => /^(localhost|\[?::1\]?|127(\.\d+){3})$/i.test(host);

// The browser window is in full screen (F11) or the page is (its own Full screen button). document.fullscreenElement only
// knows the second; display-mode: fullscreen is true for both.
const fsQuery = () => (window.matchMedia ? matchMedia('(display-mode: fullscreen)') : null);
export const isFullscreen = () => !!document.fullscreenElement || !!fsQuery()?.matches;
// Call f when full screen starts or ends, either kind.
export function onFullscreenChange(f) {
  document.addEventListener('fullscreenchange', f);
  fsQuery()?.addEventListener?.('change', f);
}

// base: this page's address (location.href), so the link stays under the same path (the demo is not at the root) and keeps
// fixture/play. key: only for a viewer who can control the cook; leave it out for view only.
export function phoneUrl(base, cookId, key = '') {
  const keep = new URLSearchParams(new URL(base).search);
  const q = ['fixture', 'play', 'speed'].filter(k => keep.has(k)).map(k => k + '=' + encodeURIComponent(keep.get(k)));
  q.push('cook=' + encodeURIComponent(cookId));
  return new URL('phone.html', base).href + '?' + q.join('&') + (key ? '#key=' + encodeURIComponent(key) : '');
}

// The code as an <svg>. Black on white with a 4 module quiet zone whatever the theme: scanners need that contrast, so these
// are the one place the pages do not use color tokens.
export function qrSvg(text, label) {
  const qr = qrcode(0, 'M');
  qr.addData(text); qr.make();
  const n = qr.getModuleCount(), pad = 4;
  let d = '';
  for (let r = 0; r < n; r++) for (let c = 0; c < n; c++) if (qr.isDark(r, c)) d += `M${c + pad} ${r + pad}h1v1h-1z`;
  const side = n + 2 * pad;
  return `<svg class="rc-qr" viewBox="0 0 ${side} ${side}" role="img" aria-label="${esc(label)}" shape-rendering="crispEdges"><rect width="${side}" height="${side}" fill="#fff"/><path d="${d}" fill="#000"/></svg>`;
}

// The panel's inner HTML. `can` is whether this viewer controls the cook, `key` the key this tab holds, `href` the link that
// opens the phone page on this computer (the address in the panel is that link).
export function phonePanelHtml({ base = location.href, host = location.hostname, cookId, cookName, can, key, href = '' }) {
  if (isLoopback(host)) return '<p class="rc-qr-note">Open the control link the server printed. A phone cannot reach localhost.</p>';
  const withKey = !!(can && key);
  const url = phoneUrl(base, cookId, withKey ? key : '');
  const shown = phoneUrl(base, cookId);
  return qrSvg(url, `Code that opens the phone page for ${cookName || cookId}`) +
    `<div class="rc-qr-text"><p>Scan with your phone camera.</p>` +
    (withKey ? '<p class="rc-qr-note">This code carries the control key. Keep it off shared screens.</p>' : '<p class="rc-qr-note">This code gives view only.</p>') +
    `<p class="rc-qr-url">${href ? `<a href="${esc(href)}">${esc(shown)}</a>` : esc(shown)}</p></div>`;
}
