"""Offline end-to-end check with a fake eBay: find -> grade -> rank."""
import json
from datetime import datetime, timezone

from scanner import find, grade, rank
from scanner.cards import load_cards, load_points


def item(iid, title, price, ship=4.0, fb=99.5, opts=("FIXED_PRICE",), img="https://i.ebayimg.com/images/g/x/s-l500.jpg"):
    return {"itemId": iid, "title": title, "itemWebUrl": f"https://www.ebay.com/itm/{iid}",
            "price": {"value": str(price)}, "shippingOptions": [{"shippingCost": {"value": str(ship)}}],
            "buyingOptions": list(opts), "seller": {"username": "s" + iid, "feedbackPercentage": str(fb), "feedbackScore": "120"},
            "condition": "Ungraded", "image": {"imageUrl": img}}


class FakeEbay:
    calls = 0
    def __init__(self, items): self.items = items
    def search(self, q, max_items=400, filters=None):
        self.calls += 1
        name = q.split(" ", 1)[1].split(" ")[0].lower()
        return [i for i in self.items if name in i["title"].lower()]
    def item(self, iid):
        return {"image": {"imageUrl": "https://i.ebayimg.com/a/s-l500.jpg"}, "additionalImages": [{"imageUrl": "https://i.ebayimg.com/b/s-l500.jpg"}]}


def test_end_to_end():
    cards = load_cards()
    assert len(cards) >= 200
    hades = next(c for c in cards if c["card"].startswith("Hades - King of Olympus") and c["rarity"] == "Enchanted")
    items = [
        item("1", f"Disney Lorcana Hades King of Olympus Enchanted {hades['number']}/204 NM", 90),
        item("2", f"Lorcana Hades King of Olympus Enchanted {hades['number']}/204 PSA 10", 500),   # graded: out
        item("3", f"Lorcana Hades King of Olympus Enchanted {hades['number']}/204 Japanese", 50),  # foreign: out
        item("4", f"Lorcana Hades King of Olympus Enchanted {hades['number']}/204", 80, fb=90),    # low feedback: out
        item("5", f"Lorcana Hades King of Olympus Enchanted {hades['number']}/204 lot of 3", 80),  # lot: out
        item("6", f"Lorcana Hades King of Olympus Enchanted {hades['number']}/204 auction", 60, opts=("AUCTION",)),
    ]
    eb = FakeEbay(items)
    found, searched, failed = find.search_all(eb, cards)
    assert set(found) == {"1", "6"}, found.keys()
    listings = find.merge({}, found, datetime.now(timezone.utc))
    for r in listings.values():
        r["photo_hash"] = find.photo_hash(r["images"])
    todo = find.pick_to_grade(eb, listings, cards)
    assert len(todo) == 2 and len(todo[0]["images"]) == 2
    done, unknown = grade.apply({"1": {"chance_9_plus": 0.8, "chance_10": 0.3, "photo_hash": listings["1"]["photo_hash"]}}, listings)
    assert done == 1 and not unknown
    assert not find.needs_grade(listings["1"]) and find.needs_grade(listings["6"])
    rows = rank.ranked(listings, cards, load_points())
    assert rows[0]["id"] == "1" and rows[0]["score"] > rows[1]["score"]
    assert rows[1]["flag"] == "Not graded yet"
    # a listing missing from today's search is kept as 'gone' and leaves the ranking
    later = find.merge(listings, {"1": found["1"]}, datetime.now(timezone.utc))
    assert later["6"]["status"] == "gone"
    assert len(rank.ranked(later, cards, load_points())) == 1
