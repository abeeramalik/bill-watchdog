"""Read the numbers off a bill (PDF or photo). MEPCO layout."""
import glob
import itertools
import os
import re
import shutil
import subprocess
import tempfile


# ============================================================
# 5. OCR: read the numbers off a bill (PDF or photo)
# Uses the Tesseract program installed on the machine (runs locally; the bill image
# never leaves the device). Only NUMBERS are kept; name/address are never parsed.
#   Linux: sudo apt install tesseract-ocr poppler-utils     Windows/Mac: install both too
#   Optional: pip install pillow  (upscales small photos - big accuracy gain)
# Parser is built for MEPCO's layout. Other companies need their own parse function.
# OCR can misread digits, so the app always shows the values for the user to confirm.
# ============================================================
_MONTHS = {m: i + 1 for i, m in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"])}


_WIN_TESSERACT = [r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                  r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"]


def _find(name):
    """Locate an external program. Order: TESSERACT_CMD-style env var, PATH, default Windows folder."""
    env = os.environ.get(name.upper() + "_CMD")
    if env:
        return env
    if shutil.which(name):
        return name
    if name == "tesseract":
        for p in _WIN_TESSERACT:
            if os.path.exists(p):
                return p
    return None


def _run(cmd):
    exe = _find(cmd[0])
    if exe is None:
        hint = {"tesseract": "Install Tesseract (see README.md). It is only needed for photos/scans.",
                "pdftoppm": "This PDF has no text layer (it is a scan). Upload a photo or "
                            "screenshot (PNG/JPG) of the bill instead."}.get(cmd[0], "Install it first.")
        raise RuntimeError(f"'{cmd[0]}' was not found. {hint}")
    r = subprocess.run([exe] + cmd[1:], capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=int(os.environ.get("BILL_WATCHDOG_OCR_TIMEOUT", "120")))
    return r.stdout


def _pdf_text_layer(path):
    """Text of page 1 with its layout kept. pypdf is pip-only (works on Windows);
    pdftotext is the fallback if pypdf is missing."""
    try:
        import pypdf
        return pypdf.PdfReader(path).pages[0].extract_text(extraction_mode="layout") or ""
    except ImportError:
        try:
            return _run(["pdftotext", "-layout", path, "-"])
        except RuntimeError:
            return ""


def _prep_image(path, folder):
    """Greyscale + upscale to ~300 dpi equivalent. Tesseract misses small print otherwise
    (on the sample bill, 200 dpi lost the meter readings; 300 dpi found them)."""
    try:
        from PIL import Image, ImageOps
    except ImportError:
        return path
    im = ImageOps.autocontrast(ImageOps.exif_transpose(Image.open(path)).convert("L"))
    if im.width < 2400:
        im = im.resize((2400, int(im.height * 2400 / im.width)), Image.LANCZOS)
    out = folder + "/prep.png"
    im.save(out)
    return out


def _render_pdf_page(path, folder, dpi=300):
    """Page 1 of a scanned PDF as a PNG. pypdfium2 is pip-only (works on Windows with no extra
    program); poppler's pdftoppm is the fallback if pypdfium2 is not installed."""
    out = os.path.join(folder, "page.png")
    try:
        import pypdfium2 as pdfium
    except ImportError:
        _run(["pdftoppm", "-r", str(dpi), "-png", "-f", "1", "-l", "1", path, folder + "/p"])
        found = sorted(glob.glob(folder + "/p*.png"))
        if not found:
            raise RuntimeError("Could not turn the PDF into an image.")
        return found[0]
    pdf = pdfium.PdfDocument(path)
    try:
        pdf[0].render(scale=dpi / 72).to_pil().convert("RGB").save(out)
    finally:
        pdf.close()
    return out


def extract_text(path, psm=6):
    """Return (text, how). PDFs with a text layer are read directly (most accurate);
    scanned PDFs and photos go through Tesseract OCR."""
    if path.lower().endswith(".pdf"):
        txt = _pdf_text_layer(path)
        if "ELECTRIC" in txt.upper() and len(re.findall(r"\d{3,}", txt)) > 10:
            return txt, "PDF text layer"
        with tempfile.TemporaryDirectory() as d:
            img = _render_pdf_page(path, d)
            return _run(["tesseract", img, "stdout", "--psm", str(psm)]), "OCR of scanned PDF"
    with tempfile.TemporaryDirectory() as d:
        return _run(["tesseract", _prep_image(path, d), "stdout", "--psm", str(psm)]), "OCR of image"


def _num(s):
    return int(s.replace(",", ""))


def _after(label, lines, allow_comma=False):
    """First whole number after `label` on the same line. Percentages ('83.63 %') are skipped.
    The charges table prints plain integers; comma figures ('19,518') belong to the payment
    boxes next to it, so they are ignored unless allow_comma is set."""
    pat = (r"(?<![\d.A-Za-z])(\d{1,3}(?:,\d{3})+|\d+)(?!\d)" if allow_comma
           else r"(?<![\d.,A-Za-z])(\d+)(?![\d,])")
    for line in lines:
        m = re.search(label, line, re.I)
        if m:
            rest = re.sub(r"\d+(?:\.\d+)?\s*%", " ", line[m.end():])
            n = re.search(pat, rest)
            if n:
                return _num(n.group(1))
    return None


def parse_mepco_text(text, text_layer=False):
    """Turn bill text into the fields the app needs.
    Returns {"fields", "confidence" (high/low/missing), "warnings"}.
    text_layer=True means the text came from a PDF text layer (clean), so a few
    best-effort guesses that are unsafe on noisy OCR are allowed."""
    text = re.sub(r"(Arrears\b[^\n]*?\d)\s*/\s*\d{1,2}\b", r"\1", text, flags=re.I)
    lines = [l for l in text.splitlines() if l.strip()]
    f, conf, warn = {}, {}, []

    def put(key, value, level="high"):
        if value is None:
            conf[key] = "missing"
        else:
            f[key], conf[key] = value, level

    # bill month: near the 'BILL MONTH' heading; skip reading/issue dates like '09 SEP 26'
    month = None
    for i, l in enumerate(lines):
        if re.search(r"BILL\s*MONTH", l, re.I):
            chunk = "\n".join(lines[i:i + 5])
            for m in re.finditer(r"\b(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)\s+(\d{2})\b",
                                 chunk, re.I):
                if not re.search(r"\d{1,2}\s*$", chunk[:m.start()]):
                    month = f"20{m.group(2)}-{_MONTHS[m.group(1).upper()]:02d}"
                    break
            if month:
                break
    put("month", month)

    # meter row: [meter no] MF [prev] [present] UNITS (readings may sit on the next line)
    mf = units = prev = curr = None
    mf_guessed = False

    def plausible(a, b):
        """Readings must be sane. On noisy OCR they must ALSO match the printed units, so a
        misread number can never create a fake 'readings vs units' error."""
        if not (a >= 100 and 0 <= b - a < 20000):
            return False
        return text_layer or units is None or (b - a) * (mf or 1) == units

    for i, l in enumerate(lines):
        if re.search(r"METER\s*NO|PREVIOUS\s*READING", l, re.I) and re.search(r"UNITS", l, re.I):
            for k in range(i + 1, min(i + 6, len(lines))):
                row = re.sub(r"\b[A-Za-z]{1,2}-[A-Za-z]{1,2}\s*\d{5,}", " ", lines[k], count=1)  # drop 'S-P 1234567'
                ints = [int(x) for x in re.findall(r"(?<![\d.,])\d+(?![\d.,])", row) if len(x) < 7]
                if len(ints) >= 2:
                    # Best case: MF, previous, present, units side by side. On noisy OCR the units
                    # must equal (present - previous) x MF, so a neighbouring column or a date
                    # ('26-OCT-26', a surcharge amount) is never mistaken for the units.
                    for j in range(len(ints) - 3):
                        m_, a_, b_, u_ = ints[j:j + 4]
                        if (1 <= m_ <= 1000 and a_ >= 100 and 0 <= b_ - a_ < 20000
                                and (text_layer or (b_ - a_) * m_ == u_)):
                            mf, prev, curr, units = m_, a_, b_, u_
                            break
                    else:
                        # photos often miss the small MF digit: previous, present, units
                        # as a block, where units == present - previous, means MF is 1
                        for j in range(len(ints) - 2):
                            a_, b_, u_ = ints[j:j + 3]
                            if a_ >= 100 and 0 < b_ - a_ == u_ < 20000:
                                prev, curr, units, mf, mf_guessed = a_, b_, u_, 1, True
                                break
                        else:
                            if ints[0] <= 1000:
                                mf, units = ints[0], ints[1]
                    break
            if prev is None:   # readings on the following line
                for nxt in lines[i + 1:i + 6]:
                    for m in re.finditer(r"(\d{3,8})\D{0,250}?(\d{3,8})", nxt):
                        a, b = int(m.group(1)), int(m.group(2))
                        if plausible(a, b):
                            prev, curr = a, b
                            break
                    if prev is not None:
                        break
            if prev is None:   # sparse OCR output: prev, present, units as consecutive numbers
                region = "\n".join(lines[i + 1:i + 14])
                toks = [int(x) for x in re.findall(r"(?<![\d.,A-Za-z])\d+(?![\d.,])", region)]
                for j in range(len(toks) - 2):
                    a, b, c = toks[j:j + 3]
                    if 0 < c < 20000 and (units is None or c == units):
                        u0, units = units, c
                        if plausible(a, b):
                            prev, curr = a, b
                            break
                        units = u0
            break
    if units is None and prev is not None:
        units = (curr - prev) * (mf or 1)
        warn.append("Units were calculated from the readings, not read from the bill.")
        put("units", units, "low")
    else:
        put("units", units)
    put("prev", prev)
    put("curr", curr)
    put("mf", mf if mf else (1 if prev is not None else None),
        "low" if (mf_guessed or not mf) else "high")

    m = re.search(r"\b(Unprotected|Protected)\b\s+(\d+(?:\.\d+)?)", text, re.I)
    put("load", float(m.group(2)) if m else None)
    if m:
        f["category"] = m.group(1).capitalize()

    def main(label):
        v = _after(label, lines)
        return v if v is not None else _after(label, lines, allow_comma=True)

    put("net", main(r"Net\s+Electricity\s+Charges"))
    put("taxes", main(r"\bTaxes\b"))
    put("current", main(r"Current\s+Bill"))
    put("fpa", main(r"Total\s+(?:FPA|FFCA)"))
    put("total_charges", main(r"Total\s+Electricity\s+Charges"))
    put("subsidies", _after(r"\bSubsidies\b", lines))

    # OCR can put a stray number in front of the real value ("Net Electricity Charges 83.67 % 72 6538").
    # If the figures do not add up as read, look among the nearby numbers for the set that does
    # (net + taxes = current bill, total - subsidies = net). A genuine error on the bill cannot be
    # "repaired" this way: it only works when a consistent set of printed numbers really exists.
    keys = [("total_charges", r"Total\s+Electricity\s+Charges"), ("subsidies", r"\bSubsidies\b"),
            ("net", r"Net\s+Electricity\s+Charges"), ("taxes", r"\bTaxes\b"),
            ("current", r"Current\s+Bill")]

    def adds_up(v):
        return (abs(v["net"] + v["taxes"] - v["current"]) <= 1
                and abs(v["total_charges"] - v["subsidies"] - v["net"]) <= 1)

    def nearby_numbers(label, k=4):
        for line in lines:
            m = re.search(label, line, re.I)
            if m:
                rest = re.sub(r"\d+(?:\.\d+)?\s*%", " ", line[m.end():])
                return [_num(n) for n in re.findall(
                    r"(?<![\d.A-Za-z])(\d{1,3}(?:,\d{3})+|\d+)(?![\d,])", rest)][:k]
        return []

    if all(k in f for k, _ in keys) and not adds_up(f):
        pools = [list(dict.fromkeys([f[k]] + nearby_numbers(lb) + ([0] if k == "subsidies" else [])))
                 for k, lb in keys]
        best = None
        for combo in itertools.product(*pools):
            cand = dict(zip((k for k, _ in keys), combo))
            if adds_up(cand):
                cost = sum(pools[i].index(c) for i, c in enumerate(combo))   # closest to what was read
                if best is None or cost < best[0]:
                    best = (cost, cand)
        if best:
            changed = [k for k, _ in keys if best[1][k] != f[k]]
            f.update(best[1])
            for k in changed:
                conf[k] = "low"
            warn.append("Some numbers near the charges table looked wrong, so the nearby values that make "
                        "the bill's own totals add up were used (" + ", ".join(changed) + "). Please check them.")
    grand = main(r"Grand\s+Total")
    if grand is None:
        for i, l in enumerate(lines):
            if re.search(r"PAYABLE\s+WITHIN", l, re.I):
                n = re.search(r"\b\d{1,3},\d{3}\b", "\n".join(lines[i:i + 6]))
                if n:
                    grand = _num(n.group(0))
                    break
        put("grand", grand, "low")
    else:
        put("grand", grand)

    # Arrears / installment / adjustments / credits. OCR can put stray numbers in front of the
    # real value (the Urdu word for 'installment' read as '23'), and credits can be negative
    # ('-1,065'). So take the first two numbers after each label and choose the combination that
    # makes the bill's own totals add up (fewest non-zero items wins). If none does, keep the
    # plain first-number read and ask the user to confirm.
    def label_numbers(label):
        for line in lines:
            m = re.search(label, line, re.I)
            if m:
                rest = re.sub(r"\d+(?:\.\d+)?\s*%", " ", line[m.end():])
                toks = re.findall(r"(-?)\s?(\d{1,3}(?:,\d{3})+|\d+)(?![\d,])", rest)
                return [(-1 if sign else 1) * _num(n) for sign, n in toks[:2]]
        return []

    labels = [r"\bArrears\b", r"\bInstallment\b", r"\bAdjustments\b",
              r"W\.?\s*E\.?\s*Credit", r"Lock\s+Open\s+Credit"]
    reads = [label_numbers(lb) for lb in labels]
    first = sum(r[0] for r in reads if r)                      # plain first-number read
    other, level = first, "low"
    if all(k in f for k in ("grand", "current", "fpa")):
        implied = f["grand"] - f["current"] - f["fpa"]
        best = None
        pools = [sorted(set(r + [0])) for r in reads]
        from itertools import product
        for combo in product(*pools):
            if abs(sum(combo) - implied) <= 1:
                key = (sum(1 for c in combo if c), sum(abs(c) for c in combo))
                if best is None or key < best[0]:
                    best = (key, sum(combo))
        if best is not None:
            other = best[1]
            level = "high" if other == 0 else "low"
            if first != other:
                warn.append(f"Ignored stray numbers read near arrears/installment/adjustments "
                            f"(Rs {first}); the bill's totals add up with Rs {other}.")
            elif other != 0:
                warn.append(f"Arrears/credits total Rs {other}. Please confirm against the bill.")
        else:
            warn.append(f"Could not make arrears/credits (read as Rs {first}) match the bill's "
                        "totals. Please check these lines on the bill.")
    elif first:
        warn.append(f"Arrears/credits read as Rs {first}. Please confirm.")
    put("other", other, level)
    om = re.search(r"Outstanding\s+Units?\s*:?\s*(\d{1,5})", text, re.I)
    if om:
        f["outstanding_units"] = int(om.group(1))
    if re.search(r"pro[\s-]*rata", text, re.I):
        f["prorata"] = True
        warn.append("Pro-rata bill (reading estimated): the tariff check is not reliable, "
                    "so only the bill's own arithmetic is checked.")

    # FPA units: only guessed from a clean text layer; noisy OCR could pick a wrong number
    fpa_units = None
    if text_layer and f.get("fpa"):
        for l in lines:
            if ("FPA" in l or "FFCA" in l) and str(f["fpa"]) in l:
                cands = [int(x) for x in re.findall(r"(?<!\d)\d{2,4}(?!\d)", l) if int(x) != f["fpa"]]
                if cands:
                    fpa_units = max(cands)
                    break
    put("fpa_units", fpa_units, "low")
    if fpa_units is None:
        warn.append("Could not read which month's units the FPA covers. Find it in the note "
                    "under the charges table and enter it, or leave 0 to skip that check.")

    missing = [k for k, v in conf.items() if v == "missing" and k != "fpa_units"]
    if missing:
        warn.append("Not found: " + ", ".join(missing) + ". Please enter these by hand.")
    return {"fields": f, "confidence": conf, "warnings": warn}


def read_bill(path):
    """Photo/PDF -> (parsed fields, how it was read).
    If key fields are missing from an OCR read, try a second pass in sparse-text mode
    and fill ONLY the fields that are still missing."""
    text, how = extract_text(path)
    layer = (how == "PDF text layer")
    parsed = parse_mepco_text(text, text_layer=layer)
    if not layer:
        parsed["warnings"].insert(0, "Read by OCR: digits can be misread. Compare EVERY value "
                                     "with your bill before checking.")
        try:
            from PIL import Image
            if Image.open(path).width < 1500:
                parsed["warnings"].insert(0, "Low-resolution image: OCR is unreliable. "
                                             "Use a sharper, well-lit, straight-on photo.")
        except Exception:
            pass
    key = ("month", "prev", "curr", "units", "net", "taxes", "current", "fpa", "grand")
    if not layer and any(k not in parsed["fields"] for k in key):
        second = parse_mepco_text(extract_text(path, psm=11)[0])
        for k, v in second["fields"].items():
            if k not in parsed["fields"]:
                parsed["fields"][k] = v
                parsed["confidence"][k] = "low"
        parsed["warnings"] = [w for w in parsed["warnings"] if not w.startswith("Not found")]
        still = [k for k in parsed["confidence"] if k not in parsed["fields"] and k != "fpa_units"]
        if still:
            parsed["warnings"].append("Not found: " + ", ".join(still) + ". Please enter these by hand.")
        how += " (+ second pass)"
    return parsed, how


def read_bill_bytes(data, filename=""):
    """Same as read_bill, for an uploaded file held in memory (e.g. from the UI).
    The file is checked by its content first; the temporary copy made for the OCR tools is
    named by us (never by the user) and deleted as soon as it has been read."""
    from .privacy import validate_upload
    kind, suffix = validate_upload(data, filename)
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as t:
        t.write(data)
        name = t.name
    try:
        return read_bill(name)
    finally:
        try:
            os.remove(name)
        except OSError:
            pass


def bill_from_fields(f):
    """Convert parsed/entered fields into the dict that triage() expects."""
    bill = {"prev_reading": f.get("prev", 0), "curr_reading": f.get("curr", 0),
            "mf": f.get("mf", 1) or 1, "units": f.get("units", 0), "load_kw": f.get("load", 1.0),
            "printed": {"net_charges": f.get("net", 0), "taxes": f.get("taxes", 0),
                        "current_bill": f.get("current", 0), "fpa": f.get("fpa", 0),
                        "other": f.get("other", 0), "grand_total": f.get("grand", 0)}}
    if f.get("fpa_units"):
        bill["fpa_units"] = f["fpa_units"]
    if f.get("total_charges"):                    # printed before subsidies are taken off
        bill["printed"]["total_charges"] = f["total_charges"]
        bill["printed"]["subsidies"] = f.get("subsidies", 0) or 0
    if f.get("prorata"):
        bill["prorata"] = True
    if f.get("meter_digits"):                    # digits on the meter display (CNN reading, confirmed by the user)
        bill["meter_digits"] = str(f["meter_digits"])
    if f.get("outstanding_units"):
        bill["outstanding_units"] = int(f["outstanding_units"])
    if f.get("month"):
        bill["month"] = f["month"]
    return bill