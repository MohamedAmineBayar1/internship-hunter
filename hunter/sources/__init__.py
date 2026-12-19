"""Extra job sources beyond LinkedIn/Indeed. collect_extra(cfg) runs every enabled one."""
from concurrent.futures import ThreadPoolExecutor

from . import adzuna, ats, eurojobs, freehire, jobspy_extra, workday
from .common import log

SOURCES = {"eurojobs": eurojobs, "freehire": freehire, "company boards": ats,
           "workday boards": workday, "glassdoor/google/hellowork": jobspy_extra,
           "adzuna": adzuna}


def _run_source(name, module, cfg):
    """One source, with the same per-source try/except as before."""
    try:
        got = module.collect(cfg)
        log.info("  %-28s -> %d", name, len(got))
        return got
    except Exception as exc:  # a broken source never stops the run
        log.warning("  %-28s -> failed: %s", name, str(exc)[:150])
        return []


def collect_extra(cfg, only=None) -> list:
    selected = [(name, module) for name, module in SOURCES.items()
                if not only or name in only]
    if not selected:
        return []
    rows = []
    with ThreadPoolExecutor(max_workers=len(selected)) as pool:
        futures = [pool.submit(_run_source, name, module, cfg) for name, module in selected]
        for future in futures:  # keep the original source order in the result
            rows.extend(future.result())
    return [r for r in rows if r["title"] and r["url"]]
