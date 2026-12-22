"""The LLM may draft rules, but cannot approve them, invent numbers, or break known-good bills."""
import copy
import json

import pytest

from bill_watchdog.maintainer import (calibration_report, numbers_in_text, propose_ruleset,
                                      ungrounded_numbers)
from bill_watchdog.rules import default_ruleset, validate_ruleset

BASE = default_ruleset()


def official_text(skip=()):
    """Stand-in for a notification: prints every slab and fixed charge (plus tax rates)."""
    rows = [f"{r['upto']} units {r['rate']}" for r in BASE["tariff"]["slabs"]]
    rows += [f"fixed {r['rs']}" for r in BASE["tariff"]["fixed_charge_per_kw"]]
    rows += [f"GST {t['rate_percent']}%" for t in BASE["tariff"]["taxes"]]
    rows += [f"surcharge {BASE['extras']['fc_surcharge_per_unit']}"]
    return "\n".join(r for r in rows if not any(str(s) in r for s in skip))


def llm_returning(tariff=None, extras=None, **extra):
    def fake(prompt):
        assert "OFFICIAL NOTIFICATION TEXT" in prompt        # the official text was actually supplied
        body = {"tariff": tariff or BASE["tariff"], "extras": extras or BASE["extras"], **extra}
        return "Here is the draft:\n```json\n" + json.dumps(body) + "\n```"
    return fake


def test_an_llm_draft_is_always_unverified_even_if_it_claims_otherwise():
    draft, report = propose_ruleset(official_text(), "2026-11", "2026-12", "https://example.org/n.pdf",
                                    call_llm=llm_returning(verified=True))
    assert draft["verified"] is False and draft["drafted_by"] == "llm"
    assert draft["verified_components"] == [] and validate_ruleset(draft) == []
    assert draft["sources"][0]["url"] == "https://example.org/n.pdf"


def test_numbers_must_appear_in_the_official_text():
    draft, report = propose_ruleset(official_text(), "2026-11", "2026-12", "https://x.org", llm_returning())
    assert not [u for u in report["ungrounded"] if u[0].startswith("tariff.slabs")]

    hallucinated = copy.deepcopy(BASE["tariff"])
    hallucinated["slabs"][2]["rate"] = 31.0                          # not in the text
    _, rep = propose_ruleset(official_text(), "2026-11", "2026-12", "https://x.org",
                             llm_returning(tariff=hallucinated))
    assert ("tariff.slabs[2].rate", 31.0) in rep["ungrounded"]


def test_a_number_missing_from_the_source_is_flagged_even_if_the_llm_copied_it_from_the_template():
    _, rep = propose_ruleset(official_text(skip=("36.46",)), "2026-11", "2026-12", "https://x.org",
                             llm_returning(not_in_source=["tariff.slabs[3].rate"]))
    assert ("tariff.slabs[3].rate", 36.46) in rep["ungrounded"]
    assert rep["llm_says_missing"] == ["tariff.slabs[3].rate"]


def test_unusable_llm_output_is_rejected_clearly():
    with pytest.raises(ValueError, match="JSON"):
        propose_ruleset("text", "2026-11", "2026-12", "https://x.org", call_llm=lambda p: "sorry, I can't")
    bad = copy.deepcopy(BASE["tariff"])
    bad["slabs"][0]["rate"] = 4000
    _, rep = propose_ruleset(official_text(), "2026-11", "2026-12", "https://x.org", llm_returning(tariff=bad))
    assert rep["problems"] and rep["ungrounded"] == []              # invalid drafts are not even compared


def test_known_good_bills_must_survive_a_new_rule_set():
    ok = calibration_report(BASE)
    assert ok["ok"] and ok["bills_checked"] == 5
    wrong = copy.deepcopy(BASE)
    for s in wrong["tariff"]["slabs"]:
        s["rate"] = round(s["rate"] * 0.6, 2)                        # understated rates -> big gaps
    assert calibration_report(wrong)["ok"] is False
    far_future = {**BASE, "effective_from": "2031-01", "effective_to": "2031-12"}
    assert calibration_report(far_future)["bills_checked"] == 0      # nothing to test against: not "ok"


def test_number_extraction_handles_commas_and_decimals():
    assert {1000.0, 22.44, 18.0} <= numbers_in_text("Fixed 1,000 and 22.44 plus GST 18%")


def test_the_report_never_claims_numbers_were_checked_when_no_source_was_given():
    from bill_watchdog.maintainer import format_report
    rep = {"problems": [], "ungrounded": [], "llm_says_missing": [], "source_checked": False}
    cal = calibration_report(BASE)
    assert "NOT compared" in format_report(BASE, rep, cal)
    assert "appears in the official text" not in format_report(BASE, rep, cal)
    assert "appears in the official text" in format_report(BASE, {**rep, "source_checked": True}, cal)
