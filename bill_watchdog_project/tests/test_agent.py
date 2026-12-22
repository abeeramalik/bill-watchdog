import copy

from bill_watchdog.agent import draft_complaint, polish_with_llm, triage
from bill_watchdog.rules import default_ruleset
from bill_watchdog.samples import REAL_MEPCO_SEP26
from bill_watchdog.tariff import verify_summary_bill


def _tamper(**printed):
    b = copy.deepcopy(REAL_MEPCO_SEP26)
    b["printed"].update(printed)
    return b


def test_agent_real_bill_needs_no_action():
    r = triage(REAL_MEPCO_SEP26)
    assert r["verdict"] == "no_action" and r["notes"]
    assert draft_complaint(REAL_MEPCO_SEP26, r) is None


def test_agent_complains_on_arithmetic_error():
    b = _tamper(grand_total=19056)                 # inflated by Rs 300
    r = triage(b)
    assert r["verdict"] == "complain"
    assert "current_plus_fpa_is_grand_total" in [f["item"] for f in r["confirmed"]]
    letter = draft_complaint(b, r)
    assert "[CONSUMER NAME]" in letter and "300.00" in letter


def test_agent_asks_breakdown_for_big_gap():
    b = _tamper(net_charges=17250, current_bill=20236, grand_total=20757)  # arithmetic still adds up
    verified = {**default_ruleset(), "verified": True}      # escalation needs VERIFIED rules
    r = triage(b, rules=verified)
    assert r["verdict"] == "request_breakdown"
    assert "itemised breakdown" in draft_complaint(b, r)
    assert triage(b)["verdict"] == "no_action"                # same bill, unverified rules


def test_llm_guardrail():
    draft = "Printed Rs 15,250.00 but expected Rs 14,510.02."
    good, how = polish_with_llm(draft, lambda p: "I paid Rs 15,250.00 yet I expected Rs 14,510.02.")
    assert how == "llm" and "I paid" in good
    bad, how = polish_with_llm(draft, lambda p: "Printed Rs 15,000.00 but expected Rs 14,510.02.")
    assert bad == draft and "rejected" in how
    broken, how = polish_with_llm(draft, lambda p: 1 / 0)
    assert broken == draft and "failed" in how


def test_missing_readings_skip_the_check_instead_of_flagging():
    b = copy.deepcopy(REAL_MEPCO_SEP26)
    b["curr_reading"] = b["prev_reading"] = 0
    assert "units_from_readings" not in [f["item"] for f in verify_summary_bill(b)]
    assert triage(b)["verdict"] == "no_action"

