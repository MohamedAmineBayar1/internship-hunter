"""Claude calls: score a posting against the CV, and tailor CV + cover letter."""
from pathlib import Path
from typing import List, Literal, Optional

import anthropic
from pydantic import BaseModel, Field

# ---------------------------------------------------------------- schemas

class JobFit(BaseModel):
    fit_score: int = Field(description="0-100: how well the candidate fits AND how well the offer fits the search rules")
    is_internship: bool
    ai_ml_related: bool
    research_oriented: bool
    duration_months: Optional[int] = Field(description="Stated duration in months, null if not stated")
    duration_ok: Literal["yes", "no", "unknown"]
    start_period: str = Field(description="Stated start date/period, or 'not stated'")
    start_window_match: Literal["yes", "no", "unknown", "flexible"]
    visa_sponsorship: Literal["offered", "not_offered", "unknown"] = Field(
        description="not_offered if the posting requires existing EU/UK/Swiss work rights or says no sponsorship")
    visa_evidence: str = Field(default="", description=(
        "When visa_sponsorship is not_offered: the exact sentence from the posting that says so, copied "
        "word for word. Empty otherwise."))
    posting_language: str = Field(description="Language the posting is written in, e.g. English, French")
    required_languages: List[str]
    key_requirements: List[str]
    matching_strengths: List[str]
    gaps: List[str]
    summary: str = Field(description="One sentence: why apply or why not")

class BatchFit(BaseModel):
    job_id: str
    fit: JobFit

class BatchFits(BaseModel):
    results: List[BatchFit]


class Entry(BaseModel):
    title: str
    organization: str
    location: str
    dates: str
    bullets: List[str]
    subtitle: Optional[str] = None
    link: Optional[str] = None
    technologies: Optional[str] = None


class SkillGroup(BaseModel):
    category: str
    items: List[str]


class ExtraSection(BaseModel):
    heading: str
    items: List[str]


class TailoredCV(BaseModel):
    full_name: str
    headline: str
    contact_line: str
    contact_line_2: Optional[str] = None
    summary: str
    skills: List[SkillGroup]
    experience: List[Entry]
    projects: List[Entry]
    education: List[Entry]
    extras: List[ExtraSection]


class CoverLetter(BaseModel):
    subject: str
    greeting: str
    paragraphs: List[str]
    closing: str
    signature: str


class TailoredDocs(BaseModel):
    language: str
    cv: TailoredCV
    cover_letter: CoverLetter
    changes_made: List[str] = Field(description="What was reordered/emphasised for this offer")
    honesty_warnings: List[str] = Field(description="Requirements the candidate does NOT meet and that were deliberately not claimed")


# ---------------------------------------------------------------- helpers

def load_cv(path: str | Path) -> str:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"CV not found at {path}. Put your CV there (see README).")
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader
        return "\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages)
    return path.read_text(encoding="utf-8")


class Claude:
    def __init__(self, cfg: dict, cv_text: str):
        self.client = anthropic.Anthropic()  # uses `ant auth login` or ANTHROPIC_API_KEY
        self.model = cfg["ai"]["model"]
        self.effort = cfg["ai"].get("effort", "medium")
        self.rules = cfg["rules"]
        self.language = cfg["ai"].get("document_language", "auto")
        # Stable prefix (same on every call) so prompt caching can reuse it.
        self.profile_block = profile_block(cfg, cv_text)

    def _parse(self, system: str, user: str, schema, effort: str | None = None):
        response = self.client.beta.messages.parse(
            model=self.model,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",  # if a request is declined, the API retries on a suitable fallback model
            cache_control={"type": "ephemeral"},
            output_config={"effort": effort or self.effort},
            system=[
                {"type": "text", "text": system},
                {"type": "text", "text": self.profile_block},
            ],
            messages=[{"role": "user", "content": user}],
            output_format=schema,
        )
        if response.stop_reason == "refusal":
            raise RuntimeError("Claude declined this request")
        if response.stop_reason == "max_tokens":
            raise RuntimeError("Response was cut off (max_tokens)")
        return response.parsed_output

    # ------------------------------------------------------------ scoring
    def score(self, job: dict) -> JobFit:
        system, user = score_prompt(job, self.rules)
        return self._parse(system, user, JobFit, effort="low")

    def score_batch(self, jobs: list[dict]) -> dict[str, JobFit]:
        return {str(j["id"]): self.score(j) for j in jobs}

    # ------------------------------------------------------------ tailoring
    def tailor(self, job: dict) -> TailoredDocs:
        lang = ("the same language as the job posting" if self.language == "auto" else self.language)
        system = (
            "You are an expert career coach for AI/ML students applying to internships in Europe. "
            "Using ONLY the facts in the candidate's CV and notes, produce (a) a CV tailored to the job "
            "and (b) a cover letter.\n"
            "Rules:\n"
            "- Never invent experience, employers, dates, grades, skills, metrics or publications. "
            "You may reorder, rephrase, select and emphasise existing facts, and mirror the job's "
            "keywords only where the CV genuinely supports them.\n"
            "- Put the most relevant experience/projects first; drop or shorten irrelevant items. "
            "Bullets: action verb + what + tools + result, at most ~25 words each, 2-4 per entry.\n"
            "- Keep it to what fits on one page (two at most).\n"
            "- Cover letter: 250-380 words, 3-4 paragraphs, specific to this company and role: why them, "
            "why this role, 2-3 concrete proofs from the CV, availability (duration and start date), "
            "polite close. No clichés, no flattery, no placeholders like [Company].\n"
            "- If the hiring manager's name is unknown use a neutral greeting.\n"
            f"- Write both documents in {lang}.\n"
            "- List in honesty_warnings any important requirement the candidate does not meet."
        )
        user = (
            f"<job>\nTitle: {job['title']}\nCompany: {job['company']}\nLocation: {job['location']}\n"
            f"URL: {job['url']}\n\n{(job['description'] or '')[:30000]}\n</job>"
        )
        return self._parse(system, user, TailoredDocs, effort="high")


def profile_block(cfg: dict, cv_text: str) -> str:
    return (f"<candidate_cv>\n{cv_text}\n</candidate_cv>\n\n"
            f"<candidate_notes>\n{cfg.get('profile_notes', '')}\n</candidate_notes>")


def score_prompt(job: dict, rules: dict) -> tuple[str, str]:
    """(system, user) prompt for scoring; shared by every provider."""
    months = ", ".join(str(m) for m in rules["start_months"])
    system = (
        "You screen internship offers for one candidate, whose CV and notes follow. "
        "Judge two things together: (1) does the offer match the search rules, "
        "(2) how competitive is the candidate for it.\n"
        f"Search rules: AI / machine learning internship (research internships welcome), in Europe, "
        f"at least {rules['min_duration_months']} months long, starting in month(s) {months} "
        f"of {rules['start_year']}. "
        "Score guide: 85-100 excellent match on both; 65-84 good; 45-64 possible with gaps; "
        "below 45 poor match or breaks a rule (too short, wrong field, not an internship, "
        "clearly incompatible start date, PhD-only, requires a language the candidate lacks). "
        "The candidate is NOT an EU/UK/Swiss citizen and needs visa sponsorship. "
        "Set visa_sponsorship to not_offered ONLY if the posting text explicitly says sponsorship is not "
        "offered, or that existing work authorisation / EU citizenship is required; then score below 20. "
        "If the posting does not mention visas or work permits, set unknown and do NOT lower the score "
        "for it (most postings are silent and many companies still sponsor interns). "
        "Not visa restrictions (keep unknown): asking to be resident in or willing to relocate to the country, on-site / in-office work, enrolment in a university, or rules that let non-EU students apply under a condition (for example a university confirmation that the internship is mandatory). When you set not_offered, copy the restricting sentence word for word into visa_evidence. "
        "Do not use general knowledge about a country's immigration rules as a gap. "
        "If duration or start date are not stated, mark them 'unknown' and do not penalise much. "
        "Base every strength and gap only on what the CV actually says."
    )
    user = (
        f"<job>\nTitle: {job['title']}\nCompany: {job['company']}\nLocation: {job['location']}\n"
        f"Source: {job['site']}\n\n{(job['description'] or '')[:20000]}\n</job>"
    )
    return system, user


def _load_user_env_key(name: str):
    """Windows: a key saved with `setx` is invisible to programs started before it was set.
    Read it from the user's registry environment so every launcher finds it."""
    import os
    if os.environ.get(name) or os.name != "nt":
        return
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            os.environ[name] = winreg.QueryValueEx(key, name)[0]
    except OSError:
        pass  # not set: the SDK raises a clear "No API key" error


class QuotaExhausted(RuntimeError):
    """Every configured free model hit its daily limit; try again tomorrow."""


class GeminiScorer:
    """Scores postings with Gemini's free tier. Needs GEMINI_API_KEY (from aistudio.google.com).

    Note: on the free tier Google may use the content (including your CV) to improve its products.
    """

    def __init__(self, cfg: dict, cv_text: str):
        import time
        from google import genai
        from google.genai import errors, types
        self._time, self._errors, self._types = time, errors, types
        _load_user_env_key("GEMINI_API_KEY")
        # reads GEMINI_API_KEY; 60 s timeout, no silent retries (we handle failover ourselves)
        self.client = genai.Client(http_options=types.HttpOptions(
            timeout=60_000, retry_options=types.HttpRetryOptions(attempts=1)))
        g = cfg.get("gemini", {})
        self.models = list(g.get("models", ["gemini-3.8-flash"]))
        self.pause = g.get("pause_seconds", 6)
        self.rules = cfg["rules"]
        self.profile = profile_block(cfg, cv_text)

    def _generate(self, contents, config):
        busy = 0
        for model in list(self.models):
            for attempt in range(2):
                try:
                    resp = self.client.models.generate_content(model=model, contents=contents, config=config)
                    self._time.sleep(self.pause)  # stay under the free per-minute limit
                    return resp
                except self._errors.ClientError as e:
                    if e.code == 429 and attempt == 0:   # per-minute limit: wait once
                        self._time.sleep(30)
                        continue
                    if e.code in (429, 404):             # daily quota used up / model retired
                        self.models.remove(model)
                        break
                    raise
                except Exception:                        # 503 overloaded, timeout, network
                    busy += 1
                    self.models.remove(model)
                    self.models.append(model)            # busy: try it last from now on
                    break
        if self.models and busy:
            raise RuntimeError("all Gemini models busy right now")
        raise QuotaExhausted("Free Gemini quota used up for today; remaining jobs will be scored next run")

    def score(self, job: dict) -> JobFit:
        system, user = score_prompt(job, self.rules)
        config = self._types.GenerateContentConfig(
            system_instruction=f"{system}\n\n{self.profile}",
            response_mime_type="application/json",
            response_schema=JobFit,
            temperature=0.2,
        )
        resp = self._generate(user, config)
        if isinstance(resp.parsed, JobFit):
            return resp.parsed
        return JobFit.model_validate_json(resp.text)

    def score_batch(self, jobs: list[dict]) -> dict[str, JobFit]:
        if not jobs:
            return {}
        if len(jobs) == 1:
            return {str(jobs[0]["id"]): self.score(jobs[0])}
        system, _ = score_prompt(jobs[0], self.rules)
        prompt = system + "\nReturn results as {results:[{job_id,fit}]} for every job.\n" + "\n".join(
            f'<job id="{j["id"]}">\nTitle: {j["title"]}\nCompany: {j["company"]}\nLocation: {j["location"]}\n{(j.get("description") or "")[:6000]}\n</job>'
            for j in jobs)
        config = self._types.GenerateContentConfig(
            system_instruction=f"{system}\n\n{self.profile}",
            response_mime_type="application/json",
            response_schema=BatchFits,
            temperature=0.2,
        )
        resp = self._generate(prompt, config)
        parsed = resp.parsed if isinstance(resp.parsed, BatchFits) else BatchFits.model_validate_json(resp.text)
        wanted = {str(j["id"]) for j in jobs}
        result = {str(x.job_id): x.fit for x in parsed.results if str(x.job_id) in wanted}
        missing = [j for j in jobs if str(j["id"]) not in result]
        for j in missing:
            result[str(j["id"])] = self.score(j)
        return result


def make_scorer(cfg: dict, cv_text: str):
    provider = cfg["ai"].get("scoring_provider", "gemini")
    if provider == "gemini":
        return GeminiScorer(cfg, cv_text)
    if provider == "claude":
        return Claude(cfg, cv_text)
    raise ValueError(f"Unknown scoring_provider: {provider}")
