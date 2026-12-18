"""Adzuna official API (free key from https://developer.adzuna.com).

Set ADZUNA_APP_ID and ADZUNA_APP_KEY as user environment variables; without them the source is skipped.
"""
import os
import time

from .common import get_json, log, make_row, source_cfg


def _env(name):
    if os.environ.get(name):
        return os.environ[name]
    if os.name == "nt":  # processes started before `setx` still find the key
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                return winreg.QueryValueEx(key, name)[0]
        except OSError:
            return None
    return None


def collect(cfg) -> list:
    c = source_cfg(cfg, "adzuna")
    if not c.get("enabled"):
        return []
    app_id, app_key = _env("ADZUNA_APP_ID"), _env("ADZUNA_APP_KEY")
    if not (app_id and app_key):
        log.info("  adzuna: no ADZUNA_APP_ID / ADZUNA_APP_KEY set, skipped")
        return []
    rows = []
    for country in c.get("countries") or []:
        for term in c.get("queries") or ["machine learning intern", "AI internship", "stage data science"]:
            try:
                data = get_json(f"https://api.adzuna.com/v1/api/jobs/{country}/search/1",
                                {"app_id": app_id, "app_key": app_key, "what": term, "max_days_old": 7,
                                 "results_per_page": 50, "content-type": "application/json"})
                for job in data.get("results") or []:
                    rows.append(make_row(job.get("redirect_url"), job.get("title"),
                                         (job.get("company") or {}).get("display_name"),
                                         (job.get("location") or {}).get("display_name"), "adzuna",
                                         job.get("created"), job.get("description")))
            except Exception as exc:
                log.warning("  adzuna %s '%s' failed: %s", country, term, str(exc)[:100])
            time.sleep(c.get("pause_seconds", 1))
    return rows
