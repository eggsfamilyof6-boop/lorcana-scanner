"""Steven's main buying rule.

Buy any watchlist card whose photos say ~95% PSA 9 (with a shot at a 10) when the all-in price
(item + shipping + sales tax) is at least 15% under market. If it's priced higher but looks
pristine, send the seller an offer that gets the all-in price to 15% under market.

The scanner picks the raw listings worth a photo check and works out the numbers;
the photo grading itself happens in the Morning brief.
"""
import math

from .deals import seller_ok

QUEUE = dict(
    target_pct=0.85,      # all-in at or under 85% of market = buy
    great_pct=0.80,       # 80% or less = great buy
    max_ask_pct=1.30,     # don't bother with listings asking more than 130% of market
    min_photos=2,         # need at least front + back
    size=15,              # photo checks per scan
    tax_rate=0.0,         # Steven's eBay sales tax rate; all-in = (price + shipping) * (1 + tax)
)


def all_in(price, ship, tax=None):
    tax = QUEUE["tax_rate"] if tax is None else tax
    return round((price + ship) * (1 + tax), 2)


def offer_for(market, ship, tax=None):
    """Item price to offer so price + shipping + tax lands at 85% of market (rounded down to the dollar)."""
    tax = QUEUE["tax_rate"] if tax is None else tax
    return math.floor(market * QUEUE["target_pct"] / (1 + tax) - ship)


def build_queue(matched, seen):
    rows = []
    for s, card, kind in matched:
        market = card.get("market")
        if kind != "raw" or not market or s["price"] is None or not s["bin"] or not seller_ok(s):
            continue
        if len(s["images"]) < QUEUE["min_photos"]:
            continue
        total = all_in(s["price"], s["ship"])
        pct = total / market
        if pct > QUEUE["max_ask_pct"]:
            continue
        action = "buy" if pct <= QUEUE["target_pct"] else "offer"
        offer = None if action == "buy" else offer_for(market, s["ship"])
        if offer is not None and offer <= 0:
            continue
        growth = [t for t in card.get("growth", []) if t != "Older set"]
        rank = (0 if action == "buy" else 1, -len(growth), pct)
        rows.append(dict(id=s["id"], card=card["card"], set=card["set"], rarity=card["rarity"],
                         growth=growth, market=market, psa9=card.get("psa9"), psa10=card.get("psa10"),
                         gem_rate=card.get("gem_rate"), price=s["price"], ship=s["ship"],
                         ship_known=s["ship_known"], all_in=total, pct=round(pct, 3), action=action,
                         offer=offer, offers_on=s["offers"], days_listed=s["days_listed"],
                         seller=s["seller"], fb_pct=s["fb_pct"], fb_score=s["fb_score"],
                         url=s["url"], images=s["images"], new=s["id"] not in seen, _rank=rank))
    rows.sort(key=lambda r: r["_rank"])
    # photo-check new listings first, then any buys still up from earlier scans
    new = [r for r in rows if r["new"]]
    old_buys = [r for r in rows if not r["new"] and r["action"] == "buy"]
    picked = (new + old_buys)[:QUEUE["size"]]
    for r in picked:
        r.pop("_rank", None)
    return picked, len(rows)


def offer_message(r):
    return (f"Hi! I'm interested in your {r['card']}. Would you take ${r['offer']} plus shipping? "
            f"I can pay right away. Thanks!")
