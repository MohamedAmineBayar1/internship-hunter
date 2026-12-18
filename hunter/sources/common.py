"""Shared helpers for the extra job sources: HTTP, HTML to text, row shape."""
import html
import logging
import re
from datetime import datetime
from html.parser import HTMLParser

import requests

log = logging.getLogger("hunter")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) internship-hunter/1.0 (personal job search)"}

INTERN_TITLE = re.compile(
    r"\b(intern|interns|internship|internships|stage|stages|stagiaire|praktikum|praktikant\w*|tirocinio|"
    r"pr[aá]cticas|becari[oa]|stagiair\w*|thesis|th[eè]se|masterarbeit|abschlussarbeit)\b", re.I)

# Europe as the app understands it (ISO-2, lower case).
EUROPE = {"gb", "uk", "fr", "de", "nl", "be", "lu", "ch", "at", "it", "es", "pt", "ie", "dk", "se", "no",
          "fi", "is", "pl", "cz", "sk", "hu", "si", "hr", "ro", "bg", "gr", "cy", "mt", "ee", "lv", "lt"}
COUNTRY_NAMES = {"gb": "UK", "uk": "UK", "fr": "France", "de": "Germany", "nl": "Netherlands", "be": "Belgium",
                 "lu": "Luxembourg", "ch": "Switzerland", "at": "Austria", "it": "Italy", "es": "Spain",
                 "pt": "Portugal", "ie": "Ireland", "dk": "Denmark", "se": "Sweden", "no": "Norway",
                 "fi": "Finland", "is": "Iceland", "pl": "Poland", "cz": "Czech Republic", "sk": "Slovakia",
                 "hu": "Hungary", "si": "Slovenia", "hr": "Croatia", "ro": "Romania", "bg": "Bulgaria",
                 "gr": "Greece", "cy": "Cyprus", "mt": "Malta", "ee": "Estonia", "lv": "Latvia", "lt": "Lithuania"}


class _Text(HTMLParser):
    BLOCK = {"p", "br", "li", "div", "h1", "h2", "h3", "h4", "tr", "ul", "ol"}

    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == "li":
            self.parts.append("\n- ")
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        self.parts.append(data)


def to_text(value) -> str:
    """HTML (possibly entity-escaped) to plain text with paragraph breaks."""
    raw = html.unescape(str(value or ""))
    if "<" not in raw:
        return raw.strip()
    parser = _Text()
    parser.feed(raw)
    text = "".join(parser.parts)
    text = re.sub(r"[ \t\xa0]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def to_date(value) -> str:
    """ISO string / epoch ms / datetime to YYYY-MM-DD ('' if unknown)."""
    if value in (None, ""):
        return ""
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value / 1000 if value > 1e11 else value).date().isoformat()
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return str(value)[:10] if re.match(r"\d{4}-\d{2}-\d{2}", str(value)) else ""


def make_row(url, title, company, location, site, posted, description) -> dict:
    return {"url": url or "", "title": to_text(title), "company": to_text(company),
            "location": to_text(location), "site": site, "date_posted": to_date(posted),
            "description": to_text(description)}


def get_json(url, params=None, timeout=20, headers=None):
    response = requests.get(url, params=params, timeout=timeout, headers={**UA, **(headers or {})})
    response.raise_for_status()
    return response.json()


def source_cfg(cfg, name) -> dict:
    return (cfg.get("sources") or {}).get(name) or {}


def ml_queries(cfg, name) -> list:
    """Short topic queries for APIs that already filter on internship level."""
    return source_cfg(cfg, name).get("queries") or (cfg.get("sources") or {}).get("topic_queries") or [
        "machine learning", "artificial intelligence", "data science", "deep learning"]
