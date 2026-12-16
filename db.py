import sqlite3

NEW_COLUMNS = {"company": "TEXT", "location": "TEXT", "source": "TEXT", "posted_at": "TEXT",
               "jd": "TEXT", "resume_path": "TEXT", "apply_result": "TEXT", "notes": "TEXT"}

def connect():
    db = sqlite3.connect("jobs.db")
    db.execute("""CREATE TABLE IF NOT EXISTS jobs(
        url TEXT PRIMARY KEY, title TEXT, score INT, reason TEXT, status TEXT, found_at TEXT)""")
    have = {r[1] for r in db.execute("PRAGMA table_info(jobs)")}
    for col, typ in NEW_COLUMNS.items():
        if col not in have:
            db.execute(f"ALTER TABLE jobs ADD COLUMN {col} {typ}")
    db.execute("""CREATE TABLE IF NOT EXISTS sources(
        name TEXT PRIMARY KEY, kind TEXT NOT NULL, url TEXT NOT NULL,
        checked_at TEXT, succeeded_at TEXT, jobs_found INTEGER DEFAULT 0,
        last_error TEXT DEFAULT '')""")
    db.execute("""CREATE TABLE IF NOT EXISTS discovered_companies(
        name TEXT PRIMARY KEY, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL,
        source TEXT NOT NULL, jobs_found INTEGER DEFAULT 0,
        sample_job_url TEXT DEFAULT '')""")
    db.execute("""CREATE TABLE IF NOT EXISTS settings(
        key TEXT PRIMARY KEY, value TEXT NOT NULL)""")
    db.commit()
    return db

def record_source(name, kind, url, jobs_found=0, error=""):
    db = connect()
    db.execute("""INSERT INTO sources(name,kind,url,checked_at,succeeded_at,jobs_found,last_error)
        VALUES(?,?,?,datetime('now','localtime'),
               CASE WHEN ?='' THEN datetime('now','localtime') ELSE NULL END,?,?)
        ON CONFLICT(name) DO UPDATE SET kind=excluded.kind,url=excluded.url,
        checked_at=excluded.checked_at,
        succeeded_at=CASE WHEN excluded.last_error='' THEN excluded.checked_at
                          ELSE sources.succeeded_at END,
        jobs_found=excluded.jobs_found,last_error=excluded.last_error""",
        (name, kind, url, error, jobs_found, error))
    db.commit()
    db.close()

def source_due(name, hours):
    db = connect()
    row = db.execute("""SELECT checked_at FROM sources WHERE name=? AND
        checked_at >= datetime('now','localtime', ?)""", (name, f"-{int(hours)} hours")).fetchone()
    db.close()
    return row is None

def discover_company(name, source, url):
    name = (name or "").strip()
    if not name:
        return
    db = connect()
    db.execute("""INSERT INTO discovered_companies
        (name,first_seen,last_seen,source,jobs_found,sample_job_url)
        VALUES(?,datetime('now','localtime'),datetime('now','localtime'),?,1,?)
        ON CONFLICT(name) DO UPDATE SET last_seen=excluded.last_seen,
        jobs_found=discovered_companies.jobs_found+1,sample_job_url=excluded.sample_job_url""",
        (name, source, url))
    db.commit()
    db.close()

def seen(url):
    db = connect()
    row = db.execute("SELECT 1 FROM jobs WHERE url=?", (url,)).fetchone()
    db.close()
    return row is not None

def add_job(url, title, score, reason, status, company="", location="",
            source="", posted_at="", jd=""):
    db = connect()
    inserted = db.execute("""INSERT OR IGNORE INTO jobs
        (url,title,score,reason,status,found_at,company,location,source,posted_at,jd)
        VALUES(?,?,?,?,?,datetime('now','localtime'),?,?,?,?,?)""",
        (url, title, score, reason, status, company, location, source, posted_at, jd)).rowcount
    db.commit()
    db.close()
    return bool(inserted)

def auto_apply_enabled():
    db = connect()
    row = db.execute("SELECT value FROM settings WHERE key='auto_apply'").fetchone()
    db.close()
    return bool(row and row[0] == "1")

def set_auto_apply(enabled):
    db = connect()
    db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('auto_apply',?)",
               ("1" if enabled else "0",))
    db.commit()
    db.close()

def set_status(url, status, **fields):
    db = connect()
    cols = ", ".join(f"{k}=?" for k in ["status"] + list(fields))
    db.execute(f"UPDATE jobs SET {cols} WHERE url=?", (status, *fields.values(), url))
    db.commit()
    db.close()

def application_outcome(status, result=""):
    detail = (result or "").lower()
    if status == "external_posting":
        return "External posting"
    if status == "applied":
        return "Submitted"
    if status == "submitting":
        return "Unconfirmed"
    if status == "needs_manual" and any(s in detail for s in (
            "submission attempted", "submission outcome unknown", "clicked submit",
            "check naukri for submission", "no confirmation")):
        return "Unconfirmed"
    if status == "approved":
        return "Queued"
    if status == "processing":
        return "In progress"
    if status == "failed":
        return "Failed / review"
    return "Not submitted"
