# Agent Hunt

A local job-search assistant. It gathers jobs from email alerts, publisher-provided feeds, and optional company career pages, filters and scores them against `resume.txt`, stores them in SQLite, and can submit applications through supported forms.

The search targets roles accepting 0–3 years of experience and a bachelor's degree, with no location filter. Roles requiring more than three years or an explicit mandatory postgraduate degree are skipped. Preferred qualifications do not trigger those exclusions. Listings without a clear experience statement remain eligible for resume-based scoring. Individual feeds may still cover specific countries.

## Discovery

`run_hourly.py` is the scheduled entry point. It polls public feeds in `job_sources.py` (Jobicy, Remotive, and Arbeitnow) no more often than every six hours, reads LinkedIn and Naukri alert emails when Gmail IMAP credentials are available, then checks optional URLs in `career_pages.txt`. Adzuna India is also supported when `ADZUNA_APP_ID` and `ADZUNA_APP_KEY` are configured. New employer names seen in feed results are recorded in `discovered_companies`; feed and company-page run history is recorded in `sources`. The dashboard's **Discovery coverage** tab displays both registries.

Public feed results retain their publisher's URL and source attribution. Feed access uses the providers' documented APIs and conservative polling intervals. A source error is recorded and does not stop other sources.

The career-page list remains an optional extension for company-specific searches. It is not required for feed discovery. `agent.py` is an older interactive prototype; the scheduled workflow is `run_hourly.py`.

## Run

Install the packages in `requirements.txt`, install the Playwright Chromium browser if using JavaScript career pages or the application helper, make sure Ollama is running with `qwen3:8b`, then run `python run_hourly.py`. Start the review dashboard with `streamlit run dashboard.py`.

Open the dashboard and expand **Resume and applicant setup**. Upload a searchable PDF, review the suggested contact details, and fill in any additional information you want used in applications. Saving creates local `applicant.json`, `resume.txt` and the uploaded PDF. The app creates `config.py` from `config_defaults.py` when missing. Keep these local files private. Uploaded PDFs are used for applications. Set up LinkedIn and Naukri in **Job board sign-in**, complete verification in the opened browser, and close it. Use **Scan for jobs now** after setup with Ollama running.

Optionally copy `career_pages.example.txt` to `career_pages.txt`. `.env.example` documents optional environment variable names; it contains no credentials and is not loaded automatically. Set Gmail variables only if you want email-alert import. Adzuna stays disabled unless both Adzuna variables are set. Email alert failures are logged and skipped.

The dashboard's **Automatically apply to new matching jobs** setting sends newly scored matches to the application worker when enabled. New installations default to off. You can also select individual jobs and press **Approve … and apply**. The worker handles LinkedIn Easy Apply, supported Naukri forms, and identifiable hosted application forms on Greenhouse, Lever, Ashby, SmartRecruiters, Workable, Workday, iCIMS, Jobvite and other recognized platforms. It can follow application links on employer career pages and supported feed listings. Unknown required answers, sign-in, CAPTCHA, unsupported layouts and uncertain results need review. Check **Applied / needs you** for outcomes. Previously approved jobs can be run explicitly from that tab.

The worker uses browser forms without employer API credentials. Multi-step forms are supported when their fields and navigation can be identified. In your private `applicant.json`, the optional `answers` object can map an exact screening question to your answer. Use the displayed question and exact option text for selections. Required consent checkboxes and questions without a supplied answer need review. Questions asking whether you are willing to relocate are answered Yes.

Listings explicitly identified as closed are skipped before application. The **Applied / needs you** tab includes clickable listing links and filters for submitted, not submitted, unconfirmed, queued, in-progress and failed results. Unconfirmed submissions require checking the employer site before retrying.

For LinkedIn and Naukri, use **Job board sign-in** in the dashboard to open a browser, sign in yourself, then close the browser window. The worker uses the resulting local browser profiles. Keep `.browser_profiles/` private because it contains session cookies. Fill in `applicant.json` with accurate answers, including notice period and CTC where applicable. The worker cannot use a session until setup is complete. Browser layouts can change, and some applications will need manual completion.

LinkedIn's [automated activity policy](https://www.linkedin.com/help/linkedin/answer/a1341543) prohibits third-party tools that automate activity and says accounts may be restricted. Naukri also offers its own [Neo auto apply agent](https://www.naukri.com/naukri360/neo-auto-apply-job-agent). Review the platform's terms before enabling automatic applications.

## Local files

- `jobs.db`: job records, source health, and discovered employers.
- `resume.txt`, `master_resume.json`, `applicant.json`: user profile data; keep private.
- `tracker.xlsx`: generated spreadsheet export.
- `logs/`: runtime logs.
- `diagnostics/`: saved browser diagnostics.

Generated logs, diagnostics, database files, spreadsheets, and profile files are excluded from version control by `.gitignore`.
