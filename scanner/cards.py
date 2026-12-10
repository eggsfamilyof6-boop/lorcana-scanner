"""Step 1: read the master card file (data/Lorcana_Master_Cards.xlsx).

The Excel file is the one source of truth for which cards to look for, their prices, and the ranking points.
"""
from pathlib import Path

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parent.parent
MASTER = ROOT / "data" / "Lorcana_Master_Cards.xlsx"

COLS = {  # header in the Cards tab -> field name
    "Card": "card", "Rarity": "rarity", "Set": "set", "Card #": "number",
    "Classic character": "classic", "Movie tie-in": "movie",
    "Raw price ($)": "raw", "PSA 9 price ($)": "psa9", "PSA 10 price ($)": "psa10",
    "TCGplayer market ($)": "tcg", "PSA 10 rate": "gem_rate",
    "eBay search words": "query", "Scan on eBay": "scan",
}
DEFAULT_POINTS = {"Chance of PSA 9 or 10": 30, "Chance of PSA 10": 15, "PSA 10 value vs price": 25,
                  "Price vs raw market": 15, "Classic character": 10, "Movie tie-in": 5}


def key(c):
    """A stable id for a card: set number | card number | name."""
    return f"{str(c['set']).split(' ')[0]}|{c['number'] or ''}|{c['card']}"


_PR = None


def _prices():
    global _PR
    if _PR is None:
        import json
        p = ROOT / "data" / "prices.json"
        _PR = json.loads(p.read_text()) if p.exists() else {}
    return _PR


def load_cards(path=MASTER, scan_only=True):
    ws = load_workbook(path, data_only=True)["Cards"]
    rows = ws.iter_rows(values_only=True)
    header = next(rows)
    idx = {COLS[h]: i for i, h in enumerate(header) if h in COLS}
    cards = []
    for r in rows:
        if not r or not r[idx["card"]]:
            continue
        c = {f: r[i] for f, i in idx.items()}
        c["number"] = str(int(c["number"])) if isinstance(c["number"], (int, float)) else (c["number"] or "")
        c["classic"] = str(c.get("classic") or "").strip().lower() == "yes"
        c["movie"] = c.get("movie") or ""
        c["scan"] = str(c.get("scan") or "Yes").strip().lower() != "no"
        for f in ("raw", "psa9", "psa10", "tcg", "gem_rate"):
            c[f] = float(c[f]) if isinstance(c.get(f), (int, float)) else None
        if not c.get("query"):
            name, _, ver = c["card"].partition(" - ")
            c["query"] = f"lorcana {name} {ver}".strip()
        c["key"] = key(c)
        pr = _prices().get(c["key"])
        if pr:   # recent-sales prices from scanner/prices.py replace the Excel ones; keep both
            c["excel_raw"], c["excel_psa9"], c["excel_psa10"] = c["raw"], c["psa9"], c["psa10"]
            for f in ("raw", "psa9", "psa10"):
                if pr.get(f): c[f] = float(pr[f])
            if pr.get("tcg_market"): c["tcg"] = float(pr["tcg_market"])
            c["price_flags"] = list(pr.get("flags") or [])
            c["price_sales"], c["price_last"] = pr.get("raw_sales"), pr.get("raw_last")
        if c["scan"] or not scan_only:
            cards.append(c)
    return cards


def load_points(path=MASTER):
    """Ranking points from the Ranking tab (falls back to the defaults for anything missing)."""
    pts = dict(DEFAULT_POINTS)
    try:
        ws = load_workbook(path, data_only=True)["Ranking"]
        for factor, points, *_ in ws.iter_rows(min_row=2, values_only=True):
            if factor in pts and isinstance(points, (int, float)):
                pts[factor] = float(points)
    except KeyError:
        pass
    return pts
