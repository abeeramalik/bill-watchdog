"""Regression tests built from REAL MEPCO bills (numbers only).
Nothing in these bills is known to be wrong, so none may produce a complaint."""
import copy

import pytest

from bill_watchdog.agent import CERTAIN, triage
from bill_watchdog.samples import (ALL_REAL_BILLS, REAL_MEPCO_OCT26_207, REAL_MEPCO_OCT26_219,
                                   REAL_MEPCO_OCT26_CREDIT)
from bill_watchdog.samples import REAL_MEPCO_AUG26
from bill_watchdog.tariff import explain_gap, verify_summary_bill


@pytest.mark.parametrize("bill", ALL_REAL_BILLS, ids=["sep26", "oct26_191u_credit", "oct26_219u", "oct26_207u", "aug26_photo"])
def test_real_bills_are_never_flagged(bill):
    assert triage(bill)["verdict"] == "no_action"


@pytest.mark.parametrize("bill", ALL_REAL_BILLS)
def test_every_certain_arithmetic_check_passes_on_real_bills(bill):
    for f in verify_summary_bill(bill):
        if f["item"] in CERTAIN:
            assert f["ok"], f


def test_credit_line_is_part_of_the_arithmetic():
    """current 7814 + FPA 1483 - W.E credit 1065 = grand total 8232 (this used to be a false error)."""
    b = copy.deepcopy(REAL_MEPCO_OCT26_CREDIT)
    b["printed"]["other"] = 0                       # ignoring the credit WOULD look like an error
    assert triage(b)["verdict"] == "complain"
    assert triage(REAL_MEPCO_OCT26_CREDIT)["verdict"] == "no_action"


def test_tampered_grand_total_is_caught_on_every_real_bill():
    for bill in ALL_REAL_BILLS:
        b = copy.deepcopy(bill)
        b["printed"]["grand_total"] += 300
        assert triage(b)["verdict"] == "complain"


def test_subsidy_arithmetic_is_checked():
    b = copy.deepcopy(REAL_MEPCO_OCT26_219)
    b["printed"]["net_charges"] += 50               # total 8554 - subsidy 134 should be 8420
    r = triage(b)
    assert r["verdict"] == "complain"
    assert "total_minus_subsidies_is_net" in [f["item"] for f in r["confirmed"]]


def test_pro_rata_bills_skip_the_tariff_gap_check():
    r = triage(REAL_MEPCO_OCT26_CREDIT)
    assert not r["review"] and any("Pro-rata" in n for n in r["notes"])


def test_fpa_rate_check_runs_only_for_months_with_a_known_rate():
    sep = [f["item"] for f in verify_summary_bill(ALL_REAL_BILLS[0])]
    oct_ = [f["item"] for f in verify_summary_bill(REAL_MEPCO_OCT26_207)]
    assert "fpa_vs_fuel_adjustment" in sep and "fpa_vs_fuel_adjustment" not in oct_


def test_august_bill_reconciles_with_surcharge_and_qta_credit():
    """Aug-2026: slab energy + fixed charge + Rs 3.23 surcharge + the -1.9857 quarterly credit
    lands within Rs 10 of the printed Rs 15,376: the best confirmation of the model so far."""
    best = explain_gap(REAL_MEPCO_AUG26)[0]
    assert "credit -1.9857" in best["scenario"] and "fixed" in best["scenario"]
    assert abs(best["residual"]) < 10
