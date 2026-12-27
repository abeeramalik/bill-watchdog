"""Privacy and safety for a public deployment.

Principles
  * collect the minimum: only NUMBERS are read from a bill; names and reference numbers are used only for the letter, never saved
  * keep nothing on the server: no accounts, no database, no stored files in public mode
  * be honest: the privacy text says what really happens (and what the host may still see)
  * never trust an upload: files are checked by their CONTENT, size and image dimensions
"""
import io

MAX_UPLOAD_BYTES = 10 * 1024 * 1024        # keep in step with server.maxUploadSize in .streamlit/config.toml
MAX_PIXELS = 40_000_000

_SIGNATURES = [(b"%PDF-", "pdf", ".pdf"), (b"\x89PNG\r\n\x1a\n", "png", ".png"),
               (b"\xff\xd8\xff", "jpeg", ".jpg")]


def sniff(data):
    """Return (kind, extension) from the first bytes of a file, or None."""
    for sig, kind, ext in _SIGNATURES:
        if data.startswith(sig):
            return kind, ext
    return None


def validate_upload(data, filename="", max_bytes=MAX_UPLOAD_BYTES):
    """Check an upload by what it IS, not what it is called. Returns (kind, extension)
    or raises ValueError with a message that is safe to show the user."""
    if not data:
        raise ValueError("The file is empty.")
    if len(data) > max_bytes:
        raise ValueError(f"The file is larger than {max_bytes // (1024 * 1024)} MB.")
    found = sniff(data)
    if found is None:
        raise ValueError("Only PDF, PNG and JPEG files are accepted.")
    if found[0] in ("png", "jpeg"):
        try:
            from PIL import Image
        except ImportError:
            return found
        try:
            with Image.open(io.BytesIO(data)) as im:       # reads the header only
                w, h = im.size
        except Exception:
            raise ValueError("The image could not be read.")
        if w * h > MAX_PIXELS:
            raise ValueError("The image is too large (over 40 megapixels). Please resize it.")
    return found


def short_notice(public):
    if public:
        return ("🔒 Public web app: your bill is processed on this app's server and is not saved. "
                "Nothing is kept after you close the tab or press **Delete my data**. "
                "Your name and reference number are read only to fill in the complaint letter.")
    return ("🔒 Everything runs on this computer. Bills are never uploaded anywhere. The text reader "
            "sees the whole page in memory. Only the numbers are saved; your name and reference number "
            "are used just to fill in the letter.")


def privacy_text(public, host="Streamlit Community Cloud (servers in the United States)",
                 ai_enabled=False):
    if not public:
        return ("**Local mode.** Everything runs on this computer. The bill is read here; no file or "
                "number leaves the machine. Saved bills are kept in `data/bills.db` on this computer "
                "and you can delete that file at any time. The only feature that uses the internet is "
                "the optional AI wording of the letter, and only if you switch it on: it sends the "
                "letter text, which contains numbers and [PLACEHOLDERS] but never your name or address.")
    ai = ("The operator has switched on AI wording of the letter. If you tick it, the letter text "
          "(numbers and [PLACEHOLDERS] only, never your name or address) is sent to Anthropic's API."
          if ai_enabled else
          "AI wording of the letter is switched off in this public app, so nothing is sent to any "
          "AI service.")
    return (
        "**Public web app.**\n\n"
        "**What happens to your bill**\n"
        f"- The file is sent to this app's server, hosted by {host}.\n"
        "- The text reader processes the whole page in the server's memory (it cannot skip your name and "
        "address), but the app keeps only the numbers it needs. A temporary copy of the file exists for "
        "the few seconds the reading takes and is deleted immediately.\n"
        "- Your name, reference number and consumer ID are used only to fill in the complaint letter and are not saved. Addresses and meter numbers are not used.\n"
        "- The app has no accounts, keeps no database or file of your bills on the server's disk, and runs no ads or analytics of its own.\n\n"
        "**What is kept, and for how long**\n"
        "- What you type and any bills you 'save' live only in this browser session, in the server's "
        "memory. They disappear when you close the tab or press **Delete my data**.\n"
        "- The hosting service may keep ordinary technical logs (such as IP addresses and request "
        "times). This app does not write bill contents to those logs.\n\n"
        "**AI**\n"
        f"- {ai}\n\n"
        "**Your part**\n"
        "- Your address is not needed. If you cover your name and reference number, fill them into the letter yourself.\n"
        "- Only upload bills you are entitled to see.\n"
        "- The result is a checking aid, not legal advice. Check every number against your paper bill "
        "before sending any complaint.\n\n"
        "**Limits**\n"
        "- Files must be PDF, PNG or JPEG, up to 10 MB.\n"
        "- If you want zero upload, run the app on your own computer instead (see the README).")