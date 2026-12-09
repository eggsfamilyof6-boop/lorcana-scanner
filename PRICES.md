# Weekly price update (Claude, Sundays)

Raw, PSA 9 and PSA 10 prices come from PriceCharting (one source, used every time). Its API costs
$49/month, so Claude reads its free pages with the Firecrawl connector once a week (about 15-45 page reads).

1. `pip install openpyxl` and run `python -m scanner.pricecharting --pages` for the set pages.
2. Scrape each page with Firecrawl (`firecrawl_scrape`, `onlyMainContent: true`) and save each result's
   JSON (it has `markdown` and `metadata.sourceURL`) as its own file in a folder, e.g. `/tmp/pc/`.
3. `python -m scanner.pricecharting --apply /tmp/pc`. It updates the Raw / PSA 9 / PSA 10 columns of
   `data/Lorcana_Master_Cards.xlsx` for every card whose PriceCharting page link is on those set pages,
   and lists the card pages still missing (Enchanteds that PriceCharting files as variants, like most of
   Ursula's Return and Whispers in the Well). Scrape those card pages into the same folder and run
   `--apply` again.
4. `python -m scanner.rank`, then commit `data/Lorcana_Master_Cards.xlsx` and `reports/` and push.

Cards with no PriceCharting link (some D23 and Challenge promos, cards whose number isn't out yet) keep
whatever price is typed in the file.
