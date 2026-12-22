"""Maintainer tools: keep the rules current WITHOUT trusting an LLM with rates.

An LLM may READ an official notification and DRAFT a new rule set. It never decides anything:

  1. its draft is always saved as verified=false (it cannot mark its own work verified)
  2. every number in the draft must literally appear in the official text, or it is listed as
     "not found in the source"
  3. the draft is run against known-good real bills; a draft that makes good bills look wrong
     fails the calibration
  4. only a human who compared the draft with the official document sets verified=true

While a bill is being checked, no LLM is asked for rates, ever.
"""
import copy
import json
import re
from datetime import date

from .agent import _anthropic_call, triage
from .rules import default_ruleset, validate_ruleset
from .samples import ALL_REAL_BILLS

PROMPT = """You are reading an OFFICIAL electricity tariff notification and extracting numbers.

Copy numbers EXACTLY as printed. Never estimate, round, or fill in a value from memory.
If the notification does not state a value, copy it from the TEMPLATE unchanged and add its
path (for example "extras.fc_surcharge_per_unit") to "not_in_source".

Return ONLY JSON of this shape (same keys as the TEMPLATE):
{{"tariff": {{...}}, "extras": {{...}}, "not_in_source": ["path", ...]}}

TEMPLATE (shape and current values):
{template}

OFFICIAL NOTIFICATION TEXT:
{source}
"""


def _extract_json(text):
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("the LLM did not return JSON")
    try:
        return json.loads(m.group(0))
    except ValueError as e:
        raise ValueError(f"the LLM returned invalid JSON: {e}")


def _leaf_numbers(obj, path=""):
    """Every number in a draft, with its path. Settings that are not tariff facts are skipped."""
    if isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        yield path, float(obj)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("tolerance_rs", "mode"):
                continue
            yield from _leaf_numbers(v, f"{path}.{k}" if path else k)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _leaf_numbers(v, f"{path}[{i}]")


def numbers_in_text(text):
    return {round(float(t.replace(",", "")), 6) for t in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}


def ungrounded_numbers(draft, source_text):
    """Numbers in the draft that never appear in the official text (possible LLM inventions)."""
    seen = numbers_in_text(source_text)
    return [(path, v) for path, v in _leaf_numbers({"tariff": draft["tariff"], "extras": draft["extras"]})
            if round(v, 6) not in seen]


def propose_ruleset(source_text, effective_from, effective_to, source_url, call_llm=None, base=None):
    """Ask an LLM to draft a rule set from official text. Returns (draft, report).
    The draft is ALWAYS unverified, whatever the LLM claims."""
    call_llm = call_llm or _anthropic_call
    base = base or default_ruleset()
    template = json.dumps({"tariff": base["tariff"], "extras": base["extras"]}, indent=1)
    reply = call_llm(PROMPT.format(template=template, source=source_text))
    parsed = _extract_json(reply)
    today = date.today().isoformat()
    draft = {
        "schema_version": 1,
        "id": f"draft-{effective_from}-to-{effective_to}",
        "title": f"DRAFT drafted by an LLM from an official notification ({effective_from} to {effective_to})",
        "effective_from": effective_from, "effective_to": effective_to, "published": today,
        "verified": False, "drafted_by": "llm",
        "verified_components": [],
        "unverified_components": ["slab_rates", "fixed_charges", "fc_surcharge", "quarterly_adjustment",
                                  "taxes", "fuel_adjustment"],
        "verification_note": ("LLM DRAFT. Compare every number with the official document, then set "
                              "verified=true and list the verified components. Until then this set can only "
                              "inform, never trigger a complaint."),
        "sources": [{"title": "Official notification supplied by the maintainer", "url": source_url,
                     "checked": today, "covers": ["tariff"]}],
        "tariff": parsed.get("tariff", base["tariff"]),
        "extras": parsed.get("extras", base["extras"]),
    }
    report = {"problems": validate_ruleset(draft), "source_checked": True,
              "ungrounded": ungrounded_numbers(draft, source_text) if not validate_ruleset(draft) else [],
              "llm_says_missing": list(parsed.get("not_in_source", []))}
    return draft, report


def calibration_report(ruleset, bills=None):
    """Run known-good bills through a rule set, judged AS IF it were verified, to see what it
    would escalate. A good rule set leaves known-good bills at no_action."""
    rows = []
    for b in bills or ALL_REAL_BILLS:
        if not (ruleset["effective_from"] <= b.get("month", "") <= ruleset["effective_to"]):
            continue
        r = triage(b, rules={**copy.deepcopy(ruleset), "verified": True})
        rows.append({"month": b["month"], "units": b["units"], "verdict": r["verdict"],
                     "prorata": bool(b.get("prorata")),
                     "gap_percent": r["gap"]["percent_of_net"] if r["gap"] else None,
                     "best_explanation": r["gap"]["scenario"] if r["gap"] else None})
    return {"rows": rows, "bills_checked": len(rows),
            "ok": bool(rows) and all(r["verdict"] == "no_action" for r in rows)}


def format_report(draft, report, calibration):
    lines = [f"Rule set: {draft['id']}  ({draft['effective_from']} to {draft['effective_to']})",
             f"verified = {draft['verified']}   (a human must change this after checking the source)"]
    lines.append("Validation: " + ("OK" if not report["problems"] else "; ".join(report["problems"])))
    if report["ungrounded"]:
        lines.append("NOT FOUND in the official text (check or remove each one):")
        lines += [f"   {p} = {v}" for p, v in report["ungrounded"]]
    elif not report["problems"] and report.get("source_checked"):
        lines.append("Every number in the draft appears in the official text.")
    elif not report["problems"]:
        lines.append("Numbers were NOT compared with an official text (pass --source FILE to do that).")
    if report["llm_says_missing"]:
        lines.append("The LLM says the source did not state: " + ", ".join(report["llm_says_missing"]))
    lines.append(f"Calibration on {calibration['bills_checked']} known-good bills: "
                 + ("all stay at no_action" if calibration["ok"] else
                    "NO known-good bills in range" if not calibration["bills_checked"] else "FAILED"))
    for r in calibration["rows"]:
        gap = "pro-rata bill, tariff check skipped" if r["prorata"] else f"gap {r['gap_percent']}%"
        lines.append(f"   {r['month']}  {r['units']:>4} units  {r['verdict']:<18} {gap}")
    return "\n".join(lines)


def publish_ruleset(ruleset, index_path):
    """Add (or replace, by id) a rule set in the index file the app downloads from RULES_URL.
    Refuses invalid rule sets, so a typo can never reach users. Returns a short summary."""
    problems = validate_ruleset(ruleset)
    if problems:
        raise ValueError("not published, the rule set is invalid: " + "; ".join(problems))
    try:
        index = json.load(open(index_path, encoding="utf-8"))
    except FileNotFoundError:
        index = {"rulesets": []}
    sets = [r for r in index.get("rulesets", []) if r.get("id") != ruleset["id"]]
    replaced = len(sets) != len(index.get("rulesets", []))
    sets.append(ruleset)
    index["rulesets"] = sorted(sets, key=lambda r: (r["effective_from"], r["id"]))
    with open(index_path, "w", encoding="utf-8") as f:
        json.dump(index, f, indent=2, ensure_ascii=False)
        f.write("\n")
    return {"id": ruleset["id"], "replaced": replaced, "total": len(sets), "verified": ruleset["verified"]}
