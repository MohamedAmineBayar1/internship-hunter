"""Tests for run.py score_rows using a fake scorer and real DB schema."""
import sqlite3
import unittest

from hunter import db
from hunter.ai import JobFit
from run import score_rows


CFG = {
    "ai": {"batch_size": 2, "max_jobs_to_score_per_run": 300, "scoring_provider": "gemini", "min_fit_score_to_show": 55},
    "rules": {"need_visa_sponsorship": True},
    "gemini": {"models": ["m1"], "pause_seconds": 0},
}


def make_fit(score=70, visa="unknown"):
    return JobFit(
        fit_score=score,
        is_internship=True,
        ai_ml_related=True,
        research_oriented=False,
        duration_months=6,
        duration_ok="yes",
        start_period="2027-03",
        start_window_match="yes",
        visa_sponsorship=visa,
        visa_evidence=("Visa sponsorship is not available for this internship" if visa == "not_offered" else ""),
        posting_language="English",
        required_languages=["English"],
        key_requirements=["Python"],
        matching_strengths=["ML"],
        gaps=[],
        summary="ok",
    )


class FakeScorer:
    def __init__(self, mapping):
        self.mapping = mapping
        self.calls = []

    def score_batch(self, jobs):
        self.calls.append([j["id"] for j in jobs])
        return {str(j["id"]): self.mapping[str(j["id"])] for j in jobs}


def make_db(path):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(db.SCHEMA)
    cols = {row[1] for row in conn.execute("PRAGMA table_info(jobs)")}
    if "applicants_text" not in cols:
        conn.execute("ALTER TABLE jobs ADD COLUMN applicants_text TEXT")
    if "applicants" not in cols:
        conn.execute("ALTER TABLE jobs ADD COLUMN applicants INTEGER")
    return conn


def insert_job(conn, jid, title="ML Intern", company="Co"):
    conn.execute(
        """INSERT INTO jobs (id,url,title,company,location,site,date_posted,description,found_at,rule_status,score,status)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        (jid, f"http://x/{jid}", title, company, "Paris", "linkedin", "2026-01-01", "desc. Visa sponsorship is not available for this internship.", "2026-01-01", "keep", None, "new"),
    )


class TestScoreRows(unittest.TestCase):
    def test_score_rows_saves_scores_and_applies_visa_cap(self):
        import tempfile, os
        import run
        with tempfile.TemporaryDirectory() as td:
            conn = make_db(os.path.join(td, "jobs.db"))
            insert_job(conn, "1", "ML Intern 1")
            insert_job(conn, "2", "ML Intern 2")
            insert_job(conn, "3", "ML Intern 3")
            conn.commit()

            fake = FakeScorer({
                "1": make_fit(80, visa="unknown"),
                "2": make_fit(90, visa="not_offered"),  # should be capped to 15
                "3": make_fit(60, visa="unknown"),
            })

            orig = run.make_scorer
            run.make_scorer = lambda cfg: fake
            try:
                rows = conn.execute("SELECT * FROM jobs ORDER BY id").fetchall()
                score_rows(conn, CFG, rows)
            finally:
                run.make_scorer = orig

            saved = {r["id"]: r["score"] for r in conn.execute("SELECT id, score FROM jobs ORDER BY id").fetchall()}
            self.assertEqual(saved["1"], 80)
            self.assertEqual(saved["2"], 15)
            self.assertEqual(saved["3"], 60)

            # batching respected (batch_size=2, 3 rows => 2 calls)
            self.assertEqual(fake.calls, [["1", "2"], ["3"]])

            # ai_json saved
            ai = conn.execute("SELECT ai_json FROM jobs WHERE id='2'").fetchone()["ai_json"]
            self.assertIn('"visa_sponsorship"', ai)
            self.assertIn('not_offered', ai)
            conn.close()


def test_visa_cap_needs_real_quote():
    import run
    from hunter.ai import JobFit
    def fit(evidence):
        return JobFit(fit_score=90, is_internship=True, ai_ml_related=True, research_oriented=False,
                      duration_months=6, duration_ok="yes", start_period="2027-03", start_window_match="yes",
                      visa_sponsorship="not_offered", visa_evidence=evidence, posting_language="English",
                      required_languages=[], key_requirements=[], matching_strengths=[],
                      gaps=["Visa sponsorship not offered", "No PyTorch"], summary="s")
    cfg = {"rules": {"need_visa_sponsorship": True}}
    job = {"description": "Great team. * You must hold an existing right to work in the UK for the internship."}
    real = fit("You must hold an existing right to work in the UK")
    run.apply_visa_rule(real, job, cfg)
    assert real.fit_score == 15 and real.visa_sponsorship == "not_offered"
    invented = fit("Visa sponsorship is not available for this role")
    run.apply_visa_rule(invented, job, cfg)
    assert invented.fit_score == 90 and invented.visa_sponsorship == "unknown"
    assert invented.gaps == ["No PyTorch"]
