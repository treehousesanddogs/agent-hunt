import re, time, sqlite3, requests, urllib.robotparser, json, logging
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup
from datetime import date, timedelta

HEADERS = {"User-Agent": "Mozilla/5.0 (personal job-search script)"}
JOB_WORDS = ("job", "career", "opening", "position", "vacanc", "requisition", "apply")
ATS_HOSTS = ("myworkdayjobs.com", "greenhouse.io", "lever.co", "smartrecruiters.com",
             "icims.com", "successfactors.com", "taleo.net", "oraclecloud.com",
             "ashbyhq.com", "jobvite.com", "darwinbox.in", "zohorecruit.com")

JOBS_BUTTON = re.compile(
    r"(view|search|explore|see|browse).{0,20}(jobs|openings|opportunities|vacancies)"
    r"|current openings|^(careers?|jobs|join us)$", re.I)

# ---------- helpers ----------
def _allowed(url):
    p = urlparse(url)
    rp = urllib.robotparser.RobotFileParser()
    rp.set_url(f"{p.scheme}://{p.netloc}/robots.txt")
    try:
        rp.read()
    except Exception:
        return True
    return rp.can_fetch(HEADERS["User-Agent"], url)

def _get_html(url, render=False):
    if not _allowed(url):
        return None
    time.sleep(2)
    if render:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            page.goto(url, wait_until="networkidle", timeout=45000)
            html = page.content()
            browser.close()
            return html
    r = requests.get(url, headers=HEADERS, timeout=30)
    r.raise_for_status()
    return r.text

def _clean_text(html):
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "header", "noscript"]):
        tag.decompose()
    return " ".join(soup.get_text(" ").split())

def _is_ats(url):
    return any(h in urlparse(url).netloc for h in ATS_HOSTS)

def _job_links_from_html(html, base, limit=60):
    soup = BeautifulSoup(html, "html.parser")
    seen, out = set(), []
    for a in soup.find_all("a", href=True):
        full = urljoin(base, a["href"])
        text = a.get_text(" ", strip=True)
        if full in seen or not text or len(text) > 300:
            continue
        if any(w in (full + text).lower() for w in JOB_WORDS) or _is_ats(full):
            seen.add(full)
            out.append({"title": text[:150], "url": full})
    return out[:limit]

def _next_hop(page):
    links = []
    for a in page.query_selector_all("a[href]"):
        href = a.get_attribute("href")
        if href and not href.startswith("#"):
            links.append((a.inner_text().strip(), urljoin(page.url, href)))
    for _, href in links:                       # a job-portal link, but never a login/apply link
        if _is_ats(href) and not re.search(r"login|apply", href, re.I):
            return href
    for text, href in links:                    # else a "View jobs" / "Careers" link
        if JOBS_BUTTON.search(text):
            return href

# ---------- tools the agent can call ----------
def list_job_links(url: str, render: bool = False) -> list:
    """List links on a careers or job-board page that look like individual job postings.
    Set render=true for JavaScript-heavy pages."""
    html = _get_html(url, render)
    if html is None:
        return [{"error": "blocked by robots.txt"}]
    return _job_links_from_html(html, url)

def read_job_posting(url: str, render: bool = False) -> str:
    """Read the full text of a single job posting page. Set render=true for JavaScript-heavy pages."""
    html = _get_html(url, render)
    if html is None:
        return "blocked by robots.txt"
    return _clean_text(html)[:6000]

def open_careers_portal(url: str) -> dict:
    """Open a company careers page in a real browser, follow redirects and 'View jobs'
    buttons (up to 3 hops) to the actual job portal, and return the final URL and
    the job links found there."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        for hop in range(3):
            if not _allowed(url):
                break
            page.goto(url, wait_until="networkidle", timeout=45000)
            page.wait_for_timeout(4000)
            if _is_ats(page.url) or _find_visible(page, SEARCH_BOX):
                break
            nxt = _next_hop(page)
            if not nxt or nxt == page.url:
                break
            url = nxt
        html, final = page.content(), page.url
        browser.close()
    return {"final_url": final, "portal": urlparse(final).netloc,
            "jobs": _job_links_from_html(html, final)}

def save_match(url: str, title: str, score: int, reason: str) -> str:
    """Save a job that matches the resume. score is 0-100; only save scores of 70 or more."""
    from db import add_job
    add_job(url, title, score, reason, "awaiting_approval")
    return "saved"

def _posted_date(html):
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "")
        except Exception:
            continue
        for item in (data if isinstance(data, list) else [data]):
            if isinstance(item, dict) and item.get("@type") == "JobPosting" and item.get("datePosted"):
                return str(item["datePosted"])[:10]
    text = soup.get_text(" ").lower()
    m = re.search(r"posted\s+(\d+)\s+days?\s+ago", text)
    if m:
        return (date.today() - timedelta(days=int(m.group(1)))).isoformat()
    if re.search(r"posted today|just posted", text):
        return date.today().isoformat()
    return ""

def fetch_posting(url, render=True):
    """Plain helper (not an agent tool): returns the posting text and its posted date."""
    html = _get_html(url, render)
    if html is None:
        return None
    return {"text": _clean_text(html)[:6000], "posted_at": _posted_date(html)}


SEARCH_BOX = ("input[type=search], input[placeholder*='earch' i], input[aria-label*='earch' i], "
              "input[placeholder*='keyword' i], input[placeholder*='job title' i], "
              "input[name*='keyword' i], input[id*='keyword' i], "
              "input[name*='search' i], input[id*='search' i]")
MORE_BTN = re.compile(r"^(load|show|view|see)\s+more|^more\s+(jobs|results)|^next$", re.I)

def _resolve_portal(page, url):
    """Follow a careers page or homepage (up to 3 hops) to the real job portal."""
    for hop in range(3):
        if not _allowed(url):
            logging.info("blocked by robots.txt: %s", url)
            return None
        page.goto(url, wait_until="networkidle", timeout=45000)
        page.wait_for_timeout(4000)
        if _is_ats(page.url) or _find_visible(page, SEARCH_BOX):
            break                               # already on a page with a search box
        nxt = _next_hop(page)
        if not nxt or nxt == page.url:
            break
        url = nxt
    return page.url

def _find_visible(page, selector):
    for el in page.query_selector_all(selector):
        try:
            if el.is_visible():
                return el
        except Exception:
            pass

def _find_more_button(page):
    for el in page.query_selector_all("button, a"):
        try:
            if el.is_visible() and MORE_BTN.search((el.inner_text() or "").strip()):
                return el
        except Exception:
            pass

def search_site(url, terms, max_more=3):
    """Open a careers site, follow it to the real job portal, then run each search term
    through the site's own search box. Returns unique job links across all terms."""
    from playwright.sync_api import sync_playwright
    found, seen_urls = [], set()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        portal = _resolve_portal(page, url)
        if not portal:
            browser.close()
            return []
        for term in terms:
            try:
                page.goto(portal, wait_until="networkidle", timeout=45000)
                box = _find_visible(page, SEARCH_BOX)
                if box is None:
                    logging.info("no search box found on %s", portal)
                    break
                box.fill(term)
                box.press("Enter")
                page.wait_for_load_state("networkidle", timeout=30000)
                page.wait_for_timeout(1500)
                for _ in range(max_more):                 # "Load more" / "Next" buttons
                    btn = _find_more_button(page)
                    if not btn:
                        break
                    btn.click()
                    page.wait_for_timeout(1500)
                for _ in range(3):                        # lazy-loaded lists
                    page.mouse.wheel(0, 5000)
                    page.wait_for_timeout(800)
                new = 0
                for link in _job_links_from_html(page.content(), page.url, limit=150):
                    if link["url"] not in seen_urls:
                        seen_urls.add(link["url"])
                        found.append(link)
                        new += 1
                logging.info("search '%s' on %s: %d new links", term, portal, new)
            except Exception as e:
                logging.info("search '%s' failed on %s: %r", term, portal, e)
        browser.close()
    return found