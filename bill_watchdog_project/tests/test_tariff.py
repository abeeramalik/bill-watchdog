from bill_watchdog.samples import REAL_MEPCO_SEP26
from bill_watchdog.tariff import (TARIFF, energy_charge, expected_bill, expected_fpa,
                                  explain_gap, implied_fpa_rate, verify_bill, verify_summary_bill)


_T = {"mode": "telescopic", "tolerance_rs": 1.0,
      "slabs": [{"upto": 100, "rate": 10}, {"upto": 200, "rate": 20}, {"upto": None, "rate": 30}],
      "fixed_charge_per_kw": [{"upto": None, "rs": 100}],
      "taxes": [{"name": "gst", "rate_percent": 10, "base": ["energy", "fixed", "fca"]}]}


def test_telescopic():
    assert energy_charge(150, _T) == 100 * 10 + 50 * 20
    assert energy_charge(250, _T) == 1000 + 2000 + 50 * 30


def test_flat():
    assert energy_charge(150, dict(_T, mode="flat")) == 150 * 20


def test_correct_bill_passes():
    b = {"units": 150, "load_kw": 1, "fca_rate": 2}
    b["billed"] = expected_bill(b, _T)
    assert all(f["ok"] for f in verify_bill(b, _T))


def test_overcharge_flagged():
    b = {"units": 150, "load_kw": 1, "fca_rate": 2}
    b["billed"] = expected_bill(b, _T)
    b["billed"]["energy"] += 500
    assert "energy" in [f["item"] for f in verify_bill(b, _T) if not f["ok"]]


def test_total_must_add_up():
    b = {"units": 150, "load_kw": 1, "fca_rate": 2}
    b["billed"] = expected_bill(b, _T)
    b["billed"]["total"] = sum(b["billed"].values()) + 300  # wrong total
    assert "total_adds_up" in [f["item"] for f in verify_bill(b, _T) if not f["ok"]]


def test_real_mepco_bill_arithmetic_and_tariff_mode():
    res = {f["item"]: f for f in verify_summary_bill(REAL_MEPCO_SEP26)}
    assert res["units_from_readings"]["ok"]
    assert res["net_plus_taxes_is_current_bill"]["ok"]       # off by Rs 1 = rounding
    assert res["current_plus_fpa_is_grand_total"]["ok"]
    assert not res["net_charges_vs_base_tariff"]["ok"]       # ~Rs 740 unexplained gap
    assert 700 < res["net_charges_vs_base_tariff"]["diff"] < 780
    tel = dict(TARIFF, mode="telescopic")                    # wrong mode is far worse
    wrong = {f["item"]: f for f in verify_summary_bill(REAL_MEPCO_SEP26, tel)}
    assert wrong["net_charges_vs_base_tariff"]["diff"] > 3000


def test_fpa_uses_earlier_months_units():
    assert implied_fpa_rate(521, 211) == 2.469


def test_fpa_matches_fuel_adjustment_on_real_bill():
    res = {f["item"]: f for f in verify_summary_bill(REAL_MEPCO_SEP26)}
    assert res["fpa_vs_fuel_adjustment"]["ok"]            # 520.11 vs printed 521


def test_gap_mostly_explained_by_fc_surcharge():
    best = explain_gap(REAL_MEPCO_SEP26)[0]
    assert "FC surcharge" in best["scenario"]
    assert 100 < abs(best["residual"]) < 120              # ~Rs 110 still unexplained

