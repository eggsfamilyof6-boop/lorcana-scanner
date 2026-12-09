# Steps 4 to 6: Watch, Negotiate, Buy (Claude, in Steven's Chrome)

From docs/Lorcana_Buying_Plan.pdf, rules 17-25. These steps use Steven's own eBay account, so they run
in his Chrome when he asks and his computer is on with Chrome open (rule 18). Work at a normal,
person-sized pace. Nothing is sent, offered or bought until Steven says which ones (rule 25).

## "What you got today"

Read `reports/master_latest.md` and give Steven the top of the Master List, best first: card, chance of
a 9 or 10, what the photos show, all-in price and % of market, NEW marks, link. Then any changes on the
Negotiation List (`reports/negotiation_latest.md`). Also check `reports/watched_sellers.md` for anything
new from a watched seller.

## Step 4: Watch (rules 17-19)

1. Open My eBay > Watchlist. Note what's already watched.
2. Add Master List listings to the watchlist, best-ranked first (Watch / heart on each listing).
3. Remove watched listings that sold or ended (they've dropped off the Master List).
4. If eBay says the watchlist is full, remove watched cards with no offer after about a week to make room.

## Step 5: Negotiate (rules 20-23)

1. Open My eBay > Offers (offers sellers sent Steven) and check Gmail for eBay price-drop emails on
   watched items.
2. For each one on the Master List, record it:
   `python -m scanner.negotiate ITEM_ID NEW_PRICE` (add `--ship X` if the shipping differs from the
   listing, `--ship-unknown` if it isn't shown, `--source "price drop"` for a price drop).
   It applies the four-case table and writes the one standard message to
   `reports/negotiation_latest.md`:

   | Price | Photos | What happens |
   |---|---|---|
   | At or under 90% all-in | All 10 shown | Buy it. Accept the offer, no message. |
   | At or under 90% | Some missing | Ask only for the missing photos. |
   | Over 90% | All 10 shown | Ask for the 90% price only. |
   | Over 90% | Some missing | Ask for the 90% price and the missing photos. |

3. Show Steven the Negotiation List with each message exactly as written. Send nothing until he says
   which ones. Never write a message by hand.

## Step 6: Buy (rules 24-25)

Before Steven buys, re-open the listing to make sure it's still up and the price hasn't changed. He
makes the final call on every purchase and does the checkout and payment himself.
