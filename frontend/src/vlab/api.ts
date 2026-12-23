import { api } from "../api/client";
import type { Any, Run } from "./setup";

interface Answer { execution: { id: string; status: string; error: { message?: string } | null }; output: { tool: string; data: Any; text: string } | null }
/** Run one laboratory tool through Guardian. */
export async function lab(tool: string, body: Any): Promise<Run> {
  const a = await api.post<Answer>(`/lab/${tool}`, body);
  if (!a.output) throw new Error(a.execution.error?.message ?? a.execution.status);
  return { id: a.execution.id, tool: a.output.tool, data: a.output.data, text: a.output.text };
}
export interface Job { id: string; tool: string; status: string; estimate_s: number; seconds: number | null; created_at: string; error: { message?: string } | null; execution: string | null; output?: { tool: string; data: Any; text: string } }
export const startJob = (tool: string, args: Any) => api.post<Job>("/lab/jobs", { tool, args });
export const getJob = (id: string) => api.get<Job>(`/lab/jobs/${id}`);
export const getJobs = () => api.get<{ jobs: Job[] }>("/lab/jobs").then((r) => r.jobs);
export const stopJob = (id: string) => api.delete<Job>(`/lab/jobs/${id}`);
export const resources = () => api.get<Any>("/lab/resources");
export const measure = (body: Any) => api.post<Any>("/lab/measurements", body);
export const investigation = (id: string) => api.get<Any>(`/lab/investigations/${id}`);
export const remove = (id: string) => api.delete<Any>(`/lab/investigations/${id}`);
export const say = (e: unknown) => (e instanceof Error ? e.message : String(e));
