import type { Application, Job, JobDetail, RunState, Stats } from "./types";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
  });
  if (!response.ok) {
    const message = await response.json().catch(() => null) as { detail?: string } | null;
    throw new Error(message?.detail || `${response.status} ${response.statusText}`);
  }
  return response.json() as Promise<T>;
}

export const getFilters = () => request<{ countries: { value: string; count: number }[]; languages: { value: string; count: number }[] }>("/api/filters");
export const getJobs = (query = "") => request<Job[]>(`/api/jobs${query ? `?${query}` : ""}`);
export const getBoard = () => request<Job[]>("/api/board");
export const getTargets = () => request<import("./pages/Targets").TargetOrganisation[]>("/api/targets");
export const getJob = (id: string) => request<JobDetail>(`/api/jobs/${encodeURIComponent(id)}`);
export const setStatus = (id: string, status: string) => request<JobDetail>(`/api/jobs/${encodeURIComponent(id)}`, { method: "PATCH", body: JSON.stringify({ status }) });
export const getApplications = () => request<Application[]>("/api/applications");
export const getCv = () => request<{ text: string }>("/api/cv");
export const saveCv = (text: string) => request<{ saved: boolean }>("/api/cv", { method: "PUT", body: JSON.stringify({ text }) });
export const getStats = () => request<Stats>("/api/stats");
export const getRun = () => request<RunState>("/api/runs/current");
export const startRun = (kind: "search" | "score", quick = false) => request<{ started: boolean }>("/api/runs", { method: "POST", body: JSON.stringify({ kind, quick }) });
export const fileUrl = (id: string, filename: string) => `/api/files/${encodeURIComponent(id)}/${filename.split("/").map(encodeURIComponent).join("/")}`;
