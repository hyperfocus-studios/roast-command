// "Open on phone" (#512): a QR code for a cook's phone page, drawn here with the vendored qrcode-generator
// (web/vendor/qrcode-generator/, MIT), so no outside service ever sees the address or the key.
//
// The link is <origin>/phone.html?cook=<id>. A viewer who can control the cook gets the key too, in the part after "#":
// a fragment is not sent to the server (no log line has it), and js/state.js saves it and takes it out of the address bar,
// like ?key=. A view-only viewer's code carries no key.
import qrcode from '../vendor/qrcode-generator/qrcode.mjs';
import { esc } from './util.js';

// A phone cannot reach the computer's own name, so a code made on one points nowhere.
export const isLoopback = host => /^(localhost|\[?::1\]?|127(\.\d+){3})$/i.test(host);

// origin: location.origin. key: only for a viewer who can control the cook; leave it out for view only.
export function phoneUrl(origin, cookId, key = '') {
  return origin + '/phone.html?cook=' + encodeURIComponent(cookId) + (key ? '#key=' + encodeURIComponent(key) : '');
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

// The panel's inner HTML. `can` is whether this viewer controls the cook, `key` the key this tab holds.
export function phonePanelHtml({ origin = location.origin, host = location.hostname, cookId, cookName, can, key }) {
  if (isLoopback(host)) return '<p class="rc-qr-note">Open this page at the address the server printed, not localhost. A phone cannot reach localhost.</p>';
  const withKey = !!(can && key);
  const url = phoneUrl(origin, cookId, withKey ? key : '');
  return qrSvg(url, `Code that opens the phone page for ${cookName || cookId}`) +
    `<div class="rc-qr-text"><p>Scan with your phone camera.</p>` +
    (withKey ? '<p class="rc-qr-note">This code carries the control key. Keep it off shared screens.</p>' : '<p class="rc-qr-note">This code gives view only.</p>') +
    `<p class="rc-qr-url">${esc(phoneUrl(origin, cookId))}</p></div>`;
}
