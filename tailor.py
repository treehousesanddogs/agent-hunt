import json, os, re, ollama
from docx import Document
from docx.shared import Pt, Inches

MODEL = "qwen3:8b"
_MODEL_AVAILABLE = True
MASTER = json.load(open("master_resume.json", encoding="utf-8"))
MASTER_TEXT = json.dumps(MASTER, ensure_ascii=False)
MASTER_NUMS = set(re.findall(r"\d+(?:\.\d+)?", MASTER_TEXT))
MASTER_WORDS = set(re.findall(r"[A-Za-z0-9+#]+", MASTER_TEXT))

SCHEMA = {"type": "object", "properties": {
    "summary": {"type": "string"},
    "skill_order": {"type": "array", "items": {"type": "string"}},
    "bullets": {"type": "array", "items": {"type": "object", "properties": {
        "id": {"type": "string"}, "text": {"type": "string"}}, "required": ["id", "text"]}}},
    "required": ["summary", "skill_order", "bullets"]}

def _nums(s):  return set(re.findall(r"\d+(?:\.\d+)?", s))
def _caps(s):  return set(re.findall(r"\b[A-Z][A-Za-z0-9+#]{2,}\b", s))

def _ask(title, jd):
    r = ollama.Client(timeout=45).chat(model=MODEL, format=SCHEMA,
        options={"temperature": 0, "num_ctx": 12000},
        messages=[
            {"role": "system", "content":
             "Tailor this resume to the job without inventing anything. Return: summary "
             "(two sentences max, using only facts in the resume); skill_order (skills copied "
             "exactly from the resume, most relevant to the job first); bullets (EVERY experience "
             "bullet id, most relevant first, text lightly reworded to mirror the job's wording). "
             "Keep every number and tool name exactly as in the original. Never add tools, "
             "metrics, employers or claims."},
            {"role": "user", "content": f"RESUME:\n{MASTER_TEXT}\n\nJOB: {title}\n{jd[:6000]}"}])
    return json.loads(r["message"]["content"])

def build(title, jd):
    global _MODEL_AVAILABLE
    out = json.loads(MASTER_TEXT)                       # deep copy of the master
    notes = []
    if not _MODEL_AVAILABLE:
        return out, ["model unavailable; used master resume"]
    try:
        t = _ask(title, jd)
    except Exception as e:
        _MODEL_AVAILABLE = False
        return out, [f"model failed ({e}); used master resume"]
    if _nums(t["summary"]) <= MASTER_NUMS and _caps(t["summary"]) <= MASTER_WORDS \
            and len(t["summary"]) < 400:
        out["summary"] = t["summary"]
    else:
        notes.append("summary rejected by fact-check")
    wanted = [s.lower() for s in t["skill_order"]]
    for items in out["skills"].values():
        items.sort(key=lambda s: wanted.index(s.lower()) if s.lower() in wanted else 999)
    orig = {b["id"]: b["text"] for b in MASTER["experience"][0]["bullets"]}
    order, texts = [], {}
    for b in t["bullets"]:
        if b["id"] in orig and b["id"] not in order:
            order.append(b["id"])
            ok = _nums(b["text"]) == _nums(orig[b["id"]]) and _caps(b["text"]) <= MASTER_WORDS
            texts[b["id"]] = b["text"] if ok else orig[b["id"]]
            if not ok:
                notes.append(f"bullet {b['id']} reworded text rejected")
    order += [i for i in orig if i not in order]
    out["experience"][0]["bullets"] = [{"id": i, "text": texts.get(i, orig[i])} for i in order]
    return out, notes

def render_docx(r, path):
    d = Document()
    for s in d.sections:
        s.left_margin = s.right_margin = Inches(0.7)
        s.top_margin = s.bottom_margin = Inches(0.6)
    d.styles["Normal"].font.name = "Calibri"
    d.styles["Normal"].font.size = Pt(10.5)
    def head(t):
        run = d.add_paragraph().add_run(t.upper()); run.bold = True; run.font.size = Pt(11)
    run = d.add_paragraph().add_run(r["name"]); run.bold = True; run.font.size = Pt(18)
    c = r["contact"]
    d.add_paragraph(" | ".join(x for x in [c["email"], c["phone"], c.get("linkedin", ""), c.get("github", "")] if x))
    head("Professional Summary"); d.add_paragraph(r["summary"])
    head("Skills")
    for cat, items in r["skills"].items():
        p = d.add_paragraph(); p.add_run(cat + ": ").bold = True; p.add_run(", ".join(items))
    head("Professional Experience")
    for e in r["experience"]:
        d.add_paragraph().add_run(e["title"]).bold = True
        d.add_paragraph(f'{e["org"]} | {e["dates"]}')
        for b in e["bullets"]:
            d.add_paragraph(b["text"], style="List Bullet")
    head("Projects")
    for pr in r["projects"]:
        p = d.add_paragraph(); p.add_run(pr["name"]).bold = True
        if pr["dates"]:
            p.add_run("   " + pr["dates"])
        for b in pr["bullets"]:
            d.add_paragraph(b, style="List Bullet")
    head("Education")
    for e in r["education"]:
        d.add_paragraph(f'{e["degree"]}, {e["school"]} | {e["year"]} | {e["note"]}')
    head("Leadership and Extracurricular Activities")
    for l in r["leadership"]:
        d.add_paragraph().add_run(l["name"]).bold = True
        for b in l["bullets"]:
            d.add_paragraph(b, style="List Bullet")
    d.save(path)

def make_resume(title, jd, label):
    os.makedirs("resumes", exist_ok=True)
    r, notes = build(title, jd)
    safe = re.sub(r"[^A-Za-z0-9]+", "_", label)[:60].strip("_")
    path = os.path.abspath(f"resumes/Ananya_Goel_{safe}.docx")
    render_docx(r, path)
    return path, notes
