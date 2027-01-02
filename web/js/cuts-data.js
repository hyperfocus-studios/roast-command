// The butcher names for the Cuts page (cuts.html, spike #576): groups, animals, sections and the cuts in them.
// Typed names only. No temperature, time, doneness or food-safety fact is here: those come from the app's profiles (see cuts.js).
// A cut with `cut: '<id>'` (a cut id of roastcmd/profiles.py) shows the real profiles; every other cut says "No profile yet".
// Every animal has a drawing in cuts-art.js keyed by its section ids. The page ships beef, pork, lamb, chicken and turkey (#576).
import { ANIMALS_3D } from '../roast3d/animals/index.js';
const S = (id, name, ...cuts) => ({ id, name, cuts: cuts.map(c => typeof c === 'string' ? { name: c } : c) });
// Sections of one drawing: rows of [suffix, name, ...cuts]; the id is <prefix>-<suffix> (no prefix for beef).
const mk = (prefix, rows) => rows.map(([suf, name, ...cuts]) => S(prefix ? `${prefix}-${suf}` : suf, name, ...cuts));
const BEEF = mk('', [
  ['chuck', 'Chuck', 'Chuck roast', 'Chuck eye roast', 'Flat iron steak', '7-bone chuck roast', 'Shoulder tender', 'Denver steak', 'Shoulder clod roast'],
  ['rib', 'Rib', { name: 'Prime rib roast', cut: 'prime_rib' }, 'Rib-eye steak', 'Back ribs', 'Tomahawk steak', 'Rib cap'],
  ['short-loin', 'Short loin', { name: 'Top loin roast', cut: 'top_loin' }, 'Strip steak', 'T-bone steak', 'Porterhouse steak', 'Tenderloin roast', 'Filet mignon'],
  ['sirloin', 'Sirloin', 'Top sirloin steak', { name: 'Tri-tip roast', cut: 'tri_tip' }, 'Picanha', 'Bavette'],
  ['round', 'Round', 'Top round roast', 'Bottom round roast', 'Eye of round roast', 'Rump roast', 'Sirloin tip (knuckle)'],
  ['brisket', 'Brisket', 'Brisket', 'Brisket flat', 'Brisket point'],
  ['shank', 'Shank', 'Fore shank', 'Cross-cut shank'],
  ['plate', 'Plate', 'Skirt steak', 'Short ribs', 'Hanger steak'],
  ['flank', 'Flank', 'Flank steak'],
]);
BEEF[2].label = 'Loin';
const PORK_SECTIONS = [
  ['shoulder', 'Shoulder', 'Boston butt', 'Picnic shoulder', 'Blade steaks', 'Pork jowl'],
  ['rib', 'Rib', { name: 'Bone-in rib roast', cut: 'pork_rib_roast' }, 'Baby back ribs', 'Rib chops', 'Country-style ribs'],
  ['loin', 'Loin', { name: 'Boneless loin roast', cut: 'pork_loin' }, 'Pork chops', 'Tenderloin', 'Sirloin roast'],
  ['belly', 'Belly', 'Bacon', 'Spare ribs', 'Fresh belly', 'St. Louis ribs'],
  ['leg', 'Leg', 'Fresh ham', 'Ham hock', 'Trotters', 'Leg steaks'],
];
const PORK = [S('pork-whole', 'Whole pig', 'Whole pig'), ...mk('pork', PORK_SECTIONS)];
const LAMB = [S('lamb-whole', 'Whole lamb', 'Whole lamb'), ...mk('lamb', [
  ['shoulder', 'Shoulder', 'Shoulder roast', 'Shoulder chops', 'Neck slices'], ['rack', 'Rack', 'Rack of lamb', 'Rib chops', 'Crown roast'],
  ['loin', 'Loin', 'Loin chops', 'Saddle'], ['leg', 'Leg', 'Leg of lamb', 'Butterflied leg', 'Leg steaks'],
  ['breast', 'Breast', 'Breast', 'Riblets'], ['shank', 'Shank', 'Lamb shank']])];
// The five sections every bird drawing has. `body` is where the whole bird is cut from.
const BIRD = (o) => [
  S('bird-breast', 'Breast', ...o.breast), S('bird-body', 'Body', ...o.body), S('bird-wing', 'Wing', ...o.wing),
  S('bird-thigh', 'Thigh', ...o.thigh), S('bird-drumstick', 'Drumstick', ...o.drum)];
// art: the drawing in cuts-art.js. shares: the drawing is another animal's silhouette, changed a little (see cuts-art.js).
export const ANIMALS = {
  beef: { name: 'Beef', art: 'beef', regions: BEEF },
  pork: { name: 'Pork', art: 'pork', regions: PORK },
  lamb: { name: 'Lamb', art: 'lamb', regions: LAMB },
  chicken: { name: 'Chicken', art: 'chicken', regions: BIRD({ breast: ['Bone-in breast', 'Boneless breast'],
    body: [{ name: 'Whole chicken', cut: 'chicken' }, 'Spatchcocked chicken', 'Capon', 'Cornish hen', 'Poussin'], wing: ['Wings', 'Drumettes'],
    thigh: ['Bone-in thigh', 'Boneless thigh', 'Leg quarter'], drum: ['Drumsticks'] }) },
  turkey: { name: 'Turkey', art: 'turkey', regions: BIRD({ breast: ['Turkey breast', 'Boneless turkey breast'], body: ['Whole turkey', 'Spatchcocked turkey'],
    wing: ['Turkey wings'], thigh: ['Turkey thighs', 'Turkey leg quarter'], drum: ['Turkey drumsticks'] }) },
};
export const GROUPS = [
  { id: 'meat', name: 'Meat', animals: ['beef', 'pork', 'lamb'] },
  { id: 'poultry', name: 'Poultry', animals: ['chicken', 'turkey'] },
];

// The 3D models (roast3d/animals/): which animals have one, and which cut of this page each 3D cut is. The 3D ids are Mike's, the values are
// this page's cut names after slug() (the page's cut id is <animal key>-<that>). A 3D cut with no entry here is a piece the page has no
// cut for yet (a click still opens its section). Section ids need no table: they are the same on both sides.
export const MODEL_3D = {
  beef: {
    'chuck-roast': 'chuck-roast', 'chuck-eye-roast': 'chuck-eye-roast', 'flat-iron': 'flat-iron-steak', denver: 'denver-steak',
    'shoulder-clod': 'shoulder-clod-roast', 'prime-rib': 'prime-rib-roast', 'back-ribs': 'back-ribs', 'top-loin': 'top-loin-roast',
    tenderloin: 'tenderloin-roast', 'top-sirloin': 'top-sirloin-steak', picanha: 'picanha', 'tri-tip': 'tri-tip-roast', bavette: 'bavette',
    'rump-roast': 'rump-roast', 'brisket-point': 'brisket-point', 'brisket-flat': 'brisket-flat', 'short-ribs': 'short-ribs',
    'skirt-steak': 'skirt-steak', 'hanger-steak': 'hanger-steak', 'flank-steak': 'flank-steak', 'sirloin-tip': 'sirloin-tip-knuckle',
    'bottom-round': 'bottom-round-roast', 'eye-of-round': 'eye-of-round-roast', 'top-round': 'top-round-roast', 'fore-shank': 'fore-shank',
  },
  pork: {
    jowl: 'pork-jowl', 'boston-butt': 'boston-butt', picnic: 'picnic-shoulder', 'country-ribs': 'country-style-ribs',
    'rib-roast': 'bone-in-rib-roast', 'back-ribs': 'baby-back-ribs', 'loin-roast': 'boneless-loin-roast', tenderloin: 'tenderloin',
    'sirloin-roast': 'sirloin-roast', 'st-louis-ribs': 'st-louis-ribs', 'spare-ribs': 'spare-ribs', belly: 'fresh-belly', 'ham-hock': 'ham-hock', 'hind-trotter': 'trotters',
  },
  lamb: { 'shoulder-roast': 'shoulder-roast', rack: 'rack-of-lamb', breast: 'breast', riblets: 'riblets', 'fore-shank': 'lamb-shank', 'hind-shank': 'lamb-shank' },
  chicken: { breast: 'bone-in-breast', thigh: 'bone-in-thigh', drumette: 'drumettes', drumstick: 'drumsticks' },
  turkey: { breast: 'turkey-breast', thigh: 'turkey-thighs', drumstick: 'turkey-drumsticks' },
};
// One list for an animal with a model (#577 review): every piece of the model is a cut of the page, so pressing a piece always finds its
// card entry. A piece the table above has no cut for gets one here, with the model's own name, in the section the model puts it in. The
// butcher names typed above (and the extra names with no piece, like Rib-eye steak) stay as they are. Nothing to maintain: a new piece
// in roast3d/animals/ shows up on the page, and a test checks it has its picture file.
const slugName = t => t.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
// The page names its animals: a model added to roast3d/animals/ (the novelty ones, #636) never adds itself here.
const MODELLED = ['beef', 'pork', 'lamb', 'chicken', 'turkey'];
for (const key of MODELLED) {
  const model = ANIMALS_3D[key];
  const map = MODEL_3D[key] ||= {};
  for (const piece of model.cuts) {
    if (map[piece.id]) continue;
    const sec = ANIMALS[key].regions.find(r => r.id === piece.in);
    if (!sec) continue;   // a piece in a section the page has no card for: a test reports it
    sec.cuts.push({ name: piece.name });
    map[piece.id] = slugName(piece.name);
  }
}
