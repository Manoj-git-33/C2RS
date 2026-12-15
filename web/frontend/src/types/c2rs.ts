export interface StageItem {
  key: string;
  status: "pending" | "running" | "completed" | "failed" | "waiting_for_user";
  started_at?: string | null;
  completed_at?: string | null;
  message?: string;
}

export interface MigrationRow {
  id: string;
  project_name: string;
  input_type: "single" | "project";
  status: string;
  classification?: string | null;
  verification_status?: string | null;
  verification_level?: string | null;
  target_platform?: string;
  started_at?: string | null;
  completed_at?: string | null;
  duration_seconds?: number | null;
  created_at: string;
  error_message?: string | null;
}

export interface DashboardStats {
  total_migrations: number;
  successful_migrations: number;
  failed_migrations: number;
  verified_migrations: number;
  safety_improvements: number;
  average_migration_time_seconds: number;
  recent_migrations: MigrationRow[];
}

export interface CorrectionSuggestion {
  option_id: string;
  title: string;
  description: string;
  reason: string;
  original_code: string;
  proposed_code: string;
  advantages: string[];
  disadvantages: string[];
  side_effects: string[];
  preserves_defined_behaviour: boolean;
}

export interface CSourceIssue {
  issue_id: string;
  file: string;
  line?: number | null;
  column?: number | null;
  function_name?: string | null;
  expression: string;
  code_snippet: string;
  category: string;
  severity: "high" | "medium" | "low";
  confidence: "confirmed" | "potential" | "warning";
  evidence: string;
  explanation_what: string;
  explanation_where: string;
  explanation_why_dangerous: string;
  explanation_conditions: string;
  explanation_impact: string;
  explanation_why_fix: string;
  status: string;
  suggestions: CorrectionSuggestion[];
}

export interface SolutionValidationResult {
  valid: boolean;
  preserves_defined_behaviour: boolean;
  changes_behaviour: boolean;
  behaviour_change_note: string;
  c_compiled: boolean;
  compile_errors: string[];
  compile_warnings: string[];
  original_issue_resolved: boolean;
  newly_introduced_issues: string[];
  summary: string;
  proposed_full_code: string;
  unified_diff: string;
}

export interface CodeFile {
  relative_path: string;
  content: string;
}
