import imaplib, email, os, datetime
from email.utils import parsedate_to_datetime
from bs4 import BeautifulSoup

SENDERS = ["linkedin.com", "naukri.com"]

def _html_part(msg):
    for part in msg.walk():
        if part.get_content_type() == "text/html":
            return part.get_payload(decode=True).decode(errors="ignore")

def _jobs_from_html(html, source):
    soup = BeautifulSoup(html, "html.parser")
    jobs, seen = [], set()
    for a in soup.find_all("a", href=True):
        href, text = a["href"], a.get_text(" ", strip=True)
        if len(text) < 5 or not ("jobs/view" in href or "job-listings" in href):
            continue
        url = href.split("?")[0]                    # strip tracking parameters
        if url in seen:
            continue
        seen.add(url)
        cell = a.find_parent("td")
        context = cell.get_text(" ", strip=True)[:300] if cell else text
        jobs.append({"title": text, "url": url, "context": context, "source": source})
    return jobs

def fetch_alert_jobs(days=1):
    box = imaplib.IMAP4_SSL("imap.gmail.com")
    box.login(os.environ["GMAIL_ADDRESS"], os.environ["GMAIL_APP_PASSWORD"])
    box.select("INBOX")
    since = (datetime.date.today() - datetime.timedelta(days=days)).strftime("%d-%b-%Y")
    jobs = []
    for sender in SENDERS:
        _, data = box.search(None, f'(FROM "{sender}" SINCE {since})')
        for num in data[0].split():
            _, msg_data = box.fetch(num, "(RFC822)")
            msg = email.message_from_bytes(msg_data[0][1])
            html = _html_part(msg)
            if html:
                posted = parsedate_to_datetime(msg["Date"]).strftime("%Y-%m-%d")
                for j in _jobs_from_html(html, sender):
                    j["posted_at"] = posted
                    jobs.append(j)
    box.logout()
    return jobs