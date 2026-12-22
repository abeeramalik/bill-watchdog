"""Bill Watchdog: verify electricity bills and draft complaints only when warranted.

Modules
  tariff   rules + verification engine
  history  local SQLite storage and usage-spike check
  agent    decide whether to complain, draft the letter (optional LLM polish)
  ocr      read numbers from a bill PDF/photo (MEPCO layout)
"""
from .agent import draft_complaint, polish_with_llm, slab_of, triage
from .history import add_bill, connect, get_history, usage_spike
from .ocr import (bill_from_fields, extract_text, parse_mepco_text, read_bill,
                  read_bill_bytes)
from .tariff import (EXTRAS, TARIFF, energy_charge, expected_bill, expected_fpa,
                     explain_gap, fixed_charge, implied_fpa_rate, verify_bill,
                     verify_summary_bill)
from .meter.reading import read_meter_from_bytes  # noqa: E402,F401
from . import privacy, rules  # noqa: E402,F401
