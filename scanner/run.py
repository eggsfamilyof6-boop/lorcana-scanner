"""Run one scan: search eBay, match to the watchlist, find deals, save photos and a report.

Usage:
  python -m scanner.run                 # normal scan (broad searches)
  python -m scanner.run --full          # also one search per watchlist card (run once a day)
  python -m scanner.run --seller NAME   # everything one seller has listed for Lorcana
"""
import argparse
import json
import os
import shutil
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .deals import bundles, classify, classify_lot, fake_flags, score, seller_board, summarize
from .prices import refresh
from .queue import QUEUE, build_queue, offer_message
from .ebay import Ebay
from .match import Matcher, listing_kind

ROOT = Path(__file__).resolve().parent.parent
DATA, REPORTS = ROOT / "data", ROOT / "reports"
PHOENIX = ZoneInfo("America/Phoenix")

BROAD_QUERIES = [
    "lorcana enchanted", "lorcana iconic", "lorcana psa", "lorcana promo", "lorcana challenge",
    "lorcana d23", "lorcana cruise", "lorcana lot", "lorcana binder", "lorcana collection",
    "disney lorcana foil", "disney card enchanted", "lorcana holo", "lorcana alt art",
]
US_FILTERS = ["itemLocationCountry:US", "deliveryCountry:US"]


def card_queries(watchlist):
    for c in watchlist:
        name, _, version = c["card"].partition(" - ")
        yield f'lorcana {name} {version}'.strip()


def collect(ebay, queries, per_query):
    seen = {}
    for q in queries:
        try:
            for item in ebay.search(q, max_items=per_query, filters=US_FILTERS):
                seen.setdefault(item["itemId"], item)
        except Exception as e:  # one bad query shouldn't stop the scan
            print(f"search failed for {q!r}: {e}", file=sys.stderr)
    return list(seen.values())


def find_deals(items, watchlist, now=None):
    m = Matcher(watchlist)
    matched, deals = [], []
    for it in items:
        s = summarize(it, now)
        kind = listing_kind(s["title"])
        if kind.startswith("skip") or kind in ("other-grader", "psa-other"):
            continue
        if kind == "lot":
            deals += classify_lot(s, m.match_all(s["title"]))
            continue
        card, _ = m.match(s["title"])
        if not card:
            continue
        matched.append((s, card, kind))
        deals += classify(s, card, kind)
    return matched, deals


def save_photos(rows, limit=25, per_listing=6, clear=True):
    """rows: deals (with 'listing') or queue rows (with 'id' and 'images')."""
    photo_dir = REPORTS / "photos"
    if clear:
        shutil.rmtree(photo_dir, ignore_errors=True)
    photo_dir.mkdir(parents=True, exist_ok=True)
    for d in rows[:limit]:
        s = d.get("listing", d)
        paths = []
        for i, url in enumerate(s["images"][:per_listing]):
            # ask eBay for a large version of the photo
            big = url.replace("s-l225", "s-l1600").replace("s-l140", "s-l1600").replace("s-l500", "s-l1600")
            p = photo_dir / s["id"].replace("|", "_") / f"{i + 1}.jpg"
            p.parent.mkdir(parents=True, exist_ok=True)
            try:
                with urllib.request.urlopen(big, timeout=30) as r, open(p, "wb") as f:
                    f.write(r.read())
                paths.append(str(p.relative_to(ROOT)))
            except Exception as e:
                print(f"photo failed {url}: {e}", file=sys.stderr)
        d["photos"] = paths


LABELS = {"steal": "Possible steal", "auction": "Quiet auction", "condition": "Cheap - check condition",
          "haggle": "Make an offer", "lot": "Lot worth more than its price"}


def fmt(d):
    s = d["listing"]
    when = ""
    if s["ends"]:
        end = datetime.fromisoformat(s["ends"].replace("Z", "+00:00")).astimezone(PHOENIX)
        when = f", ends {end:%a %b %-d %-I:%M %p} AZ"
    why = [t for t in d.get("growth", []) if t != "Older set"]
    line = (f"- **{d['card']}** ({d['set']}, {d['rarity']}{'; ' + ', '.join(why) if why else ''}) - "
            f"{d['kind'].upper()} ${d['total']:,.2f} total vs ${d['value']:,.2f} value ({d['note']}{when})")
    if d["kind"] == "raw" and d.get("psa9"):
        line += f" - PSA 9 ${d['psa9']:,.0f}" + (" covers it" if d["psa9"] >= d["total"] else "")
    if d.get("offer"):
        line += f" - suggested offer ${d['offer']}"
    if d.get("max_bid"):
        line += f" - max bid ${d['max_bid']}"
    line += f"\n  Seller {s['seller']} ({s['fb_pct']}%, {s['fb_score']}) - {s['url']}"
    if d.get("fake_flags"):
        line += f"\n  Watch out: {'; '.join(d['fake_flags'])}"
    if d.get("photos"):
        line += f"\n  Photos: {', '.join(d['photos'])}"
    return line


def write_queue(queue, eligible):
    """The photo-check list for the Morning brief: Steven's main buying rule."""
    now = datetime.now(PHOENIX)
    md = [f"# Photo check queue - {now:%a %b %-d, %Y %-I:%M %p} AZ",
          f"{eligible} raw watchlist listings fit the price band; {len(queue)} queued for a photo check "
          f"(rule: ~95% PSA 9 from the photos, all-in at or under {round(QUEUE['target_pct'] * 100)}% of market).\n"]
    for r in queue:
        tag = "BUY if photos pass" if r["action"] == "buy" else f"OFFER ${r['offer']} if photos pass"
        md.append(f"- **{r['card']}** ({r['set']}, {r['rarity']}{'; ' + ', '.join(r['growth']) if r['growth'] else ''})")
        md.append(f"  {tag}. Asking ${r['price']:,.2f} + ${r['ship']:,.2f} ship{'' if r['ship_known'] else ' (shipping unknown)'}"
                  f" = ${r['all_in']:,.2f} all-in = {round(r['pct'] * 100)}% of market ${r['market']:,.2f}."
                  f" PSA 9 ${r['psa9'] or 0:,.0f}, PSA 10 ${r['psa10'] or 0:,.0f}.")
        offers = ""
        if r["action"] == "offer":
            offers = ", takes offers" if r["offers_on"] else ", no Best Offer (message the seller)"
        md.append(f"  Seller {r['seller']} ({r['fb_pct']}%, {r['fb_score']}), listed {r['days_listed']} days"
                  + offers + (", NEW" if r["new"] else ""))
        md.append(f"  {r['url']}")
        if r.get("photos"):
            md.append(f"  Photos: {', '.join(r['photos'])}")
        if r["action"] == "offer":
            md.append(f"  Message: \"{offer_message(r)}\"")
    if not queue:
        md.append("Nothing new to photo-check this scan.")
    seen_path = DATA / "seen.json"
    seen = json.loads(seen_path.read_text()) if seen_path.exists() else {}
    for r in queue:
        seen.setdefault(r["id"], now.isoformat())
    cutoff = now.timestamp() - 60 * 86400
    seen = {k: v for k, v in seen.items() if datetime.fromisoformat(v).timestamp() >= cutoff}
    seen_path.write_text(json.dumps(seen, indent=0))
    (REPORTS / "queue_latest.md").write_text("\n".join(md) + "\n")
    (REPORTS / "queue_latest.json").write_text(json.dumps(dict(time=now.isoformat(), eligible=eligible,
                                                               queue=queue), indent=1))


def write_report(deals, bundle_list, items_scanned, calls, mode, sellers=(), movers=()):
    REPORTS.mkdir(exist_ok=True)
    now = datetime.now(PHOENIX)
    seen_path = DATA / "seen.json"
    seen = json.loads(seen_path.read_text()) if seen_path.exists() else {}
    for d in deals:
        d["new"] = d["listing"]["id"] not in seen
        seen.setdefault(d["listing"]["id"], now.isoformat())
    seen_path.write_text(json.dumps(seen, indent=0))

    md = [f"# Lorcana deals - {now:%a %b %-d, %Y %-I:%M %p} AZ",
          f"Scanned {items_scanned} listings ({mode} scan, {calls} eBay calls). {len(deals)} deals.\n"]
    if deals:
        md.append("## Top 5")
        md += [f"{i + 1}. (score {d['score']}) " + ("NEW " if d["new"] else "") + fmt(d)[2:] for i, d in enumerate(deals[:5])]
        md.append("")
    for t in ["steal", "auction", "condition", "lot", "haggle"]:
        group = [d for d in deals if d["type"] == t]
        if group:
            md.append(f"## {LABELS[t]} ({len(group)})")
            md += [fmt(d).replace("- ", "- NEW ", 1) if d["new"] else fmt(d) for d in group]
            md.append("")
    if bundle_list:
        md.append(f"## Bundle offers ({len(bundle_list)})")
        for b in bundle_list:
            md.append(f"- Seller {b['seller']}: {b['count']} watchlist cards, asking ${b['total']:,.2f}, "
                      f"worth ~${b['worth']:,.2f}. Suggested bundle offer ${b['offer']}")
            md += [f"  - {c['card']} ${c['price']:,.2f} {c['url']}" for c in b["cards"]]
    if sellers:
        md.append(f"## Sellers worth knowing ({len(sellers)})")
        md.append("Sellers with 3+ of your watchlist cards listed right now - relationship candidates.")
        for b in sellers[:15]:
            vm = f"{round(b['vs_market'] * 100)}% of market" if b["vs_market"] else "n/a"
            md.append(f"- {b['seller']} ({b['fb_pct']}%, {b['fb_score']} feedback): {len(b['cards'])} watchlist cards "
                      f"({b['classic']} classic), {b['listings']} listings, {b['offers']} take offers, asking {vm}")
        md.append("")
    if movers:
        md.append(f"## Price moves of 20%+ since last refresh ({len(movers)})")
        md += [f"- {c['card']} ({c['rarity']}): ${c['prev_market']:,.2f} -> ${c['market']:,.2f}" for c in movers]
        md.append("")
    if not deals and not bundle_list:
        md.append("No deals this scan.")
    (REPORTS / "deals_latest.md").write_text("\n".join(md) + "\n")
    slim = [{k: v for k, v in d.items() if k != "listing"} | {"listing": d["listing"]} for d in deals]
    (REPORTS / "deals_latest.json").write_text(json.dumps(
        dict(time=now.isoformat(), mode=mode, scanned=items_scanned, deals=slim, bundles=bundle_list),
        indent=1, default=str))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--seller")
    ap.add_argument("--per-query", type=int, default=600)
    a = ap.parse_args(argv)
    if not (os.environ.get("EBAY_CLIENT_ID") and os.environ.get("EBAY_CLIENT_SECRET")):
        print("eBay keys not set yet (EBAY_CLIENT_ID / EBAY_CLIENT_SECRET) - skipping scan.")
        return
    watchlist = json.loads((DATA / "watchlist.json").read_text())
    changed = refresh(watchlist)
    (DATA / "watchlist.json").write_text(json.dumps(watchlist, indent=1, ensure_ascii=False))
    print(f"prices refreshed: {changed} cards changed")
    ebay = Ebay()
    if a.seller:
        items, mode = [], f"seller {a.seller}"
        for q in ["lorcana", "disney card"]:
            items += list(ebay.search(q, max_items=1000, filters=[f"sellers:{{{a.seller}}}"]))
        items = list({i["itemId"]: i for i in items}.values())
    else:
        queries = list(BROAD_QUERIES)
        mode = "broad"
        if a.full:
            queries += list(card_queries(watchlist))
            mode = "full"
        items = collect(ebay, queries, a.per_query if not a.full else 200)
    matched, deals = find_deals(items, watchlist)
    copies = {}
    for s, card, kind in matched:
        if kind == "raw":
            copies[(s["seller"], card["card"])] = copies.get((s["seller"], card["card"]), 0) + 1
    for d in deals:
        d["fake_flags"] = fake_flags(d, copies)
        d["score"] = score(d)
    deals.sort(key=lambda d: -d["score"])
    seen_path = DATA / "seen.json"
    seen = json.loads(seen_path.read_text()) if seen_path.exists() else {}
    if mode != "broad":
        # the photo-check queue is built on the 4:17 AM full scan (and seller tests) so the Morning brief
        # grades every new listing once; quick daytime scans leave it alone
        queue, eligible = build_queue(matched, seen)
        save_photos(queue, limit=QUEUE["size"])
        save_photos(deals, limit=10, per_listing=4, clear=False)
        write_queue(queue, eligible)
    movers = [c for c in watchlist if c.get("prev_market") and c.get("market")
              and abs(c["market"] / c["prev_market"] - 1) >= 0.20]
    write_report(deals, bundles(matched), len(items), ebay.calls, mode, seller_board(matched), movers)
    print((REPORTS / "deals_latest.md").read_text())
    if a.seller:
        # also list every watchlist card this seller has, deal or not
        lines = [f"\n## Everything from {a.seller} on your watchlist ({len(matched)})"]
        for s, card, kind in sorted(matched, key=lambda x: x[1]["card"]):
            v = card.get("psa10") if kind == "psa10" else card.get("psa9") if kind == "psa9" else card.get("market")
            total = (s["price"] or 0) + s["ship"]
            lines.append(f"- {card['card']} [{kind}] ${total:,.2f} vs value ${v or 0:,.2f}"
                         f"{' (offers)' if s['offers'] else ''} - {s['url']}")
        with open(REPORTS / "deals_latest.md", "a") as f:
            f.write("\n".join(lines) + "\n")
        print("\n".join(lines))


if __name__ == "__main__":
    main()
