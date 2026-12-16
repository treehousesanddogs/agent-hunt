"""Application flows for signed-in job boards. Unknown answers require review."""
from pathlib import Path
import re
from urllib.parse import urlparse

from config import experience_mismatch_reason

PROFILE_ROOT = Path(__file__).resolve().parent / ".browser_profiles"


def board_for(url):
    host = (urlparse(url).hostname or "").lower()
    for domain, board in (("linkedin.com", "linkedin"), ("naukri.com", "naukri")):
        if host == domain or host.endswith("." + domain):
            return board
    return None

def supports_application(url):
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https":
        return False
    board = board_for(url)
    if board == "linkedin":
        return bool(re.search(r"/(?:comm/)?jobs/view/\d+", parsed.path))
    if board == "naukri":
        return "/jd/" in parsed.path or "/job-listings-" in parsed.path
    return any(host == domain or host.endswith("." + domain)
               for domain in ("greenhouse.io", "lever.co"))


def profile_dir(board):
    if board not in ("linkedin", "naukri"):
        raise ValueError("Unknown job board")
    directory = PROFILE_ROOT / board
    directory.mkdir(parents=True, exist_ok=True)
    return str(directory)


def listing_url(url, board):
    if board == "linkedin":
        match = re.search(r"/(?:comm/)?jobs/view/(\d+)", urlparse(url).path)
        if match:
            return f"https://www.linkedin.com/jobs/view/{match.group(1)}/"
    return url


def visible(locator):
    for i in range(locator.count()):
        item = locator.nth(i)
        if item.is_visible():
            return item
    return None


def button(scope, pattern):
    return visible(scope.get_by_role("button", name=re.compile(pattern, re.I)))


def field_key(label):
    label = re.sub(r"\s+", " ", label.lower()).strip(" *?:")
    rules = (
        (r"(?:first name|given name)", "first_name"),
        (r"(?:last name|surname|family name)", "last_name"),
        (r"(?:full name|your name|name)", "full_name"),
        (r"(?:email address|email|e-mail)", "email"),
        (r"(?:mobile phone number|phone number|mobile number|phone|mobile)", "phone"),
        (r"(?:what is your |your )?notice period(?: in days)?", "notice_period"),
        (r"(?:what is your |your )?current (?:ctc|salary|compensation)(?: in lpa)?", "current_ctc"),
        (r"(?:what is your |your )?expected (?:ctc|salary|compensation)(?: in lpa)?", "expected_ctc"),
        (r"(?:total experience|years of experience|total years of experience)", "years_experience"),
        (r"(?:city|current city|location|current location)", "city"),
        (r"(?:linkedin|linkedin profile|linkedin profile url)", "linkedin"),
        (r"(?:github|github profile|github url)", "github"),
        (r"(?:current company|current employer)", "current_company"),
        (r"(?:current title|current designation)", "current_title"),
    )
    return next((key for pattern, key in rules if re.fullmatch(pattern, label)), None)


LABEL = """el => {
  const labels = Array.from(el.labels || []).map(x => x.innerText).join(' ');
  return (el.getAttribute('aria-label') || labels ||
          el.getAttribute('placeholder') || '').trim();
}"""


def fill_known(scope, profile):
    """Fill only recognizable fields with explicitly supplied profile values."""
    missing = []
    fields = scope.locator("input:not([type=hidden]):not([type=file]):not([type=submit])"
                           ":not([type=checkbox]):not([type=radio]):not([type=button]), textarea, select")
    for i in range(fields.count()):
        el = fields.nth(i)
        if not el.is_visible():
            continue
        label = el.evaluate(LABEL)
        required = el.evaluate("e => e.required || e.getAttribute('aria-required') === 'true'") or "*" in label
        key = field_key(label)
        value = profile.get(key) if key else None
        tag = el.evaluate("e => e.tagName.toLowerCase()")
        if value is not None and str(value) != "":
            if tag == "select":
                try:
                    el.select_option(label=str(value))
                except Exception:
                    if required:
                        missing.append(label or "selection")
            elif el.input_value() != str(value):
                el.fill(str(value))
        elif required and not el.input_value():
            missing.append(label or "required field")
    choices = scope.locator("input[type=checkbox][required], input[type=radio][required]")
    for i in range(choices.count()):
        el = choices.nth(i)
        if el.is_visible() and not el.is_checked():
            missing.append(el.evaluate(LABEL) or "required choice")
    return missing


def success_message(page):
    text = page.locator("body").inner_text().lower()
    return any(s in text for s in ("application submitted", "application has been submitted",
                                    "your application was sent", "successfully applied",
                                    "application sent", "applied successfully"))


def apply_linkedin(page, job, profile, resume_path, before_submit):
    page.goto(listing_url(job["url"], "linkedin"), wait_until="domcontentloaded", timeout=60000)
    if board_for(page.url) != "linkedin":
        return "needs_manual", "LinkedIn redirected away from the job board."
    if any(x in page.url for x in ("/login", "/checkpoint", "/authwall")):
        return "needs_manual", "LinkedIn sign-in required. Open the LinkedIn session setup."
    details = visible(page.locator("#job-details, .jobs-description__content, .jobs-box__html-content"))
    if details:
        reason = experience_mismatch_reason(details.inner_text())
        if reason:
            return "skipped", reason
    start = button(page, r"^Easy Apply(?: to this job)?$")
    if not start:
        return "manual_link", "Easy Apply unavailable or listing closed. Check the listing."
    start.click()
    dialog = page.get_by_role("dialog", name=re.compile(r"Apply to", re.I))
    dialog.wait_for(state="visible", timeout=15000)
    for _ in range(10):
        missing = fill_known(dialog, profile)
        if missing:
            return "needs_manual", "Unanswered required fields: " + ", ".join(missing[:5])
        upload = dialog.locator("input[type=file]")
        if upload.count():
            upload.first.set_input_files(resume_path)
        submit = button(dialog, r"^Submit application$")
        if submit:
            before_submit()
            try:
                submit.click()
                page.wait_for_timeout(2500)
                if success_message(page):
                    return "applied", "LinkedIn confirmed submission"
            except Exception:
                pass
            return "needs_manual", "Submission attempted without confirmation. Check LinkedIn before retrying."
        next_step = button(dialog, r"^(Next|Review)$")
        if not next_step:
            return "needs_manual", "LinkedIn form needs review."
        next_step.click()
    return "needs_manual", "LinkedIn form exceeded the supported steps."


def apply_naukri(page, job, profile, resume_path, before_submit):
    page.goto(listing_url(job["url"], "naukri"), wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(2000)
    if board_for(page.url) != "naukri":
        return "needs_manual", "Naukri redirected away from the job board."
    if visible(page.get_by_role("link", name="Login", exact=True)) or "/nLogin/" in page.url:
        return "needs_manual", "Naukri sign-in required. Open the Naukri session setup."
    details = visible(page.locator("#job_description, .job-desc, [class*='JDC__dang-inner-html']"))
    if details:
        reason = experience_mismatch_reason(details.inner_text())
        if reason:
            return "skipped", reason
    start = button(page, r"^(Apply|Apply now)$")
    if not start:
        return "manual_link", "No supported Naukri Apply button found. Check the listing."
    # Naukri can submit directly on the first click.
    before_submit()
    start.click()
    page.wait_for_timeout(2000)
    if success_message(page):
        return "applied", "Naukri confirmed submission"
    dialog = visible(page.get_by_role("dialog"))
    if not dialog:
        return "needs_manual", "Check Naukri for submission or further steps before retrying."
    missing = fill_known(dialog, profile)
    if missing:
        return "needs_manual", "Unanswered required fields: " + ", ".join(missing[:5])
    upload = dialog.locator("input[type=file]")
    if upload.count():
        upload.first.set_input_files(resume_path)
    submit = button(dialog, r"^(Submit application|Submit|Apply)$")
    if not submit:
        return "needs_manual", "Naukri form needs review before submission."
    submit.click()
    page.wait_for_timeout(2500)
    if success_message(page):
        return "applied", "Naukri confirmed submission"
    return "needs_manual", "Submission attempted without confirmation. Check Naukri before retrying."


def apply_board(context, board, job, profile, resume_path, before_submit):
    page = context.new_page()
    try:
        handler = apply_linkedin if board == "linkedin" else apply_naukri
        return handler(page, job, profile, resume_path, before_submit)
    finally:
        page.close()
