"""Company careers boards through their public ATS APIs (Greenhouse, Lever, Ashby; no key).

Only internships located in Europe are kept. The board list lives in config.yaml
(sources.ats.boards); every token there was checked to answer HTTP 200.
"""
import re
import time

from .common import INTERN_TITLE, get_json, log, make_row, source_cfg

EUROPE_PLACE = re.compile(
    r"\b(europe|emea|uk|united kingdom|england|scotland|ireland|dublin|london|cambridge|oxford|edinburgh|"
    r"manchester|france|paris|lyon|toulouse|nice|grenoble|germany|berlin|munich|münchen|hamburg|frankfurt|"
    r"cologne|stuttgart|netherlands|amsterdam|rotterdam|eindhoven|belgium|brussels|luxembourg|switzerland|"
    r"zurich|zürich|geneva|lausanne|basel|austria|vienna|italy|milan|rome|turin|spain|madrid|barcelona|"
    r"portugal|lisbon|porto|denmark|copenhagen|sweden|stockholm|norway|oslo|finland|helsinki|poland|warsaw|"
    r"krakow|kraków|czech|prague|romania|bucharest|greece|athens|estonia|tallinn|latvia|riga|lithuania|"
    r"vilnius|hungary|budapest)\b", re.I)


def _greenhouse(token):
    data = get_json(f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs", {"content": "true"})
    for job in data.get("jobs") or []:
        yield (job.get("absolute_url"), job.get("title"), (job.get("location") or {}).get("name", ""),
               job.get("updated_at"), job.get("content"))


def _lever(token):
    for job in get_json(f"https://api.lever.co/v0/postings/{token}", {"mode": "json"}):
        cats = job.get("categories") or {}
        places = " / ".join(filter(None, [cats.get("location"), *(cats.get("allLocations") or [])]))
        text = "\n\n".join(filter(None, [job.get("descriptionPlain"), *[
            f"{block.get('text')}\n{block.get('content')}" for block in job.get("lists") or []],
            job.get("additionalPlain")]))
        yield job.get("hostedUrl"), job.get("text"), places, job.get("createdAt"), text


def _ashby(token):
    data = get_json(f"https://api.ashbyhq.com/posting-api/job-board/{token}")
    for job in data.get("jobs") or []:
        if job.get("isListed") is False:
            continue
        places = " / ".join(filter(None, [job.get("location"), *[
            s.get("location") for s in job.get("secondaryLocations") or []]]))
        yield (job.get("jobUrl"), job.get("title"), places, job.get("publishedAt"),
               job.get("descriptionPlain") or job.get("descriptionHtml"))


READERS = {"greenhouse": _greenhouse, "lever": _lever, "ashby": _ashby}


def collect(cfg) -> list:
    c = source_cfg(cfg, "ats")
    if not c.get("enabled"):
        return []
    rows = []
    for board in c.get("boards") or []:
        try:
            for url, title, place, posted, text in READERS[board["ats"]](board["token"]):
                if INTERN_TITLE.search(title or "") and EUROPE_PLACE.search(place or ""):
                    rows.append(make_row(url, title, board.get("name") or board["token"], place,
                                         f"company:{board['ats']}", posted, text))
        except Exception as exc:  # one broken board never stops the others
            log.warning("  ats %s/%s failed: %s", board.get("ats"), board.get("token"), str(exc)[:100])
        time.sleep(c.get("pause_seconds", 0.5))
    return rows
