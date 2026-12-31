// What the phone and the main page say about the sear oven during the rest and the sear preheat (#229, #298). The answer is the engine's (State
// `rest_oven`, docs/VIEW_STATE.md); only the words are here, so the pages agree with the oven note and the alarms.
import { T, ampm, f0, restStyle } from './util.js';
import { LEAVE_PROBE, SEAR, after, coolBy, preheat, preheatAt, tent, tentShort } from './words.js';

// For a resting or preheating cook with a sear, whose rest ends at `end` (ms): {head, why} for the phone, `line` for the main page,
// and the countdown's `label` for both.
export function restOvenText(st, end) {
  const plan = st.plan || {}, bare = plan.rest_uncovered !== false;
  // an older server does not send the field: the plan's advice, as before
  const { step, rest_over: over, marked, target_f, heat_at, tent: foil, cool } = st.rest_oven || { step: 'heat', target_f: plan.sear_oven_f };
  const sear = f0(target_f) + '°F', low = s => s[0].toLowerCase() + s.slice(1);
  // past the planned rest, waiting for dinner: the foil comes first, unless the oven is to be heated now
  const dinner = cool && plan.dinner_time ? ampm(T(plan.dinner_time)) : null, wrap = tent(bare, !!dinner);
  const say = (head, why) => ({ head, why: (!foil ? why : step === 'heat' ? `${why} ${wrap}` : `${wrap} ${why}`) + (dinner ? ` ${coolBy(dinner)}` : ''), label: over ? 'Rest is over' : 'Rest ends in',
    line: over ? head : `${foil ? tentShort(bare) : `Resting ${restStyle(plan)}`} · ${low(head)}${dinner ? ` · roast cool by ${dinner}` : ''}` });
  if (step === 'in') return over ? say('Sear now', SEAR) : say(`Sear at ${ampm(end)}`, (heat_at ? 'Oven is hot. ' : '') + LEAVE_PROBE);   // heat_at: the rest waits for a later dinner
  if (step === 'check') return say('Check oven', after(`When oven is at ${sear}`, SEAR) + (marked ? '' : ' If not, heat it first.'));
  // with no oven reading there is nothing to see climbing
  if (step === 'heating') return say(`Keep oven heating to ${sear}`, !over ? LEAVE_PROBE : st.rest_oven?.oven_f != null ? after('If it has stopped climbing', SEAR) : after(`When oven is at ${sear}`, SEAR));
  if (step === 'wait') return say(`Heat oven at ${ampm(T(heat_at))}`, preheatAt(sear, ampm(T(heat_at))) + ' ' + LEAVE_PROBE);
  return say('Preheat now', preheat(sear) + ' ' + LEAVE_PROBE);
}
