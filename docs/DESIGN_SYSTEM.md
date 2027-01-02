# Design system

The look of every page comes from one token file. Change a value there, run one
command, and every page follows. A designer can take the same file into Figma, Penpot or Tokens Studio.
The words on the pages have their own guide: [COPY_STYLE.md](COPY_STYLE.md).

## Where things are

| What | Where |
|---|---|
| The tokens (the one place to edit) | `web/tokens/tokens.json`, W3C Design Tokens format |
| The CSS the pages use | `web/css/tokens.css`, generated; do not edit by hand |
| The file for Tokens Studio, Penpot and Figma | `web/tokens/tokens.studio.json`, generated |
| Shared effects (scanlines, brackets, tags) | `web/css/look.css` |
| Base rules the dashboard pages share (the button focus ring, `[hidden]`); link it after `look.css` | `web/css/base.css` |
| Shared parts (the segmented choice, the page header and logo, the chip, the empty note, the lede, the section title) | `web/css/components.css`, with `web/js/choice.js` for the behavior |
| Icons (interface icons and cuts) | `web/js/icons.js` (the one place to edit), `web/css/icons.css` |
| App icon and favicon | `web/icons/` |
| Fonts (B612 Mono for the large page titles and cook names, Share Tech Mono for everything else; both OFL 1.1) | `web/fonts/` |
| The landing page's styles | `site/site.css`, which uses the same tokens (`site/build.py` copies them next to the page) |
| The live style guide | `/styleguide.html` on a running server |
| How to hand the tokens to a designer | `web/tokens/README.md` |

After editing `tokens.json`, run `python scripts/build_tokens.py`. `python scripts/build_tokens.py --check` exits 1 when
the generated files are out of date, and `tests/test_tokens.py` makes the same check.

## Two tiers

* **Core** tokens are raw values: the phosphor greens, the sage grays, the red, the amber. Pages never use them.
* **Semantic** tokens say what a value is for: `bg.page`, `text.secondary`, `status.crit`, `tint.warn`. Pages use only these,
  as `--rc-*` custom properties. A theme changes the semantic tokens (`themes.day` in the file). Day and High contrast
  also change the `fx` tokens, for the glow and the overlay.

The old names (`--bg`, `--panel`, `--ink`, `--p1`, `--warn` and so on) are still defined as aliases of the new ones, so
older CSS keeps working. New CSS should use the `--rc-*` names.

`python scripts/check.py --quick` notes a hex, `rgb()` or `hsl()` color typed into a page's CSS, HTML or JavaScript, and
a CSS name that is not defined anywhere. It does not see named colors such as `white`. It reports only what your branch adds, and it never fails for them: artwork that looks the same in every
theme may keep its own colors.

## Segmented choice (#420)

A row of buttons where one is chosen (weight unit, bone-in or boneless, the set-point bands). The structure is in
`web/css/components.css`; a page adds only its own font, color and padding. Markup: a `<div class="rc-choice">` of
`<button>`s, named by a visible label that is not a `<label>` (a `<label>` around the group would name the first
button). Add `wrap` where the buttons may wrap to a second line.

For a choice of one value call `choice(group, on)` from `web/js/choice.js`, where `on(button)` says which button is
chosen. One call does everything and is safe after every redraw: radio roles, one Tab stop, and the arrow keys, Home and
End (keys held with Alt, Ctrl or Meta are left to the browser). A row of toggle buttons that keeps `aria-pressed`, such
as the pull temperature, takes the class only. Tabs keep their own keys.

## Text blocks (#420)

Three small classes in `web/css/components.css`, used instead of a copy in each page's file:

| Class | For | Used by |
|---|---|---|
| `.rc-empty` | the dashed note that stands in for a list with nothing in it (a `<p>` or an `<li>`) | notifications, probes, record, the Kitchen card on cooks |
| `.rc-lede` | the intro paragraph under a page title | faq, notifications, probes, record |
| `.rc-title` | a section heading (`<h2>`) on a page outside the cooks look | debrief, setup (and the Simulations panel on it) |

Put the class on the element, in the HTML or in the script that builds it. A page that needs a small difference adds a rule
for the class in its own file (probes lets `.rc-empty` break long words). Not covered: the `h2` of the cooks look (18px,
28px above), the TV page, the Settings lede (`main > .lede`) and the style guide's lede, which differ on purpose.

## Chip (#420)

A small rounded label in the info colors: the "Control" / "View only" key on Cooks and Setup, and the phase on each cook
card. Markup: `<span class="rc-chip">`. The structure (padding, pill radius, info tint, edge and text color, bold) is in
`web/css/components.css`; a page adds only its own size, case and wrapping (Cooks sets no-wrap, upper case and the
square radius). It reads only tokens. Left out on purpose: the TV dashboard's `.chip` and `.ann` chips (`command.css`,
sized by `--u`, with their own warning and alarm states) and the phone's `.ph1` (weight 600). A test checks the chips we have by name (the control key and a
cook card's phase) plus every `.rc-chip`: each must carry the class and show the info colors, so a swapped class or a page
rule that overrides the colors fails it. It does not find a new chip that has neither the class nor a known name.

## Page header and logo (#420)

The bar at the top of every dashboard page except the TV dashboard, phone, sounds and style guide pages: `<header class="rc-header">` holding
`<div class="rc-logo">` (the name only; the mark is the app icon, drawn by a `::before` in `web/css/look.css`), then the page's own links and chips. Put `<span class="sp"></span>`
where the rest should be pushed to the right. The structure is in `web/css/components.css` and the page links it before its own
stylesheet; a page that needs another gap sets it on `.rc-header` in its own file (debrief and setup do). `index.html` keeps its
own `header.top` and `.logo` in `command.css`, which scale with `--u`. The browser test finds every page with `.rc-header`
by reading the files in `web/`, so a page that goes back to a private header fails it.

## Navigation list (#511)

A vertical list of links to the parts of one area, such as the sections of Settings. Structure in `web/css/components.css`:
`<nav class="rc-navlist" aria-label="...">` of `<a href="#part">`, each holding `<span class="rc-navlist-t"><b>Name</b><small>what is in it</small></span>`.
The current part carries `aria-current="page"` (a tint and a bar at the edge, not color alone). Links are real links, so each part has an address
and Back works. A row is at least 48 px high. It sits beside the content on a wide screen; on a phone the page uses a
chevron per row (`settings.css`) and the list is a page of its own. Not the app's side menu (`nav.js`, `nav.css`), which has its own file.

## Night, Day and High contrast

`<html data-theme="day">`, `"contrast"`, `"mission"` or `"ember"` switches the palette (Night is the default and has no attribute).
`<html data-fx="off">` turns off scanlines and glow, and `<html data-motion="reduce">` turns off every animation and
transition. Settings has an Appearance section (match this device, Night, Day, High contrast, Mission Ops, Ember, and a Scanlines and glow
checkbox) and an Accessibility section (Reduce motion). Match this device picks Day when the device asks for a light screen
and High contrast when it asks for more contrast. The choices are saved in this browser (`rc-theme`, `rc-fx`,
`rc-motion`). `js/theme-boot.js` applies them before the page paints, so there is no flash. The 3D roast keeps its own
colors in every theme and follows Reduce motion.

Settings is a page (`settings.html`), never a dialog (#292): there is no focus trap, and a note can link to it. Its sections have their own addresses (`settings.html#sound`, #511; `docs/NAVIGATION.md`). The page shows a sample of each theme's colors. A sample is any element with
`data-preview="night|day|contrast|mission|ember"`: `css/tokens.css` defines every semantic token again under that attribute, so a
theme can be shown inside a page that is in another theme. A new theme gets its sample from the same generator.

Night, Day and High contrast are never locked. A theme changes colors only: alarm and warning words, shapes and
meanings are the same in every theme. Mission Ops (cyan on blue-black) is the first unlockable theme (#258): the Record unlocks it
at the rank of Senior Cook (8 counted cooks), and Ember (warm sand on brown-black, never the Warning yellow) at Roast Officer (15). The live server saves the unlock the first time it is earned, so it never locks again (a demo
or replay server saves nothing), and Settings shows it locked, with how to earn it, until then. Settings never changes a look you have already saved. Text size is left to the browser zoom,
because the dashboard is laid out to fit the screen.

A color is never the only signal: alarm states keep their words and icons in every theme.

## Contrast

`tests/test_tokens.py` checks the token pairs the pages draw text with, in every theme, against WCAG AA 4.5:1. The style
guide shows the same table with the measured ratios. A new pair goes in `TEXT_PAIRS` in that test. Pairs only exist on
screen in some states (an alarm, a battery-change question, a tooltip), so `test_alarm_and_status_text_is_readable_in_every_theme`
in `tests/browser/test_pages.py` puts the real markup for each state in the page and measures the text against what is
behind it, in every theme. axe-core also runs clean on every page in Night and Day (run by hand, not part of CI).

### Chart line colors

* **Named colors** say what a line is: `series.probe1` to `series.probe3`, `series.oven` and `series.pull`. Use them when a line
  is a probe, the oven or the pull line of a cook. Each keeps its color on every page, whatever order the lines are drawn in.
* **General colors** only tell lines apart: `series.1` (orange), `series.2` (cyan) and `series.3` (violet). Use them, in that
  order, when the lines are just the first, second and third in a comparison, such as two cookers on the Cookers page.
  A line keeps its color when another one is not shown: a learned curve there is `series.3` with or without a second cooker.

Do not borrow a named color for a line that is something else. The general colors have the same values as the oven, second
probe and third probe today, but each has its own value in `tokens.json`, so one set can change without the other.
Add a fourth color only when a chart needs it.

## Type and figures

* **Share Tech Mono** (regular only) is the face of the interface and of every number: countdowns, temperatures, clocks,
  counts, table cells, chart labels. `--rc-font-numeric` resolves to it, so a figure uses the token and never a font name.
* **B612 Mono** (`--rc-font-display`, regular and bold) is used only for the large page titles (`h1.pageh`) and the cook names
  on Home (`.card h3`). The brand and the other headings are in Share Tech Mono, so they have no bold either. The 3D view's
  temperature labels are drawn on a canvas in Consolas. Never set a figure in B612 Mono:
  it is wider, its 1 has serifs and its punctuation cells are wide ("85. 7°F"), so it did not match the cook screen.
* Digits have equal width (`font-variant-numeric: tabular-nums`, set on `body` and on the large figures in `look.css`), so a
  ticking value never shifts.
* Share Tech Mono has no bold, so `look.css` sets `font-synthesis-weight: none`: the browser never fakes one. Emphasize a
  figure with size, color or the glow, not weight. Alarm text (`.alarm`, `.alarmcard`, `.lost`, `.ask`, `.banner-alarm`,
  `.note.alarm`, `.banner-warn .banner-title`, `.planalarms`, `#pullWarn`) is the exception: `look.css` sets
  `font-synthesis-weight: auto` on those so "PULL NOW", "CONNECTION LOST", "NOT SAFE", the custom pull warning and the
  "Cook marked done, but not safe yet" title keep a bold. Only the B612 Mono titles and cook names have a real bold.
* `tests/browser/test_pages.py` walks every page and fails on a figure in another face or a synthesized bold.

## Icons

`icon('home')` and `cut('prime_rib')` in `web/js/icons.js` return the SVG as text, or nothing for a name that is not there; the page also needs `css/icons.css`. The
style guide shows all of them. The cuts are named by the cut ids in `roastcmd/profiles.py`.

* 24 x 24 grid, 2 px lines, square ends, 45 degree cut corners. Show icons at 24 or 48 px, where the lines stay sharp, and
  cuts at 72 px or more.
* One color, `currentColor`, so an icon follows the theme. Only the app icon and favicon have fixed colors.
* Each state has its own shape, because a color is never the only signal.
* Icons are hidden from screen readers. Put the word next to an icon, or an `aria-label` on a button that has only an icon.

To add an icon, add its paths to `ICONS`; there is no build step.

**Pictures on the Cuts page** are one file per cut, `web/img/cuts/<cut id>.svg`, shown at 36 and 64 px (up to 4 KB, one color; the rules for a
file are at the top of `web/js/cuts.js`). They are flat solid shapes in a 96 x 96 box: edges are level, upright or at 45 degrees, parts are
separated by gaps of about 6 units, and marks inside a part are about 5 units wide. A steak is a top face, a gap and the edge below it.
Draw a new cut the same way. They are drawn by hand, and eleven turkey cuts use the chicken drawing. The traced cuts in `icons.js` are
shown only in the style guide.

**App icon and favicon.** The browser tab, the home screen, the landing page and the selfh.st listing show the same roast and countdown
ring, in two drawings:

* **96 px and up:** the full drawing, [`docs/brand/selfhst/roast-command.svg`](brand/selfhst/README.md). `scripts/build_icons.py` makes
  `app-icon.svg` and `app-icon-maskable.svg` from it, so do not edit those two. The maskable one, also used for the Apple touch icon,
  has the ground to the edges and the ring inside the middle 80%, because phones crop the icon or fill clear corners with black.
* **16 to 64 px:** `web/icons/favicon.svg`, drawn by hand (also the page logo in every header, at 24 to 30 px on the dashboard pages, scaling with `--u` on the TV dashboard (about 35 px at 1080p, 71 px at 4K), drawn by one `::before` in `look.css`; the full drawing is too fine at that size): 8 ring segments in place of 12, a larger roast, one string and no shadow. The
  full drawing turns to dots at 16 px. If the full drawing changes, look at whether this one should too.

The PNG and ICO files in `web/icons/` are pictures of the SVG files beside them.
The SVG files there cannot read the tokens, so their colors are typed in. Two are tokens: the green of the time left (`phosphor.500`)
and the meat (`red.700`). The others belong to the drawing and are not tokens; `ARTWORK` in the script lists them, and any other color
stops it. When a token or the full drawing changes, `tests/test_icons.py` or `tests/test_build_icons.py`
fails. Run `python scripts/build_icons.py`: it writes the SVG files, then redraws the PNG and ICO files from them.
It draws with Chromium through Playwright, so it needs `requirements-browser.txt` and `python -m playwright install chromium`, not
`requirements.txt`. Run it only after such a change; it is not part of any build. `python scripts/build_icons.py --check` exits 1
when an SVG file is not what the script makes. The script does not write to `docs/brand/selfhst/`: after a token change, recolor those files by
hand, or the listing and the app no longer match. `tests/test_build_icons.py` checks the colors in the SVG, PNG and ICO files.

Every cut except the tri-tip is traced from a FLUX.2 klein 4B drawing (Apache 2.0 weights); the roast
in the app icon is traced from another one. The rest is drawn by hand.

## Relation to Material 3

The system has the same shape as Material 3: two tiers, surface steps, and a color paired with the "on" color that
sits on it. It keeps its own names, because the look is its own. For a designer working in M3, the roles line up like this:

| Roast Command token | Material 3 role |
|---|---|
| `bg.page` | surface |
| `bg.card` | surface-container |
| `bg.raised` | surface-container-high |
| `line` | outline-variant |
| `text.primary` | on-surface |
| `text.secondary`, `text.muted` | on-surface-variant |
| `accent`, `accent-solid` | primary |
| `text.on-accent` | on-primary |
| `status.crit`, `status.crit-solid` | error |
| `text.on-crit` | on-error |
| `tint.crit` | error-container |
| `status.warn`, `status.info` | no M3 role; kept as status colors |

## Adding a theme

Add a block under `themes` in `tokens.json` that overrides semantic tokens only (and `fx`, if the glow or overlay changes), then run the build. The contrast test
runs on it with no change, because it reads the theme names from the file. To make it unlockable, add it to `UNLOCKABLE` in
`js/theme.js` and to `THEME_UNLOCKS` in `roastcmd/awards.py`, and to the allowed looks in `js/theme-boot.js`. A theme that is in
`UNLOCKABLE` but not in `THEME_UNLOCKS` is listed but stays locked. A theme that is never locked goes in `THEMES` and `LOOKS` in
`js/theme.js` instead, and in `js/theme-boot.js`. Also add the name to the theme list in `web/styleguide.html` and to the theme lists
in `tests/browser/test_pages.py`, which are typed in.

## Not covered yet

* Alerts, probe states and page headers still draw their own icons; only the menu, the button that enlarges
  the temperature chart and the style guide use `icons.js`.
* Some drawing code in `web/js` (charts, the 3D roast) still has its own colors.
* The Figma, Penpot and Tokens Studio import has not been tried with the real tools; the steps are in `web/tokens/README.md`.
* The charts on the Cookers page give single values only to a mouse or a finger; the keyboard cannot reach them. The table at the
  end of that page lists the set-point changes. Holds, door openings, cooling and the forecast lines have no table yet.
* Checked in Chromium only, not on a real phone, Safari, Firefox or a TV.
