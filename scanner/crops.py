"""Corner cutouts for the learned grader: 4 corners of the card back and 4 of the front, each a square that
holds the corner itself plus a little of what's around it (background, or the sleeve/holder if there is one).

Back corners come from the measured card edges (scanner/autograde.measure_back) when they can be traced,
otherwise from the rough card outline. Each cutout is SIZE x SIZE pixels.
"""
import cv2, numpy as np

SIZE = 224
NAMES = ("TL", "TR", "BR", "BL")


def _corner_tiles(img, pts, w, out=SIZE, inside=0.15, outside=0.07):
    """pts: 4 corner points (TL, TR, BR, BL) in image coords. w: card width in px."""
    tiles = []
    H, W = img.shape[:2]
    for (x, y), (sx, sy) in zip(pts, ((1, 1), (-1, 1), (-1, -1), (1, -1))):
        # square from `outside` beyond the corner to `inside` into the card
        x0, x1 = sorted((x - sx*outside*w, x + sx*inside*w)); y0, y1 = sorted((y - sy*outside*w, y + sy*inside*w))
        src = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], dtype="float32")
        M = cv2.getPerspectiveTransform(src, np.array([[0, 0], [out-1, 0], [out-1, out-1], [0, out-1]], dtype="float32"))
        t = cv2.warpPerspective(img, M, (out, out), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_CONSTANT)
        # turn every corner so it points to the top-left (same view for the model)
        if sx == -1: t = cv2.flip(t, 1)
        if sy == -1: t = cv2.flip(t, 0)
        tiles.append(t)
    return tiles


def card_corners(img, side):
    """(4 corner points TL,TR,BR,BL, card width, how found) or None."""
    from .precheck import find_quad
    q, _ = find_quad(img)
    if q is None: return None
    q = np.array(q, dtype="float32")
    w = (np.linalg.norm(q[1]-q[0]) + np.linalg.norm(q[2]-q[3]))/2; h = (np.linalg.norm(q[3]-q[0]) + np.linalg.norm(q[2]-q[1]))/2
    if w > h: q = np.roll(q, -1, axis=0); w, h = h, w
    if side == "back":
        try:
            from .autograde import measure_back
            sides, big, (cw, ch, m) = measure_back(img, q)
            if all(sides[k]["edge"] for k in "LRTB"):
                H, W = big.shape[:2]
                L, R, T, B = (sides[k]["edge"] for k in "LRTB")
                xL = lambda y: L[0]*y + L[1]; xR = lambda y: W-1 - (R[0]*y + R[1])
                yT = lambda x: T[0]*x + T[1]; yB = lambda x: H-1 - (B[0]*x + B[1])
                pts = []
                for fx, fy in ((xL, yT), (xR, yT), (xR, yB), (xL, yB)):
                    x, y = W/2, H/2
                    for _ in range(4): y = fy(x); x = fx(y)
                    pts.append((x, y))
                # map back from the warped (margin) image to the photo
                c = q.mean(0); q2 = c + (q - c)*(1 + 2*m)
                Mi = cv2.getPerspectiveTransform(np.array([[0, 0], [W-1, 0], [W-1, H-1], [0, H-1]], dtype="float32"), q2)
                p = cv2.perspectiveTransform(np.array([pts], dtype="float32"), Mi)[0]
                return [tuple(v) for v in p], float(w), "edges"
        except Exception:
            pass
    return [tuple(v) for v in q], float(w), "outline"


def corner_crops(img, side):
    cc = card_corners(img, side) if img is not None else None
    if not cc: return None, None
    pts, w, how = cc
    return _corner_tiles(img, pts, w), how
