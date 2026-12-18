import { useCallback, useEffect, useState } from "react";
import { Link, NavLink, Route, Routes } from "react-router-dom";
import { getRun, startRun } from "./api";
import { Toast } from "./components/Toast";
import { Applications } from "./pages/Applications";
import { MyCv } from "./pages/MyCv";
import { Offers } from "./pages/Offers";
import { Searches } from "./pages/Searches";
import { Targets } from "./pages/Targets";
import type { RunState } from "./types";

export default function App() {
  const [toast, setToast] = useState("");
  const [run, setRun] = useState<RunState | null>(null);
  const [starting, setStarting] = useState(false);
  const notify = useCallback((message: string) => setToast(message), []);
  const refresh = useCallback(() => getRun().then(setRun).catch(() => undefined), []);
  useEffect(() => {
    // Ask often only while a search runs; otherwise every 30 s, and never in a hidden tab.
    void refresh();
    const delay = run?.running ? 3000 : 30000;
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") void refresh();
    }, delay);
    const onVisible = () => { if (document.visibilityState === "visible") void refresh(); };
    document.addEventListener("visibilitychange", onVisible);
    return () => { window.clearInterval(timer); document.removeEventListener("visibilitychange", onVisible); };
  }, [refresh, run?.running]);
  const runSearch = async () => {
    if (run?.running || starting) return;
    setStarting(true);
    try { await startRun("search"); await refresh(); }
    catch (error) { notify(`Could not start search: ${(error as Error).message}`); }
    finally { setStarting(false); }
  };
  return <div className="app-shell">
    <header className="topbar"><Link className="brand" to="/"><span className="brand-mark">IH</span><span>Internship Hunter</span></Link>
      <nav aria-label="Main navigation"><NavLink to="/" end>Board</NavLink><NavLink to="/targets">Targets</NavLink><NavLink to="/applications">Applications</NavLink><NavLink to="/cv">My CV</NavLink><NavLink to="/searches">Searches</NavLink></nav>
      <button className="button primary run-button" disabled={Boolean(run?.running || starting)} onClick={() => void runSearch()}>{run?.running || starting ? "Searching…" : "Run search"}</button>
    </header>
    <main><Routes><Route path="/" element={<Offers notify={notify} />} /><Route path="/offers" element={<Offers notify={notify} />} /><Route path="/offers/:id" element={<Offers notify={notify} />} /><Route path="/targets" element={<Targets />} /><Route path="/targets/:name" element={<Targets />} /><Route path="/applications" element={<Applications />} /><Route path="/cv" element={<MyCv notify={notify} />} /><Route path="/searches" element={<Searches />} /><Route path="*" element={<section className="page-content"><h1>Page not found</h1><Link to="/">Return to board</Link></section>} /></Routes></main>
    <Toast message={toast} onClose={() => setToast("")} />
  </div>;
}
