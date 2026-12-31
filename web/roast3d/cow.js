// The steer on its own: createCow() is createCuts() of cuts3d.js with the beef data, kept for pages that only show beef.
import { createCuts, cutsOf } from './cuts3d.js';
import { BEEF } from './animals/beef.js';

export { CUTS_CLIP_S as COW_CLIP_S } from './cuts3d.js';
export const SECTIONS = BEEF.sections, CUTS = cutsOf(BEEF);
export const createCow = (container, opts) => createCuts(container, BEEF, opts);
