// The demo's scrub bar (#430): a slider for the replay clock, view.player (state.js). Loaded only by ?fixture=1&play=1.
// A seek rebuilds the page from the first message, so a moment looks the same reached forward or backward.
import { store } from './state.js';
import { ampm } from './util.js';

const link = document.createElement('link');
link.rel = 'stylesheet';
link.href = 'css/scrub.css';
document.head.append(link);

const MIN = 60000;
const bar = document.createElement('div');
bar.className = 'scrub';
bar.setAttribute('role', 'group');
bar.setAttribute('aria-label', 'Cook replay');
bar.innerHTML = '<label class="scrub-l" for="scrub-r">Demo only: drag to move through a simulated cook</label>'
  + '<output class="scrub-t" id="scrub-t" aria-hidden="true"></output>'
  + '<input class="scrub-r" id="scrub-r" type="range" step="1" aria-label="Time in the cook">';
document.body.append(bar);
document.documentElement.classList.add('has-scrub');

const r = bar.querySelector('input'), out = bar.querySelector('output');
let queued = null;
function show(min) {
  const p = store.view.player, ms = p.t0 + min * MIN, h = Math.floor(min / 60), m = min % 60;
  const text = `${ampm(ms)} · ${h ? h + 'h ' : ''}${m}m in`;
  out.textContent = text;
  r.setAttribute('aria-valuetext', text);
  r.style.setProperty('--fill', ((min - r.min) / (r.max - r.min) * 100).toFixed(2) + '%');
}
// one rebuild per frame, however fast the pointer moves
r.addEventListener('input', () => {
  const min = +r.value;
  show(min);
  if (queued) cancelAnimationFrame(queued);
  queued = requestAnimationFrame(() => { queued = null; store.view.player.seek(store.view.player.t0 + min * MIN); });
});

store.subscribe(view => {
  const p = view.player;
  if (!p) return;
  if (!r.max) { r.min = Math.ceil((p.from - p.t0) / MIN); r.max = Math.floor((p.to - p.t0) / MIN); }
  r.value = Math.round((p.pos - p.t0) / MIN);
  show(+r.value);
});
