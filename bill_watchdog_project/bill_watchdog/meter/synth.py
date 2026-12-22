"""Synthetic LCD (seven-segment) digit strips: the training data for the meter CNN.

Why synthetic: there is no public dataset of Pakistani meter displays, and bills carry people's
private details. A generator gives unlimited, perfectly labelled examples. To close the gap to
real photos it varies: slant, thickness, unlit "ghost" segments, small distractor text (the
"02" and "kWh" next to the digits), blur, noise, glare, contrast and JPEG compression.
Real photos are used only as a TEST set (see train.py).
"""
import io
import random

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

H, W = 32, 128            # what the CNN sees (height x width)
BLANK = 10                # CTC blank class; classes 0-9 are the digits
SEGMENTS = {              # a b c d e f g
    "0": "abcdef", "1": "bc", "2": "abdeg", "3": "abcdg", "4": "bcfg",
    "5": "acdfg", "6": "acdefg", "7": "abc", "8": "abcdefg", "9": "abcdfg",
}


def _digit(lit_draw, ghost_draw, x, y, w, h, t, on):
    """One seven-segment digit in the box (x, y, w, h); t = stroke thickness; on = lit segments."""
    m = t * 0.15
    segs = {
        "a": [(x + t / 2 + m, y), (x + w - t / 2 - m, y), (x + w - m, y + t / 2), (x + w - t / 2 - m, y + t), (x + t / 2 + m, y + t), (x + m, y + t / 2)],
        "d": [(x + t / 2 + m, y + h - t), (x + w - t / 2 - m, y + h - t), (x + w - m, y + h - t / 2), (x + w - t / 2 - m, y + h), (x + t / 2 + m, y + h), (x + m, y + h - t / 2)],
        "g": [(x + t / 2 + m, y + h / 2 - t / 2), (x + w - t / 2 - m, y + h / 2 - t / 2), (x + w - m, y + h / 2), (x + w - t / 2 - m, y + h / 2 + t / 2), (x + t / 2 + m, y + h / 2 + t / 2), (x + m, y + h / 2)],
        "f": [(x, y + t / 2 + m), (x + t / 2, y + m), (x + t, y + t / 2 + m), (x + t, y + h / 2 - t / 2 - m), (x + t / 2, y + h / 2 - m), (x, y + h / 2 - t / 2 - m)],
        "b": [(x + w - t, y + t / 2 + m), (x + w - t / 2, y + m), (x + w, y + t / 2 + m), (x + w, y + h / 2 - t / 2 - m), (x + w - t / 2, y + h / 2 - m), (x + w - t, y + h / 2 - t / 2 - m)],
        "e": [(x, y + h / 2 + t / 2 + m), (x + t / 2, y + h / 2 + m), (x + t, y + h / 2 + t / 2 + m), (x + t, y + h - t / 2 - m), (x + t / 2, y + h - m), (x, y + h - t / 2 - m)],
        "c": [(x + w - t, y + h / 2 + t / 2 + m), (x + w - t / 2, y + h / 2 + m), (x + w, y + h / 2 + t / 2 + m), (x + w, y + h - t / 2 - m), (x + w - t / 2, y + h - m), (x + w - t, y + h - t / 2 - m)],
    }
    for name, pts in segs.items():
        (lit_draw if name in on else ghost_draw).polygon(pts, fill=255)


def _label(rng):
    n_int = rng.choices([4, 5, 6], [0.1, 0.78, 0.12])[0]
    n_dec = rng.choices([0, 1, 2, 3], [0.05, 0.1, 0.45, 0.4])[0]
    return "".join(rng.choice("0123456789") for _ in range(n_int + n_dec)), n_int


def make_sample(seed, hard=None, wide=False):
    """One (image[H, W] float32 in 0..1, label string, hardness). `hard` scales the amount of damage;
    None = pick one of four levels at random so training sees clean and badly damaged images.
    wide=True uses broader ranges chosen after looking at real meter photographs: more rotation, digits that
    fill more of the frame and are narrower and thinner, wider gaps, dark frame edges, stronger blur."""
    rng = random.Random(seed)
    if hard is None:
        hard = rng.choice([0.1, 0.35, 0.6, 0.9])
    nrng = np.random.default_rng(seed)
    S = 4                                           # draw at 4x, then shrink: smooth edges
    cw, ch = W * S, H * S
    label, n_int = _label(rng)
    n = len(label)
    lit_layer, ghost_layer = Image.new("L", (cw * 2, ch * 2), 0), Image.new("L", (cw * 2, ch * 2), 0)
    ld, gd = ImageDraw.Draw(lit_layer), ImageDraw.Draw(ghost_layer)

    # slant + small rotation are chosen FIRST so the digits can be placed with enough margin that
    # every labelled digit stays fully inside the image (a label for an unseen digit would poison training)
    shear = rng.uniform(0.0, 0.45 if wide else 0.34)
    rot = rng.uniform(-9, 9) * (0.4 + 0.6 * hard) if wide else rng.uniform(-3, 3) * hard * 2
    sin_a = float(np.sin(np.deg2rad(rot)))

    strip_w = rng.uniform(0.6, 0.97 if wide else 0.9) * cw
    digit_h = rng.uniform(0.55, 0.95) * ch if wide else rng.uniform(0.5, 0.8) * ch
    gap = rng.uniform(0.18, 0.75 if wide else 0.4)
    has_dot = n > n_int
    dot_w = 0.35 if has_dot else 0
    dw = strip_w / (n + gap * (n - 1) + dot_w)      # digit width
    dw = min(dw, digit_h * (rng.uniform(0.32, 0.7) if wide else rng.uniform(0.45, 0.75)))
    total = n * dw + (n - 1) * gap * dw + dot_w * dw
    mx = shear * digit_h / 2 + 6                     # sideways shift caused by the slant
    my = abs(sin_a) * total / 2 + 6                  # up/down shift caused by the rotation
    digit_h = min(digit_h, ch - 2 * my)
    x0 = cw // 2 + mx + max(0.0, cw - total - 2 * mx) * rng.uniform(0.0, 1.0)
    y0 = ch // 2 + my + max(0.0, ch - digit_h - 2 * my) * rng.uniform(0.0, 1.0)
    thick = digit_h * (rng.uniform(0.07, 0.22) if wide else rng.uniform(0.11, 0.2))
    x = x0
    for i, c in enumerate(label):
        _digit(ld, gd, x, y0, dw, digit_h, thick, SEGMENTS[c])
        x += dw + gap * dw
        if has_dot and i == n_int - 1:
            ld.rectangle([x - gap * dw * 0.6, y0 + digit_h - thick * 0.9, x - gap * dw * 0.6 + thick, y0 + digit_h], fill=255)
            x += dot_w * dw
    # distractors: small "02" before the digits, "kWh"-like blobs after, a top caption
    if rng.random() < 0.6 and x0 - cw // 2 > dw * 3:
        sh = digit_h * rng.uniform(0.25, 0.38)
        sx = x0 - sh * 1.7
        for k in range(2):
            _digit(ld, gd, sx + k * sh * 0.75, y0 + digit_h - sh, sh * 0.55, sh, sh * 0.15, SEGMENTS[rng.choice("0123456789")])
    if rng.random() < 0.6:
        bx = x0 + total + rng.uniform(0.2, 0.6) * dw
        for k in range(3):
            ld.rectangle([bx + k * dw * 0.4, y0 + digit_h * 0.78, bx + k * dw * 0.4 + dw * 0.28, y0 + digit_h], fill=255)
    if rng.random() < 0.4:
        for k in range(rng.randint(1, 3)):
            tx = x0 + rng.uniform(0, total * 0.6) + k * dw
            ld.rectangle([tx, y0 - digit_h * 0.3, tx + dw * 0.3, y0 - digit_h * 0.12], fill=255)

    yc, xc = y0 + digit_h / 2, cw                    # shear / rotate about the middle of the digits
    def warp(layer):
        coeffs = (1, shear, -shear * yc, sin_a, 1, -sin_a * xc)
        return layer.transform(layer.size, Image.AFFINE, coeffs, resample=Image.BICUBIC)
    lit_img, ghost_img = warp(lit_layer), warp(ghost_layer)
    box = (cw // 2, ch // 2, cw // 2 + cw, ch // 2 + ch)
    lit_a = np.asarray(lit_img.crop(box), dtype=np.float32) / 255
    ghost_a = np.asarray(ghost_img.crop(box), dtype=np.float32) / 255

    # background + ink
    bg_level = rng.uniform(0.45, 0.88)
    yy, xx = np.mgrid[0:ch, 0:cw].astype(np.float32)
    grad = (xx / cw - 0.5) * rng.uniform(-0.25, 0.25) * (0.5 + hard) + (yy / ch - 0.5) * rng.uniform(-0.2, 0.2) * (0.5 + hard)
    img = bg_level + grad
    ink = rng.uniform(0.35, 0.8)
    ghost_k = rng.uniform(0.0, 0.3 if wide else 0.2) * (0.4 + hard)
    img = img - ink * bg_level * lit_a - ghost_k * ghost_a
    # frame edge / shadow bars near the borders
    if rng.random() < 0.5:
        e = int(rng.uniform(0.02, 0.08) * ch)
        img[:e, :] *= rng.uniform(0.55, 0.9)
    if rng.random() < 0.3:
        img[-int(rng.uniform(0.02, 0.07) * ch):, :] *= rng.uniform(0.55, 0.9)
    if wide:                                          # dark frame edges of the LCD window, on any side
        for side in range(4):
            if rng.random() < 0.45:
                t, f = rng.uniform(0.03, 0.1), rng.uniform(0.35, 0.8)
                if side == 0: img[: int(t * ch), :] *= f
                elif side == 1: img[-int(t * ch):, :] *= f
                elif side == 2: img[:, : int(t * cw * 0.5)] *= f
                else: img[:, -int(t * cw * 0.5):] *= f
    # glare: a bright soft blob over part of the display
    if rng.random() < 0.35 * (0.5 + hard):
        gx, gy = rng.uniform(0, cw), rng.uniform(0, ch)
        r = rng.uniform(0.15, 0.4) * cw
        img += rng.uniform(0.1, 0.35) * np.exp(-(((xx - gx) / r) ** 2 + ((yy - gy) / (r * 0.5)) ** 2))

    im = Image.fromarray((np.clip(img, 0, 1) * 255).astype(np.uint8))
    im = im.filter(ImageFilter.GaussianBlur(rng.uniform(0.0, 4.5 if wide else 3.2) * hard * S / 2))
    im = im.resize((W, H), Image.LANCZOS)
    a = np.asarray(im, dtype=np.float32) / 255
    a = (a - 0.5) * (rng.uniform(0.3, 1.2) if wide else rng.uniform(0.55, 1.15)) + 0.5 + rng.uniform(-0.12, 0.12)       # contrast / brightness
    a += nrng.normal(0, rng.uniform(0.0, 0.07) * (0.5 + hard), a.shape)
    im = Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8))
    if rng.random() < 0.7:                                                          # JPEG compression
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=rng.randint(25, 90))
        im = Image.open(io.BytesIO(buf.getvalue()))
    return np.asarray(im, dtype=np.float32) / 255, label, hard


def make_dataset(n, seed0=0, hard=None, wide=False):
    """n samples: images (n, H, W, 1), padded integer labels (n, 10) with -1 padding,
    label strings, and the hardness of each sample."""
    X = np.zeros((n, H, W, 1), np.float32)
    Y = np.full((n, 10), -1, np.int32)
    labels, hardness = [], np.zeros(n, np.float32)
    for i in range(n):
        img, lab, h = make_sample(seed0 + i, hard, wide)
        X[i, :, :, 0] = img
        Y[i, :len(lab)] = [int(c) for c in lab]
        labels.append(lab)
        hardness[i] = h
    return X, Y, labels, hardness
