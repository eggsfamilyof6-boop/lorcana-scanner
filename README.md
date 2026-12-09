# lorcana-scanner

Four steps, nothing else:

1. **Master card file**: `data/Lorcana_Master_Cards.xlsx`. One row per card (set, number, rarity, classic
   character, movie tie-in, raw / PSA 9 / PSA 10 prices from PriceCharting, eBay search words, scan Yes/No).
   Its Ranking tab holds the points for step 4. Edit the file to change what gets searched or how it ranks.
2. **Find**: `python -m scanner.find` (GitHub Actions, 2:17 AM Arizona, daily) searches eBay for every card
   and keeps every raw, single-card, English listing from US sellers with 95%+ feedback (5+ ratings) in
   `data/listings.json`. It downloads photos of listings that need a grade to the `photos` branch.
3. **Grade**: Claude grades those photos each morning (GRADING.md) as a % chance of PSA 9+ and PSA 10,
   then `python -m scanner.grade`.
4. **Rank**: `python -m scanner.rank` scores every live listing out of 100 and writes
   `reports/Lorcana_Ranked_Listings.xlsx` (plus `reports/ranked_latest.md` and `reports/dashboard/`).

Prices update weekly (PRICES.md). The old scanner is in `archive/old-scanner/` for reference only.

Setup: repository secrets `EBAY_CLIENT_ID` and `EBAY_CLIENT_SECRET` (eBay developer Production keyset).
Tests: `python -m pytest -q tests`.
