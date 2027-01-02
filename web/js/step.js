// The current step as a page shows it (State `step`, docs/VIEW_STATE.md "The current step"). The server works it out and writes the words
// (roastcmd/steps.py); a page only picks the ones for its own clock and puts the times in its own time zone.
import { MIN, T, ampm, phaseTimes, phaseName, restEnd } from './util.js';
import { carveCheck } from './words.js';

const times = s => (s || '').replace(/\{([^{}]*)\}/g, (_, t) => ampm(T(t)));

// {name, end (ms or null), label, headline, detail, line} at `now` (ms, the cook's clock). Plain text: escape it.
export function stepAt(st, now) {
  const s = st.step || olderServer(st), end = T(s.ends_at), w = s.over && end != null && now >= end ? s.over : s;
  return { name: s.name, end, label: w.label || '', headline: times(w.headline), detail: times(w.detail), line: times(w.line) };
}

// A server from before `step`: the name of the phase, its clock and the check before carving. Remove this, with the fallbacks in
// `finalRest` and `restEnd`, in the release after the one that has the field (#561).
function olderServer(st) {
  const pt = phaseTimes(st), plan = st.plan || {}, p = st.profile || {}, t = pt.t;
  const end = { low_roast: T(st.prediction?.pull_time), rest: restEnd(st, pt), sear_preheat: t.sear, sear: t.sear == null ? null : t.sear + (plan.sear_min ?? 10) * MIN }[st.phase];
  const check = p.safe_temp_f && !['setup', 'low_roast'].includes(st.phase);
  const say = check ? `Check for ${Math.round(p.safe_temp_f)}°F before carving` : null;
  return { name: st.phase, ends_at: end, label: phaseName(st), headline: say, line: say, detail: check ? carveCheck(p.safe_spot || 'the thickest part', p.safe_temp_f, p.safe_two_spots) : '' };
}
