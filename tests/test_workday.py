"""Workday source tests: no network, monkeypatched request function."""
import logging

import pytest

from hunter.sources import workday


def cfg(boards):
    return {"sources": {"workday": {"enabled": True, "pause_seconds": 0,
                                    "queries": ["stage"], "max_pages": 2,
                                    "boards": boards}}}


def board(name, host="wd.example"):
    return {"name": name, "host": host, "tenant": "t", "site": "S"}


@pytest.fixture
def fake_api(monkeypatch):
    calls = []

    def request(url, payload=None):
        calls.append((url, payload))
        if url.endswith("/jobs"):
            offset = payload["offset"]
            if offset == 0:
                first = [
                    {"title": "Stage ML", "externalPath": "/job/1", "locationsText": "Paris",
                     "postedOn": "2026-12-01"},
                    {"title": "Alternance Data", "externalPath": "/job/2", "locationsText": "Lyon",
                     "postedOn": "2026-12-02"},
                    {"title": "Senior Engineer", "externalPath": "/job/3", "postedOn": "2026-12-03"},
                ]
                first += [{"title": f"Other role {i}", "externalPath": f"/job/{i}"}
                          for i in range(4, 21)]  # a full page: fetch page 2
                return {"total": 21, "jobPostings": first}
            return {"total": 21, "jobPostings": [
                # Same internship on page 2: must be deduped.
                {"title": "Stage ML", "externalPath": "/job/1", "locationsText": "Paris",
                 "postedOn": "2026-12-01"},
            ]}
        if url.endswith("/job/1"):
            return {"jobPostingInfo": {
                "jobDescription": "<p>Work on <b>ML</b> &amp; data.</p>",
                "location": "Paris, France", "startDate": "2027-02-01",
                "externalUrl": "https://wd.example/S/job/1"}}
        raise AssertionError(f"unexpected detail URL: {url}")

    monkeypatch.setattr(workday, "_request", request)
    monkeypatch.setattr(workday.time, "sleep", lambda n: None)
    return calls


def test_rows_filter_dedupe_and_detail(fake_api):
    rows = workday.collect(cfg([board("ACME")]))
    assert len(rows) == 1
    row = rows[0]
    assert row["url"] == "https://wd.example/S/job/1"
    assert row["title"] == "Stage ML"
    assert row["company"] == "ACME"
    assert row["location"] == "Paris, France"
    assert row["site"] == "company:workday"
    assert row["date_posted"] == "2026-12-01"
    assert "Work on ML & data." in row["description"]
    assert any(url.endswith("/jobs") and payload["offset"] == 20 for url, payload in fake_api)


def test_one_failing_board_does_not_stop_the_next(monkeypatch, caplog):
    calls = []

    def request(url, payload=None):
        calls.append(url)
        if "broken.wd.example" in url:
            raise RuntimeError("board is down")
        if url.endswith("/jobs"):
            return {"jobPostings": [{"title": "Intern AI", "externalPath": "/job/9",
                                     "locationsText": "Berlin", "postedOn": "2026-12-09"}]}
        return {"jobPostingInfo": {"jobDescription": "<p>Internship</p>",
                                   "location": "Berlin"}}

    monkeypatch.setattr(workday, "_request", request)
    monkeypatch.setattr(workday.time, "sleep", lambda n: None)
    with caplog.at_level(logging.WARNING):
        rows = workday.collect(cfg([board("Broken", "broken.wd.example"), board("Working")]))
    assert [r["title"] for r in rows] == ["Intern AI"]
    assert any("workday" in rec.message for rec in caplog.records)


def test_disabled_source_returns_nothing():
    assert workday.collect({"sources": {"workday": {"enabled": False}}}) == []


def test_only_ai_or_data_internships_are_kept():
    from hunter.sources import workday
    assert workday._is_internship("Stage - Ingénieur IA (F/H)")
    assert workday._is_internship("Data Scientist - Stage")
    assert not workday._is_internship("STAGE - Coordinateur HSE")
    assert not workday._is_internship("Stage Marketing & Communication")
    assert not workday._is_internship("Alternance - Data Analyst")
