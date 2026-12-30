// The "Name probe" dialog on the Probes page (#114): gives a probe of a heard transmitter a new name, or an existing one, after
// the person confirms the transmitter is theirs (POST /api/radio/name; the server checks everything again).
// Names and ids are untrusted: they go in as text, never as HTML.
import { nameProbe } from './commands.js';
import { $, f1, ageText, LINK } from './util.js';

const AIR_MODELS = ['Thermopro-TP11'];   // the ones made for oven air: the role a new name starts with
let now = null;          // what the dialog is about: { model, device_id, probe }
let find = () => null;   // the latest { d, u, age, held } for it, from the page
let done = () => {};     // after it closes: (message or null)
let busy = false;

const picked = () => $('npOld').checked;
const option = (value, text, off) => { const o = new Option(text, value); o.disabled = !!off; return o; };

// Why it can't be saved now, or '' when the transmitter is still there with a reading
function blocked() {
  const f = find(now);
  if (!f) return 'This probe can no longer be named. Close this and check the list.';
  if (f.age >= LINK.lostGapS) return `Id ${now.device_id} has gone quiet. Wait until it is heard again.`;
  if (f.u.temp_f == null) return `Probe ${now.probe} is unplugged. Plug it in first.`;
  if (f.held) {
    return `${f.held.name} is in ${f.held.cook}, and its transmitter has been silent since id ${now.device_id} appeared. If this is that transmitter with new batteries, answer the question on the cook's page. If no question comes in 15 minutes, remove the probe from the cook, then name it here.`;
  }
  return '';
}

// Every second and after each answer from the server: the live reading, and whether it can be saved
export function refreshNaming() {
  if (!now || !$('npDlg').open) return;
  const f = find(now), why = blocked();
  $('npNow').textContent = !f || f.u.temp_f == null ? 'no reading' : `${f1(f.u.temp_f)}°F, read ${ageText(Math.round(f.age))}`;
  if ($('npWhy').textContent !== why) $('npWhy').textContent = why;
  $('npNewBox').hidden = picked();
  $('npOldBox').hidden = !picked();
  const o = $('npPick').selectedOptions[0];
  $('npEffect').textContent = picked() && o && o.value ? `${o.dataset.name} stops reading probe ${o.dataset.probe} of id ${o.dataset.dev || 'any'} and reads this one.` : '';
  $('npSave').disabled = busy || !!why || !$('npMine').checked || !(picked() ? $('npPick').value : $('npName').value.trim());
}

// `names`: [{ probe_id, name, dev, probe, cook }] every name in the probe list, cook = the running cook that holds it
export function openNaming(target, { d, names, lookup, closed }) {
  now = target; find = lookup; done = closed; busy = false;
  $('npH').textContent = `Name probe ${target.probe}`;
  $('npModel').textContent = d.name ? `${d.name} (${d.model})` : d.model;
  $('npId').textContent = target.device_id;
  $('npName').value = ''; $('npMine').checked = false; $('npErr').textContent = '';
  $('npRole').value = AIR_MODELS.includes(d.model) ? 'ambient' : 'meat';
  $('npNew').checked = true;
  $('npKind').hidden = !names.length;
  $('npPick').replaceChildren(option('', 'Choose a name'), ...names.map(n => {
    const o = option(n.probe_id, n.cook ? `${n.name} (in ${n.cook})` : n.name, n.cook);
    Object.assign(o.dataset, { name: n.name, probe: n.probe, dev: n.dev });
    return o;
  }));
  $('npDlg').showModal();
  refreshNaming();
  $('npName').focus();
}

async function save(e) {
  e.preventDefault();
  if ($('npSave').disabled) return;
  const t = now;
  busy = true; $('npErr').textContent = ''; refreshNaming();
  const r = await nameProbe({ ...t, confirm: true, ...(picked() ? { probe_id: $('npPick').value } : { name: $('npName').value.trim(), role: $('npRole').value }) });
  if (now !== t) return;   // closed meanwhile
  busy = false;
  if (r.ok) { finish(r.message); return; }
  $('npErr').textContent = r.status ? r.message : "Can't reach the server. Check the list before you try again.";
  refreshNaming();
}
function finish(message) { const cb = done; now = null; $('npDlg').close(); cb(message); }

$('npForm').addEventListener('submit', save);
$('npForm').addEventListener('input', refreshNaming);
$('npCancel').addEventListener('click', () => $('npDlg').close());
$('npDlg').addEventListener('close', () => { if (now) finish(null); });   // Escape and Cancel; a save has cleared `now`
