"""Application flows for signed-in job boards. Unknown answers require review."""
from pathlib import Path
import re
from urllib.parse import urljoin, urlparse

from onboarding import ensure_config
ensure_config()
from config import experience_mismatch_reason

PROFILE_ROOT = Path(__file__).resolve().parent / ".browser_profiles"
ATS_DOMAINS = ("greenhouse.io", "lever.co", "ashbyhq.com", "smartrecruiters.com",
               "workable.com", "myworkdayjobs.com", "icims.com", "jobvite.com",
               "taleo.net", "successfactors.com", "zohorecruit.com", "darwinbox.in",
               "oraclecloud.com", "bamboohr.com", "recruitee.com", "breezy.hr",
               "personio.de", "personio.com", "teamtailor.com", "pinpointhq.com",
               "applytojob.com", "recruiting.adp.com", "ultipro.com")
FEED_SOURCES = ("jobicy", "remotive", "arbeitnow", "adzuna_india")

_CLOSED = re.compile(
    r"\b(?:no longer accepting applications|not accepting applications|"
    r"applications (?:are|have been) closed|this (?:job|position|posting) "
    r"(?:is (?:closed|no longer available)|has (?:expired|been filled))|"
    r"job (?:posting )?(?:has expired|is closed|no longer available))\b", re.I)


def closed_listing(text):
    return bool(_CLOSED.search(text or ""))


def listing_closed(page):
    return closed_listing(page.locator("body").inner_text())


def ats_host(url):
    host = (urlparse(url).hostname or "").lower()
    return any(host == domain or host.endswith("." + domain) for domain in ATS_DOMAINS)


def career_host(url, company):
    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    origin = (company if isinstance(company, str) else "").lower().removeprefix("www.").split(":")[0]
    return bool(origin and host and (host == origin or host.endswith("." + origin)
                                     or origin.endswith("." + host)))


def board_for(url):
    host = (urlparse(url).hostname or "").lower()
    for domain, board in (("linkedin.com", "linkedin"), ("naukri.com", "naukri")):
        if host == domain or host.endswith("." + domain):
            return board
    return None

def supports_application(url, source="", company=""):
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https":
        return False
    board = board_for(url)
    if board == "linkedin":
        return bool(re.search(r"/(?:comm/)?jobs/view/\d+", parsed.path))
    if board == "naukri":
        return "/jd/" in parsed.path or "/job-listings-" in parsed.path
    return (ats_host(url) or source in FEED_SOURCES
            or (source == "careers" and career_host(url, company)))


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
        (r"(?:country|country of residence)", "country"),
        (r"(?:country code|phone country code|dialing code|dialling code)", "country_code"),
        (r"(?:salutation|title|honorific)", "salutation"),
        (r"(?:degree|highest degree|highest qualification)", "degree"),
        (r"(?:school|university|college|institution)", "school"),
        (r"(?:graduation year|year of graduation)", "graduation_year"),
    )
    return next((key for pattern, key in rules if re.fullmatch(pattern, label)), None)


LABEL = r"""el => {
  const labels = Array.from(el.labels || []).map(x => x.innerText).join(' ');
  const refs = (el.getAttribute('aria-labelledby') || '').split(/\s+/)
    .map(id => document.getElementById(id)?.innerText || '').join(' ').trim();
  return (el.getAttribute('aria-label') || labels || refs ||
          el.getAttribute('placeholder') || '').trim();
}"""


def fill_known(scope, profile):
    """Use the same explicit profile answers as hosted application forms."""
    from ats_apply import fill_fields
    return fill_fields(scope, profile)


def success_message(page):
    text = page.locator("body").inner_text().lower()
    return bool(button(page, r"^Applied$")) or any(s in text for s in ("application submitted", "application has been submitted",
                                    "your application was sent", "successfully applied",
                                    "application sent", "applied successfully", "you applied to this job"))


def apply_external(context, destination_url, job, profile, resume_path, before_submit):
    destination = urlparse(destination_url)
    if destination.scheme != "https" or not destination.hostname or board_for(destination_url):
        return "external_posting", "External posting needs review."
    from ats_apply import apply_ats
    external_job = dict(job, url=destination_url, source="careers", company=destination.hostname)
    submitting = False
    def record_submission():
        nonlocal submitting
        before_submit()
        submitting = True
    try:
        status, result = apply_ats(context, external_job, profile, resume_path, record_submission)
    except Exception as exc:
        if submitting:
            return "needs_manual", "Submission outcome unknown. Check the employer site before retrying."
        return "external_posting", "External posting needs review (" + type(exc).__name__ + "). " + destination_url
    if status == "manual_link" or (status == "needs_manual" and
            "submission attempted" not in result.lower()):
        return "external_posting", "External posting: " + result + " " + destination_url
    return status, result


def apply_company_link(page, job, profile, resume_path, before_submit):
    link = visible(page.get_by_role("link", name=re.compile(
        r"^(?:Apply on (?:company|employer) (?:website|site)|Apply externally|Apply on website|Apply)$", re.I)))
    popup = None
    try:
        if link and link.get_attribute("href"):
            target = urljoin(page.url, link.get_attribute("href"))
            if urlparse(target).scheme != "https":
                return None
            page.goto(target, wait_until="domcontentloaded", timeout=60000)
        else:
            action = button(page, r"^Apply on (?:company|employer) (?:website|site)$")
            if not action and board_for(page.url) == "linkedin":
                action = button(page, r"^Apply$")
            if not action:
                return None
            from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
            original_url = page.url
            try:
                with page.expect_popup(timeout=5000) as opened:
                    action.click()
                popup = opened.value
                popup.wait_for_load_state("domcontentloaded", timeout=30000)
            except PlaywrightTimeoutError:
                if page.url == original_url:
                    return "external_posting", "External posting button needs review."
        destination_url = popup.url if popup else page.url
        return apply_external(page.context, destination_url, job, profile, resume_path, before_submit)
    finally:
        if popup:
            popup.close()


def apply_linkedin(page, job, profile, resume_path, before_submit):
    page.goto(listing_url(job["url"], "linkedin"), wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(1500)
    if success_message(page):
        return "applied", "LinkedIn shows this job as applied."
    if listing_closed(page):
        return "skipped", "Listing is no longer accepting applications."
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
        external = apply_company_link(page, job, profile, resume_path, before_submit)
        if external:
            return external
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
    if success_message(page):
        return "applied", "Naukri shows this job as applied."
    if listing_closed(page):
        return "skipped", "Listing is no longer accepting applications."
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
        external = apply_company_link(page, job, profile, resume_path, before_submit)
        if external:
            return external
        return "manual_link", "No supported Naukri Apply button found. Check the listing."
    # Naukri can submit directly on the first click.
    opened = []
    page.on("popup", lambda popup: opened.append(popup))
    before_submit()
    start.click()
    page.wait_for_timeout(2000)
    if opened:
        popup = opened[0]
        try:
            popup.wait_for_load_state("domcontentloaded", timeout=30000)
            return apply_external(page.context, popup.url, job, profile, resume_path, before_submit)
        finally:
            popup.close()
    if board_for(page.url) != "naukri":
        return apply_external(page.context, page.url, job, profile, resume_path, before_submit)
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
