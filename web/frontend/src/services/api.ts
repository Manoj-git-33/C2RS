import type {
  CSourceIssue,
  CodeFile,
  DashboardStats,
  MigrationRow,
  SolutionValidationResult,
} from "../types/c2rs";

const API_BASE = "/api";

function authHeaders(): Record<string, string> {
  const userId = localStorage.getItem("c2rs_user_id") || "local-dev";
  const token = localStorage.getItem("c2rs_api_token");
  const headers: Record<string, string> = { "X-User-Id": userId };
  if (token) headers["X-Api-Token"] = token;
  return headers;
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: { ...authHeaders(), ...(init?.headers || {}) },
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Request failed (${res.status})`);
  }
  return res.json() as Promise<T>;
}

export const c2rsApi = {
  health: () => apiFetch<{ status: string; environment_ready: boolean; llm_provider: string }>("/health"),
  dashboard: () => apiFetch<DashboardStats>("/dashboard"),
  listMigrations: (params?: { status?: string; search?: string }) => {
    const q = new URLSearchParams();
    if (params?.status && params.status !== "ALL") q.set("status", params.status);
    if (params?.search) q.set("search", params.search);
    const qs = q.toString();
    return apiFetch<{ items: MigrationRow[]; count: number }>(`/migrations${qs ? `?${qs}` : ""}`);
  },
  uploadMigration: async (formData: FormData) => {
    const res = await fetch(`${API_BASE}/migrations`, {
      method: "POST",
      headers: authHeaders(),
      body: formData,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || "Upload failed");
    }
    return res.json() as Promise<{ migration: MigrationRow; files: { path: string; size: number }[]; issues: CSourceIssue[] }>;
  },
  startMigration: (id: string) => apiFetch<{ migration_id: string; status: string }>(`/migrations/${id}/start`, { method: "POST" }),
  getStatus: (id: string) => apiFetch<MigrationRow & { stages: any[] }>(`/migrations/${id}/status`),
  getLogs: (id: string) => apiFetch<{ logs: { level: string; stage: string; message: string; timestamp: string }[] }>(`/migrations/${id}/logs`),
  getIssues: (id: string) => apiFetch<{ issues: CSourceIssue[] }>(`/migrations/${id}/issues`),
  submitCorrection: (id: string, body: { issue_id: string; option_id?: string; user_solution_text?: string; direct_patched_code?: string }) =>
    apiFetch<SolutionValidationResult>(`/migrations/${id}/corrections`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  approveCorrection: (id: string, body: { issue_id: string; proposed_full_code: string; user_solution_text?: string; option_id?: string }) =>
    apiFetch<{ approved: boolean; remaining_issues: CSourceIssue[] }>(`/migrations/${id}/approve`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  skipIssue: (id: string, issue_id: string) =>
    apiFetch<{ issue_id: string; status: string }>(`/migrations/${id}/skip`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ issue_id }),
    }),
  getCode: (id: string) => apiFetch<{ c_files: CodeFile[]; rust_files: CodeFile[]; dependency_graph: any }>(`/migrations/${id}/code`),
  getTests: (id: string) => apiFetch<{ compilation: any; test_suite: any }>(`/migrations/${id}/tests`),
  runCustomTest: (id: string, body: { name?: string; stdin_data: string; args?: string[] }) =>
    apiFetch<{ result: any; test_suite: any }>(`/migrations/${id}/tests/custom`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  getVerification: (id: string) => apiFetch<any>(`/migrations/${id}/verification`),
  getReport: (id: string) => apiFetch<{ migration: MigrationRow; summary: any }>(`/migrations/${id}/report`),
  downloadProjectUrl: (id: string, file?: string) =>
    `${API_BASE}/migrations/${id}/download${file ? `?file=${encodeURIComponent(file)}` : ""}`,
  downloadMarkdownReportUrl: (id: string) => `${API_BASE}/migrations/${id}/report?format=md`,
};
