"""Effective-dated, source-tracked rule sets (tariffs, surcharges, adjustments).

Why this exists: tariffs, surcharges and adjustments change (every July, every quarter, every
month for fuel). Rules therefore live in DATA files, not in code:

  * every rule set says which bill months it covers (effective_from / effective_to)
  * every rule set names its sources and whether it is VERIFIED against an official notification
  * a bill month with no rule set => the tariff check is skipped and the app says so
  * an unverified rule set can inform the user but can never trigger a complaint letter
  * new rule sets can be published online (RULES_URL) and are validated before use

Nothing here asks an LLM to guess rates while a bill is being checked.
"""
import glob
import json
import os
import re
import urllib.request

SCHEMA_VERSION = 1
RULES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rules")
REQUIRED = ["schema_version", "id", "effective_from", "effective_to", "verified",
            "sources", "tariff", "extras"]


def _is_month(s):
    return isinstance(s, str) and re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", s) is not None


def _num(x, lo, hi):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and lo <= x <= hi


def validate_ruleset(rs):
    """Return a list of problems (empty list = valid). The bounds are sanity limits that stop
    junk, typos and tampered files from being used, not tariff opinions."""
    if not isinstance(rs, dict):
        return ["rule set must be a JSON object"]
    problems = [f"missing '{k}'" for k in REQUIRED if k not in rs]
    if problems:
        return problems
    if rs["schema_version"] != SCHEMA_VERSION:
        problems.append(f"unsupported schema_version {rs['schema_version']!r}")
    if not isinstance(rs["id"], str) or not re.fullmatch(r"[A-Za-z0-9._-]{3,80}", rs["id"]):
        problems.append("id must be 3-80 characters of letters, digits, . _ -")
    if not (_is_month(rs["effective_from"]) and _is_month(rs["effective_to"])):
        problems.append("effective_from / effective_to must look like YYYY-MM")
    elif rs["effective_from"] > rs["effective_to"]:
        problems.append("effective_from is after effective_to")
    if not isinstance(rs["verified"], bool):
        problems.append("verified must be true or false")
    srcs = rs["sources"]
    if not (isinstance(srcs, list) and srcs and all(isinstance(s, dict) and s.get("url") for s in srcs)):
        problems.append("sources must be a non-empty list, each with a url")

    t = rs["tariff"]
    if not isinstance(t, dict) or t.get("mode") not in ("flat", "telescopic"):
        return problems + ["tariff.mode must be 'flat' or 'telescopic'"]
    for key, field, hi in (("slabs", "rate", 150), ("fixed_charge_per_kw", "rs", 5000)):
        rows = t.get(key)
        if not isinstance(rows, list) or not rows:
            problems.append(f"tariff.{key} must be a non-empty list")
            continue
        prev = 0
        for i, r in enumerate(rows):
            if not _num(r.get(field), 0.0001 if key == "slabs" else 0, hi):
                problems.append(f"{key}[{i}].{field} is out of range")
            up = r.get("upto")
            last = i == len(rows) - 1
            if up is None and not last:
                problems.append(f"{key}[{i}]: only the last row may have upto = null")
            elif up is not None and last:
                problems.append(f"{key}: the last row must be open-ended (upto = null)")
            elif up is not None:
                if not _num(up, 1, 100000) or up <= prev:
                    problems.append(f"{key}[{i}]: limits must increase")
                else:
                    prev = up
    for i, tx in enumerate(t.get("taxes", [])):
        if not _num(tx.get("rate_percent"), 0, 40):
            problems.append(f"taxes[{i}].rate_percent is out of range")
    if not _num(t.get("tolerance_rs", 1.0), 0, 100):
        problems.append("tariff.tolerance_rs is out of range")

    x = rs["extras"]
    if not isinstance(x, dict):
        return problems + ["extras must be an object"]
    if not _num(x.get("fc_surcharge_per_unit", 0), 0, 20):
        problems.append("extras.fc_surcharge_per_unit is out of range")
    for name, v in (x.get("qta_candidates") or {}).items():
        if not _num(v, -20, 20):
            problems.append(f"extras.qta_candidates[{name!r}] is out of range")
    for m, v in (x.get("fuel_adjustment_by_bill_month") or {}).items():
        if not _is_month(m) or not _num(v, 0, 20):
            problems.append(f"extras.fuel_adjustment_by_bill_month[{m!r}] is invalid")
    return problems


def _load_dir(folder):
    out, rejected = [], []
    for path in sorted(glob.glob(os.path.join(folder, "*.json"))):
        try:
            rs = json.load(open(path, encoding="utf-8"))
        except (OSError, ValueError) as e:
            rejected.append((os.path.basename(path), [f"unreadable: {e}"]))
            continue
        problems = validate_ruleset(rs)
        (rejected.append((os.path.basename(path), problems)) if problems else out.append(rs))
    return out, rejected


def bundled_rulesets():
    """Rule sets shipped inside the package (always available, works offline)."""
    return _load_dir(RULES_DIR)[0]


def default_ruleset():
    """The newest bundled rule set (used by code that has no bill month, e.g. unit tests)."""
    return sorted(bundled_rulesets(), key=lambda r: r.get("published", ""))[-1]


def _parse_remote(payload):
    items = payload if isinstance(payload, list) else (payload or {}).get("rulesets", [])
    good, rejected = [], []
    for rs in items:
        problems = validate_ruleset(rs)
        (rejected.append((rs.get("id", "?") if isinstance(rs, dict) else "?", problems)) if problems
         else good.append(rs))
    return good, rejected


def fetch_remote(url, timeout=8):
    """Download a rule-set file. Only https:// (and file:// for tests) is accepted.
    Returns (valid_rulesets, rejected). Raises on network errors."""
    if not url.startswith(("https://", "file://")):
        raise ValueError("RULES_URL must start with https://")
    limit = 2_000_000
    with urllib.request.urlopen(url, timeout=timeout) as r:
        raw = r.read(limit + 1)                      # never read more than the limit
    if len(raw) > limit:
        raise ValueError("rules file is too large")
    return _parse_remote(json.loads(raw.decode("utf-8")))


def update_cache(url, cache_path, timeout=8):
    """Fetch rules from `url` and keep a last-known-good copy at `cache_path`.
    Never raises: returns {"ok", "added", "rejected", "error"} so the app keeps working offline."""
    try:
        good, rejected = fetch_remote(url, timeout)
    except Exception as e:                                   # network down, bad JSON, wrong scheme
        return {"ok": False, "added": 0, "rejected": [], "error": f"{type(e).__name__}: {e}"}
    if good:
        os.makedirs(os.path.dirname(cache_path) or ".", exist_ok=True)
        tmp = cache_path + ".tmp"
        json.dump({"rulesets": good}, open(tmp, "w", encoding="utf-8"), indent=2)
        os.replace(tmp, cache_path)                          # atomic: never a half-written file
    return {"ok": True, "added": len(good), "rejected": rejected, "error": None}


def load_cache(cache_path):
    try:
        return _parse_remote(json.load(open(cache_path, encoding="utf-8")))[0]
    except (OSError, ValueError):
        return []


def available_rulesets(cache_path=None, extra=None):
    """Bundled + cached-remote + extra rule sets. For the same id the newest 'published' wins."""
    merged = {}
    for rs in bundled_rulesets() + (load_cache(cache_path) if cache_path else []) + list(extra or []):
        old = merged.get(rs["id"])
        if old is None or rs.get("published", "") >= old.get("published", ""):
            merged[rs["id"]] = rs
    return list(merged.values())


def select_ruleset(month, rulesets):
    """The rule set covering this bill month (newest published wins), or None."""
    if not _is_month(month):
        return None
    hits = [r for r in rulesets if r["effective_from"] <= month <= r["effective_to"]]
    return sorted(hits, key=lambda r: r.get("published", ""))[-1] if hits else None


def get_rules(month, cache_path=None, extra=None):
    return select_ruleset(month, available_rulesets(cache_path, extra))


def describe(rs):
    """Short, human-readable facts about a rule set, for the UI."""
    if rs is None:
        return None
    return {"id": rs["id"], "title": rs.get("title", rs["id"]), "verified": rs["verified"],
            "covers": f"{rs['effective_from']} to {rs['effective_to']}",
            "verified_components": rs.get("verified_components", []),
            "unverified_components": rs.get("unverified_components", []),
            "note": rs.get("verification_note", ""), "sources": rs["sources"],
            "published": rs.get("published", "")}
