"""The agent: decide whether a bill deserves a complaint, then draft the letter."""
import json
import os
import re
import urllib.request

from .rules import describe, get_rules
from .tariff import EXTRAS, TARIFF, explain_gap, slab_limit, verify_summary_bill


# ============================================================
# 4. AGENT: decide whether to complain, then draft the letter
# Privacy: the letter holds only numbers. Name / reference no. stay as
# [PLACEHOLDERS] for the user to fill in; nothing personal is ever sent to an LLM.
# ============================================================
CERTAIN = {"units_from_readings", "net_plus_taxes_is_current_bill",
           "current_plus_fpa_is_grand_total", "total_minus_subsidies_is_net"}   # pure arithmetic - no tariff assumptions
GAP_REVIEW_PERCENT = 5.0                        # unexplained gap above this -> ask for breakdown


def triage(bill, rules="auto", cache_path=None):
    """Decide what the findings are worth.
    complain           = bill contradicts its own arithmetic (certain error)
    request_breakdown  = big unexplained gap or FPA mismatch AND the rules are verified
    no_action          = everything certain passes; tariff signals are only noted

    rules: "auto" (pick the rule set for the bill's month), a rule-set dict, or None
    (no rules: arithmetic only). An UNVERIFIED rule set can inform but never escalate."""
    if isinstance(rules, str) and rules == "auto":
        rules = get_rules(bill.get("month"), cache_path)
    tariff = rules["tariff"] if rules else TARIFF
    extras = rules["extras"] if rules else EXTRAS
    findings = verify_summary_bill(bill, tariff, extras, use_tariff=rules is not None)
    confirmed = [f for f in findings if f["item"] in CERTAIN and not f["ok"]]
    review, notes, gap = [], [], None
    trusted = bool(rules and rules["verified"])
    fpa_off = [f for f in findings if f["item"] == "fpa_vs_fuel_adjustment" and not f["ok"]]

    if rules is None:
        notes.append(f"No tariff rules cover bill month {bill.get('month') or '(not entered)'}: only the "
                     "bill's own arithmetic was checked. Enter the bill month, or wait for updated rules.")
    else:
        best = explain_gap(bill, tariff, extras)[0]
        net = bill["printed"].get("total_charges") or bill["printed"]["net_charges"]
        pct = round(abs(best["residual"]) / net * 100, 2)
        gap = dict(best, percent_of_net=pct)
        if bill.get("prorata"):
            notes.append("Pro-rata bill (reading estimated): the base-tariff check is not reliable, "
                         "so only the bill's own arithmetic was checked.")
        elif pct > GAP_REVIEW_PERCENT:
            if trusted:
                review.append({"item": "net_charges_unexplained", **gap})
            else:
                notes.append(f"The charges differ from the tariff estimate by {pct}%, but the rules for "
                             "this month are not fully verified, so no complaint is suggested.")
        else:
            notes.append(f"Small unexplained gap of Rs {abs(best['residual']):,.2f} ({pct}%): "
                         f"likely adjustments not itemised on the bill. Not worth a complaint.")
        for f in fpa_off:
            if trusted:
                review.append(f)
            else:
                notes.append("The FPA differs from the estimate, but the fuel-adjustment rate is "
                             "unverified, so no complaint is suggested.")
    for f in (x for x in findings if x["item"] == "meter_photo_vs_billed_reading"):
        out = bill.get("outstanding_units")
        if f["ok"]:
            notes.append(f"Meter photo check: the display ({f['expected']:g}) agrees with the billed present reading "
                         f"({f['billed']:g}).")
        elif f["diff"] > 0 and not bill.get("prorata"):
            review.append(f)                      # billed reading HIGHER than the meter shows: worth asking about
        elif f["diff"] < 0:
            why = (f" The bill itself lists {out} outstanding units, which explains it." if out and abs(abs(f["diff"]) - out) <= 1
                   else " Units not billed now are normally carried to a later bill.")
            notes.append(f"The meter photo shows {abs(f['diff']):g} units MORE than the billed present reading "
                         f"({f['billed']:g}).{why}")
        else:
            notes.append(f"The billed present reading is {f['diff']:g} units higher than the meter photo shows, but "
                         "this is a pro-rata (estimated) bill, so the photo may be from another date.")
    verdict = "complain" if confirmed else ("request_breakdown" if review else "no_action")
    return {"verdict": verdict, "confirmed": confirmed, "review": review, "notes": notes,
            "gap": gap, "rules": rules, "rules_info": describe(rules)}


def slab_of(units, tariff=TARIFF):
    prev = 0
    for s in tariff["slabs"]:
        if units <= slab_limit(s):
            hi = "above" if s["upto"] is None else s["upto"]
            return prev + 1, hi, s["rate"]
        prev = s["upto"]


def draft_complaint(bill, result, month="[BILL MONTH]", tariff=TARIFF):
    """Template letter (works offline, no API key). Returns None when no action is needed."""
    if result["verdict"] == "no_action":
        return None
    tariff = (result.get("rules") or {}).get("tariff") or tariff   # the rules actually used
    p, u = bill["printed"], bill["units"]
    lo, hi, rate = slab_of(u, tariff)
    L = ["To: The Sub Divisional Officer, [SUB DIVISION], [ELECTRICITY COMPANY]",
         f"Subject: Request for review of electricity bill for {month}", "",
         "Consumer name: [CONSUMER NAME]",
         "Reference no.: [REFERENCE NO]   Consumer ID: [CONSUMER ID]", "",
         "Dear Sir/Madam,", ""]
    if result["verdict"] == "complain":
        L.append("I checked the figures printed on my bill and found the following "
                 "inconsistencies in its own arithmetic:")
        for f in result["confirmed"]:
            L.append(f"  - {f['item'].replace('_', ' ')}: printed Rs {f['billed']:,.2f}, "
                     f"should be Rs {f['expected']:,.2f} (difference Rs {f['diff']:,.2f})")
        L += ["", "Please correct the bill and issue a revised bill."]
    else:
        if any(f["item"] != "meter_photo_vs_billed_reading" for f in result["review"]):
            L.append(f"My consumption this month was {u:g} units, which falls in the {lo}-{hi} unit "
                     f"slab at Rs {rate} per unit for unprotected domestic consumers (as I understand "
                     f"the published tariff).")
        for f in result["review"]:
            if f["item"] == "meter_photo_vs_billed_reading":
                L.append(f"The meter photograph printed on my bill shows a reading of {f['expected']:g}, but the bill "
                         f"charges a present reading of {f['billed']:g}, which is {f['diff']:g} units higher.")
            elif f["item"] == "net_charges_unexplained":
                L.append(f"The bill shows {'Total' if p.get('total_charges') else 'Net'} Electricity Charges of Rs {(p.get('total_charges') or p['net_charges']):,.2f}. "
                         f"My own calculation, including the financing surcharge, is about "
                         f"Rs {f['total']:,.2f}, a difference of Rs {abs(f['residual']):,.2f}.")
            else:
                L.append(f"The FPA of Rs {f['billed']:,.2f} differs from my calculation of "
                         f"Rs {f['expected']:,.2f}.")
        if any(f["item"] == "meter_photo_vs_billed_reading" for f in result["review"]):
            L += ["", "Please check the recorded reading against the meter and correct the bill if it is wrong."]
        if any(f["item"] != "meter_photo_vs_billed_reading" for f in result["review"]):
            L += ["", "Please provide an itemised breakdown of these charges so I can understand "
                      "how they were calculated."]
    L += ["", "Thank you for your time.", "", "Sincerely,", "[CONSUMER NAME]", "[PHONE]"]
    return "\n".join(L)


def _numbers(text):
    return {n.replace(",", "").rstrip(".") for n in re.findall(r"\d[\d,]*\.?\d*", text)}


def _anthropic_call(prompt):
    body = json.dumps({"model": os.environ.get("BILL_WATCHDOG_MODEL", "claude-sonnet-5-5"),
                       "max_tokens": 1000,
                       "messages": [{"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages", data=body,
        headers={"content-type": "application/json",
                 "x-api-key": os.environ["ANTHROPIC_API_KEY"],
                 "anthropic-version": "2023-06-01"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)
    return "".join(b.get("text", "") for b in data["content"] if b.get("type") == "text")


def polish_with_llm(draft, call_llm=None):
    """Optional: let an LLM improve the wording. GUARDRAIL: if the LLM changes, drops or
    adds any number, its version is rejected and the template draft is used instead."""
    call_llm = call_llm or (_anthropic_call if os.environ.get("ANTHROPIC_API_KEY") else None)
    if call_llm is None:
        return draft, "template (no API key set)"
    prompt = ("Rewrite this complaint letter so it is clear and politely firm. Do NOT change, "
              "add or remove any number. Keep [PLACEHOLDERS] exactly as written. "
              "Return only the letter.\n\n" + draft)
    try:
        out = call_llm(prompt)
    except Exception as e:
        return draft, f"template (LLM call failed: {type(e).__name__})"
    if _numbers(out) != _numbers(draft):
        return draft, "template (LLM changed the figures - rejected)"
    return out, "llm"


