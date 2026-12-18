import { useEffect, useState } from "react";
import { fileUrl, getJob, setStatus } from "../api";
import type { Job, JobDetail, JobStatus } from "../types";

const statusOptions: JobStatus[] = ["new", "shortlisted", "applied", "interview", "offer", "rejected", "ignored"];
function applicantCount(text: string | null, number: number | null) {
  if (/over|plus de|mehr als/i.test(text || "")) return `${number ?? 200}+`;
  if (/first 25|premiers 25/i.test(text || "")) return "<25";
  return number == null ? null : String(number);
}

const SOURCE_LABELS: Record<string, string> = {
  linkedin: "LinkedIn", indeed: "Indeed", eurojobs: "EuroJobs", freehire: "FreeHire", hellowork: "HelloWork",
  adzuna: "Adzuna", glassdoor: "Glassdoor", google: "Google Jobs",
};

function sourceLabel(site: string | null | undefined) {
  if (!site) return "Job board";
  if (site.startsWith("company:")) return "Company careers page";
  return SOURCE_LABELS[site.split("/")[0]] ?? site;
}

function postedText(value: string | null) {
  if (!value) return null;
  const posted = new Date(`${value}T00:00:00`);
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const days = Math.round((today.getTime() - posted.getTime()) / 86400000);
  return days <= 0 ? "Posted today" : days === 1 ? "Posted yesterday" : `Posted ${days} days ago`;
}

export function OfferDetail({ job, onChange, notify }: { job: Job | null; onChange: (job: JobDetail) => void; notify: (message: string) => void }) {
  const [detail, setDetail] = useState<JobDetail | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!job) { setDetail(null); return; }
    let active = true;
    getJob(job.id).then((value) => { if (active) { setDetail(value); setError(""); } }).catch((reason: Error) => { if (active) setError(`Could not load this offer: ${reason.message}`); });
    return () => { active = false; };
  }, [job?.id]);
  if (!job) return <section className="detail-sheet detail-placeholder"><h2>Select a job</h2><p>Choose an offer to see its fit assessment and details.</p></section>;
  if (error) return <section className="detail-sheet error-state" role="alert">{error} <button className="text-button" onClick={() => { setError(""); setDetail(null); getJob(job.id).then((value) => { setDetail(value); onChange(value); }).catch((reason: Error) => setError(reason.message)); }}>Retry</button></section>;
  if (!detail) return <section className="detail-sheet" aria-busy="true"><div className="skeleton-line" /><div className="skeleton-line short" /><div className="skeleton-card" /></section>;
  const blockers = [...(detail.gaps ?? [])];
  if (detail.visa_sponsorship === "not_offered") blockers.unshift("Visa sponsorship is not offered");
  if (detail.start_window_match === "no" || detail.start_window_match === false) blockers.unshift("Start date is outside your window");
  if (detail.duration_ok === false) blockers.unshift("Internship is shorter than your minimum");
  const documents = detail.files;
  const cvDocument = documents.find((name) => name.toLowerCase().endsWith(".docx")) ?? documents[0];
  const copyTailor = async () => {
    const text = `tailor my CV and cover letter for job ${detail.id}`;
    try { await navigator.clipboard.writeText(text); notify("Tailoring request copied"); } catch { notify("Could not copy the tailoring request"); }
  };
  const changeStatus = async (status: string) => {
    const previous = detail;
    const optimistic = { ...detail, status: status as JobStatus };
    setDetail(optimistic); onChange(optimistic);
    try { const updated = await setStatus(detail.id, status); setDetail(updated); onChange(updated); notify(`Marked ${status}`); }
    catch (reason) { setDetail(previous); onChange(previous); notify(`Could not update status: ${(reason as Error).message}`); }
  };
  const visaText = detail.visa_sponsorship === "offered" ? "Visa offered" : detail.visa_sponsorship === "not_offered" ? "No visa" : "Visa unknown";
  const visaClass = detail.visa_sponsorship === "offered" ? "ok" : detail.visa_sponsorship === "not_offered" ? "danger" : "muted";
  return <article className="detail-sheet">
    <div className="detail-heading"><div><h1>{detail.title}</h1><p>{detail.company}</p><p className="location">⌖ {detail.location || [detail.city, detail.country].filter(Boolean).join(", ")}</p></div>
      <div className="detail-links"><span className="chip">{sourceLabel(detail.site)}</span>{detail.url && <a className="chip" href={detail.url} target="_blank" rel="noreferrer">View ↗</a>}</div></div>
    <div className="fact-line"><span><i className="dot blue" />{detail.status}</span><span className={visaClass}><i className="dot" />{visaText}</span><span><i className="dot muted-dot" />{detail.duration_months ? `${detail.duration_months} months` : detail.duration_hint ? `Duration: ${detail.duration_hint}` : "Duration not stated"}</span><span><i className="dot muted-dot" />{detail.start_period && detail.start_period !== "not stated" ? `Starts ${detail.start_period}` : detail.start_hint ? `Starts ${detail.start_hint}` : "Start not stated"}</span>{postedText(detail.date_posted) && <span><i className="dot muted-dot" />{postedText(detail.date_posted)}</span>}{applicantCount(detail.applicants_text, detail.applicants) && <span><i className="dot muted-dot" />{applicantCount(detail.applicants_text, detail.applicants)} applicants</span>}</div>
    <div className="score-meter"><div className="score-track"><span style={{ width: `${Math.max(0, Math.min(100, detail.score ?? 0))}%` }} /></div><strong>{detail.score ?? "—"}</strong></div>
    <div className="detail-actions">{detail.url && <a className="button secondary" href={detail.url} target="_blank" rel="noreferrer">Open listing</a>}<button className="button secondary" onClick={() => void changeStatus("ignored")}>Skip</button>{detail.has_docs && cvDocument ? <a className="button primary" href={fileUrl(detail.id, cvDocument)} download>Download CV</a> : <button className="button primary" onClick={() => void changeStatus("shortlisted")}>Shortlist</button>}</div>
    {detail.has_docs && <section className="documents"><h3>Documents</h3>{documents.map((name) => <a href={fileUrl(detail.id, name)} download key={name}>{name}</a>)}</section>}
    <label className="status-control">Status<select value={detail.status} onChange={(event) => void changeStatus(event.target.value)}>{statusOptions.map((status) => <option key={status} value={status}>{status}</option>)}</select></label>
    <section className="fit-card"><h2>Fit assessment</h2><p className="verdict">{detail.summary || "No AI summary is available for this offer yet."}</p><div className="detail-columns"><section><h3>Strengths</h3>{detail.matching_strengths?.length ? <ul>{detail.matching_strengths.map((item) => <li key={item}>{item}</li>)}</ul> : <p className="muted">No matching strengths recorded.</p>}</section><section className="blockers"><h3>Gaps</h3>{blockers.length ? <ul>{blockers.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}</ul> : <p className="muted">No known gaps.</p>}</section></div>
      {detail.key_requirements?.length ? <div><h3>Key requirements</h3><ul>{detail.key_requirements.map((item) => <li key={item}>{item}</li>)}</ul></div> : null}
      {detail.rule_notes && <p className="rule-notes">Filter notes: {detail.rule_notes}</p>}
    </section>
    {!detail.has_docs && <div className="tailor-hint"><span>To tailor your CV, ask Claude: tailor my CV and cover letter for job {detail.id}</span><button className="text-button" onClick={() => void copyTailor()}>Copy</button></div>}
    <details className="posting"><summary>Job description</summary><div>{detail.description || "No description was saved for this posting."}</div></details>
  </article>;
}
