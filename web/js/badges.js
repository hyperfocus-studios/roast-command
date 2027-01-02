// The picture of an award: a struck coin for one good cook, or a hanging medal for a record built over many. The files are in
// web/trophies/ (scripts/make_trophy_art.py). Text on the page carries the meaning; the picture is decoration.
import { esc } from './util.js';

export const MEDALS = new Set(['campaign-prime-rib', 'campaign-chicken', 'campaign-top-loin', 'campaign-pork-rib-roast', 'campaign-pork-loin', 'campaign-tri-tip', 'campaign-bottom-round',
  'service-medal', 'months-aboard', 'weekly-streak', 'annual-service', 'four-quarters', 'steady-hand', 'full-muster']);

// the top level is gold, the one before it silver, and any before that bronze
export const metalOf = (levels, level) => (level >= levels ? 'gold' : level === levels - 1 ? 'silver' : 'bronze');

export const pictureOf = (id, levels = 1, level = 1) =>
  `trophies/${id}${id === 'platinum' ? '' : '-' + (MEDALS.has(id) ? level : metalOf(levels, level))}.webp`;

export const picture = (id, levels, level) => `<img class="award-art" src="${pictureOf(id, levels, level)}" width="112" height="112" alt="" loading="lazy">`;

// On the Record: a button that opens the award (js/trophies.js). One not yet earned shows REDACTED (js/redact.js) and never loads its picture.
// `date` is the day a row of "Latest" was earned: a ribbon can be earned again, and the dialog shows that day, not the last one.
export function badge(id, name, { levels = 1, got = 0, date = '' } = {}) {
  return `<button type="button" class="coin${got ? '' : ' unearned'}" data-award="${esc(id)}" data-level="${got}" data-date="${esc(date)}" aria-haspopup="dialog" aria-label="Open ${esc(name)}${got ? '' : ', not yet earned'}">` +
    (got ? picture(id, levels, got) : '<canvas class="redact" aria-hidden="true"></canvas>') + '</button>';
}

// an award that can be earned again keeps the highest level it ever reached, also when a new month, quarter or year has started
export const topReached = c => Math.max(0, ...c.history.map(h => h.level));
