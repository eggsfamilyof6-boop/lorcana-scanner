"""Market price check (runs free on GitHub every night, before ranking).

PriceCharting's headline price lags: it averages older sales. This reads each card's PriceCharting page (the
individual recent sales with dates) and TCGplayer's daily prices (tcgcsv.com), and works out what the card is
selling for NOW:

  raw   = median of the most recent clean ungraded sales in the last 60 days (up to 7 sales);
          needs 3+ sales, else 120 days, else PriceCharting's headline price
  psa9 / psa10 = same idea over the last 12 months
  "clean" drops graded slabs, lots, proxies, other languages, played cards, and sales under half / over double
  the others.

Writes data/prices.json; scanner/cards.py uses it in place of the Excel prices, keeping the Excel numbers for
comparison. Each card gets flags the dashboard shows:
  "price dropping"  recent sales 15%+ below PriceCharting's headline
  "price rising"    recent sales 15%+ above it
  "few sales"       under 3 sales in 120 days: treat the market price as a rough guess
  "TCG disagrees"   TCGplayer's market price 25%+ away from recent sales

    python -m scanner.prices [--max N] [--only "Cinderella - Ballroom"]
"""
import argparse, json, re, statistics, time, urllib.request
from datetime import date, datetime, timezone, timedelta
from pathlib import Path

from openpyxl import load_workbook

from .cards import MASTER, ROOT, key

OUT = ROOT / "data" / "prices.json"
UA = {"User-Agent": "Mozilla/5.0 (lorcana-scanner price check)"}
BAD = re.compile(r"\b(psa|cgc|bgs|beckett|sgc|tag\s?\d|graded|slab|lot|bundle|playset|x\s?[2-9]\b|[2-9]\s?x\b|proxy|custom|orica|"
                 r"japanese|chinese|german|french|italian|spanish|\bjp\b|\bzh\b|\bde\b|lp|lightly|played|damaged|hp\b|mp\b|"
                 r"jumbo|oversized|sealed|booster|box)", re.I)


def get(url, tries=3):
    for t in range(tries):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30).read().decode("utf-8", "ignore")
        except Exception:
            time.sleep(2 + 3 * t)
    return None


def pc_sales(h, tab):
    m = re.search(r'<div class="completed-auctions-%s"' % re.escape(tab), h)
    if not m: return []
    i = m.start(); j = h.find('<div class="completed-auctions-', i + 10); seg = h[i:j if j > 0 else None]
    out = []
    for r in re.finditer(r'<td class="date">(\d{4}-\d\d-\d\d)</td>.*?<td class="title">(.*?)</td>.*?<span class="js-price"[^>]*>\$([\d,\.]+)</span>', seg, re.S):
        t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", r.group(2))).replace("&#43;", "+").strip()
        out.append((r.group(1), float(r.group(3).replace(",", "")), t))
    return out


def pc_headline(h, el):
    m = re.search(r'id="%s".*?\$([\d,\.]+)' % el, h, re.S)
    return float(m.group(1).replace(",", "")) if m else None


def recent(sales, days, n_max, graded=False):
    """Median of the newest clean sales within `days`. -> (price, n, newest date, prices used)"""
    cut = (date.today() - timedelta(days=days)).isoformat()
    s = [(d, p, t) for d, p, t in sales if d >= cut and (graded or not BAD.search(t))]
    if graded:
        s = [x for x in s if not re.search(r"\b(lot|bundle|proxy|japanese|chinese)\b", x[2], re.I)]
    s.sort(reverse=True)
    s = s[:n_max]
    if not s: return None, 0, None, []
    m = statistics.median(p for _, p, _ in s)
    s = [x for x in s if 0.5 * m <= x[1] <= 2.0 * m]
    if not s: return None, 0, None, []
    return round(statistics.median(p for _, p, _ in s), 2), len(s), s[0][0], [p for _, p, _ in s]


def tcg_prices():
    """{(set name lower, card number str): (market, low)} for Lorcana's foil/holo or normal printing."""
    out = {}
    g = json.loads(get("https://tcgcsv.com/tcgplayer/71/groups") or "{}").get("results", [])
    for grp in g:
        gid = grp["groupId"]
        prods = json.loads(get(f"https://tcgcsv.com/tcgplayer/71/{gid}/products") or "{}").get("results", [])
        prices = json.loads(get(f"https://tcgcsv.com/tcgplayer/71/{gid}/prices") or "{}").get("results", [])
        by = {}
        for q in prices: by.setdefault(q["productId"], []).append(q)
        for p in prods:
            num = next((e["value"] for e in p.get("extendedData", []) if e["name"] == "Number"), None)
            if not num: continue
            qs = by.get(p["productId"], [])
            q = next((x for x in qs if x.get("subTypeName") in ("Holofoil", "Cold Foil") and x.get("marketPrice")), None) or \
                next((x for x in qs if x.get("marketPrice")), None)
            if q:
                out.setdefault((grp["name"].lower(), num.split("/")[0].lstrip("0") or "0"), []).append(
                    dict(name=p["name"], market=q["marketPrice"], low=q.get("lowPrice"), sub=q.get("subTypeName")))
        time.sleep(0.3)
    return out


def set_name(s):
    return re.sub(r"^\S+\s*-\s*", "", str(s or "")).strip().lower()


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--max", type=int, default=0); ap.add_argument("--only", default="")
    a = ap.parse_args()
    ws = load_workbook(MASTER)["Cards"]
    hdr = [c.value for c in ws[1]]; col = {h: i for i, h in enumerate(hdr)}
    old = json.loads(OUT.read_text()) if OUT.exists() else {}
    tcg = tcg_prices()
    print("tcgplayer products:", sum(len(v) for v in tcg.values()))
    out, n = {}, 0
    for r in range(2, ws.max_row + 1):
        row = [c.value for c in ws[r]]
        c = dict(card=row[col["Card"]], set=row[col["Set"]], number=row[col["Card #"]], rarity=row[col["Rarity"]])
        if not c["card"]: continue
        if a.only and a.only.lower() not in c["card"].lower(): continue
        k = key(c)
        link = ws.cell(row=r, column=col["PriceCharting page"] + 1).hyperlink
        e = dict(card=c["card"], set=c["set"], number=c["number"], excel_raw=row[col["Raw price ($)"]],
                 excel_psa9=row[col["PSA 9 price ($)"]], excel_psa10=row[col["PSA 10 price ($)"]], flags=[])
        if link and (not a.max or n < a.max):
            h = get(link.target); n += 1
            if h:
                used, g9, g10 = pc_sales(h, "used"), pc_sales(h, "graded"), pc_sales(h, "manual-only")
                e["pc_raw"], e["pc_psa9"], e["pc_psa10"] = pc_headline(h, "used_price"), pc_headline(h, "graded_price"), pc_headline(h, "manual_only_price")
                raw, nr, last, ps = recent(used, 60, 7)
                window = 60
                if nr < 3:
                    raw, nr, last, ps = recent(used, 120, 7); window = 120
                e.update(raw_recent=raw, raw_sales=nr, raw_window=window, raw_last=last, raw_used=ps)
                e["psa9_recent"], e["psa9_sales"], e["psa9_last"], _ = recent(g9, 365, 5, graded=True)
                e["psa10_recent"], e["psa10_sales"], e["psa10_last"], _ = recent(g10, 365, 5, graded=True)
                e["checked"] = datetime.now(timezone.utc).isoformat(timespec="minutes")
            time.sleep(1.2)
        elif k in old:
            e.update({x: old[k][x] for x in old[k] if x not in e})
        name, _, ver = c["card"].lower().partition(" - ")
        t = [x for x in tcg.get((set_name(c["set"]), str(c["number"] or "").lstrip("0")), [])
             if name[:6] in x["name"].lower() and (not ver or ver.split()[0] in x["name"].lower())]
        ref = e.get("raw_recent") or e.get("pc_raw") or e["excel_raw"]
        if t and ref and not (0.33 <= t[0]["market"] / ref <= 3):
            t = []          # TCGplayer matched a different printing
        if t:
            e["tcg_market"], e["tcg_low"] = t[0]["market"], t[0]["low"]
        # the prices the scanner will use
        base = e.get("pc_raw") or e["excel_raw"]
        if e.get("raw_recent") and (e.get("raw_sales") or 0) >= 3:
            e["raw"] = e["raw_recent"]
        else:
            e["raw"] = base
            if base: e["flags"].append("few sales")
        e["psa9"] = e.get("psa9_recent") if (e.get("psa9_sales") or 0) >= 2 else (e.get("pc_psa9") or e["excel_psa9"])
        e["psa10"] = e.get("psa10_recent") if (e.get("psa10_sales") or 0) >= 2 else (e.get("pc_psa10") or e["excel_psa10"])
        if e.get("raw_recent") and base and (e.get("raw_sales") or 0) >= 3:
            ch = e["raw_recent"] / base - 1
            if ch <= -0.15: e["flags"].append("price dropping")
            elif ch >= 0.15: e["flags"].append("price rising")
        if e.get("tcg_market") and e.get("raw") and abs(e["tcg_market"] / e["raw"] - 1) >= 0.25:
            e["flags"].append("TCG disagrees")
        out[k] = e
    if a.only or a.max:
        old.update(out); out = old
    OUT.write_text(json.dumps(out, indent=1, sort_keys=True))
    fl = {}
    for e in out.values():
        for f in e.get("flags", []): fl[f] = fl.get(f, 0) + 1
    print(f"prices: {len(out)} cards, {n} PriceCharting pages read; flags {fl}")


if __name__ == "__main__":
    main()
