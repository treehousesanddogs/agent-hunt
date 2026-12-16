# Agent Hunt

A local job-search assistant. It gathers jobs from email alerts, publisher-provided feeds, and optional company career pages, filters and scores them against `resume.txt`, stores them in SQLite, and can submit applications through supported forms.

The search targets roles accepting 0–3 years of experience and a bachelor's degree, with no location filter. Roles requiring more than three years or an explicit mandatory postgraduate degree are skipped. Preferred qualifications do not trigger those exclusions. Listings without a clear experience statement remain eligible for resume-based scoring. Individual feeds may still cover specific countries.

## Discovery

`run_hourly.py` is the scheduled entry point. It polls public feeds in `job_sources.py` (Jobicy, Remotive, and Arbeitnow) no more often than every six hours, reads LinkedIn and Naukri alert emails when Gmail IMAP credentials are available, then checks optional URLs in `career_pages.txt`. Adzuna India is also supported when `ADZUNA_APP_ID` and `ADZUNA_APP_KEY` are configured. New employer names seen in feed results are recorded in `discovered_companies`; feed and company-page run history is recorded in `sources`. The dashboard's **Discovery coverage** tab displays both registries.

Public feed results retain their publisher's URL and source attribution. Feed access uses the providers' documented APIs and conservative polling intervals. A source error is recorded and does not stop other sources.

The career-page list remains an optional extension for company-specific searches. It is not required for feed discovery. `agent.py` is an older interactive prototype; the scheduled workflow is `run_hourly.py`.

## Run

For a fresh checkout, run these commands from the project folder in PowerShell.

```powershell
python -m pip install -r requirements.txt
python -m playwright install chromium
ollama pull qwen3:8b
python -m streamlit run dashboard.py
```

Start Ollama before scanning. If the model is already installed, skip the pull. Open the local dashboard URL printed by Streamlit. Restart Streamlit after updating the source.

After completing setup, use **Scan for jobs now** or run `python run_hourly.py` from the project folder.

Open the dashboard and expand **Resume and applicant setup**. Upload a searchable PDF, review the suggested contact details, and fill in any additional information you want used in applications. Saving creates local `applicant.json`, `resume.txt` and the uploaded PDF. The app creates `config.py` from `config_defaults.py` when missing. Keep these local files private. Uploaded PDFs are used for applications. Set up LinkedIn and Naukri in **Job board sign-in**, complete verification in the opened browser, and close it. Use **Scan for jobs now** after setup with Ollama running.

Optionally copy `career_pages.example.txt` to `career_pages.txt`. `.env.example` documents optional environment variable names; it contains no credentials and is not loaded automatically. Set Gmail variables only if you want email-alert import. Adzuna stays disabled unless both Adzuna variables are set. Email alert failures are logged and skipped.

## Applications

1. In **To approve**, select individual listings or use **Select all** and **Clear selection**. Choose **Approve … and apply** to start the worker.
2. In **Applied / needs you**, open the listing link and filter by outcome. **Submitted** means confirmation was detected. **Unconfirmed** means the site may have received the application. Check the employer account before retrying.
3. **External posting** means the worker could not complete the employer-site flow. Open the listing and complete any required sign-in, verification or missing answers. The worker can follow supported external forms and fill saved applicant information.

The automatic-application setting is off by default. The uploaded PDF is used for applications. Scanned image-only PDFs need a searchable version. The setup form saves applicant details locally when you select **Save resume and applicant details**.

The dashboard's **Automatically apply to new matching jobs** setting sends newly scored matches to the application worker when enabled. New installations default to off. You can also select individual jobs and press **Approve … and apply**. The worker handles LinkedIn Easy Apply, supported Naukri forms, and identifiable hosted application forms on Greenhouse, Lever, Ashby, SmartRecruiters, Workable, Workday, iCIMS, Jobvite and other recognized platforms. It can follow application links on employer career pages and supported feed listings. Unknown required answers, sign-in, CAPTCHA, unsupported layouts and uncertain results need review. Check **Applied / needs you** for outcomes. Previously approved jobs can be run explicitly from that tab.

The worker uses browser forms without employer API credentials. Multi-step forms are supported when their fields and navigation can be identified. In your private `applicant.json`, the optional `answers` object can map an exact screening question to your answer. Use the displayed question and exact option text for selections. Required consent checkboxes and questions without a supplied answer need review. Questions asking whether you are willing to relocate are answered Yes.

Listings explicitly identified as closed are skipped before application. The **Applied / needs you** tab includes clickable listing links and filters for submitted, not submitted, unconfirmed, queued, in-progress and failed results. Unconfirmed submissions require checking the employer site before retrying.

The worker uses the local browser sessions created during sign-in. Review applicant details such as notice period and CTC before applying. Browser layouts can change, and some applications will need manual completion.

LinkedIn's [automated activity policy](https://www.linkedin.com/help/linkedin/answer/a1341543) prohibits third-party tools that automate activity and says accounts may be restricted. Naukri also offers its own [Neo auto apply agent](https://www.naukri.com/naukri360/neo-auto-apply-job-agent). Review the platform's terms before enabling automatic applications.

## Local files

- `jobs.db`: job records, source health, and discovered employers.
- `resume_uploaded.pdf`, `resume.txt`, `master_resume.json`, `applicant.json`: user profile data; keep private.
- `config.py`: generated local configuration. Versioned defaults live in `config_defaults.py`.
- `.browser_profiles/`: private browser sessions containing login cookies.
- `tracker.xlsx`: generated spreadsheet export.
- `logs/`: runtime logs.
- `diagnostics/`: saved browser diagnostics.

Generated logs, diagnostics, database files, spreadsheets, and profile files are excluded from version control by `.gitignore`.
