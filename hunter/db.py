"""SQLite storage: one row per job posting, deduplicated across runs."""
import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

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

CREATE TABLE IF NOT EXISTS query_stats (
    query_key TEXT,
    run_at    TEXT,
    fetched   INTEGER,
    new_kept  INTEGER
);
CREATE INDEX IF NOT EXISTS idx_query_stats_key_run ON query_stats(query_key, run_at);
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


class QueryPlan(NamedTuple):
    """Which query keys a search run should execute, and why."""

    run: list[str]          # keys to execute, in their original order
    skipped: list[str]      # keys withheld because they were unproductive
    run_number: int         # 1 + the number of distinct recorded run_at values
    recheck_number: int     # the run on which every query is retried


def query_run_number(conn) -> int:
    """The run about to start: one more than the distinct recorded run timestamps."""
    return conn.execute("SELECT COUNT(DISTINCT run_at) FROM query_stats").fetchone()[0] + 1


def unproductive_query_keys(conn, min_runs: int = 3) -> set[str]:
    """Keys whose last `min_runs` recorded runs all kept zero *new* postings."""
    rows = conn.execute(
        "SELECT query_key, new_kept FROM query_stats ORDER BY query_key, run_at DESC").fetchall()
    history: dict[str, list[int]] = {}
    for row in rows:
        history.setdefault(row[0], []).append(int(row[1] or 0))
    return {key for key, kept in history.items()
            if len(kept) >= min_runs and not any(kept[:min_runs])}


def plan_query_keys(conn, query_keys, cfg, all_queries: bool = False) -> QueryPlan:
    """Apply the search.skip_unproductive policy to an ordered list of query keys."""
    keys = list(query_keys)
    setting = (cfg.get("search") or {}).get("skip_unproductive") or {}
    run_number = query_run_number(conn)
    recheck_every = int(setting.get("recheck_every") or 5)
    if recheck_every > 0 and run_number % recheck_every == 0:
        recheck_number = run_number
    else:
        recheck_number = ((run_number // recheck_every) + 1) * recheck_every if recheck_every > 0 else 0
    if not setting.get("enabled") or all_queries:
        return QueryPlan(keys, [], run_number, recheck_number)

    min_runs = int(setting.get("min_runs") or 3)
    unproductive = set() if recheck_number == run_number else unproductive_query_keys(conn, min_runs)
    skipped = [key for key in keys if key in unproductive]
    if skipped and len(skipped) == len(keys):
        # Nothing would run, so no run_at would be recorded and every later run
        # would still look like this one. Force a recheck to advance the counter.
        return QueryPlan(keys, [], run_number, run_number)
    return QueryPlan([key for key in keys if key not in unproductive], skipped, run_number, recheck_number)


def record_query_stats(conn, fetched_by_key: dict, new_kept_by_key: dict, run_at: str | None = None) -> str:
    """Store one row per query executed in this run, all sharing a run timestamp."""
    if not fetched_by_key:
        return run_at or ""
    run_at = run_at or datetime.now().isoformat(timespec="microseconds")
    conn.executemany(
        "INSERT INTO query_stats (query_key, run_at, fetched, new_kept) VALUES (?,?,?,?)",
        [(key, run_at, int(fetched_by_key[key]), int(new_kept_by_key.get(key, 0)))
         for key in fetched_by_key],
    )
    return run_at


def query_stats_summary(conn) -> list[dict]:
    """Aggregated stats for `run.py queries`, sorted by yield (worst first)."""
    cur = conn.execute(
        """SELECT query_key, COUNT(DISTINCT run_at) AS runs,
                  COALESCE(SUM(fetched), 0) AS fetched,
                  COALESCE(SUM(new_kept), 0) AS new_kept
           FROM query_stats GROUP BY query_key ORDER BY new_kept, query_key""")
    columns = [c[0] for c in cur.description]
    return [dict(zip(columns, row)) for row in cur.fetchall()]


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
