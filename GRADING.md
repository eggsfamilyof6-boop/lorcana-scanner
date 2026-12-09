# Step 3: photo grading (Claude, every morning)

The 2:17 AM scan downloads the photos of every listing that needs a grade (never graded, or the seller
changed the main photo) that passed the free photo pre-check (`scanner/precheck.py`) to the `photos` branch, up to 30 a day, most valuable cards first. The pre-check already measured centering and back whitening; its result is in each listing's `precheck` field in to_grade.json.

1. Clone this repo, then: `git fetch origin photos && git worktree add ../photos origin/photos`
   (`../photos/to_grade.json` + `../photos/photos/<item id>/1.jpg, 2.jpg, ...`).
   If `to_grade.json`'s `time` is more than 6 hours old, or the branch is missing, stop: nothing to grade.
2. For every listing in `to_grade.json`, open every photo with the Read tool and judge it like a PSA grader:
   - **Centering** front and back. PSA 9 needs about 60/40 or better; PSA 10 about 55/45 front, 75/25 back.
     `scanner/centering.py` measures it (`pip install opencv-python-headless`; see its `--help`). If the photo
     is angled, sleeved or blurry at the edges, say centering is unmeasured rather than guess.
   - **Corners** (all that are visible), **edges**, **surface** (scratches, print lines, dents; look hardest at
     the front foil), **flatness** (curl, warp).
   - **Fakes**: wrong or off-color back, flat foil, blurry text, wrong number or set symbol.
   - Read `title_flags` and `seller_notes` too: "LP", "damaged" and the like lower the odds.
3. Give two honest, conservative numbers from 0 to 1:
   - `chance_9_plus`: chance it grades PSA 9 or 10.
   - `chance_10`: chance it grades PSA 10 (never more than `chance_9_plus`).
   Missing angles, glare, a sleeve or a stock photo all lower them. If the photos are too poor to judge,
   set `needs_photos: true` and keep both numbers low.
4. Write `data/grades.json` (format at the top of `scanner/grade.py`; copy each listing's `photo_hash`),
   then run `python -m scanner.grade && python -m scanner.rank` (`pip install openpyxl` first).
5. Commit `data/grades.json`, `data/listings.json` and `reports/` and push (`git pull --rebase` first).

Never remove listings, contact sellers, make offers or buy anything. Don't message Steven.
