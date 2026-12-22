# Design notes (for the report)

## What the system does
```
bill (PDF/photo) -> OCR/parse -> numbers -> tariff engine + checks -> agent decision
                                                     |                    |
                                              SQLite history        complaint letter
```
Privacy: OCR runs locally; only numbers are kept. The letter uses [PLACEHOLDERS] for name,
reference no., etc. Nothing personal is ever sent to an LLM.

## The agent's decision (agent.py)
| Verdict | When | Action |
|---|---|---|
| complain | The bill contradicts its own arithmetic (certain, no tariff assumptions) | Letter asking for a corrected bill |
| request_breakdown | Unexplained gap > 5% of net charges, or FPA mismatch (could be innocent) | Polite letter asking for an itemised breakdown |
| no_action | Everything certain passes; small gaps only noted | No letter |

Design principle: escalate only what can be proven; treat uncertain tariff signals as questions,
not accusations.

## Findings from a real MEPCO bill (Sep 2026, unprotected, 387 units)
- **Slabs are "flat", not telescopic**: all units billed at the rate of the slab reached.
  Flat base = Rs 14,510.02; telescopic base = Rs 12,017.02; printed net charges = Rs 15,250.
  Bill history shows the cliff: 197 units -> Rs 3,216 but 211 units -> Rs 9,100.
- **FPA is billed on an earlier month's units** (bill note: July's 211 units).
  211 x Rs 2.0581 + 1.5% duty + 18% GST = Rs 520.11 vs Rs 521 printed (rounding).
- **Bill arithmetic**: readings -> 387 units; net + taxes = current bill (Rs 1 rounding);
  current + FPA = grand total.
- **Unexplained gap**: best combination (energy + Rs 3.23/unit financing surcharge) gives
  Rs 15,360.03 vs Rs 15,250 printed: Rs 110 (0.72%) unexplained. Not enough to complain; the
  quarterly adjustment values reported by different sources conflict.
- Third-party tariff sites disagree with each other. Rates in `tariff.py` follow figures
  several sites attribute to SRO 279(I)/2026 but were NOT checked against the official notification.

## OCR accuracy (measured on renders of the real bill PDF, not phone photos)
| Input | Result |
|---|---|
| PDF text layer (pypdf) | 13/13 fields correct, including the FPA month |
| Image at 150 dpi | 12/12 (FPA month is never read from images) |
| Image at 300 / 400 dpi | 11/12 (month missed) |
| Image at 200 dpi | 10/12 (meter readings missed) |
| Image at 250 dpi | 8/12 |
| Image at 120 dpi | 7/12 |
| Image at 100 dpi | 4/12, and two WRONG values (FPA, grand total) |
| Image-only PDFs (3 Oct-2026 bills, 300 dpi render) | 39/39 key fields, after the fixes below |
| **Real WhatsApp photo of a paper bill** (960x1280, tilted, shadows, creases) | 12/13, none wrong (load not read; MF assumed and marked low-confidence) |

Early versions read wrong meter readings at one resolution, which produced a fake "billing
error". Safeguards now in place:
1. On noisy OCR, readings must match the printed units or they are dropped (left missing).
2. Stray numbers next to Arrears/Installment/Adjustments are ignored when the bill's totals
   already add up.
3. The readings-vs-units check is skipped when readings are not available.
4. OCR reads require the user to tick "I compared every number with my bill".
5. A low-resolution warning is shown for small images.

## Limits and future work
- MEPCO layout only. Other DISCOs need their own parser.
- Real phone photos (angle, shadows, glare) are untested.
- Tariff rates and adjustment values need verification against official notifications.
- The optional LLM step has been tested with fake responses only, not a live API call.
- Possible extension: meter-photo check against the printed "present reading" to catch
  estimated/wrong readings, which nothing on the bill alone can reveal.


## Round 2: three more real MEPCO bills (Oct 2026)
Original PDFs, but image-only (no text layer), so they go through OCR. Real data exposed bugs
that the first bill could not. Each one now has a regression test (tests/test_real_bills.py,
tests/test_ocr.py).

| Bug found | Effect before the fix | Fix |
|---|---|---|
| `W.E Credit -1,065` is part of the grand total | False "billing error" even with perfect OCR | Credits (signed) are read and included: current + FPA + arrears/credits = grand total |
| OCR put dates and surcharge amounts on the units row | Units read as 26 and 833 instead of 191 and 207 | MF, previous, present, units are read as a block; on noisy OCR units must equal (present - previous) x MF |
| Stray numbers beside Installment/Adjustments ('3', '43', '74') | Fake extra charges | Pick the reading that makes the bill's own totals add up; otherwise ask the user to confirm |
| Subsidies (Total electricity charges - subsidies = net) | Subsidy ignored; tariff compared to the post-subsidy figure | New certain check; tariff is compared with the charges BEFORE subsidy |
| Pro-rata bills (reading estimated) | Tariff gap of 14% looked suspicious | Tariff check skipped, arithmetic still checked |
| FPA fuel-adjustment rate changes every month | Sep-2026 rate wrongly applied to Oct bills | FPA rate check runs only for months with a known rate |

Results: all four real bills give `no_action`; adding Rs 300 to any grand total gives `complain`.

### Tariff observations (hypotheses, not verified)
- The two Oct bills in the same slab (219 units / 1 kW and 207 units / 2 kW) leave an identical
  unexplained Rs 4.36 per unit after energy + fixed charge. That supports the structure
  (flat slab + fixed charge per kW + a per-unit adder).
- After adding the Rs 3.23 financing surcharge and a Rs 0.5194 quarterly adjustment, both leave
  about Rs 0.61 per unit. The Sep bill leaves about Rs 0.67 per unit if its quarterly adjustment
  was the -1.9857 credit some sources report. A small constant per-unit charge may be missing from
  the model. Check it against the official notifications before relying on it.


## Round 3: a real photo of a paper bill (Aug 2026)
First run: 7/13 correct, one WRONG (net charges read as "3"), meter readings and units missing,
even though Tesseract had actually output all the digits. All parser problems, now fixed:

| Problem | Fix |
|---|---|
| OCR read "83.63%" as "g3 63%" and the "3" became the net charges | Digits stuck to letters are never read as numbers |
| Photo layout has no "METER NO" in the heading row | The heading row is recognised by PREVIOUS READING + UNITS too |
| Cleanup meant to drop the meter number ("S-P 1234567") also deleted the first reading ("a 10319") | Only a hyphenated prefix is treated as a meter number; 7+ digit numbers are never readings |
| The small MF digit is often lost on photos | Previous, present, units read as a block where units = present - previous; MF assumed 1 and marked low-confidence |

Result: 12/13 fields, no wrong values, verdict `no_action`. The earlier three PDFs still read 39/39.

### Model check on the August bill
Slab energy (flat) + fixed charge (Rs 400/kW) + Rs 3.23/unit surcharge + the -1.9857/unit
quarterly credit = Rs 15,368.61 vs Rs 15,376 printed: **a Rs 7.39 gap (0.05%)**. This is the
best confirmation of the tariff model so far, but only this one bill fits that precisely; the
Sep and Oct bills need different adders (see round 2). Quarterly adjustments change by period.

### Idea not yet built: use the rate printed on the bill
The August paper bill prints "Fuel Price Adjustment for Jun-26 @ 0.7503/KWH" and the note names
197 units: 197 x 0.7503 x 1.015 x 1.18 = Rs 177.03, exactly the printed FPA. A check that uses
the printed rate would need no outside table. The Sep PDF and the Oct image-PDFs do not show
that line, and OCR reads the rate unreliably ("0,7803"), so it is future work.
Another future check: this month's "previous reading" must equal last month's "present reading"
(Aug present 10,716 = Sep previous 10,716).


## Round 4: staying current, and going public
**Question asked:** will the rules make the watchdog outdated, and should an LLM or an online
lookup fix that?

**Answer built:**
- *Online, yes.* Rules live in dated, source-tracked JSON; the deployed app downloads new rule sets,
  validates them (impossible values refused), caches the last good copy, and picks the set by the
  bill's month. A month with no rules is checked on arithmetic only and the app says so.
- *LLM at runtime, no.* Asking an LLM for "today's tariff" while checking a bill would put a
  guess inside an accusation: this project's own research found third-party tariff pages that
  disagree with each other, and an LLM would inherit that. Instead an LLM only *drafts* rule sets
  for a human to verify: it cannot mark them verified, every number must appear in the official
  text, and known-good bills must still pass.
- *Trust levels.* Only a verified rule set can produce a "request breakdown" letter. The bundled
  set is unverified (slab rates and fixed charges were checked against NEPRA's decision of
  11 Feb 2026; the surcharge, adjustments and taxes were not), so today the tariff comparison is
  information, and only arithmetic errors can trigger a complaint.
- *Residual work.* A person must publish rules after each notification (July, quarterly, monthly
  for fuel). That cost cannot be removed, only made small and safe.

**Public deployment:**
- Public mode keeps nothing: history is per-session memory, there is no database file, a temporary
  OCR copy is deleted immediately, uploads are validated by content, size and pixel count, and
  the AI letter step is off by default.
- The privacy text is honest about what a server necessarily sees, and a test keeps the document
  identical to what the app displays.
- A test fails the build if a consumer ID, reference number, CNIC, meter number or locality name
  is committed. (It was needed: real meter numbers and a locality name had slipped into test
  fixtures and were replaced with fake values.)
- Limits not solved: the host's own logs, abuse and rate limiting, and the fact that the sample
  bills in the tests are real households' numbers (names/IDs removed) that need permission or
  replacement before the repository is published.
