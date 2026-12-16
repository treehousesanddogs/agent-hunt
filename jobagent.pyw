import os, sys, re, json, queue, socket, subprocess, threading, time, webbrowser, importlib.util
import tkinter as tk
from tkinter.scrolledtext import ScrolledText

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
MODEL = "qwen3:8b"
URL = "http://localhost:8501"
NOWIN = 0x08000000 if os.name == "nt" else 0          # hide console windows

_dir, _name = os.path.split(sys.executable)
PYEXE = os.path.join(_dir, "python.exe") if _name.lower() == "pythonw.exe" else sys.executable
PYW = os.path.join(_dir, "pythonw.exe") if os.name == "nt" else sys.executable
if not os.path.exists(PYW):
    PYW = PYEXE

PIP_NAMES = {"docx": "python-docx", "bs4": "beautifulsoup4"}
REQUIRED = ["ollama", "streamlit", "playwright", "docx", "openpyxl", "pandas", "bs4", "requests", "pypdf"]

STR = {"type": "string"}
def _arr(item): return {"type": "array", "items": item}
def _obj(props): return {"type": "object", "properties": props, "required": list(props)}
MASTER_SCHEMA = _obj({
    "name": STR,
    "contact": _obj({"email": STR, "phone": STR, "linkedin": STR, "github": STR}),
    "summary": STR,
    "skills": _arr(_obj({"category": STR, "items": _arr(STR)})),
    "experience": _arr(_obj({"title": STR, "org": STR, "dates": STR, "bullets": _arr(STR)})),
    "projects": _arr(_obj({"name": STR, "dates": STR, "bullets": _arr(STR)})),
    "education": _arr(_obj({"degree": STR, "school": STR, "year": STR, "note": STR})),
    "leadership": _arr(_obj({"name": STR, "bullets": _arr(STR)})),
})

def key(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())

def wait_port(port, timeout):
    end = time.time() + timeout
    while time.time() < end:
        try:
            with socket.create_connection(("localhost", port), timeout=1):
                return True
        except OSError:
            time.sleep(1)
    return False

# ---------------- setup steps ----------------
def ensure_ollama(log):
    import ollama
    def up():
        try:
            ollama.list()
            return True
        except Exception:
            return False
    if up():
        return True
    log("Starting Ollama...")
    try:
        subprocess.Popen(["ollama", "serve"], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, creationflags=NOWIN)
    except FileNotFoundError:
        log("Ollama is not installed. Install it from ollama.com, then launch again.")
        return False
    for _ in range(30):
        if up():
            return True
        time.sleep(1)
    log("Ollama did not start.")
    return False

def ensure_model(log):
    import ollama
    names = []
    for m in ollama.list()["models"]:
        try:
            names.append(m["model"])
        except Exception:
            names.append(m.get("name", ""))
    if any(n and n.startswith(MODEL) for n in names):
        return
    log(f"Downloading model {MODEL} (several GB, first launch only)...")
    last = -10
    for p in ollama.pull(MODEL, stream=True):
        get = (lambda k: p.get(k)) if isinstance(p, dict) else (lambda k: getattr(p, k, None))
        total, done = get("total"), get("completed")
        if total and done is not None:
            pct = int(100 * done / total)
            if pct >= last + 10:
                last = pct
                log(f"  model download {pct}%")
    log("Model ready.")

def build_master(log):
    import ollama
    text = open("resume.txt", encoding="utf-8").read()
    log("Building master_resume.json from resume.txt (about a minute)...")
    r = ollama.chat(
        model=MODEL, format=MASTER_SCHEMA, options={"temperature": 0, "num_ctx": 8192},
        messages=[
            {"role": "system", "content":
             "Extract this resume into the JSON schema. Copy every sentence, bullet and skill "
             "EXACTLY as written, word for word. Never paraphrase, summarise, add or invent "
             "anything. Leave a field as '' or [] if the resume does not contain it. linkedin and "
             "github must be full URLs, and only if a URL appears in the text. Keep each bullet "
             "as one string even if the text wraps over several lines."},
            {"role": "user", "content": text}])
    d = json.loads(r["message"]["content"])

    email = re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", text)
    phone = re.search(r"\+?\d[\d\s-]{8,}\d", text)
    first = next((l.strip() for l in text.splitlines() if l.strip()), "")
    name = d["name"] if key(d["name"]) == key(first) else first.title()
    c = d["contact"]
    contact = {"email": email.group(0) if email else "",
               "phone": phone.group(0).strip() if phone else "",
               "linkedin": c["linkedin"] if "linkedin.com" in c["linkedin"].lower() else "",
               "github": c["github"] if "github.com" in c["github"].lower() else ""}

    n, experience = 0, []
    for e in d["experience"]:
        bl = []
        for b in e["bullets"]:
            n += 1
            bl.append({"id": f"e{n}", "text": b})
        experience.append({**e, "bullets": bl})

    master = {"name": name, "contact": contact, "summary": d["summary"],
              "skills": {s["category"]: s["items"] for s in d["skills"]},
              "experience": experience, "projects": d["projects"],
              "education": d["education"], "leadership": d["leadership"]}

    # fact-check: every extracted line must exist in resume.txt (ignoring spacing/punctuation)
    src, suspect = key(text), []
    def chk(s):
        if s and key(s) not in src:
            suspect.append(s[:80])
    chk(d["summary"])
    for s in d["skills"]:
        for it in s["items"]:
            chk(it)
    for grp in (d["experience"], d["projects"], d["leadership"]):
        for g in grp:
            for b in g["bullets"]:
                chk(b)
    json.dump(master, open("master_resume.json", "w", encoding="utf-8"),
              indent=2, ensure_ascii=False)
    log("master_resume.json created.")
    if suspect:
        log("CHECK these lines in master_resume.json, they were not found word for word in resume.txt:")
        for s in suspect:
            log("  - " + s)
    else:
        log("Fact-check passed: every line matches resume.txt.")
    if not (contact["linkedin"] and contact["github"]):
        log("Tip: add your LinkedIn and GitHub URLs in master_resume.json (contact section).")

def build_applicant(log):
    m = json.load(open("master_resume.json", encoding="utf-8"))
    parts = m["name"].split()
    exp = m["experience"][0] if m["experience"] else {}
    data = {"first_name": parts[0] if parts else "", "last_name": " ".join(parts[1:]),
            "full_name": m["name"], "email": m["contact"]["email"], "phone": m["contact"]["phone"],
            "linkedin": m["contact"]["linkedin"], "github": m["contact"]["github"], "city": "",
            "current_company": exp.get("org", ""),
            "current_title": re.sub(r"\s*\(.*?\)", "", exp.get("title", "")),
            "years_experience": "", "notice_period": "", "current_ctc": "", "expected_ctc": ""}
    json.dump(data, open("applicant.json", "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    log("applicant.json created. Fill in the blank values (notice period, expected CTC, ...).")
    if hasattr(os, "startfile"):
        os.startfile("applicant.json")

def ensure_career_pages(log):
    open("career_pages.txt", "w", encoding="utf-8").write(
        "# One careers-page URL per line. Lines starting with # are ignored.\n"
        "# Example: https://company.com/careers\n")
    log("career_pages.txt created. Add the careers URLs you want watched, then save it.")
    if hasattr(os, "startfile"):
        os.startfile("career_pages.txt")

def ensure_schedule(log):
    script = os.path.join(HERE, "run_hourly.py")
    if os.name != "nt":
        log(f"Not Windows. Add this cron line:  0 */6 * * * cd {HERE} && python3 run_hourly.py")
        return
    esc = lambda s: s.replace("'", "''")
    ps = (f"$a = New-ScheduledTaskAction -Execute '{esc(PYW)}' -Argument '\"{esc(script)}\"' "
          f"-WorkingDirectory '{esc(HERE)}'; "
          "$t = New-ScheduledTaskTrigger -Once -At (Get-Date).AddHours(6) "
          "-RepetitionInterval (New-TimeSpan -Hours 6); "
          "$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
          "-StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 2); "
          "Register-ScheduledTask -TaskName 'JobAgentHourly' -Action $a -Trigger $t "
          "-Settings $s -Force | Out-Null")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                       capture_output=True, text=True, creationflags=NOWIN)
    if r.returncode == 0:
        log("Six-hour scan scheduled or updated (task name: JobAgentHourly).")
    else:
        log("Could not schedule the hourly scan automatically: " + r.stderr.strip()[:300])

# ---------------- window ----------------
class App:
    def __init__(self):
        self.q, self.dash, self.scanning = queue.Queue(), None, False
        self.root = tk.Tk()
        self.root.title("Job Agent")
        self.root.geometry("700x460")
        bar = tk.Frame(self.root)
        bar.pack(fill="x", padx=8, pady=8)
        self.b_dash = tk.Button(bar, text="Open dashboard", width=16, state="disabled",
                                command=lambda: webbrowser.open(URL))
        self.b_scan = tk.Button(bar, text="Scan jobs now", width=16, state="disabled", command=self.scan)
        self.b_xls = tk.Button(bar, text="Open Excel tracker", width=18, command=self.open_xlsx)
        self.b_quit = tk.Button(bar, text="Quit", width=8, command=self.quit)
        for b in (self.b_dash, self.b_scan, self.b_xls, self.b_quit):
            b.pack(side="left", padx=4)
        self.box = ScrolledText(self.root, state="disabled", wrap="word")
        self.box.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        self.root.after(200, self.poll)
        threading.Thread(target=self.setup, daemon=True).start()

    def log(self, msg):
        self.q.put(msg)

    def poll(self):
        while not self.q.empty():
            item = self.q.get()
            if item == "__ready__":
                self.b_dash.config(state="normal")
                self.b_scan.config(state="normal")
            else:
                self.box.config(state="normal")
                self.box.insert("end", item + "\n")
                self.box.see("end")
                self.box.config(state="disabled")
        self.root.after(200, self.poll)

    def setup(self):
        try:
            self._setup()
        except Exception:
            import traceback
            self.log("Setup failed:\n" + traceback.format_exc())

    def _setup(self):
        missing = [m for m in REQUIRED if importlib.util.find_spec(m) is None]
        if missing:
            pkgs = " ".join(PIP_NAMES.get(m, m) for m in missing)
            self.log("Missing packages. Run this once in a terminal, then launch again:")
            self.log(f"  python -m pip install {pkgs}")
            return
        if not os.path.exists("resume.txt"):
            from onboarding import ensure_config
            ensure_config()
            self.open_dashboard()
            self.log("Upload your PDF and complete applicant setup in the dashboard. "
                     "Then set up board sign-ins and use Scan for jobs now.")
            return
        if not (os.environ.get("GMAIL_ADDRESS") and os.environ.get("GMAIL_APP_PASSWORD")):
            self.log("Note: GMAIL_ADDRESS / GMAIL_APP_PASSWORD are not set, so LinkedIn and Naukri alert emails will be skipped.")
        if not ensure_ollama(self.log):
            return
        ensure_model(self.log)
        if not os.path.exists("master_resume.json") and not os.path.exists("resume_uploaded.pdf"):
            build_master(self.log)
        if not os.path.exists("applicant.json"):
            build_applicant(self.log)
        if not os.path.exists("career_pages.txt"):
            ensure_career_pages(self.log)
        ensure_schedule(self.log)

        if not self.open_dashboard():
            return
        self.log("__ready__")
        self.scan()

    def open_dashboard(self):
        if wait_port(8501, 1):
            self.log("Dashboard already running.")
        else:
            self.log("Starting dashboard...")
            os.makedirs("logs", exist_ok=True)
            f = open(os.path.join("logs", "dashboard.log"), "w")
            self.dash = subprocess.Popen(
                [PYEXE, "-m", "streamlit", "run", "dashboard.py", "--server.port", "8501",
                 "--server.headless", "true", "--browser.gatherUsageStats", "false"],
                stdout=f, stderr=f, cwd=HERE, creationflags=NOWIN)
            if not wait_port(8501, 40):
                self.log("Dashboard did not start. See logs/dashboard.log.")
                return False
        webbrowser.open(URL)
        self.log("Dashboard is open in your browser.")
        return True

    def scan(self):
        if self.scanning:
            self.log("A scan is already running.")
            return
        self.scanning = True
        def work():
            self.log("Scan started (can take several minutes; details in logs/run.log)...")
            os.makedirs("logs", exist_ok=True)
            with open(os.path.join("logs", "run_console.log"), "a") as f:
                subprocess.run([PYEXE, "run_hourly.py"], stdout=f, stderr=f,
                               cwd=HERE, creationflags=NOWIN)
            self.log("Scan finished. Refresh the dashboard page (F5) to see new jobs.")
            self.scanning = False
        threading.Thread(target=work, daemon=True).start()

    def open_xlsx(self):
        if os.path.exists("tracker.xlsx"):
            os.startfile("tracker.xlsx") if hasattr(os, "startfile") else webbrowser.open("tracker.xlsx")
        else:
            self.log("tracker.xlsx does not exist yet. It appears after the first scan.")

    def quit(self):
        if self.dash and self.dash.poll() is None:
            self.dash.terminate()
        self.root.destroy()

if __name__ == "__main__":
    App().root.mainloop()
