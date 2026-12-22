"""Read a meter display: locate the digit row, let the CNN read it, compare with the bill.

The locator gives a rough crop around the display. Inside it we try many windows (different heights,
positions and widths) and keep the one the CNN reads most confidently: the CNN itself decides where
the digits are, which also tolerates the printed labels around the LCD.
"""
import io

import numpy as np
from PIL import Image

from . import cnn
from .locate import find_digit_strip, find_lcd_panels, find_photo_on_page


def _score(digits, conf):
    """Confidence, but only a plausible meter reading (5 to 9 digits) is trusted."""
    return conf if 5 <= len(digits) <= 9 else conf * 0.25


def read_display(crop, weights=None, fast=False):
    """Best reading inside a rough crop. Returns dict(digits, confidence, window).
    Windows of many heights, positions and left/right trims are tried (the left trim can cut off the small
    side number printed before the digits, the right trim the kWh label). fast=True tries only a few (for tests)."""
    W, H = crop.size
    heights, xls, xrs, ny = ((0.6, 1.0), (0.0, 0.1), (1.0,), 2) if fast else (
        (0.3, 0.4, 0.5, 0.6, 0.75, 0.9, 1.0), (0.0, 0.1, 0.2, 0.3), (1.0, 0.92, 0.85), 5)
    best = None
    for hf in heights:
        h = int(H * hf)
        for y0 in sorted({int(i * (H - h) / max(1, ny - 1)) for i in range(ny)}):
            for xl in xls:
                for xr in xrs:
                    win = crop.crop((int(W * xl), y0, int(W * xr), y0 + h))
                    digits, conf, _ = cnn.read_strip(win, weights)
                    sc = _score(digits, conf)
                    if best is None or sc > best["score"]:
                        best = {"digits": digits, "confidence": conf, "score": sc,
                                "window": (int(W * xl), y0, int(W * xr), y0 + h)}
    return best


def read_meter(image, roi=None, weights=None):
    """Full pipeline on a bill page or a photo of a meter. Returns dict or None if no display was found."""
    found = find_digit_strip(image, roi=roi, min_digits=3)
    if found is None:
        return None
    crop, box, _ = found
    res = read_display(crop, weights)
    x0, y0, x1, y1 = res["window"]
    res["strip"] = crop.crop((x0, y0, x1, y1))
    res["box"] = box
    return res


MEPCO_ROI = (0.64, 0.34, 0.96, 0.75)       # right-hand column of a MEPCO bill, where the meter photo is printed


def embedded_meter_photo(data):
    """The meter photograph stored inside a bill PDF (independent of where the layout prints it), or None."""
    try:
        import pypdfium2 as pdfium
        import pypdfium2.raw as raw
        pdf = pdfium.PdfDocument(data)
    except Exception:
        return None
    best = None
    try:
        for obj in pdf[0].get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE], max_depth=4):
            im = obj.get_bitmap().to_pil().convert("RGB")
            if im.width < 200 or im.height < 150 or not 0.6 <= im.width / im.height <= 1.9:
                continue
            g = np.asarray(im.convert("L"))
            midtones = float(((g >= 60) & (g <= 225)).mean())        # QR codes and logos have few
            if midtones >= 0.5 and (best is None or midtones > best[0]):
                best = (midtones, im)
    finally:
        pdf.close()
    return best[1] if best else None


def read_meter_photo(photo, weights=None):
    """Find the LCD in a meter photograph and read it. Returns dict or None."""
    best = None
    for x0, y0, x1, y1 in find_lcd_panels(photo):
        w, h = x1 - x0, y1 - y0
        # digits fill the middle of the screen: try a few inner crops and keep the most confident
        for inset in (0.06, 0.12, 0.18):
            box = (x0 + int(w * inset), y0 + int(h * 0.08), x1 - int(w * inset), y1 - int(h * 0.08))
            crop = photo.crop(box)
            res = read_display(crop, weights)
            if best is None or res["score"] > best["score"]:
                res["strip"], res["box"] = crop.crop(res["window"]), box
                best = res
    return best


def read_meter_from_bytes(data, filename="", weights=None):
    """An uploaded bill (PDF or photo) -> the meter reading, or None when no display is found.
    The result also holds 'png': the located digit strip, so the app can show what the CNN looked at."""
    photo = embedded_meter_photo(data) if data[:5] == b"%PDF-" else None
    res = read_meter_photo(photo, weights) if photo is not None else None
    if res is None and data[:5] == b"%PDF-":
        try:
            import pypdfium2 as pdfium
        except ImportError:
            return None
        pdf = pdfium.PdfDocument(data)
        try:
            image = pdf[0].render(scale=300 / 72).to_pil().convert("RGB")
        finally:
            pdf.close()
        res = read_meter(image, roi=MEPCO_ROI, weights=weights)
    elif res is None:
        image = Image.open(io.BytesIO(data)).convert("RGB")
        image.thumbnail((3600, 3600))
        printed = find_photo_on_page(image)                      # a screenshot or scan of a whole bill
        if (np.asarray(image.convert("L")) > 220).mean() > 0.5:   # a mostly white bill page
            # only trust an LCD panel found in a printed photo; never guess from text or QR codes
            res = read_meter_photo(printed, weights) if printed is not None else None
        else:
            res = ((read_meter_photo(printed, weights) if printed is not None else None)
                   or read_meter_photo(image, weights) or read_meter(image, roi=MEPCO_ROI, weights=weights)
                   or read_meter(image, weights=weights))
    if res is None:
        return None
    buf = io.BytesIO()
    res["strip"].save(buf, "PNG")
    res["png"] = buf.getvalue()
    return res


def compare_with_billed(digits, billed_reading):
    """Compare the display with the billed present reading (an integer).
    The display usually shows decimals, so only as many leading digits as the billed reading has are used."""
    n = len(str(int(billed_reading)))
    if len(digits) < n:
        return None
    shown = int(digits[:n])
    return {"display": shown, "billed": int(billed_reading), "difference": int(billed_reading) - shown}
