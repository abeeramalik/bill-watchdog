# Privacy

This file is the text the public app shows under *Privacy details* (a test keeps them identical). Change `PRIVACY_HOST` in your settings if you host elsewhere.

**Public web app.**

**What happens to your bill**
- The file is sent to this app's server, hosted by Streamlit Community Cloud (servers in the United States).
- The text reader processes the whole page in the server's memory (it cannot skip your name and address), but the app keeps only the numbers it needs. A temporary copy of the file exists for the few seconds the reading takes and is deleted immediately.
- Your name, reference number and consumer ID are used only to fill in the complaint letter and are not saved. Addresses and meter numbers are not used.
- The app has no accounts, keeps no database or file of your bills on the server's disk, and runs no ads or analytics of its own.

**What is kept, and for how long**
- What you type and any bills you 'save' live only in this browser session, in the server's memory. They disappear when you close the tab or press **Delete my data**.
- The hosting service may keep ordinary technical logs (such as IP addresses and request times). This app does not write bill contents to those logs.

**AI**
- AI wording of the letter is switched off in this public app, so nothing is sent to any AI service.

**Your part**
- Your address is not needed. If you cover your name and reference number, fill them into the letter yourself.
- Only upload bills you are entitled to see.
- The result is a checking aid, not legal advice. Check every number against your paper bill before sending any complaint.

**Limits**
- Files must be PDF, PNG or JPEG, up to 10 MB.
- If you want zero upload, run the app on your own computer instead (see the README).

---

If you enable AI wording (`ALLOW_AI=1`), replace the *AI* paragraph with the version in `bill_watchdog/privacy.py` and tell your users.