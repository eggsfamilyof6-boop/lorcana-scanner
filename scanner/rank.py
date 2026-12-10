"""Step 4: score and rank every live listing, then write the ranked Excel file.

python -m scanner.rank
Outputs: reports/Lorcana_Ranked_Listings.xlsx, reports/ranked_latest.md, reports/dashboard/*.json
Points per factor come from the Ranking tab of data/Lorcana_Master_Cards.xlsx.
"""
import json
from datetime import datetime, timezone

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from .cards import ROOT, load_cards, load_points
from .find import LISTINGS

REPORTS = ROOT / "reports"
XLSX = REPORTS / "Lorcana_Ranked_Listings.xlsx"
MD = REPORTS / "ranked_latest.md"
DASH = REPORTS / "dashboard"


def clamp(x):
    return max(0.0, min(1.0, x))


TOO_CHEAP = 0.40  # Buy It Now under 40% of raw market is checked by hand, not trusted


def too_cheap(row, card):
    total = row.get("total") or 0
    auction = "auction" in (row.get("format") or "").lower() and "buy it now" not in (row.get("format") or "").lower()
    return bool(card.get("raw") and total and total < TOO_CHEAP * card["raw"])  and not auction or \
        bool(auction and card.get("raw") and total and total < TOO_CHEAP * card["raw"])


def precheck_flag(r):
    p = r.get("precheck") or {}
    st = p.get("status")
    if st == "fail":
        return "Photo check: " + "; ".join(p.get("reasons", []))[:120]
    if st == "needs_photos":
        return ""
    if st == "pass":
        return ""
    return "Not graded yet"


def score(row, card, pts):
    """Return (score 0-100, parts) for one listing."""
    g = row.get("grade") or row.get("auto_grade") or {}
    total = row.get("total") or 0
    parts = {
        "Chance of PSA 9 or 10": pts["Chance of PSA 9 or 10"] * (g.get("chance_9_plus") or 0),
        "Chance of PSA 10": pts["Chance of PSA 10"] * (g.get("chance_10") or 0),
        "PSA 10 value vs price": pts["PSA 10 value vs price"] * (clamp(((card.get("psa10") or 0) / total - 1) / 3) if total else 0),
        "Price vs raw market": pts["Price vs raw market"] * (clamp((1.10 - total / card["raw"]) / 0.40) if card.get("raw") and total else 0),
        "Classic character": pts["Classic character"] if card.get("classic") else 0,
        "Movie tie-in": pts["Movie tie-in"] if card.get("movie") else 0,
    }
    s = sum(parts.values())
    if g.get("possible_fake"):
        s = 0.0
    elif too_cheap(row, card):
        s = round(s * 0.3, 1)  # almost always an early auction bid, a different version or a fake
    elif (row.get("precheck") or {}).get("status") == "fail" and not g:
        s = max(0.0, s - 10)   # the free photo check saw something that rules out a PSA 10
    return round(s, 1), parts


PHOTO_WORDS = {"pass": "Front and back clear", "needs_photos": "Ask for an out-of-sleeve photo",
               "fail": "Title says played/damaged"}


def _days(iso):
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(iso.replace("Z", "+00:00"))).days
    except Exception:
        return None


def _usd(v):
    return f"${v:,.2f}"


def photos_needed(r, g):
    """Specific photos to ask the seller for."""
    if g.get("photos_needed"):
        return list(g["photos_needed"])
    st = (r.get("precheck") or {}).get("status")
    if g.get("needs_photos"):
        return ["Sharp front and back out of the sleeve", "Close-ups of all 4 back corners"]
    if st == "needs_photos":
        return ["Back photo out of the sleeve", "Close-ups of all 4 back corners"]
    return []


def seller_asks(x, r, g):
    """Checklist of what to ask this seller for, and a ready-to-send offer message."""
    items, photos = [], photos_needed(r, g)
    for ph in photos:
        items.append("Photo: " + ph)
    total, o90, ship = x.get("total"), x.get("offer_90"), r.get("ship") or 0
    over = bool(o90 and total and total > o90 + 0.5)
    ask = f"${int(o90):,}" if o90 else ""
    if over:
        items.append(f"Price: ask {ask} shipped (now {_usd(total)}, {_usd(total - o90)} over 90%)")
    elif o90 and total:
        items.append("Price: already at or under 90% all-in")
    else:
        items.append("Price: no market price on file, check sold listings")
    if ship > 0:
        items.append(f"Shipping {_usd(ship)}: ask for free shipping or count it in your offer")
    if not x.get("best_offer"):
        items.append("No Best Offer button: send the offer as a message")
    name = x["card"].split(" - ")[0] if x.get("card") else "card"
    ph_txt = ""
    if photos:
        ph_txt = " ".join(p[0].lower() + p[1:] for p in photos[:1]) if len(photos) == 1 else ", ".join(p[0].lower() + p[1:] for p in photos[:-1]) + " and " + photos[-1][0].lower() + photos[-1][1:]
    if over and photos:
        msg = f"Hi! I'm interested in your {x['card']}. Would you take {ask} shipped? If you can also send these photos: {ph_txt}, I'm ready to buy right away. Thanks!"
    elif over:
        msg = f"Hi! I'm interested in your {x['card']}. Would you take {ask} shipped? If so I'm ready to buy right away. Thanks!"
    elif photos:
        msg = f"Hi! I'm interested in your {x['card']}. Could you send these photos: {ph_txt}? If it looks good I'll buy it right away. Thanks!"
    else:
        msg = ""
    return " | ".join(items), msg


GROUP_WORDS = {"good": "Good chance", "maybe": "Maybe", "unlikely": "Unlikely", "need_photos": "Need photos"}


def grade_label(r):
    """One of: Good chance / Maybe / Unlikely / Need photos, plus who graded it (Claude's grade wins)."""
    g = r.get("grade")
    if g:
        if g.get("needs_photos"): grp = "need_photos"
        else:
            c = g.get("chance_9_plus") or 0
            grp = "good" if c >= 0.60 else ("maybe" if c >= 0.45 else "unlikely")
        return GROUP_WORDS[grp] + " · Claude"
    a = r.get("auto_grade")
    if a:
        return GROUP_WORDS.get(a.get("group"), "?") + " · GitHub"
    return ""


def ranked(listings, cards, pts):
    by_key = {c["key"]: c for c in cards}
    out = []
    for r in listings.values():
        card = by_key.get(r.get("card_key"))
        if r.get("status") != "live" or not card or r.get("excluded"):
            continue
        s, parts = score(r, card, pts)
        g = r.get("grade") or r.get("auto_grade") or {}
        total = r.get("total")
        out.append(dict(
            score=s, card=card["card"], set=card["set"], rarity=card["rarity"], classic=card["classic"], movie=card["movie"],
            total=total, price=r.get("price"), ship=r.get("ship"), format=r.get("format"), ends=r.get("ends"), bids=r.get("bids"),
            raw=card.get("raw"), psa9=card.get("psa9"), psa10=card.get("psa10"),
            pct_market=(total / card["raw"]) if card.get("raw") and total else None,
            psa10_x=(card["psa10"] / total) if card.get("psa10") and total else None,
            c9=g.get("chance_9_plus"), c10=g.get("chance_10"), graded=bool(g),
            flag="Possible fake" if g.get("possible_fake") else ("Auction - early bid" if too_cheap(r, card) and "auction" in (r.get("format") or "").lower() and "buy it now" not in (r.get("format") or "").lower() else ("Too cheap - check version/fake" if too_cheap(r, card) else ("Needs better photos" if g.get("needs_photos") else ("" if g else precheck_flag(r))))),
            notes=g.get("notes", "") or (("Photo check centering: " + (r.get("precheck") or {}).get("centering", "")) if (r.get("precheck") or {}).get("centering") else ""), flaws=g.get("flaws", ""), centering=g.get("centering", "") or (r.get("precheck") or {}).get("centering", ""),
            seller=r.get("seller"), fb=f"{r.get('fb_pct', 0):.1f}% ({r.get('fb_score', 0)})",
            first_seen=r.get("first_seen"), title=r.get("title"), url=(r.get("url") or "").split("?")[0], id=r.get("id"), parts=parts,
            listed=(r.get("created") or r.get("listed") or "")[:10], days=_days(r.get("created") or r.get("listed")),
            best_offer="Best Offer" in (r.get("format") or ""),
            offer_90=round(0.9 * card["raw"], 2) if card.get("raw") else None,
            photo=PHOTO_WORDS.get((r.get("precheck") or {}).get("status"), ""),
        ))
        x = out[-1]
        x["ask"], x["msg"] = seller_asks(x, r, g)
        x["gl"] = grade_label(r)
        pf = [f for f in card.get("price_flags", [])]
        if x["pct_market"] is not None and x["pct_market"] < 0.6 and not x["flag"]:
            pf.append("way under market: check it's the right version")
        if pf:
            x["flag"] = "; ".join(([x["flag"]] if x["flag"] else []) + ["Check price: " + ", ".join(pf)])
    out.sort(key=lambda x: (-x["score"], x["total"] or 0))
    for i, x in enumerate(out, 1):
        x["rank"] = i
    return out


HEAD = [("Rank", 6), ("Score", 7), ("Card", 36), ("Set", 22), ("Rarity", 12), ("Classic", 8), ("Movie tie-in", 16),
        ("All-in price ($)", 11), ("Format", 14), ("Ends", 17), ("Raw market ($)", 11), ("% of market", 9),
        ("PSA 9 price ($)", 10), ("PSA 10 price ($)", 10), ("PSA 10 ÷ price", 9), ("Chance PSA 9+", 9),
        ("Chance PSA 10", 9), ("Flag", 18), ("Grader notes", 50), ("Seller (feedback)", 26), ("First seen", 11),
        ("eBay listing", 10), ("eBay title", 60)]


def write_xlsx(rows, cards, now):
    wb = Workbook()
    ws = wb.active
    ws.title = "Ranked listings"
    F = "Arial"
    fill = PatternFill("solid", start_color="1F3864")
    ws.append([h for h, _ in HEAD])
    for i, (h, wd) in enumerate(HEAD, 1):
        c = ws.cell(row=1, column=i)
        c.font = Font(name=F, bold=True, color="FFFFFF")
        c.fill = fill
        c.alignment = Alignment(wrap_text=True, vertical="center")
        ws.column_dimensions[c.column_letter].width = wd
    ws.row_dimensions[1].height = 30
    for x in rows:
        ends = (x["ends"] or "")[:16].replace("T", " ") if x["format"] == "Auction" else ""
        ws.append([x["rank"], x["score"], x["card"], x["set"], x["rarity"], "Yes" if x["classic"] else "No", x["movie"],
                   x["total"], x["format"], ends, x["raw"], x["pct_market"], x["psa9"], x["psa10"], x["psa10_x"],
                   x["c9"], x["c10"], x["flag"], x["notes"] or x["flaws"], f'{x["seller"]} {x["fb"]}', x["first_seen"],
                   "Open", x["title"]])
        n = ws.max_row
        ws[f"V{n}"].hyperlink = x["url"]
        ws[f"V{n}"].font = Font(name=F, color="0563C1", underline="single")
    for row in ws.iter_rows(min_row=2):
        for c in row:
            if c.column != 22:
                c.font = Font(name=F)
    money_fmt, pct, mult = "$#,##0.00;($#,##0.00);-", "0%", "0.0x"
    for col, fmt in (("H", money_fmt), ("K", money_fmt), ("M", money_fmt), ("N", money_fmt), ("L", pct),
                     ("O", mult), ("P", pct), ("Q", pct), ("B", "0.0")):
        for c in ws[col][1:]:
            c.number_format = fmt
    ws.freeze_panes = "D2"
    ws.auto_filter.ref = f"A1:W{max(ws.max_row, 2)}"

    by = wb.create_sheet("By card")
    by.append(["Card", "Set", "Live listings", "Best score", "Cheapest all-in ($)", "Raw market ($)", "PSA 10 price ($)"])
    stats = {}
    for x in rows:
        s = stats.setdefault((x["card"], x["set"]), dict(n=0, best=0, cheap=None, raw=x["raw"], psa10=x["psa10"]))
        s["n"] += 1
        s["best"] = max(s["best"], x["score"])
        if x["total"] is not None:
            s["cheap"] = x["total"] if s["cheap"] is None else min(s["cheap"], x["total"])
    for c in cards:
        s = stats.get((c["card"], c["set"]), dict(n=0, best=None, cheap=None, raw=c.get("raw"), psa10=c.get("psa10")))
        by.append([c["card"], c["set"], s["n"], s["best"], s["cheap"], s["raw"], s["psa10"]])
    for i, wd in zip("ABCDEFG", (38, 24, 10, 10, 12, 12, 12)):
        by.column_dimensions[i].width = wd
    for c in by[1]:
        c.font = Font(name=F, bold=True, color="FFFFFF")
        c.fill = fill
    for row in by.iter_rows(min_row=2):
        for c in row:
            c.font = Font(name=F)
        for c in row[4:7]:
            c.number_format = money_fmt
    by.freeze_panes = "B2"
    by.auto_filter.ref = f"A1:G{by.max_row}"

    info = wb.create_sheet("About")
    for line in (f"Made {now:%b %d, %Y %H:%M} UTC from the daily eBay scan.",
                 "Score = points from the Ranking tab of Lorcana_Master_Cards.xlsx (out of 100).",
                 "All-in price = price (current bid for auctions) + shipping to Queen Creek, AZ.",
                 "Raw, PSA 9 and PSA 10 prices: PriceCharting, updated weekly.",
                 "Chance PSA 9+ and PSA 10: Claude's photo grade. 'Not graded yet' listings get 0 grade points until graded."):
        info.append([line])
    info.column_dimensions["A"].width = 110
    REPORTS.mkdir(exist_ok=True)
    wb.save(XLSX)


def money(v):
    return f"${v:,.2f}" if v is not None else "?"


def write_md(rows, now):
    graded = sum(1 for x in rows if x["graded"])
    lines = [f"# Lorcana ranked listings, {now:%b %d, %Y}", "",
             f"{len(rows)} live listings ({graded} photo-graded). Top 25:", "",
             "| # | Score | Card | All-in | % of market | PSA 10 ÷ price | 9+ / 10 | Flag | Link |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for x in rows[:25]:
        odds = f"{x['c9']:.0%} / {x['c10']:.0%}" if x["graded"] else "-"
        pm = f"{x['pct_market']:.0%}" if x["pct_market"] else "?"
        px = f"{x['psa10_x']:.1f}x" if x["psa10_x"] else "?"
        lines.append(f"| {x['rank']} | {x['score']} | {x['card']} | {money(x['total'])} | {pm} | {px} | {odds} | "
                     f"{x['flag']} | [eBay]({x['url']}) |")
    MD.write_text("\n".join(lines) + "\n")


LISTING_COLS = ["rank", "score", "card", "set", "rarity", "total", "pct_market", "offer_90", "best_offer", "listed",
                "days", "photo", "psa10", "psa10_x", "c9", "c10", "gl", "flag", "notes", "ask", "msg", "seller", "fb", "first_seen", "url"]
CARD_COLS = ["card", "set", "rarity", "number", "classic", "movie", "raw", "psa9", "psa10", "listings",
             "excel_raw", "tcg", "price_sales", "price_last", "price_check"]
PARTS = 5          # the dashboard reads small files (one page each)
PER_PART = 360    # 5 x 360 = every listing that passes the rules (the Excel file has all of them too)


def _rows(objs, cols):
    def v(x):
        return round(x, 4) if isinstance(x, float) else x
    return {"columns": cols, "rows": [[v(o.get(c)) for c in cols] for o in objs]}


def write_dashboard(rows, cards, now):
    """Small JSON files for the Lorcana Daily dashboard (read live from GitHub)."""
    DASH.mkdir(parents=True, exist_ok=True)
    for old in DASH.glob("*.json"):
        old.unlink()
    for i in range(PARTS):
        part = [dict(x, notes=(x["notes"] or x["flaws"] or "")[:90]) for x in rows[i * PER_PART:(i + 1) * PER_PART]]
        (DASH / f"page_listings_{i + 1}.json").write_text(json.dumps(_rows(part, LISTING_COLS)))
    count = {}
    for x in rows:
        count[x["card"]] = count.get(x["card"], 0) + 1
    cs = [dict(c, listings=count.get(c["card"], 0), price_check=", ".join(c.get("price_flags") or [])) for c in cards]
    q = -(-len(cs) // 4)
    for i in range(4):
        (DASH / f"page_cards_{i + 1}.json").write_text(json.dumps(_rows(cs[i * q:(i + 1) * q], CARD_COLS)))
    latest = max((x["first_seen"] or "" for x in rows), default="")
    new_rows = [dict(x, notes=(x["notes"] or x["flaws"] or "")[:90]) for x in rows if latest and x["first_seen"] == latest]
    (DASH / "page_new.json").write_text(json.dumps(_rows(new_rows, LISTING_COLS)))
    graded = sum(1 for x in rows if x["graded"])
    (DASH / "page_today.json").write_text(json.dumps(dict(new=len(new_rows), new_since=latest,
                                                          clear=sum(1 for x in rows if x["photo"] == PHOTO_WORDS["pass"]),
                                                          best_offer=sum(1 for x in rows if x["best_offer"]),
        date=now.date().isoformat(), updated=now.isoformat(timespec="minutes"), cards=len(cards),
        live=len(rows), graded=graded, not_graded=len(rows) - graded,
        cards_with_listings=len({x["card"] for x in rows}), shown=min(len(rows), PARTS * PER_PART))))


def main():
    now = datetime.now(timezone.utc)
    cards = load_cards(scan_only=False)
    listings = json.loads(LISTINGS.read_text()) if LISTINGS.exists() else {}
    rows = ranked(listings, cards, load_points())
    write_xlsx(rows, [c for c in cards if c["scan"]], now)
    write_md(rows, now)
    write_dashboard(rows, cards, now)
    print(f"ranked {len(rows)} live listings")


if __name__ == "__main__":
    main()
