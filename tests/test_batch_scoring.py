"""Tests for Gemini batch scoring failover and fallbacks."""
import unittest

from hunter.ai import BatchFit, BatchFits, GeminiScorer, JobFit, QuotaExhausted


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
        posting_language="English",
        required_languages=["English"],
        key_requirements=["Python"],
        matching_strengths=["ML"],
        gaps=[],
        summary="ok",
    )


class FakeClientError(Exception):
    def __init__(self, code):
        super().__init__(f"error {code}")
        self.code = code


class FakeErrors:
    ClientError = FakeClientError


class FakeModels:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def generate_content(self, *, model, contents, config):
        self.calls.append({"model": model, "contents": contents, "config": config})
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class FakeResponse:
    def __init__(self, parsed=None, text=None):
        self.parsed = parsed
        self.text = text


def make_scorer(responses, models=None):
    scorer = GeminiScorer.__new__(GeminiScorer)
    scorer._time = type("T", (), {"sleep": lambda self, s: None})()
    scorer._errors = FakeErrors
    from google.genai import types
    scorer._types = types
    scorer.client = type("C", (), {"models": FakeModels(responses)})()
    scorer.models = list(models or ["m1"])
    scorer.pause = 0
    scorer.rules = {"start_months": [2, 3, 4], "start_year": 2027, "min_duration_months": 6}
    scorer.profile = "<profile/>"
    return scorer


def jobs(*ids):
    return [{"id": i, "title": f"Title {i}", "company": "Co", "location": "Paris", "site": "linkedin", "description": "desc"} for i in ids]


class TestBatchScoring(unittest.TestCase):
    def test_batch_returns_all_ids(self):
        scorer = make_scorer([
            FakeResponse(parsed=BatchFits(results=[BatchFit(job_id="1", fit=make_fit(80)), BatchFit(job_id="2", fit=make_fit(60))]))
        ], models=["m1"])
        result = scorer.score_batch(jobs("1", "2"))
        self.assertEqual(set(result.keys()), {"1", "2"})
        self.assertEqual(result["1"].fit_score, 80)
        self.assertEqual(result["2"].fit_score, 60)
        self.assertEqual(len(scorer.client.models.calls), 1)

    def test_missing_id_uses_single_fallback(self):
        scorer = make_scorer([
            FakeResponse(parsed=BatchFits(results=[BatchFit(job_id="1", fit=make_fit(80))])),
            FakeResponse(parsed=make_fit(55)),
        ], models=["m1"])
        result = scorer.score_batch(jobs("1", "2"))
        self.assertEqual(result["1"].fit_score, 80)
        self.assertEqual(result["2"].fit_score, 55)
        self.assertEqual(len(scorer.client.models.calls), 2)

    def test_429_then_success(self):
        scorer = make_scorer([
            FakeClientError(429),
            FakeResponse(parsed=BatchFits(results=[BatchFit(job_id="1", fit=make_fit(77)), BatchFit(job_id="2", fit=make_fit(66))])),
        ], models=["m1"])
        result = scorer.score_batch(jobs("1", "2"))
        self.assertEqual(result["1"].fit_score, 77)
        self.assertEqual(result["2"].fit_score, 66)
        self.assertEqual(len(scorer.client.models.calls), 2)

    def test_every_model_429_twice_raises_quota_exhausted(self):
        scorer = make_scorer([
            FakeClientError(429), FakeClientError(429),
            FakeClientError(429), FakeClientError(429),
        ], models=["m1", "m2"])
        with self.assertRaises(QuotaExhausted):
            scorer.score_batch(jobs("1", "2"))
        self.assertEqual(scorer.models, [])

    def test_quota_exhausted_from_fallback_propagates(self):
        scorer = make_scorer([
            FakeResponse(parsed=BatchFits(results=[BatchFit(job_id="1", fit=make_fit(80))])),
            FakeClientError(429), FakeClientError(429),
        ], models=["m1"])
        with self.assertRaises(QuotaExhausted):
            scorer.score_batch(jobs("1", "2"))
