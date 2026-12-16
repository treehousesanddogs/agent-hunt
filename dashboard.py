import subprocess, sys
import pandas as pd
import streamlit as st
import os
from onboarding import ensure_config, render_setup
ensure_config()
from db import connect, set_status, auto_apply_enabled, set_auto_apply, application_outcome
from board_apply import supports_application
from tracker import export_tracker

st.set_page_config(page_title="Job approvals", layout="wide")
st.title("Job approvals")
render_setup(st)
db = connect()

if os.path.exists("resume.txt") and os.path.exists("applicant.json"):
    if st.button("Scan for jobs now"):
        process = st.session_state.get("scan_process")
        if process is None or process.poll() is not None:
            os.makedirs("logs", exist_ok=True)
            with open("logs/run_console.log", "a", encoding="utf-8") as log:
                st.session_state["scan_process"] = subprocess.Popen(
                    [sys.executable, "run_hourly.py"], stdout=log, stderr=subprocess.STDOUT,
                    creationflags=0x08000000 if os.name == "nt" else 0)
            st.info("Scan started. Refresh the page to see new listings.")
        else:
            st.info("A scan is already running.")

enabled = auto_apply_enabled()
choice = st.checkbox("Automatically apply to new matching jobs", value=enabled)
if choice != enabled:
    set_auto_apply(choice)
st.caption("Automatic applications use your saved profile and board sessions. "
           "Unsupported forms and missing answers require review.")

def start_worker(urls):
    args = [sys.executable, "apply_agent.py"]
    for url in urls:
        args.extend(["--job-url", url])
    with open("apply.log", "a", encoding="utf-8") as log:
        subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT,
                         creationflags=0x08000000 if os.name == "nt" else 0)


with st.expander("Job board sign-in"):
    st.write("Sign in once in the opened browser, then close it before applying.")
    for board, label in (("linkedin", "LinkedIn"), ("naukri", "Naukri")):
        if st.button(f"Set up {label} sign-in", key=f"login_{board}"):
            subprocess.Popen([sys.executable, "browser_login.py", board],
                             creationflags=0x08000000 if os.name == "nt" else 0)
            st.info("Complete sign-in in the browser and close its window.")

waiting = pd.read_sql("""
    SELECT url, title, company, source,
           COALESCE(NULLIF(posted_at,''), substr(found_at,1,10)) AS posted, score, reason
    FROM jobs WHERE status='awaiting_approval' ORDER BY posted DESC, score DESC""", db)

tab1, tab2, tab3 = st.tabs(["To approve", "Applied / needs you", "Discovery coverage"])

with tab1:
    if waiting.empty:
        st.info("Nothing waiting. The agent adds new matches every hour.")
    else:
        st.dataframe(waiting, hide_index=True, column_config={
            "url": st.column_config.LinkColumn("Link", display_text="Open"),
            "reason": st.column_config.TextColumn("Why it matches", width="large")})
        urls = waiting["url"].tolist()
        st.session_state["approval_selection"] = [
            u for u in st.session_state.get("approval_selection", []) if u in urls]
        def select_all():
            st.session_state["approval_selection"] = urls.copy()
        def clear_selection():
            st.session_state["approval_selection"] = []
        a, b = st.columns(2)
        a.button("Select all", on_click=select_all)
        b.button("Clear selection", on_click=clear_selection)
        names = dict(zip(waiting["url"], waiting["title"].fillna("") + " — " +
                         waiting["company"].fillna("")))
        picked = st.multiselect("Select listings", urls, key="approval_selection",
                                format_func=lambda u: names[u] + " · " + u)
        c1, c2 = st.columns(2)
        if c1.button(f"Approve {len(picked)} and apply", type="primary", disabled=not picked):
            for u in picked:
                set_status(u, "approved")
            start_worker(picked)
            st.success("Application worker started. Check Applied / needs you for results.")
        if c2.button("Dismiss selected", disabled=not picked):
            for u in picked:
                set_status(u, "dismissed")
            export_tracker()
            st.rerun()

with tab2:
    done = pd.read_sql("""SELECT title, company, source, status, apply_result, resume_path, url FROM jobs
        WHERE status IN ('applied','approved','processing','submitting','needs_manual','manual_link','external_posting','failed')
           OR (status='skipped' AND coalesce(apply_result,'') <> '')
        ORDER BY found_at DESC""", db)
    done["outcome"] = [application_outcome(s, r) for s, r in
                       zip(done["status"], done["apply_result"].fillna(""))]
    outcomes = ["Submitted", "Not submitted", "External posting", "Unconfirmed", "Queued", "In progress", "Failed / review"]
    selected_outcomes = st.multiselect("Filter by outcome", outcomes, default=outcomes)
    st.dataframe(done[done["outcome"].isin(selected_outcomes)], hide_index=True,
                 column_order=["title", "company", "outcome", "apply_result", "url", "status", "resume_path"],
                 column_config={"url": st.column_config.LinkColumn("Listing", display_text="Open listing"),
                                "outcome": st.column_config.TextColumn("Outcome"),
                                "apply_result": st.column_config.TextColumn("Result", width="large")})
    st.caption("Submitted means confirmation was recorded. Unconfirmed entries need a check on the employer site before retrying.")
    todo = done[done["status"].isin(["approved", "needs_manual", "manual_link", "external_posting"])]
    supported = done.apply(lambda r: supports_application(
        r["url"], r["source"] or "", r["company"] or ""), axis=1) if not done.empty else pd.Series([], dtype=bool)
    retryable = (done["status"] == "approved") | ((done["status"] == "manual_link") & supported) | (
        (done["status"] == "needs_manual") &
        done["apply_result"].fillna("").str.contains("sign-in required|Unanswered required fields", case=False))
    if retryable.any():
        pending = done[retryable]
        st.caption("Check that you have not already applied before retrying a listing.")
        retry = st.multiselect("Select approved jobs to run", pending["url"].tolist(),
                               format_func=lambda u: pending[pending["url"] == u]["title"].iloc[0])
        if st.button("Run selected approved jobs", disabled=not retry):
            for url in retry:
                set_status(url, "approved")
            start_worker(retry)
            st.success("Application worker started.")
    mark = st.multiselect("Mark as applied (jobs you already submitted)",
                          todo["url"].tolist(),
                          format_func=lambda u: (
                              f'{todo[todo["url"] == u]["title"].iloc[0]} — '
                              f'{todo[todo["url"] == u]["company"].iloc[0] or "Unknown company"}'))
    if st.button("Mark applied", disabled=not mark):
        for u in mark:
            set_status(u, "applied", apply_result="Applied manually")
        export_tracker()
        st.rerun()

with tab3:
    sources = pd.read_sql("""SELECT name, kind, url, checked_at, succeeded_at,
        jobs_found, last_error FROM sources ORDER BY name""", db)
    companies = pd.read_sql("""SELECT name, source, first_seen, last_seen,
        jobs_found, sample_job_url FROM discovered_companies
        ORDER BY last_seen DESC, jobs_found DESC""", db)
    st.subheader("Sources checked")
    if sources.empty:
        st.info("Coverage data appears after the next scheduled search.")
    else:
        st.dataframe(sources, hide_index=True, column_config={
            "url": st.column_config.LinkColumn("Source", display_text="Open"),
            "last_error": st.column_config.TextColumn("Last error", width="large")})
    st.subheader("Companies found in matching feeds")
    if companies.empty:
        st.info("Companies are added automatically when public feeds return relevant jobs.")
    else:
        st.dataframe(companies, hide_index=True, column_config={
            "sample_job_url": st.column_config.LinkColumn("Example job", display_text="Open")})
