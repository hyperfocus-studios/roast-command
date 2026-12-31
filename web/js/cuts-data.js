// The butcher names for the Cuts page (cuts.html, spike #576): groups, animals, sections and the cuts in them.
// Typed names only. No temperature, time, doneness or food-safety fact is here: those come from the app's profiles (see cuts.js).
// A cut with `cut: '<id>'` (a cut id of roastcmd/profiles.py) shows the real profiles; every other cut says "No profile yet".
// An animal with `art` has a drawing in cuts-art.js keyed by its section ids; one without is a list (the variety meats).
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
const VEAL = mk('veal', [
  ['shoulder', 'Shoulder', 'Shoulder roast', 'Blade chops', 'Neck roast'], ['rib', 'Rib', 'Rack of veal', 'Rib chops'],
  ['loin', 'Loin', 'Loin chops', 'Loin roast'], ['sirloin', 'Sirloin', 'Sirloin roast'], ['leg', 'Leg', 'Leg roast', 'Cutlets'],
  ['breast', 'Breast', 'Breast', 'Stuffed breast'], ['shank', 'Shank', 'Osso buco'], ['plate', 'Plate', 'Riblets'], ['flank', 'Flank', 'Flank steak'],
]);
const PORK_SECTIONS = [
  ['shoulder', 'Shoulder', 'Boston butt', 'Picnic shoulder', 'Blade steaks', 'Pork jowl', 'Pork cheeks'],
  ['rib', 'Rib', { name: 'Bone-in rib roast', cut: 'pork_rib_roast' }, 'Baby back ribs', 'Rib chops', 'Country-style ribs'],
  ['loin', 'Loin', { name: 'Boneless loin roast', cut: 'pork_loin' }, 'Pork chops', 'Tenderloin', 'Sirloin roast'],
  ['belly', 'Belly', 'Bacon', 'Spare ribs', 'Fresh belly', 'St. Louis ribs'],
  ['leg', 'Leg', 'Fresh ham', 'Ham hock', 'Trotters', 'Leg steaks'],
];
const PORK = [S('pork-whole', 'Whole pig', 'Whole pig'), ...mk('pork', PORK_SECTIONS)];
const BOAR = mk('boar', [['shoulder', 'Shoulder', 'Shoulder roast', 'Shoulder steaks'], ['rib', 'Rib', 'Rack of boar', 'Ribs'],
  ['loin', 'Loin', 'Loin roast', 'Loin chops', 'Tenderloin'], ['belly', 'Belly', 'Belly', 'Spare ribs'], ['leg', 'Leg', 'Leg roast', 'Hock']]);
const LAMBISH = (p, whole, one, meat) => [...(whole ? [S(`${p}-whole`, whole, whole)] : []), ...mk(p, [
  ['shoulder', 'Shoulder', `Shoulder roast`, `Shoulder chops`, `Neck slices`], ['rack', 'Rack', `Rack of ${meat}`, 'Rib chops', ...(p === 'lamb' ? ['Crown roast'] : [])],
  ['loin', 'Loin', 'Loin chops', 'Saddle'], ['leg', 'Leg', `Leg of ${meat}`, 'Butterflied leg', ...(p === 'lamb' ? ['Leg steaks'] : [])],
  ['breast', 'Breast', 'Breast', 'Riblets'], ['shank', 'Shank', `${one} shank`]])];
const LAMB = LAMBISH('lamb', 'Whole lamb', 'Lamb', 'lamb');
const MUTTON = LAMBISH('mutton', null, 'Mutton', 'mutton');
const GOAT = LAMBISH('goat', 'Whole goat', 'Goat', 'goat');
// The five sections every bird drawing has. `body` is where the whole bird is cut from.
const BIRD = (o) => [
  S('bird-breast', 'Breast', ...o.breast), S('bird-body', 'Body', ...o.body), S('bird-wing', 'Wing', ...o.wing),
  S('bird-thigh', 'Thigh', ...o.thigh), S('bird-drumstick', 'Drumstick', ...o.drum)];
const SMALL = (n, extra = []) => BIRD({ breast: [`${n} breast`], body: [`Whole ${n.toLowerCase()}`, ...extra], wing: [`${n} wings`], thigh: [`${n} thighs`], drum: [`${n} drumsticks`] });
const DEER = (p, n) => mk(p, [['neck', 'Neck', 'Neck roast'], ['shoulder', 'Shoulder', 'Shoulder roast'], ['rib', 'Rib', 'Ribs', `Rack of ${n}`],
  ['loin', 'Loin', 'Backstrap', 'Tenderloin'], ['leg', 'Leg', 'Hind leg roast', 'Round steak', 'Hind shank']]);
const BISONISH = (p) => mk(p, [['front', 'Front', 'Chuck roast', 'Brisket'], ['rib', 'Rib', 'Rib roast', 'Rib-eye steak', 'Short ribs'],
  ['loin', 'Loin', 'Strip steak', 'Tenderloin', 'Sirloin'], ['round', 'Round', 'Top round roast', 'Bottom round roast', 'Rump roast']]);
const HARE = (p, n) => mk(p, [['foreleg', 'Foreleg', 'Forelegs'], ['body', 'Body', `Whole ${n}`], ['saddle', 'Saddle', 'Saddle'], ['hind', 'Hind leg', 'Hind legs']]);
const VAR = (id, name, ...cuts) => [S(`${id}-all`, name, ...cuts)];

// art: the drawing in cuts-art.js. shares: the drawing is another animal's silhouette, changed a little (see cuts-art.js).
export const ANIMALS = {
  beef: { name: 'Beef', art: 'beef', regions: BEEF },
  veal: { name: 'Veal', art: 'veal', regions: VEAL },
  pork: { name: 'Pork', art: 'pork', regions: PORK },
  lamb: { name: 'Lamb', art: 'lamb', regions: LAMB },
  mutton: { name: 'Mutton', art: 'mutton', regions: MUTTON },
  goat: { name: 'Goat', art: 'goat', regions: GOAT },
  chicken: { name: 'Chicken', art: 'chicken', regions: BIRD({ breast: ['Bone-in breast', 'Boneless breast'],
    body: [{ name: 'Whole chicken', cut: 'chicken' }, 'Spatchcocked chicken', 'Capon', 'Cornish hen', 'Poussin'], wing: ['Wings', 'Drumettes'],
    thigh: ['Bone-in thigh', 'Boneless thigh', 'Leg quarter'], drum: ['Drumsticks'] }) },
  turkey: { name: 'Turkey', art: 'turkey', regions: BIRD({ breast: ['Turkey breast', 'Boneless turkey breast'], body: ['Whole turkey', 'Spatchcocked turkey', 'Turkey crown'],
    wing: ['Turkey wings'], thigh: ['Turkey thighs', 'Turkey leg quarter'], drum: ['Turkey drumsticks'] }) },
  duck: { name: 'Duck', art: 'duck', regions: BIRD({ breast: ['Duck breast', 'Magret'], body: ['Whole duck'], wing: ['Duck wings'],
    thigh: ['Duck thighs', 'Duck leg quarter'], drum: ['Duck drumsticks'] }) },
  goose: { name: 'Goose', art: 'goose', regions: BIRD({ breast: ['Goose breast'], body: ['Whole goose'], wing: ['Wings'],
    thigh: ['Bone-in thigh', 'Goose leg quarter'], drum: ['Drumsticks'] }) },
  guineafowl: { name: 'Guinea fowl', art: 'guineafowl', regions: SMALL('Guinea fowl', ['Spatchcocked guinea fowl']) },
  quail: { name: 'Quail', art: 'quail', regions: SMALL('Quail', ['Semi-boneless quail']) },
  pheasant: { name: 'Pheasant', art: 'pheasant', regions: SMALL('Pheasant') },
  partridge: { name: 'Partridge', art: 'partridge', regions: SMALL('Partridge') },
  squab: { name: 'Squab', art: 'squab', regions: SMALL('Squab', ['Spatchcocked squab']) },
  venison: { name: 'Venison', art: 'venison', regions: DEER('venison', 'venison') },
  elk: { name: 'Elk', art: 'elk', regions: DEER('elk', 'elk') },
  moose: { name: 'Moose', art: 'moose', regions: DEER('moose', 'moose') },
  caribou: { name: 'Caribou', art: 'caribou', regions: DEER('caribou', 'caribou') },
  antelope: { name: 'Antelope', art: 'antelope', regions: DEER('antelope', 'antelope') },
  bison: { name: 'Bison', art: 'bison', regions: BISONISH('bison') },
  rabbit: { name: 'Rabbit', art: 'rabbit', regions: HARE('rabbit', 'rabbit') },
  hare: { name: 'Hare', art: 'hare', regions: HARE('hare', 'hare') },
  boar: { name: 'Wild boar', art: 'boar', regions: BOAR },
  // No profile for any of these yet. Names only.
  alligator: { name: 'Alligator', art: 'alligator', regions: mk('alligator', [['head', 'Head and jowl', 'Jowl', 'Cheek meat'], ['neck', 'Neck', 'Neck meat'],
    ['back', 'Back', 'Loin'], ['ribs', 'Ribs', 'Ribs'], ['tail', 'Tail', 'Tail meat', 'Tail fillet'], ['leg', 'Leg', 'Leg meat', 'Wings']]) },
  kangaroo: { name: 'Kangaroo', art: 'kangaroo', regions: mk('kangaroo', [['shoulder', 'Shoulder', 'Shoulder roast'], ['loin', 'Loin', 'Loin steak', 'Tenderloin'],
    ['leg', 'Leg', 'Leg roast', 'Rump steak'], ['tail', 'Tail', 'Tail pieces']]) },
  ostrich: { name: 'Ostrich', art: 'ostrich', regions: BIRD({ breast: ['Ostrich breast'], body: ['Ostrich neck meat'], wing: ['Ostrich wing'],
    thigh: ['Ostrich fan fillet', 'Ostrich thigh steak'], drum: ['Ostrich drumstick'] }) },
  emu: { name: 'Emu', art: 'emu', regions: BIRD({ breast: ['Emu breast'], body: ['Emu neck meat'], wing: ['Emu wing'],
    thigh: ['Emu fan fillet', 'Emu thigh steak'], drum: ['Emu drumstick'] }) },
  yak: { name: 'Yak', art: 'yak', regions: BISONISH('yak') },
  buffalo: { name: 'Water buffalo', art: 'buffalo', regions: BISONISH('buffalo') },
  frog: { name: 'Frog', art: 'frog', regions: mk('frog', [['body', 'Body', 'Whole dressed frog'], ['leg', 'Legs', 'Frog legs']]) },
  // Roast-shaped items only, and none has a profile: Roast Command plans thick roasts heated from the outside in.
  seafood: { name: 'Whole fish', art: 'fish', regions: mk('fish', [['head', 'Head', 'Fish head'], ['collar', 'Collar', 'Fish collar'],
    ['fillet', 'Fillet', 'Whole roasted fish', 'Whole sea bass', 'Whole branzino', 'Whole trout', 'Whole red snapper', 'Whole salmon', 'Whole black cod',
      'Whole turbot', 'Whole grouper', 'Whole sturgeon'], ['belly', 'Belly', 'Fish belly'], ['tail', 'Tail', 'Tail roast']]) },
  fishside: { name: 'Sides and loins', art: 'side', regions: mk('side', [['thick', 'Thick end', 'Thick cod loin', 'Halibut'],
    ['center', 'Center cut', 'Thick salmon side', 'Swordfish loin roast', 'Swordfish steak']]) },
  // Lists only, no drawing.
  'beef-variety': { name: 'Beef', regions: VAR('beef-variety', 'Beef variety meats', 'Tongue', 'Heart', 'Liver', 'Kidney', 'Oxtail', 'Cheek', 'Tripe', 'Sweetbreads', 'Marrow bones') },
  'pork-variety': { name: 'Pork', regions: VAR('pork-variety', 'Pork variety meats', 'Liver', 'Heart', 'Kidney', 'Tongue', 'Ears', 'Tail') },
  'lamb-variety': { name: 'Lamb and goat', regions: VAR('lamb-variety', 'Lamb and goat variety meats', 'Liver', 'Heart', 'Kidney', 'Tongue', 'Sweetbreads') },
  'poultry-variety': { name: 'Poultry', regions: VAR('poultry-variety', 'Poultry variety meats', 'Chicken liver', 'Gizzards', 'Hearts', 'Feet') },
};
export const GROUPS = [
  { id: 'meat', name: 'Meat', animals: ['beef', 'veal', 'pork', 'lamb', 'mutton', 'goat'] },
  { id: 'poultry', name: 'Poultry', animals: ['chicken', 'turkey', 'duck', 'goose', 'guineafowl', 'quail', 'pheasant', 'partridge', 'squab'] },
  { id: 'game', name: 'Game', animals: ['venison', 'elk', 'moose', 'caribou', 'antelope', 'bison', 'rabbit', 'hare', 'boar'] },
  { id: 'exotic', name: 'Exotic', animals: ['alligator', 'kangaroo', 'ostrich', 'emu', 'yak', 'buffalo', 'frog'] },
  { id: 'variety', name: 'Variety meats', animals: ['beef-variety', 'pork-variety', 'lamb-variety', 'poultry-variety'] },
  { id: 'seafood', name: 'Seafood', animals: ['seafood', 'fishside'], note: 'Roast Command plans thick roasts, not quick-cook or raw seafood.' },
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
    'sirloin-roast': 'sirloin-roast', 'spare-ribs': 'spare-ribs', belly: 'fresh-belly', 'ham-hock': 'ham-hock', 'hind-trotter': 'trotters',
  },
  lamb: { 'shoulder-roast': 'shoulder-roast', rack: 'rack-of-lamb', breast: 'breast', riblets: 'riblets', 'fore-shank': 'lamb-shank', 'hind-shank': 'lamb-shank' },
  chicken: { drumette: 'drumettes', drumstick: 'drumsticks' },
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
