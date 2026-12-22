# Deploying as a public web app

These steps use Streamlit Community Cloud (it deploys from a GitHub repository and installs
apt packages listed in `packages.txt`). Check its current limits and terms before relying on it.

## 0. Before the repository goes public (do not skip)
- [ ] `pytest` passes. It includes a test that fails if a consumer ID, reference number, CNIC,
      meter number or locality name is committed.
- [ ] **Sample bills.** `bill_watchdog/samples.py` and the tests contain the *numbers* (readings,
      units, charges) of five real bills, with no names, addresses or IDs. Three belong to other
      households. Get their permission, or replace those bills with your own or with invented
      numbers, before publishing.
- [ ] No bill PDFs or photos are in the repo (`.gitignore` blocks them) and no
      `.streamlit/secrets.toml`.
- [ ] You have read `docs/PRIVACY.md` and it is true for your setup (set `PRIVACY_HOST`).
- [ ] You are happy to be the operator: you are responsible for what the app tells users.
      (This is a checklist, not legal advice.)

## 1. Push to GitHub
Create a public repository and push the project.

## 2. Deploy
On share.streamlit.io choose the repository, branch `main`, main file `app.py`. Under
*Advanced settings -> Secrets* paste:
```toml
BILL_WATCHDOG_MODE = "public"
RULES_URL = "https://raw.githubusercontent.com/<you>/<repo>/main/published_rules/index.json"
PRIVACY_HOST = "Streamlit Community Cloud (servers in the United States)"
# AI wording of the letter is OFF by default in public mode. To enable it (you pay for it):
# ALLOW_AI = "1"
# ANTHROPIC_API_KEY = "..."
```
`packages.txt` installs Tesseract; `requirements.txt` installs the Python packages.

## 3. What public mode does differently
| | Local | Public |
|---|---|---|
| Bill file | read on your computer | sent to the server, read, temporary copy deleted at once |
| Saved bills | `data/bills.db` on disk | in memory for that browser session only |
| Reset button | Clear | **Delete my data** (wipes form, file, history) |
| AI letter wording | optional | off unless `ALLOW_AI = "1"` |
| Uploads | any | PDF/PNG/JPEG checked by content, max 10 MB, 40 megapixels |
| Privacy text | "runs on this computer" | says exactly what the server does |

## 4. Things that remain your job
- The host may keep ordinary server logs (IP addresses, times). Tell users (the app does).
- Public apps get abused. Streamlit has no built-in rate limiting; if you enable AI wording,
  watch your API bill.
- Keep the rules fresh (docs/MAINTAINING_RULES.md) and check the app after each MEPCO layout change.


## Python version on Streamlit Community Cloud
Choose the Python version in **Advanced settings** when you deploy (use 3.12 or 3.13). Streamlit's own
forum has reports that the platform defaulted to Python 3.14 and ignored `runtime.txt` / `.python-version`,
which broke installs for some apps. If your build fails with "No matching distribution found", delete the
app and redeploy while choosing the version in Advanced settings. This is from forum posts, not an
official guarantee, so check the current Streamlit docs.
