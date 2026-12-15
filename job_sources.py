"""Adapters for job feeds whose publishers explicitly provide public APIs."""
from datetime import datetime, timezone
from html import unescape
import logging
import os

import requests
from bs4 import BeautifulSoup

from config import SEARCH_TERMS

TIMEOUT = 30
HEADERS = {"User-Agent": "Agent-Hunt/1.0 (personal job-search utility)"}
SOURCES = {
    "jobicy": ("public_api", "https://jobicy.com/api/jobs", 6),
    "remotive": ("public_api", "https://remotive.com/api/remote-jobs", 6),
    "arbeitnow": ("public_api", "https://www.arbeitnow.com/api/job-board-api", 6),
    "adzuna_india": ("credentialed_api", "https://api.adzuna.com/v1/api/jobs/in/search", 6),
}

def _text(value):
    if not value:
        return ""
    return " ".join(BeautifulSoup(unescape(str(value)), "html.parser").get_text(" ").split())

def _date(value):
    if not value:
        return ""
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return str(value)[:10]

def _matches(title, text):
    haystack = f"{title} {text}".casefold()
    return any(term.casefold() in haystack for term in SEARCH_TERMS)

def _normalize(item, source, title_key, company_key, location_key, date_key,
               url_key, description_key):
    title = _text(item.get(title_key))
    description = _text(item.get(description_key))[:6000]
    location = _text(item.get(location_key))
    url = str(item.get(url_key) or "").strip()
    if not title or not url or not url.startswith("https://"):
        return None
    return {"title": title[:200], "company": _text(item.get(company_key)),
            "location": location[:300], "url": url,
            "text": (description + " Location: " + location).strip()[:6000],
            "posted_at": _date(item.get(date_key)), "source": source}

def fetch_jobicy():
    # The public feed is a recent remote-jobs feed; one page per scheduled poll.
    response = requests.get("https://jobicy.com/api/jobs", params={"count": 100},
                            headers=HEADERS, timeout=TIMEOUT)
    response.raise_for_status()
    data = response.json()
    jobs = []
    for item in data.get("jobs", []):
        job = _normalize(item, "jobicy", "jobTitle", "companyName", "jobGeo",
                         "pubDate", "url", "jobDescription")
        if job and _matches(job["title"], job["text"]):
            jobs.append(job)
    return jobs

def fetch_remotive():
    # Publisher advises polling at most four times per day; source_due enforces 6h.
    response = requests.get("https://remotive.com/api/remote-jobs", params={"limit": 500},
                            headers=HEADERS, timeout=TIMEOUT)
    response.raise_for_status()
    jobs = []
    for item in response.json().get("jobs", []):
        job = _normalize(item, "remotive", "title", "company_name",
                         "candidate_required_location", "publication_date", "url", "description")
        if job and _matches(job["title"], job["text"]):
            jobs.append(job)
    return jobs

def fetch_arbeitnow():
    # The public feed is Europe-focused and returns up to 300 postings per page.
    jobs = []
    for page in range(1, 4):
        response = requests.get("https://www.arbeitnow.com/api/job-board-api",
                                params={"page": page}, headers=HEADERS, timeout=TIMEOUT)
        response.raise_for_status()
        data = response.json()
        for item in data.get("data", []):
            job = _normalize(item, "arbeitnow", "title", "company_name", "location",
                             "created_at", "url", "description")
            if job:
                try:
                    job["posted_at"] = datetime.fromtimestamp(
                        int(item["created_at"]), tz=timezone.utc).date().isoformat()
                except (ValueError, TypeError, KeyError, OSError):
                    pass
                job["text"] += " Tags: " + _text(", ".join(item.get("tags", [])))
                if item.get("remote"):
                    job["text"] += " Remote"
                if _matches(job["title"], job["text"]):
                    jobs.append(job)
        if not data.get("links", {}).get("next"):
            break
    return jobs

def fetch_adzuna_india():
    app_id, app_key = os.environ.get("ADZUNA_APP_ID"), os.environ.get("ADZUNA_APP_KEY")
    if not app_id or not app_key:
        raise RuntimeError("Set ADZUNA_APP_ID and ADZUNA_APP_KEY to enable Adzuna India")
    jobs = []
    for term in SEARCH_TERMS:
        response = requests.get(
            f"https://api.adzuna.com/v1/api/jobs/in/search/1",
            params={"app_id": app_id, "app_key": app_key, "results_per_page": 50,
                    "what": term, "where": "India", "content-type": "application/json"},
            headers=HEADERS, timeout=TIMEOUT)
        response.raise_for_status()
        for item in response.json().get("results", []):
            location_obj = item.get("location") or {}
            job = _normalize({"title": item.get("title"),
                              "company": (item.get("company") or {}).get("display_name"),
                              "location": location_obj.get("display_name"),
                              "url": item.get("redirect_url"),
                              "description": item.get("description"),
                              "created": item.get("created")},
                             "adzuna_india", "title", "company", "location", "created",
                             "url", "description")
            if job and _matches(job["title"], job["text"]):
                jobs.append(job)
    unique = {job["url"]: job for job in jobs}
    return list(unique.values())

FETCHERS = {"jobicy": fetch_jobicy, "remotive": fetch_remotive,
            "arbeitnow": fetch_arbeitnow, "adzuna_india": fetch_adzuna_india}

def source_enabled(name):
    if name == "adzuna_india":
        return bool(os.environ.get("ADZUNA_APP_ID") and os.environ.get("ADZUNA_APP_KEY"))
    return name in FETCHERS

def fetch_source(name):
    try:
        return FETCHERS[name](), ""
    except Exception as exc:
        if name == "adzuna_india":
            # Do not log the request URL: Adzuna credentials are query parameters.
            logging.warning("Adzuna India source unavailable (%s)", type(exc).__name__)
            message = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
            return [], message[:300]
        logging.exception("public job source failed: %s", name)
        return [], f"{type(exc).__name__}: {exc}"[:300]
