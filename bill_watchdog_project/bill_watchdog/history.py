"""Local SQLite bill history and usage-spike check. Data never leaves the device."""
import json
import os
import sqlite3
from datetime import datetime


# ============================================================
# 3. HISTORY (local SQLite) + SPIKE CHECK
# ============================================================
_SCHEMA = """
CREATE TABLE IF NOT EXISTS bills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    month TEXT NOT NULL UNIQUE,            -- 'YYYY-MM'
    units REAL NOT NULL, load_kw REAL, fca_rate REAL,
    energy REAL, fixed REAL, fca REAL,
    electricity_duty REAL, gst REAL, other_fees REAL,
    total REAL NOT NULL,
    tariff_ok INTEGER,                     -- 1 passed, 0 flagged, NULL not checked
    findings_json TEXT,
    created_at TEXT NOT NULL
);
"""
_BILLED = ["energy", "fixed", "fca", "electricity_duty", "gst", "other_fees", "total"]


def connect(path="data/bills.db", threadsafe=False):
    folder = os.path.dirname(path)
    if path != ":memory:" and folder:
        os.makedirs(folder, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=not threadsafe)
    conn.row_factory = sqlite3.Row
    conn.execute(_SCHEMA)
    return conn


def add_bill(conn, month, bill, findings=None):
    """Store a bill. Adding the same month again updates it."""
    b = bill["billed"]
    ok = None if findings is None else int(all(f["ok"] for f in findings))
    conn.execute(
        f"""INSERT INTO bills (month, units, load_kw, fca_rate, {", ".join(_BILLED)},
            tariff_ok, findings_json, created_at)
            VALUES (?,?,?,?,{",".join("?" * len(_BILLED))},?,?,?)
            ON CONFLICT(month) DO UPDATE SET units=excluded.units, load_kw=excluded.load_kw,
            fca_rate=excluded.fca_rate, {", ".join(f"{c}=excluded.{c}" for c in _BILLED)},
            tariff_ok=excluded.tariff_ok, findings_json=excluded.findings_json""",
        (month, bill["units"], bill.get("load_kw"), bill.get("fca_rate"),
         *[b.get(c) for c in _BILLED], ok,
         json.dumps(findings) if findings is not None else None,
         datetime.now().isoformat(timespec="seconds")))
    conn.commit()


def get_history(conn, limit=12):
    rows = conn.execute("SELECT * FROM bills ORDER BY month DESC LIMIT ?", (limit,))
    return [dict(r) for r in rows][::-1]  # oldest -> newest


def usage_spike(conn, month, threshold=0.30, window=6):
    """Compare this month's units with the average of up to `window` earlier months.
    A hint, not proof: summer AC use or guests can raise units legitimately."""
    cur = conn.execute("SELECT units FROM bills WHERE month=?", (month,)).fetchone()
    if cur is None:
        raise KeyError(f"no bill stored for {month}")
    prev = [r["units"] for r in conn.execute(
        "SELECT units FROM bills WHERE month<? ORDER BY month DESC LIMIT ?", (month, window))]
    if len(prev) < 2:
        return {"flag": False, "reason": "need at least 2 earlier bills"}
    avg = sum(prev) / len(prev)
    change = (cur["units"] - avg) / avg
    return {"flag": change > threshold, "units": cur["units"],
            "avg_previous": round(avg, 1), "change_percent": round(change * 100, 1),
            "months_compared": len(prev)}


