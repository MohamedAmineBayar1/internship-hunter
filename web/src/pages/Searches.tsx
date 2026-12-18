import { useCallback, useEffect, useState } from "react";
import { getRun, startRun } from "../api";
import type { RunState } from "../types";

function formatDate(value: string | null) {
  if (!value) return "No search recorded";
  return new Date(value).toLocaleString();
}

export function Searches() {
  const [run, setRun] = useState<RunState>({ running: false, log_tail: "", last_run_at: null });
  const [quick, setQuick] = useState(false);
  const [error, setError] = useState("");
  const refresh = useCallback(async () => {
    const next = await getRun();
    setRun((previous) => {
      if (previous.running && !next.running) window.dispatchEvent(new Event("hunter:run-finished"));
      return next;
    });
  }, []);
  useEffect(() => { void refresh().catch((reason: Error) => setError(`Could not check run status: ${reason.message}`)); }, [refresh]);
  useEffect(() => {
    if (!run.running) return;
    const timer = window.setInterval(() => void refresh().catch((reason: Error) => setError(`Could not refresh run status: ${reason.message}`)), 3000);
    return () => window.clearInterval(timer);
  }, [run.running, refresh]);
  const begin = async (kind: "search" | "score") => {
    try { await startRun(kind, kind === "search" && quick); setError(""); await refresh(); }
    catch (reason) { setError(`Could not start ${kind === "search" ? "search" : "scoring"}: ${(reason as Error).message}`); }
  };
  return <section className="page-content"><h1>Searches</h1><p className="last-run">Last search <strong>{formatDate(run.last_run_at)}</strong></p>
    {error && <p className="error-banner" role="alert">{error}</p>}
    <div className="run-actions"><section><h2>Find new internships</h2><p>Search job boards, apply the internship rules, and score new offers.</p>
      <label className="check"><input type="checkbox" checked={quick} onChange={(event) => setQuick(event.target.checked)} disabled={run.running} /> Quick test (20 queries)</label>
      <button className="button primary" disabled={run.running} onClick={() => void begin("search")}>Search for new internships</button>
    </section><section><h2>Score pending offers</h2><p>Score kept offers that do not have a fit score yet.</p>
      <button className="button secondary" disabled={run.running} onClick={() => void begin("score")}>Score pending offers</button>
    </section></div>
    <section className="run-log"><div className="page-heading"><h2>{run.running ? "Run in progress" : "Latest run log"}</h2>{run.running && <span className="running-indicator">Running</span>}</div>
      <pre>{run.log_tail || "No run log yet. Start a search to see progress here."}</pre>
    </section>
  </section>;
}
