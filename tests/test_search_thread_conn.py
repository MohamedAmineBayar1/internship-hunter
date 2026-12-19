"""cmd_search collects boards in a worker thread; it must not reuse the main thread's SQLite connection."""
import argparse
import sqlite3

import run
from hunter import db, scrape


def test_boards_collected_in_thread_with_skip_enabled(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "jobs.db")
    monkeypatch.setattr(scrape, "_run_site", lambda queries, cfg: [(q[2], [{"title": "ML intern", "company": "A",
        "url": "u" + q[2], "location": "Paris", "site": "linkedin", "date_posted": "", "description": "",
        "applicants_text": None, "applicants": None}]) for q in queries])
    cfg = {"search": {"terms": ["ml intern"], "sites": ["linkedin"], "linkedin_locations": ["EU"],
                      "indeed_countries": [], "results_per_query": 1, "hours_old": 24,
                      "skip_unproductive": {"enabled": True, "min_runs": 3, "recheck_every": 5}}}
    conn = db.connect()
    args = argparse.Namespace(max_queries=None, all_queries=False)
    jobs, by_query = run._collect_boards(cfg, args, conn)
    assert len(jobs) == 1 and by_query
