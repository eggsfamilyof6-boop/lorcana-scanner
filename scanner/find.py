"""Step 2: find every eBay listing for every card in the master file.

Run daily on GitHub Actions:  python -m scanner.find
Writes data/listings.json (every live listing, matched to its card) and, for listings that need a
photo grade, downloads their photos to photos/<item id>/ and lists them in reports/to_grade.json.
"""
import argparse
import hashlib
import json
import re
import shutil
import sys
import urllib.request
from datetime import datetime, timezone

from .cards import ROOT, load_cards
from .ebay import Ebay
from .match import Matcher, listing_kind, condition_flags

LISTINGS = ROOT / "data" / "listings.json"
TO_GRADE = ROOT / "reports" / "to_grade.json"
PHOTOS = ROOT / "photos"

US_FILTERS = ["itemLocationCountry:US", "deliveryCountry:US"]
MIN_FEEDBACK_PCT = 95.0
MIN_FEEDBACK_SCORE = 5
MAX_GRADE_PER_DAY = 80      # photo grades per morning; the rest wait for the next day
KEEP_GONE_DAYS = 14         # ended listings stay in the file this long, then are dropped


def money(m):
    try:
        return round(float(m["value"]), 2)
    except (TypeError, KeyError, ValueError):
        return None


def summarize(item):
    opts = item.get("buyingOptions", []) or []
    ship = None
    for o in item.get("shippingOptions", []) or []:
        c = money(o.get("shippingCost"))
        if c is not None:
            ship = c if ship is None else min(ship, c)
    price = money(item.get("currentBidPrice")) if "AUCTION" in opts and item.get("currentBidPrice") else money(item.get("price"))
    seller = item.get("seller", {}) or {}
    images = [i.get("imageUrl") for i in ([item.get("image")] + (item.get("additionalImages") or [])) if i]
    return dict(
        id=item.get("itemId"), title=item.get("title", ""), url=item.get("itemWebUrl"),
        format="Auction" if "AUCTION" in opts else ("Buy It Now + Best Offer" if "BEST_OFFER" in opts else "Buy It Now"),
        price=price, ship=ship, total=round((price or 0) + (ship or 0), 2) if price is not None else None,
        bids=item.get("bidCount", 0) or 0, ends=item.get("itemEndDate"),
        seller=seller.get("username"), fb_pct=float(seller.get("feedbackPercentage") or 0),
        fb_score=int(seller.get("feedbackScore") or 0),
        condition=item.get("condition", "") or "", images=images,
    )


def keep(s):
    """Raw, single card, English, decent seller (anything else isn't on the list)."""
    if listing_kind(s["title"]) != "raw":
        return False
    if "graded" in s["condition"].lower() and "ungraded" not in s["condition"].lower():
        return False
    if s["fb_pct"] < MIN_FEEDBACK_PCT or s["fb_score"] < MIN_FEEDBACK_SCORE:
        return False
    return s["price"] is not None


def photo_hash(images):
    """Fingerprint of the listing's main photo (search results always include it)."""
    first = images[0] if images else ""
    return hashlib.sha1(re.sub(r"s-l\d+", "", first).encode()).hexdigest()[:12]


def search_all(eb, cards, per_query=400):
    m = Matcher(cards)
    found, searched, failed = {}, 0, 0
    for c in cards:
        try:
            for item in eb.search(c["query"], max_items=per_query, filters=US_FILTERS):
                s = summarize(item)
                if not s["id"] or s["id"] in found or not keep(s):
                    continue
                card, score = m.match(s["title"])
                if card:
                    s["card_key"] = card["key"]
                    s["match_score"] = score
                    s["title_flags"] = condition_flags(s["title"], s["condition"])
                    found[s["id"]] = s
            searched += 1
        except Exception as e:  # one bad search never stops the run
            if getattr(e, "code", None) == 401:  # bad or missing eBay keys: every search would fail
                try:
                    print("eBay said:", e.read().decode()[:500], "| url:", getattr(e, "url", ""))
                except Exception:
                    pass
                import os as _os
                _i = _os.environ.get("EBAY_CLIENT_ID", "").strip(); _c = _os.environ.get("EBAY_CLIENT_SECRET", "").strip()
                print(f"App ID length {len(_i)}, has -PRD-: {'-PRD-' in _i}; Cert ID length {len(_c)}, starts PRD-: {_c.startswith('PRD-')}")
                raise SystemExit("eBay refused the keys (401). Check the EBAY_CLIENT_ID and EBAY_CLIENT_SECRET "
                                 "repository secrets (Production keyset).")
            failed += 1
            print(f"search failed for {c['query']!r}: {e}", file=sys.stderr)
    return found, searched, failed


def merge(old, found, now):
    """Update data/listings.json: new and still-live listings are 'live'; missing ones are 'gone'."""
    today = now.date().isoformat()
    out = {}
    for iid, s in found.items():
        prev = old.get(iid, {})
        row = dict(prev, **s)
        row["first_seen"] = prev.get("first_seen", today)
        row["last_seen"] = today
        row["status"] = "live"
        if prev.get("total") and s.get("total") and abs(prev["total"] - s["total"]) >= 0.01:
            row["prev_total"] = prev["total"]
        out[iid] = row
    for iid, prev in old.items():
        if iid in out:
            continue
        gone_days = (now.date() - datetime.fromisoformat(prev.get("last_seen", today)).date()).days
        if gone_days <= KEEP_GONE_DAYS:
            out[iid] = dict(prev, status="gone")
    return out


def needs_grade(row):
    """Never graded, or the seller changed the main photo since it was graded."""
    g = row.get("grade")
    return row["status"] == "live" and (not g or g.get("photo_hash") != row.get("photo_hash"))


def pick_to_grade(eb, listings, cards):
    """Up to MAX_GRADE_PER_DAY listings needing a grade, biggest PSA 10 upside first."""
    by_key = {c["key"]: c for c in cards}
    todo = [r for r in listings.values() if needs_grade(r)]
    todo.sort(key=lambda r: -((by_key.get(r["card_key"], {}).get("psa10") or 0) / max(r.get("total") or 1, 1)))
    out = todo[:MAX_GRADE_PER_DAY]
    for r in out:
        try:  # search results carry only a few photos; the listing itself has all of them
            it = eb.item(r["id"])
            imgs = [i.get("imageUrl") for i in ([it.get("image")] + (it.get("additionalImages") or [])) if i]
            if imgs:
                r["images"] = imgs
            r["description_condition"] = (it.get("conditionDescription") or "")[:500]
        except Exception as e:
            print(f"item lookup failed {r['id']}: {e}", file=sys.stderr)
    return out


def save_photos(rows, per_listing=12):
    shutil.rmtree(PHOTOS, ignore_errors=True)
    for r in rows:
        paths = []
        for i, url in enumerate(r.get("images", [])[:per_listing]):
            p = PHOTOS / r["id"].replace("|", "_") / f"{i + 1}.jpg"
            p.parent.mkdir(parents=True, exist_ok=True)
            try:
                req = urllib.request.Request(re.sub(r"s-l\d+", "s-l1600", url), headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=30) as resp, open(p, "wb") as f:
                    f.write(resp.read())
                paths.append(str(p.relative_to(ROOT)))
            except Exception as e:
                print(f"photo failed {url}: {e}", file=sys.stderr)
        r["photo_files"] = paths


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-query", type=int, default=400)
    a = ap.parse_args(argv)
    now = datetime.now(timezone.utc)
    cards = load_cards()
    eb = Ebay()
    found, searched, failed = search_all(eb, cards, a.per_query)
    old = json.loads(LISTINGS.read_text()) if LISTINGS.exists() else {}
    listings = merge(old, found, now)
    for r in listings.values():
        if r["status"] == "live":
            r["photo_hash"] = photo_hash(r.get("images", []))
    to_grade = pick_to_grade(eb, listings, cards)
    save_photos(to_grade)
    LISTINGS.parent.mkdir(exist_ok=True)
    LISTINGS.write_text(json.dumps(listings, indent=1, sort_keys=True))
    TO_GRADE.parent.mkdir(exist_ok=True)
    by_key = {c["key"]: c for c in cards}
    TO_GRADE.write_text(json.dumps(dict(
        time=now.isoformat(timespec="minutes"),
        listings=[dict(id=r["id"], card=by_key.get(r["card_key"], {}).get("card"), card_key=r["card_key"],
                       title=r["title"], url=r["url"], total=r["total"], condition=r.get("condition"),
                       seller_notes=r.get("description_condition", ""), title_flags=r.get("title_flags", []),
                       photo_hash=r["photo_hash"], photos=r.get("photo_files", [])) for r in to_grade]), indent=1))
    live = sum(1 for r in listings.values() if r["status"] == "live")
    print(f"searched {searched} cards ({failed} failed), {eb.calls} eBay calls; {live} live listings; "
          f"{len(to_grade)} to grade today")


if __name__ == "__main__":
    main()
