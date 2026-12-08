"""Daily Lorcana dashboard data: booster box EV, card prices, eBay prices, eBay listings, and a short
"what to do today" summary. Runs right after scanner.market each morning (2:17 AM Arizona time).

  python -m scanner.dashboard            # writes reports/dashboard/*.json

Files (each {"date", "rows"} or a summary object), read by Steven's Lorcana dashboard:
  boxes.json     every set's booster box: price and its day/week/month change, Box EV (what the cards in an
                 average box are worth at TCGplayer market), Base EV (the same without Enchanted and Iconic),
                 and how much of the box price comes back in cards ("return per $1")
  cards.json     every watchlist card: TCGplayer market price, day/week/month change, vs its 90-day high
                 (DIP = 10%+ under), the 90% all-in buy price (rule 21), PSA 9 and PSA 10 prices
  ebay.json      every watchlist card's eBay prices (raw, PSA 9, PSA 10) and how they moved
  listings.json  the Master List: eBay listings to watch and negotiate (rules 15-22)
  today.json     the one-page summary
  page_*.json    what the dashboard page reads: today + boxes + listings, and the cards (with eBay prices) in 4 small files

Box EV: for each rarity, the cards an average box holds (data/pull_rates.json) times the average price of
that rarity's cards in the set. Cards under $0.35 count as $0 (bulk). Prices: TCGplayer market via
clegault/lorcana-json (the same daily file the rest of the scanner uses); card rarities from the same repo.
"""
import json
import statistics
import sys
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .market import HISTORY, SETS, card_key, pct, price_on
from .prices import _load

ROOT = Path(__file__).resolve().parent.parent
DATA, OUT = ROOT / "data", ROOT / "reports" / "dashboard"
CARDS_URL = "https://raw.githubusercontent.com/clegault/lorcana-json/main/lorcana-data/lorcanito.json"
EV_HISTORY, EBAY_HISTORY = DATA / "ev_history.json", DATA / "ebay_history.json"
BUY_PCT = 0.90        # rule 21: target 90% of market, all-in
DIP_PCT = 0.10
TOP_CHANCE = 0.75     # rule 15
CHUNKS = 4            # card files for the dashboard page
FOILED = {"Epic", "Enchanted", "Iconic"}   # always foil; they come in the foil slot


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "lorcana-scanner (github.com/eggsfamilyof6-boop)"})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.load(r)


def rarities(cards):
    """{set number: {rarity: [card number, ...]}} for the main sets (promos and 'Special' left out)."""
    out = {}
    for c in cards:
        try:   # ids look like "set13-017"; set codes are letters for older sets, so use the id
            s = int(str(c.get("id", "")).split("-")[0].removeprefix("set"))
            n = int(str(c.get("number") or "").split("/")[0])
        except ValueError:
            continue
        r = c.get("rarity")
        if s in SETS and r and r != "Special":
            out.setdefault(s, {}).setdefault(r, set()).add(n)
    for s, d in out.items():
        # The card file can lag a new set's chase cards. From Fabled on, every set numbers them the same way
        # after its main cards: 18 Epic, then 18 Enchanted, then 2 Iconic.
        main = max((n for r in ("Common", "Uncommon", "Rare", "Super Rare", "Legendary") for n in d.get(r, ())),
                   default=0)
        if s >= 9 and main >= 204:
            for r, lo, hi in (("Epic", 1, 18), ("Enchanted", 19, 36), ("Iconic", 37, 38)):
                if not d.get(r):
                    d[r] = set(range(main + lo, main + hi + 1))
    return {s: {r: sorted(v) for r, v in d.items()} for s, d in out.items()}


def price_table(prices):
    """{(set, number): {"Normal": $, "foil": $}} - Holofoil counts as the foil price."""
    t = {}
    for p in prices:
        ext = p.get("extNumber") or ""   # "12/special" etc. are promos, not booster cards
        if not ext.isdigit() or not p.get("marketPrice"):
            continue
        sub = p.get("subTypeName") or "Normal"
        sub = "foil" if sub in ("foil", "Holofoil", "Cold Foil") else "Normal"
        t.setdefault((int(p["set"]), int(ext)), {})[sub] = float(p["marketPrice"])
    return t


def box_ev(s, rar, table, rates, bulk):
    """(box EV, base EV, priced cards) for one set, or None if the set has no card prices yet."""
    group = next((g for g in rates["groups"].values() if s in g["sets"]), None)
    if not group or s not in rar:
        return None
    box = dict(group["box"])
    foil_left = 24 - sum(v for k, v in box.items() if k.endswith("foil") or k in FOILED)
    box["Common foil"], box["Uncommon foil"] = foil_left * 2 / 3, foil_left / 3
    total = base = 0.0
    priced = 0
    for slot, per_box in box.items():
        rarity, foil = (slot[:-5], True) if slot.endswith(" foil") else (slot, slot in FOILED)
        nums = rar[s].get(rarity, [])
        vals = []
        for n in nums:
            p = table.get((s, n), {})
            v = (p.get("foil") or p.get("Normal")) if foil else (p.get("Normal") or (p.get("foil") if rarity in FOILED else None))
            if v is not None:
                priced += 1
                vals.append(v if v >= bulk else 0.0)
        if not vals:
            continue
        part = per_box * statistics.fmean(vals)
        total += part
        if rarity not in ("Enchanted", "Iconic"):
            base += part
    return (round(total, 2), round(base, 2), priced) if priced else None


def _series_change(series, today, days):
    return pct(price_on(series, today, 1), price_on(series, today - timedelta(days=days)))


def _r(x, n=4):
    return None if x is None else round(x, n)


def box_rows(history, evs, ev_hist, today):
    rows = []
    for num in sorted(SETS, reverse=True):
        s = history["boxes"].get(str(num), {})
        price = price_on(s, today, 1)
        if not price:
            continue
        last90 = [v for d, v in s.items() if d >= (today - timedelta(days=90)).isoformat()]
        hi = max(last90)
        ev = evs.get(num)
        eh = ev_hist.get(str(num), {})
        presale = num == max(SETS) and not ev
        rows.append(dict(
            set=num, name=SETS[num], box_price=price, presale=presale,
            change_day=_r(_series_change(s, today, 1)), change_week=_r(_series_change(s, today, 7)),
            change_month=_r(_series_change(s, today, 30)),
            high_90d=hi, under_high=_r(pct(price, hi)), dip=bool(price <= hi * (1 - DIP_PCT) and not presale),
            box_ev=ev[0] if ev else None, base_ev=ev[1] if ev else None,
            return_per_dollar=_r(ev[0] / price, 3) if ev else None,
            ev_change_week=_r(pct(ev[0], (eh.get((today - timedelta(days=7)).isoformat()) or {}).get("box"))) if ev else None))
    return rows


def card_rows(history, watchlist, today):
    rows = []
    for c in watchlist:
        s = history["cards"].get(card_key(c), {})
        price = price_on(s, today, 1) or c.get("market")
        last90 = [v for d, v in s.items() if d >= (today - timedelta(days=90)).isoformat()] or [price]
        hi = max(v for v in last90 if v) if price else None
        rows.append(dict(
            card=c["card"], rarity=c["rarity"], set=c["set"], number=c.get("number"),
            classic="Yes" if c.get("classic") else "No", market=price,
            change_day=_r(_series_change(s, today, 1)), change_week=_r(_series_change(s, today, 7)),
            change_month=_r(_series_change(s, today, 30)),
            high_90d=hi, under_high=_r(pct(price, hi)), dip=bool(price and hi and price <= hi * (1 - DIP_PCT)),
            buy_at_all_in=round(price * BUY_PCT, 2) if price else None,
            psa9=c.get("psa9"), psa10=c.get("psa10")))
    rows.sort(key=lambda r: (r["change_week"] is None, r["change_week"] or 0))
    return rows


def ebay_rows(watchlist, ebay_hist, today):
    rows = []
    for c in watchlist:
        h = ebay_hist.get(card_key(c), {})
        row = dict(card=c["card"], rarity=c["rarity"], set=c["set"], number=c.get("number"))
        for f in ("raw_ebay", "psa9", "psa10"):
            series = {d: v[f] for d, v in h.items() if v.get(f)}
            row[f] = c.get(f)
            row[f + "_change_week"] = _r(_series_change(series, today, 7))
            row[f + "_change_month"] = _r(_series_change(series, today, 30))
        row["gem_rate"] = c.get("gem_rate")
        rows.append(row)
    return rows


def listing_rows(master, watch):
    rows = []
    for item, l in master.items():
        g = l.get("grade") or {}
        market = (watch.get(l.get("card")) or {}).get("market")
        all_in = l.get("all_in") or (l.get("price", 0) + (l.get("ship") or 0)) * 1.09
        rows.append(dict(
            item=item, card=l.get("card"), price=l.get("price"), ship=l.get("ship"), all_in=round(all_in, 2),
            pct_of_market=_r(all_in / market, 3) if market else None, market=market,
            chance_9_or_10=g.get("chance_psa9"), needs_photos=bool(g.get("needs_photos")),
            graded=bool(g), new=l.get("first_seen", "")[:10] == l.get("last_seen", "")[:10],
            link=f"https://www.ebay.com/itm/{item}"))
    rows.sort(key=lambda r: (-(r["chance_9_or_10"] or 0), r["pct_of_market"] or 9))
    return rows


def summary(boxes, cards, listings, today, ebay_ready):
    priced = [r for r in cards if r["change_week"] is not None]
    med = statistics.median(r["change_week"] for r in priced) if priced else None
    real = [b for b in boxes if b["box_ev"] and not b["presale"]]
    todo = []
    buy = [l for l in listings if (l["chance_9_or_10"] or 0) >= TOP_CHANCE and l["pct_of_market"] and l["pct_of_market"] <= BUY_PCT]
    if buy:
        todo.append(f"{len(buy)} eBay listing(s) at or under 90% all-in with a 75%+ chance of a 9 or 10: look them over and say which to buy.")
    if listings:
        todo.append(f"{len(listings)} listings on the Master List to watch on eBay ({sum(l['new'] for l in listings)} new).")
    elif not ebay_ready:
        todo.append("eBay listings start showing once eBay approves the developer account.")
    dips = [b["name"] for b in boxes if b["dip"]]
    if dips:
        todo.append("Booster boxes on a dip (10%+ under their 90-day high): " + ", ".join(dips) + ".")
    falling = [r for r in cards if (r["change_week"] or 0) <= -0.10]
    if falling:
        todo.append(f"{len(falling)} watchlist card(s) down 10%+ this week: cheaper targets if you're buying.")
    return dict(
        date=today.isoformat(),
        watchlist_week=_r(med), cards_up=sum((r["change_week"] or 0) > 0.01 for r in priced),
        cards_down=sum((r["change_week"] or 0) < -0.01 for r in priced), cards_priced=len(priced),
        best_return_box=max(real, key=lambda b: b["return_per_dollar"])["name"] if real else None,
        best_return=max(b["return_per_dollar"] for b in real) if real else None,
        top_up=[dict(card=r["card"], rarity=r["rarity"], change_week=r["change_week"], market=r["market"])
                for r in sorted(priced, key=lambda r: -r["change_week"])[:5]],
        top_down=[dict(card=r["card"], rarity=r["rarity"], change_week=r["change_week"], market=r["market"])
                  for r in priced[:5]],
        listings=len(listings), ebay_ready=ebay_ready, todo=todo or ["Nothing needs you today."])


def _load_json(p, default):
    return json.loads(p.read_text()) if p.exists() else default


def main():
    today = datetime.now(ZoneInfo("America/Phoenix")).date()
    d = today.isoformat()
    rates = json.loads((DATA / "pull_rates.json").read_text())
    watchlist = json.loads((DATA / "watchlist.json").read_text())
    history = _load_json(HISTORY, {"cards": {}, "boxes": {}})
    master = _load_json(DATA / "master.json", {})
    ev_hist, ebay_hist = _load_json(EV_HISTORY, {}), _load_json(EBAY_HISTORY, {})

    evs = {}
    try:
        rar, table = rarities(_get(CARDS_URL)), price_table(_load())
        for s in SETS:
            ev = box_ev(s, rar, table, rates, rates["bulk_under"])
            if ev:
                evs[s] = ev
                ev_hist.setdefault(str(s), {})[d] = {"box": ev[0], "base": ev[1]}
    except Exception as e:
        print(f"box EV skipped today: {e}", file=sys.stderr)

    for c in watchlist:   # eBay prices are refreshed elsewhere; keep a daily copy so their moves can be shown
        vals = {f: c[f] for f in ("raw_ebay", "psa9", "psa10") if c.get(f)}
        if vals:
            ebay_hist.setdefault(card_key(c), {})[d] = vals
    cutoff = (today - timedelta(days=400)).isoformat()
    for h in (ev_hist, ebay_hist):
        for k in h:
            h[k] = {x: v for x, v in sorted(h[k].items()) if x >= cutoff}

    boxes = box_rows(history, evs, ev_hist, today)
    cards = card_rows(history, watchlist, today)
    ebay = ebay_rows(watchlist, ebay_hist, today)
    listings = listing_rows(master, {c["card"]: c for c in watchlist})
    OUT.mkdir(parents=True, exist_ok=True)
    for name, rows in (("boxes", boxes), ("cards", cards), ("ebay", ebay), ("listings", listings)):
        (OUT / f"{name}.json").write_text(json.dumps(dict(date=d, rows=rows), indent=1, ensure_ascii=False))
    s = summary(boxes, cards, listings, today, ebay_ready=bool(master))
    (OUT / "today.json").write_text(json.dumps(s, indent=1, ensure_ascii=False))
    # what the dashboard page reads. Each answer has to stay small (about 10 KB) or the page can't load it,
    # so cards go out as columns + rows of values, eBay prices joined in, split over CHUNKS files.
    small = lambda o: json.dumps(o, separators=(",", ":"), ensure_ascii=False)
    (OUT / "page_today.json").write_text(small(dict(date=d, today=s, boxes=boxes, listings=listings)))
    eb = {(r["set"], r["number"], r["card"], r["rarity"]): r for r in ebay}
    cols = ["card", "rarity", "set", "number", "market", "change_day", "change_week", "change_month", "under_high",
            "dip", "raw_ebay", "raw_ebay_change_week", "psa9", "psa9_change_week", "psa10", "psa10_change_week",
            "gem_rate"]
    rows = []
    for r in cards:
        m = r | {k: v for k, v in eb.get((r["set"], r["number"], r["card"], r["rarity"]), {}).items() if k not in r or k.startswith(("psa", "raw"))}
        rows.append([round(m.get(c), 3) if isinstance(m.get(c), float) and "change" in c or c == "under_high" and m.get(c) is not None else m.get(c) for c in cols])
    for old in OUT.glob("page_cards*.json"):
        old.unlink()
    (OUT / "page_ebay.json").unlink(missing_ok=True)
    per = -(-len(rows) // CHUNKS)
    for i in range(CHUNKS):
        (OUT / f"page_cards_{i + 1}.json").write_text(small(dict(date=d, columns=cols, rows=rows[i * per:(i + 1) * per])))
    EV_HISTORY.write_text(json.dumps(ev_hist, separators=(",", ":"), sort_keys=True) + "\n")
    EBAY_HISTORY.write_text(json.dumps(ebay_hist, separators=(",", ":"), sort_keys=True) + "\n")
    for b in boxes:
        ev = f"EV ${b['box_ev']:,.2f} (base ${b['base_ev']:,.2f}) = {b['return_per_dollar'] * 100:.0f}¢ per $1" if b["box_ev"] else "EV n/a"
        print(f"{b['name']}: ${b['box_price']:,.2f} · {ev}")
    print("\n".join(s["todo"]))


if __name__ == "__main__":
    main()
