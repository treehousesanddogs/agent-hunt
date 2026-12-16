"""Process the explicitly queued applications for this worker invocation."""
import argparse
import json
import sqlite3

from playwright.sync_api import sync_playwright

from ats_apply import apply_ats
from board_apply import apply_board, board_for, closed_listing, profile_dir, supports_application
from config import degree_ok, experience_mismatch_reason
from db import connect, set_status
from tailor import make_resume
from tracker import export_tracker


def apply(job, browser, playwright, contexts, profile):
    url, title = job["url"], job["title"]
    if closed_listing((title or "") + " " + (job.get("jd") or "")):
        set_status(url, "skipped", apply_result="Listing is no longer accepting applications.")
        return
    reason = experience_mismatch_reason(job.get("jd") or "")
    if reason or not degree_ok(job.get("jd") or ""):
        set_status(url, "skipped", apply_result=reason or "Requires a postgraduate degree")
        return
    if not supports_application(url, job.get("source") or "", job.get("company") or ""):
        set_status(url, "manual_link", apply_result="Unsupported application destination.")
        return
    resume_path, _ = make_resume(title, job.get("jd") or title,
                                 f'{job.get("company") or ""}_{title}')

    def before_submit():
        set_status(url, "submitting", resume_path=resume_path,
                   apply_result="Submission in progress")

    board = board_for(url)
    if board:
        if board not in contexts:
            contexts[board] = playwright.chromium.launch_persistent_context(
                profile_dir(board), headless=False)
        status, result = apply_board(contexts[board], board, job, profile,
                                     resume_path, before_submit)
    else:
        status, result = apply_ats(browser, job, profile, resume_path, before_submit)
    set_status(url, status, resume_path=resume_path, apply_result=result)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--job-url", action="append", required=True)
    args = parser.parse_args()
    with open("applicant.json", encoding="utf-8") as f:
        profile = json.load(f)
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
            claimed_jobs = []
            for job in jobs:
                claim = connect()
                claimed = claim.execute(
                    "UPDATE jobs SET status='processing' WHERE url=? AND status='approved'",
                    (job["url"],)).rowcount
                claim.commit()
                claim.close()
                if claimed:
                    claimed_jobs.append(job)
            for job in claimed_jobs:
                try:
                    apply(job, browser, p, contexts, profile)
                except Exception as e:
                    check = connect()
                    status = check.execute("SELECT status FROM jobs WHERE url=?",
                                           (job["url"],)).fetchone()[0]
                    check.close()
                    if status == "submitting":
                        set_status(job["url"], "needs_manual",
                                   apply_result="Submission outcome unknown. Check the site before retrying.")
                    else:
                        set_status(job["url"], "failed", apply_result=type(e).__name__ +
                                   ": check browser setup.")
        finally:
            for context in contexts.values():
                context.close()
            browser.close()
    export_tracker()


if __name__ == "__main__":
    main()
