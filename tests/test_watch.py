"""Lab page watch tests: no network, monkeypatched snapshot/fetch."""
import json

import pytest

from hunter import watch


PAGES = {
    "https://lab.example/one": "<html><head><script>ignore me</script></head><body>"
                               "<h1>Lab</h1><p>Open positions</p>"
                               "<a href='/jobs/stage.pdf'>Stage M2</a>"
                               "<a href='https://lab.example/team'>Team</a></body></html>",
    "https://lab.example/two": "<html><body><p>Recruitment</p>"
                               "<a href='https://jobs.example/intern'>Internship</a></body></html>",
}
TARGETS = [{"name": "Lab One", "careers_url": "https://lab.example/one"},
           {"name": "Lab Two", "careers_url": "https://lab.example/two"}]


@pytest.fixture
def pages(monkeypatch):
    current = dict(PAGES)

    def fake_fetch(url):
        if url not in current:
            raise RuntimeError("page is down")
        return current[url]

    monkeypatch.setattr(watch, "fetch", fake_fetch)
    return current


def test_snapshot_extracts_text_and_links(monkeypatch):
    monkeypatch.setattr(watch, "fetch", lambda url: PAGES[url])
    snap = watch.snapshot(PAGES["https://lab.example/one"] and "https://lab.example/one")
    assert len(snap["hash"]) == 64  # sha256 hex
    assert snap["links"] == {"https://lab.example/jobs/stage.pdf": "Stage M2",
                             "https://lab.example/team": "Team"}
    assert "ignore me" not in snap["hash"]


def test_baseline_then_new_likely_offer(tmp_path, pages):
    state = tmp_path / "state.json"
    first = watch.check_all(TARGETS, state)
    assert all(c["baseline"] for c in first)
    assert all(c["new_links"] == [] for c in first)
    assert state.exists()
    saved = json.loads(state.read_text(encoding="utf-8"))
    assert set(saved) == {t["careers_url"] for t in TARGETS}

    pages["https://lab.example/one"] = PAGES["https://lab.example/one"].replace(
        "<p>Open positions</p>", "<p>Open positions, updated</p>").replace(
        "<a href='https://lab.example/team'>Team</a>",
        "<a href='/sujet.pdf'>Stage M2 – sujet.pdf</a>"
        "<a href='https://lab.example/team'>Team</a>")
    second = watch.check_all(TARGETS, state)
    one = second[0]
    assert one["text_changed"] is True
    assert len(one["new_links"]) == 1
    assert one["new_links"][0]["text"] == "Stage M2 – sujet.pdf"
    assert one["new_links"][0]["likely_offer"] is True
    report = watch.render_report(second)
    assert "Stage M2 – sujet.pdf" in report
    assert "New on lab pages" in report


def test_failed_fetch_keeps_old_state(tmp_path, pages):
    state = tmp_path / "state.json"
    watch.check_all(TARGETS, state)
    before = state.read_text(encoding="utf-8")
    del pages["https://lab.example/two"]
    result = watch.check_all(TARGETS, state)
    assert result[1]["status"] == "error"
    assert result[1]["error"]
    assert state.read_text(encoding="utf-8") == before
    assert "[error] Lab Two" in watch.render_report(result)


def test_dry_run_does_not_save(tmp_path, pages):
    state = tmp_path / "state.json"
    result = watch.check_all(TARGETS, state, dry_run=True)
    assert not state.exists()
    assert all(c["baseline"] for c in result)
