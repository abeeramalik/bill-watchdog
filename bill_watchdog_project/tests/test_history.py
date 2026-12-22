from bill_watchdog.history import add_bill, connect, get_history, usage_spike


def _mk(u):
    return {"units": u, "load_kw": 2, "fca_rate": 3.0, "billed": {"energy": u * 30, "total": u * 40}}


def test_db_add_read_and_update():
    c = connect(":memory:")
    add_bill(c, "2026-05", _mk(200))
    add_bill(c, "2026-05", _mk(250))   # same month -> update, not duplicate
    add_bill(c, "2026-06", _mk(210))
    h = get_history(c)
    assert [r["month"] for r in h] == ["2026-05", "2026-06"] and h[0]["units"] == 250


def test_spike_flagged_and_normal():
    c = connect(":memory:")
    for m, u in [("2026-04", 200), ("2026-05", 210), ("2026-06", 205), ("2026-07", 400)]:
        add_bill(c, m, _mk(u))
    assert usage_spike(c, "2026-07")["flag"] is True
    assert usage_spike(c, "2026-06")["flag"] is False


def test_spike_needs_history():
    c = connect(":memory:")
    add_bill(c, "2026-07", _mk(400))
    assert usage_spike(c, "2026-07")["flag"] is False


def test_findings_status_saved():
    c = connect(":memory:")
    add_bill(c, "2026-05", _mk(200), findings=[{"item": "energy", "ok": False}])
    assert get_history(c)[0]["tariff_ok"] == 0

