import re

TARGET_TITLES = [
    "analytics", "analyst", "data", "scientist", "machine learning", "ml engineer",
    "business intelligence",
    "test engineer", "test automation", "validation", "vehicle test", "telematics",
    "emission", "calibration", "reliability engineer", "product development",
    "six sigma", "process excellence", "operational excellence",
]

BOOST_SKILLS = [
    "python", "sql", "excel", "power query", "pandas", "scikit-learn", "tensorflow",
    "random forest", "streamlit", "power bi", "tableau", "six sigma", "dmaic",
    "telematics", "predictive", "dashboard", "automation", "vehicle", "emission",
]

# roles above your level
EXCLUDE_TITLES = ["senior", "sr", "principal", "director", "vp", "head", "lead",
                  "general manager", "staff", "architect"]

MIN_CANDIDATE_YEARS = 2
MAX_CANDIDATE_YEARS = 3
MAX_MIN_YEARS = MAX_CANDIDATE_YEARS
CANDIDATE_DEGREE = "bachelor's degree"

_YEARS_RE = re.compile(
    r"(?P<minimum>\d+)\s*(?:(?:-|–|to)\s*(?P<maximum>\d+)|\+|plus)?\s*(?:years?|yrs?)\b",
    re.I,
)
_ADVANCED_DEGREE_RE = re.compile(
    r"\b(?:master(?:'s|’s)?|postgraduate|ph\.?d\.?|doctorate|doctoral degree)\b", re.I
)
_REQUIRED_RE = re.compile(
    r"\b(?:required|required qualification|must have|must hold|mandatory|minimum requirement|essential)\b",
    re.I,
)
_PREFERRED_RE = re.compile(r"\b(?:preferred|desired|nice to have|a plus|bonus)\b", re.I)

def experience_ok(text):
    """Keep roles whose stated experience band can fit the candidate's 2–3 years."""
    return experience_mismatch_reason(text) is None

def experience_mismatch_reason(text):
    value = text or ""
    for match in _YEARS_RE.finditer(value):
        start, end = match.span()
        nearby = value[max(0, start - 55):min(len(value), end + 65)]
        if not re.search(r"\b(?:experience|experienced|work|professional|industry)\b", nearby, re.I):
            continue
        if int(match.group("minimum")) > MAX_CANDIDATE_YEARS:
            return f"Requires more than {MAX_CANDIDATE_YEARS} years of experience"
        maximum = match.group("maximum")
        if maximum and int(maximum) < MIN_CANDIDATE_YEARS:
            return f"Targets roles below {MIN_CANDIDATE_YEARS} years of experience"
    return None

def degree_ok(text):
    """Reject an explicitly mandatory postgraduate degree; preferred degrees remain eligible."""
    value = (text or "").replace("\u2019", "'")
    for match in _ADVANCED_DEGREE_RE.finditer(value):
        start, end = match.span()
        sentence_start = max(value.rfind(mark, 0, start) for mark in ".;\n") + 1
        stops = [pos for mark in ".;\n" if (pos := value.find(mark, end)) >= 0]
        sentence_end = min(stops) if stops else min(len(value), end + 180)
        sentence = value[sentence_start:sentence_end]
        if not _REQUIRED_RE.search(sentence) or _PREFERRED_RE.search(sentence):
            continue
        if re.search(r"\bbachelor(?:'s)?\b.{0,35}\b(?:or|equivalent)\b", sentence, re.I):
            continue
        return False
    return True

def title_ok(title):
    t = title.lower()
    wanted = any(k in t for k in TARGET_TITLES)
    blocked = any(re.search(rf"\b{re.escape(x)}\b", t) for x in EXCLUDE_TITLES)
    return wanted and not blocked

def years_ok(text):
    return experience_ok(text)

SEARCH_TERMS = [
    "analytics", "data analyst", "data scientist", "business analyst",
    "machine learning", "test engineer", "validation engineer", "telematics",
]

# Keep only jobs whose posting mentions one of these. Empty list = no location filter.
# Big companies list jobs worldwide, so fill this in, e.g. ["india", "chennai", "pune", "gurgaon"]
LOCATIONS = ["India", "Chennai", "Pune", "Bangalore", "Bengaluru", "Gurgaon",
             "Gurugram", "Hyderabad", "Noida", "Mumbai"]

def location_ok(text):
    value = text.lower()
    if not LOCATIONS:
        return True
    if any(term in value for term in ("worldwide", "anywhere")):
        return True
    return any(l.lower() in value for l in LOCATIONS)
