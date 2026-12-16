"""Apply through identifiable hosted forms and employer career pages."""
import re
from urllib.parse import urljoin, urlparse

from board_apply import (FEED_SOURCES, LABEL, ats_host, button, career_host,
                         field_key, listing_closed, visible)

CAPTCHA = ("iframe[src*='recaptcha'], iframe[src*='hcaptcha'], "
           "iframe[src*='challenges.cloudflare.com'], .g-recaptcha, .h-captcha, .cf-turnstile")
SUBMIT = r"^(Submit application|Submit your application|Submit|Apply|Apply now)$"
APPLY_LINK = re.compile(r"^(Apply|Apply now|Apply for this job|Apply for this position|"
                        r"Apply on company website|Apply on company site)$", re.I)
EMAIL = "input[type=email], input[name*='email' i], input[id*='email' i]"


def normalized(value):
    return re.sub(r"\s+", " ", str(value or "").lower()).strip(" *?:")


def relocation_question(label):
    text = normalized(label)
    return (not re.search(r"\b(?:not|never|unable|unwilling)\b", text)
            and not re.match(r"^(?:why|where|when|how)\b", text)
            and bool(re.search(r"\b(?:willing|willingness|open)\s+to\s+relocat(?:e|ion|ing)\b|"
                               r"\bwould you relocate\b|\bcomfortable relocating\b", text)))


def permitted(url, job):
    if urlparse(url).scheme != "https":
        return False
    if ats_host(url):
        return True
    if job.get("source") in FEED_SOURCES:
        host = (urlparse(url).hostname or "").lower().removeprefix("www.")
        original = (urlparse(job["url"]).hostname or "").lower().removeprefix("www.")
        return bool(host and host == original)
    return (job.get("source") == "careers"
            and career_host(url, job.get("company") or ""))


def resume_input(scope):
    files = scope.locator("input[type=file]")
    for i in range(files.count()):
        item = files.nth(i)
        description = " ".join((item.get_attribute(a) or "") for a in
                               ("name", "id", "aria-label", "accept"))
        description += " " + item.evaluate(LABEL)
        if re.search(r"resume|curriculum|\bcv\b", description, re.I):
            return item
    # A single upload in a form that explicitly asks for a resume is unambiguous.
    if files.count() == 1 and re.search(r"resume|curriculum|\bcv\b", scope.inner_text(), re.I):
        return files.first
    return None


def application_form(page, job):
    forms = page.locator("form, [role=form]")
    for i in range(forms.count()):
        form = forms.nth(i)
        if not form.is_visible() or not form.locator(EMAIL).count():
            continue
        upload = resume_input(form)
        submit = button(form, SUBMIT)
        if not submit:
            continue
        action = form.get_attribute("action")
        if action and not permitted(urljoin(page.url, action), job):
            continue
        label = normalized(submit.inner_text() or submit.get_attribute("value"))
        identity = " ".join((form.get_attribute(a) or "") for a in ("id", "name", "aria-label"))
        if not ats_host(page.url) and not re.search(r"apply|application", label + " " + identity, re.I):
            continue
        return form, upload, submit
    # Some hosted applications use a JavaScript container instead of a form.
    if ats_host(page.url):
        body = page.locator("body")
        upload = resume_input(body)
        submit = button(body, r"^(Submit application|Submit your application)$")
        if upload and submit and body.locator(EMAIL).count():
            return body, upload, submit
    return None


def find_form(page, job):
    form = application_form(page, job)
    if form:
        return page, form
    for frame in page.frames:
        if frame == page.main_frame or not permitted(frame.url, job):
            continue
        form = application_form(frame, job)
        if form:
            return frame, form
    return page, None


def fill_fields(form, profile):
    answers = {normalized(k): v for k, v in (profile.get("answers") or {}).items() if normalized(k)}
    missing = []
    fields = form.locator("input:not([type=hidden]):not([type=file]):not([type=submit])"
                          ":not([role=combobox])"
                          ":not([type=button]):not([type=checkbox]):not([type=radio]), textarea, select")
    for i in range(fields.count()):
        field = fields.nth(i)
        if not field.is_visible():
            continue
        label = field.evaluate(LABEL)
        key = field_key(label)
        if not key and field.get_attribute("type") == "email":
            key = "email"
        value = ("Yes" if relocation_question(label) else
                 answers.get(normalized(label), profile.get(key) if key else None))
        required = field.evaluate("e => e.required || e.getAttribute('aria-required') === 'true'") or "*" in label
        if value is None or str(value) == "":
            if required:
                missing.append(label or "Unlabelled field")
            continue
        if field.evaluate("e => e.tagName.toLowerCase()") == "select":
            options = field.evaluate("e => Array.from(e.options).map(o => ({value:o.value, label:o.text}))")
            match = next((o for o in options if normalized(value) in
                          (normalized(o["label"]), normalized(o["value"]))), None)
            if match and match["value"]:
                field.select_option(value=match["value"])
            elif required:
                missing.append(label or "Selection")
        else:
            field.fill(str(value))
    radios = form.locator("input[type=radio]")
    groups = {}
    for i in range(radios.count()):
        radio = radios.nth(i)
        if not radio.is_visible():
            continue
        name = radio.get_attribute("name") or f"unnamed_{i}"
        question = radio.evaluate(r"""e => {
          const group = e.closest('fieldset, [role=radiogroup]');
          if (!group) return '';
          const refs = (group.getAttribute('aria-labelledby') || '').split(/\s+/)
            .map(id => document.getElementById(id)?.innerText || '').join(' ').trim();
          return group.getAttribute('aria-label') || refs || group.querySelector('legend')?.innerText || '';
        }""")
        groups.setdefault(name, []).append((radio, question))
    for group in groups.values():
        question = group[0][1]
        answer = "Yes" if relocation_question(question) else answers.get(normalized(question))
        required = any(r.evaluate("e => e.required || e.getAttribute('aria-required') === 'true'")
                       for r, _ in group)
        choice = next((r for r, _ in group if normalized(r.evaluate(LABEL)) == normalized(answer)), None) if answer is not None else None
        if choice:
            choice.check()
        elif required and not (re.search(r"resume|\bcv\b", question, re.I)
                               and any(r.is_checked() for r, _ in group)):
            missing.append(question or "Required choice")
    checks = form.locator("input[type=checkbox]")
    for i in range(checks.count()):
        check = checks.nth(i)
        if check.is_visible() and not check.is_checked():
            label = check.evaluate(LABEL)
            if relocation_question(label):
                check.check()
            elif check.evaluate("e => e.required || e.getAttribute('aria-required') === 'true'"):
                missing.append(label or "Required checkbox")
    custom = form.locator("[role=combobox]:not(select), [role=radiogroup]")
    for i in range(custom.count()):
        field = custom.nth(i)
        if not field.is_visible():
            continue
        label = field.evaluate(LABEL)
        answer = "Yes" if relocation_question(label) else answers.get(normalized(label))
        required = field.get_attribute("aria-required") == "true"
        if answer is not None:
            try:
                if field.get_attribute("role") == "radiogroup":
                    option = visible(field.get_by_role("radio", name=re.compile(
                        "^" + re.escape(str(answer)) + "$", re.I)))
                else:
                    field.click(timeout=3000)
                    option = visible(field.page.get_by_role("option", name=re.compile(
                        "^" + re.escape(str(answer)) + "$", re.I)))
                if option:
                    option.click(timeout=3000)
                    continue
            except Exception:
                pass
        if required:
            missing.append(label or "Custom required selection")
    return missing


def confirmed(page):
    text = page.locator("body").inner_text().lower()
    return any(phrase in text for phrase in (
        "application submitted", "application has been submitted", "application received",
        "your application was sent", "we received your application", "successfully applied",
        "thank you for applying", "application successfully submitted"))


def step_form(page, job):
    forms = page.locator("form, [role=form]")
    for i in range(forms.count()):
        form = forms.nth(i)
        if not form.is_visible() or not (form.locator(EMAIL).count() or resume_input(form)):
            continue
        identity = " ".join((form.get_attribute(a) or "") for a in ("id", "name", "aria-label"))
        if not (resume_input(form) or re.search(r"apply|application", identity + " " + page.url, re.I)):
            continue
        action = form.get_attribute("action")
        if action and not permitted(urljoin(page.url, action), job):
            continue
        advance = button(form, r"^(Next|Continue|Review|Save and continue)$")
        if advance:
            return form, advance
    return None


def apply_ats(browser, job, profile, resume_path, before_submit):
    page = browser.new_page()
    try:
        page.goto(job["url"], wait_until="domcontentloaded", timeout=60000)
        if (not permitted(page.url, job) and job.get("source") in FEED_SOURCES
                and urlparse(page.url).scheme == "https" and urlparse(page.url).hostname):
            job = dict(job, url=page.url, source="careers", company=urlparse(page.url).hostname)
        if not permitted(page.url, job):
            return "manual_link", "Listing redirected to an unsupported site."
        page.wait_for_timeout(1500)
        if confirmed(page):
            return "applied", "Employer site confirmed submission"
        if listing_closed(page):
            return "skipped", "Listing is no longer accepting applications."
        active, form = find_form(page, job)
        if not form:
            links = page.get_by_role("link", name=APPLY_LINK)
            for i in range(links.count()):
                link = links.nth(i)
                href = link.get_attribute("href")
                if not link.is_visible() or not href:
                    continue
                target = urljoin(page.url, href)
                if target == page.url or urlparse(target).scheme != "https":
                    continue
                if not permitted(target, job):
                    host = urlparse(target).hostname
                    if not host:
                        continue
                    job = dict(job, url=target, source="careers", company=host)
                page.goto(target, wait_until="domcontentloaded", timeout=60000)
                if not permitted(page.url, job):
                    return "manual_link", "Application redirected to an unsupported site."
                page.wait_for_timeout(1500)
                if listing_closed(page):
                    return "skipped", "Listing is no longer accepting applications."
                active, form = find_form(page, job)
                break
        uploaded = False
        progressed = False
        for _ in range(6):
            if form:
                break
            if visible(page.locator(CAPTCHA)):
                return "needs_manual", "CAPTCHA requires manual completion."
            if visible(page.locator("input[type=password]")):
                return "needs_manual", "Sign-in or account setup is required."
            step = step_form(page, job)
            if step:
                scope, advance = step
                missing = fill_fields(scope, profile)
                if missing:
                    return "needs_manual", "Unanswered required fields: " + ", ".join(missing[:5])
                upload = resume_input(scope)
                if upload:
                    upload.set_input_files(resume_path)
                    uploaded = True
                advance.click()
                progressed = True
            elif ats_host(page.url) and not progressed:
                start = button(page, r"^(Apply for this job|Start application|Apply now)$")
                if not start:
                    break
                start.click()
                progressed = True
            else:
                break
            if not permitted(page.url, job):
                return "manual_link", "Application redirected to an unsupported site."
            if listing_closed(page):
                return "skipped", "Listing is no longer accepting applications."
            active, form = find_form(page, job)
        if not form and progressed and uploaded and ats_host(page.url):
            body = page.locator("body")
            final = button(body, r"^(Submit application|Submit your application)$")
            if final:
                form = body, None, final
        if not form:
            return "manual_link", "No supported application form found. Check the listing."
        scope, upload, submit = form
        if visible(page.locator(CAPTCHA)):
            return "needs_manual", "CAPTCHA requires manual completion."
        missing = fill_fields(scope, profile)
        if missing:
            return "needs_manual", "Unanswered required fields: " + ", ".join(missing[:5])
        if upload:
            upload.set_input_files(resume_path)
        if not submit.is_enabled():
            return "needs_manual", "Submit button unavailable. Review the application."
        before_submit()
        try:
            submit.click()
            page.wait_for_timeout(3000)
            if confirmed(page) or (active != page and confirmed(active)):
                return "applied", "Employer site confirmed submission"
        except Exception:
            pass
        return "needs_manual", "Submission attempted without confirmation. Check the site before retrying."
    finally:
        page.close()
