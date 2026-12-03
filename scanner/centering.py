"""Measure a Lorcana card's centering from a listing photo.

  python -m scanner.centering photo.jpg [photo2.jpg ...] [--debug DIR]      # automatic (works on clean shots)

How Claude uses it when grading a listing in chat (most reliable on real seller photos):
  1. --grid DIR                       photo with a coordinate grid, to find the rows/columns to measure
  2. --strip-y ROW --range A,B --out f.jpg   magnified strip across one end of the card with a 1 px ruler
     (front: the bottom text row; back: any row/column crossing the gold frame lines away from corners)
  3. --ratio EDGE,PRINT_START,PRINT_END,EDGE --side front|back   the four positions read off the strips

For each photo it finds the card, straightens it, decides whether it shows the front or the back,
and measures:
  - back: the gap from each card edge to the gold frame line (all 4 sides) -> left/right and top/bottom
  - front (full-art Enchanted/Iconic, no printed border): left/right only, from the bottom text line
    (artist/collector number on the left, "Disney Lorcana ©Disney" on the right), which Ravensburger
    prints at equal margins. Top/bottom on a full-art front has no symmetric reference, so it is not given.

PSA's centering limits (Steven's GRADING.md): front 55/45 for a 10, 60/40 for a 9; back 75/25 for a 10, 90/10 for a 9.

Photos are rarely shot straight on, so the card is perspective-corrected first. A photo taken at a strong
angle, a card in a toploader/case, or a card that blends into a dark background can't be measured reliably;
those come back with ok=False and a reason, and you fall back to judging by eye.
"""
import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

W, H = 630, 880          # straightened card size (2.5 x 3.5 in at 252 px/in)
GRADES = {"front": [(55, "10"), (60, "9"), (65, "8")], "back": [(75, "10"), (90, "9")]}


def _order(pts):  # kept for reference
    pts = pts.reshape(4, 2).astype("float32")
    s, d = pts.sum(1), np.diff(pts, axis=1).ravel()
    return np.array([pts[s.argmin()], pts[d.argmin()], pts[s.argmax()], pts[d.argmax()]], dtype="float32")


def _line_params(seg, vertical):
    """Segment -> (a, b) with x = a*y + b (vertical) or y = a*x + b (horizontal)."""
    x1, y1, x2, y2 = map(float, seg)
    if vertical:
        a = (x2 - x1) / (y2 - y1 or 1e-6); return a, x1 - a * y1
    a = (y2 - y1) / (x2 - x1 or 1e-6); return a, y1 - a * x1


def find_card(img):
    """Return the card's 4 corners (tl, tr, br, bl) or None.
    Looks for the card's long straight edges (Hough lines), which a textured playmat doesn't have,
    and picks the two vertical + two horizontal lines that make a card-shaped box (h/w about 1.4)."""
    h, w = img.shape[:2]
    scale = 1000 / max(h, w)
    small = cv2.resize(img, None, fx=scale, fy=scale)
    sh, sw = small.shape[:2]
    gray = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (5, 5), 0)
    best = None
    for lo, hi in ((40, 120), (25, 80), (60, 180)):
        edges = cv2.Canny(gray, lo, hi)
        segs = cv2.HoughLinesP(edges, 1, np.pi / 360, threshold=80, minLineLength=int(0.22 * min(sh, sw)),
                               maxLineGap=12)
        if segs is None:
            continue
        V, Hz = [], []
        for x1, y1, x2, y2 in segs.reshape(-1, 4):
            ln = np.hypot(x2 - x1, y2 - y1)
            ang = abs(np.degrees(np.arctan2(y2 - y1, x2 - x1))) % 180
            if 75 <= ang <= 105:
                a, b = _line_params((x1, y1, x2, y2), True); V.append((a * sh / 2 + b, ln, a, b))
            elif ang <= 15 or ang >= 165:
                a, b = _line_params((x1, y1, x2, y2), False); Hz.append((a * sw / 2 + b, ln, a, b))
        # merge near-duplicate lines (same edge found in pieces): keep summed length
        def merge(L):
            L = sorted(L); out = []
            for pos, ln, a, b in L:
                if out and abs(pos - out[-1][0]) < 6:
                    if ln > out[-1][4]:
                        out[-1] = [pos, out[-1][1] + ln, a, b, ln]
                    else:
                        out[-1][1] += ln
                else:
                    out.append([pos, ln, a, b, ln])
            return [o for o in out if o[1] > 0.3 * min(sh, sw)]
        V, Hz = merge(V), merge(Hz)
        for i in range(len(V)):
            for j in range(i + 1, len(V)):
                cw = V[j][0] - V[i][0]
                if cw < 0.3 * sw:
                    continue
                for k in range(len(Hz)):
                    for m in range(k + 1, len(Hz)):
                        ch = Hz[m][0] - Hz[k][0]
                        r = ch / cw
                        if not (1.30 <= r <= 1.50):
                            continue
                        score = V[i][1] + V[j][1] + Hz[k][1] + Hz[m][1] - 2000 * abs(r - 1.397) \
                            + 0.2 * (cw * ch) ** 0.5
                        if best is None or score > best[0]:
                            best = (score, V[i], V[j], Hz[k], Hz[m])
        if best:
            break
    if not best:
        return None
    _, l, r, t, b = best
    def X(vl, hl):  # intersect x = av*y + bv with y = ah*x + bh
        av, bv = vl[2], vl[3]; ah, bh = hl[2], hl[3]
        y = (ah * bv + bh) / (1 - ah * av); return [av * y + bv, y]
    q = np.array([X(l, t), X(r, t), X(r, b), X(l, b)], dtype="float32") / scale
    return q


DST = np.array([[0, 0], [W, 0], [W, H], [0, H]], dtype="float32")
SEARCH = 8  # how far (px, straightened scale) hand-read corners may be nudged to the real edge
PAD = 60   # rough warp keeps this many px of surroundings so the true edge is inside the search window


def _edge_positions(gray, side, n=8, pad=None):
    """In the padded rough warp, find the card edge along one side at n points: strongest step in brightness
    within +-PAD of where the rough outline put it. Returns (along, across) points."""
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=5); gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=5)
    s = PAD if pad is None else pad   # search +-s px around the expected edge
    pts = []
    if side in ("left", "right"):
        base = PAD if side == "left" else PAD + W
        for y in np.linspace(PAD + H * .2, PAD + H * .8, n).astype(int):
            prof = np.abs(gx[y - 30:y + 31, base - s:base + s + 1].mean(0))
            pts.append((y, base - s + int(prof.argmax())))
    else:
        base = PAD if side == "top" else PAD + H
        for x in np.linspace(PAD + W * .2, PAD + W * .8, n).astype(int):
            prof = np.abs(gy[base - s:base + s + 1, x - 30:x + 31].mean(1))
            pts.append((x, base - s + int(prof.argmax())))
    return np.array(pts, dtype=float)


def _fit(pts):
    """Robust line across = a*along + b (drop the worst outliers once)."""
    a, b = np.polyfit(pts[:, 0], pts[:, 1], 1)
    res = np.abs(pts[:, 1] - (a * pts[:, 0] + b))
    keep = res <= max(np.median(res) * 3, 2)
    return np.polyfit(pts[keep, 0], pts[keep, 1], 1)


def straighten(img, q, search=None):
    ww = np.linalg.norm(q[1] - q[0]); hh = np.linalg.norm(q[3] - q[0])
    if ww > hh:  # card lying sideways: rotate corner order so it comes out upright
        q = np.roll(q, -1, axis=0)
    # rough warp with padding around the card
    M1 = cv2.getPerspectiveTransform(q, DST + PAD)
    rough = cv2.warpPerspective(img, M1, (W + 2 * PAD, H + 2 * PAD))
    gray = cv2.GaussianBlur(cv2.cvtColor(rough, cv2.COLOR_BGR2GRAY), (3, 3), 0)
    lines = {sd: _fit(_edge_positions(gray, sd, pad=search)) for sd in ("left", "right", "top", "bottom")}
    # x = aL*y + bL for left/right ; y = aT*x + bT for top/bottom -> intersect
    def corner(v, hz):
        av, bv = lines[v]; ah, bh = lines[hz]
        y = (ah * bv + bh) / (1 - ah * av)
        return [av * y + bv, y]
    c = np.array([corner("left", "top"), corner("right", "top"), corner("right", "bottom"),
                  corner("left", "bottom")], dtype="float32")
    # sanity: refined card must stay close to the rough one
    if np.abs(c - (DST + PAD)).max() > PAD:
        c = DST + PAD
    M2 = cv2.getPerspectiveTransform(c, DST)
    return cv2.warpPerspective(rough, M2, (W, H))


def _gold_mask(card):
    hsv = cv2.cvtColor(card, cv2.COLOR_BGR2HSV)
    return cv2.inRange(hsv, (15, 60, 120), (40, 255, 255))   # the back's gold frame lines


def is_back(card):
    """The back has a big gold emblem in the middle and gold frame lines near the edges."""
    g = _gold_mask(card) > 0
    center = g[int(H * .3):int(H * .7), int(W * .3):int(W * .7)].mean()
    return center > 0.12


def _first_line(profile, frac=0.35, search=0.16):
    """Index of the first strong peak (line) in a 1-D gold-fraction profile, searching inward from 0."""
    n = int(len(profile) * search)
    seg = profile[2:n]
    if seg.max() < frac * 0.5:
        return None
    thr = max(frac * seg.max(), 0.08)
    idx = np.where(seg >= thr)[0]
    return int(idx[0]) + 2 if len(idx) else None


def _ridge(profile, lo, hi):
    """First thin bright line between lo and hi px in from the edge: a peak that stands out from its
    surroundings (profile minus a wider moving average)."""
    p = np.asarray(profile, float)
    k = 15
    smooth = np.convolve(np.pad(p, k, mode="edge"), np.ones(2 * k + 1) / (2 * k + 1), "same")[k:-k]
    r = p - smooth
    seg = r[lo:hi]
    if seg.max() <= 0:
        return None
    thr = 0.5 * seg.max()
    idx = np.where(seg >= thr)[0]
    if not len(idx):
        return None
    i = idx[0]
    while i + 1 < len(seg) and seg[i + 1] >= seg[i]:   # walk to the top of that first peak
        i += 1
    return lo + int(i)


def measure_back(card):
    """Gap from each edge to the frame line, measured in 4 separate stretches per side; median wins."""
    gray = cv2.cvtColor(card, cv2.COLOR_BGR2GRAY).astype(float)
    lo, hiW, hiH = 6, int(W * .12), int(H * .10)
    row_bands = [(.12, .22), (.22, .32), (.68, .78), (.78, .88)]   # for the left/right lines
    col_bands = [(.10, .20), (.20, .30), (.70, .80), (.80, .90)]   # for the top/bottom lines (skip center notch)
    out = {}
    for name, rev, bands, hi, axis in (("left", False, row_bands, hiW, 0), ("right", True, row_bands, hiW, 0),
                                        ("top", False, col_bands, hiH, 1), ("bottom", True, col_bands, hiH, 1)):
        vals = []
        for a, b in bands:
            if axis == 0:
                prof = np.median(gray[int(H * a):int(H * b), :], axis=0)
            else:
                prof = np.median(gray[:, int(W * a):int(W * b)], axis=1)
            v = _ridge(prof[::-1] if rev else prof, lo, hi)
            if v is not None:
                vals.append(v)
        if len(vals) < 2:
            return None
        out[name] = int(round(float(np.median(vals))))
    return out


def measure_front(card):
    """Left/right from the bottom text line: brightest near-white pixels in the bottom band."""
    band = card[int(H * .875):int(H * .975), :]
    hsv = cv2.cvtColor(band, cv2.COLOR_BGR2HSV)
    white = ((hsv[..., 2] > 200) & (hsv[..., 1] < 60)).astype(np.uint8)
    white = cv2.morphologyEx(white, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    colfrac = white.mean(0)
    on = np.where(colfrac > 0.02)[0]
    on = on[(on > 8) & (on < W - 8)]
    if len(on) < 40:
        return None
    return dict(left=int(on[0]), right=int(W - 1 - on[-1]))


def ratio(a, b):
    hi = max(a, b) / (a + b) * 100
    return round(hi), round(100 - hi)


def verdict(side, worst):
    for limit, g in GRADES[side]:
        if worst <= limit:
            return f"OK for a PSA {g}"
    return "too far off-center for a 9" if side == "back" else "too far off-center for an 8"


def grid(path, out):
    """Write a copy of the photo with a labeled coordinate grid (every 50 px), for reading corner positions."""
    img = cv2.imread(str(path)); h, w = img.shape[:2]
    for x in range(0, w, 50):
        cv2.line(img, (x, 0), (x, h), (0, 255, 255) if x % 250 == 0 else (0, 160, 160), 2 if x % 250 == 0 else 1)
        if x % 100 == 0:
            for y in range(40, h, 300):
                cv2.putText(img, str(x), (x + 3, y), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 255, 0), 2)
    for y in range(0, h, 50):
        cv2.line(img, (0, y), (w, y), (0, 255, 255) if y % 250 == 0 else (0, 160, 160), 2 if y % 250 == 0 else 1)
        if y % 100 == 0:
            for x in range(5, w, 300):
                cv2.putText(img, str(y), (x, y - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 255), 2)
    cv2.imwrite(str(out), img)


def corner_zoom(path, corners, out, r=60):
    """2x2 sheet of close-ups around the given corners with a 10 px grid, to fine-tune corner positions."""
    img = cv2.imread(str(path)); tiles = []
    for (x, y) in corners:
        x, y = int(x), int(y)
        x0, y0 = max(x - r, 0), max(y - r, 0)
        t = img[y0:y0 + 2 * r, x0:x0 + 2 * r].copy()
        t = cv2.resize(t, (2 * r * 4, 2 * r * 4), interpolation=cv2.INTER_NEAREST)
        for k in range(0, 2 * r + 1, 10):
            col = (0, 255, 255) if (x0 + k) % 50 == 0 else (0, 140, 140)
            cv2.line(t, (k * 4, 0), (k * 4, t.shape[0]), col, 1)
            cv2.putText(t, str(x0 + k), (k * 4 + 2, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 0), 1)
            col = (0, 255, 255) if (y0 + k) % 50 == 0 else (0, 140, 140)
            cv2.line(t, (0, k * 4), (t.shape[1], k * 4), col, 1)
            cv2.putText(t, str(y0 + k), (2, k * 4 - 2), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 0, 255), 1)
        tiles.append(t)
    cv2.imwrite(str(out), np.vstack([np.hstack(tiles[:2]), np.hstack(tiles[2:])]))


def strip(path, out, y=None, x=None, half=18, x0=0, x1=None, y0=0, y1=None):
    """Magnified strip straight across the card (horizontal at row y, or vertical at column x) with a
    labeled 5 px ruler, for reading where the card edge and the printing start/stop. Optional x0/x1
    (or y0/y1) limit it to one end of the card so it can be magnified more."""
    img = cv2.imread(str(path)); h, w = img.shape[:2]
    if y is not None:
        x1 = w if x1 is None else x1
        t = img[max(y - half, 0):y + half, x0:x1].copy(); start = x0
    else:
        y1 = h if y1 is None else y1
        t = cv2.rotate(img[y0:y1, max(x - half, 0):x + half].copy(), cv2.ROTATE_90_COUNTERCLOCKWISE)
        t = cv2.flip(t, 1); start = y0
    z = max(2, min(8, 1600 // t.shape[1]))
    t = cv2.resize(t, None, fx=z, fy=z, interpolation=cv2.INTER_NEAREST)
    bar = np.full((36, t.shape[1], 3), 255, np.uint8)
    for k in range(0, t.shape[1] // z + 1, 5):
        X = k * z; pos = start + k
        big = pos % 50 == 0
        cv2.line(t, (X, 0), (X, t.shape[0]), (0, 255, 255) if big else (0, 120, 120), 1)
        if pos % 10 == 0:
            cv2.putText(bar, str(pos), (X + 1, 24 if big else 14), cv2.FONT_HERSHEY_SIMPLEX, 0.38, (0, 0, 0), 1)
    cv2.imwrite(str(out), np.vstack([bar, t]))


def centering_from(a_edge, a_print, b_print, b_edge, side="front"):
    """Ratio and PSA verdict from 4 positions read along one strip: card edge, print start, print end, card edge."""
    left, right = a_print - a_edge, b_edge - b_print
    r = ratio(left, right)
    return dict(margins=[round(left, 1), round(right, 1)], ratio=f"{r[0]}/{r[1]}", verdict=verdict(side, r[0]))


def measure(path, debug=None, corners=None):
    img = cv2.imread(str(path))
    if img is None:
        return dict(photo=str(path), ok=False, reason="can't read image")
    q = np.array(corners, dtype="float32") if corners is not None else find_card(img)
    if q is None:
        return dict(photo=str(path), ok=False, reason="couldn't find the whole card (close-up, cropped, or blends into background)")
    # hand-read corners: only fine-tune the edges within a few px; automatic: wider search
    card = straighten(img, q, search=SEARCH) if corners is not None else straighten(img, q)
    side = "back" if is_back(card) else "front"
    m = measure_back(card) if side == "back" else measure_front(card)
    if debug:
        Path(debug).mkdir(parents=True, exist_ok=True)
        vis = card.copy()
        if m:
            g = (0, 255, 0)
            cv2.line(vis, (m["left"], 0), (m["left"], H), g, 1); cv2.line(vis, (W - 1 - m["right"], 0), (W - 1 - m["right"], H), g, 1)
            if "top" in m:
                cv2.line(vis, (0, m["top"]), (W, m["top"]), g, 1); cv2.line(vis, (0, H - 1 - m["bottom"]), (W, H - 1 - m["bottom"]), g, 1)
        cv2.imwrite(str(Path(debug) / f"{Path(path).stem}_{side}.jpg"), vis)
    if not m:
        return dict(photo=str(path), side=side, ok=False, reason="couldn't find the reference lines")
    out = dict(photo=str(path), side=side, ok=True, margins=m)
    lr = ratio(m["left"], m["right"])
    out["left_right"] = f"{lr[0]}/{lr[1]}"
    worst = lr[0]
    if "top" in m:
        tb = ratio(m["top"], m["bottom"])
        out["top_bottom"] = f"{tb[0]}/{tb[1]}"
        worst = max(worst, tb[0])
    out["verdict"] = verdict(side, worst)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("photos", nargs="+")
    ap.add_argument("--debug", help="write the straightened cards (with measured lines) here to check by eye")
    ap.add_argument("--grid", help="write each photo with a coordinate grid here, then exit")
    ap.add_argument("--zoom", help="with --corners: write corner close-ups to this file, then exit")
    ap.add_argument("--strip-y", type=int, help="write a magnified horizontal strip at this row to --out")
    ap.add_argument("--strip-x", type=int, help="write a magnified vertical strip at this column to --out")
    ap.add_argument("--range", help="limit the strip to 'from,to' px along it")
    ap.add_argument("--out", help="output file for --strip-y/--strip-x")
    ap.add_argument("--ratio", help="'edge,print_start,print_end,edge' read off a strip -> centering ratio")
    ap.add_argument("--side", default="front", choices=["front", "back"])
    ap.add_argument("--corners", help="card corners read off the grid: 'x,y x,y x,y x,y' as top-left, "
                                      "top-right, bottom-right, bottom-left (one photo only)")
    a = ap.parse_args(argv)
    if a.ratio:
        print(json.dumps(centering_from(*map(float, a.ratio.split(",")), side=a.side)))
        return
    if a.strip_y is not None or a.strip_x is not None:
        r0, r1 = map(int, a.range.split(",")) if a.range else (0, None)
        if a.strip_y is not None:
            strip(a.photos[0], a.out, y=a.strip_y, x0=r0, x1=r1)
        else:
            strip(a.photos[0], a.out, x=a.strip_x, y0=r0, y1=r1)
        return
    if a.grid:
        Path(a.grid).mkdir(parents=True, exist_ok=True)
        for p in a.photos:
            grid(p, Path(a.grid) / f"{Path(p).stem}_grid.jpg")
        return
    corners = [tuple(map(float, c.split(","))) for c in a.corners.split()] if a.corners else None
    if a.zoom:
        corner_zoom(a.photos[0], corners, a.zoom)
        return
    for p in a.photos:
        print(json.dumps(measure(p, a.debug, corners)))


if __name__ == "__main__":
    sys.exit(main())
