# Keeping the rules current

## What changes, and how often
| Item | Changes | Where it lives |
|---|---|---|
| Slab rates, fixed charges | when NEPRA/the Government notifies a new schedule (e.g. SRO 279(I)/2026) | `tariff.slabs`, `tariff.fixed_charge_per_kw` |
| Financing surcharge, quarterly adjustment | with notifications; quarterly adjustments run for a set run of months | `extras` |
| Fuel adjustment (FPA) | every month | `extras.fuel_adjustment_by_bill_month` |
| Taxes | rarely | `tariff.taxes` |
| MEPCO's bill layout | without notice | `ocr.py` (the real-bill tests will fail) |

Arithmetic checks (units = readings, net + taxes = current bill, ...) never go out of date.

## The routine (about 30 minutes per notification)
1. **Get the official document** from nepra.org.pk (or the Gazette). Do not use a tariff blog:
   in this project's own research, tariff sites disagreed with each other.
2. **Get its text.** A PDF with a text layer: pass it directly. A scan: OCR it first
   (`tesseract page.png out`) and pass the text file. Give only the relevant annex.
3. **Draft:**
   ```
   export ANTHROPIC_API_KEY=...
   python -m bill_watchdog propose notification.txt --from 2026-11 --to 2026-12 \
          --url https://nepra.org.pk/....pdf
   ```
   The report lists problems, numbers that are **not in the official text** (possible LLM
   inventions), and runs known-good bills against the draft. The draft is saved with
   `verified = false`; the LLM cannot change that.
4. **Verify by hand.** Open the draft next to the official document and check every number.
   Fix errors. Set `verified` to `true` only if *every* component used is checked, and list them
   in `verified_components`. If you verified only some, leave `verified = false`: the set then
   informs but cannot trigger a letter.
5. **Check and publish:**
   ```
   python -m bill_watchdog check-rules rules_drafts/<id>.json --source notification.txt
   python -m bill_watchdog publish rules_drafts/<id>.json
   git add published_rules/index.json && git commit -m "Rules for Nov-Dec 2026" && git push
   ```
6. The deployed app downloads, validates and caches the new index within about 6 hours.

## Safety nets
- A rule set with an impossible value (a rate of 4000, slabs out of order, no sources) is rejected,
  both by `publish` and by the app when it downloads.
- Only `https://` rule URLs are accepted. If the download fails, the last good copy is used.
- If nobody publishes rules for a new month, the app still checks the arithmetic and says it has
  no tariff rules for that month.
- Add a real bill to `bill_watchdog/samples.py` after each notification; calibration then checks
  every new rule set against more known-good bills.
