# lorcana-scanner

Built from **docs/Lorcana_Buying_Plan.pdf** (rules in RULES.md). Six steps:

1. **Card list** - `data/watchlist.json`: every Iconic, Enchanted and best promo; scans use characters only
   (`type`). Market prices refresh daily (`python -m scanner.prices`, runs even without eBay keys).
2. **Find** - `python -m scanner.run --full` (2:17 AM AZ daily) searches eBay for every card: raw, English,
   US sellers with 95%+ / 5+ feedback, one card per listing, no price limits.
3. **Grade and rank** - every eligible listing goes on the Master List (`data/master.json`,
   `reports/master_latest.md`). Claude grades the photos each morning (GRADING.md), each listing once;
   regraded only when the price or photos change. Nothing is cut; ranking decides the order.
4-6. **Watch, Negotiate, Buy** - in Steven's Chrome, on request (STEPS_4_TO_6.md).
   `python -m scanner.negotiate ITEM PRICE` applies the 90% all-in table and writes the one message.
   Nothing is sent or bought without Steven's OK.

Not built yet: the weekly PSA 9/PSA 10 price update (rule 4) - waiting on Steven's choice of source.
The older deal report (`reports/deals_latest.md`) still runs alongside but isn't part of the plan.

## Market tracker
`scanner/market.py` runs before the 4:17 AM scan (even without eBay keys) and writes `reports/market_latest.md` for the Morning brief:
- **Watchlist index**: the median % change of every priced watchlist card over 7 and 30 days, with how many went up vs down.
- **Booster boxes**: each set's booster box TCGplayer market price (from tcgcsv.com), week and month change, and how far it is under its 90-day high. **DIP** = 10%+ under the 90-day high (`DIP_PCT`).
Daily prices are kept in `data/price_history.json` (400 days). Past days can be filled once from clegault/lorcana-json's git history: Actions -> scan -> Run workflow -> tick "backfill".

## Dashboard
`scanner/dashboard.py` runs after the 2:17 AM scan and writes `reports/dashboard/` for Steven's Lorcana dashboard
(a page refreshed each morning by a scheduled task after the 4:47 AM grading):
- `boxes.json`: every booster box's price and day/week/month change, **Box EV** and **Base EV** (no Enchanted/Iconic),
  and return per $1. Pull rates per box are in `data/pull_rates.json` (The Deck Box's counts); cards under $0.35 count $0.
- `cards.json`: every watchlist card's TCGplayer price, day/week/month change, vs 90-day high (DIP), 90% all-in buy price.
- `ebay.json`: eBay raw / PSA 9 / PSA 10 prices and their moves (daily copy kept in `data/ebay_history.json`).
- `listings.json`: the Master List (empty until eBay keys arrive). `today.json`: the one-page summary and to-do list.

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
