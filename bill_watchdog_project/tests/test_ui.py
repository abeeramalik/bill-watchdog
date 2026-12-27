"""Headless tests of the Streamlit screen (no browser needed)."""
from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

APP = str(Path(__file__).resolve().parent.parent / "app.py")


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("BILL_WATCHDOG_DB", str(tmp_path / "t.db"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    return at


def test_read_button_disabled_until_a_file_is_chosen(app):
    assert app.button(key="read").disabled


def test_manual_fields_appear_only_after_pressing_add_manually(app):
    assert not app.number_input
    app.button(key="add_manual").click().run()
    assert app.number_input(key="in_units").value == 0


def test_read_details_show_without_a_button_and_numbers_stay_hidden(app):
    app.button(key="load_sample").click().run()
    app.button(key="check").click().run()                      # works with the numbers hidden
    assert not app.number_input
    assert any("Line-by-line" in m.value for m in app.markdown)


def test_sample_bill_needs_no_action_and_can_be_saved(app):
    app.button(key="load_sample").click().run()
    app.button(key="check").click().run()
    assert any("No action" in s.value for s in app.success)
    app.button(key="save").click().run()
    assert any("Saved 2026-09" in s.value for s in app.success)


def test_inflated_total_is_flagged_with_placeholder_letter(app):
    app.button(key="load_sample").click().run()
    app.button(key="add_manual").click().run()
    app.number_input(key="in_grand").set_value(19056).run()
    app.button(key="check").click().run()
    assert any("Billing error" in e.value for e in app.error)
    letter = app.text_area(key="letter_box").value
    assert "[CONSUMER NAME]" in letter and "300.00" in letter


def test_empty_input_shows_a_warning_not_a_verdict(app):
    app.button(key="add_manual").click().run()
    app.button(key="check").click().run()
    assert any("at least the units" in e.value for e in app.error)


def test_ocr_reads_are_locked_until_the_user_confirms(app):
    app.button(key="load_sample").click().run()
    app.session_state["read_info"] = {"how": "OCR of image", "warnings": [], "low": []}
    app.session_state["confirm_ocr"] = False
    app.run()
    assert app.button(key="check").disabled
    app.checkbox(key="confirm_ocr").check().run()
    assert not app.button(key="check").disabled


# ====================================================================== public deployment
@pytest.fixture
def public_app(tmp_path, monkeypatch):
    db = tmp_path / "must_not_exist.db"
    monkeypatch.setenv("BILL_WATCHDOG_MODE", "public")
    monkeypatch.setenv("BILL_WATCHDOG_DB", str(db))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ALLOW_AI", raising=False)
    monkeypatch.delenv("RULES_URL", raising=False)
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    at.db_path = db
    return at


def test_public_mode_says_what_really_happens(public_app):
    text = " ".join(c.value for c in public_app.caption)
    assert "Public web app" in text and "not saved" in text
    assert "Everything runs on this computer" not in text


def test_public_mode_has_delete_my_data_and_no_ai_option(public_app):
    assert public_app.button(key="wipe").label == "Delete my data"
    assert "Improve letter wording with AI" not in [c.label for c in public_app.checkbox]


def test_public_history_lives_in_memory_only(public_app):
    public_app.button(key="load_sample").click().run()
    public_app.button(key="check").click().run()
    public_app.button(key="save").click().run()
    assert any("for this session only" in s.value for s in public_app.success)
    assert len(public_app.dataframe) >= 1                      # the saved bill is shown...
    assert not public_app.db_path.exists()                     # ...but no database file was written


def test_delete_my_data_wipes_the_form_the_result_and_the_history(public_app):
    public_app.button(key="load_sample").click().run()
    public_app.button(key="check").click().run()
    public_app.button(key="save").click().run()
    public_app.button(key="wipe").click().run()
    assert not public_app.number_input                          # back to the upload-only screen
    public_app.button(key="add_manual").click().run()
    assert public_app.number_input(key="in_units").value == 0
    assert not any("No action" in s.value for s in public_app.success)
    assert any("No saved bills yet" in i.value for i in public_app.info)


def test_sessions_do_not_share_history(tmp_path, monkeypatch):
    monkeypatch.setenv("BILL_WATCHDOG_MODE", "public")
    monkeypatch.setenv("BILL_WATCHDOG_DB", str(tmp_path / "x.db"))
    a = AppTest.from_file(APP, default_timeout=30).run()
    a.button(key="load_sample").click().run()
    a.button(key="check").click().run()
    a.button(key="save").click().run()
    b = AppTest.from_file(APP, default_timeout=30).run()       # a second visitor
    assert any("No saved bills yet" in i.value for i in b.info)


# ====================================================================== rules shown to the user
def test_the_user_is_told_which_rules_were_used_and_that_they_are_unverified(app):
    app.button(key="load_sample").click().run()
    app.button(key="check").click().run()
    md = " ".join(m.value for m in app.markdown)
    assert "Not fully verified" in md and "slab_rates" in md and "nepra.org.pk" in md


def test_a_month_with_no_rules_is_checked_on_arithmetic_only(app):
    app.button(key="load_sample").click().run()
    app.button(key="add_manual").click().run()
    app.text_input(key="in_month").set_value("2027-03").run()
    app.button(key="check").click().run()
    assert any("No tariff rules cover" in i.value for i in app.info)
    assert any("No action" in s.value for s in app.success)


def test_loading_the_sample_tells_the_user_where_to_look(app):
    app.button(key="load_sample").click().run()
    assert any("Sample bill loaded" in s.value and "Check my bill" in s.value for s in app.success)
    app.button(key="add_manual").click().run()
    assert app.number_input(key="in_units").value == 387          # the hidden form really was filled


def test_the_title_has_no_icon(app):
    assert app.title[0].value == "Bill Watchdog"