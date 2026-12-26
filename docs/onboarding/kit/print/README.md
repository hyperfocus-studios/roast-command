# Printing the welcome kit

`python docs/onboarding/kit/print/build.py` makes four PDFs, US Letter, black on white, in `out/`:

| File | Print it |
|---|---|
| `letter.pdf` | One page, heavier paper |
| `quick-start.pdf` | One sheet, both sides, flip on the long edge |
| `probe-tip.pdf` | Ten cards, 3.5 x 2 in each, on card stock; cut on the dashed lines |
| `mission-log.pdf` | One side; one per cook |

Print at 100% ("Actual size"), or the cards come out small. Made for US Letter; A4 is not tested.

It needs `requirements-browser.txt` and a browser (`PW_CHANNEL=chrome` uses an installed Chrome).
`--name`, `--contact`, `--date`, `--report-by` and `--number` fill in the letter. Whatever is left out is a
line to write on. `out/` is ignored by git, because a filled letter names a guest: do not commit one.
`--out` takes another folder, but not one elsewhere in the repo.

The styles are plain black and gray, not `web/tokens`: those are screen colors, and this is for a home printer.

The letter's words are in `../../letter/letter-main.md` and the safety box is the README's list, whole; edit
them there. The build stops if text no longer fits its page. `repo-qr.svg` was made offline with segno (error level Q) and holds only
`https://github.com/hyperfocus-studios/roast-command`, with no redirect or tracking.
