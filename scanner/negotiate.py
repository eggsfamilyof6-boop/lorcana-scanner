"""The Negotiation List: plan step 5 (rules 20-23 of Lorcana_Buying_Plan.pdf).

A card goes on the list when its seller sends Steven an offer or drops the price. Claude reads those
from My eBay > Offers and the price-drop emails (in Steven's Chrome, on request), then records each one:

    python -m scanner.negotiate ITEM_ID NEW_PRICE [--ship 5.63 | --ship-unknown]

It looks the listing up on the Master List (market price and which photos it already shows), applies
the four-case table and writes the one standard message. Nothing is sent: Steven picks (rule 25).
"""
import argparse
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .master import load
from .queue import PHOTOS, negotiate

ROOT = Path(__file__).resolve().parent.parent
NEG = ROOT / "data" / "negotiation.json"
PHOENIX = ZoneInfo("America/Phoenix")


def record(entries, row, item_id, price, ship, ship_known, now, source="offer"):
    g = row.get("grade") or {}
    missing = [p for p in PHOTOS if p not in set(g.get("have_photos", []))] if g else PHOTOS
    r = dict(card=row["card"], id=item_id, market=row["market"], price=price, ship=ship,
             ship_known=ship_known, missing_photos=missing)
    out = negotiate(r)
    entries[item_id] = dict(r, **out, url=row["url"], seller=row["seller"], source=source,
                            chance=g.get("chance_psa9"), when=now.isoformat())
    return entries[item_id]


def write_report(entries, now):
    md = [f"# Negotiation List - {now:%a %b %-d, %Y %-I:%M %p} AZ",
          "Sellers who sent an offer or dropped the price. Target: 90% of market, all-in "
          "(price + shipping + 9% tax). Nothing is sent until Steven says which ones.", ""]
    for e in sorted(entries.values(), key=lambda e: (not e["under"], e["pct"])):
        chance = f", {round(e['chance'] * 100)}% chance of a 9 or 10" if e.get("chance") is not None else ""
        md.append(f"- **{e['card']}** - now ${e['price']:,.2f} + ${e['ship']:,.2f} = ${e['all_in']:,.2f} all-in, "
                  f"{round(e['pct'] * 100)}% of ${e['market']:,.2f}{chance}. {e['case']}")
        md.append(f"  {e['seller']} - {e['url']}")
        if e["message"]:
            md.append(f"  Message: \"{e['message']}\"")
    (ROOT / "reports" / "negotiation_latest.md").write_text("\n".join(md) + "\n")
    return "\n".join(md)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("item_id")
    ap.add_argument("price", type=float, help="the seller's offer or new price")
    ap.add_argument("--ship", type=float)
    ap.add_argument("--ship-unknown", action="store_true")
    ap.add_argument("--source", default="offer", choices=["offer", "price drop"])
    a = ap.parse_args(argv)
    master = load()
    row = master.get(a.item_id)
    if not row:
        raise SystemExit(f"{a.item_id} isn't on the Master List")
    now = datetime.now(PHOENIX)
    entries = json.loads(NEG.read_text()) if NEG.exists() else {}
    ship = a.ship if a.ship is not None else (0.0 if a.ship_unknown else row["ship"])
    record(entries, row, a.item_id, a.price, ship, not a.ship_unknown and row.get("ship_known", True)
           if a.ship is None else True, now, a.source)
    NEG.write_text(json.dumps(entries, indent=1))
    print(write_report(entries, now))


if __name__ == "__main__":
    main()
