"""Step 3: store Claude's photo grades.

Each morning Claude grades the photos in the photos branch (see GRADING.md), writes data/grades.json,
and runs:  python -m scanner.grade

data/grades.json format (one entry per graded listing):
    {"<item id>": {
        "chance_9_plus": 0.70,      # 0-1: chance of a PSA 9 or 10
        "chance_10": 0.20,          # 0-1: chance of a PSA 10 (never more than chance_9_plus)
        "needs_photos": false,      # true if the photos are too poor to judge
        "possible_fake": false,
        "centering": "front ~55/45, back ~60/40",
        "flaws": "light whitening back top-left corner",
        "notes": "one short line a person can read",
        "photos_needed": ["Back out of the sleeve", "Close-ups of all 4 back corners"],  # specific photos to ask for ([] if none)
        "exclude": "",              # optional: a reason that breaks Steven's rules (e.g. "photos show a Japanese card")
        "photo_hash": "<copied from to_grade.json>"}}
"""
import json
import sys
from datetime import date

from .cards import ROOT
from .find import LISTINGS

GRADES = ROOT / "data" / "grades.json"


def apply(grades, listings, today=None):
    today = today or date.today().isoformat()
    done, unknown = 0, []
    for iid, g in grades.items():
        row = listings.get(iid)
        if not row:
            unknown.append(iid)
            continue
        c9 = max(0.0, min(1.0, float(g.get("chance_9_plus") or 0)))
        c10 = max(0.0, min(c9, float(g.get("chance_10") or 0)))
        row["grade"] = dict(chance_9_plus=c9, chance_10=c10, needs_photos=bool(g.get("needs_photos")),
                            possible_fake=bool(g.get("possible_fake")), centering=g.get("centering", ""),
                            flaws=g.get("flaws", ""), notes=g.get("notes", ""),
                            photos_needed=list(g.get("photos_needed") or []),
                            exclude=g.get("exclude", ""), zoomed=bool(g.get("zoomed")), spot=bool(g.get("spot")),
                            photo_hash=g.get("photo_hash") or row.get("photo_hash"), graded_on=today)
        done += 1
    return done, unknown


def main():
    grades = json.loads(GRADES.read_text()) if GRADES.exists() else {}
    listings = json.loads(LISTINGS.read_text())
    done, unknown = apply(grades, listings)
    LISTINGS.write_text(json.dumps(listings, indent=1, sort_keys=True))
    print(f"stored {done} grades" + (f"; {len(unknown)} ids not in listings.json: {unknown[:5]}" if unknown else ""))
    if unknown:
        sys.exit(0)


if __name__ == "__main__":
    main()
