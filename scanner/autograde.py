"""Free photo grading on GitHub (no Claude): for every listing that passes Steven's rules, look at the back photo
at full size and sort it into one of four groups:

    good         Good chance of a PSA 9 or 10: back corners and edges clean, back centering inside PSA's limits
    maybe        Something borderline: a possible light spot on a corner or edge, or centering near the limit
    unlikely     Clear whitening on a corner/edge, or back centering past PSA's limits
    need_photos  Can't check: card in a sleeve or holder, glare, blur, cropped, or the program couldn't find the edges

How it works (the same things a grader and Claude's zoom check look at, done by measuring):
  1. Find the card back's REAL outer edge. Lorcana backs have a plain dark border with a gold frame line (a pair of
     thin parallel lines) inside it: find the frame line first, then walk outward across the dark border to the
     first real change. Each edge is a straight line fitted through hundreds of these points; a poor fit or a bright
     border means glare, a sleeve or a blurry photo.
  2. Back centering = border width (edge to frame line) left vs right and top vs bottom. PSA 10 allows about 75/25 on
     the back, PSA 9 about 90/10.
  3. Whitening = pixels in the outermost strip of the dark border that are much brighter than the border itself, per
     corner and per side. Corners matter most.
The front isn't checked yet (full-art fronts have no border to measure).

Results go in listings[id]["auto_grade"]; Claude's own grades (listings[id]["grade"]) win when both exist.

    python -m scanner.autograde [--max-minutes 120] [--limit N] [--ids id1,id2]
"""
import argparse, json, os, time, urllib.request, re
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
import cv2
import numpy as np

VERSION = 2   # 2: learned plastic/visible-corner model (scanner/learn.py) decides; rule whitening only a note
LISTINGS = "data/listings.json"
TILT = "One photo tilted under a light so the foil shows (print lines)"
CORNER_WORDS = {"TL": "top-left", "TR": "top-right", "BL": "bottom-left", "BR": "bottom-right"}
SIDE_WORDS = {"T": "top", "B": "bottom", "L": "left", "R": "right"}
# group -> (chance of 9 or 10, chance of 10) used for ranking and the dashboard
# tuning (checked against Claude's zoom grades; see scanner/spotcheck.py)
FIT_MIN = 0.6         # share of edge points on the fitted line for a side to count as traced
N_MIN = 15            # edge points needed on a side
SIDES_MIN = 3         # traced sides needed to judge the back
GLARE_MAX = 1         # sides with glare allowed before "need photos"
NUMBERS = {"good": (0.65, 0.28), "good_partial": (0.60, 0.24), "maybe": (0.50, 0.15),
           "unlikely": (0.30, 0.05), "need_photos": (0.45, 0.12)}

import cv2, numpy as np

def warp(img, q, m):
    q = np.array(q, dtype="float32")
    w = (np.linalg.norm(q[1]-q[0]) + np.linalg.norm(q[2]-q[3]))/2; h = (np.linalg.norm(q[3]-q[0]) + np.linalg.norm(q[2]-q[1]))/2
    if w > h: q = np.roll(q, -1, axis=0); w, h = h, w
    W, H = int(w*(1+2*m)), int(h*(1+2*m)); c = q.mean(0); q2 = c + (q - c)*(1+2*m)
    M = cv2.getPerspectiveTransform(q2, np.array([[0,0],[W-1,0],[W-1,H-1],[0,H-1]], dtype="float32"))
    return cv2.warpPerspective(img, M, (W, H), flags=cv2.INTER_CUBIC), M, w, h

def gold(img):
    f = img.astype(np.float32); return (f[...,2] + f[...,1])/2 - 0.6*f[...,0]

def scan(L, G, cw, e):
    """One scanline from outside (index 0) inward. Find the gold frame line (outer line of the pair), then walk
    outward across the plain dark border to the first real change: that's the card's edge. Returns (edge, frame)."""
    n = len(L)
    lo, hi = max(3, e - int(0.06*cw)), min(n-3, e + int(0.10*cw))
    if hi <= lo: return None
    k = max(7, int(0.010*cw)) | 1
    th = G - cv2.morphologyEx(G.reshape(1,-1).astype(np.float32), cv2.MORPH_OPEN, np.ones((1,k),np.uint8)).ravel()
    tmax = th[lo:hi].max()
    if tmax < 10: return None
    peaks = [i for i in range(lo+1, hi) if th[i] >= th[i-1] and th[i] >= th[i+1] and th[i] > 0.35*tmax]
    a1, a2 = int(0.012*cw), int(0.004*cw)
    for f in peaks:
        if not any(int(0.008*cw) <= q - f <= int(0.035*cw) for q in peaks): continue
        if f - a1 < 3: continue
        band = L[f-a1:f-a2]
        if band.mean() > L[f] - 15: continue          # outside the frame line must be the darker border
        med = float(np.median(band)); noise = max(1.5, float(np.std(band)))
        thr = max(10.0, 4*noise)
        lim = max(2, f - int(0.09*cw))
        start = f - max(5, int(0.008*cw))
        for j in range(start, lim, -1):
            if abs(L[j] - med) > thr and abs(L[j-1] - med) > thr:
                return j + 1, f
        return None
    return None

def fit(ts, ps):
    ts, ps = np.asarray(ts, float), np.asarray(ps, float)
    if len(ts) < 8: return None
    best = None
    rng = np.random.default_rng(1)
    for _ in range(150):
        i, j = rng.choice(len(ts), 2, replace=False)
        if ts[i] == ts[j]: continue
        A = (ps[j]-ps[i])/(ts[j]-ts[i]); B = ps[i]-A*ts[i]
        inl = np.abs(ps - (A*ts+B)) < 2.5
        if best is None or inl.sum() > best.sum(): best = inl
    A, B = np.polyfit(ts[best], ps[best], 1)
    return float(A), float(B), float(best.mean()), int(best.sum())

def measure_back(img, q, m=0.10):
    big, M, w, h = warp(img, q, m)
    H, W = big.shape[:2]
    lab = cv2.GaussianBlur(cv2.cvtColor(big, cv2.COLOR_BGR2LAB), (3,3), 0)[...,0].astype(np.float32)
    G = cv2.GaussianBlur(gold(big), (3,3), 0)
    ex, ey = int(m*w), int(m*h)
    sides = {}
    for k in 'LRTB':
        es, fs, ts = [], [], []
        if k in 'LR':
            for y in range(int(H*0.2), int(H*0.8), 4):
                Lr, Gr = (lab[y], G[y]) if k == 'L' else (lab[y, ::-1], G[y, ::-1])
                r = scan(Lr, Gr, w, ex)
                if r: es.append(r[0]); fs.append(r[1]); ts.append(y)
        else:
            for x in list(range(int(W*0.12), int(W*0.30), 4)) + list(range(int(W*0.70), int(W*0.88), 4)):
                Lc, Gc = (lab[:, x], G[:, x]) if k == 'T' else (lab[::-1, x], G[::-1, x])
                r = scan(Lc, Gc, w, ey)
                if r: es.append(r[0]); fs.append(r[1]); ts.append(x)
        fe, ff = fit(ts, es), fit(ts, fs)
        sides[k] = dict(edge=fe, frame=ff, n=len(ts), border=(float(np.median(np.array(fs)-np.array(es))) if ts else None))
    return sides, big, (w, h, m)

def centering(sides):
    def r(a, b):
        A, B = sides[a]['border'], sides[b]['border']
        if not A or not B or not sides[a]['edge'] or not sides[b]['edge'] or sides[a]['n'] < 15 or sides[b]['n'] < 15: return None
        return round(100*max(A, B)/(A+B), 1)
    return r('L','R'), r('T','B')

def draw(big, sides):
    v = big.copy(); H, W = v.shape[:2]
    for k, s in sides.items():
        for key, col in (('edge',(0,0,255)), ('frame',(0,220,255))):
            f = s[key]
            if not f: continue
            A, B = f[0], f[1]
            if k in 'LR':
                pts = [(int(A*y+B) if k=='L' else W-1-int(A*y+B), y) for y in (0, H-1)]
            else:
                pts = [(x, int(A*x+B) if k=='T' else H-1-int(A*x+B)) for x in (0, W-1)]
            cv2.line(v, pts[0], pts[1], col, 1)
    return v

def _line_pts(sides, W, H):
    """Card edge lines in image coords: returns functions x_L(y), x_R(y), y_T(x), y_B(x)."""
    L, R, T, B = (sides[k]['edge'] for k in 'LRTB')
    xL = lambda y: L[0]*y + L[1]
    xR = lambda y: W-1 - (R[0]*y + R[1])
    yT = lambda x: T[0]*x + T[1]
    yB = lambda x: H-1 - (B[0]*x + B[1])
    return xL, xR, yT, yB

def whitening(big, sides, w, rad=0.05, rim=0.007):
    """White pixels in the outermost strip of the dark back border, per side and per corner.
    Returns scores (% of rim pixels white) and, per side, whether the white is one long even line (likely light
    glinting off the edge) or spots."""
    H, W = big.shape[:2]
    if not all(sides[k]['edge'] for k in 'LRTB'): return None
    xL, xR, yT, yB = _line_pts(sides, W, H)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    inside = (xx >= xL(yy)) & (xx <= xR(yy)) & (yy >= yT(xx)) & (yy <= yB(xx))
    r = rad*w
    # corner points
    cs = {}
    for name, (fx, fy) in {'TL': (xL, yT), 'TR': (xR, yT), 'BL': (xL, yB), 'BR': (xR, yB)}.items():
        x = fx(0 if name[0]=='T' else H-1); y = fy(x)
        for _ in range(3): x = fx(y); y = fy(x)
        cs[name] = (x, y)
    m = inside.copy()
    for name, (x, y) in cs.items():
        sx = 1 if name[1]=='L' else -1; sy = 1 if name[0]=='T' else -1
        cx, cy = x + sx*r, y + sy*r
        box = ((xx - cx)*sx < 0) & ((yy - cy)*sy < 0)
        m &= ~(box & ((xx-cx)**2 + (yy-cy)**2 > r*r))
    mu = m.astype(np.uint8)
    k1 = max(1, int(0.0015*w)); k2 = max(4, int(rim*w)); k3 = int(0.016*w)
    e1 = cv2.erode(mu, np.ones((2*k1+1,)*2, np.uint8)); e2 = cv2.erode(mu, np.ones((2*k2+1,)*2, np.uint8)); e3 = cv2.erode(mu, np.ones((2*k3+1,)*2, np.uint8))
    rimz = (e1 > 0) & (e2 == 0)
    ref = (e2 > 0) & (e3 == 0)          # plain dark border just inside the rim
    Lc = cv2.cvtColor(big, cv2.COLOR_BGR2LAB)[...,0].astype(np.float32)
    out = dict(corner={}, side={}, kind={}, glare={})
    near = lambda c: (np.abs(xx - c[0]) < r*1.6) & (np.abs(yy - c[1]) < r*1.6)
    anyc = np.zeros((H, W), bool)
    for c in cs.values(): anyc |= near(c)
    zones = {'T': (yy < H*0.5) & (np.abs(yy - yT(xx)) < 0.03*w), 'B': (yy > H*0.5) & (np.abs(yy - yB(xx)) < 0.03*w),
             'L': (xx < W*0.5) & (np.abs(xx - xL(yy)) < 0.03*w), 'R': (xx > W*0.5) & (np.abs(xx - xR(yy)) < 0.03*w)}
    for k, z in zones.items():
        rr = ref & z & ~anyc
        med = float(np.median(Lc[rr])) if rr.any() else 255; sd = float(np.std(Lc[rr])) if rr.any() else 0
        out['glare'][k] = med > 120 or sd > 25
        thr = med + max(30, 3.5*sd)
        wz = rimz & z & ~anyc & (Lc > thr)
        n = int((rimz & z & ~anyc).sum()); out['side'][k] = round(100*float(wz.sum())/max(n, 1), 1)
        # long even line or spots: how much of the side's length has white on it
        ys, xs_ = np.where(wz)
        pos = ys if k in 'LR' else xs_
        span = (H if k in 'LR' else W)
        if len(pos):
            hist = np.bincount((pos*60/span).astype(int), minlength=60)[:60] > 0
            out['kind'][k] = 'line' if hist.mean() > 0.45 else 'spots'
        else:
            out['kind'][k] = 'none'
    for name, c in cs.items():
        z = near(c); side_k = name[0]
        rr = ref & z
        med = float(np.median(Lc[rr])) if rr.any() else 255; sd = float(np.std(Lc[rr])) if rr.any() else 0
        thr = med + max(30, 3.5*sd)
        n = int((rimz & z).sum()); out['corner'][name] = round(100*float(((rimz & z) & (Lc > thr)).sum())/max(n, 1), 1)
        out['glare'][name] = med > 120 or sd > 25
    out['_rim'] = rimz; out['_white'] = rimz & (Lc > 0)  # for drawing
    return out



def holder_lines(big, sides, w):
    """Clear plastic (sleeve, toploader, magnetic holder) shows up as a second straight edge just OUTSIDE the
    card's edge, parallel to it. Count the sides that have one."""
    H, W = big.shape[:2]
    lab = cv2.GaussianBlur(cv2.cvtColor(big, cv2.COLOR_BGR2LAB), (5,5), 0).astype(np.float32)
    found = []
    for k, s in sides.items():
        e = s["edge"]
        if not e: continue
        A, B = e[0], e[1]
        ts, ps, st = [], [], []
        rng = range(int(H*0.2), int(H*0.8), 4) if k in "LR" else list(range(int(W*0.15), int(W*0.85), 4))
        for t in rng:
            edge = A*t + B
            a, b = int(edge - 0.07*w), int(edge - 0.006*w)     # outward = smaller index on this scanline
            if a < 3: a = 3
            if b - a < 6: continue
            if k == "L": prof = lab[t, :, :]
            elif k == "R": prof = lab[t, ::-1, :]
            elif k == "T": prof = lab[:, t, :]
            else: prof = lab[::-1, t, :]
            d = np.linalg.norm(prof[a+2:b+2] - prof[a-2:b-2], axis=1)
            if not len(d): continue
            j = int(np.argmax(d)); ts.append(t); ps.append(a + j); st.append(float(d[j]))
        if len(ts) < 15: continue
        f = fit(ts, ps)
        if not f: continue
        strong = np.median(st)
        parallel = abs(f[0] - A) < 0.02
        if f[2] >= 0.55 and parallel and strong >= 12:
            off = float(np.median(np.array([A*t + B for t in ts]) - np.array(ps)))
            found.append((k, off / w))
    # plastic hugs the card with about the same gap on every side; a shadow or a mat's edge doesn't
    if len(found) >= 3:
        offs = sorted(o for _, o in found)
        best = max((offs[i:i+3] for i in range(len(offs)-2)), key=lambda g: -(g[-1]-g[0]))
        if best[-1] - best[0] > 0.012:
            return [k for k, _ in found][:2]
    return [k for k, _ in found]


def front_holder(img):
    """Is the FRONT shown in a sleeve/toploader? Look for the plastic's straight edge just outside the card on
    3+ sides (same test as the back), and for the card sitting inside a bigger rectangle."""
    from .precheck import find_quad, refine
    if img is None: return None
    q, _ = find_quad(img)
    if q is None: return None
    m = 0.10
    big, M, w, h = warp(img, q, m)
    H, W = big.shape[:2]
    sides = {k: dict(edge=(0.0, float(m*(w if k in "LR" else h)), 1.0, 99), n=99) for k in "LRTB"}
    hold = holder_lines(big, sides, w)
    if len(hold) >= 3: return True
    # the box found might be the toploader itself: a card-shaped box inside it
    inner = big[int(m*h):H-int(m*h), int(m*w):W-int(m*w)]
    try:
        return refine(inner) is not None and len(holder_lines(big, sides, w)) >= 2
    except Exception:
        return False


def front_photo(r):
    pc = r.get("precheck") or {}
    for i, p in enumerate(pc.get("photos") or []):
        if p.get("side") == "front" and p.get("ok"):
            return i
    return None


def back_photo(r):
    """Index (in all_images) of the photo the pre-check found the card back in."""
    pc = r.get("precheck") or {}
    for i, p in enumerate(pc.get("photos") or []):
        if p.get("side") == "back" and p.get("ok"):
            return i
    return None


def fetch(url, tries=3):
    url = re.sub(r"s-l\d+", "s-l1600", url)
    for t in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            data = urllib.request.urlopen(req, timeout=30).read()
            return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        except Exception:
            time.sleep(1 + t)
    return None


def judge(img):
    """Measure one back photo and decide the group."""
    from .precheck import find_quad
    if img is None:
        return dict(group="need_photos", why="couldn't download the back photo", asks=["Sharp front and back photos"])
    q, _ = find_quad(img)
    if q is None:
        return dict(group="need_photos", why="couldn't find the whole card in the back photo", asks=["A straight-on back photo showing the whole card"])
    sides, big, (w, h, m) = measure_back(img, q)
    good_sides = [k for k, s in sides.items() if s["edge"] and s["edge"][2] >= FIT_MIN and s["n"] >= N_MIN]
    lr, tb = centering(sides)
    wv = whitening(big, sides, w) if len(good_sides) >= SIDES_MIN and all(sides[k]["edge"] for k in "LRTB") else None
    out = dict(lr=lr, tb=tb, edges_found=len(good_sides))
    if wv is None:
        out.update(group="need_photos", why="the card's edges can't be traced (sleeve, holder, glare or blur)",
                   asks=["Back photo out of the sleeve, straight on, no glare", "Close-ups of all 4 back corners"])
        return out
    hold = holder_lines(big, sides, w)
    out["holder_sides"] = hold
    if len(hold) >= 3:
        out.update(group="need_photos", why="the card looks like it's in a sleeve or holder",
                   asks=["Back photo out of the sleeve", "Close-ups of all 4 back corners"])
        return out
    glare_sides = [k for k in "TBLR" if wv["glare"].get(k)]
    out.update(corners=wv["corner"], sides=wv["side"], kind=wv["kind"], glare=glare_sides)
    if len(glare_sides) > GLARE_MAX:
        out.update(group="need_photos", why="glare on the back hides the edges",
                   asks=["A back photo without glare (no direct light)", "Close-ups of all 4 back corners"])
        return out
    flags, asks, worst = [], [], "good"
    rank = {"good": 0, "maybe": 1, "unlikely": 2}
    def bump(level):
        nonlocal worst
        if rank[level] > rank[worst]: worst = level
    for c, v in wv["corner"].items():
        if wv["glare"].get(c): continue
        if v >= 30: bump("unlikely"); flags.append(f"white on the back {CORNER_WORDS[c]} corner"); asks.append(f"Close-up of the back {CORNER_WORDS[c]} corner")
        elif v >= 10: bump("maybe"); flags.append(f"possible white spot on the back {CORNER_WORDS[c]} corner"); asks.append(f"Close-up of the back {CORNER_WORDS[c]} corner")
    for k, v in wv["side"].items():
        if k in glare_sides or wv["kind"].get(k) == "line": continue
        if v >= 20: bump("unlikely"); flags.append(f"white along the back {SIDE_WORDS[k]} edge"); asks.append(f"Close-up of the back {SIDE_WORDS[k]} edge")
        elif v >= 6: bump("maybe"); flags.append(f"possible white specks on the back {SIDE_WORDS[k]} edge"); asks.append(f"Close-up of the back {SIDE_WORDS[k]} edge")
    for name, v in (("left/right", lr), ("top/bottom", tb)):
        if v is None: continue
        if v > 90: bump("unlikely"); flags.append(f"back {name} centering {v:.0f}/{100-v:.0f} (past PSA 9's 90/10)")
        elif v > 75: bump("maybe"); flags.append(f"back {name} centering {v:.0f}/{100-v:.0f} (past PSA 10's 75/25)")
        elif v > 68: flags.append(f"back {name} centering {v:.0f}/{100-v:.0f} (inside PSA 10's 75/25 but close)")
    partial = bool(glare_sides) or len(good_sides) < 4 or lr is None or tb is None
    if glare_sides: asks.append("A back photo without glare")
    if worst == "good":
        out["group"] = "good_partial" if partial else "good"
        asks.append(TILT)
    else:
        out["group"] = worst
    out.update(flags=flags, asks=asks)
    return out


def describe(res):
    g = res["group"]
    if g == "need_photos":
        return "GitHub: can't check - " + res.get("why", "photos too poor") + "."
    parts = []
    cs = res.get("corners") or {}
    parts.append("back corners clean" if not any("corner" in f for f in res.get("flags", [])) else None)
    parts.append("back edges clean" if not any("edge" in f for f in res.get("flags", [])) else None)
    if res.get("lr") and res.get("tb"):
        parts.append(f"back centering {res['lr']:.0f}/{100-res['lr']:.0f} and {res['tb']:.0f}/{100-res['tb']:.0f}")
    parts = [p for p in parts if p] + res.get("flags", [])
    if res.get("glare"): parts.append("glare on the " + "/".join(SIDE_WORDS[k] for k in res["glare"]))
    m = res.get("model")
    if m:
        parts = [p for p in parts if p not in ("back corners clean", "back edges clean")]
        parts.insert(0, f"{m['back_visible']}/4 back corners and " + (f"{m['front_visible']}/4 front corners clearly visible" if m["front_visible"] is not None else "no front photo") + ", raw (not in plastic)")
        return "GitHub: " + "; ".join(parts) + "."
    return "GitHub: " + "; ".join(parts) + ". Front not checked."


CORNER_WORDS4 = {"TL": "top-left", "TR": "top-right", "BR": "bottom-right", "BL": "bottom-left"}


def grade_v2(bimg, fimg):
    """Learned model + measured centering. Tested against Claude's labels on 308 cards: same group 73% of the time,
    "Good chance" vs not 80%. Rule whitening (judge) is kept only as a note: it flagged too many clean cards."""
    from .learn import judge_corners, PLASTIC_T, BACK_VISIBLE_MIN, FRONT_VISIBLE_MIN
    from .crops import corner_crops
    res = judge(bimg) if bimg is not None else dict(group="need_photos", why="couldn't download the back photo")
    bt, _ = corner_crops(bimg, "back") if bimg is not None else (None, None)
    ft, _ = corner_crops(fimg, "front") if fimg is not None else (None, None)
    m = judge_corners(bt, ft) if bt else None
    if m is None:
        return res                      # no model or no card found: rules only
    res["model"] = m
    lr, tb = res.get("lr"), res.get("tb")
    asks, flags = [], [f for f in res.get("flags", []) if "centering" in f]
    if m["plastic"] > PLASTIC_T:
        res.update(group="need_photos", why="the card looks like it's in a sleeve or holder",
                   asks=["Front and back out of the sleeve/holder", "Close-ups of all 4 front and back corners"])
        return res
    if m["back_visible"] < 2:
        res.update(group="need_photos", why="the back corners can't be seen (glare, blur, cropped or covered)",
                   asks=["Sharp back photo, straight on, no glare", "Close-ups of all 4 back corners"])
        return res
    group = "good"
    if m["back_visible"] < BACK_VISIBLE_MIN or (m["front_visible"] is not None and m["front_visible"] < FRONT_VISIBLE_MIN):
        group = "maybe"
        for n in m["back_hidden"]: asks.append(f"Close-up of the back {CORNER_WORDS4[n]} corner")
        if m["front_visible"] is not None:
            for n in m["front_hidden"]: asks.append(f"Close-up of the front {CORNER_WORDS4[n]} corner")
    if m["front_visible"] is None:
        asks.append("A sharp front photo")
    for v in (lr, tb):
        if v and v > 90: group = "unlikely"
        elif v and v > 75 and group == "good": group = "maybe"
    if any("white" in f for f in res.get("flags", [])):
        flags.append("possible white on a back corner/edge (check)")
    if group == "good": asks.append(TILT)
    res.update(group=group, flags=flags, asks=asks[:4])
    return res


def work(item):
    iid, url, furl = item
    try:
        bimg = fetch(url); fimg = fetch(furl) if furl else None
        return iid, grade_v2(bimg, fimg)
    except Exception as e:
        return iid, dict(group="need_photos", why=f"check failed ({type(e).__name__})", asks=["Sharp front and back photos"])


def todo_list(listings, force=False, ids=None):
    out = []
    for r in listings.values():
        if ids and r["id"] not in ids: continue
        if r.get("status") != "live" or r.get("excluded"): continue
        st = (r.get("precheck") or {}).get("status")
        if st not in ("pass", "needs_photos"): continue
        a = r.get("auto_grade") or {}
        if not force and a.get("v") == VERSION and a.get("photo_hash") == r.get("photo_hash"): continue
        out.append(r)
    out.sort(key=lambda r: r.get("first_seen") or "", reverse=True)   # newest first
    return out


def apply(r, res):
    g = res["group"]
    c9, c10 = NUMBERS[g]
    r["auto_grade"] = dict(v=VERSION, photo_hash=r.get("photo_hash"), group="good" if g == "good_partial" else g,
                           chance_9_plus=c9, chance_10=c10, needs_photos=(g == "need_photos"),
                           notes=describe(res), photos_needed=res.get("asks", []), lr=res.get("lr"), tb=res.get("tb"),
                           corners=res.get("corners"), sides=res.get("sides"),
                           graded_on=datetime.now(timezone.utc).strftime("%Y-%m-%d"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-minutes", type=float, default=120)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--ids", default="")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2)))
    a = ap.parse_args()
    listings = json.load(open(LISTINGS))
    ids = set(a.ids.split(",")) if a.ids else None
    todo = todo_list(listings, a.force, ids)
    if a.limit: todo = todo[:a.limit]
    items = []
    for r in todo:
        st = (r.get("precheck") or {}).get("status")
        i = back_photo(r)
        if st == "needs_photos" or i is None or i >= len(r.get("all_images") or []):
            apply(r, dict(group="need_photos", why="the back is only shown in a sleeve or holder" if st == "needs_photos" else "no usable back photo",
                          asks=["Back photo out of the sleeve", "Close-ups of all 4 back corners"]))
            continue
        fi = front_photo(r)
        furl = r["all_images"][fi] if fi is not None and fi < len(r.get("all_images") or []) else None
        items.append((r["id"], r["all_images"][i], furl))
    print(f"autograde: {len(todo)} to grade, {len(items)} back photos to check")
    t0, done = time.time(), 0
    with ProcessPoolExecutor(a.workers) as ex:
        futs = [ex.submit(work, it) for it in items]
        for f in as_completed(futs):
            iid, res = f.result(); apply(listings[iid], res); done += 1
            if done % 50 == 0:
                print(f"  {done}/{len(items)}  {time.time()-t0:.0f}s")
                json.dump(listings, open(LISTINGS, "w"), indent=1, sort_keys=True)
            if time.time() - t0 > a.max_minutes*60:
                print("  time limit reached, saving and stopping"); ex.shutdown(cancel_futures=True); break
    json.dump(listings, open(LISTINGS, "w"), indent=1, sort_keys=True)
    from collections import Counter
    c = Counter((r.get("auto_grade") or {}).get("group") for r in listings.values() if r.get("auto_grade"))
    print("autograde done:", done, "checked;", dict(c))


if __name__ == "__main__":
    main()
