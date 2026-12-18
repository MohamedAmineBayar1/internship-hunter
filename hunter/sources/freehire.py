"""FreeHire public agent API (no key, 300 requests/min per IP for guests).

Docs: https://freehire.me/docs/api. Filters used: regions=eu,uk, employment_type=internship,
posted_within_days. Results carry full descriptions.
"""
import time

from .common import COUNTRY_NAMES, get_json, make_row, ml_queries, source_cfg

API = "https://freehire.me/api/v1/agent/jobs/search"


def collect(cfg) -> list:
    c = source_cfg(cfg, "freehire")
    if not c.get("enabled"):
        return []
    seen, rows = set(), []
    for query in ml_queries(cfg, "freehire"):
        params = {"q": query, "regions": "eu,uk", "employment_type": "internship",
                  "posted_within_days": c.get("posted_within_days", 7), "limit": c.get("limit", 100),
                  "sort": "posted_at"}
        for job in get_json(API, params, timeout=40).get("data") or []:
            slug = job.get("public_slug")
            if slug in seen:
                continue
            seen.add(slug)
            location = job.get("location") or ", ".join(
                COUNTRY_NAMES.get(x.lower(), x.upper()) for x in job.get("countries") or [])
            location = location.strip(" ,")
            if job.get("countries") and len(job["countries"]) == 1:
                country = COUNTRY_NAMES.get(job["countries"][0].lower())
                if country and country.lower() not in location.lower():
                    location = f"{location}, {country}"
            url = job.get("url") or f"https://freehire.me/jobs/{slug}"
            rows.append(make_row(url, job.get("title"), job.get("company"), location, "freehire",
                                 job.get("posted_at"), job.get("description")))
        time.sleep(c.get("pause_seconds", 1))
    return rows
