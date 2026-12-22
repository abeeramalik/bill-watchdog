"""Rules stay current without code changes: dated, validated, source-tracked, updatable."""
import copy
import json

import pytest

from bill_watchdog.agent import triage
from bill_watchdog.rules import (bundled_rulesets, default_ruleset, describe, get_rules,
                                 load_cache, select_ruleset, update_cache, validate_ruleset)
from bill_watchdog.samples import REAL_MEPCO_AUG26, REAL_MEPCO_SEP26


def make(**kw):
    rs = copy.deepcopy(default_ruleset())
    rs.update(kw)
    return rs


# ------------------------------------------------------------------ validation
def test_the_bundled_rules_are_valid_and_say_what_is_verified():
    for rs in bundled_rulesets():
        assert validate_ruleset(rs) == []
    d = describe(default_ruleset())
    assert d["covers"] == "2026-08 to 2026-10"
    assert "slab_rates" in d["verified_components"] and "fc_surcharge" in d["unverified_components"]
    assert d["verified"] is False               # not everything is verified, so it must not escalate


@pytest.mark.parametrize("mutate, expect", [
    (lambda r: r["tariff"]["slabs"][0].update(rate=500), "out of range"),
    (lambda r: r["tariff"]["slabs"][1].update(upto=50), "limits must increase"),
    (lambda r: r["tariff"]["slabs"][-1].update(upto=900), "open-ended"),
    (lambda r: r.update(effective_from="2026-12", effective_to="2026-01"), "after"),
    (lambda r: r.update(effective_from="Aug 2026"), "YYYY-MM"),
    (lambda r: r.update(sources=[]), "sources"),
    (lambda r: r.update(verified="yes"), "verified"),
    (lambda r: r["extras"].update(fc_surcharge_per_unit=99), "fc_surcharge"),
    (lambda r: r["tariff"]["taxes"][0].update(rate_percent=90), "rate_percent"),
    (lambda r: r.pop("tariff"), "missing"),
])
def test_junk_or_tampered_rules_are_rejected(mutate, expect):
    rs = copy.deepcopy(default_ruleset())
    mutate(rs)
    assert any(expect in p for p in validate_ruleset(rs)), validate_ruleset(rs)


# ------------------------------------------------------------------ selection by bill month
def test_the_rule_set_is_chosen_by_bill_month_and_missing_months_have_none():
    sets = bundled_rulesets()
    assert select_ruleset("2026-09", sets)["id"] == default_ruleset()["id"]
    assert select_ruleset("2026-11", sets) is None and select_ruleset("2025-01", sets) is None
    assert select_ruleset(None, sets) is None and select_ruleset("", sets) is None


def test_a_bill_month_without_rules_is_checked_on_arithmetic_only():
    b = copy.deepcopy(REAL_MEPCO_SEP26)
    b["month"] = "2027-03"                                    # no rules cover this month
    r = triage(b)
    assert r["verdict"] == "no_action" and r["rules"] is None and r["gap"] is None
    assert any("No tariff rules cover" in n for n in r["notes"])
    b["printed"]["grand_total"] += 300                        # arithmetic errors are still caught
    assert triage(b)["verdict"] == "complain"


def test_unverified_rules_never_suggest_a_complaint_but_verified_ones_can():
    b = copy.deepcopy(REAL_MEPCO_AUG26)
    b["printed"].update(total_charges=17500, net_charges=17500, current_bill=20510, grand_total=20687)
    unverified = triage(b, rules=make(verified=False))
    verified = triage(b, rules=make(verified=True))
    assert unverified["verdict"] == "no_action" and any("not fully verified" in n for n in unverified["notes"])
    assert verified["verdict"] == "request_breakdown"


# ------------------------------------------------------------------ staying current online
@pytest.fixture
def remote(tmp_path):
    good = make(id="disco-a1a-2026-11-to-12", effective_from="2026-11", effective_to="2026-12",
                published="2026-11-02", verified=True)
    bad = make(id="broken-set")
    bad["tariff"]["slabs"][0]["rate"] = 999
    f = tmp_path / "index.json"
    f.write_text(json.dumps({"rulesets": [good, bad]}))
    return f.as_uri(), str(tmp_path / "cache" / "rules.json")


def test_new_rules_are_fetched_validated_and_cached(remote):
    url, cache = remote
    res = update_cache(url, cache)
    assert res["ok"] and res["added"] == 1 and len(res["rejected"]) == 1     # junk set refused
    assert [r["id"] for r in load_cache(cache)] == ["disco-a1a-2026-11-to-12"]
    got = get_rules("2026-11", cache_path=cache)
    assert got["id"] == "disco-a1a-2026-11-to-12" and got["verified"] is True
    assert get_rules("2026-09", cache_path=cache)["id"] == default_ruleset()["id"]   # old months still work


def test_going_offline_keeps_the_last_good_rules(remote, tmp_path):
    url, cache = remote
    update_cache(url, cache)
    down = update_cache((tmp_path / "missing.json").as_uri(), cache)
    assert down["ok"] is False and "Error" in down["error"]
    assert get_rules("2026-12", cache_path=cache) is not None                # cache untouched


def test_only_https_urls_are_accepted(tmp_path):
    res = update_cache("http://example.com/rules.json", str(tmp_path / "c.json"))
    assert res["ok"] is False and "https" in res["error"]


def test_a_tampered_cache_file_cannot_smuggle_in_bad_rates(remote, tmp_path):
    url, cache = remote
    update_cache(url, cache)
    data = json.load(open(cache))
    data["rulesets"][0]["tariff"]["slabs"][0]["rate"] = 4000
    json.dump(data, open(cache, "w"))
    assert load_cache(cache) == [] and get_rules("2026-11", cache_path=cache) is None


def test_the_newest_published_version_of_a_rule_set_wins(remote, tmp_path):
    url, cache = remote
    newer = make(published="2099-01-01", verified=True)
    f = tmp_path / "new.json"
    f.write_text(json.dumps([newer]))
    update_cache(f.as_uri(), cache)
    assert get_rules("2026-09", cache_path=cache)["published"] == "2099-01-01"


def test_an_oversized_rules_file_is_refused(tmp_path):
    f = tmp_path / "huge.json"
    f.write_text("[" + " " * 2_100_000 + "]")
    res = update_cache(f.as_uri(), str(tmp_path / "c.json"))
    assert res["ok"] is False and "too large" in res["error"]
