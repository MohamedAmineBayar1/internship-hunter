"""Cheap rule-based filters, run before the (paid) AI scoring.

Rules only reject what is *clearly* wrong. Anything uncertain is kept
and left for the AI to judge.
"""
import re

INTERN_WORDS = re.compile(
    r"\b(intern|interns|internship|trainee|stage|stagiaire|alternance|praktikum|praktikant|"
    r"werkstudent|stagiair|afstudeer\w*|tirocinio|pr[aá]cticas|becario|"
    r"master'?s? thesis|masterarbeit|end[- ]of[- ]studies|pfe|research intern)\b",
    re.I,
)

ML_WORDS = re.compile(
    r"(machine learning|deep learning|\bml\b|\bai\b|artificial intelligence|intelligence artificielle|"
    r"k[üu]nstliche intelligenz|\bnlp\b|natural language|computer vision|\bllm|generative|"
    r"reinforcement learning|data scien|neural|pytorch|tensorflow|\bmlops\b|vision par ordinateur|"
    r"apprentissage automatique|speech recognition|recommender|\bki\b|\bia\b)",
    re.I,
)

NUM_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
             "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "un": 1, "deux": 2, "trois": 3,
             "quatre": 4, "cinq": 5, "sept": 7, "huit": 8, "neuf": 9, "dix": 10, "douze": 12,
             "sechs": 6, "zwölf": 12, "seis": 6, "sei": 6, "zes": 6}
NUM = r"(\d{1,2}|" + "|".join(NUM_WORDS) + r")"
MONTH_UNIT = r"(months?|mois|monate?n?|monaten|meses|mesi|maanden)"
WEEK_UNIT = r"(weeks?|semaines?|wochen)"

DURATION_RE = re.compile(rf"\b{NUM}(?:\s*(?:-|–|to|à|a|bis)\s*{NUM})?[\s-]*{MONTH_UNIT}\b", re.I)
WEEKS_RE = re.compile(rf"\b{NUM}(?:\s*(?:-|–|to|à|bis)\s*{NUM})?[\s-]*{WEEK_UNIT}\b", re.I)

MONTHS = {
    1: r"january|janvier|januar|enero|gennaio|jan\b",
    2: r"february|février|fevrier|februar|febrero|febbraio|feb\b",
    3: r"march|mars|märz|maerz|marzo|maart",
    4: r"april|avril|abril|aprile",
    5: r"may|mai|mayo|maggio|mei",
    6: r"june|juin|juni|junio|giugno",
    7: r"july|juillet|juli|julio|luglio",
    8: r"august|août|aout|agosto|augustus",
    9: r"september|septembre|septiembre|settembre",
    10: r"october|octobre|oktober|octubre|ottobre",
    11: r"november|novembre|noviembre",
    12: r"december|décembre|decembre|dezember|diciembre|dicembre",
}
START_CTX = re.compile(r"(start|starting|début|debut|beginn|\bab\b|à partir de|from|inicio|inizio|as of|commenc)", re.I)


def _num(tok: str) -> int:
    return int(tok) if tok.isdigit() else NUM_WORDS.get(tok.lower(), 0)


def duration_months(text: str):
    """Longest internship-like duration found in the text, in months (None if not stated)."""
    found = []
    for m in DURATION_RE.finditer(text):
        lo, hi = _num(m.group(1)), _num(m.group(2) or m.group(1))
        if 1 <= hi <= 24:
            found.append(max(lo, hi))
    for m in WEEKS_RE.finditer(text):
        lo, hi = _num(m.group(1)), _num(m.group(2) or m.group(1))
        if 4 <= hi <= 104:
            found.append(round(max(lo, hi) / 4.33))
    return max(found) if found else None


def start_months(text: str):
    """Months mentioned near a 'start' word (e.g. 'starting March 2027')."""
    months = set()
    for m in START_CTX.finditer(text):
        window = text[m.start(): m.start() + 80]
        for num, pat in MONTHS.items():
            if re.search(pat, window, re.I):
                months.add(num)
    return sorted(months)


# Postings that clearly say a visa / work permit will NOT be sponsored.
NO_VISA = re.compile(
    r"(no (visa )?sponsorship|"
    r"(not|unable to|cannot|can't|won't|will not|do not|does not|don't|doesn't)\s+(be\s+)?(able to\s+)?"
    r"(offer|provide|support|sponsor|consider)\w*\s+(any\s+)?(visa|work permit|sponsorship|immigration)|"
    r"(visa|work permit) sponsorship (is )?not (available|possible|offered|provided)|"
    r"without (the need for )?(visa |work permit )?sponsorship|"
    r"must (already )?(have|hold|possess) (a |the |an )?(valid )?(right to work|work permit|work authori[sz]ation|eu (work )?permit)|"
    r"(right to work|work permit|work authori[sz]ation) (in [a-z ]+ )?(is )?(required|mandatory|necessary)|"
    r"(only )?(eu|eea|eu/eea|swiss|uk|eu or swiss) (citizens?|nationals?|passport)( holders)?( only| required)|"
    r"(citizenship|nationality) (is )?required|"
    r"pas de (sponsoring|parrainage) de visa|autorisation de travail (valide )?(est )?(requise|obligatoire)|"
    r"(arbeitserlaubnis|arbeitsgenehmigung) (ist )?(erforderlich|zwingend|vorausgesetzt)|"
    r"keine (visa|visum)[- ]?(sponsoring|unterst[üu]tzung))",
    re.I,
)
VISA_OK = re.compile(
    r"(visa sponsorship (is )?(available|provided|offered|possible)|we (can |will )?sponsor|"
    r"sponsorship (is )?available|relocation (support|package|assistance)|visa support)",
    re.I,
)


def visa_hint(text: str) -> str:
    if NO_VISA.search(text):
        return "not offered"
    if VISA_OK.search(text):
        return "mentioned as available"
    return "not stated"


def evaluate(job: dict, rules: dict) -> tuple[str, str, str, str]:
    """Returns (status, notes, duration_hint, start_hint). status is 'keep' or 'reject'."""
    title = job.get("title") or ""
    desc = job.get("description") or ""
    text = f"{title}\n{desc}"

    for w in rules["exclude_title_words"]:
        if re.search(rf"\b{re.escape(w)}\b", title, re.I):
            return "reject", f"title contains '{w}'", "", ""

    if not INTERN_WORDS.search(text):
        return "reject", "not an internship", "", ""
    if not ML_WORDS.search(text):
        return "reject", "not AI/ML related", "", ""

    if rules.get("need_visa_sponsorship") and NO_VISA.search(desc):
        m = NO_VISA.search(desc).group(0)
        return "reject", f"no visa sponsorship (\"{m.strip()[:60]}\")", "", ""

    notes = []
    if VISA_OK.search(desc):
        notes.append("visa/relocation support mentioned")
    dur = duration_months(desc)
    dur_hint = f"{dur} months" if dur else "not stated"
    if dur is not None and dur < rules["min_duration_months"]:
        return "reject", f"duration {dur} months < {rules['min_duration_months']}", dur_hint, ""
    if dur is None:
        notes.append("duration unknown")

    starts = start_months(desc)
    start_hint = ", ".join(str(m) for m in starts) if starts else "not stated"
    if starts and not set(starts) & set(rules["start_months"]):
        # Only a note, not a reject: start dates are often flexible.
        notes.append("start month may not match")

    return "keep", "; ".join(notes), dur_hint, start_hint
