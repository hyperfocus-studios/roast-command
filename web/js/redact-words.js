// A hidden trophy on the Record: black bars in place of its name and rule. The widths are invented here and come from nothing in the data.
const bar = n => `<i class="blk" style="width:${n}ch"></i>`;
const LINES = [[9, 5, 11, 4], [6, 12, 3, 8], [11, 4, 7, 9], [5, 8, 10, 6], [12, 6, 4, 9]];
const nth = id => (parseInt(String(id).replace(/\D/g, ''), 10) || 0) % 5;   // the server calls them hidden-1, hidden-2 and so on
const both = (said, seen) => `<span class="vh">${said}</span><span aria-hidden="true">${seen}</span>`;
export const hiddenName = id => both('Hidden trophy', bar([13, 10, 15, 11, 12][nth(id)]));
export const hiddenRule = id => {
  const [a, b, c, d] = LINES[nth(id)];
  return both('Found by cooking well and never by rushing. It shows here once earned.', `Awarded for ${bar(a)} ${bar(b)} ${bar(c)} and ${bar(d)} ${bar(b + 2)}.`);
};
