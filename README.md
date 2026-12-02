# lorcana-scanner

**Main rule:** buy any watchlist card whose photos say ~95% PSA 9 (with a shot at a 10) when the all-in price
(item + shipping + tax) is at least 15% under market. If it's priced higher but looks pristine, offer the seller a price
that gets the all-in to 15% under market. Each scan writes `reports/queue_latest.md`: up to 15 new raw listings worth a
photo check, each marked BUY or OFFER $X with a ready-to-send message. The Morning brief grades the photos and reports
only the cards that pass. Settings are in `scanner/queue.py` (`QUEUE`), including `tax_rate`.

Secondary signals:

Scans eBay for Disney Lorcana cards on Steven's watchlist (Iconic, Enchanted, scarce promos) and flags four kinds of deals:

| Type | What it means |
|---|---|
| Possible steal | Buy It Now total (with shipping) at or under 85% of the card's value |
| Quiet auction | Ends within 24 hours, 0-2 bids, current bid under 85% of value. Gives a max bid. |
| Cheap - check condition | 25%+ under value with condition words ("curl", "played"...) or only one photo |
| Make an offer | Listed 30+ days, takes offers, within 15% of market. Gives a suggested offer. |
| Lot | A lot/binder whose named watchlist cards are worth much more than the price |
| Bundle offers | One seller with 2+ watchlist cards that take offers |

"Value" is the TCGplayer market price for raw cards, and the PriceCharting PSA 9 / PSA 10 price for graded copies.
Listings from sellers under 98% feedback, foreign-language cards, other graders, and fakes/accessories ("proxy", "orica", "custom", "case"...) are skipped.

Each run also: refreshes every card's value from a daily TCGplayer price file, ranks deals (discount, whether a PSA 9 covers the price,
reasons to grow - classic character, upcoming Disney movie, Iconic/Illustrious, limited promo, older set - with only a small PSA 10 bonus, minus red flags), flags possible fakes (too-cheap Buy It Nows, new sellers, one seller
with many copies of the same Enchanted), lists sellers with 3+ watchlist cards ("Sellers worth knowing"), and notes 20%+ price moves.

## Market tracker
`scanner/market.py` runs before the 4:17 AM scan (even without eBay keys) and writes `reports/market_latest.md` for the Morning brief:
- **Watchlist index**: the median % change of every priced watchlist card over 7 and 30 days, with how many went up vs down.
- **Booster boxes**: each set's booster box TCGplayer market price (from tcgcsv.com), week and month change, and how far it is under its 90-day high. **DIP** = 10%+ under the 90-day high (`DIP_PCT`).
Daily prices are kept in `data/price_history.json` (400 days). Past days can be filled once from clegault/lorcana-json's git history: Actions -> scan -> Run workflow -> tick "backfill".

## How it runs
- `.github/workflows/scan.yml` runs on GitHub Actions: a full scan at 4:17 AM Arizona time (one search per watchlist card), and broad scans at 11:17 AM, 5:17 PM and 10:17 PM.
- Results go to `reports/deals_latest.md` and `.json`, with listing photos in `reports/photos/` for the Morning brief to grade.
- Run by hand: Actions tab -> scan -> Run workflow (optionally enter an eBay seller username to scan one seller).

## Setup
Repository secrets (Settings -> Secrets and variables -> Actions): `EBAY_CLIENT_ID`, `EBAY_CLIENT_SECRET` from a free eBay developer Production keyset.

## Files
- `data/watchlist.json` - the cards, values and target prices (from the Lorcana Collection Database sheet)
- `scanner/ebay.py` - eBay Browse API client
- `scanner/match.py` - matches listing titles to watchlist cards
- `scanner/deals.py` - deal rules (thresholds in `RULES`)
- `scanner/run.py` - runs a scan and writes the report
- `tests/test_offline.py` - checks the rules without eBay keys: `python -m tests.test_offline`
