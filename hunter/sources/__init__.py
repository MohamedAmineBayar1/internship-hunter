"""Extra job sources beyond LinkedIn/Indeed. collect_extra(cfg) runs every enabled one."""
from . import adzuna, ats, eurojobs, freehire, jobspy_extra
from .common import log

SOURCES = {"eurojobs": eurojobs, "freehire": freehire, "company boards": ats,
           "glassdoor/google/hellowork": jobspy_extra, "adzuna": adzuna}


def collect_extra(cfg, only=None) -> list:
    rows = []
    for name, module in SOURCES.items():
        if only and name not in only:
            continue
        try:
            got = module.collect(cfg)
            log.info("  %-28s -> %d", name, len(got))
            rows.extend(got)
        except Exception as exc:  # a broken source never stops the run
            log.warning("  %-28s -> failed: %s", name, str(exc)[:150])
    return [r for r in rows if r["title"] and r["url"]]
