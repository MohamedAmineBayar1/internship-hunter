"""Timing and resilience checks for the per-site parallel board collection."""
import time
import unittest

import pandas as pd

from hunter import scrape

TERMS = ["ml intern", "AI internship", "cv internship"]
SITES = ["linkedin", "indeed"]


def make_cfg(pause=0):
    return {
        "search": {
            "terms": list(TERMS),
            "sites": list(SITES),
            "linkedin_locations": ["European Union"],
            "indeed_countries": ["france"],
            "results_per_query": 5,
            "hours_old": 168,
            "pause_seconds": pause,
        }
    }


def fake_scrape(**kwargs):
    site = kwargs["site_name"][0]
    term = kwargs["search_term"]
    time.sleep(0.2)
    return pd.DataFrame([{
        "title": f"{site}:{term}",
        "company": "Example Co",
        "location": "Europe",
        "site": site,
        "job_url": f"https://example.test/{site}/{term}",
        "date_posted": "2026-01-01",
        "description": "train models",
    }])


class TestParallelCollect(unittest.TestCase):
    def test_sites_run_in_parallel_and_return_the_same_rows(self):
        cfg = make_cfg()
        original = scrape.scrape_jobs
        scrape.scrape_jobs = fake_scrape
        try:
            started = time.perf_counter()
            jobs, by_query = scrape.collect(cfg, with_query_stats=True)
            elapsed = time.perf_counter() - started
        finally:
            scrape.scrape_jobs = original

        expected = {f"{site}:{term}" for site in SITES for term in TERMS}
        self.assertEqual({j["title"] for j in jobs}, expected)
        self.assertEqual(len(jobs), 6)
        self.assertEqual(len(by_query), 6)
        self.assertTrue(all(len(rows) == 1 for rows in by_query.values()))
        # Sequential would take 6 x 0.2s = 1.2s; two sites overlap here.
        self.assertLess(elapsed, 0.9, f"collect took {elapsed:.2f}s (expected < 0.9s)")

    def test_one_failing_query_does_not_stop_the_others(self):
        cfg = make_cfg()

        def failing_scrape(**kwargs):
            if kwargs["site_name"][0] == "indeed" and kwargs["search_term"] == "AI internship":
                raise RuntimeError("indeed is blocking us")
            return fake_scrape(**kwargs)

        original = scrape.scrape_jobs
        scrape.scrape_jobs = failing_scrape
        try:
            jobs, by_query = scrape.collect(cfg, with_query_stats=True)
        finally:
            scrape.scrape_jobs = original

        self.assertEqual(len(jobs), 5)
        self.assertNotIn("indeed:AI internship", {j["title"] for j in jobs})
        self.assertEqual(by_query["indeed/france|AI internship"], [])
        self.assertEqual(len(by_query), 6)

    def test_max_queries_still_limits_the_total(self):
        cfg = make_cfg()
        original = scrape.scrape_jobs
        scrape.scrape_jobs = fake_scrape
        try:
            jobs = scrape.collect(cfg, max_queries=4)
        finally:
            scrape.scrape_jobs = original
        self.assertEqual(len(jobs), 4)


if __name__ == "__main__":
    unittest.main()
