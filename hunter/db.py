"""SQLite storage: one row per job posting, deduplicated across runs."""
import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "jobs.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id            TEXT PRIMARY KEY,
    url           TEXT,
    title         TEXT,
    company       TEXT,
    location      TEXT,
    site          TEXT,
    date_posted   TEXT,
    description   TEXT,
    found_at      TEXT,
    rule_status   TEXT,      -- keep | reject
    rule_notes    TEXT,
    duration_hint TEXT,
    start_hint    TEXT,
    score         INTEGER,   -- AI fit score 0-100 (NULL = not scored yet)
    ai_json       TEXT,
    status        TEXT DEFAULT 'new'  -- new | shortlisted | applied | interview | offer | rejected | ignored
);
"""

STATUSES = ["new", "shortlisted", "applied", "interview", "offer", "rejected", "ignored"]


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(jobs)")}
    if "applicants_text" not in columns:
        conn.execute("ALTER TABLE jobs ADD COLUMN applicants_text TEXT")
    if "applicants" not in columns:
        conn.execute("ALTER TABLE jobs ADD COLUMN applicants INTEGER")
    return conn


def job_id(title: str, company: str, url: str) -> str:
    """Same title + company = same job, even if posted on several sites."""
    key = f"{(title or '').strip().lower()}|{(company or '').strip().lower()}"
    if key == "|":
        key = url or ""
    return hashlib.sha1(key.encode()).hexdigest()[:10]


def insert_if_new(conn, job: dict) -> bool:
    jid = job_id(job["title"], job["company"], job["url"])
    exists = conn.execute("SELECT 1 FROM jobs WHERE id=?", (jid,)).fetchone()
    if exists:
        # Keep the longest description we have seen.
        conn.execute(
            "UPDATE jobs SET description=? WHERE id=? AND length(coalesce(description,'')) < ?",
            (job["description"], jid, len(job["description"] or "")),
        )
        return False
    conn.execute(
        """INSERT INTO jobs (id,url,title,company,location,site,date_posted,description,found_at,applicants_text,applicants)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (jid, job["url"], job["title"], job["company"], job["location"], job["site"],
         job["date_posted"], job["description"], datetime.now().isoformat(timespec="seconds"), job.get("applicants_text"), job.get("applicants")),
    )
    return True


def save_ai(conn, jid: str, score: int, ai: dict):
    conn.execute("UPDATE jobs SET score=?, ai_json=? WHERE id=?", (score, json.dumps(ai, ensure_ascii=False), jid))
