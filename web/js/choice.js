// The shared segmented control (#420). The markup is a .rc-choice element holding <button>s (css/components.css).
// choice(group, on) is the one call: it gives the group radio roles and the arrow keys, marks the chosen button and
// keeps a single tab stop. It is safe to call again after every redraw, in any order. The page keeps its own click
// handler: an arrow key presses the neighbor, so a page needs no key code of its own.
//   on(button) says which button is chosen. Leave it out to keep what is marked now.
// An ordinary row of toggle buttons (aria-pressed) takes only the class, not this function.
const live = b => !b.disabled && !b.hidden && b.offsetParent !== null;
const buttons = group => [...group.querySelectorAll(':scope>button')];

export function choice(group, on) {
  group.classList.add('rc-choice');
  group.setAttribute('role', 'radiogroup');
  if (!group._rcChoice) {
    group._rcChoice = true;
    group.addEventListener('keydown', e => {
      if (e.altKey || e.ctrlKey || e.metaKey) return;   // Alt+Left is Back, Ctrl+End is the end of the page
      const bs = buttons(group).filter(live), i = bs.indexOf(document.activeElement), n = bs.length;
      const j = i < 0 ? -1 : { ArrowLeft: (i + n - 1) % n, ArrowUp: (i + n - 1) % n, ArrowRight: (i + 1) % n, ArrowDown: (i + 1) % n, Home: 0, End: n - 1 }[e.key] ?? -1;
      if (j < 0) return;
      e.preventDefault(); bs[j].focus(); bs[j].click();
    });
  }
  const bs = buttons(group), now = bs.map(b => b.getAttribute('aria-checked') === 'true');
  const hit = bs.findIndex(on ? b => !!on(b) : (_, i) => now[i]);
  bs.forEach((b, i) => {
    b.setAttribute('role', 'radio');
    b.setAttribute('aria-checked', String(i === hit));
    b.removeAttribute('aria-pressed');
    b.tabIndex = i === hit || (hit < 0 && i === 0) ? 0 : -1;   // the chosen one, or the first when none is
  });
  return group;
}
