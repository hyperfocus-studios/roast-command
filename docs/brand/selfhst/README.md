# Icon for the selfh.st listing

The icon we plan to submit to [selfh.st](https://selfh.st/icons/), which lists self-hosted apps. The app
uses the same drawing: `scripts/build_icons.py` makes the app icons in `web/icons/` from `roast-command.svg`, and the favicon is a
simplified copy of it for 16 to 64 px (see [DESIGN_SYSTEM.md](../../DESIGN_SYSTEM.md), Icons).

![The color icon and the one-color versions on white and dark pages, at 240, 96, 48 and 32 px](preview.png)

| File | Use |
|---|---|
| `roast-command` | Full color, the main icon |
| `roast-command-light` | White, for dark pages |
| `roast-command-dark` | Black, for light pages |

Each is an SVG, a 512 px PNG and a 512 px WebP. The color icon is a dark green disc with transparent corners; the other two have no background. The names follow selfh.st's own pattern.

The ring is a 12-segment countdown: green is time left, red at 9 o'clock is now, and the dark segments have passed. The one-color
versions show the passed segments as thin lines instead, and the red segment looks like the green ones.

The roast is traced from a FLUX.2 klein 4B drawing (Apache 2.0 weights); the ring is plain geometry. If an SVG changes, make its PNG
and WebP again. If `roast-command.svg` changes, also run `python scripts/build_icons.py`, and see whether the favicon needs the same change.

## Submitting it

Not submitted yet. It waits for the first release, so the listing has a version to point at
([ADR 0002](../../adr/0002-release-process.md)). selfh.st takes icons as a "New Icon Request" in the
[selfhst/icons discussions](https://github.com/selfhst/icons/discussions), not as a pull request.
