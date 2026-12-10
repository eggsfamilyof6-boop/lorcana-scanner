"""Download the official card images used by scanner/refmatch.py (Lorcast, free, no key).

  python -m scanner.refs

For every card in the master card file: its own official image, plus every other print of the same character
(so a listing showing a different version can be recognized). Saves data/refs/<set>_<number>.png (630x880 gray)
and data/refs/index.json: {card key: {"target": ref, "siblings": {ref: "Name - Version #num"}}}.
Only downloads images it doesn't have yet (the folder is cached between runs on GitHub).
"""
import io
import json
import re
import sys
import time
import urllib.parse
import urllib.request

import numpy as np

from .cards import ROOT, load_cards

API = "https://api.lorcast.com/v0"
REFS = ROOT / "data" / "refs"
INDEX = REFS / "index.json"
W, H = 630, 880
MAX_SIBLINGS = 40


def get_json(url):
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "lorcana-scanner (personal collection tool)"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            time.sleep(2 * (attempt + 1))
        except Exception:
            time.sleep(2 * (attempt + 1))
        finally:
            time.sleep(0.1)  # Lorcast asks for 50-100 ms between requests
    return None


def ref_name(card):
    return re.sub(r"[^A-Za-z0-9]+", "", card["set"]["code"]) + "_" + re.sub(r"[^A-Za-z0-9]+", "", card["collector_number"])


def save_image(card):
    """Official image -> data/refs/<name>.png (gray, 630x880). Rounded transparent corners become black."""
    import cv2
    from PIL import Image
    try:
        import pillow_avif  # noqa: F401  (AVIF support on older Pillow)
    except ImportError:
        pass
    name = ref_name(card)
    out = REFS / f"{name}.png"
    if out.exists():
        return name
    url = ((card.get("image_uris") or {}).get("digital") or {}).get("large")
    if not url:
        return None
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "lorcana-scanner"}), timeout=30) as r:
            im = Image.open(io.BytesIO(r.read())).convert("RGBA")
    except Exception as e:
        print(f"  image failed {name}: {e}", file=sys.stderr)
        return None
    bg = Image.new("RGBA", im.size, (0, 0, 0, 255))
    bg.alpha_composite(im)
    if card.get("layout") == "landscape":
        bg = bg.rotate(90, expand=True)
    gray = cv2.cvtColor(np.array(bg.convert("RGB")), cv2.COLOR_RGB2GRAY)
    cv2.imwrite(str(out), cv2.resize(gray, (W, H), interpolation=cv2.INTER_AREA))
    return name


def find_target(c):
    """The Lorcast print for one master-file card."""
    num = str(c["number"]).strip()
    m = re.search(r"\(([A-Za-z0-9]+)\)", c.get("rarity") or "")
    codes = []
    if m:
        codes += [m.group(1), {"C1": "cp"}.get(m.group(1), m.group(1))]
    if not (c.get("rarity") or "").lower().startswith("promo"):
        codes.append(c["set"].split(" - ")[0].strip())
    for code in dict.fromkeys(codes):
        card = get_json(f"{API}/cards/{urllib.parse.quote(code)}/{urllib.parse.quote(num)}")
        if card and f"{card['name']} - {card.get('version') or ''}".strip(" -").lower() == c["card"].lower():
            return card
    # fall back to a name search (promos from cruises, D23, events...): same name, same number
    name, _, version = c["card"].partition(" - ")
    res = get_json(f"{API}/cards/search?" + urllib.parse.urlencode({"q": f'"{name}" "{version}"', "unique": "prints"}))
    hits = [x for x in (res or {}).get("results", [])
            if x["name"].lower() == name.lower() and (x.get("version") or "").lower() == version.lower()]
    for x in hits:
        if x["collector_number"] == num:
            return x
    promo = [x for x in hits if x.get("rarity") == "Promo"]
    return (promo or hits or [None])[0]


def main():
    REFS.mkdir(parents=True, exist_ok=True)
    index = json.loads(INDEX.read_text()) if INDEX.exists() else {}
    cards = load_cards()
    prints_by_name = {}
    done = missing = 0
    for c in cards:
        if c["key"] in index and (REFS / f"{index[c['key']]['target']}.png").exists():
            continue
        t = find_target(c)
        if not t:
            missing += 1
            print(f"  no Lorcast match for {c['card']} ({c['set']} #{c['number']}, {c['rarity']})", file=sys.stderr)
            continue
        tname = save_image(t)
        name = t["name"]
        if name not in prints_by_name:
            res = get_json(f"{API}/cards/search?" + urllib.parse.urlencode({"q": f'"{name}"', "unique": "prints"}))
            prints_by_name[name] = [x for x in (res or {}).get("results", []) if x["name"] == name
                                    and x.get("lang", "en") == "en"]
        sib = {}
        for x in prints_by_name[name]:
            if ref_name(x) == tname or len(sib) >= MAX_SIBLINGS:
                continue
            n = save_image(x)
            if n:
                sib[n] = f"{x['name']} - {x.get('version') or ''} #{x['collector_number']} ({x['set']['code']})"
        if tname:
            index[c["key"]] = dict(target=tname, siblings=sib, lorcast=t["id"])
            done += 1
    INDEX.write_text(json.dumps(index, indent=1, sort_keys=True))
    print(f"official images: {done} cards added, {len(index)} in index, {missing} not found on Lorcast")


if __name__ == "__main__":
    main()
