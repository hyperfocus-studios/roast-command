// The lines several pages share (docs/COPY_STYLE.md, "Shared lines"). The server has the same ones in roastcmd/words.py.
export const RADIO_STOPPED = 'Check that rtl_433 is installed, then restart the server.';
export const RADIO_SILENT = 'Check the USB receiver, then switch each transmitter off and on, 1 min apart.';
export const loadFailed = what => `Could not load ${what}. Check that the server is running, then reload this page.`;
// Done, on a cut with two spots that did not both reach the safe temperature (VIEW_STATE `one_spot`), else ''. "maybe": the app cannot tell.
export const oneSpot = v => (v === 'one' ? 'Only one spot was checked.' : v === 'maybe' ? 'Only one spot may have been checked.' : '');
// The check before carving. Food safety: do not shorten it. `both`: the profile's safe_two_spots.
export const carveCheck = (spot, safeF, both) => `Before carving, check ${spot} with a thermometer you trust. ${both ? 'Both' : 'It'} must read ${Math.round(safeF)}°F or higher.`;
