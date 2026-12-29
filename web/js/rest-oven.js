// What the phone and the main page say about the sear oven during the rest and the sear preheat (#229, #298). The answer is the engine's (State
// `rest_oven`, docs/VIEW_STATE.md); only the words are here, so the pages agree with the oven note and the alarms.
import { ampm, f0, restStyle } from './util.js';
import { LEAVE_PROBE, SEAR, after, preheat } from './words.js';

// For a resting or preheating cook with a sear, whose rest ends at `end` (ms): {head, why} for the phone, `line` for the main page,
// and the countdown's `label` for both.
export function restOvenText(st, end) {
  const plan = st.plan || {}, how = restStyle(plan);
  // an older server does not send the field: the plan's advice, as before
  const { step, rest_over: over, marked, target_f } = st.rest_oven || { step: 'heat', target_f: plan.sear_oven_f };
  const sear = f0(target_f) + '°F', low = s => s[0].toLowerCase() + s.slice(1);
  const say = (head, why) => ({ head, why, label: over ? 'Rest is over' : 'Rest ends in', line: over ? head : `Resting ${how} · ${low(head)}` });
  if (step === 'in') return over ? say('Sear now', SEAR) : say(`Sear at ${ampm(end)}`, LEAVE_PROBE);
  if (step === 'check') return say('Check oven', after(`When oven is at ${sear}`, SEAR) + (marked ? '' : ' If not, heat it first.'));
  // with no oven reading there is nothing to see climbing
  if (step === 'heating') return say(`Keep oven heating to ${sear}`, !over ? LEAVE_PROBE : st.rest_oven?.oven_f != null ? after('If it has stopped climbing', SEAR) : after(`When oven is at ${sear}`, SEAR));
  return say('Preheat now', preheat(sear) + ' ' + LEAVE_PROBE);
}
