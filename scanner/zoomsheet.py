"""Zoom sheet for photo grading: one image per listing showing the whole card, all 4 corners magnified,
the borders side by side at the same scale (to judge centering against PSA's limits), and the 4 back edges
stretched into long strips (to spot whitening). Claude looks at these sheets when grading (see GRADING.md).

    python -m scanner.zoomsheet <folder with to_grade.json and photos/> <listing id> <out.jpg> [front_n back_n]
    python -m scanner.zoomsheet <folder> --all <out folder>     # every listing in to_grade.json
"""
import json, os, sys
import cv2
import numpy as np
from PIL import Image, ImageDraw
from . import precheck as P

def _warp(img, q, W, H, m):
    q = np.array(q, dtype="float32"); c = q.mean(0); q2 = c + (q - c) * (1 + 2*m)
    M = cv2.getPerspectiveTransform(q2, np.array([[0,0],[W-1,0],[W-1,H-1],[0,H-1]], dtype="float32"))
    return cv2.warpPerspective(img, M, (W, H), flags=cv2.INTER_CUBIC)


def _size(q):
    q = np.array(q, dtype="float32")
    w = (np.linalg.norm(q[1]-q[0]) + np.linalg.norm(q[2]-q[3]))/2; h = (np.linalg.norm(q[3]-q[0]) + np.linalg.norm(q[2]-q[1]))/2
    return w, h

def corner_tiles(img, q, size=250, pad=0.13):
    q = np.array(q, dtype="float32"); w = np.linalg.norm(q[1]-q[0]); s = int(pad*w); H, W = img.shape[:2]; t=[]
    for (x, y) in q:
        x, y = int(x), int(y); c = img[max(0,y-s):min(H,y+s), max(0,x-s):min(W,x+s)]
        t.append(cv2.resize(c, (size, size), interpolation=cv2.INTER_CUBIC))
    return np.vstack([np.hstack(t[:2]), np.hstack([t[3], t[2]])])
def big_warp(img, q, m=0.07):
    w, h = _size(q); qq = np.array(q, dtype="float32")
    if w > h: qq = np.roll(qq, -1, axis=0); w, h = h, w
    return _warp(img, qq, int(w*(1+2*m)), int(h*(1+2*m)), m)
def centering_view(big):
    """Left-middle and right-middle borders side by side, top and bottom borders stacked, all at the same scale."""
    h, w = big.shape[:2]; cw = int(w*0.20); ch = int(h*0.15)
    L = big[int(h*.42):int(h*.58), :cw]; R = big[int(h*.42):int(h*.58), w-cw:]
    T = big[:ch, int(w*.08):int(w*.40)]; B = big[h-ch:, int(w*.08):int(w*.40)]
    sc = 2.0
    L = cv2.resize(L, None, fx=sc, fy=sc); R = cv2.resize(R, None, fx=sc, fy=sc)
    T = cv2.resize(T, None, fx=sc, fy=sc); B = cv2.resize(B, None, fx=sc, fy=sc)
    lr = np.hstack([L, np.full((L.shape[0], 8, 3), 255, np.uint8), R])
    tb = np.vstack([T, np.full((8, T.shape[1], 3), 255, np.uint8), B])
    Wt = max(lr.shape[1], tb.shape[1])
    pad = lambda a: np.hstack([a, np.full((a.shape[0], Wt-a.shape[1], 3), 255, np.uint8)])
    return np.vstack([pad(lr), np.full((8, Wt, 3), 255, np.uint8), pad(tb)])
def edge_bars(big, Wout=1400, m=0.07):
    h, w = big.shape[:2]; ox, oy = int(w*m/(1+2*m)), int(h*m/(1+2*m)); s = int(0.06*w)
    T = big[max(0,oy-s//2):oy+s, :]; B = cv2.rotate(big[h-oy-s:h-oy+s//2, :], cv2.ROTATE_180)
    L = cv2.rotate(big[:, max(0,ox-s//2):ox+s], cv2.ROTATE_90_CLOCKWISE); R = cv2.rotate(big[:, w-ox-s:w-ox+s//2], cv2.ROTATE_90_COUNTERCLOCKWISE)
    out = []
    for x in (T, B, L, R):
        out.append(cv2.resize(x, (Wout, max(40, int(x.shape[0]*Wout/x.shape[1]*1.7))), interpolation=cv2.INTER_CUBIC)); out.append(np.full((6, Wout, 3), 255, np.uint8))
    return np.vstack(out[:-1])
def fit(a, H):
    return cv2.resize(a, (int(a.shape[1]*H/a.shape[0]), H))
def make(base, iid, title, out, front_n=None, back_n=None):
    tg = {r['id']: r for r in json.load(open(os.path.join(base,'to_grade.json')))['listings']}
    r = tg[iid]; pp = r.get('precheck_photos') or []
    fn = front_n or next((p['n'] for p in pp if p['side']=='front'), 1)
    bn = back_n or next((p['n'] for p in pp if p['side']=='back'), 2)
    d = os.path.join(base, 'photos', iid.replace('|','_')); blocks = []
    for side, n in (('FRONT', fn), ('BACK', bn)):
        img = cv2.imread(os.path.join(d, f'{n}.jpg'))
        if img is None: blocks.append((f'{side} photo {n}: missing', None)); continue
        q, _ = P.find_quad(img)
        if q is None: blocks.append((f'{side} photo {n}: card not found', fit(img, 500))); continue
        ct = corner_tiles(img, q); big = big_warp(img, q)
        row = np.hstack([fit(big, 500), np.full((500,6,3),255,np.uint8), ct])
        blocks.append((f'{side} photo {n}: whole card | 4 corners zoomed (TL TR / BL BR)', row))
        cv_ = centering_view(big)
        blocks.append((f'{side} centering at equal scale: [left-middle | right-middle] then [top] over [bottom]', fit(cv_, 420) if cv_.shape[0] > 420 else cv_))
        if side == 'BACK': blocks.append(('BACK edges zoomed (top, bottom, left, right; outer edge toward the top of each bar)', edge_bars(big)))
    Wm = max(b.shape[1] for _, b in blocks if b is not None)
    canvas = Image.new('RGB', (Wm, sum((b.shape[0] if b is not None else 0)+20 for _, b in blocks)+22), 'white')
    dr = ImageDraw.Draw(canvas); dr.text((4,4), title, fill='black'); y = 22
    for lab, b in blocks:
        dr.text((4, y+3), lab, fill='black'); y += 20
        if b is not None: canvas.paste(Image.fromarray(cv2.cvtColor(b, cv2.COLOR_BGR2RGB)), (0, y)); y += b.shape[0]
    if canvas.width > 1050: canvas = canvas.resize((1050, int(canvas.height*1050/canvas.width)), Image.LANCZOS)
    canvas.save(out, quality=85)


def main():
    a = sys.argv[1:]
    if len(a) >= 3 and a[1] == "--all":
        base, out = a[0], a[2]; os.makedirs(out, exist_ok=True)
        L = json.load(open(os.path.join(base, "to_grade.json")))["listings"]
        for i, r in enumerate(L, 1):
            f = os.path.join(out, r["id"].replace("|", "_") + ".jpg")
            try:
                make(base, r["id"], f"{i}. {r['card']} ${r['total']}", f); print("ok", f)
            except Exception as e:
                print("failed", r["id"], e)
        return
    base, iid, out = a[0], a[1], a[2]
    fn = int(a[3]) if len(a) > 3 else None; bn = int(a[4]) if len(a) > 4 else None
    make(base, iid, iid, out, fn, bn); print("ok", out)


if __name__ == "__main__":
    main()
