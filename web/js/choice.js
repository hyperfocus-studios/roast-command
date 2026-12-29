// The shared segmented control (#420, option A). The markup is a .rc-choice element holding <button>s;
// choice() gives it radio roles and the arrow keys, choiceSync() marks the chosen button. The page keeps its
// own click handler: arrow keys press the neighbor, so a page needs no key code of its own.
const live = b => !b.disabled && !b.hidden && b.offsetParent !== null;

export function choice(group, { label, kind = 'radio' } = {}) {
  group.classList.add('rc-choice');
  group.setAttribute('role', kind === 'tab' ? 'tablist' : 'radiogroup');
  if (label) group.setAttribute('aria-label', label);
  if (group._rcChoice) return group;
  group._rcChoice = kind;
  group.addEventListener('keydown', e => {
    const bs = [...group.querySelectorAll(':scope>button')].filter(live), i = bs.indexOf(document.activeElement), n = bs.length;
    const j = i < 0 ? -1 : { ArrowLeft: (i + n - 1) % n, ArrowUp: (i + n - 1) % n, ArrowRight: (i + 1) % n, ArrowDown: (i + 1) % n, Home: 0, End: n - 1 }[e.key] ?? -1;
    if (j < 0) return;
    e.preventDefault(); bs[j].focus(); bs[j].click();
  });
  choiceSync(group, () => false);   // roles now; the page marks the chosen one
  return group;
}

// on(button) says which one is chosen. Only the chosen button (or the first, if none) is a tab stop.
export function choiceSync(group, on) {
  const tab = group._rcChoice === 'tab', bs = [...group.querySelectorAll(':scope>button')];
  const hit = bs.findIndex(on);
  bs.forEach((b, i) => {
    b.setAttribute('role', tab ? 'tab' : 'radio');
    b.setAttribute(tab ? 'aria-selected' : 'aria-checked', String(i === hit));
    b.removeAttribute(tab ? 'aria-checked' : 'aria-selected');
    b.tabIndex = i === hit || (hit < 0 && i === 0) ? 0 : -1;
  });
}
