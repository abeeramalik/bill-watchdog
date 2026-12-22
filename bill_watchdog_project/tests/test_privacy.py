"""A public app must never keep, trust or leak a bill."""
import io
import os
import re
from pathlib import Path

import pytest
from PIL import Image

from bill_watchdog import ocr, privacy

ROOT = Path(__file__).resolve().parent.parent


def image_bytes(fmt="PNG", size=(40, 40)):
    buf = io.BytesIO()
    Image.new("RGB", size, "white").save(buf, fmt)
    return buf.getvalue()


# ------------------------------------------------------------------ upload validation
@pytest.mark.parametrize("data, kind", [(image_bytes("PNG"), "png"), (image_bytes("JPEG"), "jpeg"),
                                        (b"%PDF-1.4\n%fake but starts like a PDF", "pdf")])
def test_real_bill_file_types_are_accepted(data, kind):
    assert privacy.validate_upload(data)[0] == kind


@pytest.mark.parametrize("data, why", [(b"", "empty"), (b"MZ\x90\x00 an executable", "Only PDF"),
                                       (b"just text, named bill.pdf", "Only PDF"),
                                       (b"\x89PNG\r\n\x1a\n" + b"garbage", "could not be read")])
def test_uploads_are_checked_by_content_not_by_name(data, why):
    with pytest.raises(ValueError, match=re.escape(why) if why != "empty" else "empty"):
        privacy.validate_upload(data, filename="bill.pdf")


def test_oversized_files_and_huge_images_are_refused(monkeypatch):
    with pytest.raises(ValueError, match="larger than"):
        privacy.validate_upload(b"%PDF-" + b"0" * 5000, max_bytes=1000)
    monkeypatch.setattr(privacy, "MAX_PIXELS", 100)
    with pytest.raises(ValueError, match="too large"):
        privacy.validate_upload(image_bytes("PNG", (30, 30)))


# ------------------------------------------------------------------ nothing is kept
def test_the_temporary_copy_is_named_by_us_and_deleted_after_reading(monkeypatch):
    seen = {}

    def fake_read_bill(path):
        seen["path"] = path
        seen["existed_while_reading"] = os.path.exists(path)
        return {"fields": {}, "confidence": {}, "warnings": []}, "fake"

    monkeypatch.setattr(ocr, "read_bill", fake_read_bill)
    ocr.read_bill_bytes(image_bytes("PNG"), filename="../../etc/passwd.pdf")
    assert seen["existed_while_reading"] and not os.path.exists(seen["path"])
    assert "passwd" not in seen["path"] and seen["path"].endswith(".png")   # type from content


def test_a_bad_upload_never_reaches_the_ocr_tools(monkeypatch):
    called = []
    monkeypatch.setattr(ocr, "read_bill", lambda p: called.append(p))
    with pytest.raises(ValueError):
        ocr.read_bill_bytes(b"not a bill", "x.pdf")
    assert called == []


def test_the_temporary_copy_is_deleted_even_when_reading_fails(monkeypatch):
    seen = {}

    def boom(path):
        seen["path"] = path
        raise RuntimeError("tesseract exploded")

    monkeypatch.setattr(ocr, "read_bill", boom)
    with pytest.raises(RuntimeError):
        ocr.read_bill_bytes(image_bytes("JPEG"), "a.jpg")
    assert not os.path.exists(seen["path"])


# ------------------------------------------------------------------ honest wording
def test_the_public_notice_does_not_overclaim():
    t = privacy.privacy_text(True)
    for must in ("sent to this app's server", "temporary copy", "Delete my data", "technical logs",
                 "Only upload bills you are entitled to see"):
        assert must in t
    assert "never leaves" not in t.lower()                       # that is only true locally
    assert "whole page" in t and "only the numbers" in t          # the reader sees everything; we keep numbers
    assert "reads only the numbers" not in t                     # that would overclaim
    assert "sent to any AI service" in t and "never your name" in privacy.privacy_text(True, ai_enabled=True)
    assert "Everything runs on this computer" in privacy.short_notice(False)
    assert "never read" not in privacy.short_notice(False)       # the reader DOES see the whole page
    assert "only the numbers are kept" in privacy.short_notice(False)


def test_the_privacy_document_matches_what_the_app_shows():
    doc = (ROOT / "docs" / "PRIVACY.md").read_text(encoding="utf-8")
    assert privacy.privacy_text(True, ai_enabled=False) in doc


# ------------------------------------------------------------------ repository hygiene
def test_no_identifying_numbers_or_names_are_in_the_repository():
    """Fails if a consumer ID, reference number, meter number, CNIC or locality is ever committed."""
    risky = [r"(?<![\d.])(?!0123456789(?!\d))\d{10,}(?!\d)(?!\.\d)",   # consumer id / reference no. / CNIC (10+ digits);
                                                                  # ignores the digit alphabet and decimals like 0.998691099
             r"\bS-?P\s?\d{5,}\b(?<!1234567)(?<!7654321)(?<!123456)",   # a real meter number
             "|".join(["Ara" + "yan", "Bas" + "ti ", "Dun" + "ya", "Ghal" + "la"])]  # locality names
    skip = {"test_privacy.py"}
    hits = []
    for path in ROOT.rglob("*"):
        if (not path.is_file() or path.suffix not in {".py", ".md", ".json", ".toml", ".txt", ".ini"}
                or path.name in skip or ".pytest_cache" in path.parts or "__pycache__" in path.parts
                or ".venv" in path.parts):
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for pat in risky:
            for m in re.finditer(pat, text):
                hits.append(f"{path.relative_to(ROOT)}: {m.group(0)[:30]}")
    assert hits == [], hits


def test_the_identifier_pattern_still_catches_real_ids_but_not_decimals_or_the_digit_alphabet():
    import re
    pat = r"(?<![\d.])(?!0123456789(?!\d))\d{10,}(?!\d)(?!\.\d)"
    assert re.search(pat, "reference 0" + "1151250030900 here")          # a 14-digit reference number
    assert re.search(pat, "id: 36" + "30329712603")                      # a CNIC without dashes
    assert not re.search(pat, '"sequence_accuracy": 0.9986910994764397')   # a decimal
    assert not re.search(pat, 'rng.choice("0123456789")')                 # the digit alphabet
