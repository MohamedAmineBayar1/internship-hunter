"""Local FastAPI service for the Internship Hunter web interface."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import yaml
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from hunter import db
from api.geo import country_of, detect_language, normalize_language
from api import targets as targets_data
from hunter.documents import export_tracker

ROOT = Path(__file__).resolve().parent.parent
APPLICATIONS = ROOT / "output" / "applications"
RUN_LOG = ROOT / "output" / "last_run.log"
DIST = ROOT / "web" / "dist"
app = FastAPI(title="Internship Hunter")


class StatusUpdate(BaseModel):
    status: str


class CvUpdate(BaseModel):
    text: str


class RunRequest(BaseModel):
    kind: str
    quick: bool = False


class RunManager:
    """Owns the single child process and log handle for a run."""

    def __init__(self) -> None:
        self.process: subprocess.Popen[str] | None = None
        self.log_handle: Any = None
        self.lock = threading.Lock()

    def start(self, kind: str, quick: bool) -> None:
        with self.lock:
            if self.process is not None and self.process.poll() is None:
                raise HTTPException(status_code=409, detail="A run is already in progress")
            RUN_LOG.parent.mkdir(parents=True, exist_ok=True)
            self.log_handle = RUN_LOG.open("w", encoding="utf-8")
            args = [sys.executable, "run.py", "search"]
            if kind == "score":
                args.extend(["--max-queries", "0", "--no-extra"])
            elif quick:
                args.extend(["--max-queries", "20"])
            self.process = subprocess.Popen(
                args,
                cwd=ROOT,
                stdout=self.log_handle,
                stderr=subprocess.STDOUT,
                text=True,
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )

    def is_running(self) -> bool:
        return self.process is not None and self.process.poll() is None


run_manager = RunManager()


def load_config() -> dict[str, Any]:
    return yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))


def application_folder(job_id: str) -> Path | None:
    if not APPLICATIONS.exists():
        return None
    matches = [path for path in APPLICATIONS.iterdir()
               if path.is_dir() and path.name.startswith(f"{job_id}_")]
    return sorted(matches)[0] if matches else None


def job_rows() -> list[dict[str, Any]]:
    connection = db.connect()
    try:
        rows = connection.execute("SELECT * FROM jobs").fetchall()
        result: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            ai = json.loads(item.pop("ai_json") or "{}")
            item.update(ai)
            location = item.get("location") or ""
            parts = [part.strip() for part in location.split(",")]
            item["city"] = parts[0] if parts else ""
            item["country"] = country_of(location)
            item["posting_language"] = normalize_language(item.get("posting_language") or "") or detect_language(f"{item.get('title', '')} {item.get('description', '')}")
            folder = application_folder(item["id"])
            item["has_docs"] = folder is not None
            item["files"] = sorted(path.name for path in folder.iterdir() if path.is_file()) if folder else []
            item["board_status"] = board_status(item)
            result.append(item)
        return result
    finally:
        connection.close()


def board_status(job: dict[str, Any]) -> str:
    status = job.get("status")
    visa = job.get("visa_sponsorship") or "unknown"
    score = job.get("score") or 0
    if status == "interview":
        return "Interview"
    if status == "applied":
        return "Applied"
    if job.get("has_docs"):
        return "Documents ready"
    # Most postings never mention visas, so "unknown" must not block "Apply today".
    if score >= 75 and status in {"new", "shortlisted"} and visa != "not_offered":
        return "Apply today"
    return ""


def filtered_jobs(
    min_score: int = 55,
    include_unscored: bool = True,
    statuses: str = "",
    country: str = "",
    language: str = "",
    hide_no_visa: bool = False,
    research_only: bool = False,
    q: str = "",
    show_filtered_out: bool = False,
    posted_within_days: int = 1,
) -> list[dict[str, Any]]:
    selected_statuses = {value for value in statuses.split(",") if value}
    results = []
    for job in job_rows():
        score = job.get("score")
        if not show_filtered_out and job.get("rule_status") != "keep":
            continue
        if score is None and not include_unscored or score is not None and score < min_score:
            continue
        if posted_within_days and (not job.get("date_posted") or job["date_posted"] < (datetime.now().date() - timedelta(days=posted_within_days)).isoformat()):
            continue
        if selected_statuses and job.get("status") not in selected_statuses:
            continue
        if country and country != job.get("country", ""):
            continue
        if language and language != str(job.get("posting_language") or ""):
            continue
        if hide_no_visa and job.get("visa_sponsorship") == "not_offered":
            continue
        if research_only and not job.get("research_oriented"):
            continue
        searchable = f"{job.get('title', '')} {job.get('company', '')} {job.get('city', '')}"
        if q and q.casefold() not in searchable.casefold():
            continue
        results.append(job)
    return results


@app.get("/api/jobs")
def jobs(
    min_score: int = 55,
    include_unscored: bool = True,
    statuses: str = "",
    country: str = "",
    language: str = "",
    hide_no_visa: bool = False,
    research_only: bool = False,
    q: str = "",
    show_filtered_out: bool = False,
    posted_within_days: int = 1,
) -> list[dict[str, Any]]:
    return filtered_jobs(min_score, include_unscored, statuses, country, language,
                         hide_no_visa, research_only, q, show_filtered_out, posted_within_days)


@app.get("/api/filters")
def filters() -> dict[str, Any]:
    rows = [j for j in job_rows() if j.get("rule_status") == "keep"]
    return {"countries": [{"value": k, "count": v} for k, v in Counter(j["country"] for j in rows).most_common()],
            "languages": [{"value": k, "count": v} for k, v in Counter(j["posting_language"] for j in rows if j.get("posting_language")).most_common()]}


@app.get("/api/targets")
def targets() -> list[dict[str, Any]]:
    return targets_data.organisations(job_rows())


@app.get("/api/targets/summary")
def targets_summary() -> dict[str, Any]:
    return targets_data.summary()


@app.get("/api/board")
def board() -> list[dict[str, Any]]:
    visible = [job for job in job_rows()
               if job.get("rule_status") == "keep"
               and job.get("status") not in {"ignored", "rejected"}
               and job["board_status"]]
    return sorted(visible, key=lambda job: (job.get("score") or 0), reverse=True)[:8]


@app.get("/api/jobs/{job_id}")
def detail(job_id: str) -> dict[str, Any]:
    job = next((item for item in job_rows() if item["id"] == job_id), None)
    if job is None:
        raise HTTPException(status_code=404, detail="Offer not found")
    connection = db.connect()
    try:
        row = connection.execute("SELECT description FROM jobs WHERE id=?", (job_id,)).fetchone()
        job["description"] = row["description"] if row else ""
    finally:
        connection.close()
    return job


@app.patch("/api/jobs/{job_id}")
def update_status(job_id: str, payload: StatusUpdate) -> dict[str, Any]:
    if payload.status not in db.STATUSES:
        raise HTTPException(status_code=422, detail="Unknown status")
    connection = db.connect()
    try:
        updated = connection.execute("UPDATE jobs SET status=? WHERE id=?", (payload.status, job_id))
        if not updated.rowcount:
            raise HTTPException(status_code=404, detail="Offer not found")
        connection.commit()
        export_tracker(connection, load_config()["ai"]["min_fit_score_to_show"])
    finally:
        connection.close()
    return detail(job_id)


@app.get("/api/applications")
def applications() -> list[dict[str, Any]]:
    by_id = {job["id"]: job for job in job_rows()}
    result = []
    if not APPLICATIONS.exists():
        return result
    for folder in sorted(path for path in APPLICATIONS.iterdir() if path.is_dir()):
        job_id = folder.name.split("_", 1)[0]
        job = by_id.get(job_id, {})
        result.append({
            "folder": folder.name,
            "jobid": job_id,
            "title": job.get("title", folder.name),
            "company": job.get("company", ""),
            "status": job.get("status", "new"),
            "files": sorted(path.name for path in folder.iterdir() if path.is_file()),
        })
    return result


@app.get("/api/files/{job_id}/{filename:path}")
def download_file(job_id: str, filename: str) -> FileResponse:
    folder = application_folder(job_id)
    if folder is None or not folder.name.startswith(f"{job_id}_"):
        raise HTTPException(status_code=404, detail="File not found")
    base = folder.resolve()
    target = (base / filename).resolve()
    if not target.is_relative_to(base) or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(target, filename=target.name)


@app.get("/api/cv")
def get_cv() -> dict[str, str]:
    path = (ROOT / load_config()["cv_path"]).resolve()
    return {"text": path.read_text(encoding="utf-8") if path.exists() else ""}


@app.put("/api/cv")
def save_cv(payload: CvUpdate) -> dict[str, bool]:
    path = (ROOT / load_config()["cv_path"]).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(payload.text, encoding="utf-8")
    return {"saved": True}


@app.post("/api/runs")
def start_run(payload: RunRequest) -> dict[str, bool]:
    if payload.kind not in {"search", "score"}:
        raise HTTPException(status_code=422, detail="kind must be search or score")
    run_manager.start(payload.kind, payload.quick)
    return {"started": True}


@app.get("/api/runs/current")
def current_run() -> dict[str, Any]:
    modified = datetime.fromtimestamp(RUN_LOG.stat().st_mtime).astimezone().isoformat(timespec="minutes") if RUN_LOG.exists() else None
    tail = RUN_LOG.read_text(encoding="utf-8", errors="replace")[-8000:] if RUN_LOG.exists() else ""
    return {"running": run_manager.is_running(), "log_tail": tail, "last_run_at": modified}


@app.get("/api/stats")
def stats() -> dict[str, Any]:
    jobs = job_rows()
    reasons = Counter()
    for job in jobs:
        if job.get("rule_status") == "reject":
            note = (job.get("rule_notes") or "Other").strip()
            reason = note.split(" (", 1)[0].strip()
            if reason.lower().startswith("duration"):
                reason = "duration"
            elif reason.lower().startswith("title contains"):
                reason = "title contains"
            else:
                reason = re.sub(r"\s*\d+(?:\.\d+)?\s*", " ", reason).strip(" <>=:-")
            reasons[reason or "Other"] += 1
    buckets = {label: 0 for label in ("0-20", "20-40", "40-55", "55-75", "75-90", "90-100")}
    for job in jobs:
        score = job.get("score")
        if score is None:
            continue
        bucket = "0-20" if score <= 20 else "20-40" if score <= 40 else "40-55" if score <= 55 else "55-75" if score <= 75 else "75-90" if score <= 90 else "90-100"
        buckets[bucket] += 1
    return {
        "statuses": {status: sum(job.get("status") == status for job in jobs) for status in db.STATUSES},
        "filtered": dict(reasons),
        "scores": buckets,
    }


if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str) -> FileResponse:
        if path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not found")
        requested = (DIST / path).resolve()
        if not requested.is_relative_to(DIST.resolve()):
            raise HTTPException(status_code=404, detail="Not found")
        return FileResponse(requested if requested.is_file() else DIST / "index.html")
