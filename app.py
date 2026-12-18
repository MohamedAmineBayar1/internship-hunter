"""Internship Hunter — local web interface.

Run:  streamlit run app.py   (or double-click start_app.bat)
"""
import json
import subprocess
import sys
from pathlib import Path

import pandas as pd
import streamlit as st
import yaml

from hunter import db

ROOT = Path(__file__).resolve().parent
APPS = ROOT / "output" / "applications"
RUN_LOG = ROOT / "output" / "last_run.log"
STATUS_ICON = {"new": "🆕", "shortlisted": "⭐", "applied": "📨", "interview": "🗣️",
               "offer": "🎉", "rejected": "❌", "ignored": "🙈"}

st.set_page_config(page_title="Internship Hunter", page_icon="🎯", layout="wide")


# ---------------------------------------------------------------- data

def load_cfg():
    return yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))


def load_jobs() -> pd.DataFrame:
    conn = db.connect()
    rows = [dict(r) for r in conn.execute("SELECT * FROM jobs")]
    conn.close()
    for r in rows:
        ai = json.loads(r["ai_json"]) if r["ai_json"] else {}
        r["ai"] = ai
        r["visa"] = (ai.get("visa_sponsorship") or "").replace("_", " ")
        if r["rule_notes"] and r["rule_notes"].startswith("no visa"):
            r["visa"] = "not offered"
        r["language"] = ai.get("posting_language", "")
        r["research"] = bool(ai.get("research_oriented"))
        dur = ai.get("duration_months")
        r["duration"] = f"{dur} mo" if dur else (r["duration_hint"] or "")
        r["start"] = ai.get("start_period") or r["start_hint"] or ""
        r["why"] = ai.get("summary") or r["rule_notes"] or ""
        r["country"] = (r["location"] or "").split(",")[-1].strip()
        r["docs"] = any(APPS.glob(f"{r['id']}_*")) if APPS.exists() else False
    return pd.DataFrame(rows)


def set_status(jid: str, status: str):
    conn = db.connect()
    conn.execute("UPDATE jobs SET status=? WHERE id=?", (status, jid))
    conn.commit()
    conn.close()


def search_running() -> bool:
    p = st.session_state.get("search_proc")
    return p is not None and p.poll() is None


# ---------------------------------------------------------------- sidebar

cfg = load_cfg()
df = load_jobs()

st.sidebar.title("🎯 Internship Hunter")
if df.empty:
    st.sidebar.info("No postings yet. Run a search below.")

st.sidebar.subheader("Filters")
show_rejected = st.sidebar.toggle("Show filtered-out postings", value=False)
min_score = st.sidebar.slider("Minimum score", 0, 100, cfg["ai"]["min_fit_score_to_show"], step=5)
include_unscored = st.sidebar.checkbox("Include not-yet-scored", value=True)
statuses = st.sidebar.multiselect("Status", db.STATUSES,
                                  default=[s for s in db.STATUSES if s not in ("ignored", "rejected")])
countries = sorted(c for c in df["country"].unique() if c) if not df.empty else []
country_sel = st.sidebar.multiselect("Country", countries)
lang_sel = st.sidebar.multiselect("Posting language", sorted(x for x in df.get("language", pd.Series()).unique() if x))
hide_no_visa = st.sidebar.checkbox("Hide 'no visa sponsorship'", value=True)
research_only = st.sidebar.checkbox("Research internships only", value=False)
text = st.sidebar.text_input("Search title / company")

st.sidebar.divider()
st.sidebar.subheader("Run")
if search_running():
    st.sidebar.info("Search running… (this can take 30+ min for a full run)")
    if st.sidebar.button("Refresh progress"):
        st.rerun()
else:
    quick = st.sidebar.checkbox("Quick test (20 queries)", value=False)
    if st.sidebar.button("🔎 Search for new internships", type="primary", width="stretch"):
        RUN_LOG.parent.mkdir(exist_ok=True)
        cmd = [sys.executable, "run.py", "search"] + (["--max-queries", "20"] if quick else [])
        log = open(RUN_LOG, "w", encoding="utf-8")
        st.session_state["search_proc"] = subprocess.Popen(
            cmd, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
            env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
        st.rerun()
    if st.sidebar.button("Score pending only (no scraping)", width="stretch"):
        RUN_LOG.parent.mkdir(exist_ok=True)
        log = open(RUN_LOG, "w", encoding="utf-8")
        st.session_state["search_proc"] = subprocess.Popen(
            [sys.executable, "run.py", "search", "--max-queries", "0"], cwd=ROOT, stdout=log,
            stderr=subprocess.STDOUT, env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
        st.rerun()
if RUN_LOG.exists():
    with st.sidebar.expander("Last run log"):
        lines = [l for l in RUN_LOG.read_text(encoding="utf-8", errors="replace").splitlines()
                 if "Warning" not in l and "warnings.warn" not in l]
        st.code("\n".join(lines[-40:]) or "(empty)", language=None)


# ---------------------------------------------------------------- filtering

view = df.copy()
if not view.empty:
    if not show_rejected:
        view = view[view["rule_status"] == "keep"]
    score_ok = view["score"].fillna(-1) >= min_score
    if include_unscored:
        score_ok |= view["score"].isna()
    view = view[score_ok]
    if statuses:
        view = view[view["status"].isin(statuses)]
    if country_sel:
        view = view[view["country"].isin(country_sel)]
    if lang_sel:
        view = view[view["language"].isin(lang_sel)]
    if hide_no_visa:
        view = view[view["visa"] != "not offered"]
    if research_only:
        view = view[view["research"]]
    if text:
        mask = view["title"].str.contains(text, case=False, na=False) | \
            view["company"].str.contains(text, case=False, na=False)
        view = view[mask]
    view = view.sort_values(["score", "found_at"], ascending=[False, False], na_position="last")


# ---------------------------------------------------------------- main

tab_matches, tab_apps, tab_cv, tab_stats = st.tabs(["📋 Matches", "📄 Applications", "👤 My CV", "📊 Stats"])

with tab_matches:
    c1, c2, c3, c4 = st.columns(4)
    kept = df[df["rule_status"] == "keep"] if not df.empty else df
    c1.metric("Shown", len(view))
    c2.metric("Strong matches (≥75)", int((kept["score"] >= 75).sum()) if not kept.empty else 0)
    c3.metric("Applied", int((df["status"] == "applied").sum()) if not df.empty else 0)
    c4.metric("Not scored yet", int(kept["score"].isna().sum()) if not kept.empty else 0)

    if view.empty:
        st.info("No postings match these filters.")
    else:
        table = view[["id", "score", "status", "title", "company", "location", "duration", "start",
                      "visa", "language", "docs", "why"]].copy()
        table["status"] = table["status"].map(lambda s: f"{STATUS_ICON.get(s, '')} {s}")
        table["docs"] = table["docs"].map(lambda d: "✅" if d else "")
        event = st.dataframe(
            table, hide_index=True, width="stretch", height=420,
            on_select="rerun", selection_mode="single-row", key="jobs_table",
            column_config={
                "id": None,
                "score": st.column_config.ProgressColumn("Score", min_value=0, max_value=100, format="%d", width="small"),
                "status": st.column_config.TextColumn("Status", width="small"),
                "title": st.column_config.TextColumn("Title", width="large"),
                "company": "Company", "location": "Location",
                "duration": st.column_config.TextColumn("Length", width="small"),
                "start": "Start", "visa": "Visa", "language": "Lang",
                "docs": st.column_config.TextColumn("Docs", width="small"),
                "why": st.column_config.TextColumn("Why", width="large"),
            },
        )
        selected = event.selection.rows
        st.caption("Click a row to see details.")

        if selected:
            job = view.iloc[selected[0]]
            ai = job["ai"]
            st.divider()
            left, right = st.columns([3, 2])
            with left:
                st.subheader(f"{job['title']}")
                st.markdown(f"**{job['company']}** · {job['location']} · {job['site']} · posted {str(job['date_posted'])[:10]}")
                if job["url"]:
                    st.link_button("Open posting ↗", job["url"])
                if ai:
                    st.markdown(f"> {ai.get('summary', '')}")
                    a, b = st.columns(2)
                    a.markdown("**✅ Your strengths**\n" + "\n".join(f"- {x}" for x in ai.get("matching_strengths", [])))
                    b.markdown("**⚠️ Gaps**\n" + "\n".join(f"- {x}" for x in ai.get("gaps", [])))
                    st.markdown("**Key requirements:** " + "; ".join(ai.get("key_requirements", [])))
                with st.expander("Full posting text"):
                    st.markdown(job["description"] or "_no description_")
            with right:
                score = "not scored" if pd.isna(job["score"]) else f"{int(job['score'])}/100"
                st.metric("Fit score", score)
                st.markdown(
                    f"- **Length:** {job['duration'] or '?'}\n- **Start:** {job['start'] or '?'}\n"
                    f"- **Visa sponsorship:** {job['visa'] or 'unknown'}\n- **Language:** {job['language'] or '?'}\n"
                    f"- **Research:** {'yes' if job['research'] else 'no'}\n- **ID:** `{job['id']}`")
                new_status = st.selectbox("Status", db.STATUSES, index=db.STATUSES.index(job["status"]),
                                          key=f"st_{job['id']}")
                if new_status != job["status"]:
                    set_status(job["id"], new_status)
                    st.toast(f"Status → {new_status}")
                    st.rerun()

                st.markdown("**Tailored CV & cover letter**")
                folders = sorted(APPS.glob(f"{job['id']}_*")) if APPS.exists() else []
                if folders:
                    for f in sorted(folders[0].glob("*.docx")):
                        st.download_button(f"⬇ {f.name}", f.read_bytes(), file_name=f.name, key=f"dl_{f}")
                    review = folders[0] / "review.md"
                    if review.exists():
                        with st.expander("Review notes (read before applying)"):
                            st.markdown(review.read_text(encoding="utf-8"))
                else:
                    st.info("Not tailored yet. Ask Claude in the desktop app (Code tab):")
                    st.code(f"tailor my CV and cover letter for job {job['id']}", language=None)


with tab_apps:
    folders = sorted(APPS.glob("*"), key=lambda p: p.stat().st_mtime, reverse=True) if APPS.exists() else []
    if not folders:
        st.info("No tailored applications yet.")
    for folder in folders:
        jid = folder.name.split("_")[0]
        row = df[df["id"] == jid]
        label = f"{row.iloc[0]['title']} — {row.iloc[0]['company']}" if not row.empty else folder.name
        status = row.iloc[0]["status"] if not row.empty else ""
        with st.expander(f"{STATUS_ICON.get(status, '')} {label}"):
            cols = st.columns(3)
            for i, f in enumerate(sorted(folder.glob("*.docx"))):
                cols[i % 3].download_button(f"⬇ {f.name}", f.read_bytes(), file_name=f.name, key=f"app_{f}")
            if (folder / "review.md").exists():
                st.markdown((folder / "review.md").read_text(encoding="utf-8"))


with tab_cv:
    cv_path = ROOT / cfg["cv_path"]
    st.caption(f"This is the CV the AI uses for scoring and tailoring ({cfg['cv_path']}). "
               "Only facts written here can appear in tailored documents.")
    current = cv_path.read_text(encoding="utf-8") if cv_path.exists() else ""
    edited = st.text_area("CV (Markdown)", current, height=520)
    if st.button("💾 Save CV", disabled=edited == current):
        cv_path.write_text(edited, encoding="utf-8")
        st.success("Saved. New postings will be scored against this version.")
    st.markdown("**Profile notes** (edit in `config.yaml`)")
    st.code(cfg.get("profile_notes", ""), language=None)


with tab_stats:
    if df.empty:
        st.info("No data yet.")
    else:
        a, b = st.columns(2)
        with a:
            st.markdown("**Pipeline**")
            st.bar_chart(df["status"].value_counts().reindex(db.STATUSES).fillna(0), horizontal=True)
        with b:
            st.markdown("**Why postings were filtered out**")
            rej = df[df["rule_status"] == "reject"]["rule_notes"].fillna("").str.extract(r"^([^(\"']+)")[0].str.strip()
            st.bar_chart(rej.value_counts().head(8), horizontal=True)
        scored = df.dropna(subset=["score"])
        if not scored.empty:
            st.markdown("**Score distribution**")
            labels = ["a: 0-20", "b: 20-40", "c: 40-55", "d: 55-75", "e: 75-90", "f: 90-100"]
            bins = pd.cut(scored["score"], bins=[0, 20, 40, 55, 75, 90, 100], include_lowest=True, labels=labels)
            st.bar_chart(bins.value_counts().reindex(labels).fillna(0))
        st.markdown("**Top companies among strong matches (≥75)**")
        st.dataframe(df[df["score"] >= 75]["company"].value_counts().head(10), width="stretch")
