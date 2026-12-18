"""EuroJobs.ai public API (no key): IT jobs in EU/EEA/UK/CH read from employers' own boards.

Docs: https://eurojobs.ai/docs/api. Fair use: a few requests a minute. Attribution: the
job link stays the eurojobs.ai page (that is the url we store).
"""
import time

from .common import INTERN_TITLE, get_json, log, make_row, ml_queries, source_cfg

API = "https://eurojobs.ai/api/v1/jobs"


def _is_internship(job) -> bool:
    return (job.get("seniority") == "intern" or job.get("employment_type") == "internship"
            or bool(INTERN_TITLE.search(job.get("title") or "")))


def collect(cfg) -> list:
    c = source_cfg(cfg, "eurojobs")
    if not c.get("enabled"):
        return []
    pause, since = c.get("pause_seconds", 4), c.get("since", "7d")
    found = {}
    for query in ml_queries(cfg, "eurojobs"):
        for page in range(1, c.get("max_pages", 2) + 1):
            data = get_json(API, {"q": query, "since": since, "per_page": 100, "page": page})
            jobs = data.get("data") or []
            for job in jobs:
                if _is_internship(job):
                    found.setdefault(job["id"], job)
            time.sleep(pause)
            if len(jobs) < 100:
                break
    rows = []
    for job_id, job in list(found.items())[: c.get("max_details", 80)]:
        description = job.get("description_snippet") or ""
        try:  # the list only has a snippet; the rule filters need the full text
            detail = get_json(f"{API}/{job_id}")
            description = (detail.get("data") or detail).get("description_html") or description
        except Exception as exc:
            log.debug("eurojobs detail %s failed: %s", job_id, exc)
        time.sleep(pause)
        visa = "\n\nVisa sponsorship offered (EuroJobs)." if job.get("visa_sponsorship") else ""
        rows.append(make_row(job.get("url"), job.get("title"), job.get("company_name"), job.get("location"),
                             "eurojobs", job.get("posted_at"), description + visa))
    return rows
