import ollama, json
from onboarding import ensure_config
ensure_config()
from config import title_ok, years_ok, degree_ok, location_ok
from alert_reader import fetch_alert_jobs
from browsetools import save_match

RESUME = open("resume.txt", encoding="utf-8").read()
SCHEMA = {"type": "object",
          "properties": {"score": {"type": "integer"}, "reason": {"type": "string"}},
          "required": ["score", "reason"]}

def score(job):
    r = ollama.chat(
        model="qwen3:8b",
        messages=[{"role": "system", "content":
                   "Score 0-100 how well this job fits the resume. Judge only from the "
                   "title, company and snippet given; be conservative when details are missing."},
                  {"role": "user", "content":
                   f"RESUME:\n{RESUME}\n\nJOB:\n{job['title']}\n{job['context']}"}],
        format=SCHEMA, options={"temperature": 0, "num_ctx": 8192})
    return json.loads(r["message"]["content"])

for job in fetch_alert_jobs(days=1):
    if (not title_ok(job["title"]) or not years_ok(job["context"]) or
            not degree_ok(job["context"]) or not location_ok(job["context"])):
        continue
    s = score(job)
    if s["score"] >= 70:
        save_match(job["url"], job["title"], s["score"], s["reason"])
