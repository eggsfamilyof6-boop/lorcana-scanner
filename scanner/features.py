"""Image features for the learned grader: a standard pretrained image model (MobileNetV2, ImageNet) turns each
224x224 corner cutout into 1,280 numbers that describe what's in it (edges, shine, texture, colors). A small
classifier trained on Claude's labels (scanner/learn.py) then reads those numbers."""
import os
import cv2, numpy as np

MODEL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "models", "mobilenetv2-features.onnx")
_SESS = None
MEAN = np.array([0.485, 0.456, 0.406], np.float32); STD = np.array([0.229, 0.224, 0.225], np.float32)


def session():
    global _SESS
    if _SESS is None:
        import onnxruntime as ort
        o = ort.SessionOptions(); o.intra_op_num_threads = 2
        _SESS = ort.InferenceSession(MODEL, o, providers=["CPUExecutionProvider"])
    return _SESS


def embed(tiles):
    """tiles: list of BGR 224x224 images -> (n, 1280) array."""
    if not tiles: return np.zeros((0, 1280), np.float32)
    x = np.stack([cv2.cvtColor(cv2.resize(t, (224, 224)), cv2.COLOR_BGR2RGB).astype(np.float32)/255.0 for t in tiles])
    x = ((x - MEAN)/STD).transpose(0, 3, 1, 2).astype(np.float32)
    s = session(); out = []
    for i in range(0, len(x), 32):
        out.append(s.run(None, {s.get_inputs()[0].name: x[i:i+32]})[0].reshape(len(x[i:i+32]), -1))
    return np.concatenate(out)
