"""Command line:  python -m bill_watchdog demo   |   python -m bill_watchdog ocr FILE"""
import copy
import json
import os
import sys

from .agent import draft_complaint, polish_with_llm, triage
from .history import add_bill, connect, usage_spike
from .ocr import bill_from_fields, read_bill
from .samples import REAL_MEPCO_SEP26
from .tariff import expected_bill, explain_gap, verify_bill, verify_summary_bill


def _tamper(**printed):
    b = copy.deepcopy(REAL_MEPCO_SEP26)
    b['printed'].update(printed)
    return b


def demo():
    print("--- Tariff check (sample overcharge of Rs 600 on energy) ---")
    bill = {"units": 320, "load_kw": 2, "fca_rate": 3.2}
    bill["billed"] = dict(expected_bill(bill))
    bill["billed"]["energy"] += 600
    findings = verify_bill(bill)
    for f in findings:
        print("OK  " if f["ok"] else "FLAG", f)
    print("\n--- Real MEPCO bill (Sep 2026) ---")
    for f in verify_summary_bill(REAL_MEPCO_SEP26):
        print("OK  " if f["ok"] else "CHECK", f["item"], "| billed", f["billed"],
              "expected", f["expected"], "diff", f["diff"])
    print("closest explanations of the printed net charges:")
    for s in explain_gap(REAL_MEPCO_SEP26)[:3]:
        print("  ", s)
    print("\n--- Agent decision on the real bill ---")
    r = triage(REAL_MEPCO_SEP26)
    print(r["verdict"], "|", r["notes"][0] if r["notes"] else "")
    print("\n--- Agent decision if the bill's total were inflated by Rs 300 ---")
    bad = _tamper(grand_total=19056)
    r = triage(bad)
    print(r["verdict"])
    letter, how = polish_with_llm(draft_complaint(bad, r))
    print(f"[letter source: {how}]\n{letter}")
    print("\n--- Usage spike check ---")
    conn = connect(":memory:")
    for m, u in [("2026-04", 210), ("2026-05", 230), ("2026-06", 220), ("2026-07", 380)]:
        add_bill(conn, m, {"units": u, "billed": {"total": u * 40.0}})
    print(usage_spike(conn, "2026-07"))


def ocr_cli(path):
    parsed, how = read_bill(path)
    print(f"Read via: {how}")
    for k, v in parsed["fields"].items():
        print(f"  {k:10s} {v!r:14} {parsed['confidence'].get(k, '')}")
    for w in parsed["warnings"]:
        print("  !", w)
    f = parsed["fields"]
    if all(k in f for k in ("units", "net", "grand")):
        r = triage(bill_from_fields(f))
        print("Verdict:", r["verdict"], "(only meaningful if the numbers above match your bill)")


def _read_source(path):
    """Text of an official notification: .txt/.md, or a PDF that has a text layer."""
    if path.lower().endswith(".pdf"):
        import pypdf
        text = "\n".join(pg.extract_text() or "" for pg in pypdf.PdfReader(path).pages)
        if len(text.strip()) < 500:
            sys.exit("This PDF has no text layer (it is a scan). OCR it first, e.g. with Tesseract, "
                     "and pass the text file.")
        return text
    return open(path, encoding="utf-8").read()


def propose_cli(args):
    from .maintainer import calibration_report, format_report, propose_ruleset
    text = _read_source(args.source)
    if len(text) > 80_000:
        print(f"Note: source is {len(text):,} characters; only the first 80,000 are sent. "
              "Pass just the relevant annex for best results.")
        text = text[:80_000]
    draft, report = propose_ruleset(text, args.from_month, args.to_month, args.url)
    cal = calibration_report(draft)
    out = args.out or f"rules_drafts/{draft['id']}.json"
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    json.dump(draft, open(out, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    print(format_report(draft, report, cal))
    print(f"\nDraft saved to {out}. It is UNVERIFIED. Compare it with the official document, edit it, "
          "set verified=true, then publish it (see README).")


def check_rules_cli(args):
    from .maintainer import calibration_report, format_report
    from .rules import validate_ruleset
    rs = json.load(open(args.file, encoding="utf-8"))
    problems = validate_ruleset(rs)
    report = {"problems": problems, "ungrounded": [], "llm_says_missing": [],
              "source_checked": bool(args.source)}
    if args.source and not problems:
        from .maintainer import ungrounded_numbers
        report["ungrounded"] = ungrounded_numbers(rs, _read_source(args.source))
    print(format_report(rs, report, calibration_report(rs) if not problems else
                        {"rows": [], "bills_checked": 0, "ok": False}))
    sys.exit(1 if problems else 0)


def publish_cli(args):
    from .maintainer import publish_ruleset
    rs = json.load(open(args.file, encoding="utf-8"))
    try:
        res = publish_ruleset(rs, args.index)
    except ValueError as e:
        sys.exit(str(e))
    print(f"{'Replaced' if res['replaced'] else 'Added'} {res['id']} in {args.index} "
          f"({res['total']} rule sets).")
    if not res["verified"]:
        print("Note: verified = false, so this set will inform users but never trigger a complaint.")
    print("Commit and push the index file; the app picks it up within a few hours.")


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="python -m bill_watchdog", description="Bill Watchdog tools")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("demo", help="sample overcharge + spike demo")
    o = sub.add_parser("ocr", help="show what the OCR reads from a bill PDF/photo")
    o.add_argument("file")
    p = sub.add_parser("propose", help="MAINTAINER: draft a rule set from an official notification (needs ANTHROPIC_API_KEY)")
    p.add_argument("source", help="official notification: .txt/.md or a PDF with a text layer")
    p.add_argument("--from", dest="from_month", required=True, help="first bill month, YYYY-MM")
    p.add_argument("--to", dest="to_month", required=True, help="last bill month, YYYY-MM")
    p.add_argument("--url", required=True, help="where the official notification can be found")
    p.add_argument("--out", help="where to save the draft (default rules_drafts/<id>.json)")
    c = sub.add_parser("check-rules", help="MAINTAINER: validate a rule file and test it on known-good bills")
    c.add_argument("file")
    c.add_argument("--source", help="official text to check the numbers against")
    q = sub.add_parser("publish", help="MAINTAINER: add a checked rule set to the published index")
    q.add_argument("file")
    q.add_argument("--index", default="published_rules/index.json")
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)
    if args.cmd in (None, "demo"):
        demo()
    elif args.cmd == "ocr":
        ocr_cli(args.file)
    elif args.cmd == "propose":
        propose_cli(args)
    elif args.cmd == "check-rules":
        check_rules_cli(args)
    elif args.cmd == "publish":
        publish_cli(args)


if __name__ == "__main__":
    main()
