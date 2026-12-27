"""Consumer details printed on a MEPCO bill, used only to fill in the complaint letter.
They are returned to the caller and never written to disk or sent anywhere."""
import io
import os
import re
import subprocess
import tempfile

from .ocr import _find, _render_pdf_page

PLACEHOLDERS = {"name": "[CONSUMER NAME]", "reference": "[REFERENCE NO]", "consumer_id": "[CONSUMER ID]",
                "sub_division": "[SUB DIVISION]", "company": "[ELECTRICITY COMPANY]"}


NEXT_COLUMN = ("TRANSFORMER", "FEEDER", "CATEGORY", "TARIFF", "STATUS")


def _words(path):
    """OCR words with positions: (left, top, width, height, text)."""
    tsv = subprocess.run([_find("tesseract"), path, "stdout", "--psm", "11", "tsv"],
                         capture_output=True, check=True).stdout.decode("utf-8", "ignore")
    rows = (line.split("\t") for line in tsv.splitlines()[1:])
    return [(int(r[6]), int(r[7]), int(r[8]), int(r[9]), r[11].strip())
            for r in rows if len(r) == 12 and r[11].strip()]


def _below(words, label, page_width):
    """The first line of text under a label such as ('SUB', 'DIVISION'), within its column."""
    for x, y, _, h, text in words:
        if text.upper() != label[0]:
            continue
        if len(label) > 1 and not any(w[4].upper() == label[1] and abs(w[1] - y) < h and 0 < w[0] - x < 8 * h
                                      for w in words):
            continue
        right = min([w[0] - h for w in words if -h < w[1] - y < 4 * h and w[0] > x + 3 * h
                     and w[4].upper() in NEXT_COLUMN] + [x + 0.17 * page_width])
        column = [w for w in words if x - 2 * h < w[0] < right
                  and y + 0.9 * h < w[1] < y + 6 * h and re.search(r"[A-Za-z0-9]", w[4])
                  and w[4].isascii()]
        if column:
            top = min(w[1] for w in column)
            return " ".join(w[4] for w in sorted(column) if w[1] - top < h)
    return ""


def details_from_words(words, page_width):
    out = {}
    everything = " ".join(w[4] for w in words)
    reference = re.sub(r"[^\d]", "", _below(words, ("REFERENCE", "NO"), page_width))
    if len(reference) == 14:
        out["reference"] = reference
    consumer = re.search(r"\d{10}", _below(words, ("CONSUMER", "ID"), page_width).replace(" ", ""))
    if consumer:
        out["consumer_id"] = consumer.group()
    name = _below(words, ("NAME",), page_width).split(",")[0].strip(" .-|")
    name = re.sub(r"\b0\b", "O", name)                 # "C S O" is often read with a zero
    if re.fullmatch(r"[A-Za-z][A-Za-z .'/]{2,}", name):
        out["name"] = name
    division = _below(words, ("SUB", "DIVISION"), page_width).strip(" .-|")
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9 .'-]{2,}", division):
        out["sub_division"] = division
    if re.search(r"MEPCO|MULTAN ELECTRIC", everything, re.I):
        out["company"] = "Multan Electric Power Company (MEPCO)"
    return out


def read_consumer_details(data):
    """Details from an uploaded bill (PDF or image bytes). Missing items are simply left out."""
    from PIL import Image
    with tempfile.TemporaryDirectory() as folder:
        source = os.path.join(folder, "bill.pdf" if data[:5] == b"%PDF-" else "bill.png")
        if data[:5] == b"%PDF-":
            with open(source, "wb") as f:
                f.write(data)
            source = _render_pdf_page(source, folder)
        else:
            Image.open(io.BytesIO(data)).convert("RGB").save(source)
        with Image.open(source) as image:
            width = image.width
        return details_from_words(_words(source), width)


def fill_letter(letter, details):
    """Put the bill's details into the letter. The phone number is not on a bill, so that line goes."""
    for key, placeholder in PLACEHOLDERS.items():
        if details.get(key):
            letter = letter.replace(placeholder, details[key])
    return letter.replace("\n[PHONE]", "")