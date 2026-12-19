"""Query-yield tracking and the skip-unproductive policy (real DB schema)."""
import argparse
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hunter import db

CFG = {"search": {"skip_unproductive": {"enabled": True, "min_runs": 3, "recheck_every": 5}}}
BAD = "indeed/belgium|machine learning intern"
GOOD = "linkedin/European Union|AI internship"


def make_db(path=":memory:"):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(db.SCHEMA)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(jobs)")}
    if "applicants_text" not in columns:
        conn.execute("ALTER TABLE jobs ADD COLUMN applicants_text TEXT")
    if "applicants" not in columns:
        conn.execute("ALTER TABLE jobs ADD COLUMN applicants INTEGER")
    return conn


def add_runs(conn, key, run_ats, fetched=10, new_kept=0):
    for at in run_ats:
        db.record_query_stats(conn, {key: fetched}, {key: new_kept}, run_at=at)
    conn.commit()


class TestQueryStats(unittest.TestCase):
    def test_three_zero_runs_skipped_but_short_history_never_is(self):
        conn = make_db()
        add_runs(conn, BAD, ["2026-01-01T08:00:00", "2026-01-02T08:00:00", "2026-01-03T08:00:00"])
        add_runs(conn, GOOD, ["2026-01-01T08:00:00", "2026-01-02T08:00:00"])

        self.assertEqual(db.unproductive_query_keys(conn, 3), {BAD})
        plan = db.plan_query_keys(conn, [BAD, GOOD], CFG)
        self.assertEqual(plan.run, [GOOD])
        self.assertEqual(plan.skipped, [BAD])
        self.assertEqual(plan.run_number, 4)
        self.assertEqual(plan.recheck_number, 5)
        conn.close()

    def test_recheck_run_runs_every_query(self):
        conn = make_db()
        add_runs(conn, BAD, [f"2026-01-0{i}T08:00:00" for i in range(1, 5)])
        plan = db.plan_query_keys(conn, [BAD, GOOD], CFG)
        self.assertEqual(plan.run_number, 5)
        self.assertEqual(plan.recheck_number, 5)
        self.assertEqual(plan.run, [BAD, GOOD])
        self.assertEqual(plan.skipped, [])
        conn.close()

    def test_all_queries_flag_ignores_skipping(self):
        conn = make_db()
        add_runs(conn, BAD, ["2026-01-01T08:00:00", "2026-01-02T08:00:00", "2026-01-03T08:00:00"])
        plan = db.plan_query_keys(conn, [BAD, GOOD], CFG, all_queries=True)
        self.assertEqual(plan.run, [BAD, GOOD])
        self.assertEqual(plan.skipped, [])
        conn.close()

    def test_one_row_per_executed_query_and_summary_sorted_by_yield(self):
        conn = make_db()
        at = "2026-02-01T08:00:00"
        db.record_query_stats(conn, {BAD: 12, GOOD: 3}, {BAD: 0, GOOD: 2}, run_at=at)
        conn.commit()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM query_stats").fetchone()[0], 2)
        summary = db.query_stats_summary(conn)
        self.assertEqual([r["query_key"] for r in summary], [BAD, GOOD])
        self.assertEqual(summary[0]["runs"], 1)
        self.assertEqual(summary[0]["fetched"], 12)
        self.assertEqual(summary[0]["new_kept"], 0)
        conn.close()

    def test_existing_db_upgrades_with_query_stats_table(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "jobs.db")
            old = sqlite3.connect(path)
            old.execute("CREATE TABLE jobs (id TEXT PRIMARY KEY, title TEXT)")
            old.close()

            original = db.DB_PATH
            db.DB_PATH = Path(path)
            try:
                conn = db.connect()
            finally:
                db.DB_PATH = original
            names = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertIn("query_stats", names)
            self.assertIn("applicants", {r[1] for r in conn.execute("PRAGMA table_info(jobs)")})
            conn.close()


class TestQueriesCommand(unittest.TestCase):
    def test_table_is_sorted_by_yield_and_marks_skipped(self):
        import contextlib
        import io
        import run

        with tempfile.TemporaryDirectory() as td:
            conn = make_db(os.path.join(td, "jobs.db"))
            try:
                add_runs(conn, BAD, ["2026-01-01T08:00:00", "2026-01-02T08:00:00",
                                     "2026-01-03T08:00:00"], new_kept=0)
                add_runs(conn, GOOD, ["2026-01-01T08:00:00"], new_kept=4)
                buf = io.StringIO()
                with mock.patch.object(db, "connect", return_value=conn), \
                     contextlib.redirect_stdout(buf):
                    run.cmd_queries(argparse.Namespace(), CFG)
                out = buf.getvalue()
                self.assertIn("query_key", out)
                self.assertLess(out.index(BAD), out.index(GOOD))
                bad_line = next(line for line in out.splitlines() if BAD in line)
                good_line = next(line for line in out.splitlines() if GOOD in line)
                self.assertTrue(bad_line.rstrip().endswith("yes"))
                self.assertTrue(good_line.rstrip().endswith("no"))
            finally:
                conn.close()


class TestCmdSearchStats(unittest.TestCase):
    def test_new_kept_is_recorded_per_query_key(self):
        import run

        def job(title):
            return {"title": title, "company": "Co", "url": f"https://example.test/{title}",
                    "location": "Europe", "site": "indeed", "date_posted": "2026-01-01",
                    "description": "desc", "applicants_text": None, "applicants": None}

        a, b, c = job("ML Intern A"), job("ML Intern B"), job("Extra Intern C")
        by_query = {"indeed/france|ml": [a, b], "linkedin/EU|ml": [a]}
        args = argparse.Namespace(max_queries=None, no_extra=False, no_ai=True, all_queries=False)
        cfg = {"ai": {"min_fit_score_to_show": 55}, "rules": {},
               "search": {"skip_unproductive": {"enabled": False}}, "sources": {"adzuna": {}}}

        with tempfile.TemporaryDirectory() as td:
            conn = make_db(os.path.join(td, "jobs.db"))
            try:
                with mock.patch.object(db, "connect", return_value=conn), \
                     mock.patch.object(run, "_collect_boards", return_value=([a, b], by_query)), \
                     mock.patch.object(run, "_collect_extras", return_value=[c]), \
                     mock.patch.object(run.filters, "evaluate",
                                       return_value=("keep", "", 6, "2027-03")), \
                     mock.patch.object(run, "export_tracker", return_value="fake.xlsx"), \
                     mock.patch.object(run, "cmd_list"):
                    run.cmd_search(args, cfg)

                stats = {r["query_key"]: (r["fetched"], r["new_kept"])
                         for r in conn.execute("SELECT * FROM query_stats")}
                self.assertEqual(stats, {
                    "indeed/france|ml": (2, 2),
                    "linkedin/EU|ml": (1, 1),  # the same new job, seen by two queries
                })
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 3)
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
