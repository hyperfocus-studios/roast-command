# The landing page

A single static page for people who have not seen Roast Command: what it is, a 3D roast they can turn
over, screenshots, how to run it and how to help. No build tool; plain HTML, CSS and one module.

```
python site/build.py          # builds _site/ (ignored by git)
python -m http.server -d _site
```

`build.py` copies the 3D viewer (`web/roast3d/`, `web/vendor/`), the six models in `assets/`, four
screenshots from `web/screens/`, the favicon files from `web/icons/`, the design tokens (`web/css/tokens.css`),
the script that applies the saved theme (`web/js/theme-boot.js`) and the fonts with their licenses (`web/fonts/`)
next to the page, so they are never kept twice. The cut list in `site.js` mirrors `web/js/looks.js`; `tests/test_site.py` checks that the files exist and that the dashboard has
the same ones. Add a cut in both places.

`build.py` also builds the dashboard demo in `_site/demo/`: the app's own pages in fixture mode (a simulated cook replayed
in the browser, nothing sent anywhere). It rewrites the few absolute model and viewer paths, adds a "Demo" strip to every
page and sends an address without `?fixture=1` to the fixture mode. The build stops if an absolute path is left
or a rewrite no longer matches; `tests/test_site.py` checks the same.

Publishing uses `.github/workflows/pages.yml` and runs by hand. To switch the site on, a repository admin sets Settings > Pages > Source to GitHub Actions, then runs
"Landing page" from the Actions tab. The site address is then `https://hyperfocus-studios.github.io/roast-command/`;
set it as the repository's website.

Keep the page's claims in step with the README: the accuracy figures and the safety text are copied from
it, and the README is the one to change first.
