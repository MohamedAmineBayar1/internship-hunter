"""Tests for deterministic preranking."""
import sqlite3
import unittest

from hunter.prerank import order_for_scoring, prerank_score


CFG = {"rules": {"min_duration_months": 6}}


class TestPrerank(unittest.TestCase):
    def test_magazzino_ranks_below_ml_intern(self):
        magazzino = {"title": "Stagista addetto al magazzino", "description": "warehouse support", "site": "linkedin"}
        ml = {"title": "Machine Learning Intern", "description": "train models", "site": "linkedin"}
        self.assertLess(prerank_score(magazzino, CFG), prerank_score(ml, CFG))

    def test_market_research_below_ai_research(self):
        market = {"title": "Market Research Intern", "description": "market analysis", "site": "linkedin"}
        ai = {"title": "AI Research Intern", "description": "research on LLMs", "site": "linkedin"}
        self.assertLess(prerank_score(market, CFG), prerank_score(ai, CFG))

    def test_sqlite3_row_input_works(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute("CREATE TABLE jobs (id TEXT, title TEXT, description TEXT, site TEXT, found_at TEXT, duration_hint REAL, start_hint TEXT)")
        conn.execute(
            "INSERT INTO jobs VALUES (?,?,?,?,?,?,?)",
            ("1", "Machine Learning Intern", "deep learning", "linkedin", "2026-01-01", 6, "2027-03"),
        )
        row = conn.execute("SELECT * FROM jobs").fetchone()
        result = order_for_scoring([row], CFG, 10)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["title"], "Machine Learning Intern")
        self.assertIsInstance(result[0], dict)

    def test_per_site_cap_holds(self):
        rows = []
        for i in range(10):
            rows.append({"id": f"a{i}", "title": f"Machine Learning Intern {i}", "description": "ml", "site": "A", "found_at": f"2026-01-{i:02d}"})
        for i in range(2):
            rows.append({"id": f"b{i}", "title": f"Machine Learning Intern B{i}", "description": "ml", "site": "B", "found_at": f"2026-01-{i:02d}"})
        result = order_for_scoring(rows, CFG, 6)
        counts = {}
        for r in result:
            counts[r["site"]] = counts.get(r["site"], 0) + 1
        self.assertLessEqual(counts.get("A", 0), 3)  # cap = (6+1)//2 = 3
        self.assertEqual(counts.get("B", 0), 2)
        self.assertLessEqual(len(result), 6)
