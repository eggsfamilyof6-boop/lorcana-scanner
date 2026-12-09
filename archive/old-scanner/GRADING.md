# Daily photo grading (Claude)

Plan step 3 (rules 12-16 of docs/Lorcana_Buying_Plan.pdf). Every morning at 4:47 AM AZ, after the
2:17 AM full scan, Claude grades the photos of the Master List listings waiting for a grade and
re-ranks the list. Steven reads it in chat by asking "what you got today".

## Steps

1. Clone this repo. Get today's photos:
   `git fetch origin photos && git worktree add ../photos origin/photos`
   The photos branch has `to_grade.json` and `photos/<item id>/1.jpg, 2.jpg, ...`.
2. Check `../photos/to_grade.json` is from today's scan (its `time` is within the last 6 hours).
   If not, stop: there's nothing new to grade. These are the Master List listings that have never been
   graded, or whose seller changed the price or the photos (rule 16). Up to 60 a day, best-ranked first;
   the rest wait for the next day. Nothing is skipped for its price (rule 11).
3. For every listing in `listings`, open every photo (Read tool) and grade it like a PSA grader (rule 12):
   - Centering front and back. PSA 9 needs about 60/40 or better; a 10 about 55/45 front, 75/25 back.
     Measure it, don't eyeball it, with `scanner/centering.py` (`pip install opencv-python-headless`):
     `--grid` to find rows/columns, `--strip-y ROW --range A,B --out f.jpg` (or `--strip-x`) for a
     magnified strip with a 1 px ruler, then `--ratio EDGE,PRINT_START,PRINT_END,EDGE --side front|back`.
     Front (full-art, no border): measure left/right along the bottom text row (card edge -> artist pen
     icon, "Disney Lorcana" text end -> card edge); top/bottom can't be measured on a full-art front.
     Back: card edge -> gold frame line on all 4 sides, away from the corner ornaments and center notches.
     If a photo is angled, sleeved or blurry at the edges, say centering is unmeasured rather than guess.
   - All 8 corners (4 front, 4 back): rounding, whitening, dings.
   - All 4 edges: whitening, chipping.
   - Surface: scratches, print lines, dents, dimples, foil scuffs. Look hardest at the front foil.
   - Flatness: curl or warp.
   - Fakes: wrong or off-color back, flat foil with no texture, blurry text, wrong card number or set
     symbol. A stock or digital image is NOT a fake sign by itself: it just means the listing shows
     none of the 10 photos, so the message asks for all 10.
4. Decide which of the 10 photos the listing already shows clearly, out of the sleeve:
   front, back, and the 8 corners (front top-left, front top-right, front bottom-left,
   front bottom-right, back top-left, back top-right, back bottom-left, back bottom-right).
   - A card lying on a dark backer card or a stand is OUT of the sleeve.
   - A card in a penny sleeve, toploader, or case is NOT out of the sleeve.
   - A corner counts if there's a close-up of it, OR if a sharp, high-resolution full shot of that side
     (out of the sleeve, no glare on the corners) shows it clearly enough to judge. A small, blurry,
     angled or glare-covered shot does not count for its corners.
   - Count exactly. In data/grades.json list every photo the listing covers; anything not listed gets
     asked for. If the listing covers all 10, the message asks for no photos and doesn't mention them.
   - Sort every flaw into fixable (dirt, haze, fingerprints, curl/warp, small dents, a light bend;
     Steven cleans and presses cards, never recolors or trims) and not fixable (whitening, chips, sharp
     creases, off-centering). Cards whose only flaws are fixable are Steven's best buys.
5. Give each listing a chance of a PSA 9 or 10 (0 to 1, rule 13). Be honest and conservative: a
   seller's "LP" label, glare over the surface, or missing angles all lower it. If the photos are too
   poor to judge at all, set `needs_photos: true` (rule 15: it stays on the list, lower down).
6. Write `data/grades.json` (format at the top of `scanner/master.py`), then run
   `python -m scanner.master --apply-grades`. It stores each grade with the price and photos it was
   given for and re-ranks the Master List (`reports/master_latest.md`).
7. Commit `data/grades.json`, `data/master.json` and `reports/master_latest.*` and push (`git pull --rebase` first).

Never remove a listing (rule 15). Do not message Steven. His Morning brief is his only daily message.

## Price and shipping

The all-in price must use the real shipping. The scanner asks eBay for shipping to Queen Creek, AZ
(85142). If a listing's shipping still shows as unknown, open the listing in the browser and read the
shipping line (or "See details" for the ZIP); if it still can't be found, the message quotes one
"shipped" total.

## The message and steps 4-6

The Master List has no messages. Messages belong to the Negotiation List (step 5): see STEPS_4_TO_6.md.
There is exactly one message, built by `scanner.queue.offer_message` / `negotiate`. Never write one by hand.
