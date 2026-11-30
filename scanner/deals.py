"""Turn matched eBay listings into the four kinds of deals Steven hunts for."""
from datetime import datetime, timezone

from .match import condition_flags, listing_kind

RULES = dict(
    steal_pct=0.85,          # Buy It Now total at or under 85% of value
    condition_pct=0.75,      # cheap copies with condition words or weak photos
    haggle_min_days=30,      # listing up this long = seller may take an offer
    haggle_max_pct=1.15,     # only haggle on listings within 15% of market
    auction_hours=24,        # auctions ending within this many hours
    auction_max_bids=2,
    lot_pct=0.60,            # lot priced at or under 60% of the watchlist cards it names
    min_feedback_pct=98.0,
    min_feedback_score=10,
)


def money(obj):
    try:
        return float(obj["value"])
    except (TypeError, KeyError, ValueError):
        return None


def parse_time(s):
    if not s:
        return None
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def summarize(item, now=None):
    """Pull the fields we use out of an eBay item summary."""
    now = now or datetime.now(timezone.utc)
    opts = item.get("buyingOptions", [])
    price = money(item.get("price"))
    bid = money(item.get("currentBidPrice"))
    ship = None
    for o in item.get("shippingOptions", []) or []:
        c = money(o.get("shippingCost"))
        if c is not None:
            ship = c if ship is None else min(ship, c)
    seller = item.get("seller", {}) or {}
    created, ends = parse_time(item.get("itemCreationDate")), parse_time(item.get("itemEndDate"))
    images = [i.get("imageUrl") for i in ([item.get("image")] + (item.get("additionalImages") or [])) if i]
    return dict(
        id=item.get("itemId"), title=item.get("title", ""), url=item.get("itemWebUrl"),
        auction="AUCTION" in opts, bin="FIXED_PRICE" in opts, offers="BEST_OFFER" in opts,
        price=price, bid=bid, ship=ship if ship is not None else 0.0, ship_known=ship is not None,
        bids=item.get("bidCount", 0) or 0,
        days_listed=(now - created).days if created else None,
        hours_left=round((ends - now).total_seconds() / 3600, 1) if ends else None,
        ends=item.get("itemEndDate"),
        seller=seller.get("username"), fb_pct=float(seller.get("feedbackPercentage") or 0),
        fb_score=int(seller.get("feedbackScore") or 0),
        condition=item.get("condition", ""), images=images,
        country=(item.get("itemLocation") or {}).get("country"),
    )


def value_for(card, kind):
    """What this copy is worth: market for raw, graded price for PSA 9/10."""
    if kind == "psa10":
        return card.get("psa10")
    if kind == "psa9":
        return card.get("psa9")
    return card.get("market") or card.get("raw_ebay")


def seller_ok(s):
    return s["fb_pct"] >= RULES["min_feedback_pct"] and s["fb_score"] >= RULES["min_feedback_score"]


def classify(s, card, kind):
    """Return a list of deal dicts for one matched listing (usually 0 or 1)."""
    value = value_for(card, kind)
    if not value:
        return []
    out = []
    base = dict(card=card["card"], set=card["set"], rarity=card["rarity"], classic=card["classic"],
                kind=kind, value=value, psa10=card.get("psa10"), listing=s)
    flags = condition_flags(s["title"], s["condition"])
    weak_photos = len(s["images"]) < 2

    if s["bin"] and s["price"] is not None and seller_ok(s):
        total = s["price"] + s["ship"]
        pct = total / value
        if pct <= RULES["steal_pct"] and not (kind == "raw" and flags):
            out.append(dict(base, type="steal", total=total, pct=pct,
                            note=f"{round((1 - pct) * 100)}% under value"))
        if kind == "raw" and (flags or weak_photos) and pct <= RULES["condition_pct"]:
            out.append(dict(base, type="condition", total=total, pct=pct, flags=flags,
                            note=("condition words: " + ", ".join(flags)) if flags else "only 1 photo"))
        if s["offers"] and (s["days_listed"] or 0) >= RULES["haggle_min_days"] \
                and RULES["steal_pct"] < pct <= RULES["haggle_max_pct"]:
            offer = round(value * RULES["steal_pct"] - s["ship"])
            out.append(dict(base, type="haggle", total=total, pct=pct, offer=offer,
                            note=f"listed {s['days_listed']} days, takes offers"))

    if s["auction"] and s["hours_left"] is not None and 0 < s["hours_left"] <= RULES["auction_hours"] \
            and s["bids"] <= RULES["auction_max_bids"] and seller_ok(s):
        current = (s["bid"] if s["bid"] is not None else s["price"] or 0) + s["ship"]
        if current <= value * RULES["steal_pct"]:
            max_bid = round(value * RULES["steal_pct"] - s["ship"])
            out.append(dict(base, type="auction", total=current, pct=current / value, max_bid=max_bid,
                            note=f"{s['bids']} bids, ends in {s['hours_left']}h"))
    # keep one entry per listing: steal > auction > condition > haggle
    order = {"steal": 0, "auction": 1, "condition": 2, "haggle": 3}
    out.sort(key=lambda d: order[d["type"]])
    return out[:1]


def classify_lot(s, cards):
    if not cards or s["price"] is None or not seller_ok(s):
        return []
    worth = sum(c.get("market") or 0 for c in cards)
    total = (s["bid"] if s["auction"] and s["bid"] is not None else s["price"]) + s["ship"]
    if worth and total <= worth * RULES["lot_pct"]:
        return [dict(card=" + ".join(c["card"] for c in cards), set="lot", rarity="lot", classic=any(c["classic"] for c in cards),
                     kind="lot", value=worth, total=total, pct=total / worth, type="lot", listing=s,
                     note=f"{len(cards)} watchlist cards worth ~${worth:,.0f}")]
    return []


def bundles(matched):
    """Sellers with 2+ different watchlist cards listed: bundle-offer candidates."""
    by_seller = {}
    for s, card, kind in matched:
        if s["bin"] and s["offers"] and kind == "raw" and seller_ok(s) and s["price"]:
            by_seller.setdefault(s["seller"], {})[card["card"]] = (s, card)
    out = []
    for seller, items in by_seller.items():
        if len(items) >= 2:
            total = sum(s["price"] for s, _ in items.values())
            worth = sum(c.get("market") or 0 for _, c in items.values())
            if worth and total <= worth * RULES["haggle_max_pct"]:
                out.append(dict(seller=seller, count=len(items), total=total, worth=worth,
                                offer=round(worth * RULES["steal_pct"]),
                                cards=[dict(card=c["card"], price=s["price"], url=s["url"]) for s, c in items.values()]))
    return sorted(out, key=lambda b: -b["count"])
