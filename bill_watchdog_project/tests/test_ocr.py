import pytest

from bill_watchdog.agent import triage
from bill_watchdog.ocr import bill_from_fields, parse_mepco_text


_CLEAN = """
BILL MONTH
   SEP 26
 Area Name          Unprotected          1
METER NO     MF     PREVIOUS READING     PRESENT READING     UNITS
S-P 1234567          1                                         387      L.P
                     10716                       11103                 SURCHARGE 762 1,524
Total Electricity Charges               15250     Arrears        0     PAYABLE
Subsidies   0        Installment        19,518    20,280
Net Electricity Charges 83.63 %         15250     Adjustments        0
Taxes 16.37 %          2986     W.E Credit   0
Current Bill           18235    Lock Open Credit   0
                                 Total FPA              521
Grand Total            18756
 (FPA) 521  211  26
"""


def test_ocr_parser_reads_clean_layout():
    r = parse_mepco_text(_CLEAN, text_layer=True)
    f = r["fields"]
    assert (f["month"], f["prev"], f["curr"], f["units"], f["mf"]) == ("2026-09", 10716, 11103, 387, 1)
    assert (f["net"], f["taxes"], f["current"], f["fpa"], f["grand"]) == (15250, 2986, 18235, 521, 18756)
    assert f["load"] == 1.0 and f["category"] == "Unprotected"
    assert f["other"] == 0          # '19,518' from the payment box must not be read as installment
    assert f["fpa_units"] == 211


def test_ocr_noise_cannot_create_fake_errors():
    noisy = _CLEAN.replace("Subsidies   0        Installment        19,518    20,280",
                           "Subsidies ck 0 Installment 43 0 DATE 19518 20,280")
    f = parse_mepco_text(noisy)["fields"]               # text_layer=False -> noisy OCR rules
    assert f["other"] == 0                              # stray '43' ignored: totals add up without it
    assert "fpa_units" not in f                         # never guessed from noisy OCR
    # readings that contradict the printed units are dropped, not trusted
    bad = _CLEAN.replace("10716", " 387").replace("11103", " 762")
    g = parse_mepco_text(bad)["fields"]
    assert "prev" not in g and g["units"] == 387


def test_bill_from_fields_roundtrip():
    f = parse_mepco_text(_CLEAN, text_layer=True)["fields"]
    assert triage(bill_from_fields(f))["verdict"] == "no_action"



# ---- OCR text copied from real image-only MEPCO PDFs (numbers and labels only) ------------
_OCT_CREDIT = """
 Area Name          Unprotected          1
METER NO 77  MF 77 PREVIOUSREADING 7 PRESENTREADING 7 UNITS 44 PAYABLE
S-P 7654321 1 15984 ie 16175 aa 191 AFTER DUE Till 26-OCT-26 After 26-OCT-26
Pro-Rata based Present Reading instead of Recorded
Total Electricity Charges yet 7619 Arrears ele 0 El eu ou
Subsidies ce, 1081 Installment 3 0 sae a the
Net Electricity Charges 83.67 % Paes 6538 Adjustments as ra 0
Taxes 16.33 % AP 1276 WECredit -1,065 a iat Seat
Current Bill ore 7814 Lock Open Credit 0 site
Total FPA 1483 Fen A Ea
Grand Total cel 8232
"""

_OCT_207 = """
 Area Name          Unprotected          2
METER NO 7A7: ME 777 PREVIOUSREADING 7 PRESENTREADING 7 UNITS 44
S-P 123456 1 18875 19082 207) SURCHARGE 417 833
Total Electricity Charges ped 8454 Arrears Sele 0 AFTER DUE Till 26-OCT-26 After 26-OCT-26
Subsidies ae 126 Installment 43 0 ad Eo 10,612 11,028
Net Electricity Charges 83.7 % yeti 8328 Adjustments ay 0
Taxes 16.3% A 1622 W.ECredit 0 ae aegis
Current Bill dwzr 9950 Lock Open Credit 0 RR bene
Total FPA 245 aes asians.
Grand Total euf 10195
"""


def test_units_are_not_confused_with_neighbouring_columns():
    """OCR put dates and surcharge amounts on the same line as the units (used to read 26 and 833)."""
    f = parse_mepco_text(_OCT_207)["fields"]
    assert (f["prev"], f["curr"], f["units"]) == (18875, 19082, 207)
    f = parse_mepco_text(_OCT_CREDIT)["fields"]
    assert (f["prev"], f["curr"], f["units"]) == (15984, 16175, 191)


def test_negative_credit_is_read_and_stray_noise_is_ignored():
    f = parse_mepco_text(_OCT_CREDIT)["fields"]
    assert f["other"] == -1065                      # 'WECredit -1,065'; the '3' by Installment is noise
    assert (f["total_charges"], f["subsidies"], f["net"]) == (7619, 1081, 6538)
    assert f["prorata"] is True
    g = parse_mepco_text(_OCT_207)["fields"]
    assert g["other"] == 0                          # 'Installment 43 0': 43 is noise


def test_full_roundtrip_on_real_ocr_text_gives_no_complaint():
    for text in (_OCT_CREDIT, _OCT_207):
        assert triage(bill_from_fields(parse_mepco_text(text)["fields"]))["verdict"] == "no_action"


# ---- OCR text from a real PHOTO of a paper bill (WhatsApp-compressed, tilted, shadows) ------
_PHOTO_AUG = """
 CONSER  lS ER a 8 STAT 3 READINGDATE -SSUEDATE
GIMETER INFO PAYABLE WITHIN
MELA PREVIOUSREADING 1  PRESENTREADING 27 UNITS : Me ee: 18,562
:  eee
a 10319 10716 397 ,
 LP
SURCHARGE 769 1537
METERNO sp 0000000 Fuel Price Adjustment foc Jun-26 @0,7803/KWH  od fae
 Total Electricity Charges Z ae 15,376 Arrears erie
Subsidies arts 0 Installement oa
Net Electricity Chargesg3 63% Aine 15,376 Adjustments te . :
Taxes 16.37% ee 3,010 SSE VWQRL ESI Cte
 Current Bill Jiste 18,386
Mine Total Fpa: 177,03 aks a ee rk ,
 Grand Total bie 18,563 Els ee era
"""


def test_photo_text_digits_stuck_to_letters_are_not_numbers():
    """OCR read '83.63%' as 'g3 63%'; the 'g3' must not become net charges = 3."""
    f = parse_mepco_text(_PHOTO_AUG)["fields"]
    assert f["net"] == 15376 and f["total_charges"] == 15376


def test_photo_text_readings_units_and_charges():
    r = parse_mepco_text(_PHOTO_AUG)
    f = r["fields"]
    assert (f["prev"], f["curr"], f["units"], f["mf"]) == (10319, 10716, 397, 1)
    assert r["confidence"]["mf"] == "low"             # MF digit was not read, so it was assumed
    assert (f["taxes"], f["current"], f["fpa"], f["grand"], f["other"]) == (3010, 18386, 177, 18563, 0)
    assert triage(bill_from_fields(f))["verdict"] == "no_action"


def test_a_leading_letter_is_not_mistaken_for_a_meter_number_prefix():
    f = parse_mepco_text("PREVIOUS READING UNITS\na 10319 10716 397 ,")["fields"]
    assert (f["prev"], f["curr"], f["units"]) == (10319, 10716, 397)


def test_a_stray_number_beside_a_charge_is_repaired_only_when_a_consistent_set_exists():
    """Real case: a renderer made OCR read net charges as 72 (stray digits) instead of 6538."""
    stray = _OCT_CREDIT.replace("Net Electricity Charges 83.67 % Paes 6538", "Net Electricity Charges 83.67 % 72 Paes 6538")
    r = parse_mepco_text(stray)
    assert r["fields"]["net"] == 6538 and r["confidence"]["net"] == "low"
    assert any("make the bill's own totals add up" in w for w in r["warnings"])
    assert triage(bill_from_fields(r["fields"]))["verdict"] == "no_action"
    # a GENUINE error has no consistent alternative, so it is not hidden:
    wrong = _OCT_CREDIT.replace("Paes 6538", "Paes 6588")
    assert triage(bill_from_fields(parse_mepco_text(wrong)["fields"]))["verdict"] == "complain"


def test_a_scanned_pdf_is_turned_into_an_image_without_any_extra_program(tmp_path):
    """pypdfium2 is pip-only, so this works on Windows with nothing but `pip install`."""
    pytest.importorskip("pypdfium2")
    from PIL import Image
    from bill_watchdog.ocr import _render_pdf_page
    pdf = tmp_path / "scan.pdf"
    Image.new("RGB", (600, 800), "white").save(pdf)
    png = _render_pdf_page(str(pdf), str(tmp_path))
    assert Image.open(png).size[0] > 2000                       # rendered at about 300 dpi
