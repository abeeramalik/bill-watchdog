"""Bill Watchdog - Streamlit UI.   Run:  streamlit run app.py
All logic lives in bill_watchdog.py; this file only draws the screen."""
import os

import pandas as pd
import streamlit as st

import bill_watchdog as bw
from bill_watchdog import privacy
from bill_watchdog import rules as rules_mod

st.set_page_config(page_title="Bill Watchdog", layout="wide")


def get_setting(name, default=""):
    """Read a setting from Streamlit secrets (hosted) or the environment (local)."""
    try:
        if name in st.secrets:
            return str(st.secrets[name])
    except Exception:                       # no secrets file: normal on a laptop
        pass
    return os.environ.get(name, default)


DB_PATH = get_setting("BILL_WATCHDOG_DB", "data/bills.db")
PUBLIC = get_setting("BILL_WATCHDOG_MODE", "local").lower() == "public"
RULES_URL = get_setting("RULES_URL")
RULES_CACHE = get_setting("BILL_WATCHDOG_RULES_CACHE", "data/rules_cache.json")
HOST = get_setting("PRIVACY_HOST", "Streamlit Community Cloud (servers in the United States)")
if get_setting("ANTHROPIC_API_KEY") and not os.environ.get("ANTHROPIC_API_KEY"):
    os.environ["ANTHROPIC_API_KEY"] = get_setting("ANTHROPIC_API_KEY")
HAS_KEY = bool(os.environ.get("ANTHROPIC_API_KEY"))
# AI wording: always available on your own computer if you have a key; OFF in a public app
# unless the operator turns it on, because the key is theirs and the letter text leaves the server.
ALLOW_AI = (not PUBLIC) or get_setting("ALLOW_AI", "0") == "1"


@st.cache_resource(ttl=6 * 3600, show_spinner=False)
def refresh_rules(url):
    """Fetch newly published rule sets (validated, last-known-good kept). Never blocks the app."""
    return rules_mod.update_cache(url, RULES_CACHE)


if RULES_URL:
    refresh_rules(RULES_URL)


def get_conn():
    """Public mode: an in-memory history that belongs to ONE browser session and is never written
    to disk. Local mode: the SQLite file on this computer."""
    if PUBLIC:
        if "conn" not in st.session_state:
            st.session_state["conn"] = bw.connect(":memory:", threadsafe=True)
        return st.session_state["conn"]
    return bw.connect(DB_PATH)


def release(conn):
    if not PUBLIC:
        conn.close()


def wipe():
    """Delete everything this session holds: form values, the uploaded file, saved bills."""
    conn = st.session_state.get("conn")
    if conn is not None:
        conn.close()
    st.session_state.clear()

# Sample = the real MEPCO bill from the project (no personal details)
SAMPLE = {"month": "2026-09", "prev": 10716, "curr": 11103, "mf": 1, "units": 387,
          "load": 1.0, "net": 15250, "taxes": 2986, "current": 18235, "fpa": 521,
          "fpa_units": 211, "other": 0, "grand": 18756, "total_charges": 15250, "subsidies": 0,
          "prorata": False, "meter": ""}
BLANK = {"month": "", "prev": 0, "curr": 0, "mf": 1, "units": 0, "load": 1.0, "net": 0,
         "taxes": 0, "current": 0, "fpa": 0, "fpa_units": 0, "other": 0, "grand": 0,
         "total_charges": 0, "subsidies": 0, "prorata": False, "meter": ""}


def fill(values):
    for k, v in values.items():
        st.session_state[f"in_{k}"] = v


def clear():
    fill(BLANK)
    st.session_state["outstanding_units"] = 0
    st.session_state["show_details"] = False
    for k in ("last", "read_info", "read_error", "meter_info"):
        st.session_state[k] = None
    st.session_state["confirm_ocr"] = False


def show_manual_form():
    st.session_state["show_form"] = True


def toggle_details():
    st.session_state["show_details"] = not st.session_state.get("show_details", False)


def reset():
    """Clear the form and go back to the upload-only screen."""
    clear()
    st.session_state["show_form"] = False


def load_sample():
    clear()
    fill(SAMPLE)
    show_manual_form()
    st.session_state["flash"] = ("Sample bill loaded. Scroll down to **2. Check the numbers**, "
                                 "then press **Check my bill**.")


def read_upload():
    """Read the uploaded bill (PDF or photo) on this computer and fill the form."""
    up = st.session_state.get("upload")
    if up is None:
        return
    clear()
    try:
        parsed, how = bw.read_bill_bytes(up.getvalue(), up.name)
    except Exception as e:                      # e.g. tesseract not installed
        st.session_state["read_error"] = str(e)
        return
    fill({k: v for k, v in parsed["fields"].items() if k in BLANK})
    show_manual_form()                           # so the numbers that were read can be checked
    st.session_state["outstanding_units"] = parsed["fields"].get("outstanding_units", 0)
    try:                                          # the CNN reads the meter photo printed on the bill
        mres = bw.read_meter_from_bytes(up.getvalue(), up.name)
    except Exception:
        mres = None
    if mres:
        st.session_state["meter_info"] = {"digits": mres["digits"], "confidence": mres["confidence"], "png": mres["png"]}
        # never pre-fill: the CNN has been confidently wrong on real meter photos
    st.session_state["read_info"] = {"how": how, "warnings": parsed["warnings"],
                                     "low": [k for k, c in parsed["confidence"].items()
                                             if c == "low" and k in parsed["fields"]]}


if "in_month" not in st.session_state:
    clear()

st.title("Bill Watchdog")
st.caption("Checks your electricity bill's arithmetic and tariff, and only suggests a "
           "complaint when there is something worth complaining about.")
st.caption(privacy.short_notice(PUBLIC))
with st.expander("Privacy details"):
    st.markdown(privacy.privacy_text(PUBLIC, HOST, ai_enabled=ALLOW_AI and HAS_KEY))

tab_check, tab_history = st.tabs(["Check a bill", "History"])

# ------------------------------------------------------------------ check tab
with tab_check:
    left, right = st.columns(2, gap="large")
    with left:
        st.subheader("1. Add your bill")
        st.file_uploader("Upload a bill (PDF or photo)", type=["pdf", "png", "jpg", "jpeg"],
                         key="upload")
        u1, u2, u3, u4 = st.columns(4)
        u1.button("Read uploaded bill", key="read", on_click=read_upload, type="primary",
                  disabled=st.session_state.get("upload") is None)
        u2.button("Add manually", key="add_manual", on_click=show_manual_form)
        u3.button("Load sample bill", key="load_sample", on_click=load_sample)
        u4.button("Delete my data" if PUBLIC else "Clear", key="wipe" if PUBLIC else "clear",
                  on_click=wipe if PUBLIC else reset)
        st.caption("Photos work best when sharp, well lit and straight-on; a PDF is most accurate. "
                   "PDF, PNG or JPEG, up to 10 MB.")

        flash = st.session_state.pop("flash", None)
        if flash:
            st.success(flash)

        info = st.session_state.get("read_info")
        if st.session_state.get("read_error"):
            st.error(st.session_state["read_error"])
        if st.session_state.get("show_form"):
            needs_confirm = bool(info and info["how"].startswith("OCR")) or bool(
                st.session_state.get("meter_info") and st.session_state.get("in_meter"))
            if info:
                st.info("Please compare the numbers with your bill and fill in any that are missing.")
            if needs_confirm:
                st.checkbox("I have checked the numbers against my bill", key="confirm_ocr")

            st.subheader("2. Check the numbers")
            a, b, c, d = st.columns(4)
            month = a.text_input("Bill month (YYYY-MM)", key="in_month")
            prev = b.number_input("Previous reading", min_value=0, key="in_prev")
            curr = c.number_input("Present reading", min_value=0, key="in_curr")
            mf = d.number_input("Multiplying factor", min_value=1, key="in_mf")
            e, f = st.columns(2)
            units = e.number_input("Units printed on bill", min_value=0, key="in_units")
            load = f.number_input("Sanctioned load (kW)", min_value=0.0, step=0.5, key="in_load")

            st.markdown("**Charges printed on the bill (Rs)**")
            t1, t2, t3 = st.columns(3)
            total_charges = t1.number_input("Total electricity charges", min_value=0, key="in_total_charges",
                                            help="The first line of the charges table (before subsidies)")
            subsidies = t2.number_input("Subsidies", min_value=0, key="in_subsidies")
            prorata = t3.checkbox("Pro-rata bill (reading estimated)", key="in_prorata",
                                  help="MEPCO prints this under the meter info when the reading was estimated")
            g, h, i = st.columns(3)
            net = g.number_input("Net electricity charges", min_value=0, key="in_net")
            taxes = h.number_input("Taxes", min_value=0, key="in_taxes")
            current = i.number_input("Current bill", min_value=0, key="in_current")
            j, k, l, m_ = st.columns(4)
            fpa = j.number_input("Total FPA", min_value=0, key="in_fpa")
            fpa_units = k.number_input("Units the FPA is for", min_value=0, key="in_fpa_units",
                                       help="MEPCO prints this in the note under the charges table")
            other = l.number_input("Arrears / credits (can be negative)", key="in_other",
                                   help="Arrears + installment + adjustments + W.E/other credits (credits are negative)")
            grand = m_.number_input("Grand total", min_value=0, key="in_grand")

            meter_text = st.text_input("Meter reading from the photo (optional)",
                                       key="in_meter")

            use_ai = False
            if ALLOW_AI:
                use_ai = st.checkbox("Improve letter wording with AI", disabled=not HAS_KEY,
                                     help="Needs an ANTHROPIC_API_KEY. Only the numbers-and-placeholders "
                                          "letter is sent, never your name or address.")

            blocked = needs_confirm and not st.session_state.get("confirm_ocr")
            if st.button("Check my bill", type="primary", key="check", disabled=blocked,
                         help="Tick the confirmation box first" if blocked else None):
                if units == 0 or net == 0:
                    st.session_state["last"] = None
                    st.error("Please enter at least the units and net electricity charges.")
                else:
                    bill = bw.bill_from_fields({
                        "prev": prev, "curr": curr, "mf": mf, "units": units, "load": load,
                        "net": net, "taxes": taxes, "current": current, "fpa": fpa, "month": month,
                        "total_charges": total_charges, "subsidies": subsidies, "prorata": prorata,
                        "fpa_units": fpa_units, "other": other, "grand": grand,
                        "meter_digits": "".join(c for c in meter_text if c.isdigit()),
                        "outstanding_units": st.session_state.get("outstanding_units") or 0})
                    result = bw.triage(bill, cache_path=RULES_CACHE if RULES_URL else None)
                    letter, how = None, ""
                    draft = bw.draft_complaint(bill, result, month=month or "[BILL MONTH]")
                    if draft:
                        letter, how = bw.polish_with_llm(draft) if use_ai else (draft, "template")
                    st.session_state["last"] = {"bill": bill, "result": result, "letter": letter,
                                                "how": how, "month": month}

            last = st.session_state.get("last")
            if last:
                r = last["result"]
                st.divider()
                if r["verdict"] == "no_action":
                    st.success("**No action needed.** Everything we can verify for certain checks out.")
                elif r["verdict"] == "request_breakdown":
                    st.warning("**Ask the company to check.** One figure doesn't match our "
                               "calculation or the meter photo. This may be innocent, so the letter asks, not accuses.")
                else:
                    st.error("**Billing error found.** The bill contradicts its own arithmetic.")
                    if needs_confirm:
                        st.caption("Because these numbers were read by OCR, double-check them against the "
                                   "paper bill before sending any complaint.")
                if last["letter"]:
                    st.markdown("**Draft letter** (fill the [PLACEHOLDERS] before sending)")
                    edited = st.text_area("Letter", last["letter"], height=340, key="letter_box",
                                          label_visibility="collapsed")
                    st.caption(f"Letter source: {last['how']}")
                    st.download_button("Download letter (.txt)", edited, file_name="complaint_letter.txt")

                if st.button("Save to history", key="save"):
                    if not last["month"]:
                        st.error("Enter the bill month (YYYY-MM) to save.")
                    else:
                        stored = {"units": last["bill"]["units"], "load_kw": last["bill"]["load_kw"],
                                  "billed": {"fca": last["bill"]["printed"]["fpa"],
                                             "total": last["bill"]["printed"]["grand_total"]}}
                        ok = [{"item": "verdict", "verdict": r["verdict"], "ok": r["verdict"] == "no_action"}]
                        conn = get_conn()
                        bw.add_bill(conn, last["month"], stored, findings=ok)
                        release(conn)
                        st.success(f"Saved {last['month']}" + (" for this session only." if PUBLIC else "."))

    with right:
        if st.session_state.get("show_form"):
            shown = st.session_state.get("show_details", False)
            st.button("Hide details" if shown else "Double-check reading", key="details",
                      on_click=toggle_details)
            if shown:
                info = st.session_state.get("read_info")
                mi = st.session_state.get("meter_info")
                last = st.session_state.get("last")
                if not (info or mi or last):
                    st.caption("Details appear here after you read or check a bill.")
                if info:
                    st.info(f"Read via: {info['how']}. Please compare the numbers on the left with your bill.")
                    for w in info["warnings"]:
                        st.warning(w)
                    if info["low"]:
                        st.caption("Less certain: " + ", ".join(info["low"]))
                if mi:
                    st.image(mi["png"], width=330,
                             caption=f"Meter photo on the bill. Automatic reading: {mi['digits']} "
                                     f"(confidence {mi['confidence']:.0%}). It is often wrong.")
                if last:
                    r = last["result"]
                    for note in r["notes"]:
                        st.info(note)

                    st.markdown("**Line-by-line checks**")
                    used = r.get("rules")
                    rows = (bw.verify_summary_bill(last["bill"], used["tariff"], used["extras"])
                            if used else bw.verify_summary_bill(last["bill"], use_tariff=False))
                    df = pd.DataFrame(rows)[["item", "billed", "expected", "diff", "ok"]]
                    df["item"] = df["item"].str.replace("_", " ")
                    df["ok"] = df["ok"].map({True: "✅ ok", False: "⚠️ check"})
                    st.dataframe(df, hide_index=True, width="stretch")
                    st.caption("Rows about the base tariff or FPA depend on published rates. Treat them as "
                               "signals, not proof, unless the rules below are marked verified.")
                    info_r = r.get("rules_info")
                    with st.expander("Which rules were used?"):
                        if info_r is None:
                            st.write("No tariff rules cover this bill month, so only the bill's own arithmetic "
                                     "was checked. New rules are published when official notifications appear.")
                        else:
                            st.write(f"**{info_r['title']}**  \nCovers bill months {info_r['covers']}. "
                                     f"Published {info_r['published']}.")
                            st.write("✅ Fully verified against official notifications." if info_r["verified"] else
                                     "⚠️ Not fully verified, so these rules can inform but never trigger a complaint.")
                            if info_r["verified_components"]:
                                st.write("Verified: " + ", ".join(info_r["verified_components"]))
                            if info_r["unverified_components"]:
                                st.write("Not verified: " + ", ".join(info_r["unverified_components"]))
                            if info_r["note"]:
                                st.caption(info_r["note"])
                            for src in info_r["sources"]:
                                st.markdown(f"- [{src.get('title', src['url'])}]({src['url']}) "
                                            f"(checked {src.get('checked', '?')})")


# ---------------------------------------------------------------- history tab
with tab_history:
    if PUBLIC:
        st.caption("Saved bills are kept for this browser session only and disappear when you "
                   "close the tab or press Delete my data.")
    conn = get_conn()
    hist = bw.get_history(conn, limit=12)
    if not hist:
        st.info("No saved bills yet. Check a bill and press 'Save to history'.")
    else:
        df = pd.DataFrame(hist)[["month", "units", "total", "tariff_ok"]]
        df["tariff_ok"] = df["tariff_ok"].map({1: "✅", 0: "⚠️"}).fillna("-")
        st.line_chart(df.set_index("month")["units"], height=200)
        st.dataframe(df, hide_index=True, width="stretch")
        spike = bw.usage_spike(conn, hist[-1]["month"])
        if spike["flag"]:
            st.warning(f"{hist[-1]['month']}: {spike['units']:g} units is "
                       f"{spike['change_percent']}% above your recent average "
                       f"({spike['avg_previous']} units). Could be summer or guests; "
                       "this is a hint, not proof of an error.")
        else:
            st.caption(spike.get("reason", "Usage is in line with your recent average."))
    release(conn)