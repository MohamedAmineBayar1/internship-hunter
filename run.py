"""Internship Hunter — find AI/ML internships in Europe, score them, tailor your CV.

  python run.py search              scrape + filter + AI score + Excel tracker
  python run.py search --no-ai      same, without AI scoring
  python run.py search --all-queries  ignore the unproductive-query skip
  python run.py queries             show per-query yield and skip status
  python run.py score               AI score the kept backlog, then export
  python run.py rescore --min-score 60  rescore top kept matches
  python run.py watch [--dry-run]  check lab career pages for new offer links
  python run.py show ID             print a posting (to tailor it in a Claude chat)
  python run.py render ID docs.json build the .docx files from chat-written JSON
  python run.py list                show the best matches in the terminal
  python run.py tailor ID [ID ...]  tailored CV + cover letter for these jobs
  python run.py tailor --top 3      ... for the 3 best new matches
  python run.py status ID applied   update a job's status
  python run.py digest [--since ISO] [--min-score N] [--dry-run]
                                    email / Telegram digest of new top offers
"""
import argparse
import re
import json
import logging
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

from hunter import db, filters
from hunter.documents import export_tracker, save_application
from hunter.prerank import order_for_scoring

ROOT = Path(__file__).resolve().parent
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")
logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger("hunter")
for noisy in ("JobSpy", "httpx", "httpx2", "urllib3", "google_genai", "google_genai.models"):
    logging.getLogger(noisy).setLevel(logging.ERROR)


def load_cfg():
    with open(ROOT / "config.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def make_claude(cfg):
    from hunter.ai import Claude, load_cv
    return Claude(cfg, load_cv(ROOT / cfg["cv_path"]))


def make_scorer(cfg):
    from hunter.ai import load_cv, make_scorer as _make
    return _make(cfg, load_cv(ROOT / cfg["cv_path"]))


def maybe_send_digest(conn, cfg):
    """Best-effort digest after search/score; a failure never fails the run."""
    if not (cfg.get("digest") or {}).get("enabled"):
        return
    try:
        from hunter import digest
        result = digest.run_digest(conn, cfg)
        log.info("Digest: %d offer(s) → %s", result["rows"], result["html_path"])
    except Exception as e:
        log.warning("Digest failed (search/score still complete): %s", e)


def cmd_watch(args, cfg):
    from hunter import watch
    changes = watch.run_watch(dry_run=args.dry_run)
    log.info("Watch: %d lab page(s) checked", len(changes))
    print(watch.render_report(changes), end="")


def cmd_digest(args, cfg):
    from hunter import digest
    run_cfg = dict(cfg)
    digest_cfg = dict(cfg.get("digest") or {})
    if args.min_score is not None:
        digest_cfg["min_score"] = args.min_score
    run_cfg["digest"] = digest_cfg
    conn = db.connect()
    try:
        result = digest.run_digest(conn, run_cfg, since=args.since, dry_run=args.dry_run)
    finally:
        conn.close()
    log.info("Digest: %d offer(s), sent via: %s, %s", result["rows"], ", ".join(result["sent"]) or "nothing", result["html_path"])


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def apply_visa_rule(fit, job: dict, cfg) -> None:
    """Cap the score for postings that exclude sponsorship, but only when the model quotes the
    restricting sentence and that quote is really in the posting (guards against over-reading)."""
    if fit.visa_sponsorship != "not_offered":
        return
    quote = _norm(getattr(fit, "visa_evidence", ""))
    if len(quote) < 15 or quote not in _norm(job.get("description")):
        fit.visa_sponsorship = "unknown"
        fit.gaps = [g for g in fit.gaps if "visa" not in g.lower() and "sponsor" not in g.lower()]
        return
    if cfg["rules"].get("need_visa_sponsorship"):
        fit.fit_score = min(fit.fit_score, 15)


def score_rows(conn, cfg, rows):
    from hunter.ai import QuotaExhausted
    if not rows:
        return
    scorer = make_scorer(cfg)
    batch_size = cfg["ai"].get("batch_size", 8)
    total = len(rows)
    done = 0
    for start in range(0, total, batch_size):
        batch = rows[start:start + batch_size]
        try:
            fits = scorer.score_batch([dict(r) for r in batch])
        except QuotaExhausted as e:
            log.warning("     %s", e)
            break
        except Exception as e:
            log.warning("     batch failed at %d-%d: %s", start + 1, start + len(batch), e)
            continue
        for r in batch:
            done += 1
            fit = fits.get(str(r["id"]))
            if fit is None:
                log.warning("     [%d/%d] missing result for %s", done, total, r["id"])
                continue
            apply_visa_rule(fit, dict(r), cfg)
            db.save_ai(conn, r["id"], fit.fit_score, fit.model_dump())
            log.info("     [%d/%d] %3d  %s — %s", done, total, fit.fit_score, r["title"][:50], r["company"])
        conn.commit()


def _collect_boards(cfg, args, conn):
    from hunter.scrape import collect
    # Runs in a worker thread: let collect() open its own SQLite connection
    # (a connection cannot be shared across threads).
    return collect(cfg, max_queries=args.max_queries, with_query_stats=True,
                   all_queries=getattr(args, "all_queries", False))


def _collect_extras(cfg):
    from hunter.sources import collect_extra
    return collect_extra(cfg)


def cmd_search(args, cfg):
    conn = db.connect()

    log.info("1/3  Searching job boards ...")
    extras_enabled = not args.no_extra and bool(cfg.get("sources"))
    with ThreadPoolExecutor(max_workers=2) as pool:
        board_future = pool.submit(_collect_boards, cfg, args, conn)
        extra_future = pool.submit(_collect_extras, cfg) if extras_enabled else None
        try:
            jobs, by_query = board_future.result()
        except Exception as e:  # never lose the other half of the collection
            log.warning("     board collection failed: %s", str(e)[:150])
            jobs, by_query = [], {}
        extra_jobs = []
        if extra_future is not None:
            try:
                extra_jobs = extra_future.result()
            except Exception as e:
                log.warning("     extra sources failed: %s", str(e)[:150])
        if extras_enabled:
            log.info("     LinkedIn/Indeed: %d postings. Extra sources: %d postings",
                     len(jobs), len(extra_jobs))
        else:
            log.info("     LinkedIn/Indeed: %d postings. Extra sources skipped", len(jobs))

    all_jobs = jobs + extra_jobs
    new_ids = set()
    for j in all_jobs:
        if not j["title"]:
            continue
        if db.insert_if_new(conn, j):
            new_ids.add(db.job_id(j["title"], j["company"], j["url"]))
    conn.commit()
    log.info("     %d postings fetched, %d new", len(all_jobs), len(new_ids))

    log.info("2/3  Applying internship rules ...")
    pending = conn.execute("SELECT * FROM jobs WHERE rule_status IS NULL").fetchall()
    kept = 0
    for r in pending:
        status, notes, dur, start = filters.evaluate(dict(r), cfg["rules"])
        kept += status == "keep"
        conn.execute("UPDATE jobs SET rule_status=?, rule_notes=?, duration_hint=?, start_hint=? WHERE id=?",
                     (status, notes, dur, start, r["id"]))
    conn.commit()
    log.info("     %d of %d new postings pass the rules", kept, len(pending))

    if by_query:
        kept_ids = {r["id"] for r in conn.execute("SELECT id FROM jobs WHERE rule_status='keep'")}
        kept_new = kept_ids & new_ids
        fetched = {key: len(rows) for key, rows in by_query.items()}
        new_kept = {
            key: len({db.job_id(r["title"], r["company"], r["url"]) for r in rows} & kept_new)
            for key, rows in by_query.items()
        }
        db.record_query_stats(conn, fetched, new_kept)
        conn.commit()

    if not args.no_ai:
        to_score = conn.execute(
            "SELECT * FROM jobs WHERE rule_status='keep' AND score IS NULL").fetchall()
        to_score = order_for_scoring(to_score, cfg, cfg["ai"]["max_jobs_to_score_per_run"])
        provider = cfg["ai"].get("scoring_provider", "gemini")
        log.info("3/3  Scoring %d postings with %s ...", len(to_score), provider)
        score_rows(conn, cfg, to_score)
    else:
        log.info("3/3  Skipping AI scoring (--no-ai)")

    path = export_tracker(conn, cfg["ai"]["min_fit_score_to_show"])
    log.info("\nTracker saved: %s", path)
    cmd_list(argparse.Namespace(limit=10), cfg)
    if (cfg.get("watch") or {}).get("enabled"):
        try:  # watch is best-effort; it must never fail a search
            cmd_watch(argparse.Namespace(dry_run=False), cfg)
        except Exception as e:
            log.warning("Watch failed (search still complete): %s", e)
    maybe_send_digest(conn, cfg)


def cmd_score(args, cfg):
    conn = db.connect()
    to_score = conn.execute(
        "SELECT * FROM jobs WHERE rule_status='keep' AND score IS NULL").fetchall()
    to_score = order_for_scoring(to_score, cfg, cfg["ai"]["max_jobs_to_score_per_run"])
    provider = cfg["ai"].get("scoring_provider", "gemini")
    log.info("Scoring %d postings with %s ...", len(to_score), provider)
    score_rows(conn, cfg, to_score)
    path = export_tracker(conn, cfg["ai"]["min_fit_score_to_show"])
    log.info("\nTracker saved: %s", path)
    cmd_list(argparse.Namespace(limit=10), cfg)
    maybe_send_digest(conn, cfg)


def cmd_rescore(args, cfg):
    conn = db.connect()
    sql = ("SELECT * FROM jobs WHERE rule_status='keep' AND score >= ? "
           "ORDER BY score DESC")
    params = [args.min_score]
    if args.limit:
        sql += " LIMIT ?"
        params.append(args.limit)
    rows = conn.execute(sql, params).fetchall()
    provider = cfg["ai"].get("scoring_provider", "gemini")
    log.info("Rescoring %d postings (min_score=%s) with %s ...", len(rows), args.min_score, provider)
    score_rows(conn, cfg, rows)
    path = export_tracker(conn, cfg["ai"]["min_fit_score_to_show"])
    log.info("\nTracker saved: %s", path)
    cmd_list(argparse.Namespace(limit=10), cfg)


def cmd_queries(args, cfg):
    conn = db.connect()
    summary = db.query_stats_summary(conn)
    if not summary:
        print("No query stats yet. Run:  python run.py search")
        return
    plan = db.plan_query_keys(conn, [r["query_key"] for r in summary], cfg)
    skipped = set(plan.skipped)
    print(f"\n{'query_key':<52}{'runs':>6}{'fetched':>9}{'new_kept':>10}  skipped")
    for r in summary:  # already sorted by new_kept, worst first
        flag = "yes" if r["query_key"] in skipped else "no"
        print(f"{r['query_key']:<52}{r['runs']:>6}{r['fetched']:>9}{r['new_kept']:>10}  {flag}")


def cmd_list(args, cfg):
    conn = db.connect()
    rows = conn.execute(
        """SELECT * FROM jobs WHERE rule_status='keep' AND status NOT IN ('ignored','rejected')
           AND (score IS NULL OR score >= ?) ORDER BY score IS NULL, score DESC LIMIT ?""",
        (cfg["ai"]["min_fit_score_to_show"], args.limit)).fetchall()
    if not rows:
        print("No matches yet. Run:  python run.py search")
        return
    print(f"\n{'ID':<11}{'Score':>5}  {'Status':<11} Title — Company (Location)")
    for r in rows:
        score = "-" if r["score"] is None else r["score"]
        print(f"{r['id']:<11}{score:>5}  {r['status']:<11} {r['title'][:55]} — {r['company']} ({r['location']})")
    print("\nTailor documents with:  python run.py tailor <ID>")


def cmd_tailor(args, cfg):
    conn = db.connect()
    if args.top:
        ids = [r["id"] for r in conn.execute(
            "SELECT id FROM jobs WHERE rule_status='keep' AND status IN ('new','shortlisted') AND score IS NOT NULL "
            "ORDER BY score DESC LIMIT ?", (args.top,))]
    else:
        ids = args.ids
    if not ids:
        sys.exit("Give job IDs (see `python run.py list`) or --top N")
    claude = make_claude(cfg)
    for jid in ids:
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
        if not row:
            log.warning("Unknown job id %s", jid)
            continue
        log.info("Tailoring for %s — %s ...", row["title"], row["company"])
        try:
            docs = claude.tailor(dict(row))
        except Exception as e:
            log.warning("  failed: %s", e)
            continue
        folder = save_application(docs, dict(row))
        conn.execute("UPDATE jobs SET status='shortlisted' WHERE id=? AND status='new'", (jid,))
        conn.commit()
        log.info("  saved to %s", folder)
        for w in docs.honesty_warnings:
            log.info("  ! you don't meet: %s", w)
    export_tracker(conn, cfg["ai"]["min_fit_score_to_show"])


def cmd_show(args, cfg):
    row = db.connect().execute("SELECT * FROM jobs WHERE id=?", (args.id,)).fetchone()
    if not row:
        sys.exit("Unknown id.")
    ai = json.loads(row["ai_json"]) if row["ai_json"] else {}
    print(f"# {row['title']} — {row['company']}\n{row['location']} | {row['url']}")
    if ai:
        print(f"Score {row['score']}: {ai.get('summary')}\nGaps: {'; '.join(ai.get('gaps', []))}")
    print("\n" + (row["description"] or "(no description)"))


def cmd_render(args, cfg):
    """Turn a TailoredDocs JSON (written in a Claude chat) into .docx files."""
    from hunter.ai import TailoredDocs
    conn = db.connect()
    row = conn.execute("SELECT * FROM jobs WHERE id=?", (args.id,)).fetchone()
    if not row:
        sys.exit("Unknown id.")
    docs = TailoredDocs.model_validate_json(Path(args.json).read_text(encoding="utf-8"))
    folder = save_application(docs, dict(row))
    conn.execute("UPDATE jobs SET status='shortlisted' WHERE id=? AND status='new'", (args.id,))
    conn.commit()
    export_tracker(conn, cfg["ai"]["min_fit_score_to_show"])
    print(f"Saved to {folder}")


def cmd_status(args, cfg):
    conn = db.connect()
    if args.status not in db.STATUSES:
        sys.exit(f"Status must be one of: {', '.join(db.STATUSES)}")
    n = conn.execute("UPDATE jobs SET status=? WHERE id=?", (args.status, args.id)).rowcount
    conn.commit()
    print("Updated." if n else "Unknown id.")
    export_tracker(conn, cfg["ai"]["min_fit_score_to_show"])


def cmd_applicants(args, cfg):
    import time
    import requests
    from hunter.applicants import parse_applicants
    conn = db.connect()
    rows = conn.execute("SELECT id,url FROM jobs WHERE site='linkedin' AND rule_status='keep' AND applicants_text IS NULL ORDER BY date_posted DESC LIMIT ?", (args.limit,)).fetchall()
    done = 0
    for row in rows:
        try:
            response = requests.get(row["url"], headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"}, timeout=20)
            if response.status_code == 429:
                print(f"HTTP 429; completed {done} rows")
                break
            response.raise_for_status()
            text, count = parse_applicants(response.text)
            conn.execute("UPDATE jobs SET applicants_text=?, applicants=? WHERE id=?", (text or "", count, row["id"]))
            conn.commit()
            done += 1
            print(f"[{done}/{len(rows)}] {row['id']}: {text or 'no caption'}")
        except Exception as exc:
            print(f"Stopped after {done} rows: {exc}")
            break
        if done < len(rows): time.sleep(4)
    print(f"Completed {done} rows")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("search")
    s.add_argument("--no-ai", action="store_true", help="skip Claude scoring")
    s.add_argument("--max-queries", type=int, help="limit number of board queries (for testing)")
    s.add_argument("--no-extra", action="store_true", help="only LinkedIn/Indeed (skip EuroJobs, FreeHire, company pages, HelloWork, Adzuna)")
    s.add_argument("--all-queries", action="store_true", help="run every board query (ignore the unproductive-query skip)")
    q = sub.add_parser("queries", help="show per-board-query yield and skip status")
    sc = sub.add_parser("score")
    l = sub.add_parser("list")
    l.add_argument("--limit", type=int, default=25)
    rs = sub.add_parser("rescore")
    rs.add_argument("--min-score", type=int, default=60)
    rs.add_argument("--limit", type=int)
    t = sub.add_parser("tailor")
    t.add_argument("ids", nargs="*")
    t.add_argument("--top", type=int)
    sh = sub.add_parser("show")
    sh.add_argument("id")
    rd = sub.add_parser("render")
    rd.add_argument("id")
    rd.add_argument("json")
    st = sub.add_parser("status")
    st.add_argument("id")
    st.add_argument("status")
    app = sub.add_parser("applicants")
    app.add_argument("--limit", type=int, default=100)
    w = sub.add_parser("watch", help="check lab career pages for new offer links")
    w.add_argument("--dry-run", action="store_true", help="check without saving state or report")
    dg = sub.add_parser("digest", help="email/Telegram digest of new top offers")
    dg.add_argument("--since", help="only offers found at or after this ISO timestamp")
    dg.add_argument("--min-score", type=int, help="minimum score (default: digest.min_score)")
    dg.add_argument("--dry-run", action="store_true",
                    help="write files only; do not send or update state")
    args = p.parse_args()
    cfg = load_cfg()
    {"applicants": cmd_applicants, "search": cmd_search, "score": cmd_score, "rescore": cmd_rescore,
     "queries": cmd_queries, "list": cmd_list, "tailor": cmd_tailor, "status": cmd_status,
     "show": cmd_show, "render": cmd_render, "watch": cmd_watch, "digest": cmd_digest}[args.cmd](args, cfg)


if __name__ == "__main__":
    main()
