export type JobStatus = "new" | "shortlisted" | "applied" | "interview" | "offer" | "rejected" | "ignored";
export type BoardStatus = "Apply today" | "Check visa" | "Documents ready" | "Applied" | "Interview" | "";

export interface Job {
  id: string;
  title: string;
  company: string;
  location: string;
  city: string;
  country: string;
  url: string | null;
  site?: string | null;
  source?: string | null;
  date_posted: string | null;
  rule_status: string | null;
  rule_notes: string | null;
  score: number | null;
  applicants_text: string | null;
  applicants: number | null;
  status: JobStatus;
  duration_hint: string | null;
  start_hint: string | null;
  duration_months?: number | null;
  duration_ok?: boolean | null;
  start_period?: string | null;
  start_window_match?: string | boolean | null;
  visa_sponsorship?: "offered" | "not_offered" | "unknown";
  posting_language?: string | null;
  required_languages?: string[];
  research_oriented?: boolean;
  fit_score?: number;
  summary?: string;
  matching_strengths?: string[];
  gaps?: string[];
  key_requirements?: string[];
  has_docs: boolean;
  files: string[];
  board_status: BoardStatus;
}

export interface JobDetail extends Job { description: string }
export interface Application { folder: string; jobid: string; title: string; company: string; status: JobStatus; files: string[] }
export interface Stats { statuses: Record<string, number>; filtered: Record<string, number>; scores: Record<string, number> }
export interface RunState { running: boolean; log_tail: string; last_run_at: string | null }
