"""Workday career sites through the public CXS API used by their own web pages.

Only internship titles are kept. Boards and polite pauses live in config.yaml
(sources.workday); every configured token was checked against the list endpoint.
"""
import json
import re
import time
import urllib.error
import urllib.request

from hunter.prerank import AI

from .common import INTERN_TITLE, log, make_row, source_cfg

DEFAULT_QUERIES = ["stage", "intern", "internship", "IA", "data", "machine learning"]
EXCLUDE_TITLE = re.compile(r"\b(alternance|apprenti\w*|alternant\w*)\b", re.I)
UA = {"User-Agent": "Mozilla/5.0 (compatible; internship-hunter/1.0)",
      "Accept": "application/json"}
LIMIT = 20
RETRY_WAIT = 20
# Only AI / data internships are worth a detail request (each one counts against Workday's rate limit).
RELEVANT_TITLE = re.compile(AI.pattern + r"|\bdata\b|donn[ée]es|algorithm|software|logiciel", re.I)


def _request(url, payload=None):
    """GET or POST JSON with urllib; tests monkeypatch this one function."""
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = dict(UA)
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method="POST" if data is not None else "GET")
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=20) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt == 0:  # Workday rate limit: wait once, then retry
                time.sleep(RETRY_WAIT)
                continue
            raise


def _is_internship(title) -> bool:
    title = title or ""
    return bool(INTERN_TITLE.search(title) and not EXCLUDE_TITLE.search(title)
                and RELEVANT_TITLE.search(title))


def _list_page(board, term, offset):
    host, tenant, site = (str(board[k]).strip("/") for k in ("host", "tenant", "site"))
    url = f"https://{host}/wday/cxs/{tenant}/{site}/jobs"
    return _request(url, {"appliedFacets": {}, "limit": LIMIT, "offset": offset,
                          "searchText": term})


def _collect_board(board, c):
    """Rows for one board; an error is reported as a warning and skips this board."""
    name = board.get("name") or board.get("site") or board.get("host")
    seen = {}
    for term in c.get("queries") or DEFAULT_QUERIES:
        for page in range(int(c.get("max_pages", 5))):
            try:
                data = _list_page(board, term, page * LIMIT)
                postings = data.get("jobPostings") or []
                for job in postings:
                    path = job.get("externalPath") or ""
                    # Workday postings have a path; without one there is no stable dedupe key.
                    if path and _is_internship(job.get("title")):
                        seen.setdefault(path, job)
                if len(postings) < LIMIT:
                    break
            except Exception as exc:
                log.warning("  workday %s '%s' failed: %s", name, term, str(exc)[:100])
                break
            time.sleep(c.get("pause_seconds", 2))

    rows = []
    for path, job in seen.items():
        host, tenant, site = (str(board[k]).strip("/") for k in ("host", "tenant", "site"))
        try:
            detail = _request(f"https://{host}/wday/cxs/{tenant}/{site}{path}")
            info = detail.get("jobPostingInfo") or {}
        except Exception as exc:
            log.warning("  workday %s detail %s failed: %s", name, path, str(exc)[:100])
            info = {}
        url = info.get("externalUrl") or f"https://{host}/{site}{path}"
        rows.append(make_row(url, job.get("title"), name,
                             info.get("location") or job.get("locationsText"), "company:workday",
                             job.get("postedOn"), info.get("jobDescription") or ""))
        time.sleep(c.get("pause_seconds", 2))
    return rows


def collect(cfg) -> list:
    c = source_cfg(cfg, "workday")
    if not c.get("enabled"):
        return []
    rows = []
    for board in c.get("boards") or []:
        try:
            got = _collect_board(board, c)
            log.info("    workday %-18s -> %d", board.get("name"), len(got))
            rows.extend(got)
        except Exception as exc:  # one broken board never stops the others
            log.warning("  workday %s failed: %s", board.get("name"), str(exc)[:100])
    return rows
