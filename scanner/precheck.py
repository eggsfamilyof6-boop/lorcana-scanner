"""Step 2b: free photo pre-check of every live listing (runs on GitHub Actions, no Claude usage).

  python -m scanner.precheck [--max N] [--samples DIR]

For each live listing that hasn't been checked yet (or whose main photo changed) it downloads the
listing's photos and, for each one where it can find the whole card:
  - photo quality: resolution, blur, glare
  - front or back (scanner.centering)
  - centering: back left/right + top/bottom from the gold frame line; full-art front left/right only
  - back edges and corners: whitening (bright, colorless wear on the dark back's border)
It also flags stock photos (the same main photo used by several listings).

Each listing gets data/listings.json -> "precheck":
  status "pass"         nothing seen that rules out a PSA 10: goes to Claude's grading queue
         "fail"         something that rules out a PSA 10 (centering, whitening, damage words in the title)
         "needs_photos" can't judge from these photos (no back, card not found, too small/blurry, stock photo)
  reasons               short plain-English list
Then it picks today's grading queue (pass only, most valuable cards first, MAX_GRADE_PER_DAY) and
downloads their full photo sets for Claude (reports/to_grade.json + photos/).

This is a filter, not a grader: it only throws out what it can see is wrong. A "pass" is not a PSA 10.
"""
import argparse
import collections
import json
import re
import sys
import urllib.request
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

from . import centering as C
from .cards import ROOT, load_cards

LISTINGS = ROOT / "data" / "listings.json"
TO_GRADE = ROOT / "reports" / "to_grade.json"
SUMMARY = ROOT / "reports" / "precheck_summary.json"

VERSION = 6                 # bump to re-check everything after changing the rules
MAX_GRADE_PER_DAY = 40      # Claude photo grades per morning: the newest listings that pass the rules
BACKLOG_PER_DAY = 10        # plus this many older, never-graded listings (full zoom grading; raise when usage allows)
PHOTOS_PER_LISTING = 6      # photos checked per listing (from its full photo set)
MAX_AGE_DAYS = 182          # listings older than ~6 months are treated as dead (Steven, Dec 10)
MAX_ITEM_CALLS = 3500       # eBay item lookups per run to get full photo sets (eBay allows 5,000 calls a day)
MIN_SIDE = 600              # px: smaller photos can't show wear
BLUR_MIN = 40.0             # variance of the Laplacian on the straightened card; lower = blurry
GLARE_MAX = 0.08            # share of the card that is blown-out white
FRONT_TRUST = 70            # a front reading worse than 70/30 is almost always a cropped or mis-found card, not real
BACK_TRUST = 86
EDGE_BAD = 0.25             # an edge strip more than 25% bright isn't wear: it's sleeve/toploader plastic or background
FRONT_FAIL = 57             # worse than 57/43 left/right on the front rules out a 10 (PSA 55/45 + 2 for measuring error)
BACK_FAIL = 78              # worse than 78/22 on the back (PSA 75/25 + 3)
WHITE_EDGE = 0.035          # share of an edge's outer strip that is whitening
WHITE_CORNER = 0.08         # share of a corner's outer band that is whitening
DAMAGE_WORDS = {"damaged", "damage", "crease", "creased", "bent", "played", "lightly played", "lp", "mp", "hp",
                "heavily", "moderately", "scratch", "scratched", "dent", "ding", "whitening", "wear", "worn",
                "flaw", "miscut", "curl", "curled", "curling", "warp", "warped"}


def big(url):
    return re.sub(r"s-l\d+", "s-l1600", url)


def download(url, timeout=30):
    try:
        req = urllib.request.Request(big(url), headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except Exception:
        return None


def _white(card_hsv, mask):
    """Share of the masked pixels that look like whitening: bright and nearly colorless."""
    h, s, v = cv2.split(card_hsv)
    px = mask > 0
    n = int(px.sum())
    if n == 0:
        return 0.0
    w = (v > 175) & (s < 55) & px
    return float(w.sum()) / n


def back_wear(card):
    """Whitening on the back's border: 4 edges (away from the corners) and 4 corners.
    The back's border between the card edge and the gold frame line is dark, so white wear stands out.
    Gold (saturated) pixels are not counted as white."""
    H, W = card.shape[:2]
    hsv = cv2.cvtColor(card, cv2.COLOR_BGR2HSV)
    o0, o1 = 3, 10            # outer strip, px in from the straightened edge (skips 3 px of edge-finding error)
    r = 34                     # Lorcana corner radius ~1/8 in at 252 px/in = 31 px, plus a little
    edges, corners = {}, {}
    m = np.zeros((H, W), np.uint8)
    for name, sl in (("top", (slice(o0, o1), slice(int(W * .12), int(W * .88)))),
                     ("bottom", (slice(H - o1, H - o0), slice(int(W * .12), int(W * .88)))),
                     ("left", (slice(int(H * .10), int(H * .90)), slice(o0, o1))),
                     ("right", (slice(int(H * .10), int(H * .90)), slice(W - o1, W - o0)))):
        m[:] = 0
        m[sl] = 255
        edges[name] = round(_white(hsv, m), 4)
    for name, (cx, cy) in (("top-left", (r, r)), ("top-right", (W - 1 - r, r)),
                           ("bottom-left", (r, H - 1 - r)), ("bottom-right", (W - 1 - r, H - 1 - r))):
        m[:] = 0
        cv2.circle(m, (cx, cy), r - o0, 255, -1)          # inside the rounded corner
        cv2.circle(m, (cx, cy), r - o1 - 2, 0, -1)        # keep only its outer band
        quad = np.zeros_like(m)                            # only the quarter facing the corner
        x0, x1 = (0, cx) if "left" in name else (cx, W)
        y0, y1 = (0, cy) if "top" in name else (cy, H)
        quad[y0:y1, x0:x1] = 255
        corners[name] = round(_white(hsv, cv2.bitwise_and(m, quad)), 4)
    return edges, corners


_EMBLEM = None


def back_score(card):
    """How closely the middle of the card matches the Lorcana back's emblem (0-1), at a few sizes."""
    global _EMBLEM
    if _EMBLEM is None:
        _EMBLEM = cv2.imread(str(ROOT / "data" / "back_emblem.png"), cv2.IMREAD_GRAYSCALE)
    g = cv2.cvtColor(cv2.resize(card, (C.W // 2, C.H // 2)), cv2.COLOR_BGR2GRAY)
    region = g[int(g.shape[0] * .18):int(g.shape[0] * .75), int(g.shape[1] * .05):int(g.shape[1] * .95)]
    best = 0.0
    for sc in (0.85, 0.92, 1.0, 1.08, 1.16):
        t = cv2.resize(_EMBLEM, None, fx=sc, fy=sc)
        if t.shape[0] >= region.shape[0] or t.shape[1] >= region.shape[1]:
            continue
        best = max(best, float(cv2.matchTemplate(region, t, cv2.TM_CCOEFF_NORMED).max()))
    return best


BACK_MATCH = 0.55


def looks_like_back(card):
    """The back is the same design on every Lorcana card: match its center emblem."""
    return back_score(card) >= BACK_MATCH


def refine(card):
    """The first box found is often the toploader or sleeve. Look for the card inside it."""
    H, W = card.shape[:2]
    m = int(0.025 * W)
    crop = card[m:H - m, m:W - m]
    try:
        q = C.find_card(crop)
    except Exception:
        q = None
    if q is None:
        return None
    area = cv2.contourArea(q.reshape(-1, 1, 2).astype(np.float32))
    if not 0.55 <= area / float(crop.shape[0] * crop.shape[1]) <= 0.96:
        return None
    try:
        return C.straighten(crop, q)
    except Exception:
        return None


_REMBG = None


def find_quad(img):
    """The card's 4 corners: the edge-line finder first, then background removal (rembg) as a backup
    for cards on dark playmats, in sleeves on white, and other low-contrast photos."""
    try:
        q = C.find_card(img)
    except Exception:
        q = None
    if q is not None:
        return q, "lines"
    global _REMBG
    try:
        from rembg import new_session, remove
        if _REMBG is None:
            _REMBG = new_session("u2netp")
        h, w = img.shape[:2]
        sc = 640 / max(h, w)
        small = cv2.resize(img, None, fx=sc, fy=sc)
        mask = np.array(remove(small, session=_REMBG, only_mask=True)) > 128
    except Exception:
        return None, None
    k = max(5, int(0.04 * min(mask.shape)))   # remove thin parts stuck to the card (stand legs, fingers)
    mask = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (k, k)))
    cs, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cs:
        return None, None
    c = max(cs, key=cv2.contourArea)
    area = cv2.contourArea(c)
    sh, sw = mask.shape
    if area < 0.08 * sh * sw:
        return None, None
    rect = cv2.minAreaRect(c)
    (rw, rh) = rect[1]
    if min(rw, rh) == 0 or not 1.25 <= max(rw, rh) / min(rw, rh) <= 1.55 or area / (rw * rh) < 0.85:
        return None, None              # not card-shaped (a pin, a card plus stand, a cut-off card...)
    x, y, bw, bh = cv2.boundingRect(c)
    if x <= 1 or y <= 1 or x + bw >= sw - 2 or y + bh >= sh - 2:
        return None, None              # touches the photo's edge: card cut off
    approx = cv2.approxPolyDP(c, 0.02 * cv2.arcLength(c, True), True)
    pts = approx.reshape(-1, 2) if len(approx) == 4 else cv2.boxPoints(rect)
    q = C._order(np.array(pts, dtype="float32") / sc)
    return q, "rembg"


def check_photo(data):
    """One photo's measurements (or why it couldn't be measured)."""
    arr = np.frombuffer(data, np.uint8) if data else None
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR) if arr is not None and arr.size else None
    if img is None:
        return dict(ok=False, why="couldn't download")
    h, w = img.shape[:2]
    out = dict(size=[w, h])
    if min(w, h) < MIN_SIDE:
        out.update(ok=False, why="photo too small")
        return out
    q, how = find_quad(img)
    if q is None:
        out.update(ok=False, why="whole card not found")
        return out
    out["found_by"] = how
    try:
        card = C.straighten(img, q)
    except Exception:
        out.update(ok=False, why="couldn't straighten card")
        return out
    # only look for a card inside the box when the box's edge looks like clear plastic or a white background;
    # a dark back border or a colored front edge means we're already at the card's edge (and the back's gold
    # frame line, which is card-shaped too, must not be mistaken for the card)
    edge_strip, _ = back_wear(card)
    inner_card = refine(card) if max(edge_strip.values()) > EDGE_BAD else None
    if inner_card is not None:   # card found inside a toploader/sleeve outline
        card = inner_card
        out["inside_holder"] = True
    gray = cv2.cvtColor(card, cv2.COLOR_BGR2GRAY)
    inner = gray[40:-40, 40:-40]
    out["blur"] = round(float(cv2.Laplacian(inner, cv2.CV_64F).var()), 1)
    hsv = cv2.cvtColor(card[40:-40, 40:-40], cv2.COLOR_BGR2HSV)
    out["glare"] = round(float(((hsv[..., 2] > 248) & (hsv[..., 1] < 25)).mean()), 4)
    side = "back" if looks_like_back(card) else "front"
    out.update(ok=True, side=side)
    try:
        m = C.measure_back(card) if side == "back" else C.measure_front(card)
    except Exception:
        m = None
    if m:
        out["lr"] = C.ratio(m["left"], m["right"])[0]
        if "top" in m:
            out["tb"] = C.ratio(m["top"], m["bottom"])[0]
    if side == "back":
        e, c = back_wear(card)
        out["edges"], out["corners"] = e, c
        # the back's border is dark right to the edge: a bright strip means we're not at the card's edge
        out["edges_ok"] = max(e.values()) <= EDGE_BAD
        if not out["edges_ok"]:
            out.pop("lr", None); out.pop("tb", None)   # centering from a wrong edge is meaningless
    if side == "front":
        e, _ = back_wear(card)   # same bright-strip test: plastic or background at the "edge" means a wrong box
        if out.get("lr", 0) > FRONT_TRUST or max(e.values()) > EDGE_BAD:
            out.pop("lr", None)
    if side == "back":
        for k in ("lr", "tb"):
            if out.get(k, 0) > BACK_TRUST:
                out.pop(k, None)
    return out


def judge(row, photos, stock):
    """pass / fail / needs_photos + reasons, from one listing's photo checks."""
    reasons, notes, fail, need = [], [], False, False
    title = " " + re.sub(r"[^a-z0-9 ]+", " ", (row.get("title", "") + " " + row.get("condition", "")).lower()) + " "
    bad = sorted(w for w in DAMAGE_WORDS if f" {w} " in title)
    if bad:
        fail = True
        reasons.append("title says " + ", ".join(bad))
    good = [p for p in photos if p.get("ok")]
    if stock:
        need = True
        reasons.append("stock or shared photo")
    if not good:
        whys = collections.Counter(p.get("why", "?") for p in photos)
        need = True
        reasons.append("no usable photo (" + ", ".join(f"{k}" for k in whys) + ")")
    sharp = [p for p in good if p.get("blur", 0) >= BLUR_MIN and p.get("glare", 0) <= GLARE_MAX]
    if good and not sharp:
        need = True
        reasons.append("photos blurry or glare")
    fronts = [p for p in sharp if p["side"] == "front"]
    backs = [p for p in sharp if p["side"] == "back"]
    if good and not backs:
        need = True
        reasons.append("no clear back photo")
    # centering: use the best (most centered) measurement per side, so one bad angle doesn't fail a card
    f_lr = min((p["lr"] for p in fronts if "lr" in p), default=None)
    b_lr = min((p["lr"] for p in backs if "lr" in p), default=None)
    b_tb = min((p["tb"] for p in backs if "tb" in p), default=None)
    # centering from eBay photos proved unreliable (off by up to ~20 points against a check by eye), and
    # full-art fronts can't be measured at all: centering is a note for Claude's grade, never a cut
    for name, v in (("back left/right", b_lr), ("back top/bottom", b_tb)):
        if v is not None and v > BACK_FAIL:
            notes.append(f"{name} may be off-center (measured {v}/{100 - v})")
    edge_backs = [p for p in backs if p.get("edges_ok")]
    if backs and not edge_backs:
        need = True
        reasons.append("back edges not visible (sleeve/toploader or background)")
    # whitening: needs to show on every clear back photo (one photo's glare/background isn't enough)
    backs = edge_backs
    if backs:
        edge_hits = set.intersection(*[{k for k, v in p.get("edges", {}).items() if v > WHITE_EDGE} for p in backs])
        corner_hits = set.intersection(*[{k for k, v in p.get("corners", {}).items() if v > WHITE_CORNER} for p in backs])
        # whitening is a note for Claude's grade, not a fail, until it has been checked against real cards
        if edge_hits:
            notes.append("possible back edge whitening: " + ", ".join(sorted(edge_hits)))
        if corner_hits:
            notes.append("possible back corner whitening: " + ", ".join(sorted(corner_hits)))
    status = "fail" if fail else ("needs_photos" if need else "pass")
    cent = []
    if f_lr is not None:
        cent.append(f"front {f_lr}/{100 - f_lr}")
    if b_lr is not None:
        cent.append(f"back {b_lr}/{100 - b_lr}" + (f", {b_tb}/{100 - b_tb}" if b_tb is not None else ""))
    return dict(status=status, reasons=reasons, notes=notes, centering="; ".join(cent))


def _check_listing(args):
    iid, urls, ref = args
    with ThreadPoolExecutor(4) as ex:
        datas = list(ex.map(download, urls))
    photos = [check_photo(d) for d in datas]
    ident = None
    if ref:
        from . import refmatch
        imgs = [cv2.imdecode(np.frombuffer(d, np.uint8), cv2.IMREAD_COLOR) for d in datas if d]
        imgs = [i for i in imgs if i is not None]
        try:
            ident = refmatch.check_fronts(imgs, ref["target"], ref.get("siblings", {}))
        except Exception as e:
            ident = dict(identity="error", error=str(e)[:200])
    return iid, photos, ident


def needs_check(r):
    p = r.get("precheck")
    return r.get("status") == "live" and (not p or p.get("photo_hash") != r.get("photo_hash") or p.get("v") != VERSION)


def card_value(r, by_key):
    c = by_key.get(r.get("card_key"), {})
    return (c.get("psa10") or 0) + (150 if c.get("classic") else 0) + (100 if c.get("movie") else 0)


DETAILS_V = 1


def fetch_details(eb, rows):
    """Once per listing: the full photo set (search results carry 1-2 photos; the back is often last)
    plus the seller's Language and Card Condition fields, which search results don't include."""
    need = [r for r in rows if r.get("details_v") != DETAILS_V][:MAX_ITEM_CALLS]

    def one(r):
        try:
            return r, eb.item(r["id"])
        except Exception:
            return r, None
    got = 0
    with ThreadPoolExecutor(6) as ex:
        for r, it in ex.map(one, need):
            if not it:
                continue
            imgs = [i.get("imageUrl") for i in ([it.get("image")] + (it.get("additionalImages") or [])) if i]
            if imgs:
                r["all_images"] = imgs
            asp = {a.get("name", "").lower(): a.get("value", "") for a in (it.get("localizedAspects") or [])}
            r["language"] = asp.get("language", "")
            cd = ""
            for d in it.get("conditionDescriptors") or []:
                if "condition" in (d.get("name") or "").lower():
                    cd = ", ".join(v.get("content", "") for v in d.get("values") or [])
            r["card_condition"] = cd
            r["graded_field"] = asp.get("graded", "")
            r["ship_from"] = ((it.get("itemLocation") or {}).get("country") or "")
            r["details_v"] = DETAILS_V
            got += 1
    print(f"  listing details fetched: {got}/{len(need)}", flush=True)


NON_ENGLISH = re.compile(r"\b(german|deutsch|french|fran[cç]ais|japanese|japan|jpn|chinese|italian|italiano|"
                         r"spanish|espa[nñ]ol|korean|portuguese)\b")


def exclusions(r):
    """Steven's hard rules: English, Near Mint, ungraded, at least 2 photos, not an auction, seller feedback 98%+,
    ships from the US, listed within the last 6 months. No price limit (his choice). Excluded listings are kept in the
    data with the reasons, never deleted, but don't get photo-checked, graded or ranked."""
    out = []
    if (r.get("grade") or {}).get("exclude"):   # set by Claude's photo grade, e.g. photos show a non-English card
        out.append(r["grade"]["exclude"])
    if (r.get("condition") or "") != "Ungraded" or (r.get("graded_field") or "").lower() == "yes":
        out.append("not ungraded (" + (r.get("condition") or "?") + ")")
    lang = (r.get("language") or "").strip().lower()
    if lang in ("na", "n/a", "none", "unknown", "-"):
        lang = ""                                   # seller didn't really say: go by the title
    is_en = "english" in lang or lang in ("en", "eng", "en-us", "us")
    if (lang and not is_en) or (not lang and NON_ENGLISH.search(r.get("title", "").lower())):
        out.append("not English (" + (r.get("language") or "title") + ")")
    cc = (r.get("card_condition") or "").lower()
    if cc and "near mint" not in cc:
        out.append("not Near Mint (" + r["card_condition"] + ")")
    if r.get("details_v") == DETAILS_V and not cc:
        out.append("card condition not stated")
    n = len(r.get("all_images") or r.get("images") or [])
    if n < 2:
        out.append(f"only {n} photo")
    if (r.get("format") or "") == "Auction":
        out.append("auction (can't send an offer)")
    if r.get("fb_pct") is not None and r["fb_pct"] < 98:
        out.append(f"seller feedback under 98% ({r['fb_pct']}%)")
    if r.get("ship_from") and r["ship_from"] != "US":
        out.append(f"ships from outside the US ({r['ship_from']})")
    listed = r.get("created") or r.get("listed")   # current listing date: a relist counts as new (seller is active)
    if listed:
        try:
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(listed.replace("Z", "+00:00"))).days
            if age > MAX_AGE_DAYS:
                out.append(f"listed over 6 months ago ({listed[:10]})")
        except ValueError:
            pass
    return out


def photos_for(r):
    """Up to PHOTOS_PER_LISTING photos, always including the last one (where sellers usually put the back)."""
    imgs = r.get("all_images") or r.get("images") or []
    if len(imgs) <= PHOTOS_PER_LISTING:
        return imgs
    return imgs[:PHOTOS_PER_LISTING - 1] + imgs[-1:]


def run(listings, max_n=None, workers=4, eb=None):
    live = [r for r in listings.values() if r.get("status") == "live"]
    if eb is not None:
        fetch_details(eb, live)
    for r in listings.values():
        ex = exclusions(r) if r.get("status") == "live" else []
        ident = ((r.get("precheck") or {}).get("identity") or {}) if (r.get("precheck") or {}).get("v") == VERSION else {}
        if ident.get("identity") == "wrong_card":
            ex.append(f"wrong card (photos show {ident.get('other')})")
        elif ident.get("english") is False:
            ex.append("card text isn't English")
        if ex:
            r["excluded"] = ex
        else:
            r.pop("excluded", None)
    todo = [r for r in listings.values() if needs_check(r) and not r.get("excluded")]
    if max_n:
        todo = todo[:max_n]

    main_photos = collections.Counter()
    for r in listings.values():
        if r.get("status") == "live" and r.get("images"):
            main_photos[re.sub(r"s-l\d+", "", r["images"][0])] += 1
    now = datetime.now(timezone.utc).isoformat(timespec="minutes")
    refs_index = {}
    idx_path = ROOT / "data" / "refs" / "index.json"
    if idx_path.exists():
        refs_index = json.loads(idx_path.read_text())
    print(f"  official images available for {len(refs_index)} cards", flush=True)
    jobs = [(r["id"], photos_for(r), refs_index.get(r.get("card_key"))) for r in todo]
    done = 0
    with ProcessPoolExecutor(workers) as ex:
        for iid, photos, ident in ex.map(_check_listing, jobs, chunksize=4):
            r = listings[iid]
            stock = bool(r.get("images")) and main_photos[re.sub(r"s-l\d+", "", r["images"][0])] > 1
            res = judge(r, photos, stock)
            res.update(v=VERSION, photo_hash=r.get("photo_hash"), checked=now, photos=photos)
            if ident:
                res["identity"] = ident
                # not his card, or not an English card: cut, like the other hard rules
                if ident.get("identity") == "wrong_card":
                    r.setdefault("excluded", []).append(f"wrong card (photos show {ident.get('other')})")
                elif ident.get("english") is False:
                    r.setdefault("excluded", []).append("card text isn't English")
                elif ident.get("identity") == "unconfirmed":
                    res.setdefault("notes", []).append("couldn't confirm the card from the photos")
            r["precheck"] = res
            done += 1
            if done % 250 == 0:
                print(f"  pre-checked {done}/{len(jobs)}", flush=True)
    return done


PHOTO_CUTS = {"no clear back photo": "no back photo",
              "no usable photo": "no usable photo",
              "photos blurry or glare": "photos blurry or glare"}


def photo_cuts(listings):
    """Steven (Dec 10): listings with no back photo, or no usable photo at all, are cut, not kept as 'ask for photos'.
    A back shown only in a toploader/sleeve stays (ask for one out-of-sleeve photo)."""
    cut = 0
    for r in listings.values():
        if r.get("status") != "live" or r.get("excluded"):
            continue
        for reason in (r.get("precheck") or {}).get("reasons", []):
            label = next((v for k, v in PHOTO_CUTS.items() if reason.startswith(k)), None)
            if label:
                r.setdefault("excluded", []).append(label)
                cut += 1
                break
    return cut


def dedupe(listings):
    """Same seller, same card, several copies: keep their best one (passed the photo check first, then the
    cheapest, then the newest) and cut the rest."""
    rank = {"pass": 0, "needs_photos": 1, "fail": 2}
    groups = collections.defaultdict(list)
    for r in listings.values():
        if r.get("status") == "live" and not r.get("excluded"):
            groups[(r.get("seller"), r.get("card_key"))].append(r)
    cut = 0
    for rows in groups.values():
        if len(rows) < 2:
            continue
        rows.sort(key=lambda r: (rank.get((r.get("precheck") or {}).get("status"), 3), r.get("total") or 1e9,
                                 -(datetime.fromisoformat((r.get("created") or "1970-01-01T00:00:00Z").replace("Z", "+00:00")).timestamp())))
        for r in rows[1:]:
            r.setdefault("excluded", []).append("duplicate (same seller has a better copy listed)")
            cut += 1
    return cut


def backlog(listings, cards, skip, n):
    """Older listings never graded: clear photos first, then Best Offer, then the current ranking."""
    from .find import needs_grade
    from .rank import ranked, load_points
    order = {x["id"]: i for i, x in enumerate(ranked(listings, cards, load_points()))}
    todo = [r for r in listings.values() if r["id"] in order and r["id"] not in skip and needs_grade(r)
            and (r.get("precheck") or {}).get("status") in ("pass", "needs_photos")]
    todo.sort(key=lambda r: ((r.get("precheck") or {}).get("status") != "pass",
                             "Best Offer" not in (r.get("format") or ""), order[r["id"]]))
    return todo[:n]


def pick_to_grade(listings, cards, eb=None, n_backlog=BACKLOG_PER_DAY):
    """Today's Claude grading queue: pre-check passes not graded yet, most valuable cards first."""
    from .find import needs_grade
    by_key = {c["key"]: c for c in cards}
    # new incoming listings (first seen in the last 3 scans) that pass every rule, clear photos or back in a sleeve;
    # newest first, then most valuable. Older listings are graded only if Steven asks.
    live = [r for r in listings.values() if r.get("status") == "live" and not r.get("excluded")]
    seen = sorted({r.get("first_seen") or "" for r in live}, reverse=True)[:3]
    todo = [r for r in live if needs_grade(r) and (r.get("first_seen") or "") in seen
            and (r.get("precheck") or {}).get("status") in ("pass", "needs_photos")]
    todo.sort(key=lambda r: (r.get("first_seen") or "", card_value(r, by_key)), reverse=True)
    out = todo[:MAX_GRADE_PER_DAY]
    if n_backlog:
        out += backlog(listings, cards, {r["id"] for r in out}, n_backlog)
    if True:
        for r in out:
            if r.get("all_images"):   # pre-checked photos first, so photo n in to_grade = pre-check photo n
                first = photos_for(r)
                r["grade_images"] = first + [x for x in r["all_images"] if x not in first]
                continue
            try:  # search results carry only a few photos; the listing itself has all of them
                it = eb.item(r["id"])
                imgs = [i.get("imageUrl") for i in ([it.get("image")] + (it.get("additionalImages") or [])) if i]
                if imgs:
                    r["grade_images"] = imgs
                r["description_condition"] = (it.get("conditionDescription") or "")[:500]
            except Exception as e:
                print(f"item lookup failed {r['id']}: {e}", file=sys.stderr)
    return out


def save_samples(listings, out_dir, per_status=20):
    """Straightened cards with what the pre-check saw drawn on, for checking the rules by eye."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    by = collections.defaultdict(list)
    for r in listings.values():
        p = r.get("precheck")
        if p and r.get("status") == "live":
            by[p["status"]].append(r)
    index = []
    for status, rows in by.items():
        for r in rows[:per_status]:
            for i, url in enumerate(photos_for(r)):
                d = download(url)
                if not d:
                    continue
                img = cv2.imdecode(np.frombuffer(d, np.uint8), cv2.IMREAD_COLOR)
                if img is None:
                    continue
                q, _ = find_quad(img)
                if q is None:
                    hh, ww = img.shape[:2]
                    card = cv2.resize(img, (int(C.H * ww / hh), C.H))   # keep its shape
                else:
                    card = C.straighten(img, q)
                inner = refine(card) if q is not None and max(back_wear(card)[0].values()) > EDGE_BAD else None
                card = inner if inner is not None else card
                name = f"{status}_{r['id'].replace('|', '_')}_{i + 1}.jpg"
                cv2.imwrite(str(out / name), card, [cv2.IMWRITE_JPEG_QUALITY, 80])
            index.append(dict(status=status, id=r["id"], title=r["title"], url=r["url"],
                              reasons=r["precheck"]["reasons"], centering=r["precheck"]["centering"],
                              photos=r["precheck"]["photos"]))
    (out / "index.json").write_text(json.dumps(index, indent=1))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--max", type=int, default=None, help="pre-check at most this many listings this run")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--samples", default=None, help="also save example straightened cards here")
    ap.add_argument("--no-queue", action="store_true", help="don't pick today's grading queue")
    ap.add_argument("--queue-only", action="store_true", help="only pick the grading queue and download its photos")
    ap.add_argument("--backlog", type=int, default=BACKLOG_PER_DAY, help="older ungraded listings to add to the queue")
    a = ap.parse_args(argv)
    listings = json.loads(LISTINGS.read_text())
    cards = load_cards()
    try:
        from .ebay import Ebay
        eb = Ebay()
    except Exception:
        eb = None
    if a.queue_only:
        n = 0
    else:
        n = run(listings, a.max, a.workers, eb)
        print(f"photo cuts: {photo_cuts(listings)}")
        print(f"duplicates cut: {dedupe(listings)}")
    live = [r for r in listings.values() if r.get("status") == "live"]
    counts = collections.Counter("excluded" if r.get("excluded") else (r.get("precheck") or {}).get("status", "not checked")
                                 for r in live)
    excl = collections.Counter(re.sub(r" \(.*", "", x) for r in live for x in r.get("excluded", []))
    reasons = collections.Counter()
    for r in live:
        for x in (r.get("precheck") or {}).get("reasons", []):
            reasons[re.sub(r"[:(].*", "", x).strip()] += 1
    if not a.no_queue:
        from .find import save_photos
        to_grade = pick_to_grade(listings, cards, eb, a.backlog)
        for r in to_grade:  # full photo set for Claude, then restore the search photos
            keep = r.get("images")
            r["images"] = r.get("grade_images") or keep
            r.pop("grade_images", None)
        save_photos(to_grade, per_listing=8)
        by_key = {c["key"]: c for c in cards}
        TO_GRADE.write_text(json.dumps(dict(
            time=datetime.now(timezone.utc).isoformat(timespec="minutes"),
            listings=[dict(id=r["id"], card=by_key.get(r["card_key"], {}).get("card"), card_key=r["card_key"],
                           title=r["title"], url=r["url"], total=r["total"], condition=r.get("condition"),
                           seller_notes=r.get("description_condition", ""), title_flags=r.get("title_flags", []),
                           precheck=r["precheck"]["centering"], precheck_notes=r["precheck"].get("notes", []),
                           precheck_photos=[dict(n=i + 1, side=p.get("side")) for i, p in enumerate(r["precheck"]["photos"]) if p.get("ok")],
                           photo_hash=r["photo_hash"],
                           photos=r.get("photo_files", [])) for r in to_grade]), indent=1))
        for r in to_grade:
            r.pop("photo_files", None)
        print(f"grading queue: {len(to_grade)} listings")
    LISTINGS.write_text(json.dumps(listings, indent=1, sort_keys=True))
    SUMMARY.write_text(json.dumps(dict(time=datetime.now(timezone.utc).isoformat(timespec="minutes"),
                                       checked_this_run=n, live=len(live), status=dict(counts),
                                       excluded_reasons=dict(excl.most_common()),
                                       reasons=dict(reasons.most_common())), indent=1))
    print(f"pre-checked {n} listings this run; live {len(live)}: {dict(counts)}")
    print("excluded:", dict(excl.most_common()))
    print("top reasons:", dict(reasons.most_common(10)))
    if a.samples:
        save_samples(listings, a.samples)


if __name__ == "__main__":
    main()
