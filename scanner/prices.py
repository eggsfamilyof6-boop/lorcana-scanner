"""Refresh watchlist values each day from a public, daily-updated TCGplayer price file.

Source: github.com/clegault/lorcana-json (prices.json, rebuilt daily from TCGplayer market prices).
If the download fails, the scanner keeps yesterday's values.
"""
import json
import re
import sys
import urllib.request
from datetime import date

PRICES_URL = "https://raw.githubusercontent.com/clegault/lorcana-json/main/prices.json"
PROMO_CODES = {"D23 event": "D23", "Disney Cruise": "CC1"}


def _load(url=PRICES_URL):
    with urllib.request.urlopen(url, timeout=60) as r:
        return json.load(r)


def _index(prices):
    main, promo = {}, {}
    for p in prices:
        ext, mp = p.get("extNumber") or "", p.get("marketPrice")
        if not ext or not mp:
            continue
        num = ext.split("/")[0].lstrip("0")
        sub = p.get("subTypeName") or "Normal"
        if ext.endswith("/special"):
            promo.setdefault((p["set"], (p.get("promoCode") or "").upper(), num), {})[sub] = float(mp)
        else:
            main.setdefault((p["set"], num), {})[sub] = float(mp)
    return main, promo


def promo_code(rarity):
    m = re.search(r"\((\w+)\)", rarity)
    if m:
        return m.group(1).upper()
    for k, v in PROMO_CODES.items():
        if k in rarity:
            return v
    return None


def refresh(watchlist, prices=None):
    """Update market/target in place. Returns how many cards changed price."""
    try:
        prices = prices if prices is not None else _load()
    except Exception as e:
        print(f"price refresh failed, keeping old values: {e}", file=sys.stderr)
        return 0
    main, promo = _index(prices)
    changed = 0
    today = date.today().isoformat()
    for c in watchlist:
        new = card_price(c, main, promo)
        if new:
            c["checked_on"] = today          # the date this card's market price was last confirmed
        if new and new != c.get("market"):
            c["prev_market"] = c.get("market")
            c["market"] = round(new, 2)
            c["target"] = round(new * 0.85, 2)
            c["priced_on"] = date.today().isoformat()
            changed += 1
    return changed


def card_price(c, main, promo):
    """Today's TCGplayer market price for one watchlist card, or None."""
    head = c["set"].split(" - ")[0]
    if not head.isdigit() or not c.get("number"):
        return None
    s, num = int(head), c["number"].lstrip("0")
    if c["rarity"].startswith("Promo"):
        pr = promo.get((s, promo_code(c["rarity"]), num), {})
        return max(pr.values()) if pr else None
    pr = main.get((s, num), {})
    return pr.get("Holofoil") or pr.get("foil") or pr.get("Normal")


def main():
    """Rule 4: refresh every card's market price once a day, whether or not the eBay scan runs."""
    import json
    from pathlib import Path
    path = Path(__file__).resolve().parent.parent / "data" / "watchlist.json"
    watchlist = json.loads(path.read_text())
    changed = refresh(watchlist)
    path.write_text(json.dumps(watchlist, indent=1, ensure_ascii=False))
    print(f"market prices refreshed: {changed} of {len(watchlist)} cards changed")


if __name__ == "__main__":
    main()
