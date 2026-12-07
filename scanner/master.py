"""The Master List: plan steps 2 and 3 (rules 5-16 of Lorcana_Buying_Plan.pdf).

Every raw, single-card, Buy It Now listing of a character on the card list, from a US seller with
95%+ feedback and 5+ ratings, goes on the list. Price never removes a card (rule 11) and nothing is
cut (rule 15): ranking decides the order.

data/master.json keeps every live listing between scans, so each one is graded once (rule 16):

    {"<item id>": {"card": ..., "price": ..., "ship": ..., "images": [...], "first_seen": ...,
                   "last_seen": ..., "grade": {...} or absent, "needs_grade": true/false}}

Claude grades the photos of every listing with needs_grade (reports/to_grade.json) and writes
data/grades.json, then runs  python -m scanner.master --apply-grades

    {"<item id>": {"chance_psa9": 0.85,             # 0-1, chance of a PSA 9 or 10 (rule 13)
                   "have_photos": ["front", ...],   # which of the 10 photos the listing shows (rule 14)
                   "needs_photos": false,           # photos too poor to judge (rule 15)
                   "flaws": "...", "fake": false, "notes": "..."}}

A grade is kept until the seller changes the price or the photos; then the listing is graded again.
"""
import argparse
import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .deals import seller_ok
from .queue import PHOTOS, all_in

ROOT = Path(__file__).resolve().parent.parent
DATA, REPORTS = ROOT / "data", ROOT / "reports"
MASTER = DATA / "master.json"
PHOENIX = ZoneInfo("America/Phoenix")
TOP_CHANCE = 0.75      # rule 15: a 75%+ chance of a 9 or 10 goes to the top
GRADE_PER_DAY = 60     # photos downloaded for the morning grading pass; the rest are graded on later days


def load():
    return json.loads(MASTER.read_text()) if MASTER.exists() else {}


def save(master):
    MASTER.write_text(json.dumps(master, indent=1, ensure_ascii=False))


def photo_sig(images):
    return hashlib.sha1("|".join(sorted(images or [])).encode()).hexdigest()[:12]


def eligible(s, card, kind):
    """Rules 1 and 6-10. Price is never checked here (rule 11)."""
    return (kind == "raw"                                   # rule 6 raw only; rule 9 lots are their own kind
            and card.get("type", "Character") == "Character"    # rule 1 characters only
            and s["bin"] and s["price"] is not None         # Buy It Now listings: the ones sellers discount
            and seller_ok(s))                               # rule 10


def update(master, matched, now, full=False, still_live=None):
    """Add or refresh every eligible listing. On a full scan (every card searched), listings that
    weren't found are checked with still_live(id) and dropped if they sold or ended (rule 16)."""
    stamp = now.isoformat()
    found = set()
    for s, card, kind in matched:
        if not eligible(s, card, kind):
            continue
        found.add(s["id"])
        row = master.get(s["id"]) or dict(first_seen=stamp)
        row.update(card=card["card"], set=card["set"], rarity=card["rarity"], number=card.get("number"),
                   classic=bool(card.get("classic")), market=card.get("market"), psa9=card.get("psa9"),
                   psa10=card.get("psa10"), title=s["title"], url=s["url"], seller=s["seller"],
                   fb_pct=s["fb_pct"], fb_score=s["fb_score"], price=s["price"], ship=s["ship"],
                   ship_known=s["ship_known"], offers_on=s["offers"], last_seen=stamp)
        sig = photo_sig(s["images"])        # search results show the seller's photo set; a change = new photos
        if row.get("sig") != sig:
            row.update(sig=sig, images=s["images"], full_photos=False)
        g = row.get("grade")
        row["needs_grade"] = (not g or g.get("price") != row["price"] or g.get("sig") != row["sig"])
        master[s["id"]] = row
    dropped = []
    if full:
        for iid in [i for i in master if i not in found]:
            if still_live is None or not still_live(iid):
                dropped.append(master.pop(iid)["card"])
    return found, dropped


def apply_grades(master, grades, now):
    """Store each new grade with the price and photos it was given for (rule 16)."""
    n = 0
    for iid, g in grades.items():
        row = master.get(iid)
        if not row:
            continue
        row["grade"] = dict(g, price=row["price"], sig=row["sig"], graded_at=now.isoformat())
        row["needs_grade"] = False
        n += 1
    return n


def view(iid, row, now):
    """One listing with everything the ranking and the report need."""
    g = row.get("grade") or {}
    graded = bool(g) and not row.get("needs_grade")
    total = all_in(row["price"], row["ship"])
    market = row.get("market") or 0
    graded_value = row.get("psa10") or row.get("psa9") or 0
    have = set(g.get("have_photos", []))
    first = datetime.fromisoformat(row["first_seen"])
    return dict(id=iid, card=row["card"], set=row["set"], rarity=row["rarity"], classic=row["classic"],
                url=row["url"], seller=row["seller"], fb_pct=row["fb_pct"], fb_score=row["fb_score"],
                price=row["price"], ship=row["ship"], ship_known=row["ship_known"], offers_on=row["offers_on"],
                market=market, psa9=row.get("psa9"), psa10=row.get("psa10"), all_in=total,
                pct=round(total / market, 3) if market else None,
                gap=round(graded_value / market, 2) if market and graded_value else None,
                graded=graded, chance=g.get("chance_psa9") if graded else None,
                needs_photos=bool(g.get("needs_photos")) if graded else False,
                fake=bool(g.get("fake")) if graded else False,
                missing_photos=[p for p in PHOTOS if p not in have] if graded else PHOTOS,
                flaws=g.get("flaws", "") if graded else "", notes=g.get("notes", "") if graded else "",
                new=now - first < timedelta(hours=24))


def rank_key(v):
    """Rule 15, in the plan's order: chance of a 9 or 10 (75%+ on top), photo quality, classic
    character, the gap between raw and graded price, asking price vs market. Listings still waiting
    for their photo grade come after the graded ones; signs of a fake go last."""
    if v["fake"]:
        tier = 4
    elif not v["graded"]:
        tier = 3
    elif v["chance"] is not None and v["chance"] >= TOP_CHANCE and not v["needs_photos"]:
        tier = 0
    elif not v["needs_photos"]:
        tier = 1
    else:
        tier = 2
    return (tier, -(v["chance"] or 0), 0 if v["classic"] else 1, -(v["gap"] or 0), v["pct"] or 9)


def ranked(master, now):
    return sorted((view(i, r, now) for i, r in master.items()), key=rank_key)


def write_reports(master, now, photo_ids=None, scan_note=""):
    REPORTS.mkdir(exist_ok=True)
    rows = ranked(master, now)
    waiting = [v["id"] for v in rows if master[v["id"]].get("needs_grade")]
    today = waiting if photo_ids is None else [i for i in photo_ids if i in master]
    to_grade = [dict(id=i, card=master[i]["card"], url=master[i]["url"], images=master[i]["images"],
                     price=master[i]["price"], ship=master[i]["ship"], ship_known=master[i]["ship_known"])
                for i in today]
    md = [f"# Master List - {now:%a %b %-d, %Y %-I:%M %p} AZ",
          f"{len(rows)} listings, {sum(v['new'] for v in rows)} NEW, {len(waiting)} waiting for a photo grade "
          f"({len(to_grade)} in today's grading batch). "
          f"Nothing is cut; ranked by chance of a 9 or 10, photos, classic character, graded gap, price.",
          scan_note, ""]
    labels = {0: "Top: 75%+ chance of a PSA 9 or 10", 1: "Graded, under 75%",
              2: "Needs photos (too poor to judge)", 3: "Waiting for a photo grade", 4: "Possible fake"}
    tier_now = None
    for n, v in enumerate(rows, 1):
        t = rank_key(v)[0]
        if t != tier_now:
            md += ["", f"## {labels[t]}"]
            tier_now = t
        chance = f"{round(v['chance'] * 100)}% chance of a 9 or 10" if v["chance"] is not None else "not graded yet"
        pct = f"{round(v['pct'] * 100)}% of ${v['market']:,.2f} market" if v["pct"] else "no market price"
        gap = f", graded {v['gap']}x raw" if v["gap"] else ""
        md.append(f"{n}. {'NEW ' if v['new'] else ''}**{v['card']}** ({v['set']}{', classic' if v['classic'] else ''})"
                  f" - {chance} - ${v['all_in']:,.2f} all-in, {pct}{gap}"
                  f"{'' if v['ship_known'] else ' (shipping unknown)'}")
        if v["flaws"]:
            md.append(f"   Photos: {v['flaws']}")
        md.append(f"   {v['seller']} ({v['fb_pct']}%, {v['fb_score']}){', takes offers' if v['offers_on'] else ''} - {v['url']}")
    (REPORTS / "master_latest.md").write_text("\n".join(md) + "\n")
    (REPORTS / "master_latest.json").write_text(json.dumps(dict(time=now.isoformat(), rows=rows), indent=1))
    if photo_ids is not None:   # a scan picked today's grading batch (its photos go to the photos branch)
        (REPORTS / "to_grade.json").write_text(json.dumps(dict(time=now.isoformat(), listings=to_grade), indent=1))
    return rows, to_grade


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply-grades", action="store_true", help="read data/grades.json into the Master List")
    a = ap.parse_args(argv)
    now = datetime.now(PHOENIX)
    master = load()
    note = ""
    if a.apply_grades:
        n = apply_grades(master, json.loads((DATA / "grades.json").read_text()), now)
        save(master)
        note = f"{n} listings graded this run."
    rows, _ = write_reports(master, now, scan_note=note)
    print((REPORTS / "master_latest.md").read_text())


if __name__ == "__main__":
    main()
