"""Tests for the daily digest: selection, rendering, delivery and state.

No test makes a real network call: urlopen and smtplib.SMTP are always faked.
"""
import json
import logging
import sqlite3
from datetime import datetime, timedelta

import pytest

from hunter import db, digest

SINCE = "2026-12-18T00:00:00"
APP_URL = "http://localhost:8600"


@pytest.fixture(autouse=True)
def no_real_secrets(monkeypatch):
    """Never read setx values or contact a real service from a test."""
    for name in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "SMTP_USER", "SMTP_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(digest, "_load_user_env_key", lambda name: None)


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript(db.SCHEMA)
    cols = {row[1] for row in c.execute("PRAGMA table_info(jobs)")}
    if "applicants_text" not in cols:
        c.execute("ALTER TABLE jobs ADD COLUMN applicants_text TEXT")
    if "applicants" not in cols:
        c.execute("ALTER TABLE jobs ADD COLUMN applicants INTEGER")
    yield c
    c.close()


@pytest.fixture
def cfg():
    return {
        "digest": {
            "enabled": True,
            "min_score": 75,
            "app_url": APP_URL,
            "send_empty": False,
            "telegram": {"enabled": False},
            "email": {"enabled": False, "smtp_host": "smtp.invalid",
                      "smtp_port": 2525, "to": ""},
        }
    }


@pytest.fixture
def paths(tmp_path, monkeypatch):
    state = tmp_path / "state" / "digest_state.json"
    out = tmp_path / "out"
    monkeypatch.setattr(digest, "STATE_PATH", state)
    monkeypatch.setattr(digest, "OUTPUT_DIR", out)
    return state, out


def add_job(conn, jid, *, score=80, found_at="2026-12-18T12:00:00", status="new",
            rule_status="keep", title="ML Intern", company="ACME", location="Paris",
            url="https://jobs.example/offer", ai=None):
    conn.execute(
        """INSERT INTO jobs (id,url,title,company,location,site,date_posted,description,
                             found_at,rule_status,score,status,ai_json)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (jid, url, title, company, location, "linkedin", "2026-01-01", "desc",
         found_at, rule_status, score, status,
         json.dumps(ai, ensure_ascii=False) if ai is not None else None),
    )


# ---------------------------------------------------------------- selection

def test_select_digest_rows_respects_since_min_score_and_status(conn):
    add_job(conn, "top", score=95)
    add_job(conn, "boundary", score=75, found_at=SINCE, status="shortlisted")
    add_job(conn, "low", score=74)
    add_job(conn, "rule_reject", score=99, rule_status="reject")
    add_job(conn, "too_old", score=90, found_at="2026-12-17T23:59:59")
    add_job(conn, "unscored", score=None)
    for i, status in enumerate(digest.SKIP_STATUSES):
        add_job(conn, f"skip_{i}", score=88, status=status)

    rows = digest.select_digest_rows(conn, SINCE, 75)
    assert [r["id"] for r in rows] == ["top", "boundary"]
    assert [r["score"] for r in rows] == [95, 75]
    assert [r["id"] for r in digest.select_digest_rows(conn, SINCE, 90)] == ["top"]


# ---------------------------------------------------------------- rendering

def test_render_text_and_html_escape_posting_text():
    title = "<script>alert(1)</script> Intern"
    summary = "Great <img src=x> & match"
    row = {
        "id": "abc123", "score": 91, "title": title,
        "company": "A & B", "location": "Paris <b>",
        "url": "https://jobs.example/?a=1&b=2",
        "ai_json": json.dumps({"summary": summary}),
    }

    text = digest.render_text([row], APP_URL)
    assert "Score: 91" in text
    assert f"Title: {title}" in text
    assert "Company: A & B" in text
    assert "Location: Paris <b>" in text
    assert f"Summary: {summary}" in text
    assert "Posting: https://jobs.example/?a=1&b=2" in text
    assert f"{APP_URL}/offers/abc123" in text

    body = digest.render_html([row], APP_URL)
    assert title not in body
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in body
    assert "A &amp; B" in body
    assert "Paris &lt;b&gt;" in body
    assert "Great &lt;img src=x&gt; &amp; match" in body
    assert "https://jobs.example/?a=1&amp;b=2" in body
    assert f"{APP_URL}/offers/abc123" in body


def test_render_text_omits_summary_when_ai_json_has_none():
    row = {"id": "x", "score": 80, "title": "Role", "company": "Co",
           "location": "EU", "url": "https://jobs.example/x", "ai_json": "{}"}
    assert "Summary:" not in digest.render_text([row], APP_URL)


# ----------------------------------------------------------------- Telegram

def test_send_telegram_splits_at_4000_and_uses_token_and_chat_id(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:ABC")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "chat-placeholder")
    captured = []

    class FakeResponse:
        def read(self):
            return b'{"ok":true}'

        def close(self):
            pass

    def fake_urlopen(req, *args, **kwargs):
        captured.append(req)
        return FakeResponse()

    monkeypatch.setattr(digest.urllib.request, "urlopen", fake_urlopen)
    text = "x" * 9000 + "\nsecond line"
    sent = digest.send_telegram(text, "123:ABC", "chat-placeholder")

    assert len(sent) == len(captured) == 3
    assert all(len(chunk) <= digest.TELEGRAM_LIMIT for chunk in sent)
    assert "".join(sent) == text
    for req, chunk in zip(captured, sent):
        assert req.full_url == "https://api.telegram.org/bot123:ABC/sendMessage"
        assert req.get_header("Content-type") == "application/json"
        assert json.loads(req.data.decode("utf-8")) == {
            "chat_id": "chat-placeholder", "text": chunk,
        }


# -------------------------------------------------------------------- email

def test_send_email_builds_multipart_message_with_fake_smtp(monkeypatch):
    monkeypatch.setenv("SMTP_USER", "smtp-user")
    monkeypatch.setenv("SMTP_PASSWORD", "smtp-password")
    instances = []

    class FakeSMTP:
        def __init__(self, host, port):
            self.host, self.port = host, port
            self.started = False
            self.login_args = None
            self.messages = []
            self.quit_called = False
            instances.append(self)

        def starttls(self):
            self.started = True

        def login(self, user, password):
            self.login_args = (user, password)

        def send_message(self, msg):
            self.messages.append(msg)

        def quit(self):
            self.quit_called = True

    monkeypatch.setattr(digest.smtplib, "SMTP", FakeSMTP)
    cfg = {"digest": {"email": {"smtp_host": "smtp.invalid", "smtp_port": 2525,
                                "to": "recipient-placeholder"}}}
    msg = digest.send_email("Digest subject", "<p>Hello &amp; bye</p>",
                            "Hello & bye", cfg)

    smtp = instances[0]
    assert (smtp.host, smtp.port) == ("smtp.invalid", 2525)
    assert smtp.started
    assert smtp.login_args == ("smtp-user", "smtp-password")
    assert smtp.quit_called
    assert smtp.messages == [msg]
    assert msg["Subject"] == "Digest subject"
    assert msg["From"] == "smtp-user"
    assert msg["To"] == "recipient-placeholder"

    bodies = [p.get_content() for p in msg.walk()
              if p.get_content_type() in ("text/plain", "text/html")]
    assert any("Hello & bye" in part for part in bodies)
    assert any("Hello &amp; bye" in part for part in bodies)


# --------------------------------------------------------------- run_digest

def test_missing_env_vars_skip_channels_with_clear_warning(
        conn, cfg, paths, monkeypatch, caplog):
    cfg["digest"]["telegram"]["enabled"] = True
    cfg["digest"]["email"]["enabled"] = True
    cfg["digest"]["email"]["to"] = "recipient-placeholder"
    add_job(conn, "ok", score=90)

    def no_network(*args, **kwargs):
        raise AssertionError("no network call allowed in tests")

    monkeypatch.setattr(digest.urllib.request, "urlopen", no_network)
    monkeypatch.setattr(digest.smtplib, "SMTP", no_network)

    with caplog.at_level(logging.WARNING, logger="hunter.digest"):
        result = digest.run_digest(conn, cfg, since=SINCE)

    assert result["sent"] == []
    assert paths[0].exists()  # non-dry run still records last_sent
    warnings = [r.message for r in caplog.records if r.levelname == "WARNING"]
    assert any("TELEGRAM_BOT_TOKEN" in w for w in warnings)
    assert any("SMTP_USER" in w for w in warnings)


def test_dry_run_writes_files_but_not_state_and_real_run_uses_state(
        conn, cfg, paths):
    add_job(conn, "first", score=88)

    dry = digest.run_digest(conn, cfg, since=SINCE, dry_run=True)
    assert not paths[0].exists()
    text_path = paths[1] / f"digest_{datetime.now().date().isoformat()}.txt"
    html_path = paths[1] / f"digest_{datetime.now().date().isoformat()}.html"
    assert text_path.exists() and html_path.exists()
    assert dry["rows"] == 1

    real = digest.run_digest(conn, cfg, since=SINCE)
    state = json.loads(paths[0].read_text(encoding="utf-8"))
    assert state["last_sent"]
    assert real["text_path"] == text_path

    later = (datetime.fromisoformat(state["last_sent"])
             + timedelta(seconds=1)).isoformat(timespec="seconds")
    add_job(conn, "later", score=92, found_at=later)
    followed = digest.run_digest(conn, cfg)  # since comes from the state file
    assert followed["rows"] == 1


def test_no_rows_writes_empty_files_and_sends_nothing(conn, cfg, paths, monkeypatch):
    cfg["digest"]["telegram"]["enabled"] = True
    cfg["digest"]["email"]["enabled"] = True
    cfg["digest"]["email"]["to"] = "recipient-placeholder"

    def no_network(*args, **kwargs):
        raise AssertionError("no network call allowed in tests")

    monkeypatch.setattr(digest.urllib.request, "urlopen", no_network)
    monkeypatch.setattr(digest.smtplib, "SMTP", no_network)

    result = digest.run_digest(conn, cfg, since=SINCE)
    text = paths[1].joinpath(result["text_path"].name).read_text(encoding="utf-8")
    body = paths[1].joinpath(result["html_path"].name).read_text(encoding="utf-8")
    assert result["rows"] == 0
    assert "No new offers above 75 today" in text
    assert "No new offers above 75 today" in body
    assert result["sent"] == []


def test_send_empty_true_sends_the_empty_digest(conn, cfg, paths, monkeypatch):
    cfg["digest"]["send_empty"] = True
    cfg["digest"]["telegram"]["enabled"] = True
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:ABC")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "chat-placeholder")
    captured = []

    class FakeResponse:
        def read(self):
            return b"{}"

        def close(self):
            pass

    def fake_urlopen(req, *args, **kwargs):
        captured.append(req)
        return FakeResponse()

    monkeypatch.setattr(digest.urllib.request, "urlopen", fake_urlopen)
    result = digest.run_digest(conn, cfg, since=SINCE)

    assert result["sent"] == ["telegram"]
    assert len(captured) == 1
    payload = json.loads(captured[0].data.decode("utf-8"))
    assert "No new offers above 75 today" in payload["text"]


def test_backlog_offers_found_long_ago_are_sent_once(conn, cfg, paths):
    """An offer found days ago but scored today must appear in the next digest, and only once."""
    add_job(conn, "old", score=95, found_at="2026-12-01T09:00:00")
    add_job(conn, "new", score=85, found_at="2026-12-19T09:00:00")
    first = digest.run_digest(conn, cfg)
    assert first["rows"] == 2
    second = digest.run_digest(conn, cfg)
    assert second["rows"] == 0
    add_job(conn, "later", score=90, found_at="2026-11-20T09:00:00")
    third = digest.run_digest(conn, cfg)
    assert third["rows"] == 1


def test_todays_watch_offers_are_added_and_escaped(conn, cfg, paths, monkeypatch):
    report = paths[1] / f"watch_{datetime.now().date().isoformat()}.txt"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(
        "Lab page watch\n\nNew on lab pages\n"
        "[LIKELY OFFER] Stage M2 <sujet>.pdf - https://lab.example/stage?a=1&b=2\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(digest.watch, "report_path", lambda: report)
    add_job(conn, "top", score=90)
    result = digest.run_digest(conn, cfg, since=SINCE)

    text = report.parent.joinpath(result["text_path"].name).read_text(encoding="utf-8")
    body = report.parent.joinpath(result["html_path"].name).read_text(encoding="utf-8")
    assert "New on lab pages" in text
    assert "Stage M2 <sujet>.pdf" in text
    assert "New on lab pages" in body
    assert "&lt;sujet&gt;" in body
    assert "a=1&amp;b=2" in body
