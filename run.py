"""Internship Hunter — find AI/ML internships in Europe, score them, tailor your CV.

  python run.py search              scrape + filter + AI score + Excel tracker
  python run.py search --no-ai      same, without AI scoring
  python run.py show ID             print a posting (to tailor it in a Claude chat)
  python run.py render ID docs.json build the .docx files from chat-written JSON
  python run.py list                show the best matches in the terminal
  python run.py tailor ID [ID ...]  tailored CV + cover letter for these jobs
  python run.py tailor --top 3      ... for the 3 best new matches
  python run.py status ID applied   update a job's status
"""
import argparse
import json
import logging
import sys
from pathlib import Path

import yaml

from hunter import db, filters
from hunter.documents import export_tracker, save_application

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


def cmd_search(args, cfg):
    from hunter.scrape import collect
    conn = db.connect()

    log.info("1/3  Searching job boards ...")
    jobs = collect(cfg, max_queries=args.max_queries)
    if not args.no_extra and cfg.get("sources"):
        from hunter.sources import collect_extra
        log.info("     LinkedIn/Indeed: %d postings. Extra sources ...", len(jobs))
        jobs += collect_extra(cfg)
    new = sum(db.insert_if_new(conn, j) for j in jobs if j["title"])
    conn.commit()
    log.info("     %d postings fetched, %d new", len(jobs), new)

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

    if not args.no_ai:
        to_score = conn.execute(
            "SELECT * FROM jobs WHERE rule_status='keep' AND score IS NULL ORDER BY found_at DESC LIMIT ?",
            (cfg["ai"]["max_jobs_to_score_per_run"],)).fetchall()
        provider = cfg["ai"].get("scoring_provider", "gemini")
        log.info("3/3  Scoring %d postings with %s ...", len(to_score), provider)
        if to_score:
            from hunter.ai import QuotaExhausted
            scorer = make_scorer(cfg)
            for i, r in enumerate(to_score, 1):
                try:
                    fit = scorer.score(dict(r))
                    if fit.visa_sponsorship == "not_offered" and cfg["rules"].get("need_visa_sponsorship"):
                        fit.fit_score = min(fit.fit_score, 15)
                    db.save_ai(conn, r["id"], fit.fit_score, fit.model_dump())
                    conn.commit()
                    log.info("     [%d/%d] %3d  %s — %s", i, len(to_score), fit.fit_score, r["title"][:50], r["company"])
                except QuotaExhausted as e:
                    log.warning("     %s", e)
                    break
                except Exception as e:
                    log.warning("     [%d/%d] failed for %s: %s", i, len(to_score), r["id"], e)
    else:
        log.info("3/3  Skipping AI scoring (--no-ai)")

    path = export_tracker(conn, cfg["ai"]["min_fit_score_to_show"])
    log.info("\nTracker saved: %s", path)
    cmd_list(argparse.Namespace(limit=10), cfg)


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
    l = sub.add_parser("list")
    l.add_argument("--limit", type=int, default=25)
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
    args = p.parse_args()
    cfg = load_cfg()
    {"applicants": cmd_applicants, "search": cmd_search, "list": cmd_list, "tailor": cmd_tailor, "status": cmd_status,
     "show": cmd_show, "render": cmd_render}[args.cmd](args, cfg)


if __name__ == "__main__":
    main()
