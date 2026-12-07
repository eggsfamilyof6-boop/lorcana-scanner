"""Prices and the one seller message (plan step 5, rules 21-23 of Lorcana_Buying_Plan.pdf).

Target: 90% of market, all-in. All-in = (price + shipping to Queen Creek 85142) x 1.09 sales tax.
Price never removes a card from the Master List (rule 11); these numbers are only used to decide
what to ask a seller once they've sent an offer or dropped the price (the Negotiation List).
"""
import math

QUEUE = dict(
    target_pct=0.90,      # rule 21: 90% of market, all-in
    grading_cost=40,      # PSA grading per card (Steven, Dec 1 2026); used by the single-card report
    tax_rate=0.09,        # Steven's eBay sales tax rate
)


def all_in(price, ship, tax=None):
    tax = QUEUE["tax_rate"] if tax is None else tax
    return round((price + ship) * (1 + tax), 2)


def offer_for(market, ship, tax=None):
    """Item price to offer so price + shipping + tax lands at the target % of market (rounded down to the dollar)."""
    tax = QUEUE["tax_rate"] if tax is None else tax
    return math.floor(market * QUEUE["target_pct"] / (1 + tax) - ship)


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


def _money(v):
    return f"{v:.2f}" if not float(v).is_integer() else f"{int(v)}"


def offer_message(r, missing_photos=None):
    """The one message for every seller (rules 22-23). Only three things change: the card name, the
    price, and which of the 10 photos the listing doesn't already show.

    r needs: card, id, ship, ship_known, and either offer (the 90% price to ask for) or offer=None when
    the price is already at or under 90% all-in, in which case price isn't mentioned (rule 22)."""
    card = r["card"].split(" - ")[0]
    a = "an" if card[:1].upper() in "AEIOU" else "a"
    missing = r.get("missing_photos", missing_photos)
    if missing is None:
        missing = PHOTOS
    ask = _photo_ask(missing)                      # "" when the listing already shows all 10
    if r.get("offer") is None:                     # at or under 90%: only ask for the missing photos
        if not ask:
            return ""                              # nothing to ask: just buy it (rule 22)
        want = ask.replace(" If so, could you send ", "").rstrip("?")
        return (f"Hi! I've been looking for {a} {card} and yours looks great. Could you send {want}? "
                f"If the pictures look good, I'll buy it right away at your price. Appreciate it!")
    offer = r["offer"]
    ship = r.get("ship") or 0
    key = sum(ord(c) for c in str(r.get("id", card)))
    if not r.get("ship_known", True):
        price = f"${_money(offer)} shipped"          # shipping not shown on the listing: quote one total
    elif not ship:
        price = f"${_money(offer)} with the free shipping"
    elif key % 2:
        price = f"${_money(offer + math.ceil(ship))} shipped"
    else:
        price = f"${_money(offer)} plus ${_money(round(ship, 2))} shipping"
    close = (" If we can agree on a price and the pictures look good, I'll buy it right away."
             if ask else " If we can agree on a price, I'll buy it right away.")
    return (f"Hi! I've been looking for {a} {card} and yours looks great. Would you be open to {price}? "
            f"That's about what I can do right now.{ask}{close} Appreciate it!")


def negotiate(r):
    """Rule 21-23 and the four-case table. r needs: card, id, market, price (the seller's new price),
    ship, ship_known, missing_photos (from the photo grade). Returns the case, the 90% offer and the
    message ('' when it's a straight buy)."""
    ship = r.get("ship") or 0
    total = all_in(r["price"], ship)
    pct = total / r["market"]
    under = pct <= QUEUE["target_pct"]
    missing = r.get("missing_photos", PHOTOS)
    if under:
        case = "Buy it. Accept the offer, no message." if not missing else "Ask only for the missing photos."
        offer = None
    else:
        case = "Ask for the 90% price only." if not missing else "Ask for the 90% price and the missing photos."
        if r.get("ship_known", True):
            offer = offer_for(r["market"], ship)
        else:                                      # one shipped total that lands at 90% all-in
            offer = math.floor(r["market"] * QUEUE["target_pct"] / (1 + QUEUE["tax_rate"]))
    msg = offer_message(dict(r, offer=offer, missing_photos=missing))
    return dict(all_in=total, pct=round(pct, 3), under=under, case=case, offer=offer, message=msg)
