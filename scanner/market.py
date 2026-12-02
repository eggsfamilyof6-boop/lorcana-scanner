"""Lorcana market tracker: a daily direction score for the watchlist, plus every booster box's price.

Writes reports/market_latest.md (read by the Morning brief) and reports/market_latest.json.

  python -m scanner.market                    # record today's prices and write the report
  python -m scanner.market --backfill DIR     # also fill past days from a git clone of clegault/lorcana-json

Watchlist index: the median % change of every priced watchlist card (Iconic, Enchanted, Illustrious,
scarce promos) over 7 and 30 days, plus how many went up vs down. Median, so one $4,000 card can't
swing the number by itself.

Booster boxes: TCGplayer market price for each set's booster box (from tcgcsv.com, TCGplayer's daily
product feed), its 7- and 30-day change, and how far it is from its 90-day high. A box 10%+ under its
90-day high is marked DIP.
"""
import argparse
import json
import statistics
import subprocess
import sys
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .prices import _index, _load, card_price

ROOT = Path(__file__).resolve().parent.parent
DATA, REPORTS = ROOT / "data", ROOT / "reports"
HISTORY, SEALED_MAP = DATA / "price_history.json", DATA / "sealed_map.json"
TCGCSV = "https://tcgcsv.com/tcgplayer/71"   # 71 = Disney Lorcana on TCGplayer
KEEP_DAYS = 400
DIP_PCT = 0.10        # 10%+ under the 90-day high = DIP
FLAT_PCT = 0.01       # moves under 1% count as flat in the up/down count

# lorcana-json set number -> TCGplayer group name
SETS = {
    1: "The First Chapter", 2: "Rise of the Floodborn", 3: "Into the Inklands", 4: "Ursula's Return",
    5: "Shimmering Skies", 6: "Azurite Sea", 7: "Archazia's Island", 8: "Reign of Jafar", 9: "Fabled",
    10: "Whispers in the Well", 11: "Winterspell", 12: "Wilds Unknown", 13: "Attack of the Vine!",
    14: "Hyperia City", 15: "Into the Inkdark",
}


def card_key(c):
    return f"{c['set'].split(' - ')[0]}|{c.get('number')}|{c['rarity']}|{c['card']}"


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "lorcana-scanner (github.com/eggsfamilyof6-boop)"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)["results"]


def fetch_boxes():
    """{set number: {"name", "product_id", "price", "presale"}} for every set's booster box, from tcgcsv."""
    groups = {g["name"]: g["groupId"] for g in _get(f"{TCGCSV}/groups")}
    out = {}
    for num, name in SETS.items():
        gid = groups.get(name)
        if not gid:
            continue
        try:
            box = next((p for p in _get(f"{TCGCSV}/{gid}/products")
                        if p["name"].strip().endswith("Booster Box") and not p.get("extendedData")), None)
            if not box:
                continue
            pr = next((p for p in _get(f"{TCGCSV}/{gid}/prices") if p["productId"] == box["productId"]), {})
        except Exception as e:
            print(f"box price for {name} failed: {e}", file=sys.stderr)
            continue
        price = pr.get("marketPrice") or pr.get("midPrice")
        if price:
            out[num] = dict(name=name, product_id=box["productId"], price=round(float(price), 2),
                            presale=bool((box.get("presaleInfo") or {}).get("isPresale")))
    return out


def map_sealed(boxes, lj_prices, sealed_map):
    """Find each box's entry in lorcana-json (sealed items there have no names, only a stable short link)
    by matching today's price. Only accepts a clear match: within 5%, and the next-closest item 15%+ away."""
    sealed = {}
    for p in lj_prices:
        if not p.get("extNumber") and p.get("marketPrice"):
            sealed.setdefault(int(p["set"]), []).append((float(p["marketPrice"]), p["url"]))
    for num, b in boxes.items():
        if str(num) in sealed_map or num not in sealed:
            continue
        near = sorted(sealed[num], key=lambda x: abs(x[0] / b["price"] - 1))
        best = abs(near[0][0] / b["price"] - 1)
        second = abs(near[1][0] / b["price"] - 1) if len(near) > 1 else 9
        if best <= 0.05 and second >= 0.15:
            sealed_map[str(num)] = near[0][1]
    return sealed_map


def lj_box_prices(lj_prices, sealed_map):
    by_url = {p["url"]: float(p["marketPrice"]) for p in lj_prices if not p.get("extNumber") and p.get("marketPrice")}
    return {int(n): round(by_url[u], 2) for n, u in sealed_map.items() if u in by_url}


def record(history, day, watchlist, lj_prices, box_prices, overwrite=True):
    d = day.isoformat()
    if lj_prices is not None:
        main, promo = _index(lj_prices)
        for c in watchlist:
            v = card_price(c, main, promo)
            if v:
                h = history["cards"].setdefault(card_key(c), {})
                if overwrite or d not in h:
                    h[d] = round(v, 2)
    for num, v in box_prices.items():
        h = history["boxes"].setdefault(str(num), {})
        if overwrite or d not in h:
            h[d] = v


def trim(history, today):
    cutoff = (today - timedelta(days=KEEP_DAYS)).isoformat()
    for group in history.values():
        for k in list(group):
            group[k] = {d: v for d, v in sorted(group[k].items()) if d >= cutoff}


def price_on(series, day, slack=4):
    """Latest price on or before `day`, no more than `slack` days earlier."""
    for i in range(slack + 1):
        v = series.get((day - timedelta(days=i)).isoformat())
        if v:
            return v
    return None


def pct(new, old):
    return (new / old - 1) if new and old else None


def index(history, watchlist, today):
    res = {}
    for days in (1, 7, 30):
        moves = []
        for c in watchlist:
            s = history["cards"].get(card_key(c), {})
            m = pct(price_on(s, today, 1), price_on(s, today - timedelta(days=days)))
            if m is not None:
                moves.append((m, c))
        if moves:
            res[days] = dict(
                median=statistics.median(m for m, _ in moves), cards=len(moves),
                up=sum(m > FLAT_PCT for m, _ in moves), down=sum(m < -FLAT_PCT for m, _ in moves),
                top=[(c["card"], c["rarity"], m) for m, c in sorted(moves, key=lambda x: -x[0])[:3]],
                bottom=[(c["card"], c["rarity"], m) for m, c in sorted(moves, key=lambda x: x[0])[:3]])
    return res


def box_rows(history, boxes, today):
    rows = []
    for num in sorted(SETS, reverse=True):
        s = history["boxes"].get(str(num), {})
        now = price_on(s, today, 1)
        if not now:
            continue
        last90 = [v for d, v in s.items() if d >= (today - timedelta(days=90)).isoformat()]
        hi, lo = max(last90), min(last90)
        rows.append(dict(set=num, name=SETS[num], price=now, presale=boxes.get(num, {}).get("presale", False),
                         d7=pct(now, price_on(s, today - timedelta(days=7))),
                         d30=pct(now, price_on(s, today - timedelta(days=30))),
                         high90=hi, low90=lo, off_high=pct(now, hi), dip=now <= hi * (1 - DIP_PCT),
                         days=len(s)))
    return rows


def arrow(m):
    if m is None:
        return "n/a"
    return ("▲" if m > 0.0005 else "▼" if m < -0.0005 else "■") + f"{abs(m) * 100:.1f}%"


def write_report(idx, rows, today):
    md = [f"# Lorcana market - {today:%a %b %-d, %Y}", ""]
    w, m = idx.get(7), idx.get(30)
    if w:
        line = f"**Lorcana index: {arrow(w['median'])} this week"
        line += f", {arrow(m['median'])} this month**" if m else "** (30-day number not ready yet)"
        line += f" ({w['cards']} watchlist cards; {w['up']} up, {w['down']} down this week)"
    else:
        line = "**Lorcana index: not enough price history yet.**"
    md += ["## Watchlist index", line, ""]
    if w:
        md.append("Biggest moves this week: " + "; ".join(
            f"{n} ({r}) {arrow(x)}" for n, r, x in w["top"] + w["bottom"]))
        md.append("")
    md.append("## Booster boxes (TCGplayer market)")
    md.append("Price, week, month, and vs its 90-day high. DIP = 10%+ under its 90-day high.")
    for r in rows:
        tag = " **DIP**" if r["dip"] and not r["presale"] else ""
        pre = " (presale)" if r["presale"] else ""
        md.append(f"- {r['name']}{pre}: ${r['price']:,.2f} · wk {arrow(r['d7'])} · mo {arrow(r['d30'])}"
                  f" · {arrow(r['off_high'])} vs 90-day high ${r['high90']:,.2f}{tag}")
    dips = [r["name"] for r in rows if r["dip"] and not r["presale"]]
    md += ["", f"Boxes on a dip: {', '.join(dips) if dips else 'none today'}."]
    (REPORTS / "market_latest.md").write_text("\n".join(md) + "\n")
    (REPORTS / "market_latest.json").write_text(json.dumps(
        dict(date=today.isoformat(), index={str(k): v for k, v in idx.items()}, boxes=rows), indent=1))
    return "\n".join(md)


def backfill(history, watchlist, sealed_map, lj_dir):
    """Fill missing past days from the git history of clegault/lorcana-json (one prices.json per day)."""
    log = subprocess.run(["git", "-C", lj_dir, "log", "--format=%H %cs", "--", "prices.json"],
                         capture_output=True, text=True, check=True).stdout.split("\n")
    seen = set()
    for line in log:   # newest first: keep each day's last commit
        if not line.strip():
            continue
        sha, d = line.split()
        if d in seen:
            continue
        seen.add(d)
        try:
            prices = json.loads(subprocess.run(["git", "-C", lj_dir, "show", f"{sha}:prices.json"],
                                               capture_output=True, text=True, check=True).stdout)
        except Exception as e:
            print(f"backfill {d} skipped: {e}", file=sys.stderr)
            continue
        record(history, date.fromisoformat(d), watchlist, prices, lj_box_prices(prices, sealed_map), overwrite=False)
    print(f"backfilled {len(seen)} days")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--backfill", metavar="LORCANA_JSON_GIT_DIR")
    a = ap.parse_args(argv)
    today = datetime.now(ZoneInfo("America/Phoenix")).date()
    watchlist = json.loads((DATA / "watchlist.json").read_text())
    history = json.loads(HISTORY.read_text()) if HISTORY.exists() else {"cards": {}, "boxes": {}}
    sealed_map = json.loads(SEALED_MAP.read_text()) if SEALED_MAP.exists() else {}
    try:
        lj = _load()
    except Exception as e:
        print(f"card price file failed: {e}", file=sys.stderr)
        lj = None
    try:
        boxes = fetch_boxes()
    except Exception as e:
        print(f"box prices failed: {e}", file=sys.stderr)
        boxes = {}
    if lj is not None:
        map_sealed(boxes, lj, sealed_map)
    box_prices = {n: b["price"] for n, b in boxes.items()}
    if lj is not None:   # fill any box tcgcsv missed today from the mapped lorcana-json entry
        box_prices = lj_box_prices(lj, sealed_map) | box_prices
    record(history, today, watchlist, lj, box_prices)
    if a.backfill:
        backfill(history, watchlist, sealed_map, a.backfill)
    trim(history, today)
    HISTORY.write_text("{\n" + ",\n".join(
        f' "{g}": {{\n' + ",\n".join(f"  {json.dumps(k)}: {json.dumps(v, separators=(',', ':'))}"
                                       for k, v in sorted(history[g].items())) + "\n }"
        for g in ("cards", "boxes")) + "\n}\n")
    SEALED_MAP.write_text(json.dumps(sealed_map, indent=1, sort_keys=True) + "\n")
    print(write_report(index(history, watchlist, today), box_rows(history, boxes, today), today))
    unmapped = [SETS[n] for n in boxes if str(n) not in sealed_map]
    if unmapped:
        print(f"no backfill link for: {', '.join(unmapped)}", file=sys.stderr)


if __name__ == "__main__":
    main()
