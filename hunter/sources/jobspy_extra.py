"""More boards through JobSpy (already used for LinkedIn/Indeed): Glassdoor, Google Jobs, HelloWork."""
import math
import time

from .common import log, make_row, source_cfg


def _clean(value):
    return "" if value is None or (isinstance(value, float) and math.isnan(value)) else value


def _rows(df, site):
    if df is None or df.empty:
        return []
    out = []
    for r in df.to_dict("records"):
        location = _clean(r.get("location"))
        out.append(make_row(_clean(r.get("job_url_direct")) or _clean(r.get("job_url")), _clean(r.get("title")),
                            _clean(r.get("company")), location, site, _clean(r.get("date_posted")),
                            _clean(r.get("description"))))
    return out


def _queries(c):
    for country in c.get("glassdoor_countries") or []:
        for term in c.get("glassdoor_terms") or ["machine learning intern"]:
            yield "glassdoor", f"{country}: {term}", dict(site_name=["glassdoor"], search_term=term,
                                                         country_indeed=country, location=country)
    for country in c.get("google_countries") or []:
        for term in c.get("google_terms") or ["machine learning internship"]:
            yield "google", f"{country}: {term}", dict(site_name=["google"], search_term=term,
                                                      google_search_term=f"{term} in {country} since last week")
    for term in c.get("hellowork_terms") or []:
        yield "hellowork", term, dict(site_name=["hellowork"], search_term=term, location="France")


def collect(cfg) -> list:
    c = source_cfg(cfg, "jobspy_extra")
    if not c.get("enabled"):
        return []
    from jobspy import scrape_jobs
    rows = []
    for site, label, params in _queries(c):
        try:
            df = scrape_jobs(results_wanted=c.get("results_per_query", 30), hours_old=c.get("hours_old", 168),
                             description_format="markdown", verbose=0, **params)
            got = _rows(df, site)
            log.info("    %-9s %-45s -> %d", site, label, len(got))
            rows.extend(got)
        except Exception as exc:
            log.warning("    %-9s %-45s -> failed: %s", site, label, str(exc)[:100])
        time.sleep(c.get("pause_seconds", 3))
    return rows
