"""Watch lab career pages for newly published internship links.

No dependencies beyond the standard library. One failed lab never stops the
others, and a failed fetch keeps its previous snapshot in the state file.
"""
import hashlib
import html
import json
import logging
import re
import urllib.request
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin

log = logging.getLogger("hunter.watch")

ROOT = Path(__file__).resolve().parent.parent
TARGETS_PATH = ROOT / "data" / "targets" / "labs.json"
STATE_PATH = ROOT / "data" / "watch_state.json"
OUTPUT_DIR = ROOT / "output" / "watch"

UA = {"User-Agent": "Mozilla/5.0 (compatible; internship-hunter/1.0)"}
OFFER_RE = re.compile(r"stage|internship|intern|m2|master|pfe|offre|sujet|\.pdf$", re.I)
SKIP_TAGS = {"script", "style", "noscript", "svg", "template"}
BLOCK_TAGS = {"p", "br", "li", "div", "h1", "h2", "h3", "h4", "h5", "h6",
              "tr", "ul", "ol", "section", "article", "header", "footer", "table"}


class _Page(HTMLParser):
    """Visible text and all links, ignoring scripts/styles and hidden tags."""

    def __init__(self, base_url):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.text = []
        self.links = {}
        self.hidden = 0
        self.link = None

    def handle_starttag(self, tag, attrs):
        if tag in SKIP_TAGS:
            self.hidden += 1
            return
        if self.hidden:
            return
        if tag in BLOCK_TAGS:
            self.text.append("\n")
        if tag == "a":
            attrs = dict(attrs)
            href = (attrs.get("href") or "").strip()
            if href:
                self.link = urljoin(self.base_url, html.unescape(href))
                self.links.setdefault(self.link, "")

    def handle_endtag(self, tag):
        if tag in SKIP_TAGS:
            self.hidden = max(0, self.hidden - 1)
            return
        if self.hidden:
            return
        if tag in BLOCK_TAGS:
            self.text.append("\n")
        if tag == "a":
            self.link = None

    def handle_data(self, data):
        if not self.hidden:
            self.text.append(data)
            if self.link:
                self.links[self.link] = (self.links[self.link] + " " + data).strip()


def _ssl_context():
    """Use the Windows/macOS certificate store (like a browser) when truststore is available:
    some lab sites send an incomplete certificate chain that Python's own store rejects."""
    try:
        import ssl
        import truststore
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:
        return None


def fetch(url):
    """Read one public lab page; tests monkeypatch this function."""
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=20, context=_ssl_context()) as response:
        raw = response.read()
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", errors="replace")
    return str(raw)


def snapshot(url) -> dict:
    page = _Page(url)
    page.feed(fetch(url))
    page.close()
    # Normalize whitespace: A/B testing widgets and timestamps must not create changes.
    text = re.sub(r"\s+", " ", "".join(page.text)).strip()
    return {"hash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "links": {u: re.sub(r"\s+", " ", t).strip() for u, t in page.links.items()}}


def is_likely_offer(url, text="") -> bool:
    return bool(OFFER_RE.search(f"{text} {url}"))


def check_all(targets, state_path=STATE_PATH, dry_run=False) -> list:
    state_path = Path(state_path)
    try:
        previous = json.loads(state_path.read_text(encoding="utf-8"))
        if not isinstance(previous, dict):
            previous = {}
    except (OSError, ValueError):
        previous = {}

    changes = []
    new_state = dict(previous)  # failed fetches keep their old snapshot
    for target in targets or []:
        name = target.get("name") or target.get("careers_url") or "unknown"
        entry = {"name": name, "url": target.get("careers_url") or "", "status": "error",
                 "new_links": [], "text_changed": False, "baseline": False, "error": ""}
        try:
            snap = snapshot(target["careers_url"])
        except Exception as exc:  # a dead lab page never stops the others
            entry["error"] = str(exc)[:200]
            log.warning("  watch %s failed: %s", name, entry["error"])
            changes.append(entry)
            continue

        old = previous.get(target["careers_url"])
        entry["status"] = "ok"
        if not isinstance(old, dict):
            entry["baseline"] = True
        else:
            old_links = old.get("links") or {}
            for url, text in (snap["links"] or {}).items():
                if url not in old_links:
                    entry["new_links"].append({"url": url, "text": text,
                                               "likely_offer": is_likely_offer(url, text)})
            entry["text_changed"] = old.get("hash") != snap["hash"]
        new_state[target["careers_url"]] = snap
        changes.append(entry)

    if not dry_run:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        with open(state_path, "w", encoding="utf-8", newline="\n") as f:
            json.dump(new_state, f, ensure_ascii=False, indent=1)
            f.write("\n")
    return changes


def render_report(changes) -> str:
    day = datetime.now().date().isoformat()
    offers = [item for c in changes or []
              for item in c.get("new_links") or [] if item.get("likely_offer")]
    lines = [f"Lab page watch - {day}", ""]
    if not changes:
        lines.append("No labs configured.")
    for c in changes or []:
        if c.get("status") == "error":
            lines.append(f"[error] {c.get('name')}: {c.get('error') or 'fetch failed'}")
            continue
        if c.get("baseline"):
            lines.append(f"[baseline saved] {c.get('name')} - {c.get('url')}")
            continue
        if not c["new_links"] and not c["text_changed"]:
            lines.append(f"[ok] {c.get('name')}: no change")
            continue
        lines.append(f"[ok] {c.get('name')} - {c.get('url')}")
        if c.get("text_changed"):
            lines.append("  page text changed")
        for link in c["new_links"]:
            flag = "LIKELY OFFER" if link.get("likely_offer") else "new link"
            lines.append(f"  [{flag}] {link.get('text') or '(no text)'} - {link['url']}")
    if offers:
        lines += ["", "New on lab pages"]
        for link in offers:
            lines.append(f"{link.get('text') or '(no text)'} - {link['url']}")
    return "\n".join(lines).rstrip() + "\n"


def report_path(day=None) -> Path:
    return OUTPUT_DIR / f"watch_{(day or datetime.now().date().isoformat())}.txt"


def run_watch(targets_path=TARGETS_PATH, state_path=STATE_PATH, dry_run=False) -> list:
    """Load labs.json, check them and write today's report; never raises to callers."""
    try:
        with open(targets_path, encoding="utf-8") as f:
            targets = json.load(f)
        changes = check_all(targets, state_path, dry_run=dry_run)
        report = render_report(changes)
        if not dry_run:
            path = report_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(report)
        return changes
    except Exception as exc:
        log.warning("Watch failed: %s", exc)
        return []
