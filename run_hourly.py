import json, logging, ollama, os, subprocess, sys
from onboarding import ensure_config
ensure_config()
from urllib.parse import urlparse
from config import (title_ok, years_ok, experience_mismatch_reason, degree_ok, SEARCH_TERMS, location_ok,
                    MIN_CANDIDATE_YEARS, MAX_CANDIDATE_YEARS, CANDIDATE_DEGREE,
                    BOOST_SKILLS)
from db import connect, seen, add_job, source_due, record_source, discover_company, auto_apply_enabled
from board_apply import closed_listing, supports_application
from alert_reader import fetch_alert_jobs
from browsetools import open_careers_portal, fetch_posting, search_site
from job_sources import SOURCES, fetch_source, source_enabled
from tracker import export_tracker

os.makedirs("logs", exist_ok=True)
logging.basicConfig(filename=os.path.join("logs", "run.log"), level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(message)s")
RESUME = open("resume.txt", encoding="utf-8").read() if os.path.exists("resume.txt") else ""
MIN_SCORE = 70
SCHEMA = {"type": "object", "properties": {"score": {"type": "integer"},
          "reason": {"type": "string"}}, "required": ["score", "reason"]}
AUTO_QUEUE = []

def score(title, text):
    r = ollama.chat(model="qwen3:8b", format=SCHEMA,
        options={"temperature": 0, "num_ctx": 12000},
        messages=[{"role": "system", "content":
                   "Score 0-100 how well this job fits the resume. Judge only from the text "
                   "given; be conservative when details are missing. The search target is "
                   f"{MIN_CANDIDATE_YEARS}-{MAX_CANDIDATE_YEARS} years and a "
                   f"{CANDIDATE_DEGREE}; use the resume for actual experience. "
                   f"Treat a stated minimum above {MAX_CANDIDATE_YEARS} "
                   f"years or a stated range ending below {MIN_CANDIDATE_YEARS} years as a major "
                   "mismatch. Prefer roles whose stated experience band overlaps 0-3 years. "
                   "A mandatory postgraduate degree is a major mismatch. Treat preferred "
                   "qualifications as bonuses, not requirements. Give strongest credit for direct "
                   f"evidence of these skills: {', '.join(BOOST_SKILLS)}. Score relevant skills, "
                   "level, degree fit, and duties together; do not infer qualifications from the "
                   "title alone. Give a one-sentence reason."},
                  {"role": "user", "content": f"RESUME:\n{RESUME}\n\nJOB: {title}\n{text}"}])
    return json.loads(r["message"]["content"])

def record(url, title, text, source, company="", posted_at="", location=""):
    if closed_listing((title or "") + " " + (text or "")):
        add_job(url, title, 0, "Listing is no longer accepting applications.", "skipped",
                company=company, location=location, source=source, posted_at=posted_at, jd=text)
        return
    s = score(title, text)
    status = "awaiting_approval" if s["score"] >= MIN_SCORE else "skipped"
    automatic = (status == "awaiting_approval" and auto_apply_enabled()
                 and supports_application(url, source, company))
    if automatic:
        status = "approved"
    inserted = add_job(url, title, s["score"], s["reason"], status, company=company,
                       location=location, source=source, posted_at=posted_at, jd=text)
    if automatic and inserted:
        AUTO_QUEUE.append(url)
    logging.info("%s | %s | %s", s["score"], title, url)

def alerts():
    try:
        jobs = fetch_alert_jobs(days=2)
    except Exception as e:
        logging.warning("alert emails skipped: %r", e)
        return
    logging.info("alert emails: %d job links found", len(jobs))
    for j in jobs:
        if (not title_ok(j["title"]) or seen(j["url"]) or
                not location_ok(j["context"]) or not years_ok(j["context"]) or
                not degree_ok(j["context"])):
            continue
        try:
            record(j["url"], j["title"], j["context"], j["source"].split(".")[0],
                   posted_at=j.get("posted_at", ""))
        except Exception:
            logging.exception("alert job failed: %s", j["url"])

def careers():
    try:
        pages = [l.strip() for l in open("career_pages.txt", encoding="utf-8")
                 if l.strip() and not l.startswith("#")]
    except FileNotFoundError:
        logging.warning("career_pages.txt not found")
        return
    logging.info("career sites to search: %d", len(pages))
    for page_url in pages:
        company = urlparse(page_url).netloc.replace("www.", "")
        try:
            links = search_site(page_url, SEARCH_TERMS)
            if not links:
                logging.info("%s: nothing via the search box, reading the landing page", company)
                links = open_careers_portal(page_url)["jobs"]
        except Exception:
            logging.exception("site failed: %s", page_url)
            record_source(company, "company_careers", page_url, error="request or parsing failed")
            continue
        logging.info("%s: %d job links found", company, len(links))
        for link in links:
            if not title_ok(link["title"]) or seen(link["url"]):
                continue
            try:
                post = fetch_posting(link["url"])
                if not post:
                    continue
                skip = None
                if not location_ok(post["text"]):
                    skip = "Outside your locations"
                elif not years_ok(post["text"]):
                    skip = experience_mismatch_reason(post["text"])
                elif not degree_ok(post["text"]):
                    skip = "Requires a postgraduate degree"
                if skip:
                    add_job(link["url"], link["title"], 0, skip, "skipped", company=company,
                            source="careers", posted_at=post["posted_at"], jd=post["text"])
                    continue
                record(link["url"], link["title"], post["text"], "careers", company,
                       post["posted_at"])
            except Exception:
                logging.exception("posting failed: %s", link["url"])
        record_source(company, "company_careers", page_url, jobs_found=len(links))

def revalidate_pending():
    """Remove old approvals that fail the current hard eligibility rules."""
    db = connect()
    rows = db.execute("SELECT url,title,location,jd FROM jobs WHERE status='awaiting_approval'").fetchall()
    removed = 0
    for url, title, location, jd in rows:
        reason = None
        if closed_listing((title or "") + " " + (jd or "")):
            reason = "Listing is no longer accepting applications."
        elif not title_ok(title or ""):
            reason = "Title no longer matches target roles"
        elif not location_ok(location or jd or ""):
            reason = "Outside your locations"
        else:
            reason = experience_mismatch_reason(jd or "")
            if not reason and not degree_ok(jd or ""):
                reason = "Requires a postgraduate degree"
        if reason:
            db.execute("UPDATE jobs SET score=0,status='skipped',reason=? WHERE url=?",
                       (reason, url))
            removed += 1
    db.commit()
    db.close()
    if removed:
        logging.info("revalidation: moved %d old matches out of approval queue", removed)

def reconsider_skipped():
    """Re-score jobs excluded by the previous experience or location filter."""
    db = connect()
    rows = db.execute("""SELECT url,title,jd FROM jobs WHERE status='skipped'
        AND (reason LIKE 'Targets roles below % years of experience'
             OR reason='Outside your locations')""").fetchall()
    for url, title, jd in rows:
        if not jd or not title_ok(title or "") or not years_ok(jd) or not degree_ok(jd):
            continue
        try:
            s = score(title, jd)
            status = "awaiting_approval" if s["score"] >= MIN_SCORE else "skipped"
            db.execute("UPDATE jobs SET score=?,reason=?,status=? WHERE url=? AND status='skipped'",
                       (s["score"], s["reason"], status, url))
            db.commit()
        except Exception:
            logging.exception("Could not reconsider %s", url)
    db.close()

def public_sources():
    """Poll publisher-provided feeds and grow the company registry from live listings."""
    for name, (kind, endpoint, interval) in SOURCES.items():
        if not source_enabled(name):
            logging.info("%s: disabled; credentials are not configured", name)
            continue
        if not source_due(name, interval):
            logging.info("%s: skipped; checked within %d hours", name, interval)
            continue
        jobs, error = fetch_source(name)
        record_source(name, kind, endpoint, jobs_found=len(jobs), error=error)
        logging.info("%s: %d relevant feed jobs%s", name, len(jobs),
                     f" (error: {error})" if error else "")
        for job in jobs:
            discover_company(job["company"], name, job["url"])
            if not title_ok(job["title"]) or seen(job["url"]):
                continue
            if not location_ok(job["location"]):
                add_job(job["url"], job["title"], 0, "Outside your locations", "skipped",
                        company=job["company"], location=job["location"], source=name,
                        posted_at=job["posted_at"], jd=job["text"])
                continue
            if not years_ok(job["text"]):
                add_job(job["url"], job["title"], 0,
                        experience_mismatch_reason(job["text"]), "skipped",
                        company=job["company"], location=job["location"], source=name,
                        posted_at=job["posted_at"], jd=job["text"])
                continue
            if not degree_ok(job["text"]):
                add_job(job["url"], job["title"], 0, "Requires a postgraduate degree", "skipped",
                        company=job["company"], location=job["location"], source=name,
                        posted_at=job["posted_at"], jd=job["text"])
                continue
            try:
                record(job["url"], job["title"], job["text"], name, job["company"],
                       job["posted_at"], job["location"])
            except Exception:
                logging.exception("feed posting failed: %s", job["url"])

def main():
    logging.info("run started")
    if not RESUME:
        logging.warning("Upload a resume in the dashboard before scanning.")
        return
    try:
        ollama.list()
    except Exception:
        logging.error("Ollama is not running; skipped this run")
        return
    connect().close()
    revalidate_pending()
    reconsider_skipped()
    alerts()
    public_sources()
    careers()
    export_tracker()
    if AUTO_QUEUE and auto_apply_enabled():
        args = [sys.executable, "apply_agent.py"]
        for url in AUTO_QUEUE:
            args.extend(["--job-url", url])
        with open("apply.log", "a", encoding="utf-8") as log:
            subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT,
                             creationflags=0x08000000 if os.name == "nt" else 0)
    logging.info("run finished")

if __name__ == "__main__":
    try:
        main()
    except Exception:
        logging.exception("run crashed")
