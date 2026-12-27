"""End to end: official notification -> LLM draft -> human verifies -> publish -> the live app uses it."""
import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

streamlit = pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

from bill_watchdog.maintainer import propose_ruleset, publish_ruleset  # noqa: E402
from bill_watchdog.rules import default_ruleset, get_rules, update_cache  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
BASE = default_ruleset()


def notification_text():
    rows = [f"{r['upto']} {r['rate']}" for r in BASE["tariff"]["slabs"]]
    rows += [f"{r['rs']}" for r in BASE["tariff"]["fixed_charge_per_kw"]]
    return "Official notification\n" + "\n".join(rows)


def llm(prompt):
    return json.dumps({"tariff": BASE["tariff"], "extras": BASE["extras"]})


def drafted(tmp_path):
    draft, _ = propose_ruleset(notification_text(), "2026-11", "2026-12", "https://nepra.org.pk/x.pdf", llm)
    return draft


def test_publishing_refuses_invalid_rules_and_replaces_by_id(tmp_path):
    index = tmp_path / "index.json"
    draft = drafted(tmp_path)
    assert publish_ruleset(draft, str(index)) == {"id": draft["id"], "replaced": False, "total": 1, "verified": False}
    assert publish_ruleset(draft, str(index))["replaced"] is True
    broken = copy.deepcopy(draft)
    broken["tariff"]["slabs"][0]["rate"] = 9999
    with pytest.raises(ValueError, match="invalid"):
        publish_ruleset(broken, str(index))
    assert len(json.load(open(index))["rulesets"]) == 1            # the bad one never got in


def test_cli_check_and_publish(tmp_path):
    f = tmp_path / "draft.json"
    f.write_text(json.dumps(drafted(tmp_path)))
    idx = tmp_path / "index.json"
    run = lambda *a: subprocess.run([sys.executable, "-m", "bill_watchdog", *a], capture_output=True,
                                    text=True, cwd=ROOT)
    check = run("check-rules", str(f))
    assert check.returncode == 0 and "Validation: OK" in check.stdout
    pub = run("publish", str(f), "--index", str(idx))
    assert pub.returncode == 0 and "never trigger a complaint" in pub.stdout
    bad = json.loads(f.read_text())
    bad["tariff"]["mode"] = "mystery"
    f.write_text(json.dumps(bad))
    assert run("publish", str(f), "--index", str(idx)).returncode != 0


def test_a_published_rule_set_reaches_the_running_app(tmp_path, monkeypatch):
    app_path = str(ROOT / "app.py")
    monkeypatch.setenv("BILL_WATCHDOG_DB", str(tmp_path / "t.db"))
    monkeypatch.setenv("BILL_WATCHDOG_RULES_CACHE", str(tmp_path / "cache.json"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    index = tmp_path / "index.json"
    index.write_text('{"rulesets": []}')
    monkeypatch.setenv("RULES_URL", index.as_uri())

    def check_november():
        at = AppTest.from_file(app_path, default_timeout=30).run()
        at.button(key="load_sample").click().run()
        at.button(key="add_manual").click().run()
        at.text_input(key="in_month").set_value("2026-11").run()
        at.button(key="check").click().run()
        at.run()
        return at

    # before publishing: November has no rules, the app says so and still checks the arithmetic
    before = check_november()
    assert any("No tariff rules cover" in i.value for i in before.info)

    # the maintainer drafts, a human verifies, the maintainer publishes
    draft = drafted(tmp_path)
    draft.update(verified=True, verified_components=["slab_rates", "fixed_charges"], unverified_components=[])
    publish_ruleset(draft, str(index))
    streamlit.cache_resource.clear()                               # stands in for the 6-hour refresh
    after = check_november()
    md = " ".join(m.value for m in after.markdown)
    assert draft["id"] in md or draft["title"] in md
    assert "Fully verified against official notifications" in md
    assert not any("No tariff rules cover" in i.value for i in after.info)