"""Local resume onboarding. Uploaded documents and generated profile files stay on disk."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PDF = ROOT / "resume_uploaded.pdf"
FIELDS = ("first_name", "last_name", "full_name", "email", "phone", "linkedin", "github",
          "city", "current_company", "current_title", "years_experience", "notice_period",
          "current_ctc", "expected_ctc", "country", "country_code", "salutation",
          "degree", "school", "graduation_year")


def ensure_config():
    path = ROOT / "config.py"
    if not path.exists():
        path.write_text('"""Local configuration. Edit overrides below as needed."""\n'
                        'from config_defaults import *\n', encoding="utf-8")


def read_pdf(data):
    from io import BytesIO
    from pypdf import PdfReader
    reader = PdfReader(BytesIO(data))
    if reader.is_encrypted:
        raise ValueError("Please upload an unencrypted PDF.")
    text = "\n".join(page.extract_text() or "" for page in reader.pages).strip()
    if not text:
        raise ValueError("No text found. Please upload a searchable PDF.")
    return text


def suggested_profile(text):
    def find(pattern):
        match = re.search(pattern, text, re.I)
        return match.group(0).rstrip(".,;)") if match else ""
    profile = dict.fromkeys(FIELDS, "")
    profile.update(email=find(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),
                   phone=find(r"\+?\d[\d ()-]{8,}\d"),
                   linkedin=find(r"(?:https?://)?(?:www\.)?linkedin\.com/in/[\w%-]+"),
                   github=find(r"(?:https?://)?(?:www\.)?github\.com/[\w-]+"))
    first = next((line.strip() for line in text.splitlines() if line.strip()), "")
    if re.fullmatch(r"[A-Za-z][A-Za-z .'-]{2,60}", first) and len(first.split()) <= 5:
        profile["full_name"] = first
        parts = first.split()
        profile["first_name"], profile["last_name"] = parts[0], " ".join(parts[1:])
    return profile


def save_profile(data, text, profile):
    ensure_config()
    # Preserve additional answers already supplied by the user.
    path = ROOT / "applicant.json"
    old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if old.get("email", "").lower() != profile.get("email", "").lower():
        old = {}
    merged = {**old, **{k: str(profile.get(k, "")).strip() for k in FIELDS}}
    merged.setdefault("answers", {})
    PDF.write_bytes(data)
    (ROOT / "resume.txt").write_text(text, encoding="utf-8")
    path.write_text(json.dumps(merged, indent=2, ensure_ascii=False), encoding="utf-8")


def render_setup(st):
    with st.expander("Resume and applicant setup", expanded=not PDF.exists() and
                     not (ROOT / "applicant.json").exists()):
        st.write("Upload a searchable PDF. Review the suggested details and save to generate "
                 "your local applicant.json and resume.txt. config.py is created automatically.")
        upload = st.file_uploader("Upload your PDF resume", type=["pdf"])
        if upload is not None:
            data = upload.getvalue()
            try:
                text = read_pdf(data)
            except Exception as exc:
                st.error(f"Could not read PDF: {exc}")
                return
            defaults = suggested_profile(text)
            path = ROOT / "applicant.json"
            if path.exists():
                previous = json.loads(path.read_text(encoding="utf-8"))
                if defaults["email"] and defaults["email"].lower() == previous.get("email", "").lower():
                    defaults.update(previous)
            with st.form("applicant_setup"):
                values = {key: st.text_input(key.replace("_", " ").title(),
                                             value=str(defaults.get(key, ""))) for key in FIELDS}
                if st.form_submit_button("Save resume and applicant details"):
                    if not values["full_name"] or not values["email"]:
                        st.error("Enter your full name and email before saving.")
                    else:
                        save_profile(data, text, values)
                        st.success("Local profile saved.")
        st.write("Set up LinkedIn and Naukri sessions below. Select each setup button, "
                 "sign in in the opened browser, complete any verification, then close "
                 "the window. Keep the browser window open until sign-in finishes. "
                 "Employer sites may require their own account; those applications appear "
                 "as External posting under Applied / needs you.")
