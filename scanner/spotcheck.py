"""Daily spot check of the free GitHub grading (scanner/autograde.py) against Claude's zoom grading.

    python -m scanner.spotcheck pick [N]   # print up to N of today's new listings to check (GitHub "Good chance" first)
    python -m scanner.spotcheck report     # agreement so far -> reports/spotcheck.json

Claude zoom-grades the picked listings (GRADING.md) and marks them "spot": true in data/grades.json.
Agreement = both say "Good chance", or both say it isn't. When agreement drops, the GitHub grading needs tuning.
"""
import json, sys
from datetime import datetime, timezone
from collections import Counter

def claude_group(g):
    if g.get("exclude"): return "excluded"
    if g.get("needs_photos"): return "need_photos"
    c = g.get("chance_9_plus") or 0
    return "good" if c >= 0.60 else ("maybe" if c >= 0.45 else "unlikely")

def pick(n=5):
    L = json.load(open("data/listings.json"))
    tg = json.load(open("../photos/to_grade.json"))["listings"] if __import__("os").path.exists("../photos/to_grade.json") else []
    queued = {r["id"] for r in tg}
    latest = max((r.get("first_seen") or "") for r in L.values())
    c = [r for r in L.values() if r["id"] in queued and r.get("auto_grade") and not r.get("grade") and r.get("status") == "live" and not r.get("excluded")]
    c.sort(key=lambda r: (r.get("first_seen") != latest, (r.get("auto_grade") or {}).get("group") != "good", -(r.get("total") or 0)))
    for r in c[:n]:
        print(r["id"], (r.get("auto_grade") or {}).get("group"), r.get("total"), r.get("title", "")[:60])

def report():
    L = json.load(open("data/listings.json")); G = json.load(open("data/grades.json"))
    rows = []
    for i, g in G.items():
        if not g.get("spot") or i not in L or not L[i].get("auto_grade"): continue
        me, gh = claude_group(g), L[i]["auto_grade"]["group"]
        if me == "excluded": continue
        rows.append(dict(id=i, card=L[i].get("title", "")[:50], claude=me, github=gh, agree=(me == "good") == (gh == "good"), date=g.get("graded_on") or ""))
    n = len(rows); a = sum(r["agree"] for r in rows)
    out = dict(updated=datetime.now(timezone.utc).isoformat(timespec="minutes"), checked=n, agree=a,
               agreement=round(a / n, 3) if n else None, pairs=dict(Counter(f"{r['claude']}|{r['github']}" for r in rows)),
               misses=[r for r in rows if not r["agree"]][-30:])
    json.dump(out, open("reports/spotcheck.json", "w"), indent=1)
    print(f"spot checks: {n}, agree {a}" + (f" ({100*a/n:.0f}%)" if n else ""))

if __name__ == "__main__":
    if sys.argv[1:2] == ["pick"]: pick(int(sys.argv[2]) if len(sys.argv) > 2 else 5)
    else: report()
