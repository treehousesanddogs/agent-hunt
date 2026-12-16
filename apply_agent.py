import argparse, json, re, sqlite3, webbrowser
from datetime import datetime
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright
from db import connect, set_status
from board_apply import apply_board, board_for, profile_dir
from config import experience_mismatch_reason
from tailor import make_resume
from tracker import export_tracker

# Jobs only reach this worker after the user selects them in the dashboard's
# "Approve ... and apply" action. For those explicitly approved jobs, submit on
# supported ATS forms. Keep the manual checks below as hard stops.
DRY_RUN = False
PROFILE = json.load(open("applicant.json", encoding="utf-8"))
AUTO_SITES = ("greenhouse.io", "lever.co")

def is_supported_auto_site(host):
    host = host.lower().split(":", 1)[0].rstrip(".")
    return any(host == domain or host.endswith("." + domain) for domain in AUTO_SITES)

FIELD_MAP = [   # (words in the field's label, key in applicant.json); first match wins
    (("first name",), "first_name"), (("last name", "surname"), "last_name"),
    (("full name", "your name"), "full_name"), (("email",), "email"),
    (("phone", "mobile"), "phone"), (("linkedin",), "linkedin"), (("github",), "github"),
    (("current company", "current employer"), "current_company"),
    (("current title", "current designation"), "current_title"),
    (("notice",), "notice_period"),
    (("current ctc", "current salary", "current compensation"), "current_ctc"),
    (("expected ctc", "expected salary", "expected compensation"), "expected_ctc"),
    (("years of experience", "total experience"), "years_experience"),
    (("city", "location"), "city"),
]

LABEL_JS = """el => {
  const byFor = el.id ? document.querySelector(`label[for="${el.id}"]`) : null;
  const wrap = el.closest('label');
  const grp = el.closest('div');
  const gl = grp ? grp.querySelector('label') : null;
  return (el.getAttribute('aria-label') || (byFor && byFor.innerText) ||
          (wrap && wrap.innerText) || el.placeholder || (gl && gl.innerText) || '').trim();
}"""

def match_field(label):
    l = label.lower()
    for words, key in FIELD_MAP:
        if any(w in l for w in words):
            return key

def fill_form(page, resume_path):
    unfilled, filled = [], 0
    files = page.query_selector_all("input[type=file]")
    if files:
        files[0].set_input_files(resume_path)
    sel = ("input:not([type=file]):not([type=hidden]):not([type=checkbox]):not([type=radio])"
           ":not([type=submit]), textarea, select")
    for el in page.query_selector_all(sel):
        if not el.is_visible():
            continue
        label = el.evaluate(LABEL_JS)
        required = el.evaluate("e => e.required || e.getAttribute('aria-required') === 'true'") or "*" in label
        key = match_field(label)
        value = PROFILE.get(key, "") if key else ""
        is_select = el.evaluate("e => e.tagName.toLowerCase()") == "select"
        if not value or is_select:
            if required:
                unfilled.append(label.replace("*", "").strip() or "unlabelled field")
            continue
        el.fill(value)
        filled += 1
    for el in page.query_selector_all("input[type=checkbox][required], input[type=radio][required]"):
        unfilled.append(el.evaluate(LABEL_JS) or "required checkbox or option")
    return filled, unfilled

def apply(job, browser, playwright, contexts):
    url, title = job["url"], job["title"]
    reason = experience_mismatch_reason(job.get("jd") or "")
    if reason:
        set_status(url, "skipped", apply_result=reason)
        return
    resume_path, notes = make_resume(title, job["jd"] or title, f'{job["company"] or ""}_{title}')
    board = board_for(url)
    if board:
        if board not in contexts:
            contexts[board] = playwright.chromium.launch_persistent_context(
                profile_dir(board), headless=False)
        status, result = apply_board(
            contexts[board], board, job, PROFILE, resume_path,
            lambda: set_status(url, "submitting", resume_path=resume_path,
                               apply_result="Submission in progress"))
        set_status(url, status, resume_path=resume_path, apply_result=result)
        return
    host = urlparse(url).netloc
    if not is_supported_auto_site(host):
        webbrowser.open(url)
        set_status(url, "manual_link", resume_path=resume_path,
                   apply_result="Resume ready; apply on the site yourself")
        return
    target = url
    if "lever.co" in host and not url.rstrip("/").endswith("/apply"):
        target = url.rstrip("/") + "/apply"
    page = browser.new_page()
    page.goto(target, wait_until="networkidle", timeout=60000)
    if urlparse(page.url).scheme != "https" or not is_supported_auto_site(urlparse(page.url).hostname or ""):
        set_status(url, "manual_link", resume_path=resume_path,
                   apply_result="Application redirected to an unsupported site.")
        page.close()
        return
    filled, unfilled = fill_form(page, resume_path)
    captcha = page.query_selector("iframe[src*='recaptcha'], iframe[src*='hcaptcha'], .g-recaptcha, .h-captcha")
    problem = None
    if filled < 3:
        problem = "Could not find the form fields"
    elif unfilled:
        problem = "Needs you: " + "; ".join(unfilled[:6])
    elif captcha:
        problem = "Captcha present: please submit yourself"
    elif DRY_RUN:
        problem = "Dry run: form filled, not submitted"
    if problem:
        set_status(url, "needs_manual", resume_path=resume_path, apply_result=problem)
        page.close()
        return
    btn = page.query_selector("button[type=submit], input[type=submit]")
    if not btn or not btn.is_enabled():
        set_status(url, "needs_manual", resume_path=resume_path,
                   apply_result="Submit button unavailable: please review and submit yourself")
        page.close()
        return
    btn.click()
    page.wait_for_timeout(5000)
    body = page.inner_text("body").lower()
    if re.search(r"thank you|application (has been )?(received|submitted)|we.ve received", body):
        set_status(url, "applied", resume_path=resume_path,
                   apply_result="Submitted " + datetime.now().strftime("%Y-%m-%d %H:%M"))
        page.close()
    else:
        set_status(url, "needs_manual", resume_path=resume_path,
                   apply_result="Clicked submit but saw no confirmation: check the page")
        page.close()

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--job-url", action="append", required=True)
    args = parser.parse_args()
    db = connect()
    db.row_factory = sqlite3.Row
    jobs = []
    for url in dict.fromkeys(args.job_url):
        row = db.execute("SELECT * FROM jobs WHERE url=? AND status='approved'", (url,)).fetchone()
        if row:
            jobs.append(dict(row))
    db.close()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        contexts = {}
        try:
            for job in jobs:
                claim = connect()
                claimed = claim.execute(
                    "UPDATE jobs SET status='processing' WHERE url=? AND status='approved'",
                    (job["url"],)).rowcount
                claim.commit()
                claim.close()
                if not claimed:
                    continue
                try:
                    apply(job, browser, p, contexts)
                except Exception as e:
                    check = connect()
                    status = check.execute("SELECT status FROM jobs WHERE url=?", (job["url"],)).fetchone()[0]
                    check.close()
                    if status == "submitting":
                        set_status(job["url"], "needs_manual",
                                   apply_result="Submission outcome unknown. Check the site before retrying.")
                    else:
                        set_status(job["url"], "failed", apply_result=type(e).__name__ +
                                   ": check browser setup and application log.")
        finally:
            for context in contexts.values():
                context.close()
            browser.close()
    export_tracker()

if __name__ == "__main__":
    main()
