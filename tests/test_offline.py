"""Offline checks: matching and deal rules on made-up eBay listings (no API keys needed)."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from scanner.match import Matcher, listing_kind
from scanner.run import find_deals

ROOT = Path(__file__).resolve().parent.parent
WATCH = json.loads((ROOT / "data" / "watchlist.json").read_text())
NOW = datetime(2026, 11, 30, 20, 0, tzinfo=timezone.utc)


def item(iid, title, price, ship=5.0, opts=("FIXED_PRICE",), bid=None, bids=0, days=1, hours_left=None,
         fb=99.8, score=500, images=3, seller="seller1"):
    it = {"itemId": iid, "title": title, "itemWebUrl": f"https://ebay.com/itm/{iid}",
          "buyingOptions": list(opts), "price": {"value": str(price)},
          "shippingOptions": [{"shippingCost": {"value": str(ship)}}],
          "seller": {"username": seller, "feedbackPercentage": str(fb), "feedbackScore": score},
          "itemCreationDate": (NOW - timedelta(days=days)).isoformat().replace("+00:00", "Z"),
          "image": {"imageUrl": "https://i.ebayimg.com/a/s-l225.jpg"},
          "additionalImages": [{"imageUrl": "https://i.ebayimg.com/b/s-l225.jpg"}] * (images - 1),
          "bidCount": bids}
    if bid is not None:
        it["currentBidPrice"] = {"value": str(bid)}
    if hours_left is not None:
        it["itemEndDate"] = (NOW + timedelta(hours=hours_left)).isoformat().replace("+00:00", "Z")
    return it


def card(name):
    return next(c for c in WATCH if c["card"] == name)


def test_matching():
    m = Matcher(WATCH)
    c, _ = m.match("Lorcana Olaf - Happy Passenger 209/204 Enchanted Foil Shimmering Skies")
    assert c["card"] == "Olaf - Happy Passenger"
    c, _ = m.match("Disney Lorcana Mickey Trumpeter enchanted holo NM")
    assert c and c["card"] == "Mickey Mouse - Trumpeter"
    c, _ = m.match("Lorcana Olaf Happy Passenger 6/204 common")  # wrong card number, not enchanted
    assert c is None or c["card"] == "Olaf - Happy Passenger"  # name+subtitle still matches; price rules filter
    assert listing_kind("Olaf Happy Passenger 209 Enchanted Lorcana Magnetic Case") == "skip-fake-or-accessory"
    assert listing_kind("Disney Lorcana Olaf ENCHANTED PSA 9 209/204") == "psa9"
    assert listing_kind("Olaf Happy Passenger Japanese Foil") == "skip-foreign"


def test_deals():
    olaf = card("Olaf - Happy Passenger")
    trump = card("Mickey Mouse - Trumpeter")
    items = [
        # 1 steal: way under market
        item("1", "Lorcana Olaf Happy Passenger 209/204 Enchanted", olaf["market"] * 0.6),
        # 2 at market: nothing
        item("2", "Lorcana Olaf Happy Passenger 209/204 Enchanted", olaf["market"] * 1.3, seller="s2"),
        # 3 cheap with condition words
        item("3", "Lorcana Mickey Mouse Trumpeter Enchanted slight curl", trump["market"] * 0.6, seller="s3"),
        # 4 quiet auction ending soon
        item("4", "Lorcana Mickey Mouse Trumpeter enchanted foil", 9.99, opts=("AUCTION",), bid=40, bids=1,
             hours_left=5, seller="s4"),
        # 5 stale listing that takes offers
        item("5", "Disney Lorcana Mickey Mouse Trumpeter Enchanted", trump["market"] * 1.05,
             opts=("FIXED_PRICE", "BEST_OFFER"), days=45, seller="s5"),
        # 6 low-feedback seller steal: ignored
        item("6", "Lorcana Olaf Happy Passenger 209/204 Enchanted", 20, fb=90, seller="s6"),
    ]
    _, deals = find_deals(items, WATCH, NOW)
    got = {d["listing"]["id"]: d["type"] for d in deals}
    assert got.get("1") == "steal", got
    assert "2" not in got and "6" not in got, got
    assert got.get("3") == "condition", got
    assert got.get("4") == "auction", got
    assert got.get("5") == "haggle", got


if __name__ == "__main__":
    test_matching()
    test_deals()
    print("all offline tests passed")


def test_queue():
    from scanner.queue import build_queue, offer_for, all_in, QUEUE
    from scanner.deals import summarize
    from scanner.match import Matcher
    m = Matcher(WATCH)
    donald = card("Donald Duck - Flustered Sorcerer")
    rows = [item("q1", "Lorcana Donald Duck Flustered Sorcerer 209/204 Enchanted", donald["market"] * 0.78, ship=5),
            item("q2", "Lorcana Donald Duck Flustered Sorcerer 209/204 Enchanted", donald["market"] * 1.05, ship=5,
                 opts=("FIXED_PRICE", "BEST_OFFER"), seller="s2"),
            item("q3", "Lorcana Donald Duck Flustered Sorcerer 209/204 Enchanted", donald["market"] * 1.6, seller="s3"),
            item("q4", "Lorcana Donald Duck Flustered Sorcerer 209/204 Enchanted", donald["market"] * 0.7, images=1, seller="s4")]
    matched = []
    for it in rows:
        s = summarize(it, NOW)
        c, _ = m.match(s["title"])
        matched.append((s, dict(c, psa9=c["market"] * 2), "raw"))   # PSA 9 rule isn't what this tests
    saved_tax = QUEUE["tax_rate"]
    QUEUE["tax_rate"] = 0.0  # numbers below are pre-tax
    try:
        q, n = build_queue(matched, {})
    finally:
        QUEUE["tax_rate"] = saved_tax
    got = {r["id"]: r for r in q}
    assert set(got) == {"q1", "q2", "q4"}, got.keys()  # one photo is no longer a reason to skip
    assert got["q1"]["action"] == "buy" and got["q2"]["action"] == "offer"
    off = got["q2"]["offer"]
    assert abs((off + 5) - donald["market"] * QUEUE["target_pct"]) < 1.01, off
    assert abs(all_in(100, 5, tax=0.09) - 114.45) < 0.01
    assert offer_for(100, 5, tax=0.08) == int(100 * QUEUE["target_pct"] / 1.08 - 5)


if __name__ == "__main__":
    test_queue()
    print("queue test passed")


def test_graded_sorting():
    from scanner.graded import sort_one
    from scanner.queue import PHOTOS
    base = dict(card="Mickey Mouse - Trumpeter", price=175.0, ship=0, offer=None, id="1", action="buy")
    assert sort_one(base, {"chance_psa9": 0.9, "have_photos": PHOTOS})["verdict"] == "BUY"
    assert sort_one(base, {"chance_psa9": 0.7, "have_photos": PHOTOS})["verdict"] == "LOOK"
    r = sort_one(base, {"chance_psa9": 0.9, "have_photos": ["front", "back"]})
    assert r["verdict"] == "ASK" and "8 corners" in r["message"]
    assert sort_one(base, {"chance_psa9": 0.9, "have_photos": PHOTOS, "fake": True})["verdict"] == "PASS"
    off = dict(base, action="offer", offer=156)
    r = sort_one(off, {"chance_psa9": 0.8, "have_photos": PHOTOS})
    assert r["verdict"] == "OFFER" and "$156" in r["message"] and "Could you send" not in r["message"]


def test_queue_rules():
    """Rule 11 ($200 cap), rule 1 (characters only), rule 12 (PSA 9 covers the cost)."""
    from scanner.queue import build_queue, QUEUE
    from scanner.deals import summarize
    from scanner.match import Matcher
    m = Matcher(WATCH)
    donald = card("Donald Duck - Flustered Sorcerer")
    s = summarize(item("r1", "Lorcana Donald Duck Flustered Sorcerer 209/204 Enchanted", donald["market"] * 0.8), NOW)
    c, _ = m.match(s["title"])
    low9 = dict(c, psa9=c["market"] * 0.5)
    assert build_queue([(s, low9, "raw")], {})[0] == []
    pricey = dict(c, market=500, psa9=2000)
    assert build_queue([(s, pricey, "raw")], {})[0] == []
    song = dict(c, card="Let It Go", psa9=c["market"] * 3)
    assert build_queue([(s, song, "raw")], {})[0] == []
    ok = dict(c, psa9=c["market"] * 3)
    assert len(build_queue([(s, ok, "raw")], {})[0]) == 1


def test_market_index_and_box_dip():
    from datetime import date, timedelta
    from scanner import market
    today = date(2026, 12, 2)
    cards = [{"card": f"Card {i} - X", "rarity": "Enchanted", "set": "9 - Fabled", "number": str(i)} for i in range(3)]
    hist = {"cards": {}, "boxes": {}}
    for i, (old, new) in enumerate([(100, 110), (100, 90), (100, 105)]):
        hist["cards"][market.card_key(cards[i])] = {(today - timedelta(days=7)).isoformat(): old, today.isoformat(): new}
    hist["boxes"]["14"] = {(today - timedelta(days=40)).isoformat(): 200, (today - timedelta(days=7)).isoformat(): 180,
                           today.isoformat(): 170}
    idx = market.index(hist, cards, today)
    assert round(idx[7]["median"], 3) == 0.05 and idx[7]["up"] == 2 and idx[7]["down"] == 1
    row = market.box_rows(hist, {}, today)[0]
    assert row["name"] == "Hyperia City" and row["dip"] and round(row["d7"], 3) == -0.056


def test_centering_ratio_and_verdict():
    from scanner.centering import centering_from
    assert centering_from(69, 125, 1117, 1163)["ratio"] == "55/45"
    assert centering_from(69, 125, 1117, 1163)["verdict"] == "OK for a PSA 10"
    assert centering_from(0, 40, 960, 1000, side="front")["verdict"] == "OK for a PSA 10"
    assert centering_from(0, 62, 962, 1000, side="front")["verdict"].endswith("PSA 9")
    assert centering_from(0, 80, 980, 1000, side="back")["verdict"] == "OK for a PSA 9"
