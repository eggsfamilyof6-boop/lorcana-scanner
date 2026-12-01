"""Turn the morning photo grades into Steven's final list.

Claude grades every queued listing's photos and writes data/grades.json:

    {"<item id>": {"chance_psa9": 0.9,              # 0-1, chance of PSA 9 or better
                   "have_photos": ["front", ...],    # which of the 10 photos the listing already shows
                                                     # clearly, out of the sleeve (see queue.PHOTOS)
                   "flaws": "corners sharp, light back whitening top-left",
                   "fake": false,
                   "notes": "centering ~55/45 front"}}

Then run:  python -m scanner.graded
It writes reports/graded_latest.md and .json with each card sorted into:
  BUY   - at or under the price line, all 10 photos shown, chance of a 9 at least 85%
  LOOK  - at or under the price line, all 10 photos shown, chance 60-85%: Steven's call, nothing to ask
  ASK   - at or under the price line, but photos are missing (message asks for just those)
  OFFER - over the price line, no visible problem (message makes the offer, asks for missing photos)
  PASS  - a visible flaw that keeps it under a 9, signs of a fake, or chance of a 9 under 60%
          (a listing with few or stock photos is never a PASS for that alone: it's an ASK or OFFER)
"""
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .queue import PHOTOS, QUEUE, offer_message

ROOT = Path(__file__).resolve().parent.parent
PHOENIX = ZoneInfo("America/Phoenix")
BUY_CHANCE = 0.85
PASS_BELOW = 0.60


def sort_one(r, g):
    have = set(g.get("have_photos", []))
    missing = [p for p in PHOTOS if p not in have]
    chance = float(g.get("chance_psa9", 0))
    if g.get("fake") or chance < PASS_BELOW:
        verdict = "PASS"
    elif r["action"] == "buy":
        verdict = ("BUY" if chance >= BUY_CHANCE else "LOOK") if not missing else "ASK"
    else:
        verdict = "OFFER"
    msg = "" if verdict in ("BUY", "LOOK", "PASS") else offer_message(dict(r, missing_photos=missing))
    return dict(r, verdict=verdict, chance_psa9=chance, missing_photos=missing,
                flaws=g.get("flaws", ""), notes=g.get("notes", ""), message=msg)


def main():
    q = json.loads((ROOT / "reports" / "queue_latest.json").read_text())
    grades = json.loads((ROOT / "data" / "grades.json").read_text())
    rows = [sort_one(r, grades[r["id"]]) for r in q["queue"] if r["id"] in grades]
    order = {"BUY": 0, "LOOK": 1, "ASK": 2, "OFFER": 3, "PASS": 4}
    rows.sort(key=lambda r: (order[r["verdict"]], -r["chance_psa9"], r["pct"]))
    now = datetime.now(PHOENIX)
    md = [f"# Graded buy list - {now:%a %b %-d, %Y %-I:%M %p} AZ",
          f"Scan of {q['time'][:16]}: {len(q['queue'])} listings photo-graded. "
          f"Rule: all-in at or under {round(QUEUE['target_pct'] * 100)}% of market, PSA 9 covers the cost.\n"]
    for v in ("BUY", "LOOK", "ASK", "OFFER", "PASS"):
        group = [r for r in rows if r["verdict"] == v]
        md.append(f"## {v} ({len(group)})")
        for r in group:
            md.append(f"- **{r['card']}** - {round(r['chance_psa9'] * 100)}% chance of a PSA 9 - "
                      f"${r['all_in']:,.2f} all-in ({round(r['pct'] * 100)}% of ${r['market']:,.2f} market)"
                      + (f", offer ${r['offer']}" if r.get("offer") else "")
                      + f", PSA 9 ${r['psa9'] or 0:,.0f}. Seller {r['seller']} ({r['fb_score']}). {r['url']}")
            md.append(f"  Photos: {r['flaws']}" + (f" ({r['notes']})" if r["notes"] else ""))
            if r["message"]:
                md.append(f"  Message: \"{r['message']}\"")
        md.append("")
    (ROOT / "reports" / "graded_latest.md").write_text("\n".join(md) + "\n")
    (ROOT / "reports" / "graded_latest.json").write_text(
        json.dumps(dict(time=now.isoformat(), scan_time=q["time"], rows=rows), indent=1))
    print("\n".join(md))


if __name__ == "__main__":
    main()
