"""Find the row of big meter digits inside a bill page or a photo of a meter (NumPy + Pillow only).

Idea: digits on an LCD are the biggest dark strokes in the picture. We
  1. threshold against the local brightness (copes with shadows and uneven light),
  2. merge the separate segments of each digit,
  3. label connected blobs (our own small union-find, no extra library),
  4. keep blobs of digit size and shape, and
  5. choose the horizontal row that holds the most digit ink.
The result is a cropped strip that can be given to the CNN.
"""
import numpy as np
from PIL import Image, ImageFilter

DOWN = 3                                  # work on a 3x smaller copy: fast, and still enough detail


def label_components(mask):
    """Connected blobs (4-neighbourhood) of a boolean mask. Returns (labels, number_of_blobs)."""
    h, w = mask.shape
    labels = np.zeros((h, w), np.int32)
    parent = [0]

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    prev = []                                         # runs of the previous row: (start, end, label)
    for y in range(h):
        row = mask[y].astype(np.int8)
        edges = np.diff(np.concatenate(([0], row, [0])))
        starts, ends = np.where(edges == 1)[0], np.where(edges == -1)[0]
        cur = []
        for s, e in zip(starts, ends):
            lab = 0
            for ps, pe, pl in prev:
                if ps < e and pe > s:                 # touches a run in the row above
                    if lab == 0:
                        lab = find(pl)
                    else:
                        ra, rb = find(lab), find(pl)
                        if ra != rb:
                            parent[rb] = ra
            if lab == 0:
                lab = len(parent)
                parent.append(lab)
            labels[y, s:e] = lab
            cur.append((s, e, lab))
        prev = cur
    roots = np.array([find(i) for i in range(len(parent))], np.int32)
    labels = roots[labels]
    uniq, inv = np.unique(labels, return_inverse=True)
    return inv.reshape(labels.shape).astype(np.int32), len(uniq) - 1


def _blobs(gray, merge=5):
    """Dark-stroke blobs: list of (x0, y0, x1, y1, ink_pixels). `merge` = how strongly segments are joined."""
    img = Image.fromarray(gray.astype(np.uint8))
    local = np.asarray(img.filter(ImageFilter.BoxBlur(max(8, gray.shape[0] // 12))), np.float32)
    dark = (gray < local - 22).astype(np.uint8) * 255
    dark = np.asarray(Image.fromarray(dark).filter(ImageFilter.MaxFilter(merge)).filter(ImageFilter.MinFilter(3)))  # join segments
    labels, n = label_components(dark > 0)
    out = []
    for k in range(1, n + 1):
        ys, xs = np.where(labels == k)
        out.append((xs.min(), ys.min(), xs.max() + 1, ys.max() + 1, len(xs)))
    return out


def _digit_cluster(g, rh):
    """Path 1: the digits come out as separate blobs; take the row with the most digit ink."""
    cands = [b for b in _blobs(g, merge=3)
             if 0.04 * rh <= b[3] - b[1] <= 0.30 * rh and 0.12 * (b[3] - b[1]) <= b[2] - b[0] <= 1.1 * (b[3] - b[1])
             and b[4] / ((b[2] - b[0]) * (b[3] - b[1])) > 0.12]
    best = None
    for c in cands:
        yc, hc = (c[1] + c[3]) / 2, c[3] - c[1]
        row = [d for d in cands if abs((d[1] + d[3]) / 2 - yc) < 0.3 * hc and 0.7 * hc < d[3] - d[1] < 1.4 * hc]
        score = (len(row), sum(d[4] for d in row))
        if best is None or score > best[0]:
            best = (score, row)
    return (best[1], len(best[1])) if best and best[0][0] >= 4 else None


def _merged_row(g, rh):
    """Path 2: neighbouring digits joined into one wide blob. A digit row is wide (2-9 times its
    height), fairly solid, and taller than ordinary text; take the tallest such blob."""
    cands = [b for b in _blobs(g, merge=5)
             if 0.06 * rh <= b[3] - b[1] <= 0.22 * rh
             and 2.0 <= (b[2] - b[0]) / (b[3] - b[1]) <= 9.0
             and b[4] / ((b[2] - b[0]) * (b[3] - b[1])) > 0.45]
    if not cands:
        return None
    best = max(cands, key=lambda b: (b[3] - b[1], b[4]))
    est = int(round((best[2] - best[0]) / ((best[3] - best[1]) * 0.62)))      # digits are about 0.62 x as wide as tall
    return [best], est


def find_digit_strip(image, roi=None, min_digits=4):
    """image: PIL image of a bill page or a meter photo.
    roi: optional (left, top, right, bottom) as fractions of the image (e.g. the bill's right column).
    Returns (crop PIL image, box in original pixels, number of digit blobs) or None."""
    W, H = image.size
    l, t, r, b = roi or (0, 0, 1, 1)
    box = (int(l * W), int(t * H), int(r * W), int(b * H))
    region = image.crop(box).convert("L")
    small = region.resize((max(1, region.width // DOWN), max(1, region.height // DOWN)), Image.LANCZOS)
    g = np.asarray(small, np.float32)
    rh = g.shape[0]
    row = _digit_cluster(g, rh) or _merged_row(g, rh)
    if row is None or row[1] < min_digits:
        return None
    row, count = row[0], row[1]
    x0, x1 = min(d[0] for d in row), max(d[2] for d in row)
    y0, y1 = min(d[1] for d in row), max(d[3] for d in row)
    padx, pady = 0.30 * (x1 - x0), 0.60 * (y1 - y0)
    X0, X1 = max(0, x0 - padx), min(small.width, x1 + padx)
    Y0, Y1 = max(0, y0 - pady), min(small.height, y1 + pady)
    orig = (box[0] + int(X0 * DOWN), box[1] + int(Y0 * DOWN), box[0] + int(X1 * DOWN), box[1] + int(Y1 * DOWN))
    crop = image.crop(orig)
    if not _looks_like_a_photo(crop):
        return None
    return _tighten_rows(crop), orig, count


def _looks_like_a_photo(crop, min_midtones=0.3):
    """A photograph has plenty of mid-grey pixels; black text or graphics on white paper has almost none.
    (Measured: real meter photos 0.63 to 0.99; the 'display' a bill without a photo produced: 0.01.)"""
    g = np.asarray(crop.convert("L"), np.float32)
    return float(((g >= 60) & (g <= 225)).mean()) >= min_midtones


def _tighten_rows(crop):
    """Keep only the band of rows holding the thick digit strokes (drops printed labels above and below)."""
    g = np.asarray(crop.convert("L"), np.float32)
    local = np.asarray(Image.fromarray(g.astype(np.uint8)).filter(ImageFilter.BoxBlur(max(8, g.shape[0] // 4))), np.float32)
    dark = (g < local - 22).astype(np.float32)
    prof = np.convolve(dark.sum(axis=1), np.ones(5) / 5, mode="same")
    if prof.max() <= 0:
        return crop
    keep = prof > 0.45 * prof.max()
    best, start = (0, 0), None
    for i, k in enumerate(list(keep) + [False]):
        if k and start is None:
            start = i
        if not k and start is not None:
            best = max(best, (i - start, start))
            start = None
    length, y0 = best
    if length < 0.25 * g.shape[0]:
        return crop
    pad = int(0.55 * length)          # leave generous margin: the CNN was trained on digits with space around them
    return crop.crop((0, max(0, y0 - pad), crop.width, min(crop.height, y0 + length + pad)))


def find_lcd_panels(photo, limit=3):
    """Candidate LCD screens in a meter photo: solid, wide regions that contrast with the casing around them
    (the LCD and its bezel are usually darker than a light casing, sometimes the reverse).
    Returns a list of (left, top, right, bottom) boxes in photo pixels, best first."""
    scale = 400 / photo.width
    g = np.asarray(photo.convert("L").resize((400, max(1, int(photo.height * scale))), Image.LANCZOS), np.float32)
    H, W = g.shape
    found = []
    for t in range(70, 200, 10):
      for region in (g > t, g < t):
        mask = Image.fromarray((region * 255).astype(np.uint8)).filter(ImageFilter.MinFilter(3))
        labels, n = label_components(np.asarray(mask) > 0)
        for k in range(1, n + 1):
            ys, xs = np.where(labels == k)
            x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
            w, h = x1 - x0, y1 - y0
            if not (0.25 * W <= w <= 0.8 * W and 1.8 <= w / h <= 4.5 and len(xs) > 0.55 * w * h):
                continue
            m = max(3, h // 8)
            ring = g[max(0, y0 - m):y1 + m, max(0, x0 - m):x1 + m]
            inside = g[y0:y1, x0:x1]
            frame = (ring.sum() - inside.sum()) / max(1, ring.size - inside.size)
            found.append((abs(float(np.median(inside) - frame)), (int(x0), int(y0), int(x1), int(y1))))
    out = []
    for score, b in sorted(found, reverse=True):
        if score > 10 and all(abs(b[0] - o[0]) + abs(b[1] - o[1]) > 20 for o in out):
            out.append(b)
    return [tuple(int(v / scale) for v in b) for b in out[:limit]]


def find_photo_on_page(page):
    """The photograph printed on a full bill page image: the largest solid, photo-shaped block of
    mid-grey pixels (text, tables and QR codes are mostly near-white or near-black). Returns a crop or None."""
    scale = 600 / page.width
    g = np.asarray(page.convert("L").resize((600, max(1, int(page.height * scale))), Image.BILINEAR), np.float32)
    mid = Image.fromarray((((g >= 50) & (g <= 220)) * 255).astype(np.uint8))
    mid = mid.filter(ImageFilter.MinFilter(9)).filter(ImageFilter.MaxFilter(9))     # drop thin lines and text
    labels, n = label_components(np.asarray(mid) > 0)
    best = None
    for k in range(1, n + 1):
        ys, xs = np.where(labels == k)
        x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
        w, h = x1 - x0, y1 - y0
        if w >= 80 and h >= 60 and 0.6 <= w / h <= 1.9 and len(xs) > 0.55 * w * h:
            if best is None or w * h > best[0]:
                best = (w * h, (x0, y0, x1, y1))
    return page.crop(tuple(int(v / scale) for v in best[1])) if best else None
