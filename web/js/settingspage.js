// Settings (settings.html, #292): every option of this browser on one page. The cog in the menu links here; there is no dialog.
import { fillSettings } from './settings.js';
import { soundApi } from './alerts.js';

fillSettings(document.getElementById('settings'), { sound: soundApi });
