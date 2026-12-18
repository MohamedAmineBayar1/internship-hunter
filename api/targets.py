"""Read researched target organisations and match them to saved jobs."""
from __future__ import annotations

import json
import os
import re
import unicodedata
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
TARGETS_DIR = Path(os.environ.get("IH_TARGETS_DIR", str(ROOT / "data" / "targets")))
ALIASES = {
    "orange france": ["orange", "orange innovation"], "schneider electric": ["schneider"],
    "essilor (essilorluxottica)": ["essilor", "essilorluxottica"], "forvia (ex-faurecia)": ["forvia", "faurecia"],
    "renault group": ["renault", "ampere"], "société générale": ["societe generale"], "bnp paribas": ["bnp"],
    "airbus": ["airbus"], "institut pasteur": ["pasteur"], "inrae": ["inrae"],
    "sorbonne université": ["sorbonne"], "utc": ["universite de technologie de compiegne", "utc"],
    "laboratoire roberval": ["universite de technologie de compiegne", "utc"],
    "grenoble inp": ["grenoble inp"], "université grenoble alpes": ["grenoble alpes"],
}

def fold(value: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", value).casefold() if not unicodedata.combining(c))

def read_file(name: str) -> list[dict[str, Any]]:
    try:
        raw = json.loads((TARGETS_DIR / name).read_text(encoding="utf-8-sig"))
        return [row for row in raw if isinstance(row, dict)] if isinstance(raw, list) else []
    except (OSError, ValueError, TypeError):
        return []

def organisations(jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result = []
    for filename, default_type in (("labs.json", "lab"), ("companies.json", "company")):
        for source in read_file(filename):
            name = str(source.get("name") or "").strip()
            if not name:
                continue
            terms = [name, *ALIASES.get(fold(name), [])]
            patterns = [re.compile(r"(?<!\w)" + re.escape(fold(term)) + r"(?!\w)") for term in terms]
            matched = [job for job in jobs if any(pattern.search(fold(str(job.get("company") or ""))) for pattern in patterns)
                       and job.get("rule_status") in {"keep", "reject"}]
            offers = source.get("offers") if isinstance(source.get("offers"), list) else []
            result.append({"name": name, "type": source.get("type") or default_type, "city": source.get("city") or "",
                "website": source.get("website") or "", "careers_url": source.get("careers_url") or "",
                "how_published": source.get("how_published") or "", "ats": source.get("ats") or "", "notes": source.get("notes") or "",
                "researched_offers": offers, "matched_jobs": [{k: job.get(k) for k in ("id", "title", "company", "location", "date_posted", "score", "status", "rule_status", "url")} for job in matched]})
    return result

def summary() -> dict[str, Any]:
    labs, companies = read_file("labs.json"), read_file("companies.json")
    files = [TARGETS_DIR / "labs.json", TARGETS_DIR / "companies.json"]
    mtimes = [p.stat().st_mtime for p in files if p.exists()]
    return {"labs": len(labs), "companies": len(companies), "with_offers": sum(bool(x.get("offers")) for x in labs + companies),
            "total_offers": sum(len(x.get("offers") or []) for x in labs + companies), "last_updated": max(mtimes) if mtimes else None}
