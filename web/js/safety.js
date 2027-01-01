// Safety page (safety.html), prototype for #692. Every number here is from a source listed on the page.
// A link can open one meat: safety.html#chicken.
import { choice } from './choice.js';
import { $ } from './util.js';

const src = n => `<a href="#s${n}">source ${n}</a>`;
const MEATS = {
  beef: { min: 145, rest: 'then rest 3 min', bands: [[120, 130, 'Rare'], [130, 135, 'Med-rare'], [135, 140, 'Medium']],
    text: [`<b>Why cooks go lower.</b> Medium-rare is 130 to 135°F after the rest, and 145°F is past medium (${src(5)}).`,
      `<b>Why the risk is lower than for other meat.</b> On a whole, uncut piece of beef, bacteria are mostly on the outside, where the heat is highest. FDA lets restaurants serve an intact beef steak undercooked once both sides are seared to 145°F. That rule covers steaks, not roasts (${src(3)}).`,
      '<b>In the app.</b> Roast Command shows no minimum for beef, so no warning does not mean it reached 145°F.'] },
  pork: { min: 145, rest: 'then rest 3 min', bands: [],
    text: [`<b>Cooks and USDA agree here.</b> 145°F leaves a pork roast juicy and sometimes pink (${src(5)}).`,
      `<b>Why it is no longer higher.</b> The parasites once feared in pork die below 145°F, so FDA treats a pork roast like a beef roast. Its rule for undercooked steaks does not include pork (${src(3)}).`] },
  chicken: { min: 165, rest: 'no rest time listed', bands: [],
    text: [`<b>Why it is higher.</b> Poultry generally carries more bacteria, and more kinds, than other raw meat (${src(3)}).`,
      `<b>Why some cooks go lower.</b> 165°F works at once. A lower temperature also works if every part holds it long enough, as the chart below shows (${src(2)}). In a whole bird that is hard to confirm, because breast and thigh heat at different speeds.`] },
  ground: { min: 160, rest: 'ground beef and pork', bands: [],
    text: ['<b>Why a burger is not a roast.</b> Grinding mixes the outside of the meat into the middle, so the center needs the full temperature.',
      `<b>Tenderized roasts count too.</b> Blades, needles, and injected marinade can carry bacteria inside. Look for "blade tenderized" or "mechanically tenderized" on the label. FDA's restaurant rule for this meat is 155°F for 17 seconds (${src(3)}).`,
      '<b>In the app.</b> Roast Command does not ask whether a roast was tenderized.'] },
};
const LO = 110, HI = 170, at = f => (f - LO) / (HI - LO) * 100;
let meat = MEATS[location.hash.slice(1)] ? location.hash.slice(1) : 'beef';

function drawMeat() {
  const m = MEATS[meat];
  choice($('meat'), b => b.dataset.meat === meat);
  $('meatPanel').innerHTML = `<p class="min"><b>${m.min}°F</b><span>USDA minimum, ${m.rest}</span></p>
    ${m.bands.length ? `<div class="ruler" role="img" aria-label="USDA minimum ${m.min}°F.${m.bands.map(b => ` ${b[2]} ${b[0]} to ${b[1]}°F.`).join('')}">
      <div class="bar"></div>
      ${m.bands.map(([a, b, n]) => `<div class="band" style="left:${at(a)}%;width:${at(b) - at(a)}%"></div><div class="lab" style="left:${at((a + b) / 2)}%">${n}<br>${a}–${b}</div>`).join('')}
      <div class="mark" style="left:${at(m.min)}%"><span>USDA ${m.min}°F</span></div>
    </div><p class="bands">${m.bands.map(([a, b, n]) => `<span>${n} ${a}–${b}°F</span>`).join('')}</p>` : ''}${m.text.map(t => `<p>${t}</p>`).join('')}`;
}
$('meat').addEventListener('click', e => {
  const b = e.target.closest('button'); if (!b) return;
  meat = b.dataset.meat; history.replaceState(null, '', '#' + meat); drawMeat();
});
addEventListener('hashchange', () => { const h = location.hash.slice(1); if (MEATS[h]) { meat = h; drawMeat(); } });

// Seconds to hold, FSIS Revised Appendix A (2021): table 2 at 6.5-log (beef, pork), table 3 at 12% fat (chicken, the slowest column)
const M = 60, F = [130, 135, 140, 145, 150, 155, 160, 165];
const RED = { 130: 112 * M, 131: 89 * M, 132: 71 * M, 133: 56 * M, 134: 45 * M, 135: 36 * M, 136: 28 * M, 137: 23 * M, 138: 18 * M, 139: 15 * M, 140: 12 * M,
  141: 9 * M, 142: 8 * M, 143: 6 * M, 144: 5 * M, 145: 4 * M, 146: 169, 147: 134, 148: 107, 149: 85, 150: 67, 151: 54, 152: 43, 153: 34, 154: 27, 155: 22, 156: 17, 157: 14 };
const BIRD = { 136: 81.4 * M, 137: 65.5 * M, 138: 52.9 * M, 139: 43 * M, 140: 35 * M, 141: 28.7 * M, 142: 23.5 * M, 143: 19.3 * M, 144: 15.9 * M, 145: 13 * M, 146: 10.6 * M,
  147: 8.6 * M, 148: 6.8 * M, 149: 5.4 * M, 150: 4.2 * M, 151: 3.1 * M, 152: 2.3 * M, 153: 1.6 * M, 154: 1.1 * M, 155: 54.4, 156: 43, 157: 34, 158: 26.9, 159: 21.3, 160: 16.9, 161: 13.3, 162: 10.5 };
const say = (d, f) => d[f] ? (d[f] >= 90 ? `${+(d[f] / M).toFixed(1)} min` : `${Math.round(d[f])} sec`) : f < 140 ? 'not listed' : 'at once';

function drawChart() {
  const box = $('chart'), W = box.clientWidth, H = 300, L = 58, R = 12, T = 10, B = 44;
  const x = f => L + (f - 130) / 35 * (W - L - R), y = s => T + (1 - Math.log(s / 10) / Math.log(7200 / 10)) * (H - T - B);
  const path = d => Object.entries(d).map(([f, s], i) => `${i ? 'L' : 'M'}${x(+f).toFixed(1)},${y(s).toFixed(1)}`).join('');
  box.innerHTML = `<svg viewBox="0 0 ${W} ${H}" height="${H}" role="img" aria-label="Hold time by temperature. The numbers are in the table below.">
    ${[[10, '10 sec'], [60, '1 min'], [600, '10 min'], [3600, '1 hour']].map(([s, n]) => `<line class="g" x1="${L}" x2="${W - R}" y1="${y(s)}" y2="${y(s)}"/><text x="${L - 8}" y="${y(s) + 4}" text-anchor="end">${n}</text>`).join('')}
    ${F.filter((f, i) => W > 480 || i % 2 === 0).map(f => `<text x="${x(f)}" y="${H - 24}" text-anchor="middle">${f}</text>`).join('')}
    <text x="${(L + W - R) / 2}" y="${H - 4}" text-anchor="middle">Temperature of every part, °F</text>
    <path class="l k1" stroke="currentColor" d="${path(RED)}"/><path class="l k2" stroke="currentColor" d="${path(BIRD)}"/>
    <line class="x" y1="${T}" y2="${H - B}" hidden/></svg><div class="tip" hidden></div>`;
  const line = box.querySelector('.x'), tip = box.querySelector('.tip');
  box.onpointermove = e => {
    const f = Math.max(130, Math.min(165, Math.round(130 + (e.clientX - box.getBoundingClientRect().left - L) / (W - L - R) * 35)));
    line.setAttribute('x1', x(f)); line.setAttribute('x2', x(f)); line.removeAttribute('hidden');
    tip.innerHTML = `<b>${f}°F</b><br>Beef, pork: ${say(RED, f)}<br>Chicken: ${say(BIRD, f)}`; tip.hidden = false;
    tip.style.left = (x(f) + tip.offsetWidth + 14 > W ? x(f) - tip.offsetWidth - 10 : x(f) + 10) + 'px';
  };
  box.onpointerleave = () => { line.setAttribute('hidden', ''); tip.hidden = true; };
}
$('table').innerHTML = `<table><tr><th>Temperature</th><th>Beef, pork</th><th>Chicken</th></tr>${F.map(f => `<tr><td>${f}°F</td><td>${say(RED, f)}</td><td>${say(BIRD, f)}</td></tr>`).join('')}</table>`;

drawMeat(); drawChart();
new ResizeObserver(drawChart).observe($('chart').parentElement);
