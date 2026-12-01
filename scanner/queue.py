"""Steven's main buying rule.

Buy any watchlist card whose photos say ~95% PSA 9 (with a shot at a 10) when the all-in price
(item + shipping + sales tax) is at least 10% under market. If it's priced higher but looks
pristine, send the seller an offer that gets the all-in price to 10% under market.

The scanner picks the raw listings worth a photo check and works out the numbers;
the photo grading happens in chat when Steven asks "what you got today".
"""
import math

from .deals import seller_ok

QUEUE = dict(
    target_pct=0.90,      # all-in at or under 90% of market = buy
    great_pct=0.80,       # 80% or less = great buy
    max_ask_pct=1.30,     # don't bother with listings asking more than 130% of market
    min_photos=2,         # need at least front + back
    size=40,              # listings kept on the standing list
    tax_rate=0.09,        # Steven's eBay sales tax rate; all-in = (price + shipping) * (1 + tax)
)


def all_in(price, ship, tax=None):
    tax = QUEUE["tax_rate"] if tax is None else tax
    return round((price + ship) * (1 + tax), 2)


def offer_for(market, ship, tax=None):
    """Item price to offer so price + shipping + tax lands at the target % of market (rounded down to the dollar)."""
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
    # standing list: every eligible listing that's live right now, buys first
    picked = rows[:QUEUE["size"]]
    for r in picked:
        r.pop("_rank", None)
    return picked, len(rows)


def offer_message(r, needs_photos=True):
    """Steven's message to sellers. Same wording every time; the price is quoted either as one
    shipped total or as item price plus shipping (alternating by listing), so it reads like he typed it."""
    card = r["card"].split(" - ")[0]
    offer = r["offer"]
    ship = r.get("ship") or 0
    key = sum(ord(c) for c in str(r.get("id", card)))
    if not ship:
        price = f"${offer} with the free shipping"
    elif key % 2:
        price = f"${offer + math.ceil(ship)} shipped"
    else:
        price = f"${offer} plus shipping"
    # Only ask for photos when the listing doesn't already show the card out of the sleeve, front and
    # back, with the corners visible. That call is made when the photos are checked in chat.
    needs_photos = r.get("needs_photos", needs_photos)
    ask = (" If so, could you send a few pics out of the sleeve of the front and back, plus close-ups "
           "of all 8 corners?" if needs_photos else "")
    return (f"Hi! I've been looking for a {card} and yours looks nice. Would you be open to {price}? "
            f"That's about what I can do right now and I'd pay quickly.{ask} Appreciate it!")