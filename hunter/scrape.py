"""Collect postings from job boards with JobSpy."""
import logging
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor

from jobspy import scrape_jobs

from hunter import db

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


def _run_site(queries, cfg):
    """Execute one site's queries in order, keeping its pause and LinkedIn retry."""
    s = cfg["search"]
    results = []
    for params, label, query_key in queries:
        rows = []
        try:
            for attempt in range(2):
                df = scrape_jobs(results_wanted=s["results_per_query"], hours_old=s["hours_old"],
                                 description_format="markdown", verbose=0, **params)
                rows = _rows(df, label)
                if rows or "linkedin" not in label:
                    break
                time.sleep(20)  # LinkedIn rate limit (HTTP 429): wait and retry once
            log.info("  %-28s %-40s -> %d", label, params["search_term"], len(rows))
        except Exception as e:  # sites block / change often; never stop the whole run
            log.warning("  %-28s %-40s -> failed: %s", label, params["search_term"], str(e)[:120])
            rows = []
        results.append((query_key, rows))
        time.sleep(s.get("pause_seconds", 2))
    return results


def collect(cfg, max_queries: int | None = None, with_query_stats: bool = False,
            conn=None, all_queries: bool = False):
    """Run board queries, grouped by site so different sites work in parallel.

    Failures are logged and skipped. With `with_query_stats=True` return
    ``(jobs, {query_key: rows})``; otherwise return just the jobs as before.
    """
    s = cfg["search"]
    queries = list(_queries(cfg))
    if max_queries is not None:
        queries = queries[:max_queries]
    items = [(params, label, f"{label}|{params['search_term']}") for params, label in queries]

    own_conn = None
    setting = s.get("skip_unproductive") or {}
    if conn is None and not all_queries and setting.get("enabled"):
        own_conn = db.connect()
        conn = own_conn
    try:
        plan = (db.plan_query_keys(conn, [item[2] for item in items], cfg, all_queries=all_queries)
                if conn is not None else None)
        if plan is not None:
            if plan.skipped or plan.recheck_number == plan.run_number:
                log.info("  skipping %d unproductive queries (recheck on run %d)",
                         len(plan.skipped), plan.recheck_number)
            run_keys = set(plan.run)
        else:
            run_keys = None

        groups: dict[str, list] = {}
        for item in items:
            if run_keys is not None and item[2] not in run_keys:
                continue
            groups.setdefault(item[1].split("/", 1)[0], []).append(item)

        jobs = []
        by_query = {}
        if groups:
            with ThreadPoolExecutor(max_workers=len(groups)) as pool:
                futures = [pool.submit(_run_site, group, cfg) for group in groups.values()]
                for future in futures:
                    try:
                        for key, rows in future.result():
                            by_query[key] = rows
                            jobs.extend(rows)
                    except Exception as e:  # a broken worker must not stop the other sites
                        log.warning("  site worker failed: %s", str(e)[:120])
    finally:
        if own_conn is not None:
            own_conn.close()
    if with_query_stats:
        return jobs, by_query
    return jobs
