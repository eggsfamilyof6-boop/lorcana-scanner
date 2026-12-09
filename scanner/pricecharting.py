"""Weekly price update: raw, PSA 9 and PSA 10 prices from PriceCharting into the master card file.

PriceCharting's free pages are read by Claude with Firecrawl (its API costs $49/month), saved as files,
then applied here. See PRICES.md.

  python -m scanner.pricecharting --pages              # set pages to scrape (one per set)
  python -m scanner.pricecharting --apply DIR          # read saved pages in DIR, update the Excel file,
                                                       # and list card pages still needed
"""
import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path
from urllib.parse import unquote

from openpyxl import load_workbook
from openpyxl.comments import Comment

from .cards import MASTER

SET_PAGE = "https://www.pricecharting.com/console/{slug}?sort=highest-price"


def norm_url(u):
    return unquote(u or "").strip().rstrip("/").lower()


def money(s):
    s = (s or "").strip()
    return float(s.replace("$", "").replace(",", "")) if s.startswith("$") else None


def read_markdown(path):
    text = Path(path).read_text(errors="ignore")
    try:
        d = json.loads(text)
        if isinstance(d, list):
            d = next((x for x in d if isinstance(x, dict) and "markdown" in x), {})
        return d.get("markdown", ""), (d.get("metadata") or {}).get("sourceURL", "")
    except json.JSONDecodeError:
        return text, ""


def parse_set_page(md):
    """Rows of a set page table: | img | [Name #N](url) | Ungraded | Grade 9 | PSA 10 |"""
    out = {}
    for line in md.splitlines():
        m = re.match(r"\|\s*\[!\[\]\([^)]*\)\]\((https://www\.pricecharting\.com/game/[^ )]+)[^|]*\|\s*\[[^\]]+\]\([^)]*\)\s*\|"
                     r"\s*([^|]*)\|\s*([^|]*)\|\s*([^|]*)\|", line)
        if m:
            url, u, g9, p10 = m.groups()
            out[norm_url(url)] = dict(raw=money(u), psa9=money(g9), psa10=money(p10))
    return out


def parse_card_page(md, source_url):
    i = md.find("Full Price Guide")
    if i < 0 or not source_url:
        return {}
    seg = md[i:i + 1500]

    def g(label):
        m = re.search(r"\|\s*" + re.escape(label) + r"\s*\|\s*([^|]+)\|", seg)
        return money(m.group(1)) if m else None
    return {norm_url(source_url): dict(raw=g("Ungraded"), psa9=g("Grade 9"), psa10=g("PSA 10"))}


def card_urls(ws):
    """Row number -> PriceCharting URL from the 'PriceCharting page' link column."""
    header = [c.value for c in ws[1]]
    col = header.index("PriceCharting page") + 1
    return {r: ws.cell(row=r, column=col).hyperlink.target for r in range(2, ws.max_row + 1)
            if ws.cell(row=r, column=col).hyperlink}


def set_pages(ws):
    slugs = sorted({re.search(r"/game/([^/]+)/", u).group(1) for u in card_urls(ws).values()})
    return [SET_PAGE.format(slug=s) for s in slugs]


def apply(dir_, path=MASTER):
    prices = {}
    for f in Path(dir_).glob("*"):
        md, src = read_markdown(f)
        prices.update(parse_set_page(md))
        prices.update(parse_card_page(md, src))
    wb = load_workbook(path)
    ws = wb["Cards"]
    header = [c.value for c in ws[1]]
    col = {h: header.index(h) + 1 for h in ("Raw price ($)", "PSA 9 price ($)", "PSA 10 price ($)")}
    updated, missing = 0, []
    for r, url in card_urls(ws).items():
        p = prices.get(norm_url(url))
        if not p or p["raw"] is None:
            missing.append(url)
            continue
        for h, f in (("Raw price ($)", "raw"), ("PSA 9 price ($)", "psa9"), ("PSA 10 price ($)", "psa10")):
            if p[f] is not None:  # keep last week's number when PriceCharting has none
                ws.cell(row=r, column=col[h], value=p[f])
        updated += 1
    ws.cell(row=1, column=col["Raw price ($)"]).comment = Comment(
        f"Raw, PSA 9 and PSA 10 = PriceCharting current market prices (from eBay sold listings), "
        f"checked {date.today():%b %d, %Y}. PSA 9 is PriceCharting's \"Grade 9\". Updated weekly.", "Claude")
    wb.save(path)
    return updated, missing


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", action="store_true")
    ap.add_argument("--apply")
    a = ap.parse_args(argv)
    if a.pages:
        print("\n".join(set_pages(load_workbook(MASTER)["Cards"])))
    elif a.apply:
        updated, missing = apply(a.apply)
        print(f"updated {updated} cards")
        if missing:
            print(f"{len(missing)} cards not on the set pages; scrape these card pages, then --apply again:")
            print("\n".join(missing))
    else:
        ap.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
