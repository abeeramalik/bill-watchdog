"""The meter-photo check: the CNN's reading of the display against the billed present reading."""
import copy

import numpy as np
from PIL import Image
from streamlit.testing.v1 import AppTest

from bill_watchdog.agent import draft_complaint, triage
from bill_watchdog.meter.reading import read_meter_from_bytes
from bill_watchdog.meter.synth import make_sample
from bill_watchdog.ocr import bill_from_fields, parse_mepco_text
from bill_watchdog.samples import REAL_MEPCO_AUG26, REAL_MEPCO_OCT26_CREDIT
from bill_watchdog.tariff import verify_summary_bill


def with_meter(base, digits, **extra):
    b = copy.deepcopy(base)
    b["meter_digits"] = digits
    b.update(extra)
    return b


def finding(bill):
    return [f for f in verify_summary_bill(bill) if f["item"] == "meter_photo_vs_billed_reading"]


def test_a_matching_display_passes_and_is_noted():
    b = with_meter(REAL_MEPCO_AUG26, "1071623")             # display 10716.23, billed present reading 10716
    assert finding(b)[0]["ok"]
    r = triage(b)
    assert r["verdict"] == "no_action" and any("agrees with the billed present reading" in n for n in r["notes"])


def test_a_billed_reading_higher_than_the_meter_shows_is_worth_asking_about():
    b = with_meter(REAL_MEPCO_AUG26, "1050023")             # meter shows 10500, bill charges 10716 (216 units more)
    r = triage(b)
    assert r["verdict"] == "request_breakdown" and r["review"][0]["diff"] == 216
    letter = draft_complaint(b, r)
    assert "meter photograph printed on my bill shows a reading of 10500" in letter
    assert "10716" in letter and "216 units higher" in letter
    assert "slab" not in letter and "itemised" not in letter       # a reading question, not a tariff question


def test_a_meter_showing_more_than_billed_is_only_a_note_and_the_bill_can_explain_it():
    b = with_meter(REAL_MEPCO_OCT26_CREDIT, "16187357", outstanding_units=12)   # real pro-rata bill: 16187 vs 16175
    r = triage(b)
    assert r["verdict"] == "no_action"
    assert any("12 units MORE" in n and "outstanding units" in n for n in r["notes"])
    assert any("carried to a later bill" in n for n in triage(with_meter(REAL_MEPCO_OCT26_CREDIT, "16187357"))["notes"])


def test_a_prorata_bill_with_a_lower_meter_reading_is_not_escalated():
    b = with_meter(REAL_MEPCO_OCT26_CREDIT, "16100000")
    assert triage(b)["verdict"] == "no_action"


def test_no_meter_digits_means_no_check():
    assert finding(copy.deepcopy(REAL_MEPCO_AUG26)) == []


def test_the_parser_reads_outstanding_units_and_the_bill_dict_carries_the_meter_digits():
    f = parse_mepco_text("STATUS Pro-Rata Consumption Outstanding Units : 12")["fields"]
    assert f["outstanding_units"] == 12
    bill = bill_from_fields({"units": 191, "curr": 16175, "meter_digits": "16187357", "outstanding_units": 12})
    assert bill["meter_digits"] == "16187357" and bill["outstanding_units"] == 12


def test_a_picture_with_a_display_gives_digits_and_the_strip_for_the_screen():
    strip, _, _ = make_sample(21, 0.1)
    row = Image.fromarray((strip * 255).astype(np.uint8)).resize((768, 192), Image.LANCZOS).convert("RGB")
    canvas = Image.new("RGB", (1100, 800), (190, 190, 190))
    canvas.paste(row, (200, 320))
    import io
    buf = io.BytesIO()
    canvas.save(buf, "PNG")
    res = read_meter_from_bytes(buf.getvalue(), "meter.png")
    assert res is not None and isinstance(res["digits"], str) and res["png"][:4] == b"\x89PNG"
    assert read_meter_from_bytes(_blank_png(), "blank.png") is None


def _blank_png():
    import io
    buf = io.BytesIO()
    Image.new("RGB", (600, 400), (200, 200, 200)).save(buf, "PNG")
    return buf.getvalue()


def test_the_screen_flags_a_reading_that_is_higher_than_the_meter(tmp_path, monkeypatch):
    from pathlib import Path
    monkeypatch.setenv("BILL_WATCHDOG_DB", str(tmp_path / "t.db"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "app.py"), default_timeout=30).run()
    at.button(key="load_sample").click().run()
    at.button(key="add_manual").click().run()
    at.text_input(key="in_meter").set_value("1110355").run()            # sample bill: present reading 11103
    at.button(key="check").click().run()
    at.run()
    assert any("agrees with the billed present reading" in i.value for i in at.info)
    at.text_input(key="in_meter").set_value("1050055").run()            # the meter shows 10500, bill says 11103
    at.button(key="check").click().run()
    assert any("Ask the company to check" in w.value for w in at.warning)
    assert "meter photograph printed on my bill shows a reading of 10500" in at.text_area(key="letter_box").value