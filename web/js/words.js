// The lines several pages share (docs/COPY_STYLE.md, "Shared lines"). The server has the same ones in roastcmd/words.py.
export const SEAR = 'Take meat probe out, put roast in oven, and mark the sear.';
export const LEAVE_PROBE = 'Leave meat probe in.';
export const RADIO_STOPPED = 'Check that rtl_433 is installed, then restart the server.';
export const RADIO_SILENT = 'Check the USB receiver, then switch each transmitter off and on, 1 min apart.';
export const STALLED = 'If the temperature stops rising before that, put the roast back in the oven.';
export const loadFailed = what => `Could not load ${what}. Check that the server is running, then reload this page.`;
export const after = (condition, line) => `${condition}, ${line[0].toLowerCase()}${line.slice(1)}`;
export const preheat = deg => `Heat oven to ${deg} for the sear and mark the preheat.`;
export const preheatAt = (deg, time) => `Heat oven to ${deg} at ${time}.`;
// A rest that has run past the planned one to wait for dinner. `uncovered`: how the plan rests the roast. As words.py.
export const tentShort = uncovered => `${uncovered ? 'Tent roast' : 'Keep roast tented'} with foil`;
export const tent = (uncovered, cool) => `${tentShort(uncovered)} until the sear.${cool ? '' : ' It cools while it waits for dinner.'}`;   // cool: coolBy gives the reason
export const coolBy = time => `To serve roast warmer, move dinner earlier. It will be cool by ${time}.`;
// Done, on a cut with two spots that did not both reach the safe temperature (VIEW_STATE `one_spot`), else ''. "maybe": the app cannot tell.
export const oneSpot = v => (v === 'one' ? 'Only one spot was checked.' : v === 'maybe' ? 'Only one spot may have been checked.' : '');
// The check before carving. Food safety: do not shorten it. `both`: the profile's safe_two_spots.
export const carveCheck = (spot, safeF, both) => `Before carving, check ${spot} with a thermometer you trust. ${both ? 'Both' : 'It'} must read ${Math.round(safeF)}°F or higher.`;
