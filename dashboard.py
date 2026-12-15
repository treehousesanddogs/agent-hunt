import subprocess, sys
import pandas as pd
import streamlit as st
import os
from db import connect, set_status
from tracker import export_tracker

st.set_page_config(page_title="Job approvals", layout="wide")
st.title("Job approvals")
db = connect()

waiting = pd.read_sql("""
    SELECT url, title, company, source,
           COALESCE(NULLIF(posted_at,''), substr(found_at,1,10)) AS posted, score, reason
    FROM jobs WHERE status='awaiting_approval' ORDER BY posted DESC, score DESC""", db)

tab1, tab2, tab3 = st.tabs(["To approve", "Applied / needs you", "Discovery coverage"])

with tab1:
    if waiting.empty:
        st.info("Nothing waiting. The agent adds new matches every hour.")
    else:
        waiting.insert(0, "Approve", False)
        edited = st.data_editor(
            waiting, hide_index=True,
            column_config={"Approve": st.column_config.CheckboxColumn("Select"),
                           "url": st.column_config.LinkColumn("Link", display_text="Open"),
                           "reason": st.column_config.TextColumn("Why it matches", width="large")},
            disabled=[c for c in waiting.columns if c != "Approve"])
        picked = edited[edited["Approve"]]["url"].tolist()
        c1, c2 = st.columns(2)
        if c1.button(f"Approve {len(picked)} and apply", type="primary", disabled=not picked):
            for u in picked:
                set_status(u, "approved")
            subprocess.Popen([sys.executable, "apply_agent.py"],
                             stdout=open("apply.log", "a"), stderr=subprocess.STDOUT,
                             creationflags=0x08000000 if os.name == "nt" else 0)
            st.success("Started. Approved Greenhouse and Lever applications may be submitted automatically. Other sites and any form with missing required details or a CAPTCHA will stop for your review.")
        if c2.button("Dismiss selected", disabled=not picked):
            for u in picked:
                set_status(u, "dismissed")
            export_tracker()
            st.rerun()

with tab2:
    done = pd.read_sql("""SELECT title, company, status, apply_result, resume_path, url FROM jobs
        WHERE status IN ('applied','approved','needs_manual','manual_link','failed')
        ORDER BY found_at DESC""", db)
    st.dataframe(done, hide_index=True)
    todo = done[done["status"].isin(["approved", "needs_manual", "manual_link"])]
    if (done["status"] == "approved").any():
        st.info("Approved jobs are still queued or awaiting follow-up. Select only jobs you have already submitted.")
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
