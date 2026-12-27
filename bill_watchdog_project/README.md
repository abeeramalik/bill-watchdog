# Bill Watchdog

Checks an electricity bill's arithmetic and tariff, and suggests a complaint **only when there
is something worth complaining about**. Built for MEPCO's bill layout (A-1a domestic).

- Reads a bill from a PDF or photo and fills in the numbers (you confirm them).
- Fills your name and reference number into the complaint letter, without saving them.
- **Certain errors** (the bill contradicts its own arithmetic) -> drafts a complaint letter.
- **Tariff doubts** -> only ever a polite request for an itemised breakdown, and only when the
  rules for that month are *verified*. Unverified rules inform, they never accuse.
- Rules are **data, dated and source-tracked**, so they can be updated without changing code.

Run it on your own computer (nothing leaves the machine) or deploy it as a public web app
(see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)).

## Project structure
```
bill_watchdog_project/
├── app.py                    Streamlit screen (UI only)
├── bill_watchdog/
│   ├── tariff.py             verification engine (reads its rates from the rule files)
│   ├── rules.py              dated, validated, source-tracked rule sets + online updates
│   ├── rules/*.json          the bundled rule files (the DATA that changes over time)
│   ├── agent.py              complain / ask / no-action decision + letter + optional AI wording
│   ├── ocr.py                read numbers from a bill PDF/photo
│   ├── privacy.py            upload checks + the privacy text the app shows
│   ├── maintainer.py         MAINTAINER tools: LLM-assisted drafting, checks, publishing
│   ├── history.py            bill history + usage spikes (SQLite, or in-memory when public)
│   ├── samples.py            real bills, numbers only (used by tests)
│   └── __main__.py           command line
├── published_rules/index.json   rule sets the deployed app downloads (RULES_URL)
├── tests/                    133 tests, incl. regression tests from 5 real bills
├── docs/                     DEPLOYMENT, MAINTAINING_RULES, PRIVACY, DESIGN_NOTES
├── .streamlit/config.toml    hardened defaults (10 MB upload cap, XSRF, no analytics)
├── packages.txt              apt package for hosting (tesseract-ocr)
└── requirements.txt / requirements-dev.txt
```

## Run it locally (Windows)
1. Install **Python 3.11 or newer** (tick *Add Python to PATH*) and VS Code with the **Python** extension.
   Tested on Linux with Python 3.12, 3.13, 3.14 and a 3.15 beta (all 133 tests pass). Not yet tested on Windows.
   If `pip install` fails with "Failed building wheel" or "Microsoft Visual C++ 14.0 is required", your Python
   is too new for one of the libraries: install Python 3.13 next to it and use `py -3.13 -m venv .venv`.
2. Download or clone the project, then **File -> Open Folder** -> `bill_watchdog_project`.
3. In the VS Code terminal:
   ```
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements-dev.txt
   streamlit run app.py
   ```
4. Click **Sample bill**, then **Check my bill**. Upload your own PDF next.
5. **What each kind of bill needs** (all installed by `pip install`, except Tesseract):
   - **PDF you downloaded from the company's website** (text can be selected): nothing extra.
   - **Photo, screenshot, or a PDF that is only a picture (a scan):** install **Tesseract** from
     https://github.com/UB-Mannheim/tesseract/wiki (64-bit installer, keep the default folder;
     the app finds it by itself). Then restart the app.
   After uploading, press **Read bill**, compare every number with your bill, and tick the
   confirmation box if asked, then press **Check my bill**.

Mac/Linux: activate with `source .venv/bin/activate`; `brew install tesseract` or
`sudo apt install tesseract-ocr`.

## Commands
```
pytest                                     run all tests (also in VS Code's Testing panel)
python -m bill_watchdog demo               sample overcharge + spike demo
python -m bill_watchdog ocr mybill.pdf     show what the OCR reads
python -m bill_watchdog check-rules FILE   MAINTAINER: validate a rule file, test it on known-good bills
python -m bill_watchdog propose ...        MAINTAINER: LLM drafts a rule set from an official notice
python -m bill_watchdog publish FILE       MAINTAINER: add a checked rule set to published_rules/index.json
```

## How it stays current (and what it will NOT do)
- Rule sets say which **bill months** they cover. A month with no rules is checked on arithmetic
  only, and the app says so. That is the safe failure mode.
- A rule set is **verified** only after a human compares it with the official notification.
- New rule sets are published to `published_rules/index.json`; the deployed app downloads,
  validates and caches them (`RULES_URL`). Offline, it keeps the last good copy.
- An LLM can **draft** a rule set from an official document, but it cannot mark it verified, every
  number must appear in the official text, and known-good bills must still pass. **No LLM is
  asked for rates while a bill is being checked.**
- Someone still has to publish rules after each notification (every July, every quarter, monthly
  for fuel). See [docs/MAINTAINING_RULES.md](docs/MAINTAINING_RULES.md).

## Know the limits
- MEPCO layout only. Other companies need their own parser in `ocr.py`.
- Slab rates and fixed charges are verified against NEPRA's decision of 11 Feb 2026. The financing
  surcharge, quarterly adjustments, taxes and fuel adjustment are **not yet verified**, so the
  bundled rules are marked unverified.
- OCR on photos can misread digits; the app makes you confirm every number first.
- It is a checking aid, not legal advice.


## CNN meter reader (CS344 core component)
`bill_watchdog/meter/` reads the digits on an LCD energy-meter display so they can be compared with the present
reading charged on the bill.

| File | Role |
|---|---|
| `synth.py` | Synthetic seven-segment LCD image generator (original and broader "wide" style) |
| `train.py` | Trains the CNN with TensorFlow/Keras and exports plain NumPy weights |
| `cnn.py` | Runs the trained CNN with NumPy only (any Python version, no TensorFlow) |
| `locate.py` | Finds the row of digits in a bill page or a meter photo |
| `reading.py` | Tries many windows around the digits and compares the result with the billed reading |

Train on Google Colab (free GPU), not on a laptop:
```
pip install -r requirements-train.txt
python -m bill_watchdog.meter.train --train-samples 30000 --epochs 14 --cache meter_cache --tag v1 \
       --out bill_watchdog/meter/weights/meter_cnn.npz
python -m bill_watchdog.meter.train --old-samples 12000 --wide-samples 15000 --epochs 6 --lr 6e-4 \
       --init-from meter_cache/model_v1.weights.h5 --tag v2 --out bill_watchdog/meter/weights/meter_cnn_v2.npz
```
Results so far (see `bill_watchdog/meter/weights/*.json`): whole-number accuracy on synthetic validation images is
92.5% for the original style; on the harder wide style, fine-tuning raised it from 57.7% to 69.6%. On three real
meter photographs the CNN reads 1 of 3 correctly (Tesseract: 0 of 3). This is a very small test set and the
synthetic-to-real gap is the main limitation; see the report. Run `python experiments.py` to repeat the baseline comparison.


### Testing the CNN on real images (no photography needed)
Every MEPCO bill prints a photo of the meter, and the bill states the true present reading, so a folder of bill
PDFs becomes a labelled real-image test set automatically (pro-rata bills are skipped, because their billed
reading is an estimate). Get the bills from classmates or relatives with their permission, then:
```
python -m bill_watchdog.meter.testset build    my_bills   my_testset     # crops + labels.csv (no personal data)
python -m bill_watchdog.meter.testset evaluate my_testset                 # CNN against Tesseract, table + JSON
```
Delete the bill PDFs afterwards: they hold names and addresses; the crops do not.

A public dataset whose file names hold the true number (for example the Kaggle "7-Segment Industrial Digits
Dataset", where `0072_6224.jpg` means 6224) is scored with:
```
python -m bill_watchdog.meter.testset evaluate-names  path/to/images
```
The app also reads the meter photo of an uploaded bill and compares it with the billed present reading
(type the digits yourself under **Show numbers**).

## Meter reading: current results
The app shows the display it found and the CNN's reading, but never fills it in: type the digits yourself.

| Real image | Billed / true | App read |
|---|---|---|
| December PDF (used to adjust the display finder) | 11472 | correct |
| August phone photo of a printed bill | 10716 | wrong |
| Three October PDFs not used to adjust the finder | 19082, 30324, meter 16187 | 0 of 3 correct |

With hand-cropped displays, one of the three October readings was correct and one missed only the first digit,
so both the display finder and the CNN contribute to the errors.