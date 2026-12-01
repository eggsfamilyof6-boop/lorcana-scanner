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
    min_photos=0,         # never skip for few photos: the message asks for what's missing
    size=25,              # listings photo-graded each morning
    max_market=200,       # Steven's cap: cards worth up to $200
    grading_cost=25,      # rough PSA cost per card for the PSA 9 check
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
        if market > QUEUE["max_market"] or " - " not in card["card"]:   # rule 11; rule 1 (characters only)
            continue
        total = all_in(s["price"], s["ship"])
        pct = total / market
        if pct > QUEUE["max_ask_pct"]:
            continue
        action = "buy" if pct <= QUEUE["target_pct"] else "offer"
        offer = None if action == "buy" else offer_for(market, s["ship"])
        if offer is not None and offer <= 0:
            continue
        pay = total if action == "buy" else all_in(offer, s["ship"])
        psa9 = card.get("psa9")
        if psa9 and psa9 < pay + QUEUE["grading_cost"]:                    # rule 12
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


# The 10 photos we want for every card: front and back out of the sleeve, plus all 8 corners.
PHOTOS = ["front", "back",
          "front top-left corner", "front top-right corner", "front bottom-left corner", "front bottom-right corner",
          "back top-left corner", "back top-right corner", "back bottom-left corner", "back bottom-right corner"]


def _photo_ask(missing):
    """Turn the list of photos the listing doesn't already show into one natural sentence."""
    if not missing:
        return ""
    missing = [m for m in PHOTOS if m in missing]           # keep a sensible order
    whole = [m for m in missing if "corner" not in m]
    front_c = [m for m in missing if m.startswith("front ") and "corner" in m]
    back_c = [m for m in missing if m.startswith("back ") and "corner" in m]
    parts = []
    if len(whole) == 2:
        parts.append("pics of the front and back")
    elif whole:
        parts.append(f"a pic of the {whole[0]}")
    if len(front_c) + len(back_c) == 8:
        parts.append("close-ups of all 8 corners")
    else:
        for side, c in (("front", front_c), ("back", back_c)):
            if len(c) == 4:
                parts.append(f"close-ups of all 4 {side} corners")
            elif c:
                names = [m.replace(f"{side} ", "").replace(" corner", "") for m in c]
                label = "corner" if len(names) == 1 else "corners"
                lead = "a close-up" if len(names) == 1 else "close-ups"
                parts.append(f"{lead} of the {side} " + " and ".join(names) + f" {label}")
    if len(parts) > 1:
        wanted = ", ".join(parts[:-1]) + " and " + parts[-1]
    else:
        wanted = parts[0]
    return f" If so, could you send {wanted}, out of the sleeve?"


def offer_message(r, missing_photos=None):
    """Steven's one message for every seller. What changes each time: the card name, the price
    (one shipped total, or item price plus his shipping, or with free shipping), and which of the
    10 photos the listing doesn't already show. The photo check in chat fills in missing_photos;
    until then it asks for all 10."""
    card = r["card"].split(" - ")[0]
    buying = r.get("action") == "buy" or r.get("offer") is None
    # already at or under the line: the price we'll pay is the asking price
    if buying:
        line = offer_for(r["market"], r.get("ship") or 0) if r.get("market") else r["price"]
        offer = min(r["price"], line)
        offer = int(offer) if float(offer).is_integer() else offer
    else:
        offer = r["offer"]
    ship = r.get("ship") or 0
    key = sum(ord(c) for c in str(r.get("id", card)))
    if not r.get("ship_known", True):
        price = f"${offer} shipped"          # shipping not shown on the listing: quote one total
    elif not ship:
        price = f"${offer} with the free shipping"
    elif key % 2:
        price = f"${offer + math.ceil(ship)} shipped"
    else:
        price = f"${offer} plus ${ship:.2f}".replace(".00", "") + " shipping"
    missing = r.get("missing_photos", missing_photos)
    if missing is None:
        missing = PHOTOS
    a = "an" if card[:1].upper() in "AEIOU" else "a"
    fmt = lambda v: f"{v:.2f}" if isinstance(v, float) and not float(v).is_integer() else f"{int(v)}"
    price = price.replace(f"${offer}", f"${fmt(offer)}")
    ask = _photo_ask(missing)                      # "" when the listing already shows all 10
    close = (" If we can agree on a price and the pictures look good, I'll buy it right away."
             if ask else " If we can agree on a price, I'll buy it right away.")
    return (f"Hi! I've been looking for {a} {card} and yours looks great. Would you be open to {price}? "
            f"That's about what I can do right now.{ask}{close} Appreciate it!")