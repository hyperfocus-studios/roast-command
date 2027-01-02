// The picture of an award: a struck coin for one good cook, or a hanging medal for a record built over many. The files are in
// web/trophies/ (scripts/make_trophy_art.py). Text on the page carries the meaning; the picture is decoration.
export const MEDALS = new Set(['campaign-prime-rib', 'campaign-chicken', 'campaign-top-loin', 'campaign-pork-rib-roast', 'campaign-pork-loin', 'campaign-tri-tip',
  'service-medal', 'months-aboard', 'weekly-streak', 'annual-service', 'four-quarters', 'steady-hand', 'full-muster']);

// the top level is gold, the one before it silver, and any before that bronze
export const metalOf = (levels, level) => (level >= levels ? 'gold' : level === levels - 1 ? 'silver' : 'bronze');

export const pictureOf = (id, levels = 1, level = 1) =>
  `trophies/${id}${id === 'platinum' ? '' : '-' + (MEDALS.has(id) ? level : metalOf(levels, level))}.webp`;

export const picture = (id, levels, level) => `<img class="award-art" src="${pictureOf(id, levels, level)}" width="112" height="112" alt="" loading="lazy">`;

// On the Record: a button that opens the award (js/trophies.js). One not yet earned shows REDACTED (js/redact.js) and never loads its picture.
export function badge(id, { levels = 1, got = 0, earned = got > 0 } = {}) {
  const level = got || (earned ? 1 : 0);
  return `<button type="button" class="coin${earned ? '' : ' unearned'}" data-award="${id}" data-level="${level}" aria-haspopup="dialog">` +
    (earned ? picture(id, levels, level) : '<canvas class="redact" aria-hidden="true"></canvas>') + '</button>';
}
