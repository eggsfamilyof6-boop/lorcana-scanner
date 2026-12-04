"""Grade report for one listing Steven sends in chat.

Claude grades the photos (corners, edges, surface, centering measured with scanner/centering.py) and
decides the PSA odds; this turns those odds plus the listing price into Steven's numbers:
what each grade would be worth, the expected value, the most he should pay, and the offer.

  python -m scanner.report --card "Hades - Looking for a Deal" --number 242 \\
      --price 1000 --ship 0 --p10 0.50 --p9 0.35 \\
      --front "55/45 L/R" --back "50/50 L/R, 52/48 T/B" \\
      --item 147651533328 --seller jessbrrr --notes "8 clean corners; surface unseen (no angled light)"

Odds: --p10 is the chance of a PSA 10, --p9 of exactly a 9; the rest is "8 or lower".
Steven cleans and presses cards (no recoloring, no trimming). Split the flaws into --fixable (dirt, haze,
fingerprints, curl/warp, small dents, a light bend) and --not-fixable (whitening, chips, sharp creases,
off-centering), and give --fix-p10/--fix-p9: the odds after cleaning and pressing. The max price stays on
the as-is odds; the after-fix numbers show the upside.
Prices come from data/watchlist.json (TCGplayer market, eBay raw, PSA 9, PSA 10); override any with
--market/--psa9/--psa10/--psa8. A PSA 8 price, when not given, is estimated (see PSA8_OF_RAW).

Every report is appended to data/grade_log.csv, so when PSA grades come back we can score the odds.
"""
import argparse
import csv
import json
import sys
from datetime import date
from pathlib import Path

from .queue import QUEUE, all_in, offer_for

ROOT = Path(__file__).resolve().parent.parent
LOG = ROOT / "data" / "grade_log.csv"
PSA8_OF_RAW = 0.70        # rough: a PSA 8 usually sells for well under a raw Near Mint copy


def find_card(name, number=None, set_no=None):
    cards = json.loads((ROOT / "data" / "watchlist.json").read_text())
    hits = [c for c in cards if name.lower() in c["card"].lower()
            and (number is None or c.get("number", "").lstrip("0") == str(number).lstrip("0"))
            and (set_no is None or c["set"].split(" - ")[0] == str(set_no))]
    if len(hits) > 1:   # prefer the rarer printing if the name is shared
        order = ["Iconic", "Illustrious", "Enchanted"]
        hits.sort(key=lambda c: next((i for i, r in enumerate(order) if c["rarity"].startswith(r)), 9))
    return hits[0] if hits else None


def money(x):
    return f"${x:,.0f}" if abs(x) >= 100 else f"${x:,.2f}"


def report(a):
    card = find_card(a.card, a.number, a.set) or {}
    market = a.market or card.get("market")
    raw = card.get("raw_ebay") or market
    psa9, psa10 = a.psa9 or card.get("psa9"), a.psa10 or card.get("psa10")
    if not (market and psa9 and psa10):
        sys.exit(f"missing prices for {a.card}: give --market, --psa9 and --psa10")
    psa8 = a.psa8 or round(min(raw * PSA8_OF_RAW, psa9 * 0.85), 2)
    p10, p9 = a.p10, a.p9
    p8 = max(0.0, 1 - p10 - p9)
    if p10 + p9 > 1.0001:
        sys.exit("--p10 + --p9 can't be over 1")
    fix = a.fix_p10 is not None and a.fix_p9 is not None
    if fix and a.fix_p10 + a.fix_p9 > 1.0001:
        sys.exit("--fix-p10 + --fix-p9 can't be over 1")

    tax, grading = QUEUE["tax_rate"], QUEUE["grading_cost"]
    cost = all_in(a.price, a.ship)                  # what Steven pays, tax included
    cost_graded = cost + grading
    ev = p10 * psa10 + p9 * psa9 + p8 * psa8       # expected value once graded
    breakeven_price = (ev - grading) / (1 + tax) - a.ship      # item price where EV = cost
    rule_price = offer_for(market, a.ship)          # his 90%-of-market rule
    max_offer = max(0, int(min(breakeven_price, rule_price)))

    if a.price <= max_offer:
        verdict = "BUY at the listed price"
    elif max_offer >= a.price * 0.70:
        verdict = f"OFFER {money(max_offer)}"
    else:
        verdict = "PASS (the numbers don't work even with a big offer)"

    name = f"{card.get('card', a.card)} ({card.get('rarity', '?')}, {card.get('set', '?').split(' - ')[-1]})"
    gem = card.get("gem_rate")
    lines = [
        f"**{name}**",
        f"Listed {money(a.price)}" + (f" + {money(a.ship)} ship" if a.ship else " shipped")
        + f" = **{money(cost)} all-in** with tax.",
        "",
        f"**PSA 9 or better: {p10 + p9:.0%}** (10: {p10:.0%} · exactly 9: {p9:.0%} · 8 or lower: {p8:.0%})"
        + (f"  (this card grades a 10 about {gem:.0%} of the time overall)" if gem else ""),
    ]
    if a.front or a.back:
        lines.append("**Centering:** " + "; ".join(x for x in (
            f"front {a.front}" if a.front else "", f"back {a.back}" if a.back else "") if x))
    if a.notes:
        lines.append(f"**Condition:** {a.notes}")
    if a.fixable:
        lines.append(f"**Fixable (clean/press):** {a.fixable}")
    if a.not_fixable:
        lines.append(f"**Not fixable:** {a.not_fixable}")
    if fix:
        f8 = max(0.0, 1 - a.fix_p10 - a.fix_p9)
        lines.append(f"**After you clean & press it: 9 or better {a.fix_p10 + a.fix_p9:.0%}**"
                     f" (10: {a.fix_p10:.0%} · exactly 9: {a.fix_p9:.0%} · 8 or lower: {f8:.0%})")
    lines += [
        "",
        f"**What it's worth:** raw {money(raw)} · PSA 8 ~{money(psa8)} · PSA 9 {money(psa9)} · PSA 10 {money(psa10)}",
        f"**If you buy at {money(a.price)} and grade it** ({money(cost_graded)} with ${grading} grading):",
        f"- PSA 10: {'+' if psa10 - cost_graded >= 0 else '-'}{money(abs(psa10 - cost_graded))}",
        f"- PSA 9: {'+' if psa9 - cost_graded >= 0 else '-'}{money(abs(psa9 - cost_graded))}",
        f"- PSA 8 or lower: {'+' if psa8 - cost_graded >= 0 else '-'}{money(abs(psa8 - cost_graded))}",
        f"- Expected: {'+' if ev - cost_graded >= 0 else '-'}{money(abs(ev - cost_graded))}",
        "",
        f"**Most to pay:** {money(max_offer)} item price"
        + f" (your 90% rule: {money(rule_price)}; break-even on these odds: {money(max(0, breakeven_price))})",
        f"**Call: {verdict}**",
    ]
    if a.price > max_offer and max_offer > 0:
        at = all_in(max_offer, a.ship) + grading
        ev_at = ev - at
        lines.append(f"At {money(max_offer)} the expected result is {'+' if ev_at >= 0 else '-'}{money(abs(ev_at))}; "
                     f"a 9 would {'gain' if psa9 >= at else 'lose'} {money(abs(psa9 - at))}.")
    if fix:
        f8 = max(0.0, 1 - a.fix_p10 - a.fix_p9)
        ev_fix = a.fix_p10 * psa10 + a.fix_p9 * psa9 + f8 * psa8
        be_fix = (ev_fix - grading) / (1 + tax) - a.ship
        lines.append(f"**If you clean & press it:** expected {'+' if ev_fix - cost_graded >= 0 else '-'}"
                     f"{money(abs(ev_fix - cost_graded))} at the listed price; break-even rises to "
                     f"{money(max(0, be_fix))}. The upside if the fix works, not counted in the max price.")
    text = "\n".join(lines)

    if not a.no_log:
        new = not LOG.exists()
        with LOG.open("a", newline="") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["date", "item", "seller", "card", "price", "ship", "p10", "p9", "p8",
                            "front", "back", "max_offer", "call", "bought", "psa_grade", "fix_p10", "fix_p9"])
            w.writerow([date.today().isoformat(), a.item or "", a.seller or "", name, a.price, a.ship,
                        p10, p9, round(p8, 2), a.front or "", a.back or "", max_offer, verdict, "", "",
                        a.fix_p10 if fix else "", a.fix_p9 if fix else ""])
    return text


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--card", required=True)
    ap.add_argument("--number"); ap.add_argument("--set")
    ap.add_argument("--price", type=float, required=True)
    ap.add_argument("--ship", type=float, default=0)
    ap.add_argument("--p10", type=float, required=True)
    ap.add_argument("--p9", type=float, required=True)
    ap.add_argument("--front"); ap.add_argument("--back"); ap.add_argument("--notes")
    ap.add_argument("--fixable"); ap.add_argument("--not-fixable")
    ap.add_argument("--fix-p10", type=float); ap.add_argument("--fix-p9", type=float)
    ap.add_argument("--item"); ap.add_argument("--seller")
    ap.add_argument("--market", type=float); ap.add_argument("--psa8", type=float)
    ap.add_argument("--psa9", type=float); ap.add_argument("--psa10", type=float)
    ap.add_argument("--no-log", action="store_true")
    print(report(ap.parse_args(argv)))


if __name__ == "__main__":
    main()
