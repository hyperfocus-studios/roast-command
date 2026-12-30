# Navigation between the pages (#56)

Status: built in #193 (steps 1 and 2 of #56). Record (#35, slice 1), Notifications (#203), Probes (#114) and the FAQ (#284) are pages.

#56 proposed five sections for the whole app. Six pages had been built one at a time by then, so this
started from what existed. It began as a strip across the top of three pages and became a **side menu on
every page**, after trying the strip by hand: with two cooks running, a "Cook" link could not tell which cook
you meant, and the dashboard lost its way around.

## The pages

| Page | What it is | In the menu |
|---|---|---|
| `cooks.html` | **Home**: the running cooks, probe health, "Kitchen so far" figures and the latest results | Home |
| `index.html?cook=<id>` | The cook's dashboard (laptop and TV) | the cook's entry under "Running now" |
| `phone.html?cook=<id>` | The cook's phone page | none; opened from the cook's card on Home (its Open on phone button: at phone width it opens this page, on a computer it shows a code to scan) |
| `setup.html` | Start or resume a cook | Start a cook (control link only) |
| `debrief.html` | Past cooks and each cook's debrief | Past cooks |
| `done.html` | The completed-cook screen: a finished cook's result, stats and accomplishments | none; opened by itself over the dashboard when a cook is marked done, and from the **Results** button on Home and **Results screen** on the debrief |
| `record.html` | **Record**: rank, trophies and totals | Record |
| `notifications.html` | **Notifications**: the alerts kept for each cook | Notifications |
| `probes.html` | **Probes**: what the radio hears | Probes (not on a phone) |
| `cookers.html` | **Cookers**: add and edit your ovens, smokers and grills, choose which past cooks were in each, and see how each behaves from its own runs | Cookers (not on a phone) |
| `settings.html` | **Settings**: every option of this browser, in sections with their own addresses (`settings.html#sound`; see below) | the cog at the foot of the menu (a link; the word "Settings" on a phone) |
| `faq.html` | **FAQ**: short answers about measuring, probes and the forecast, each with its own link (`faq.html#weight`) | FAQ (not on a phone) |
| `sounds.html` | Linked from nowhere; sound sets are chosen in Settings | none, and it does not draw the menu |
| `styleguide.html` | The style guide (`docs/DESIGN_SYSTEM.md`), linked from nowhere | none, and it does not draw the menu |

Settings is a full page like the others (#292), not a dialog: the cog, and the Settings entry on the phone bar, are links to
`settings.html` (they keep `fixture`, `play` and `speed` like every menu link). The page is drawn by `fillSettings` in
`web/js/settings.js`. It is saved per browser, so it belongs to the menu and not to a cook. On the page itself the cog
scrolls to the top. A note that points to a setting links to its section, such as `settings.html#appearance` for "turn on High contrast in Settings".

### Settings sections (#511)

Settings is split into sections so it is not one long list. Each section is a part of the same page, addressed by the
hash: `settings.html#sound`. The address is the smallest scheme that works everywhere: the server and the Pages demo
(`site/build.py`) serve plain files, so a path such as `/settings/sound` would need a server rule (and the Pages build has none),
and the page's relative `css/` and `js/` links would break one level down. A hash never reaches the server, so it works
on the live server, the demo and a file, it needs no rewrite, and it matches `faq.html#weight`. `withKey` keeps the hash
and the `fixture`, `play` and `speed` parameters (`settings.html?fixture=1#sound`).

| Address | Holds |
|---|---|
| `#appearance` | Match this device, Night, Day, High contrast, Mission Ops (locked until earned), Scanlines and glow |
| `#accessibility` | Reduce motion, and the note on text size |
| `#sound` | Sound on, Volume, Sound set |
| `#alerts` | Which alerts make a sound (Info, Warning) with a Play button each, and Vibrate on an alarm (where the browser can) |
| `#units` | Weight in decimal pounds or pounds and ounces |
| `#record` | Reveal hidden trophies |
| `#display` | Full screen (not offered on a phone, so no entry there) |
| `#about` | Version, source and license (the AGPL link) |

* **Wide screen** (761 px and up): a side list (`.rc-navlist`, `css/components.css`) beside the open section. The entry for the open section carries
  `aria-current="page"`. With no section in the address, or one that does not exist, the first (Appearance) is open.
* **Phone and tablet** (760 px and under): the list is the page, one tall row per section with a chevron. A section shows on its own
  with "‹ Settings" above it, and the browser's Back does the same. Focus moves to the section's heading when it opens
  and back to its entry in the list when it closes.
* Every click on the list is a history step, so Back and Forward move between sections. Nothing changes where a setting is saved
  (`rc-theme`, `rc-fx`, `rc-motion`, `rc-settings`, `rc-sound`, `rc-soundset`).
* A new setting goes in the section it belongs to in `BUILD` in `web/js/settings.js`; a new section is one entry in `SECTIONS` there and one builder.
  The ids are addresses other pages link to, so they are not renamed. Phone notifications (#486) belong in `#alerts`.
* A link from another page uses `settingsHref('sound')`, or `data-page="settings.html#sound"` in a static page (the FAQ does).

## The menu (`web/js/nav.js`, `web/css/nav.css`)

One file draws it, so no page links to a different set of pages. A mock-up is in `mockups/nav-rail.html`.

- **Home**, with the number of running cooks, then **Running now**: each running cook with a dot for how it
  is going (on track, ahead or behind, also said in words for a screen reader) and a link straight to that
  cook's dashboard. On a phone the running cooks are not on the bottom bar; they are cards on Home. Listing the cooks removes the guess about which cook a link means.
- **Start a cook**, drawn only after the overview says `can_control`, so a view-only link is never offered a
  page that would refuse it. **Past cooks**.
- **Record**: rank and trophies.
- **Notifications**: every kept alert, newest first, info hidden unless asked (`docs/VIEW_STATE.md` "Alerts").
- **Probes** (#114): what the radio hears, health of each transmitter, our probes and the cooks that hold them, and the supported models. Read-only. Home carries a one-line health card that links here. On a phone (600 px or less) it is not on the bottom bar, since more than six labels do not fit at 360 px; the Home card is the way in (it is hidden when no radio is configured, so a phone with no radio has no link, and the page would only say there is no radio).
- **Cookers** (#135): the profile of each saved cooker, and where cookers are added, edited, deleted and recorded on past cooks (#432). Not on the phone bottom bar; a link at the foot of Home is the way in.
- **FAQ** (#284): short answers in plain language, grouped by topic. Each question is a `<details>` with an `id`, so a link such as `faq.html#weight` opens it; the setup page's weight box links to that one in a new tab (so the typed form is kept), and Home has a small link at the foot because the phone menu does not show it. The text is in the page, so it works offline. Like Probes, it is not on the phone bottom bar.
- **Settings** (the cog) at the foot, in every page. On the cook pages the sound key is not in the menu:
  sound is switched on the Settings page, which is also the one place that turns full screen on and off (a button, not on a phone; the cook page has none). The key shows in
  the page's header only while the browser blocks sound, until the first tap.
- **Alerts:** a cook with an alarm or warning this browser has not seen shows a "!" in a ring, and Home shows
  one too. The server gives each cook in `GET /api/overview` an `attention` field (newest alarm or warning,
  dropped after 10 minutes); opening the cook counts as seeing it, kept in this browser.
- **The page you are on is marked,** and clicking it only scrolls to the top. Other links go through `withKey`, which
  carries `fixture`, `play` and `speed`; the control key lives in `sessionStorage`.
- It **folds to icons** with the panel key at its top or the `[` key (ignored while typing in a field), and
  remembers that in `localStorage`. Under 900 px it starts folded. On a phone (600 px or less) it is a bottom
  bar: Home, Start a cook, Past cooks, Record, Notifications, Settings (Probes, Cookers and FAQ are left off: nine labels do not fit at 360 px).
- **Full screen hides it on the dashboard only** (the TV view, `index.html`); every other page, Home (`cooks.html`) included, keeps the menu so a person can still move between pages. The sound key and a **Menu** key show in the dashboard header then; Menu shows the menu again without leaving full screen. Full screen belongs to the whole app and is switched only in Settings. The choice is saved in this
  browser (`rc-fullscreen` in `localStorage`). A browser leaves full screen when the page changes and enters it
  only from a tap or key press, so each page, while the choice is on, shows "Tap anywhere to go full screen" and
  enters on the first tap or key. Esc leaves and turns the choice off. There is no web manifest yet; an installed
  app with `"display": "fullscreen"` would stay full screen across pages with no tap, and belongs to the install work (#55).
- It follows the server: the overview is polled every 10 s, and a failed poll keeps what was drawn.

### Not jumping between pages

Each link is a normal page load, so the menu is made to sit still: a script in the head
(`web/js/rail-boot.js`) puts the menu's width on the page before the first paint, the column is painted from
the first frame, the menu is drawn from the last overview this browser saw and then corrected, and its width
animates only when a person folds it.

### Short screens

Rows shrink from 44 to 32 px with the screen's height, so the menu scrolls only when it cannot fit.

## What a view-only link sees

The same menu without Start a cook. With one cook running, the dashboard has no header link to anything, so
the menu is how a view-only visitor reaches Home and Past cooks. The control drawer on the dashboard no
longer carries the only link to Past cooks.

With two cooks, going from a cook's page to Past cooks and then to a cook's entry opens that cook; Home is the
overview.

## In an installed app (#55)

An app added to the home screen (`docs/SERVER.md` "Add to the home screen") has no address bar, and on an iPhone no back
button. It opens Home, and every page linked from another draws the menu, so Home is one tap away. Probes, Cookers and the FAQ are not on
the phone bar, but Home links to them (to Probes only when a radio is set up). `sounds.html` has its own link to the dashboard. A page linked from nowhere (`styleguide.html`)
cannot be reached in the app.

The manifest asks for `standalone`, not `fullscreen`: the phone keeps its own clock and battery line, and a TV or
laptop uses Full screen in Settings.

## Decisions (answered by mshark1 on the PR)

1. **Phone and laptop pages stay separate** for now; only the menu is shared.
2. **The overview is the cook switcher:** the running cooks are listed in the menu, so chips on each page are
   not needed.
3. **"Past cooks,"** the name the page already uses.
4. **The menu is on every page** (except the unlinked `sounds.html` and `styleguide.html`, and the full-screen `done.html`), and hidden only on the dashboard in full screen.

## Not built

- Probes page: read-only first slice (#114). Battery level, once a BLE probe reports one, and editing come later.
- A count or dot on the Notifications entry for unread alerts. Only that an alert happened is kept, not whether it was seen.
- Achievements on Home (#35) and the logbook inside Past cooks (#66).
- Visual design beyond the menu itself, onboarding and the guided start (#50).

## Open on phone (#512)

Each running cook's card on Home has an **Open on phone** button (it replaces the old Phone button). On a computer it opens a QR code for `phone.html?cook=<id>` on this
server's address, drawn in the browser (no outside service sees it), with the address under it as a link to the phone page. At phone width the button opens the phone page directly, since a phone cannot scan its own screen. Rules:

- **The key.** A viewer who controls the cook gets a code that also carries the key, in the part after `#`
  (`phone.html?cook=<id>#key=<key>`), which the browser never sends to the server. `js/state.js` saves it for the tab and takes
  it out of the address bar, like `?key=`, which still works. A view-only viewer's code carries no key. The words beside the
  code never show the key.
- **Full screen.** The button and the code are not drawn in full screen, whether the page started it or the browser window is in full screen (F11): a TV shows the page to the room.
- **Localhost.** On `localhost` or `127.0.0.1` there is no code, only a line that says to open the control link the server
  printed, because a phone cannot reach the computer's own name (and the view link's code would have no control).
- **Messages.** The phone page says "View only. For control, scan the Open on phone code on Home." when it has no key, and every cook
  page says "Cook not found" (with a link to all cooks) when its `?cook=` names a cook the server is not running, instead of
  going to Home. A page already open when its cook is closed does the same: its notices, alarm banner and sound end, the screen
  lock is released, and the live indicator and plan line are cleared.
- **A control link in an open tab.** Opening `phone.html?cook=<id>#key=<key>` in a tab that is already on that page only changes the
  fragment; the page saves the key, removes it from the address bar and reloads.
