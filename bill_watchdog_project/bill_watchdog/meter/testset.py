"""Build and run a REAL-image test of the meter reader: CNN against Tesseract.

Option A, from bills (no photos needed). Every MEPCO bill prints a photo of the meter, and the bill itself states
the true present reading, so each bill gives a labelled test image. Pro-rata bills are skipped: their billed
reading is an estimate, not what the meter shows.
    python -m bill_watchdog.meter.testset build  BILLS_FOLDER  TESTSET_FOLDER
    python -m bill_watchdog.meter.testset evaluate  TESTSET_FOLDER
Option B, a public dataset whose file names carry the true number (for example the Kaggle
"7-Segment Industrial Digits" set: 0072_6224.jpg means the display shows 6224):
    python -m bill_watchdog.meter.testset evaluate-names  IMAGES_FOLDER
Nothing here trains on the images; they are only used to score.
"""
import argparse
import csv
import glob
import json
import os
import subprocess
import sys
import tempfile

from PIL import Image

from . import reading
from .locate import find_digit_strip
from .train import edit_distance


def _tesseract(img):
    """Baseline: Tesseract on the same image with a digits-only setting. None if Tesseract is not installed."""
    from .. import ocr
    exe = ocr._find("tesseract")
    if exe is None:
        return None
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "a.png")
        img.convert("L").save(path)
        out = subprocess.run([exe, path, "stdout", "--psm", "7", "-c", "tessedit_char_whitelist=0123456789."],
                             capture_output=True, text=True, timeout=60).stdout
    return "".join(c for c in out if c.isdigit())


def score(pred, label, whole):
    """(exactly right?, share of digits right). `whole`: the whole number must match; otherwise only the
    leading digits that the label has are compared (a display shows decimals that the bill does not)."""
    if pred is None:
        return None, None
    p = pred if whole else pred[:len(label)]
    return p == label, max(len(label) - edit_distance(p, label), 0) / len(label)


def build(bills_dir, out_dir):
    """Folder of bill PDFs -> labelled meter crops. Returns (rows, skipped)."""
    import pypdfium2 as pdfium
    from .. import ocr
    os.makedirs(out_dir, exist_ok=True)
    rows, skipped = [], []
    for i, pdf_path in enumerate(sorted(glob.glob(os.path.join(bills_dir, "*.pdf")))):
        name = f"{i:03d}"
        try:
            fields = ocr.read_bill(pdf_path)[0]["fields"]
        except Exception as e:                      # unreadable or not a bill
            skipped.append((name, f"could not read the bill ({type(e).__name__})"))
            continue
        if "curr" not in fields:
            skipped.append((name, "present reading not found on the bill"))
        elif fields.get("prorata"):
            skipped.append((name, "pro-rata bill: the billed reading is an estimate"))
        else:
            doc = pdfium.PdfDocument(pdf_path)
            try:
                page = doc[0].render(scale=300 / 72).to_pil().convert("RGB")
            finally:
                doc.close()
            found = find_digit_strip(page, roi=reading.MEPCO_ROI, min_digits=3)
            if found is None:
                rows.append({"file": "", "label": str(fields["curr"]), "located": False})
            else:
                found[0].save(os.path.join(out_dir, f"{name}.png"))
                rows.append({"file": f"{name}.png", "label": str(fields["curr"]), "located": True})
    with open(os.path.join(out_dir, "labels.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["file", "label", "located"])
        w.writeheader()
        w.writerows(rows)
    return rows, skipped


def _evaluate(items, whole, fast=False):
    """items: list of (image or None, label). Returns the summary dict."""
    per, tess_on = [], False
    for img, label in items:
        if img is None:
            per.append({"label": label, "located": False})
            continue
        cnn_digits = reading.read_display(img, fast=fast)["digits"]
        tess_digits = _tesseract(img)
        tess_on = tess_on or tess_digits is not None
        c_ok, c_ch = score(cnn_digits, label, whole)
        t_ok, t_ch = score(tess_digits, label, whole)
        per.append({"label": label, "located": True, "cnn": cnn_digits, "tesseract": tess_digits,
                    "cnn_exact": c_ok, "cnn_digit_accuracy": c_ch, "tesseract_exact": t_ok, "tesseract_digit_accuracy": t_ch})
    got = [p for p in per if p["located"]]
    mean = lambda k: (sum(p[k] for p in got) / len(got)) if got and got[0].get(k) is not None else None
    count = lambda k: sum(1 for p in got if p[k]) if got and got[0].get(k) is not None else None
    return {"images": len(per), "display_found": len(got), "compared": "whole number" if whole else "leading digits",
            "cnn_exact": count("cnn_exact"), "tesseract_exact": count("tesseract_exact") if tess_on else None,
            "cnn_digit_accuracy": mean("cnn_digit_accuracy"),
            "tesseract_digit_accuracy": mean("tesseract_digit_accuracy") if tess_on else None, "per_image": per}


def evaluate(folder, fast=False):
    """Score a folder made by build (labels.csv + crops)."""
    with open(os.path.join(folder, "labels.csv")) as fh:
        rows = list(csv.DictReader(fh))
    items = [(Image.open(os.path.join(folder, r["file"])).convert("RGB") if r["file"] else None, r["label"]) for r in rows]
    return _evaluate(items, whole=False, fast=fast)


def evaluate_names(images_dir, fast=False):
    """Score a public dataset whose file names end in the true number (0072_6224.jpg -> 6224)."""
    items = []
    for path in sorted(glob.glob(os.path.join(images_dir, "*"))):
        if path.lower().endswith((".jpg", ".jpeg", ".png", ".bmp")):
            label = "".join(c for c in os.path.splitext(os.path.basename(path))[0].split("_")[-1] if c.isdigit())
            if label:
                img = Image.open(path).convert("RGB")
                found = find_digit_strip(img, min_digits=3)
                items.append((found[0] if found else img, label))      # no display found: read the whole picture
    return _evaluate(items, whole=True, fast=fast)


def _print(summary):
    n, g = summary["images"], summary["display_found"]
    pct = lambda v: "n/a (Tesseract not installed)" if v is None else f"{v:.1%}"
    print(f"Images: {n}   display found: {g}   compared: {summary['compared']}")
    print(f"CNN        exactly right: {summary['cnn_exact']}/{g}   digits right: {pct(summary['cnn_digit_accuracy'])}")
    t = summary["tesseract_exact"]
    print(f"Tesseract  exactly right: {'n/a' if t is None else f'{t}/{g}'}   digits right: {pct(summary['tesseract_digit_accuracy'])}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build"); b.add_argument("bills"); b.add_argument("out")
    e = sub.add_parser("evaluate"); e.add_argument("folder"); e.add_argument("--json", default="meter_eval_results.json")
    n = sub.add_parser("evaluate-names"); n.add_argument("folder"); n.add_argument("--json", default="meter_eval_results.json")
    a = ap.parse_args(argv)
    if a.cmd == "build":
        rows, skipped = build(a.bills, a.out)
        print(f"{len(rows)} labelled meter crops written to {a.out} ({sum(r['located'] for r in rows)} with a display found)")
        for name, why in skipped:
            print(f"  skipped {name}: {why}")
        print("Delete the bill PDFs when you are done: they contain personal details; the crops do not.")
    else:
        summary = evaluate(a.folder) if a.cmd == "evaluate" else evaluate_names(a.folder)
        _print(summary)
        json.dump(summary, open(a.json, "w"), indent=2)
        print(f"Per-image results saved to {a.json}")


if __name__ == "__main__":
    main()
