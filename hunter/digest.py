"""Daily digest of the best NEW offers: select, render and deliver.

All secrets come from environment variables (TELEGRAM_BOT_TOKEN,
TELEGRAM_CHAT_ID, SMTP_USER, SMTP_PASSWORD). No network call is made unless a
channel is explicitly enabled and ``dry_run`` is false.
"""
from __future__ import annotations

import html
import json
import logging
import os
import smtplib
import urllib.request
from datetime import datetime, timedelta
from email.message import EmailMessage
from pathlib import Path

from hunter.ai import _load_user_env_key

try:  # the watcher is optional; a failure here must never break the digest
    from hunter import watch
except Exception:  # pragma: no cover
    watch = None

log = logging.getLogger("hunter.digest")

ROOT = Path(__file__).resolve().parent.parent
STATE_PATH = ROOT / "data" / "digest_state.json"
OUTPUT_DIR = ROOT / "output" / "digest"

TELEGRAM_LIMIT = 4000  # Telegram Bot API sendMessage cap
SKIP_STATUSES = ("ignored", "rejected", "applied", "interview", "offer")

DEFAULTS = {
    "min_score": 75,
    "app_url": "http://localhost:8600",
    "send_empty": False,
}


def _watch_offers_text() -> str:
    """Likely offers from today's lab watch report ('' if no watch ran today)."""
    if watch is None:
        return ""
    try:
        report = watch.report_path().read_text(encoding="utf-8")
    except (OSError, ValueError):
        return ""
    lines = report.splitlines()
    try:
        start = lines.index("New on lab pages") + 1
    except ValueError:
        return ""
    return "\n".join(line for line in lines[start:] if "[LIKELY OFFER]" in line).strip()


# ---------------------------------------------------------------- selection

def select_digest_rows(conn, since: str, min_score: int) -> list[dict]:
    """Kept offers scored at least ``min_score`` and found at/after ``since``.

    ``found_at`` is stored by hunter.db as an ISO timestamp
    (``YYYY-MM-DDTHH:MM:SS``), so a lexicographic comparison is chronological.
    """
    cur = conn.execute(
        """SELECT * FROM jobs
           WHERE rule_status = 'keep'
             AND score >= ?
             AND found_at >= ?
             AND COALESCE(status, 'new') NOT IN
                 ('ignored', 'rejected', 'applied', 'interview', 'offer')
           ORDER BY score DESC""",
        (int(min_score), since),
    )
    columns = [c[0] for c in cur.description]
    return [dict(zip(columns, row)) for row in cur.fetchall()]


def _summary(row: dict) -> str:
    """The one-sentence AI summary stored in ``ai_json`` (if any)."""
    raw = row.get("ai_json") if hasattr(row, "get") else None
    if isinstance(raw, dict):
        data = raw
    elif raw:
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            return ""
    else:
        return ""
    if not isinstance(data, dict):
        return ""
    return str(data.get("summary") or "").strip()


# ----------------------------------------------------------------- rendering

def render_text(rows, app_url) -> str:
    """Plain-text email/Telegram body: one labelled block per offer."""
    base = str(app_url or DEFAULTS["app_url"]).rstrip("/")
    blocks = ["Internship Hunter — daily digest", ""]
    if not rows:
        blocks.append("No new offers in this digest.")
        return "\n".join(blocks) + "\n"

    for row in rows:
        summary = _summary(row)
        lines = [
            f"Score: {row.get('score')}",
            f"Title: {row.get('title') or '(untitled)'}",
            f"Company: {row.get('company') or '-'}",
            f"Location: {row.get('location') or '-'}",
        ]
        if summary:
            lines.append(f"Summary: {summary}")
        lines.append(f"Posting: {row.get('url') or '-'}")
        lines.append(f"Open: {base}/offers/{row.get('id')}")
        blocks.append("\n".join(lines))
        blocks.append("")
    return "\n".join(blocks).rstrip() + "\n"


def _h(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def render_html(rows, app_url) -> str:
    """Self-contained, email-friendly HTML with the same fields as text."""
    base = _h(str(app_url or DEFAULTS["app_url"]).rstrip("/"))
    parts = [
        "<!doctype html><html><body>",
        '<table role="presentation" cellpadding="10" cellspacing="0" border="0" '
        'style="border-collapse:collapse;font-family:Arial,sans-serif;font-size:14px">',
        '<tr><td style="background:#f4f4f4;font-size:18px">'
        "<strong>Internship Hunter — daily digest</strong></td></tr>",
    ]

    if not rows:
        parts.append("<tr><td>No new offers in this digest.</td></tr>")
    else:
        for row in rows:
            summary = _summary(row)
            offer_url = _h(row.get("url"))
            open_url = f"{base}/offers/{_h(row.get('id'))}"
            parts.extend([
                f'<tr><td style="background:#fafafa"><strong>Score: '
                f'{_h(row.get("score"))}</strong></td></tr>',
                f"<tr><td><strong>Title:</strong> {_h(row.get('title'))}</td></tr>",
                f"<tr><td><strong>Company:</strong> {_h(row.get('company'))}</td></tr>",
                f"<tr><td><strong>Location:</strong> {_h(row.get('location'))}</td></tr>",
            ])
            if summary:
                parts.append(f"<tr><td><strong>Summary:</strong> {_h(summary)}</td></tr>")
            parts.extend([
                f'<tr><td><strong>Posting:</strong> <a href="{offer_url}">{offer_url}</a></td></tr>',
                f'<tr><td><strong>Open:</strong> <a href="{open_url}">{open_url}</a></td></tr>',
                '<tr><td style="border-bottom:1px solid #ddd"></td></tr>',
            ])

    parts.append("</table></body></html>")
    return "\n".join(parts) + "\n"


# ------------------------------------------------------------------ delivery

def _split_telegram_text(text, limit: int = TELEGRAM_LIMIT) -> list[str]:
    """Split on line boundaries where possible, never exceeding ``limit``."""
    text = "" if text is None else str(text)
    if len(text) <= limit:
        return [text] if text else []

    chunks: list[str] = []
    current = ""
    for line in text.splitlines(keepends=True):
        while len(line) > limit:
            if current:
                chunks.append(current)
                current = ""
            chunks.append(line[:limit])
            line = line[limit:]
        if len(current) + len(line) > limit:
            if current:
                chunks.append(current)
                current = ""
            if line:
                chunks.append(line)
        else:
            current += line
    if current:
        chunks.append(current)
    return chunks


def send_telegram(text, token, chat_id):
    """Send via Telegram Bot API sendMessage; split bodies over 4000 chars."""
    sent = []
    for chunk in _split_telegram_text(text):
        payload = json.dumps(
            {"chat_id": chat_id, "text": chunk}, ensure_ascii=False
        ).encode("utf-8")
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        response = urllib.request.urlopen(req, timeout=20)
        try:
            if hasattr(response, "read"):
                response.read()
        finally:
            if hasattr(response, "close"):
                response.close()
        sent.append(chunk)
    return sent


def _telegram_credentials():
    for name in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
        _load_user_env_key(name)
    token = (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
    return token, chat_id


def _email_credentials():
    for name in ("SMTP_USER", "SMTP_PASSWORD"):
        _load_user_env_key(name)
    user = (os.environ.get("SMTP_USER") or "").strip()
    password = os.environ.get("SMTP_PASSWORD") or ""
    return user, password


def _email_cfg(cfg):
    """Accept the whole config, its ``digest`` section, or an email section."""
    if not isinstance(cfg, dict):
        return {}
    digest_cfg = cfg.get("digest")
    if isinstance(digest_cfg, dict) and isinstance(digest_cfg.get("email"), dict):
        return digest_cfg["email"]
    if isinstance(cfg.get("email"), dict):
        return cfg["email"]
    return cfg


def send_email(subject, html, text, cfg):
    """Send a multipart text/HTML message with STARTTLS."""
    ec = _email_cfg(cfg)
    user, password = _email_credentials()
    to = str(ec.get("to") or "").strip()
    if not user or not password or not to:
        raise RuntimeError("SMTP_USER, SMTP_PASSWORD and digest.email.to are required")

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = user
    msg["To"] = to
    msg.set_content(text or "")
    msg.add_alternative(html or "", subtype="html")

    smtp = smtplib.SMTP(str(ec.get("smtp_host") or "smtp.gmail.com"),
                        int(ec.get("smtp_port") or 587))
    try:
        smtp.starttls()
        smtp.login(user, password)
        smtp.send_message(msg)
    finally:
        try:
            smtp.quit()
        except Exception:
            pass
    return msg


# -------------------------------------------------------------------- state

def _last_24h() -> str:
    return (datetime.now() - timedelta(hours=24)).isoformat(timespec="seconds")


def _read_last_sent() -> str:
    try:
        data = json.loads(Path(STATE_PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if isinstance(data, dict):
        value = data.get("last_sent")
        if isinstance(value, str) and value:
            return value
    return ""


def _read_sent_ids() -> set:
    try:
        data = json.loads(Path(STATE_PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return set(data.get("sent_ids") or []) if isinstance(data, dict) else set()


def _write_last_sent(value: str, sent_ids=None) -> None:
    path = Path(STATE_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    state = {"last_sent": value, "sent_ids": sorted(set(sent_ids or []) | _read_sent_ids())}
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(state, f, ensure_ascii=False)
        f.write("\n")


def _write_file(path: Path, content: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)


# ------------------------------------------------------------------- driver

def run_digest(conn, cfg, since=None, dry_run=False):
    """Write today's digest files, then deliver through enabled channels.

    The state file is updated only for a real (non-dry) run.
    """
    cfg = cfg or {}
    digest_cfg = cfg.get("digest") if isinstance(cfg, dict) else None
    if not isinstance(digest_cfg, dict):
        digest_cfg = {}

    min_score = int(digest_cfg.get("min_score", DEFAULTS["min_score"]))
    app_url = str(digest_cfg.get("app_url") or DEFAULTS["app_url"]).rstrip("/")
    send_empty = bool(digest_cfg.get("send_empty", DEFAULTS["send_empty"]))

    # Offers from the backlog are often scored days after they were found, so by default the
    # digest lists every good offer not sent before (tracked by id), not just recently found ones.
    if since:
        rows = select_digest_rows(conn, since, min_score)
    else:
        sent_before = _read_sent_ids()
        rows = [r for r in select_digest_rows(conn, "", min_score) if r["id"] not in sent_before]
    max_items = int(digest_cfg.get("max_items", 20))
    more = max(0, len(rows) - max_items)
    rows = rows[:max_items]

    today = datetime.now().date().isoformat()
    out_dir = Path(OUTPUT_DIR)
    text_path = out_dir / f"digest_{today}.txt"
    html_path = out_dir / f"digest_{today}.html"

    if rows:
        text = render_text(rows, app_url)
        body_html = render_html(rows, app_url)
        noun = "offer" if len(rows) == 1 else "offers"
        subject = f"Internship Hunter: {len(rows)} new {noun} above {min_score}"
    else:
        empty_line = f"No new offers above {min_score} today"
        text = f"Internship Hunter — daily digest\n\n{empty_line}\n"
        body_html = render_html([], app_url).replace(
            "No new offers in this digest.", _h(empty_line))
        subject = f"Internship Hunter: {empty_line}"

    if more:
        note = f"... and {more} more good offers: next digest, or open {app_url}"
        text = text.rstrip("\n") + "\n\n" + note + "\n"
        body_html = body_html.replace("</table>", f"<tr><td>{_h(note)}</td></tr></table>", 1)

    watch_offers = _watch_offers_text()
    if watch_offers:
        text = text.rstrip("\n") + "\n\nNew on lab pages\n" + watch_offers + "\n"
        block = "<tr><td><strong>New on lab pages</strong><br>" + _h(watch_offers).replace(
            "\n", "<br>") + "</td></tr>"
        body_html = body_html.replace("</table>", block + "</table>", 1)

    _write_file(text_path, text)
    _write_file(html_path, body_html)

    sent: list[str] = []
    if dry_run:
        log.info("Digest dry run: wrote %s and %s; no channels contacted",
                 text_path, html_path)
    elif not rows and not send_empty:
        log.info("Digest: %s; no channels contacted", empty_line)
    else:
        telegram_cfg = digest_cfg.get("telegram") or {}
        if telegram_cfg.get("enabled"):
            token, chat_id = _telegram_credentials()
            if not token or not chat_id:
                log.warning(
                    "Telegram digest is enabled but TELEGRAM_BOT_TOKEN or "
                    "TELEGRAM_CHAT_ID is missing; skipping Telegram")
            else:
                try:
                    send_telegram(text, token, chat_id)
                    sent.append("telegram")
                except Exception as exc:
                    log.warning("Telegram digest failed: %s", exc)

        email_cfg = digest_cfg.get("email") or {}
        if email_cfg.get("enabled"):
            user, password = _email_credentials()
            to = str(_email_cfg(cfg).get("to") or "").strip()
            if not user or not password or not to:
                log.warning(
                    "Email digest is enabled but SMTP_USER, SMTP_PASSWORD or "
                    "digest.email.to is missing; skipping email")
            else:
                try:
                    send_email(subject, body_html, text, cfg)
                    sent.append("email")
                except Exception as exc:
                    log.warning("Email digest failed: %s", exc)

    if not dry_run:
        _write_last_sent(datetime.now().isoformat(timespec="seconds"), [r["id"] for r in rows])

    return {
        "since": since,
        "rows": len(rows),
        "text_path": text_path,
        "html_path": html_path,
        "subject": subject,
        "sent": sent,
    }
