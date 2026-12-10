# Step 3: photo grading

**GitHub grades every listing for free** (`scanner/autograde.py`, run in the nightly scan and by the
`autograde` workflow): Good chance / Maybe / Unlikely / Need photos, from the back photo's measured edges,
corners and centering plus a check for sleeves and holders on both sides. See the top of autograde.py.

**Claude's zoom grading** (this file) is used for:
- the **morning spot check**: 5 of the day's new listings (GitHub's "Good chance" ones first, from
  `python -m scanner.spotcheck pick 5`), graded the way below and marked `"spot": true` in data/grades.json,
  then `python -m scanner.spotcheck report` to keep the running agreement in reports/spotcheck.json;
- **re-grades** when Steven sends a seller's close-up photos, and a careful look before he buys.
Claude's grade always wins over GitHub's on the dashboard.

The 2:17 AM scan downloads the photos of the new listings to the `photos` branch (to_grade.json).
The pre-check's result is in each listing's `precheck` field in to_grade.json.

Graders decide on four things: centering, corners, edges and surface, and the WEAKEST one caps the grade
(one whitened corner makes a perfect card a 9 at best). Grade the same way.

1. Clone this repo, then: `git fetch origin +photos:refs/remotes/origin/photos && git worktree add ../photos origin/photos`
   (`../photos/to_grade.json` + `../photos/photos/<item id>/1.jpg, 2.jpg, ...`).
   If `to_grade.json`'s `time` is more than 6 hours old, or the branch is missing, stop: nothing to grade.
   Spot check only the listings `python -m scanner.spotcheck pick 5` prints (skip any already in `data/grades.json`).
2. Make the zoom sheets: `pip install opencv-python-headless numpy pillow rembg[cpu]` then
   `python -m scanner.zoomsheet ../photos <id> ../zoom/<n>.jpg` for each picked listing (or `--all ../zoom`). One image per listing: the whole card, all 4 corners
   magnified, the borders side by side at the same scale, and the 4 back edges stretched into long strips
   (outer edge toward the top of each strip). If a sheet's corner tiles show background instead of the card's
   corners, the card wasn't found: fall back to the listing's photos (`precheck_photos` says which are front/back).
3. Look at each picked listing's zoom sheet with the Read tool and judge each area:
   - **Corners**: all 8 (front and back). Any white showing on the dark back corners, a soft/rounded tip or a ding
     rules out a 10 and lowers the 9 odds.
   - **Edges**: the 4 back-edge strips. Back-edge whitening is Lorcana's most common PSA 10 killer: white specks
     or a white line along the dark border. A thin even line of light along a whole edge can be reflection; say
     "possible" and ask for a close-up.
   - **Centering**: compare the border widths (card edge to the gold frame line on the back; the text box on
     full-art fronts). PSA 10 needs about 55/45 front and 75/25 back; PSA 9 about 60/40 front and 90/10 back.
     Worse than those caps the grade no matter how clean the rest is.
   - **Surface**: scratches, dents, print lines in the foil. Usually can't be seen in a flat photo: say so and ask
     for "One photo tilted under a light so the foil shows (print lines)".
   - **Holders and photo problems**: if the zoom shows a sleeve, toploader or magnetic holder (clear plastic around
     the card), glare, a stand covering an edge, a cropped or blurry photo, then that area can't be checked:
     set `needs_photos: true` when it hides the corners or edges, and ask for exactly the photo that's missing.
   - **Fakes**: wrong or off-color back, flat foil, blurry text, wrong number or set symbol.
   - Read `title_flags` and `seller_notes` too: "LP", "damaged" and the like lower the odds.
4. Give two honest, conservative numbers from 0 to 1:
   - `chance_9_plus`: chance it grades PSA 9 or 10.
   - `chance_10`: chance it grades PSA 10 (never more than `chance_9_plus`).
   Calibration (photos can't show the surface, so stay below certainty):
   - All 8 corners sharp, edges clean, centering well inside the PSA 10 limits, zoom clear: about 0.65-0.75 / 0.28-0.35.
   - Clean but some area hidden (glare, stand, cropped photo): about 0.55-0.62 / 0.20-0.25.
   - Possible whitening or a ding on one corner/edge, or centering near the limit: about 0.42-0.55 / 0.10-0.20.
   - Clear whitening, damage, or centering past the PSA 10 limit: 0.20-0.40 / 0.02-0.08.
   - Sleeved, toploader, blurry or stock photos (corners/edges hidden): about 0.40-0.50 / 0.10-0.15 with `needs_photos: true`.
   Only seller close-ups of all 4 corners plus a tilted foil photo can justify going above 0.75 / 0.35.
   `notes`: one short plain line starting with "Zoomed:" that says what you saw per area and ends with
   "Confidence: low/medium/high" when it's not obvious, e.g. "Zoomed: all 8 corners sharp, edges clean, back
   centering ~57/43. Surface not visible. Confidence: medium". Set `"zoomed": true` on listings graded from a sheet,
   and `"spot": true` on spot-check grades.
   `photos_needed`: the specific photos that would settle it, written as things a seller can do, e.g.
   "Close-up of the back bottom-left corner", "Back out of the sleeve", "A back photo without glare",
   "One photo tilted under a light so the foil shows (print lines)". Use [] if nothing is missing.
   These go into Steven's "Ask the seller" checklist and the offer message.
   If the photos break one of Steven's rules (not English, signed/altered, graded slab, damaged), set
   `exclude` to a short reason; that listing is then dropped from his list for good.
5. Write `data/grades.json` (format at the top of `scanner/grade.py`; copy each listing's `photo_hash`;
   keep every existing entry), then run `python -m scanner.grade && python -m scanner.rank` (`pip install openpyxl` first).
6. Commit `data/grades.json`, `data/listings.json` and `reports/` and push (`git pull --rebase` first).

Never remove listings, contact sellers, make offers or buy anything. Don't message Steven.
