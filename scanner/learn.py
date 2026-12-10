"""Learned part of the free GitHub grader (trained on Claude's labels in data/labels.json).

Two small models read the 1,280 image numbers (scanner/features.py) of each corner cutout (scanner/crops.py):
  plastic   - is the card in a sleeve, toploader, card saver or magnetic holder? (averaged over the card's corners)
  visible   - can this corner actually be seen (not hidden by glare, plastic, a stand, a finger, cropped off)?
Whitening is still measured by rules in autograde.py; the model needs more whitened examples first.

    python -m scanner.learn train     # retrain from models/train_embeddings.npz + data/labels.json -> models/grader.json
    python -m scanner.learn test      # 5-fold check against Claude's labels

Saved as plain numbers (JSON), no pickles.
"""
import json, os, sys
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL = os.path.join(ROOT, "models", "grader.json")
TRAIN = os.path.join(ROOT, "models", "train_embeddings.npz")
LABELS = os.path.join(ROOT, "data", "labels.json")
_M = None
# card decision thresholds, tuned against Claude's labels (see test())
PLASTIC_T = 0.45      # average plastic score above this -> in a holder
BACK_VISIBLE_MIN = 4  # back corners that must be visible for "Good chance"
FRONT_VISIBLE_MIN = 3


def _fit(X, y, C):
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler
    s = StandardScaler().fit(X)
    m = LogisticRegression(C=C, max_iter=4000, class_weight="balanced").fit(s.transform(X), y)
    return dict(mean=s.mean_.tolist(), scale=s.scale_.tolist(), coef=m.coef_[0].tolist(), b=float(m.intercept_[0]))


def _prob(m, X):
    z = ((X - np.array(m["mean"])) / np.array(m["scale"])) @ np.array(m["coef"]) + m["b"]
    return 1 / (1 + np.exp(-z))


def _targets():
    d = np.load(TRAIN, allow_pickle=False)
    X, ids, sides, names = d["X"].astype(np.float32), d["ids"], d["sides"], d["names"]
    L = json.load(open(LABELS))
    keep = np.array([i in L for i in ids])
    X, ids, sides, names = X[keep], ids[keep], sides[keep], names[keep]
    plastic = np.array([L[i]["plastic"] for i in ids])
    visible = np.array([L[i][s][n] != "u" for i, s, n in zip(ids, sides, names)]).astype(int)
    return X, ids, plastic, visible


def train():
    X, ids, plastic, visible = _targets()
    out = dict(v=1, n_cards=int(len(set(ids))), n_tiles=int(len(ids)),
               plastic=_fit(X, plastic, 0.02), visible=_fit(X, visible, 0.02))
    json.dump(out, open(MODEL, "w"))
    print(f"trained on {out['n_cards']} cards / {out['n_tiles']} corners -> {MODEL}")


def test():
    from sklearn.model_selection import GroupKFold
    X, ids, plastic, visible = _targets()
    g = np.unique(ids, return_inverse=True)[1]
    for name, y in (("plastic", plastic), ("visible", visible)):
        p = np.zeros(len(y))
        for tr, te in GroupKFold(5).split(X, y, g):
            p[te] = _prob(_fit(X[tr], y[tr], 0.02), X[te])
        if name == "plastic":
            cards = {}
            for i, v in zip(ids, p): cards.setdefault(i, []).append(v)
            lab = dict(zip(ids, plastic))
            print("plastic: card accuracy", round(np.mean([(np.mean(v) > PLASTIC_T) == bool(lab[i]) for i, v in cards.items()]), 3))
        else:
            print("visible: corner accuracy", round(np.mean((p > 0.5) == y), 3))


def model():
    global _M
    if _M is None:
        _M = json.load(open(MODEL)) if os.path.exists(MODEL) else False
    return _M or None


def judge_corners(back_tiles, front_tiles):
    """-> dict(plastic=score, back_visible=n of 4, front_visible=n of 4 or None) or None if no model."""
    m = model()
    if not m or not back_tiles: return None
    from .features import embed
    tiles = list(back_tiles) + list(front_tiles or [])
    E = embed(tiles)
    pl = float(np.mean(_prob(m["plastic"], E)))
    vis = _prob(m["visible"], E) > 0.5
    nb = int(vis[:len(back_tiles)].sum())
    nf = int(vis[len(back_tiles):].sum()) if front_tiles else None
    return dict(plastic=round(pl, 3), back_visible=nb, front_visible=nf,
                back_hidden=[n for n, v in zip(("TL", "TR", "BR", "BL"), vis[:4]) if not v],
                front_hidden=[n for n, v in zip(("TL", "TR", "BR", "BL"), vis[4:8]) if not v] if front_tiles else [])


if __name__ == "__main__":
    {"train": train, "test": test}[(sys.argv[1:] or ["train"])[0]]()
