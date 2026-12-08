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


def _matched(rows):
    from scanner.deals import summarize
    m = Matcher(WATCH)
    out = []
    for it in rows:
        s = summarize(it, NOW)
        c, _ = m.match(s["title"])
        out.append((s, c, listing_kind(s["title"])))
    return out


def test_master_list_keeps_every_price():
    """Rules 1, 10, 11, 15: no price cut-offs, characters only, seller rule, nothing cut."""
    from scanner import master as ml
    donald = card("Donald Duck - Flustered Sorcerer")
    t = "Lorcana Donald Duck Flustered Sorcerer 209/204 Enchanted"
    rows = _matched([item("m1", t, donald["market"] * 0.7), item("m2", t, donald["market"] * 3, seller="s2"),
                     item("m3", t, donald["market"] * 0.9, fb=90.0, seller="s3"),       # seller under 95%
                     item("m4", t, donald["market"] * 0.9, opts=("AUCTION",), seller="s4")])
    rows.append((rows[0][0] | {"id": "m5"}, dict(rows[0][1], type="Action"), "raw"))  # a song: not a character
    master = {}
    found, _ = ml.update(master, rows, NOW, full=True)
    assert set(master) == {"m1", "m2"}, master.keys()     # 3x market stays on (rule 11)
    assert all(r["needs_grade"] for r in master.values())


def test_master_grades_once_and_ranks():
    """Rules 15-16: graded once, regraded on a price or photo change, NEW, ended listings drop off."""
    from scanner import master as ml
    donald = card("Donald Duck - Flustered Sorcerer")
    t = "Lorcana Donald Duck Flustered Sorcerer 209/204 Enchanted"
    rows = _matched([item("g1", t, 100), item("g2", t, 120, seller="s2"), item("g3", t, 90, seller="s3")])
    master = {}
    ml.update(master, rows, NOW)
    ml.apply_grades(master, {"g1": {"chance_psa9": 0.6, "have_photos": ["front"]},
                             "g2": {"chance_psa9": 0.9, "have_photos": ["front", "back"]},
                             "g3": {"chance_psa9": 0.95, "fake": True}}, NOW)
    order = [v["id"] for v in ml.ranked(master, NOW)]
    assert order == ["g2", "g1", "g3"], order               # 75%+ on top, fake last
    later = NOW + timedelta(days=3)
    ml.update(master, rows, later)
    assert not any(r["needs_grade"] for r in master.values())          # same price and photos: no regrade
    assert not any(v["new"] for v in ml.ranked(master, later))
    moved = _matched([item("g1", t, 95), item("g2", t, 120, seller="s2", images=5)])
    _, dropped = ml.update(master, moved, later, full=True, still_live=lambda i: False)
    assert master["g1"]["needs_grade"] and master["g2"]["needs_grade"]   # new price; new photos
    assert "g3" not in master and dropped == [donald["card"]]           # sold or ended (rule 16)


def test_negotiation_table_and_message():
    """Rules 21-23: 90% all-in, only ask for what's needed, one message."""
    from scanner.queue import negotiate, all_in, offer_for, PHOTOS
    base = dict(card="Olaf - Happy Passenger", id="1", market=100.0, ship=5.0, ship_known=True)
    r = negotiate(dict(base, price=75, missing_photos=[]))
    assert r["under"] and r["message"] == "" and r["case"].startswith("Buy it")
    r = negotiate(dict(base, price=75, missing_photos=PHOTOS[2:]))
    assert "8 corners" in r["message"] and "open to" not in r["message"] and "at your price" in r["message"]
    r = negotiate(dict(base, price=95, missing_photos=[]))
    assert r["offer"] == offer_for(100, 5) and "could you send" not in r["message"] and "right away" in r["message"]
    assert abs(all_in(r["offer"], 5) - 90) < 1.1
    r = negotiate(dict(base, price=95, missing_photos=PHOTOS))
    assert "front and back" in r["message"] and "pictures look good" in r["message"]
    r = negotiate(dict(base, price=95, ship_known=False, missing_photos=[]))
    assert f"${r['offer']} shipped" in r["message"]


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
    assert centering_from(0, 58, 958, 1000, side="front")["verdict"].endswith("PSA 9")
    assert centering_from(0, 80, 980, 1000, side="back")["verdict"] == "OK for a PSA 9"


def test_box_ev_and_return():
    from scanner import dashboard
    cards = [{"id": f"set14-{n:03d}", "number": f"{n}/204", "rarity": r}
             for n, r in [(1, "Common"), (2, "Uncommon"), (3, "Rare"), (4, "Super Rare"), (204, "Legendary")]]
    rar = dashboard.rarities(cards)
    assert rar[14]["Enchanted"] == list(range(223, 241)) and rar[14]["Iconic"] == [241, 242]
    prices = [{"set": 14, "extNumber": "3", "marketPrice": "1.00", "subTypeName": "Normal"},
              {"set": 14, "extNumber": "3", "marketPrice": "99", "subTypeName": "Normal", "x": 0} | {"extNumber": "3/special"},
              {"set": 14, "extNumber": "1", "marketPrice": "0.10", "subTypeName": "Normal"},
              {"set": 14, "extNumber": "223", "marketPrice": "100", "subTypeName": "Holofoil"}]
    table = dashboard.price_table(prices)
    rates = {"groups": {"g": {"sets": [14], "box": {"Common": 144, "Rare": 30, "Enchanted": 0.5}}}}
    box, base, _ = dashboard.box_ev(14, rar, table, rates, 0.35)
    assert (box, base) == (80.0, 30.0), (box, base)   # 30 rares x $1 + 0.5 x $100; bulk commons count $0


if __name__ == "__main__":
    import sys
    mod = sys.modules[__name__]
    for name in sorted(n for n in dir(mod) if n.startswith("test_")):
        getattr(mod, name)()
    print("all offline tests passed")
