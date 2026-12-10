# Step 3: photo grading (Claude, every morning)

The 2:17 AM scan downloads the photos of every listing that needs a grade (never graded, or the seller
changed the main photo) that passed the free photo pre-check (`scanner/precheck.py`) to the `photos` branch, up to 40 a day: the listings that are new since the last few scans (about 15-25 a day), newest first. The pre-check already measured centering and back whitening; its result is in each listing's `precheck` field in to_grade.json.

1. Clone this repo, then: `git fetch origin photos && git worktree add ../photos origin/photos`
   (`../photos/to_grade.json` + `../photos/photos/<item id>/1.jpg, 2.jpg, ...`).
   If `to_grade.json`'s `time` is more than 6 hours old, or the branch is missing, stop: nothing to grade.
   Grade only listings that are new: skip any id already in `data/grades.json` with the same `photo_hash`.
2. Grade in two passes to keep usage low (most listings are settled in the first pass):
   - **Quick look**: for every listing, open only the photos the pre-check found the card in
     (`precheck_photos` in to_grade.json lists which are the front and back; usually 2). Look for anything
     that rules out a PSA 10: visible whitening, chipped edges, scratches or print lines on the front foil,
     dents, curl, or off-center you can see. The pre-check's centering and any "possible whitening" notes
     are in `precheck` and `precheck_notes`: confirm or overrule them by eye. If something rules out a 10,
     grade it from these photos and stop.
   - **Full look** only for listings still in the running: open the rest of their photos (corner close-ups,
     angled shots) and judge like a PSA grader:
     - **Centering** front and back. PSA 9 needs about 60/40 or better; PSA 10 about 55/45 front, 75/25 back.
     - **Corners** (all that are visible), **edges**, **surface** (scratches, print lines, dents; look hardest
       at the front foil), **flatness** (curl, warp).
     - **Fakes**: wrong or off-color back, flat foil, blurry text, wrong number or set symbol.
     - Read `title_flags` and `seller_notes` too: "LP", "damaged" and the like lower the odds.
3. Give two honest, conservative numbers from 0 to 1:
   - `chance_9_plus`: chance it grades PSA 9 or 10.
   - `chance_10`: chance it grades PSA 10 (never more than `chance_9_plus`).
   Missing angles, glare, a sleeve or a stock photo all lower them. If the photos are too poor to judge,
   set `needs_photos: true` and keep both numbers low.
   Calibration: from ordinary eBay photos (no corner close-ups, can't see the surface), don't go above
   about 0.60 / 0.25 even if the card looks clean, because fine surface scratches and print lines don't show.
   Only sharp out-of-sleeve photos with close-ups of all 4 corners and the foil can justify 0.75+ for a 9 or 10.
   Also list `photos_needed`: the specific photos that would settle it, short and plain, e.g.
   "Back out of the sleeve", "Close-ups of all 4 back corners", "Sharp front and back, no glare",
   "A straight-on back photo to check centering", "Front out of the toploader". Use [] if nothing is missing.
   If the photos break one of Steven's rules (not English, signed/altered, graded slab, damaged), set
   `exclude` to a short reason; that listing is then dropped from his list for good.
   These go into Steven's "Ask the seller" checklist and the offer message, so write them as things a seller can do.
4. Write `data/grades.json` (format at the top of `scanner/grade.py`; copy each listing's `photo_hash`),
   then run `python -m scanner.grade && python -m scanner.rank` (`pip install openpyxl` first).
5. Commit `data/grades.json`, `data/listings.json` and `reports/` and push (`git pull --rebase` first).

Never remove listings, contact sellers, make offers or buy anything. Don't message Steven.
