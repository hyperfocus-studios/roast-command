// What a page says when it cannot do what its address asked for (#512): the cook is not running, or the key is missing.
// Both used to be silent: the page went to the overview, or loaded view-only with nothing to say so.
import { esc, withKey } from './util.js';

// The note's HTML, or '' when there is nothing to say. viewOnly: also say it when the page has no control key
// (the phone, where a person came to act; the dashboard on a TV is view-only on purpose).
export function accessNote(v, { viewOnly = false } = {}) {
  if (v.missing) return `Cook not found. It may be closed. <a href="${esc(withKey('cooks.html'))}">Open all cooks</a>`;
  if (viewOnly && v.mode === 'live' && v.state && v.state.cook_id && !v.state.can_control) {
    return 'View only: no control key. Scan the Open on phone code on Home, or open the control link the server printed.';
  }
  return '';
}
