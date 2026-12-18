"""Collect postings from job boards with JobSpy."""
import logging
import math
import re
import time

from jobspy import scrape_jobs

log = logging.getLogger("hunter")
_applicants_by_job: dict[str, tuple[str | None, int | None]] = {}

def _capture_applicants():
    """Read the applicant count from the job page JobSpy already downloads (no extra request)."""
    try:
        from jobspy.linkedin import LinkedIn
        from hunter.applicants import parse_applicants
    except Exception:
        return
    original = LinkedIn._fetch_details
    if getattr(original, "_captures_applicants", False):
        return

    def wrapped(self, job_id):
        session_get = self.session.get

        def get_and_parse(url, *args, **kwargs):
            response = session_get(url, *args, **kwargs)
            if "/jobs/view/" in str(url):
                try:
                    _applicants_by_job[str(job_id)] = parse_applicants(response.text)
                except Exception:
                    pass
            return response

        self.session.get = get_and_parse
        try:
            return original(self, job_id)
        finally:
            self.session.get = session_get

    wrapped._captures_applicants = True
    LinkedIn._fetch_details = wrapped


_capture_applicants()


def _clean(value) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return ""
    return str(value)


def _rows(df, site_label: str):
    if df is None or df.empty:
        return []
    out = []
    for r in df.to_dict("records"):
        url = _clean(r.get("job_url_direct")) or _clean(r.get("job_url"))
        match = re.search(r"/jobs/view/(\d+)", url)
        applicant_text, applicants = _applicants_by_job.get(match.group(1), (None, None)) if match else (None, None)
        out.append({
            "applicants_text": applicant_text, "applicants": applicants,
            "url": url,
            "title": _clean(r.get("title")),
            "company": _clean(r.get("company")),
            "location": _clean(r.get("location")),
            "site": _clean(r.get("site")) or site_label,
            "date_posted": _clean(r.get("date_posted")),
            "description": _clean(r.get("description")),
        })
    return out


def _queries(cfg):
    s = cfg["search"]
    for term in s["terms"]:
        if "linkedin" in s["sites"]:
            for loc in s["linkedin_locations"]:
                yield dict(site_name=["linkedin"], search_term=term, location=loc,
                           linkedin_fetch_description=True, job_type="internship"), f"linkedin/{loc}"
        if "indeed" in s["sites"]:
            for country in s["indeed_countries"]:
                # Indeed can't combine hours_old with job_type, so the term carries "intern/stage".
                yield dict(site_name=["indeed"], search_term=term, country_indeed=country), f"indeed/{country}"
        for other in [x for x in s["sites"] if x not in ("linkedin", "indeed")]:
            for loc in s["linkedin_locations"]:
                yield dict(site_name=[other], search_term=term, location=loc), f"{other}/{loc}"


def collect(cfg, max_queries: int | None = None):
    """Run every (term x location x site) query. Failures are logged and skipped."""
    s = cfg["search"]
    jobs = []
    for i, (params, label) in enumerate(_queries(cfg)):
        if max_queries is not None and i >= max_queries:
            break
        try:
            rows = []
            for attempt in range(2):
                df = scrape_jobs(results_wanted=s["results_per_query"], hours_old=s["hours_old"],
                                 description_format="markdown", verbose=0, **params)
                rows = _rows(df, label)
                if rows or "linkedin" not in label:
                    break
                time.sleep(20)  # LinkedIn rate limit (HTTP 429): wait and retry once
            log.info("  %-28s %-40s -> %d", label, params["search_term"], len(rows))
            jobs.extend(rows)
        except Exception as e:  # sites block / change often; never stop the whole run
            log.warning("  %-28s %-40s -> failed: %s", label, params["search_term"], str(e)[:120])
        time.sleep(s.get("pause_seconds", 2))
    return jobs
