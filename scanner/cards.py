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
