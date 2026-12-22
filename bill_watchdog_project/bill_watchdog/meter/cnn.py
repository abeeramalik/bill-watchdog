"""Run the trained meter CNN with NumPy only (no TensorFlow needed, any Python version).

The network (trained in train.py) is a plain convolutional network:
    4 x [3x3 convolution + ReLU (+ max-pool)]  ->  one 11-way score per image column  ->  CTC decoding
CTC lets it read a variable number of digits without cutting the image into single digits first.
Batch-normalisation layers were folded into the convolutions when the weights were exported.
"""
import os

import numpy as np
from PIL import Image

H, W = 32, 128
BLANK = 10
WEIGHTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "weights")
WEIGHTS_V1 = os.path.join(WEIGHTS_DIR, "meter_cnn.npz")        # first model: original-style synthetic data
WEIGHTS = os.path.join(WEIGHTS_DIR, "meter_cnn_v2.npz")        # default: v1 fine-tuned on the broader "wide" style
POOLS = [(2, 2), (2, 2), (2, 1), (2, 1)]
_cache = {}


def normalize(x):
    """Per-image standardisation: makes the CNN indifferent to brightness and contrast."""
    x = np.asarray(x, np.float32)
    axes = tuple(range(x.ndim - 3, x.ndim)) if x.ndim >= 3 else None
    mean = x.mean(axis=axes, keepdims=True)
    std = x.std(axis=axes, keepdims=True)
    return (x - mean) / (std + 1e-3)


def load_weights(path=WEIGHTS):
    if path not in _cache:
        if not os.path.exists(path):
            raise FileNotFoundError("meter CNN weights not found; train them with "
                                    "`python -m bill_watchdog.meter.train` (see docs/CNN_TRAINING.md)")
        _cache[path] = dict(np.load(path))
    return _cache[path]


def _conv3x3(x, w, b):
    xp = np.pad(x, ((1, 1), (1, 1), (0, 0)))
    win = np.lib.stride_tricks.sliding_window_view(xp, (3, 3), axis=(0, 1))     # (H, W, C, 3, 3)
    return np.einsum("hwcij,ijco->hwo", win, w, optimize=True) + b


def _maxpool(x, ph, pw):
    h, w, c = x.shape
    return x[:h // ph * ph, :w // pw * pw].reshape(h // ph, ph, w // pw, pw, c).max(axis=(1, 3))


def logits(img, weights=None):
    """img: (32, 128) or (32, 128, 1) already normalised -> (32, 11) scores, one row per image column."""
    p = weights or load_weights()
    x = np.asarray(img, np.float32).reshape(H, W, 1)
    for i, (ph, pw) in enumerate(POOLS, 1):
        x = _maxpool(np.maximum(_conv3x3(x, p[f"w{i}"], p[f"b{i}"]), 0), ph, pw)
    cols = x.transpose(1, 0, 2).reshape(x.shape[1], -1)                           # (T, H' * C)
    return cols @ p["wd"] + p["bd"]


def softmax(z):
    e = np.exp(z - z.max(axis=-1, keepdims=True))
    return e / e.sum(axis=-1, keepdims=True)


def decode(scores):
    """Greedy CTC decoding: best class per column, merge repeats, drop blanks.
    Returns (digit string, confidence 0..1 = the weakest emitted digit, per-digit confidences)."""
    prob = softmax(scores)
    best, conf = prob.argmax(axis=1), prob.max(axis=1)
    out, confs, prev = [], [], BLANK
    for k, c in zip(best, conf):
        if k != BLANK and k != prev:
            out.append(str(int(k)))
            confs.append(float(c))
        elif k != BLANK and out:
            confs[-1] = max(confs[-1], float(c))
        prev = k
    return "".join(out), (min(confs) if confs else 0.0), confs


def to_input(image):
    """Any PIL image / array -> normalised (32, 128) CNN input."""
    if not isinstance(image, Image.Image):
        arr = np.asarray(image)
        image = Image.fromarray(arr if arr.dtype == np.uint8 else (np.clip(arr, 0, 1) * 255).astype(np.uint8))
    g = image.convert("L").resize((W, H), Image.LANCZOS)
    return normalize(np.asarray(g, np.float32) / 255)


def read_strip(image, weights=None):
    """Read the digits in a cropped strip image. Returns (digits, confidence, per-digit confidences)."""
    return decode(logits(to_input(image), weights))
