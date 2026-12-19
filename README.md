# Internship Hunter

**An AI-powered pipeline that finds AI/ML internships across Europe, ranks them against a CV,
and generates a tailored one-page CV and cover letter for each chosen offer.**

I built it for my own end-of-studies internship search: a 6-month AI/ML internship in Europe,
starting in early 2027, for a candidate who needs visa sponsorship. Reading a few hundred
postings a week by hand did not scale, so this tool does the collecting, filtering and first-pass
ranking, and leaves the decisions to a human.

![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React_19-TypeScript-61DAFB?logo=react&logoColor=black)
![SQLite](https://img.shields.io/badge/SQLite-003B57?logo=sqlite&logoColor=white)
![Gemini](https://img.shields.io/badge/LLM-Gemini_API-8E75B2)

---

## What it does

```
 6 sources                 rule filters                 LLM scoring               documents
┌───────────────┐   ┌──────────────────────────┐   ┌───────────────────────┐   ┌──────────────────────┐
│ LinkedIn      │   │ is it an internship?     │   │ fit score 0-100       │   │ tailored CV  (1 page)│
│ Indeed        │──►│ AI / ML related?         │──►│ gaps vs. the CV       │──►│ cover letter         │
│ EuroJobs.ai   │   │ ≥ 6 months?              │   │ start date, languages │   │ DOCX + PDF, in the   │
│ FreeHire      │   │ start Feb–Apr?           │   │ visa wording          │   │ posting's language   │
│ Company ATS   │   │ "no visa sponsorship"?   │   └───────────────────────┘   └──────────────────────┘
│ HelloWork     │   └──────────────────────────┘              │
└───────────────┘                                            ▼
                                       SQLite + web dashboard + Excel tracker
```

- **Collects** postings from job boards, public job APIs, Workday career sites (Airbus, Air Liquide,
  Renault, Pierre Fabre, Thales, Sanofi, Valeo), and the Greenhouse / Lever / Ashby career pages of
  30+ AI companies, then removes duplicates. A typical run fetches ~1,900 postings.
- **Filters** with explicit rules: internship level, AI/ML topic, minimum duration, start window,
  and postings that exclude visa sponsorship ("EU citizens only", "must have the right to work").
  Rules only drop *clear* mismatches; unclear cases go to the LLM.
- **Scores** the remaining offers with an LLM (Gemini free tier, or Claude) against the candidate's
  CV: a 0-100 fit score, the gaps, the detected start date and duration, and the visa wording.
- **Tracks** every offer in SQLite with a status (`new → shortlisted → applied → interview → offer`),
  exported to an Excel tracker.
- **Tailors** application documents: a one-page CV and a cover letter that reorder and reword the
  candidate's *real* experience for one offer, rendered to DOCX and PDF with an automatic fit loop
  (font size and spacing shrink step by step until the CV fits on exactly one page).
- **Research targets:** a curated list of 36 labs and companies with their open offers, shown in a
  dedicated page of the dashboard.

Nothing is ever submitted automatically. The tool prepares; the human reviews and applies.

## Honesty by design

Tailoring is the risky part of any "AI CV" tool, so it has hard rules:

- The model may **reorder, select and reword** experience, never invent it. A requirement the
  candidate does not meet is listed in `honesty_warnings` instead of being claimed.
- Every tailored application comes with a `review.md`: what was changed, and which requirements
  are *not* met. It is meant to be read before applying.

## Web dashboard

`start_app.bat` builds the React front end if needed, starts the FastAPI service and opens
http://localhost:8600.

| Page | What it shows |
|---|---|
| **Board** | every offer with its score; filter, sort, open one to read its fit analysis and change its status |
| **Applications** | tailored documents by application stage, with download links |
| **Targets** | the curated labs and companies, with their open offers |
| **My CV** | edit the Markdown CV used for scoring and tailoring, with a live preview |
| **Searches** | start a full search or a scoring pass and follow the run log live |

## How it was built

This project was developed with AI coding agents in a plan → implement → review loop:

- **Claude Code** wrote the plans and briefs and reviewed every change.
- **Codex** implemented the code from structured briefs (goal, files, what is out of scope, and a
  command whose output proves the change works).
- No generated change was merged without review and a rerun of its checks (TypeScript build,
  API requests, runs against the real job APIs). Review caught real defects, for example a
  duplicated HTTP request, an overly broad regex filter and API endpoints that did not exist.

## Tech stack

| Layer | Tools |
|---|---|
| Collection | [JobSpy](https://github.com/speedyapply/JobSpy), public REST APIs (EuroJobs.ai, FreeHire, Greenhouse, Lever, Ashby, Workday CXS, Adzuna) |
| Back end | Python, FastAPI, SQLite, Pydantic |
| LLM | Google Gemini API (`google-genai`, structured JSON output), optional Anthropic Claude API |
| Front end | React 19, TypeScript, Vite, React Router |
| Documents | python-docx, Microsoft Word export to PDF (pywin32), openpyxl |

## Project structure

```
api/            FastAPI service: jobs, applications, CV, runs, targets
hunter/
  scrape.py     LinkedIn / Indeed queries (term × location × site)
  sources/      EuroJobs, FreeHire, company ATS and Workday boards, Adzuna, HelloWork / Glassdoor / Google
  watch.py      lab career-page watcher (new offer links, saved snapshots)
  filters.py    rule filters: duration, start date, seniority, visa wording
  ai.py         LLM scoring and tailoring (Pydantic schemas for structured output)
  documents.py  DOCX/PDF rendering with the one-page fit loop
  db.py         SQLite storage
web/            React + TypeScript dashboard
data/targets/   curated labs and companies (JSON)
run.py          command-line interface
app.py          older Streamlit interface
```

## Getting started

Requirements: Windows, Python 3.11+, Node.js 20+ (for the dashboard), Microsoft Word (only
for PDF export).

```powershell
# 1. Python environment (keep it at a short path: one scraper library breaks on long Windows paths)
python -m venv $env:USERPROFILE\.venvs\ihunter
& $env:USERPROFILE\.venvs\ihunter\Scripts\python.exe -m pip install -r requirements.txt

# 2. Your settings and CV
copy config.example.yaml config.yaml          # edit profile_notes, search terms, rules
copy profile\cv.example.md profile\cv.md      # replace with your own CV in Markdown

# 3. Free Gemini key for scoring: https://aistudio.google.com/apikey
setx GEMINI_API_KEY "your-key"                # then open a new terminal

# 4. Start the dashboard
.\start_app.bat
```

`config.yaml`, `profile/cv.md`, `data/` and `output/` are ignored by git, so your CV, your
database and your applications stay on your machine.

> On the Gemini free tier, Google may use what you send (including your CV) to improve its
> products. Use a paid key or the Claude provider if that matters to you.

## Command line

```powershell
python run.py search                  # collect → filter → score → update the tracker
python run.py search --no-ai          # free mode: collection and rule filters only
python run.py search --max-queries 20 # quick test run
python run.py score                   # score the kept backlog (no scraping), then export
python run.py rescore --min-score 60  # rescore top kept matches (optional: --limit N)
python run.py list                    # best matches in the terminal
python run.py show <ID>               # full posting text
python run.py status <ID> applied     # new|shortlisted|applied|interview|offer|rejected|ignored
python run.py render <ID> <draft.json># build CV + letter from a tailored JSON draft
python run.py tailor <ID>             # tailor through the Claude API (needs ANTHROPIC_API_KEY)
```

## Daily digest

`python run.py digest` reports the best **new** kept offers (score ≥ `digest.min_score`, found
since the last digest) by Telegram and/or email, so you can tell whether something good
appeared without opening the dashboard. It always writes
`output/digest/digest_YYYY-MM-DD.txt` and `.html`; `--dry-run` only writes the files and does
not send anything or update the state. With `digest.enabled: true`, the same digest also runs
automatically at the end of `search` and `score`.

The `digest:` section of `config.yaml` holds `enabled`, `min_score`, `app_url`, `send_empty`
and the `telegram` / `email` on-off switches. Secrets are **never** stored in the config file;
set them as user environment variables (then open a new terminal):

```powershell
setx TELEGRAM_BOT_TOKEN "123:ABC"     # placeholder: get your token from @BotFather on Telegram
setx TELEGRAM_CHAT_ID "123456789"     # placeholder: your chat id, e.g. from @userinfobot or getUpdates
setx SMTP_USER "smtp-user"            # placeholder: your SMTP login
setx SMTP_PASSWORD "smtp-password"    # placeholder: your SMTP password / app password
```

Then put the recipient in `digest.email.to` and enable the channels you want. An enabled
channel with missing variables logs one warning and is skipped; it never fails the run.

```powershell
python run.py digest
python run.py digest --since 2026-12-18T00:00:00 --min-score 80 --dry-run
```

## Lab page watcher

`python run.py watch` checks the `careers_url` of the labs in `data/targets/labs.json`, compares
their links and text with `data/watch_state.json`, and writes `output/watch/watch_YYYY-MM-DD.txt`.
The first run only saves a baseline; later runs flag new links likely to be offers (stage,
internship, M2, PFE, PDF subjects, ...). `python run.py watch --dry-run` checks without saving
state or a report. With `watch.enabled: true`, the watcher also runs at the end of `search`, and
the digest includes its likely offers from today. A failed lab page is reported as an error and
keeps its previous snapshot.

To run it every morning:

```powershell
schtasks /Create /TN "InternshipHunter" /SC DAILY /ST 08:00 /TR "powershell -ExecutionPolicy Bypass -File \"<full path>\run_daily.ps1\""
```

If Windows Task Scheduler is disabled on your PC, use the loop script instead: put a shortcut to
`powershell -WindowStyle Hidden -ExecutionPolicy Bypass -File "<full path>\run_daily_loop.ps1"` in your
Startup folder (`shell:startup`). It checks every 30 minutes and runs the search once a day after 08:00.

## Configuration (`config.yaml`)

| Setting | What it does |
|---|---|
| `profile_notes` | facts the LLM should know that are not in the CV (languages, visa status) |
| `search.terms` | search phrases, in several languages |
| `search.linkedin_locations`, `indeed_countries` | where to search |
| `search.hours_old` | only postings newer than this (168 = 7 days) |
| `rules.min_duration_months`, `start_months` | internship constraints |
| `rules.need_visa_sponsorship` | drop postings that exclude sponsorship |
| `ai.scoring_provider` | `gemini` (free) or `claude` (paid) |
| `ai.max_jobs_to_score_per_run` | cap on LLM calls per run |
| `ai.batch_size` | postings per Gemini scoring request |
| `gemini.models` | free models tried in order when a daily quota runs out |
| `sources.*` | enable/disable each extra source, add company ATS boards |

## Limits

- LinkedIn and HelloWork rate-limit or block scrapers (HTTP 429/403). The tool waits, retries once,
  then skips the query, so one run never fails because of one source.
- A full run takes 40-60 minutes: about 165 board queries with polite pauses, then LLM scoring
  paced to the free tier's per-minute limit.
- PDF export needs Microsoft Word on Windows; DOCX files are produced everywhere.

