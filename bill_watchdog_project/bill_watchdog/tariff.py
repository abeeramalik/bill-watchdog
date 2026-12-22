"""Tariff rules and the verification engine (no I/O, no external packages)."""

# ============================================================
# 1. TARIFF  (EDIT THIS)
# Rates follow SRO 279(I)/2026 as reported by several tariff sites (they match
# each other, but confirm against the official NEPRA/DISCO notification).
# Third-party calculator sites DISAGREE with each other - never trust one blindly.
#
# mode = "flat" (CONFIRMED on a real MEPCO bill, Sep 2026, unprotected A-1a):
#   ALL units are billed at the rate of the slab the month's total reaches.
#   "telescopic" (each block at its own rate) only applies to PROTECTED consumers.
# ============================================================
from .rules import default_ruleset

# Built-in default (newest bundled rule set). Real checks pick the rule set for the BILL MONTH
# (see rules.get_rules); these names remain for code and tests that pass no month.
_DEFAULT_RULES = default_ruleset()
TARIFF = _DEFAULT_RULES["tariff"]
EXTRAS = _DEFAULT_RULES["extras"]


# ============================================================
# 2. ENGINE
# ============================================================
def slab_limit(slab):
    return float("inf") if slab["upto"] is None else slab["upto"]


def energy_charge(units, tariff=TARIFF):
    slabs = tariff["slabs"]
    if tariff["mode"] == "telescopic":
        total, prev = 0.0, 0
        for s in slabs:
            if units <= prev:
                break
            total += (min(units, slab_limit(s)) - prev) * s["rate"]
            prev = slab_limit(s)
        return round(total, 2)
    if tariff["mode"] == "flat":
        for s in slabs:
            if units <= slab_limit(s):
                return round(units * s["rate"], 2)
    raise ValueError("tariff 'mode' must be 'telescopic' or 'flat'")


def fixed_charge(units, load_kw, tariff=TARIFF):
    for s in tariff["fixed_charge_per_kw"]:
        if units <= slab_limit(s):
            return round(s["rs"] * load_kw, 2)


def expected_bill(bill, tariff=TARIFF):
    """bill needs: units, load_kw, fca_rate (Rs/unit as printed on the bill)."""
    c = {
        "energy": energy_charge(bill["units"], tariff),
        "fixed": fixed_charge(bill["units"], bill["load_kw"], tariff),
        "fca": round(bill["units"] * bill["fca_rate"], 2),
    }
    for t in tariff["taxes"]:
        c[t["name"]] = round(sum(c[b] for b in t["base"]) * t["rate_percent"] / 100, 2)
    return c


def verify_bill(bill, tariff=TARIFF):
    """Compare each billed line with the recomputed one; also check the total adds up."""
    exp = expected_bill(bill, tariff)
    tol = tariff.get("tolerance_rs", 1.0)
    findings = []
    for item, expected in exp.items():
        if item in bill["billed"]:
            billed = bill["billed"][item]
            diff = round(billed - expected, 2)
            findings.append({"item": item, "billed": billed, "expected": expected,
                             "diff": diff, "ok": abs(diff) <= tol})
    if "total" in bill["billed"]:
        parts = round(sum(v for k, v in bill["billed"].items() if k != "total"), 2)
        diff = round(bill["billed"]["total"] - parts, 2)
        findings.append({"item": "total_adds_up", "billed": bill["billed"]["total"],
                         "expected": parts, "diff": diff, "ok": abs(diff) <= tol})
    return findings


def verify_summary_bill(bill, tariff=TARIFF, extras=EXTRAS, use_tariff=True):
    """For bills that print only totals (e.g. MEPCO): net charges, taxes, FPA, grand total.
    Needs: prev_reading, curr_reading, mf, units, load_kw, and a `printed` dict with
    net_charges, taxes, current_bill, fpa, other (arrears etc.), grand_total.
    Arithmetic checks are certain. The base-tariff check is only a SIGNAL: the
    printed 'electricity charges' may include extra per-unit items not itemised."""
    p, tol, out = bill["printed"], tariff.get("tolerance_rs", 1.0), []

    def add(item, billed, expected, note=""):
        diff = round(billed - expected, 2)
        out.append({"item": item, "billed": billed, "expected": round(expected, 2),
                    "diff": diff, "ok": abs(diff) <= tol, "note": note})

    if bill.get("curr_reading"):      # skipped when readings were not read/entered (no false alarm)
        add("units_from_readings", bill["units"],
            (bill["curr_reading"] - bill["prev_reading"]) * bill["mf"])
    add("net_plus_taxes_is_current_bill", p["current_bill"], p["net_charges"] + p["taxes"])
    add("current_plus_fpa_is_grand_total", p["grand_total"],
        p["current_bill"] + p["fpa"] + p.get("other", 0))
    if p.get("total_charges"):         # Total electricity charges - subsidies = net charges
        add("total_minus_subsidies_is_net", p["net_charges"],
            p["total_charges"] - p.get("subsidies", 0))
    if bill.get("meter_digits") and bill.get("curr_reading"):
        from .meter.reading import compare_with_billed          # imported here: the meter package is optional
        cmp_ = compare_with_billed(bill["meter_digits"], bill["curr_reading"])
        if cmp_:
            add("meter_photo_vs_billed_reading", cmp_["billed"], cmp_["display"],
                "billed present reading versus the digits on the meter photograph")
    if not use_tariff:                 # no rule set covers this bill month: arithmetic checks only
        return out
    base = energy_charge(bill["units"], tariff) + fixed_charge(bill["units"], bill["load_kw"], tariff)
    # compare the charges BEFORE any subsidy with the tariff (a subsidy is a separate policy credit)
    add("net_charges_vs_base_tariff", p.get("total_charges") or p["net_charges"], base,
        "gap may be other per-unit charges not itemised; needs the detailed bill")
    fa_rate = extras.get("fuel_adjustment_by_bill_month", {}).get(bill.get("month"))
    if fa_rate and "fpa_units" in bill:       # the rate changes every month; unknown month = skip
        add("fpa_vs_fuel_adjustment", p["fpa"],
            expected_fpa(bill["fpa_units"], fa_rate),
            "FPA uses an EARLIER month's units and that month's NEPRA fuel adjustment")
    return out


def expected_fpa(fpa_units, fa_rate, duty_pct=1.5, gst_pct=18.0):
    """FPA = fuel adjustment x units of the FPA month, plus its own duty and GST."""
    fa = fpa_units * fa_rate
    duty = fa * duty_pct / 100
    return round(fa + duty + (fa + duty) * gst_pct / 100, 2)


def explain_gap(bill, tariff=TARIFF, extras=EXTRAS):
    """Try combinations of extra charges against the printed net charges.
    Returns scenarios sorted by how close they land (smallest residual first)."""
    p = bill["printed"]
    u, net = bill["units"], p.get("total_charges") or p["net_charges"]
    energy, fixed = energy_charge(u, tariff), fixed_charge(u, bill["load_kw"], tariff)
    out = []
    for with_fixed in (True, False):
        for with_fc in (True, False):
            for qname, q in [("no QTA", 0.0)] + list(extras["qta_candidates"].items()):
                total = energy + (fixed if with_fixed else 0)
                total += u * extras["fc_surcharge_per_unit"] if with_fc else 0
                total += u * q
                label = ["energy"] + (["fixed"] if with_fixed else []) + \
                        (["FC surcharge"] if with_fc else []) + ([qname] if q else [])
                out.append({"scenario": " + ".join(label), "total": round(total, 2),
                            "residual": round(net - total, 2)})
    return sorted(out, key=lambda s: abs(s["residual"]))


def implied_fpa_rate(fpa_amount, fpa_units):
    """FPA is billed on an EARLIER month's units (MEPCO prints which one)."""
    return round(fpa_amount / fpa_units, 3)


