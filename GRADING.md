# Daily photo grading (Claude)

Every morning, after the 4:17 AM AZ full scan, Claude grades the photos of every listing on the
buy list and writes Steven's final list. Steven reads it in chat by asking "what you got today".

## Steps

1. Clone this repo. Get today's photos:
   `git fetch origin photos && git worktree add ../photos origin/photos`
   The photos branch has `queue_latest.json` and `photos/<item id>/1.jpg, 2.jpg, ...`.
2. Check `../photos/queue_latest.json` is from today's scan (its `time` is within the last 6 hours).
   If not, stop: there's nothing new to grade.
3. For every listing in `queue`, open every photo (Read tool) and grade it like a PSA grader:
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
5. Give each listing a chance of PSA 9 or better (0 to 1). Be honest and conservative: a seller's
   "LP" label, glare over the surface, or missing angles all lower it.
6. Write `data/grades.json` (format at the top of `scanner/graded.py`), then run
   `python -m scanner.graded`. It sorts every card into BUY / LOOK / ASK / OFFER / PASS and writes the
   seller message (only asks for photos the listing doesn't already show).
7. Commit `data/grades.json` and `reports/graded_latest.*` and push (`git pull --rebase` first).

Only skip a listing for a reason in RULES.md. Do not message Steven. His Morning brief is his only daily message.

## Price and shipping

The all-in price must use the real shipping. The scanner asks eBay for shipping to Queen Creek, AZ
(85142). If a listing's shipping still shows as unknown, open the listing in the browser and read the
shipping line (or "See details" for the ZIP); if it still can't be found, the message quotes one
"shipped" total.

## The message

There is exactly one message, built by `scanner.queue.offer_message`. Never write a message by hand.
Only three things change: the card name, the price (item price plus shipping, one shipped total, or
"with the free shipping"), and which of the 10 photos to ask for (none if the listing has them all).

## "What you got today" (in chat)

Read `reports/graded_latest.md` from this repo and give Steven, best first:
- BUY: card, chance of a 9, what the photos show, all-in price and % of market, link.
- LOOK: same, flagged as his call.
- ASK and OFFER: same, plus the ready-to-send message, copied exactly from graded_latest.md.
Skip PASS unless he asks. Also check reports/watched_sellers.md and tell him if a watched seller
has listed something new (e.g. a 3rd Enchanted at First Born Collectibles). Before Steven acts on one, re-open the listing to make sure it's still up
and the price hasn't changed. Only send a message, make an offer, or buy after he says which ones.
