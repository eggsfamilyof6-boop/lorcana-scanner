"""Build a training set for the learned grader (runs on GitHub; eBay photos can't be downloaded elsewhere).

    python -m scanner.trainset --n 220 --out ../trainset

Picks listings that pass Steven's rules across GitHub's four groups, downloads each one's front and back photo,
cuts the 8 corner squares (scanner/crops.py) and writes:
  trainset/crops/<id>/{back,front}_{TL,TR,BR,BL}.jpg
  trainset/sheets/NNN.jpg      label sheets, 4 cards per image (for Claude to label once)
  trainset/index.json          which card is on which sheet row
"""
import argparse, json, os, random
import cv2, numpy as np
from concurrent.futures import ProcessPoolExecutor
from .autograde import back_photo, front_photo, fetch
from .crops import corner_crops, NAMES

def one(item):
    iid, burl, furl, out = item
    d = os.path.join(out, "crops", iid.replace("|", "_")); os.makedirs(d, exist_ok=True)
    got = {}
    for side, url in (("back", burl), ("front", furl)):
        if not url: continue
        img = fetch(url)
        if img is None: continue
        tiles, how = corner_crops(img, side)
        small = cv2.resize(img, (int(img.shape[1]*360/img.shape[0]), 360), interpolation=cv2.INTER_AREA)
        cv2.imwrite(os.path.join(d, f"{side}_whole.jpg"), small, [cv2.IMWRITE_JPEG_QUALITY, 85])
        if tiles is None: continue
        for n, t in zip(NAMES, tiles): cv2.imwrite(os.path.join(d, f"{side}_{n}.jpg"), t, [cv2.IMWRITE_JPEG_QUALITY, 92])
        got[side] = how
    return iid, got

def sheet_row(out, iid, num, card):
    d = os.path.join(out, "crops", iid.replace("|", "_")); H = 224
    blank = np.full((H, H, 3), 255, np.uint8)
    parts = []
    w = cv2.imread(os.path.join(d, "back_whole.jpg"))
    if w is not None:
        w = cv2.resize(w, (int(w.shape[1]*H/w.shape[0]), H))
        w = w[:, :170] if w.shape[1] >= 170 else np.hstack([w, np.full((H, 170 - w.shape[1], 3), 255, np.uint8)])
    else:
        w = np.full((H, 170, 3), 255, np.uint8)
    parts.append(w)
    for side in ("back", "front"):
        for n in NAMES:
            t = cv2.imread(os.path.join(d, f"{side}_{n}.jpg"))
            parts.append(t if t is not None else blank)
            parts.append(np.full((H, 3, 3), 255, np.uint8))
        parts.append(np.full((H, 14, 3), 255, np.uint8))
    row = np.hstack(parts)
    lab = np.full((22, row.shape[1], 3), 255, np.uint8)
    cv2.putText(lab, f"{num}. {card[:60]}   [back TL TR BR BL | front TL TR BR BL]", (4, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1)
    return np.vstack([lab, row])

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--n", type=int, default=220); ap.add_argument("--out", default="../trainset")
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    L = json.load(open("data/listings.json")); G = json.load(open("data/grades.json"))
    rnd = random.Random(a.seed)
    pools = {}
    for r in L.values():
        if r.get("status") != "live" or r.get("excluded") or r["id"] in G: continue
        if back_photo(r) is None and front_photo(r) is None: continue
        grp = (r.get("auto_grade") or {}).get("group")
        if (r.get("precheck") or {}).get("status") == "needs_photos": grp = "sleeve_back"
        pools.setdefault(grp, []).append(r)
    want = {"good": 0.32, "maybe": 0.2, "unlikely": 0.15, "need_photos": 0.23, "sleeve_back": 0.10}
    pick = []
    for g, f in want.items():
        p = pools.get(g, []); rnd.shuffle(p); pick += p[:int(a.n*f)]
    rnd.shuffle(pick)
    items = []
    for r in pick:
        bi, fi = back_photo(r), front_photo(r); im = r.get("all_images") or []
        items.append((r["id"], im[bi] if bi is not None and bi < len(im) else None, im[fi] if fi is not None and fi < len(im) else None, a.out))
    os.makedirs(os.path.join(a.out, "sheets"), exist_ok=True)
    with ProcessPoolExecutor(4) as ex: got = dict(ex.map(one, items))
    index, rows, sheet = [], [], 1
    for num, r in enumerate(pick, 1):
        index.append(dict(num=num, id=r["id"], card=r.get("title", "")[:80], group=(r.get("auto_grade") or {}).get("group"),
                          precheck=(r.get("precheck") or {}).get("status"), found=got.get(r["id"], {}), sheet=sheet))
        rows.append(sheet_row(a.out, r["id"], num, r.get("title", "")))
        if len(rows) == 4 or num == len(pick):
            img = np.vstack(rows); cv2.imwrite(os.path.join(a.out, "sheets", f"{sheet:03d}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 88])
            rows, sheet = [], sheet + 1
    json.dump(index, open(os.path.join(a.out, "index.json"), "w"), indent=1)
    print("trainset:", len(index), "cards,", sheet - 1, "sheets")

if __name__ == "__main__":
    main()
