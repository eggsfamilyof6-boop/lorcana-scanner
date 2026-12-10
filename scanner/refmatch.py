"""Check listing photos against the official card images (free, runs on GitHub Actions).

The official images come from Lorcast (scanner/refs.py downloads them into data/refs/). For each listing:
  1. Right card:  match each photo's artwork against the official image of the watchlist card and of every
                  other print of the same character (SIFT features + RANSAC). Works on whole photos, so a
                  sleeve, a toploader or a playmat doesn't stop it.
                    confirmed   the watchlist card matched clearly
                    wrong_card  another print matched clearly better (e.g. Elsa - The Fifth Spirit listed as Ice Maker)
                    unconfirmed nothing matched clearly (glare, blurry, back-only photos): not cut, just noted
  2. Back centering: line the back photo up with a reference back (data/back_ref.png). The design's position
                  on the card gives left/right and top/bottom; a photo whose card outline doesn't line up with
                  the design (the old toploader/frame-line mistake) is thrown out instead of measured.
                  (Front centering isn't measured: Iconic/Enchanted fronts are full art with a hair-thin edge,
                  so PSA's 55/45 there is about a pixel in an eBay photo.)
  3. English:     an English card matches the official image in the text box as well as in the art; a German,
                  French, Italian or Japanese card matches the art but not the text.
  4. Print quality (possible fake): fine detail compared with the official image once lined up. Only a flag:
                  real Lorcana print runs vary, so this never cuts a listing.
"""
import json
from pathlib import Path

import cv2
import numpy as np

from .cards import ROOT

REFS = ROOT / "data" / "refs"
BACK_REF = ROOT / "data" / "back_ref.png"
W, H = 630, 880

CONFIRM = 25          # matching points that confirm the card
SURE = 60             # this many: no need to compare other prints
WRONG = 40            # another print with at least this many points ...
WRONG_RATIO = 2.0     # ... and this many times the watchlist card's points
TEXT_Y = 0.62         # the text box starts about here on the official image
TEXT_MIN = 0.04       # English: at least 4% of the matching points fall in the text box ...
TEXT_TOTAL = 80       # ... judged only when the art matched this well

_sift = None
_bf = None
_cache = {}


def _tools():
    global _sift, _bf
    if _sift is None:
        _sift = cv2.SIFT_create(nfeatures=1500)
        _bf = cv2.BFMatcher()
    return _sift, _bf


def features(gray):
    sift, _ = _tools()
    return sift.detectAndCompute(gray, None)


def ref_features(name):
    """Features of an official image (data/refs/<name>.png, 630x880), cached per process."""
    if name not in _cache:
        p = REFS / f"{name}.png"
        img = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE) if p.exists() else None
        _cache[name] = (features(img) + (img,)) if img is not None else None
    return _cache[name]


def photo_gray(img, max_side=1000):
    h, w = img.shape[:2]
    s = max_side / max(h, w)
    small = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else img
    return cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)


def match(ref, photo_feats):
    """(inliers, homography ref->photo, inlier ref points)."""
    _, bf = _tools()
    kr, dr, _img = ref
    kp, dp = photo_feats
    if dr is None or dp is None or len(kp) < 8:
        return 0, None, None
    pairs = bf.knnMatch(dr, dp, k=2)
    good = [a for a, b in (x for x in pairs if len(x) == 2) if a.distance < 0.75 * b.distance]
    if len(good) < 8:
        return len(good), None, None
    src = np.float32([kr[a.queryIdx].pt for a in good])
    dst = np.float32([kp[a.trainIdx].pt for a in good])
    Hm, mask = cv2.findHomography(src, dst, cv2.RANSAC, 5.0)
    if Hm is None or mask is None:
        return 0, None, None
    keep = mask.ravel().astype(bool)
    return int(keep.sum()), Hm, src[keep]


def detail_match(ref_img, photo_gray_img, Hm):
    """How closely the fine print detail matches once lined up (0-1). Low on fuzzy reprints, but also on glare."""
    try:
        warped = cv2.warpPerspective(photo_gray_img, np.linalg.inv(Hm), (W, H))
    except np.linalg.LinAlgError:
        return None
    a = cv2.Laplacian(cv2.GaussianBlur(ref_img, (3, 3), 0), cv2.CV_32F)[60:int(H * TEXT_Y), 40:W - 40]
    b = cv2.Laplacian(cv2.GaussianBlur(warped, (3, 3), 0), cv2.CV_32F)[60:int(H * TEXT_Y), 40:W - 40]
    if b.std() < 1e-3:
        return None
    return float(cv2.matchTemplate(b, a, cv2.TM_CCOEFF_NORMED).max())


def check_fronts(photos, target, siblings):
    """photos: list of BGR images. target: ref name of the watchlist card. siblings: {ref name: label} of other
    prints of the same character. Returns identity, best points, English check and print-detail score."""
    tref = ref_features(target)
    if tref is None:
        return dict(identity="no_reference")
    best_t, best_t_info, best_other, best_other_name = 0, None, 0, None
    feats = []
    for img in photos:
        g = photo_gray(img)
        pf = features(g)
        n, Hm, pts = match(tref, pf)
        feats.append((n, pf))
        if n > best_t:
            best_t, best_t_info = n, (Hm, pts, g)
    # other prints only when the watchlist card didn't clearly match (saves hours on a full run);
    # compare them on the 2 photos with the most features (usually the fronts)
    if best_t < SURE:
        feats.sort(key=lambda x: -(len(x[1][0]) if x[1][0] is not None else 0))
        for _, pf in feats[:2]:
            for name, label in siblings.items():
                sref = ref_features(name)
                if sref is None:
                    continue
                m, _, _ = match(sref, pf)
                if m > best_other:
                    best_other, best_other_name = m, label
    out = dict(points=best_t, other_points=best_other, other=best_other_name)
    if best_other >= WRONG and best_other >= WRONG_RATIO * max(best_t, 1):
        out["identity"] = "wrong_card"
        return out
    if best_t < CONFIRM:
        out["identity"] = "unconfirmed"
        return out
    out["identity"] = "confirmed"
    Hm, pts, g = best_t_info
    if best_t >= TEXT_TOTAL:
        out["text_share"] = round(float((pts[:, 1] > TEXT_Y * H).mean()), 3)
        out["english"] = out["text_share"] >= TEXT_MIN
    d = detail_match(tref[2], g, Hm)
    if d is not None:
        out["detail"] = round(d, 3)
    return out


_back = None


def back_reference():
    """Reference back + where its own design sits (it's a real card, so it has its own small offset)."""
    global _back
    if _back is None:
        img = cv2.imread(str(BACK_REF), cv2.IMREAD_GRAYSCALE)
        if img is None:
            _back = False
        else:
            meta = json.loads((BACK_REF.with_suffix(".json")).read_text())
            _back = (features(img) + (img,), meta)
    return _back or None


def back_centering(card_bgr):
    """card_bgr: a straightened back (630x880, card edge = image edge). Returns (lr, tb) as the bigger side %,
    or None when the outline doesn't line up with the design (wrong edges found: not measured)."""
    br = back_reference()
    if br is None:
        return None
    ref, meta = br
    g = cv2.cvtColor(card_bgr, cv2.COLOR_BGR2GRAY)
    n, Hm, _ = match(ref, features(g))
    if n < 40 or Hm is None:
        return None
    # where the reference card's design frame (meta: its frame-line positions) lands on this card
    L, R, T, B = meta["frame"]            # px from each edge of the reference card to its frame line
    pts = np.float32([[L, H / 2], [W - R, H / 2], [W / 2, T], [W / 2, H - B]]).reshape(-1, 1, 2)
    m = cv2.perspectiveTransform(pts, Hm).reshape(-1, 2)
    l, r, t, b = m[0][0], W - m[1][0], m[2][1], H - m[3][1]
    # the design must come out the same size: if not, the card outline found was wrong
    if not (0.94 <= (m[1][0] - m[0][0]) / (W - L - R) <= 1.06 and 0.94 <= (m[3][1] - m[2][1]) / (H - T - B) <= 1.06):
        return None
    if min(l, r, t, b) < -2:
        return None
    l, r, t, b = (max(v, 0.0) for v in (l, r, t, b))
    lr = round(100 * max(l, r) / max(l + r, 1e-6))
    tb = round(100 * max(t, b) / max(t + b, 1e-6))
    return lr, tb
