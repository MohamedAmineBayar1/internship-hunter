import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { getFilters, getJob, getJobs, setStatus } from "../api";
import { OfferDetail } from "../components/OfferDetail";
import type { Job, JobDetail, JobStatus } from "../types";

function postedLabel(value: string | null) {
  if (!value) return "Date unknown";
  const day = new Date(`${value}T00:00:00`);
  const now = new Date();
  const days = Math.round((new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime() - day.getTime()) / 86400000);
  return days <= 0 ? "Today" : days === 1 ? "Yesterday" : `${days} days ago`;
}
function applicantsLabel(text: string | null, number: number | null) {
  if (/over|plus de|mehr als/i.test(text || "")) return `${number ?? 200}+`;
  if (/first 25|premiers 25/i.test(text || "")) return "<25";
  return number == null ? "" : String(number);
}

export function Offers({ notify }: { notify: (message: string) => void }) {
  const { id } = useParams();
  const navigate = useNavigate();
  const [jobs, setJobs] = useState<Job[]>([]);
  const [routedJob, setRoutedJob] = useState<Job | null>(null);
  const [countryList, setCountryList] = useState<{ value: string; count: number }[]>([]);
  const [languageList, setLanguageList] = useState<{ value: string; count: number }[]>([]);
  const [minScore, setMinScore] = useState(55);
  const [postedWithinDays, setPostedWithinDays] = useState(1);
  const [includeUnscored, setIncludeUnscored] = useState(true);
  const [country, setCountry] = useState("");
  const [language, setLanguage] = useState("");
  const [hideNoVisa, setHideNoVisa] = useState(false);
  const [researchOnly, setResearchOnly] = useState(false);
  const [showFiltered, setShowFiltered] = useState(false);
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState("newest");
  const [tab, setTab] = useState("all");
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [retry, setRetry] = useState(0);
  useEffect(() => { getFilters().then(({ countries, languages }) => { setCountryList(countries); setLanguageList(languages); }).catch(() => undefined); }, []);
  const params = new URLSearchParams({ min_score: String(minScore), include_unscored: String(includeUnscored), country, language, hide_no_visa: String(hideNoVisa), research_only: String(researchOnly), q: query, show_filtered_out: String(showFiltered), posted_within_days: String(postedWithinDays) });
  useEffect(() => {
    let active = true;
    setLoading(true);
    getJobs(params.toString()).then((rows) => { if (active) { setJobs(rows); setError(""); setLoading(false); } }).catch((reason: Error) => { if (active) { setError(`Could not load offers: ${reason.message}`); setLoading(false); } });
    return () => { active = false; };
  }, [minScore, includeUnscored, country, language, hideNoVisa, researchOnly, query, showFiltered, postedWithinDays, retry]);
  useEffect(() => {
    if (!id || jobs.some((job) => job.id === id)) { setRoutedJob(null); return; }
    let active = true;
    getJob(id).then((detail) => { if (active) setRoutedJob(detail); }).catch(() => { if (active) setRoutedJob(null); });
    return () => { active = false; };
  }, [id, jobs]);
  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") { event.preventDefault(); document.querySelector<HTMLInputElement>(".board-search")?.focus(); }
      if (event.target instanceof HTMLInputElement || event.target instanceof HTMLSelectElement || event.target instanceof HTMLTextAreaElement) return;
      if (event.key === "Escape" && id) navigate("/");
      const currentIndex = rows.findIndex((job) => job.id === id);
      if (event.key === "ArrowDown" || event.key.toLowerCase() === "j") { event.preventDefault(); const next = rows[Math.min(rows.length - 1, Math.max(0, currentIndex + 1))]; if (next) navigate(`/offers/${next.id}`); }
      if (event.key === "ArrowUp" || event.key.toLowerCase() === "k") { event.preventDefault(); const next = rows[Math.max(0, currentIndex < 0 ? 0 : currentIndex - 1)]; if (next) navigate(`/offers/${next.id}`); }
      if (event.key.toLowerCase() === "s" && id) void updateStatus(id, "shortlisted");
      if (event.key.toLowerCase() === "x" && id) void updateStatus(id, "ignored");
    };
    window.addEventListener("keydown", handler); return () => window.removeEventListener("keydown", handler);
  });
  const rows = useMemo(() => {
    let next = [...jobs];
    if (tab === "review") next = next.filter((job) => job.status === "new");
    if (tab === "shortlisted") next = next.filter((job) => job.status === "shortlisted");
    if (tab === "applied") next = next.filter((job) => ["applied", "interview", "offer"].includes(job.status));
    next.sort((a, b) => sort === "score" ? (b.score ?? -1) - (a.score ?? -1) : sort === "applicants" ? (a.applicants ?? Infinity) - (b.applicants ?? Infinity) : (b.date_posted || "").localeCompare(a.date_posted || ""));
    return next;
  }, [jobs, sort, tab]);
  const current = jobs.find((job) => job.id === id) ?? routedJob;
  const activeCount = Number(postedWithinDays !== 1) + Number(minScore !== 55) + Number(!includeUnscored) + Number(Boolean(country)) + Number(Boolean(language)) + Number(hideNoVisa) + Number(researchOnly) + Number(showFiltered);
  const updateJob = (updated: JobDetail) => setJobs((items) => items.map((job) => job.id === updated.id ? { ...job, ...updated } : job));
  const updateStatus = async (jobId: string, status: string) => {
    try { const updated = await setStatus(jobId, status); updateJob(updated); notify(`Marked ${status}`); }
    catch (reason) { notify(`Could not update status: ${(reason as Error).message}`); }
  };
  const bulk = async (status: JobStatus) => { await Promise.all(selected.map((jobId) => updateStatus(jobId, status))); setSelected([]); };
  const toggleSelected = (jobId: string) => setSelected((items) => items.includes(jobId) ? items.filter((value) => value !== jobId) : [...items, jobId]);
  const resetFilters = () => { setMinScore(55); setPostedWithinDays(1); setIncludeUnscored(true); setCountry(""); setLanguage(""); setHideNoVisa(false); setResearchOnly(false); setShowFiltered(false); setQuery(""); };

  useEffect(() => {
    // On wide screens open the first offer so the detail panel is never empty.
    if (!id && rows.length && window.matchMedia("(min-width: 900px)").matches) {
      navigate(`/offers/${rows[0].id}`, { replace: true });
    }
  }, [id, rows, navigate]);
  return <section className="board-page">
    <div className="board-toolbar"><div className="tabs" role="tablist" aria-label="Offer status">
      {[["review", "To review", jobs.filter((job) => job.status === "new").length], ["shortlisted", "Shortlisted", jobs.filter((job) => job.status === "shortlisted").length], ["applied", "Applied", jobs.filter((job) => ["applied", "interview", "offer"].includes(job.status)).length], ["all", "All", jobs.length]].map(([value, label, count]) => <button key={String(value)} className={tab === value ? "tab active" : "tab"} onClick={() => setTab(String(value))}>{label}<span>{count}</span></button>)}
    </div><div className="toolbar-actions"><input className="board-search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search jobs" aria-label="Search jobs" /><span className="shortcut">{/Mac/i.test(navigator.platform) ? "⌘K" : "Ctrl K"}</span>
      <div className="filter-wrap"><button className="button secondary" onClick={() => setFiltersOpen(!filtersOpen)}>Filters{activeCount > 0 && <span className="count-badge">{activeCount}</span>}</button>
      {filtersOpen && <div className="filter-popover"><div className="filter-popover-head"><strong>Filters</strong><button className="text-button" onClick={resetFilters}>Reset</button></div>
        <label>Posted within<select value={postedWithinDays} onChange={(event) => setPostedWithinDays(Number(event.target.value))}><option value="1">Last 24 hours</option><option value="3">Last 3 days</option><option value="7">Last 7 days</option><option value="30">Last 30 days</option><option value="0">Any time</option></select></label>
        <label>Country<select value={country} onChange={(event) => setCountry(event.target.value)}><option value="">All countries</option>{countryList.map((item) => <option key={item.value} value={item.value}>{item.value} ({item.count})</option>)}</select></label>
        <label>Language<select value={language} onChange={(event) => setLanguage(event.target.value)}><option value="">All languages</option>{languageList.map((item) => <option key={item.value} value={item.value}>{item.value} ({item.count})</option>)}</select></label>
        <label className="range-label">Minimum score <output>{minScore}</output><input type="range" min="0" max="100" step="5" value={minScore} onChange={(event) => setMinScore(Number(event.target.value))} /></label>
        {[ [includeUnscored, setIncludeUnscored, "Include unscored"], [hideNoVisa, setHideNoVisa, "Hide no-visa offers"], [researchOnly, setResearchOnly, "Research only"], [showFiltered, setShowFiltered, "Show filtered out"] ].map(([checked, setter, label]) => <label className="check" key={String(label)}><input type="checkbox" checked={Boolean(checked)} onChange={(event) => (setter as (value: boolean) => void)(event.target.checked)} />{String(label)}</label>)}
      </div>}</div>
    </div></div>
    {error && <div className="error-banner" role="alert">{error} <button className="text-button" onClick={() => setRetry(retry + 1)}>Retry</button></div>}
    <div className="board-layout"><section className={`job-list ${id ? "list-behind" : ""}`} aria-label="Jobs">
      <div className="list-head"><label className="check"><input type="checkbox" checked={rows.length > 0 && selected.length === rows.length} onChange={(event) => setSelected(event.target.checked ? rows.map((job) => job.id) : [])} />{selected.length ? `${selected.length} selected` : "Select all"}</label><label className="sort-control"><span>Sort</span><select value={sort} onChange={(event) => setSort(event.target.value)}><option value="newest">Newest</option><option value="score">Best score</option><option value="applicants">Fewest applicants</option></select></label></div>
      {selected.length > 0 && <div className="bulk-bar"><button className="button secondary" onClick={() => void bulk("shortlisted")}>Shortlist</button><button className="button secondary" onClick={() => void bulk("ignored")}>Skip</button><button className="text-button" onClick={() => setSelected([])}>Clear</button></div>}
      {loading ? Array.from({ length: 7 }, (_, index) => <div className="job-skeleton" key={index}><span /><div><i /><i /><i /></div></div>) : error ? <p className="empty-state">Offers could not be loaded.</p> : rows.length === 0 ? <div className="empty-state"><strong>{postedWithinDays === 1 ? "No offers in the last 24 hours" : "No offers match these filters"}</strong><p>{postedWithinDays === 1 ? <button className="button secondary" onClick={() => setPostedWithinDays(7)}>Show last 7 days</button> : <button className="button secondary" onClick={resetFilters}>Reset filters</button>}</p></div> : rows.map((job) => <button key={job.id} className={`job-row ${id === job.id ? "is-selected" : ""}`} onClick={() => navigate(`/offers/${job.id}`)}>
        <span className="row-select" onClick={(event) => event.stopPropagation()}><input aria-label={`Select ${job.title}`} type="checkbox" checked={selected.includes(job.id)} onChange={() => toggleSelected(job.id)} /></span><span className={`new-dot ${job.status === "new" ? "visible" : ""}`} /><span className="job-row-main"><strong>{job.title}</strong><span>{job.company} in {job.city}{job.country ? `, ${job.country}` : ""}</span><small>{postedLabel(job.date_posted)}{applicantsLabel(job.applicants_text, job.applicants) ? ` · ${applicantsLabel(job.applicants_text, job.applicants)} applicants` : ""}</small></span><span className={`row-score ${job.score == null ? "muted" : job.score >= 75 ? "high" : job.score >= 55 ? "mid" : "low"}`}>{job.score ?? "—"}</span>
      </button>)}
    </section><aside className={`detail-panel ${id ? "detail-open" : ""}`}>
      {id && <Link className="back-link" to="/">← Back to jobs</Link>}
      <OfferDetail job={current} onChange={updateJob} notify={notify} />
    </aside></div>
  </section>;
}
