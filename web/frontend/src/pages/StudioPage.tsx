import { useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Circle,
  Code2,
  Copy,
  Download,
  FileCode,
  FileText,
  FlaskConical,
  FolderArchive,
  Loader2,
  Play,
  Send,
  ShieldCheck,
  Sparkles,
  Terminal,
  Upload,
  XCircle,
} from "lucide-react";
import { c2rsApi } from "../services/api";
import type {
  CSourceIssue,
  CodeFile,
  MigrationRow,
  SolutionValidationResult,
  StageItem,
} from "../types/c2rs";

type CenterTab = "split" | "tests" | "verification";

const STAGE_LABELS: Record<string, string> = {
  environment_check: "Environment Check",
  c_analysis: "Clang AST & UB Analysis",
  migration_planning: "Migration Plan & Decisions",
  rust_generation: "Rust Code Generation",
  compilation: "Rust Compilation & Repair",
  automated_testing: "Differential & Boundary Tests",
  verification: "Safety & Equivalence Verify",
  report_generation: "Final Report",
};

export function StudioPage() {
  const { id: routeId } = useParams();
  const navigate = useNavigate();
  const [activeId, setActiveId] = useState<string>(routeId || "");
  const [recent, setRecent] = useState<MigrationRow[]>([]);
  const [statusData, setStatusData] = useState<(MigrationRow & { stages: StageItem[] }) | null>(null);
  const [logs, setLogs] = useState<{ level: string; stage: string; message: string; timestamp: string }[]>([]);
  const [issues, setIssues] = useState<CSourceIssue[]>([]);
  const [codeData, setCodeData] = useState<{ c_files: CodeFile[]; rust_files: CodeFile[]; dependency_graph: any } | null>(null);
  const [selectedCIdx, setSelectedCIdx] = useState(0);
  const [selectedRIdx, setSelectedRIdx] = useState(0);
  const [testData, setTestData] = useState<{ compilation: any; test_suite: any } | null>(null);
  const [verData, setVerData] = useState<{
    verification: any;
    analysis: any;
    plan: any;
    record: any;
    c_line_count?: number;
    rust_line_count?: number;
    duration_seconds?: number;
    report_md?: string;
  } | null>(null);

  const [centerTab, setCenterTab] = useState<CenterTab>("split");
  const [logsOpen, setLogsOpen] = useState(true);
  const [uploadMode, setUploadMode] = useState<"single" | "project">("single");
  const [uploading, setUploading] = useState(false);
  const [customTexts, setCustomTexts] = useState<Record<string, string>>({});
  const [validations, setValidations] = useState<Record<string, SolutionValidationResult>>({});
  const [busyIssue, setBusyIssue] = useState<string | null>(null);
  const [customStdin, setCustomStdin] = useState<string>("");
  const [customArgs, setCustomArgs] = useState<string>("");
  const [runningCustom, setRunningCustom] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const logsEndRef = useRef<HTMLDivElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (routeId) {
      setActiveId(routeId);
    } else {
      setActiveId("");
      setStatusData(null);
      setLogs([]);
      setIssues([]);
      setCodeData(null);
      setTestData(null);
      setVerData(null);
      setValidations({});
      setCustomTexts({});
      setErrorMsg(null);
    }
  }, [routeId]);

  const handleNewWorkspace = () => {
    setActiveId("");
    setStatusData(null);
    setLogs([]);
    setIssues([]);
    setCodeData(null);
    setTestData(null);
    setVerData(null);
    setValidations({});
    setCustomTexts({});
    setErrorMsg(null);
    setCenterTab("split");
    navigate("/");
  };

  const refreshRecent = () => {
    c2rsApi
      .listMigrations()
      .then((res) => {
        setRecent(res.items.slice(0, 8));
      })
      .catch(() => {});
  };

  useEffect(() => {
    refreshRecent();
  }, []);

  const loadMigration = async (migId: string) => {
    try {
      const [st, lg, iss, cd, ts, vr] = await Promise.all([
        c2rsApi.getStatus(migId),
        c2rsApi.getLogs(migId),
        c2rsApi.getIssues(migId),
        c2rsApi.getCode(migId),
        c2rsApi.getTests(migId),
        c2rsApi.getVerification(migId),
      ]);
      setStatusData(st);
      setLogs(lg.logs);
      setIssues(iss.issues);
      setCodeData(cd);
      setTestData(ts);
      setVerData(vr);
      setSelectedCIdx(0);
      setSelectedRIdx(0);
    } catch (e: any) {
      setErrorMsg(e.message);
    }
  };

  useEffect(() => {
    if (!activeId) return;
    loadMigration(activeId);
    const es = new EventSource(`/api/migrations/${activeId}/events`);
    es.onmessage = (ev) => {
      try {
        const parsed = JSON.parse(ev.data);
        if (parsed.stages) {
          setStatusData((prev) => (prev ? { ...prev, stages: parsed.stages } : prev));
        }
        if (parsed.message) {
          setLogs((prev) => [
            ...prev,
            {
              level: parsed.status === "failed" ? "ERROR" : "INFO",
              stage: parsed.stage || "agent",
              message: parsed.message,
              timestamp: parsed.timestamp || new Date().toISOString(),
            },
          ]);
        }
        c2rsApi.getStatus(activeId).then(setStatusData).catch(() => {});
        if (parsed.stage === "done" || parsed.stage === "error") {
          loadMigration(activeId);
          refreshRecent();
          es.close();
        }
      } catch {
        // ignore keepalive
      }
    };
    return () => es.close();
  }, [activeId]);

  useEffect(() => {
    if (logsOpen && logsEndRef.current?.parentElement) {
      const box = logsEndRef.current.parentElement;
      box.scrollTop = box.scrollHeight;
    }
  }, [logs, logsOpen]);

  const handleUploadFile = async (picked: File | null) => {
    if (!picked) return;
    setUploading(true);
    setErrorMsg(null);
    try {
      const isZip = picked.name.toLowerCase().endsWith(".zip");
      const form = new FormData();
      form.append("file", picked);
      form.append("input_type", isZip ? "project" : uploadMode);
      form.append("project_name", picked.name.replace(/\.(c|zip)$/i, ""));
      form.append("target_platform", "host");
      const uploaded = await c2rsApi.uploadMigration(form);
      setActiveId(uploaded.migration.id);
      navigate(`/migrations/${uploaded.migration.id}`);
      refreshRecent();
    } catch (e: any) {
      setErrorMsg(e.message || "Upload failed");
    } finally {
      setUploading(false);
    }
  };

  const handleStartAgent = async () => {
    if (!activeId) return;
    setErrorMsg(null);
    try {
      await c2rsApi.startMigration(activeId);
      await loadMigration(activeId);
    } catch (e: any) {
      setErrorMsg(e.message);
    }
  };

  const handleValidate = async (issueId: string, optionId?: string) => {
    setBusyIssue(issueId);
    setErrorMsg(null);
    try {
      const res = await c2rsApi.submitCorrection(activeId, {
        issue_id: issueId,
        option_id: optionId,
        user_solution_text: optionId ? undefined : customTexts[issueId] || "",
      });
      setValidations((prev) => ({ ...prev, [issueId]: res }));
      const refreshed = await c2rsApi.getIssues(activeId);
      setIssues(refreshed.issues);
    } catch (e: any) {
      setErrorMsg(e.message);
    } finally {
      setBusyIssue(null);
    }
  };

  const handleApprove = async (issueId: string) => {
    const val = validations[issueId];
    if (!val) return;
    setBusyIssue(issueId);
    try {
      const res = await c2rsApi.approveCorrection(activeId, {
        issue_id: issueId,
        proposed_full_code: val.proposed_full_code,
        user_solution_text: customTexts[issueId],
      });
      setIssues(res.remaining_issues);
      setValidations((prev) => {
        const next = { ...prev };
        delete next[issueId];
        return next;
      });
      const cd = await c2rsApi.getCode(activeId);
      setCodeData(cd);
    } catch (e: any) {
      setErrorMsg(e.message);
    } finally {
      setBusyIssue(null);
    }
  };

  const handleSkip = async (issueId: string) => {
    await c2rsApi.skipIssue(activeId, issueId);
    const refreshed = await c2rsApi.getIssues(activeId);
    setIssues(refreshed.issues);
  };

  const handleRunCustomTest = async () => {
    if (!activeId) return;
    setRunningCustom(true);
    setErrorMsg(null);
    try {
      const parsedArgs = customArgs.trim() ? customArgs.trim().split(/\s+/) : [];
      const res = await c2rsApi.runCustomTest(activeId, {
        name: `user_custom_${(testData?.test_suite?.results?.length || 0) + 1}`,
        stdin_data: customStdin,
        args: parsedArgs,
      });
      setTestData((prev) => ({
        compilation: prev?.compilation,
        test_suite: res.test_suite,
      }));
    } catch (e: any) {
      setErrorMsg(e.message || "Custom test execution failed.");
    } finally {
      setRunningCustom(false);
    }
  };

  const activeC = codeData?.c_files?.[selectedCIdx];
  const activeR = codeData?.rust_files?.[selectedRIdx];

  return (
    <div className="flex h-full overflow-hidden">
      {/* LEFT PANE: File Explorer & Session Switcher */}
      <aside className="w-64 shrink-0 border-r border-slate-800/80 bg-[#0d1117] flex flex-col">
        <div className="p-3 border-b border-slate-800/80 space-y-2.5">
          <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            <span>Workspace Input</span>
            <div className="flex rounded-md bg-slate-900 border border-slate-800 p-0.5">
              <button
                onClick={() => setUploadMode("single")}
                className={`px-2 py-0.5 rounded text-[10px] ${
                  uploadMode === "single" ? "bg-indigo-600 text-white" : "text-slate-400"
                }`}
              >
                .C
              </button>
              <button
                onClick={() => setUploadMode("project")}
                className={`px-2 py-0.5 rounded text-[10px] ${
                  uploadMode === "project" ? "bg-indigo-600 text-white" : "text-slate-400"
                }`}
              >
                .ZIP
              </button>
            </div>
          </div>

          <input
            ref={fileInputRef}
            type="file"
            accept={uploadMode === "single" ? ".c" : ".zip"}
            className="hidden"
            onChange={(e) => handleUploadFile(e.target.files?.[0] ?? null)}
          />
          <button
            disabled={uploading}
            onClick={() => fileInputRef.current?.click()}
            className="w-full py-2 px-3 rounded-lg border border-dashed border-indigo-500/40 bg-indigo-950/20 hover:bg-indigo-950/40 text-xs text-indigo-300 flex items-center justify-center gap-2 transition-colors"
          >
            <Upload className="h-3.5 w-3.5" />
            {uploading ? "Analyzing C..." : uploadMode === "single" ? "Open .c File" : "Open .zip Project"}
          </button>
          <button
            type="button"
            onClick={handleNewWorkspace}
            className="w-full py-1.5 px-3 rounded-lg border border-slate-800 bg-slate-900/70 hover:bg-slate-800 text-xs text-slate-300 transition-colors"
          >
            + New Workspace
          </button>
        </div>

        {/* Project File Tree */}
        <div className="flex-1 overflow-y-auto p-3 space-y-4">
          <div>
            <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 mb-1.5">
              C Source Files
            </div>
            <div className="space-y-0.5">
              {(codeData?.c_files || []).map((f, idx) => (
                <button
                  key={f.relative_path}
                  onClick={() => {
                    setSelectedCIdx(idx);
                    setCenterTab("split");
                  }}
                  className={`w-full text-left px-2 py-1.5 rounded text-xs flex items-center gap-2 truncate ${
                    selectedCIdx === idx
                      ? "bg-slate-800 text-slate-100"
                      : "text-slate-400 hover:bg-slate-800/40 hover:text-slate-200"
                  }`}
                >
                  <FileCode className="h-3.5 w-3.5 text-sky-400 shrink-0" />
                  <span className="truncate">{f.relative_path}</span>
                </button>
              ))}
              {(!codeData || codeData.c_files.length === 0) && (
                <div className="text-xs text-slate-600 px-2">No C file loaded</div>
              )}
            </div>
          </div>

          <div>
            <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 mb-1.5">
              Generated Rust
            </div>
            <div className="space-y-0.5">
              {(codeData?.rust_files || []).map((f, idx) => (
                <button
                  key={f.relative_path}
                  onClick={() => {
                    setSelectedRIdx(idx);
                    setCenterTab("split");
                  }}
                  className={`w-full text-left px-2 py-1.5 rounded text-xs flex items-center gap-2 truncate ${
                    selectedRIdx === idx
                      ? "bg-indigo-600/20 text-indigo-200"
                      : "text-slate-400 hover:bg-slate-800/40 hover:text-slate-200"
                  }`}
                >
                  <FolderArchive className="h-3.5 w-3.5 text-amber-400 shrink-0" />
                  <span className="truncate">{f.relative_path}</span>
                </button>
              ))}
              {(!codeData || codeData.rust_files.length === 0) && (
                <div className="text-xs text-slate-600 px-2">Run agent to generate</div>
              )}
            </div>
          </div>
        </div>

        {/* Recent Sessions */}
        <div className="p-3 border-t border-slate-800/80 max-h-44 overflow-y-auto">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 mb-1.5">
            Recent Sessions
          </div>
          <div className="space-y-1">
            {recent.map((r) => (
              <button
                key={r.id}
                onClick={() => {
                  setActiveId(r.id);
                  navigate(`/migrations/${r.id}`);
                }}
                className={`w-full text-left px-2 py-1.5 rounded text-xs flex items-center justify-between ${
                  activeId === r.id ? "bg-slate-800 text-indigo-300" : "text-slate-400 hover:bg-slate-800/40"
                }`}
              >
                <span className="truncate">{r.project_name}</span>
                <span className="text-[10px] text-slate-500">{r.status}</span>
              </button>
            ))}
          </div>
        </div>
      </aside>

      {/* CENTER PANE: Split C <-> Rust Editor + Tests + Verification */}
      <section className="flex-1 min-w-0 flex flex-col bg-[#0b0e14]">
        <div className="h-11 shrink-0 border-b border-slate-800/80 px-4 flex items-center justify-between bg-[#0d1117]/60">
          <div className="flex items-center gap-1">
            {[
              { id: "split" as const, label: "C ↔ Rust Code", icon: Code2 },
              { id: "tests" as const, label: "Tests & I/O", icon: FlaskConical },
              { id: "verification" as const, label: "Verification & Report", icon: ShieldCheck },
            ].map(({ id: tid, label, icon: Icon }) => (
              <button
                key={tid}
                onClick={() => setCenterTab(tid)}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium ${
                  centerTab === tid
                    ? "bg-slate-800 text-slate-100"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                {label}
              </button>
            ))}
          </div>

          <div className="flex items-center gap-2">
            {codeData && codeData.rust_files.length > 0 && (
              <a
                href={c2rsApi.downloadProjectUrl(activeId)}
                className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md border border-slate-700 hover:bg-slate-800 text-xs text-slate-200"
              >
                <Download className="h-3.5 w-3.5" />
                Export Rust ZIP
              </a>
            )}
          </div>
        </div>

        {(errorMsg || (statusData as any)?.structured_errors?.length > 0 || statusData?.error_message) && (
          <div className="m-3 space-y-2">
            {errorMsg && (
              <div className="rounded-lg border border-rose-500/40 bg-rose-950/30 px-3 py-2 text-xs text-rose-300">
                {errorMsg}
              </div>
            )}
            {((statusData as any)?.structured_errors || []).map((err: any) => (
              <div
                key={err.error_id}
                className="rounded-lg border border-rose-500/40 bg-rose-950/25 p-3 text-xs space-y-1"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="px-2 py-0.5 rounded bg-rose-500/20 border border-rose-500/40 font-mono font-semibold text-rose-300">
                      {err.error_id}
                    </span>
                    <span className="font-semibold text-rose-200">{err.stage}</span>
                    {err.file && (
                      <span className="font-mono text-slate-300">
                        {err.file}{err.line ? `:${err.line}` : ""}{err.function_name ? ` (${err.function_name})` : ""}
                      </span>
                    )}
                  </div>
                  <span className="text-[11px] text-rose-300/80">{err.category}</span>
                </div>
                {err.condition && <div className="text-slate-300">Condition: {err.condition}</div>}
                <div className="text-rose-200">{err.message}</div>
                {err.suggested_action && (
                  <div className="text-amber-300/90">Suggested fix: {err.suggested_action}</div>
                )}
              </div>
            ))}
            {(!((statusData as any)?.structured_errors?.length) && statusData?.error_message) && (
              <div className="rounded-lg border border-rose-500/40 bg-rose-950/30 px-3 py-2 text-xs text-rose-300 font-mono">
                {statusData.error_message}
              </div>
            )}
          </div>
        )}

        {!activeId ? (
          <div className="flex-1 flex flex-col items-center justify-center text-center p-8">
            <div className="h-14 w-14 rounded-2xl bg-indigo-600/15 border border-indigo-500/30 flex items-center justify-center text-indigo-400 mb-4">
              <Sparkles className="h-7 w-7" />
            </div>
            <h2 className="text-lg font-semibold text-slate-100">Welcome to C2RS AI Agent Studio</h2>
            <p className="text-sm text-slate-400 max-w-md mt-2">
              Open a <code className="text-indigo-300">.c</code> file or <code className="text-indigo-300">.zip</code> C
              project on the left. The agent will inspect AST/UB issues, collaborate with you on fixes, generate safe
              Rust, and verify differential equivalence.
            </p>
          </div>
        ) : centerTab === "split" ? (
          <div className="flex-1 min-h-0 grid grid-cols-1 xl:grid-cols-2 divide-y xl:divide-y-0 xl:divide-x divide-slate-800/80">
            {/* Left: Original C */}
            <div className="flex flex-col min-h-0">
              <div className="px-4 py-2 border-b border-slate-800/70 bg-[#0d1117]/40 flex items-center justify-between text-xs">
                <span className="text-sky-300 font-mono">{activeC?.relative_path || "Original C"}</span>
                {activeC && (
                  <button
                    onClick={() => navigator.clipboard.writeText(activeC.content)}
                    className="text-slate-400 hover:text-slate-200 inline-flex items-center gap-1"
                  >
                    <Copy className="h-3 w-3" /> Copy
                  </button>
                )}
              </div>
              <div className="flex-1 overflow-auto font-mono text-xs leading-relaxed py-2">
                {activeC ? (
                  activeC.content.split("\n").map((lineText, idx) => {
                    const lineNo = idx + 1;
                    const hasIssue = issues.some(
                      (i) => activeC.relative_path.endsWith(i.file) && i.line === lineNo
                    );
                    return (
                      <div
                        key={lineNo}
                        className={`flex px-3 ${hasIssue ? "bg-amber-500/10" : "hover:bg-slate-900/50"}`}
                      >
                        <span
                          className={`w-10 shrink-0 select-none text-right pr-3 ${
                            hasIssue ? "text-amber-400 font-semibold" : "text-slate-600"
                          }`}
                        >
                          {lineNo}
                        </span>
                        <span className="text-slate-300 whitespace-pre">{lineText || " "}</span>
                      </div>
                    );
                  })
                ) : (
                  <div className="px-4 py-2 text-slate-500">// No C source loaded</div>
                )}
              </div>
            </div>

            {/* Right: Generated Rust */}
            <div className="flex flex-col min-h-0">
              <div className="px-4 py-2 border-b border-slate-800/70 bg-[#0d1117]/40 flex items-center justify-between text-xs">
                <span className="text-emerald-300 font-mono">{activeR?.relative_path || "Generated Rust"}</span>
                <div className="flex items-center gap-3">
                  {activeR && (
                    <>
                      <button
                        onClick={() => navigator.clipboard.writeText(activeR.content)}
                        className="text-slate-400 hover:text-slate-200 inline-flex items-center gap-1"
                      >
                        <Copy className="h-3 w-3" /> Copy
                      </button>
                      <a
                        href={c2rsApi.downloadProjectUrl(activeId, activeR.relative_path)}
                        className="text-indigo-400 hover:text-indigo-300"
                      >
                        Download .rs
                      </a>
                    </>
                  )}
                </div>
              </div>
              <div className="flex-1 overflow-auto font-mono text-xs leading-relaxed py-2">
                {activeR ? (
                  activeR.content.split("\n").map((lineText, idx) => {
                    const lineNo = idx + 1;
                    return (
                      <div key={lineNo} className="flex px-3 hover:bg-slate-900/50">
                        <span className="w-10 shrink-0 select-none text-right pr-3 text-slate-600">
                          {lineNo}
                        </span>
                        <span className="text-emerald-200 whitespace-pre">{lineText || " "}</span>
                      </div>
                    );
                  })
                ) : (
                  <div className="px-4 py-2 text-emerald-300/70">
                    // Click &apos;Run Agent&apos; in the right panel to generate Rust
                  </div>
                )}
              </div>
            </div>
          </div>
        ) : centerTab === "tests" ? (
          <div className="flex-1 overflow-auto p-5 space-y-4">
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
              <div className="rounded-lg border border-slate-800 bg-[#0d1117] p-3">
                <div className="text-[11px] text-slate-400">GCC Compile</div>
                <div className="text-sm font-semibold mt-1">{testData?.test_suite?.c_compiled ? "PASS" : "—"}</div>
              </div>
              <div className="rounded-lg border border-slate-800 bg-[#0d1117] p-3">
                <div className="text-[11px] text-slate-400">Rust Compile</div>
                <div className="text-sm font-semibold mt-1">{testData?.compilation?.compiled ? "PASS" : "—"}</div>
              </div>
              <div className="rounded-lg border border-slate-800 bg-[#0d1117] p-3">
                <div className="text-[11px] text-slate-400">Differential Tests</div>
                <div className="text-sm font-semibold mt-1">
                  {testData?.test_suite ? `${testData.test_suite.passed_tests}/${testData.test_suite.total_tests}` : "—"}
                </div>
              </div>
              <div className="rounded-lg border border-slate-800 bg-[#0d1117] p-3">
                <div className="text-[11px] text-slate-400">Branch Coverage</div>
                <div className="text-sm font-semibold mt-1">
                  {testData?.test_suite?.branch_coverage ? `${testData.test_suite.branch_coverage.coverage_percent}%` : "—"}
                </div>
              </div>
            </div>

            <div className="rounded-xl border border-slate-800 bg-[#0d1117] p-4 space-y-3">
              <div className="flex items-center justify-between">
                <div className="text-xs font-semibold text-slate-200">
                  Run Custom Input Against Both C &amp; Rust
                </div>
                <span className="text-[11px] text-slate-400">
                  Compiles &amp; verifies stdout, stderr, and exit codes live
                </span>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5">
                <textarea
                  rows={2}
                  value={customStdin}
                  onChange={(e) => setCustomStdin(e.target.value)}
                  placeholder={"Enter custom stdin (e.g. 10\\n5\\n or 3 10 20 30)"}
                  className="md:col-span-2 px-3 py-2 rounded-lg bg-slate-950 border border-slate-800 font-mono text-xs text-slate-100 focus:outline-none focus:border-indigo-500"
                />
                <div className="flex flex-col gap-2">
                  <input
                    type="text"
                    value={customArgs}
                    onChange={(e) => setCustomArgs(e.target.value)}
                    placeholder="Optional CLI args (space-separated)"
                    className="px-3 py-1.5 rounded-lg bg-slate-950 border border-slate-800 font-mono text-xs text-slate-100 focus:outline-none focus:border-indigo-500"
                  />
                  <button
                    disabled={runningCustom}
                    onClick={handleRunCustomTest}
                    className="px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white text-xs font-medium inline-flex items-center justify-center gap-1.5"
                  >
                    <Play className="h-3.5 w-3.5" />
                    {runningCustom ? "Running C & Rust..." : "Run & Verify"}
                  </button>
                </div>
              </div>
            </div>

            <div className="space-y-3">
              {(testData?.test_suite?.results || []).map((r: any, idx: number) => {
                const eq = r.equivalence_classification || (r.behaviourally_equivalent ? "BEHAVIOUR_PRESERVED" : "MISMATCH");
                const badgeCls =
                  eq === "BEHAVIOUR_PRESERVED"
                    ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/30"
                    : eq === "SAFER_BEHAVIOUR"
                    ? "bg-amber-500/15 text-amber-300 border-amber-500/30"
                    : eq === "UNVERIFIABLE"
                    ? "bg-sky-500/15 text-sky-300 border-sky-500/30"
                    : "bg-rose-500/15 text-rose-300 border-rose-500/30";
                return (
                  <div key={idx} className="rounded-xl border border-slate-800 bg-[#0d1117] overflow-hidden">
                    <div className="px-4 py-2.5 border-b border-slate-800/80 bg-slate-950/60 flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2 text-xs">
                        <span className="text-slate-500 font-mono">
                          [Test {idx + 1}/{testData?.test_suite?.results?.length || 0}]
                        </span>
                        <span className="font-semibold text-slate-100">{r.test_case.name}</span>
                        <span className="text-slate-400">({r.test_case.category})</span>
                        {r.ub_reason && (
                          <span className="px-2 py-0.5 rounded bg-slate-800 text-[10px] font-mono text-amber-300">
                            {r.ub_reason}
                          </span>
                        )}
                      </div>
                      <span className={`px-2.5 py-0.5 rounded-full text-[11px] font-medium border ${badgeCls}`}>
                        {eq}
                      </span>
                    </div>

                    <div className="p-3.5 space-y-2.5 text-xs">
                      <div>
                        <div className="text-[11px] font-medium text-slate-400 mb-1">Input:</div>
                        <pre className="p-2.5 rounded-lg bg-slate-950 border border-slate-800/80 font-mono text-slate-300 whitespace-pre-wrap break-words max-h-32 overflow-y-auto">
                          {r.test_case.stdin_data || (r.test_case.args?.length ? `args: ${r.test_case.args.join(" ")}` : "(empty)")}
                        </pre>
                      </div>

                      <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
                        <div>
                          <div className="text-[11px] font-medium text-sky-300 mb-1">
                            C output (exit={r.c_outcome.exit_code ?? "?"}):
                          </div>
                          <pre className="p-2.5 rounded-lg bg-slate-950 border border-slate-800/80 font-mono text-slate-200 whitespace-pre-wrap break-words max-h-48 overflow-y-auto">
                            {r.c_outcome.stdout || "(empty)"}
                          </pre>
                        </div>
                        <div>
                          <div className="text-[11px] font-medium text-emerald-300 mb-1">
                            Rust output (exit={r.rust_outcome.exit_code ?? "?"}):
                          </div>
                          <pre className="p-2.5 rounded-lg bg-slate-950 border border-slate-800/80 font-mono text-emerald-200 whitespace-pre-wrap break-words max-h-48 overflow-y-auto">
                            {r.rust_outcome.stdout || "(empty)"}
                          </pre>
                        </div>
                      </div>

                      {r.differences?.length > 0 && eq !== "BEHAVIOUR_PRESERVED" && (
                        <div className="text-[11px] text-amber-300/90 bg-amber-950/20 border border-amber-500/20 rounded-md px-2.5 py-1.5">
                          {r.differences.join(" | ")}
                        </div>
                      )}
                    </div>
                  </div>
                );
              })}
              {(!testData?.test_suite?.results || testData.test_suite.results.length === 0) && (
                <div className="rounded-lg border border-slate-800 bg-[#0d1117] p-6 text-center text-xs text-slate-400">
                  No test cases executed yet. Click Run Agent to run differential tests.
                </div>
              )}
            </div>
          </div>
        ) : (
          <div className="flex-1 overflow-auto p-5 space-y-4">
            {verData?.verification ? (
              <div className="rounded-xl border border-slate-800 bg-[#0d1117] p-5 space-y-4">
                <div className="flex items-center justify-between">
                  <div>
                    <div className="text-base font-semibold text-slate-100">
                      Status: {verData.verification.status}
                    </div>
                    <div className="text-xs text-slate-400 mt-0.5">
                      {verData.verification.behaviour_classification} • Level:{" "}
                      {verData.verification.verification_level || "N/A"}
                    </div>
                  </div>
                  <a
                    href={c2rsApi.downloadMarkdownReportUrl(activeId)}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-700 hover:bg-slate-800 text-xs text-slate-200"
                  >
                    <FileText className="h-3.5 w-3.5" /> Report .md
                  </a>
                </div>
                <div className="grid grid-cols-2 md:grid-cols-5 gap-2.5 text-xs">
                  {Object.entries(verData.verification.checklist || {}).map(([k, v]) => (
                    <div key={k} className="p-2.5 rounded-lg bg-slate-950 border border-slate-800">
                      <div className="text-slate-400 capitalize">{k.replace(/_/g, " ")}</div>
                      <div className="font-semibold text-slate-100 mt-1">{String(v)}</div>
                    </div>
                  ))}
                </div>

                {/* Code Size, Compilation Times & Coverage Metrics */}
                <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-2.5 text-xs">
                  <div className="p-2.5 rounded-lg bg-slate-950 border border-slate-800">
                    <div className="text-slate-400">C Lines → Rust Lines</div>
                    <div className="font-semibold text-slate-100 mt-1">
                      {verData.c_line_count ?? "—"} → {verData.rust_line_count ?? "—"}
                    </div>
                  </div>
                  <div className="p-2.5 rounded-lg bg-slate-950 border border-slate-800">
                    <div className="text-slate-400">C Compile (GCC)</div>
                    <div className="font-semibold text-slate-100 mt-1">
                      {testData?.test_suite?.c_compile_time_seconds != null
                        ? `${testData.test_suite.c_compile_time_seconds}s`
                        : "—"}
                    </div>
                  </div>
                  <div className="p-2.5 rounded-lg bg-slate-950 border border-slate-800">
                    <div className="text-slate-400">Rust Compile</div>
                    <div className="font-semibold text-slate-100 mt-1">
                      {testData?.compilation?.compile_time_seconds != null
                        ? `${testData.compilation.compile_time_seconds}s`
                        : "—"}
                    </div>
                  </div>
                  <div className="p-2.5 rounded-lg bg-slate-950 border border-slate-800">
                    <div className="text-slate-400">Total Duration</div>
                    <div className="font-semibold text-slate-100 mt-1">
                      {verData.duration_seconds != null ? `${verData.duration_seconds}s` : "—"}
                    </div>
                  </div>
                  <div className="p-2.5 rounded-lg bg-slate-950 border border-slate-800">
                    <div className="text-slate-400">Branch Coverage</div>
                    <div className="font-semibold text-slate-100 mt-1">
                      {testData?.test_suite?.branch_coverage
                        ? `${testData.test_suite.branch_coverage.coverage_percent}% (${testData.test_suite.branch_coverage.executed_branches}/${testData.test_suite.branch_coverage.total_branches})`
                        : "—"}
                    </div>
                  </div>
                  <div className="p-2.5 rounded-lg bg-slate-950 border border-slate-800">
                    <div className="text-slate-400">Target ABI / Confidence</div>
                    <div className="font-semibold text-slate-100 mt-1">
                      {verData.analysis?.type_profile?.target_info?.data_model || "Host"} ·{" "}
                      {verData.plan?.confidence_level || "high"}
                    </div>
                  </div>
                </div>

                {/* UB & Overflow Analysis */}
                {verData.analysis?.ub_report && (
                  <div className="rounded-lg border border-slate-800 bg-slate-950 p-3.5 text-xs space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-slate-200">UB &amp; Overflow Analysis</span>
                      <span className="text-slate-400">
                        Critical UB: {verData.analysis.ub_report.has_critical_ub ? "YES" : "NO"} · Categories:{" "}
                        {verData.analysis.ub_report.categories_flagged?.join(", ") || "None"}
                      </span>
                    </div>
                    {(verData.analysis.ub_report.findings || []).slice(0, 6).map((f: any, idx: number) => (
                      <div key={idx} className="text-slate-300">
                        • <span className="text-amber-300">[{String(f.severity).toUpperCase()}]</span> {f.category} (line{" "}
                        {f.line ?? "?"}): {f.message}
                      </div>
                    ))}
                  </div>
                )}

                {/* Repair History & Memory Safety Notes */}
                {(verData.record?.repair_history?.length > 0 || verData.verification.memory_safety_notes?.length > 0) && (
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                    {verData.record?.repair_history?.length > 0 && (
                      <div className="rounded-lg border border-slate-800 bg-slate-950 p-3.5 space-y-1.5">
                        <div className="font-semibold text-slate-200">Repair History</div>
                        {verData.record.repair_history.map((rh: any, idx: number) => (
                          <div key={idx} className="text-slate-300">
                            • {rh.stage} #{rh.attempt}: <span className="text-indigo-300">{rh.outcome}</span> — {rh.summary}
                          </div>
                        ))}
                      </div>
                    )}
                    {verData.verification.memory_safety_notes?.length > 0 && (
                      <div className="rounded-lg border border-slate-800 bg-slate-950 p-3.5 space-y-1.5">
                        <div className="font-semibold text-slate-200">Memory Safety &amp; Verification Notes</div>
                        {verData.verification.memory_safety_notes.map((n: string, idx: number) => (
                          <div key={idx} className="text-slate-300">• {n}</div>
                        ))}
                      </div>
                    )}
                  </div>
                )}

                {verData.verification.unverified_notes?.length > 0 && (
                  <div className="rounded-lg border border-amber-500/30 bg-amber-950/20 p-3 text-xs text-amber-200 space-y-1">
                    {verData.verification.unverified_notes.map((n: string, i: number) => (
                      <div key={i}>• {n}</div>
                    ))}
                  </div>
                )}

                {verData.record?.llm_models_used?.length > 0 && (
                  <div className="text-xs text-slate-400">
                    LLM Models Used: {verData.record.llm_models_used.join(", ")}
                  </div>
                )}

                {verData.report_md && (
                  <div className="rounded-lg border border-slate-800 bg-slate-950 overflow-hidden">
                    <div className="px-3.5 py-2 border-b border-slate-800 text-xs font-semibold text-slate-300">
                      Full Migration Report (Markdown)
                    </div>
                    <pre className="p-3.5 text-xs font-mono text-slate-300 whitespace-pre-wrap max-h-72 overflow-y-auto">
                      {verData.report_md}
                    </pre>
                  </div>
                )}
              </div>
            ) : (
              <div className="text-sm text-slate-400">Run the agent to generate verification results.</div>
            )}
          </div>
        )}
      </section>

      {/* RIGHT PANE: AI Agent Copilot & Live Execution Feed */}
      <aside className="w-[400px] shrink-0 border-l border-slate-800/80 bg-[#0d1117] flex flex-col">
        <div className="h-11 shrink-0 px-4 border-b border-slate-800/80 flex items-center justify-between">
          <div className="flex items-center gap-2 text-xs font-semibold text-slate-200">
            <Bot className="h-4 w-4 text-indigo-400" />
            <span>C2RS Migration Agent</span>
          </div>
          {activeId && statusData?.status !== "RUNNING" && (
            <button
              onClick={handleStartAgent}
              className="inline-flex items-center gap-1.5 px-3 py-1 rounded-md bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-medium"
            >
              <Play className="h-3 w-3" />
              {statusData?.status === "CREATED" ? "Run Agent" : "Re-run"}
            </button>
          )}
        </div>

        <div className="flex-1 overflow-y-auto p-3.5 space-y-4">
          {/* Live Stage Pipeline */}
          {activeId && (
            <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 space-y-2">
              <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                <span>Agent Pipeline</span>
                <span className="text-indigo-300">{statusData?.status || "READY"}</span>
              </div>
              <div className="space-y-1.5">
                {(statusData?.stages || []).map((st) => (
                  <div key={st.key} className="flex items-center justify-between text-xs">
                    <div className="flex items-center gap-2">
                      {st.status === "completed" && <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />}
                      {st.status === "running" && <Loader2 className="h-3.5 w-3.5 text-indigo-400 animate-spin" />}
                      {st.status === "failed" && <XCircle className="h-3.5 w-3.5 text-rose-400" />}
                      {st.status === "pending" && <Circle className="h-3.5 w-3.5 text-slate-700" />}
                      <span className={st.status === "pending" ? "text-slate-500" : "text-slate-200"}>
                        {STAGE_LABELS[st.key] || st.key}
                      </span>
                    </div>
                  </div>
                ))}
                {(!statusData?.stages || statusData.stages.length === 0) && (
                  <div className="text-xs text-slate-500">Ready — click Run Agent or resolve C issues below first.</div>
                )}
              </div>
            </div>
          )}

          {/* Interactive C Error Copilot Cards */}
          {issues.length > 0 && (
            <div className="space-y-3">
              <div className="text-[11px] font-semibold uppercase tracking-wider text-amber-300 flex items-center gap-1.5">
                <AlertTriangle className="h-3.5 w-3.5" />
                <span>{issues.length} C Issue(s) Detected</span>
              </div>
              {issues.map((iss) => {
                const val = validations[iss.issue_id];
                return (
                  <div key={iss.issue_id} className="rounded-xl border border-slate-800 bg-slate-950/80 p-3 space-y-2.5">
                    <div className="flex items-center justify-between gap-2 text-xs">
                      <span className="font-semibold text-slate-200">
                        {iss.issue_id} · {iss.category.replace(/_/g, " ")}
                      </span>
                      <span
                        className={`text-[10px] px-2 py-0.5 rounded font-medium ${
                          iss.confidence === "confirmed"
                            ? "bg-rose-500/20 text-rose-300"
                            : "bg-amber-500/15 text-amber-300"
                        }`}
                      >
                        {iss.severity} · {iss.confidence}
                      </span>
                    </div>

                    <div className="text-[11px] font-mono text-sky-300">
                      {iss.file}:{iss.line ?? "?"}
                      {iss.function_name ? ` in ${iss.function_name}()` : ""}
                    </div>

                    {iss.expression && (
                      <pre className="px-2.5 py-1.5 rounded bg-[#0d1117] border border-slate-800/80 font-mono text-[11px] text-amber-200 overflow-x-auto">
                        {iss.expression}
                      </pre>
                    )}

                    <div className="text-xs text-slate-300 space-y-1">
                      <p>{iss.explanation_what}</p>
                      {iss.explanation_why_dangerous && (
                        <p className="text-[11px] text-slate-400">
                          <span className="text-slate-300 font-medium">Why:</span> {iss.explanation_why_dangerous}
                        </p>
                      )}
                    </div>

                    {iss.suggestions.length > 0 && (
                      <div className="space-y-1.5">
                        {iss.suggestions.map((sug) => (
                          <button
                            key={sug.option_id}
                            type="button"
                            disabled={busyIssue === iss.issue_id}
                            onClick={() => handleValidate(iss.issue_id, sug.option_id)}
                            className="w-full text-left px-2.5 py-1.5 rounded-md bg-slate-900 hover:bg-indigo-600/25 border border-slate-800 hover:border-indigo-500/40 transition-colors cursor-pointer active:scale-[0.99] disabled:opacity-50 disabled:cursor-not-allowed"
                          >
                            <div className="text-[11px] font-medium text-indigo-300 flex items-center justify-between">
                              <span>{sug.option_id}: {sug.title}</span>
                              {busyIssue === iss.issue_id && (
                                <span className="text-[10px] text-indigo-400">Validating...</span>
                              )}
                            </div>
                            <div className="text-[10px] text-slate-400 mt-0.5">{sug.description}</div>
                          </button>
                        ))}
                        <button
                          type="button"
                          disabled={busyIssue === iss.issue_id}
                          onClick={() => handleSkip(iss.issue_id)}
                          className="px-2 py-0.5 rounded text-[11px] text-slate-400 hover:text-slate-200 cursor-pointer disabled:opacity-50"
                        >
                          {iss.status === "SKIPPED_WITH_ACKNOWLEDGEMENT" ? "Skipped ✓" : "Acknowledge & Skip"}
                        </button>
                      </div>
                    )}
                    <div className="flex gap-1.5">
                      <input
                        type="text"
                        value={customTexts[iss.issue_id] || ""}
                        onChange={(e) => setCustomTexts((p) => ({ ...p, [iss.issue_id]: e.target.value }))}
                        onKeyDown={(e) => {
                          if (e.key === "Enter" && (customTexts[iss.issue_id] || "").trim() && busyIssue !== iss.issue_id) {
                            handleValidate(iss.issue_id);
                          }
                        }}
                        placeholder="Tell agent how to fix..."
                        className="flex-1 px-2.5 py-1.5 rounded-lg bg-[#0d1117] border border-slate-800 text-xs text-slate-100"
                      />
                      <button
                        type="button"
                        disabled={busyIssue === iss.issue_id || !(customTexts[iss.issue_id] || "").trim()}
                        onClick={() => handleValidate(iss.issue_id)}
                        className="px-2.5 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-40 text-white cursor-pointer disabled:cursor-not-allowed"
                      >
                        {busyIssue === iss.issue_id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
                      </button>
                    </div>
                    {val && (
                      <div
                        className={`rounded-lg border p-2.5 space-y-2 text-xs ${
                          val.valid ? "border-emerald-500/40 bg-emerald-950/20" : "border-rose-500/40 bg-rose-950/20"
                        }`}
                      >
                        <div className="text-slate-200 font-medium">{val.summary}</div>
                        {val.unified_diff && (
                          <pre className="p-2 rounded bg-slate-950 font-mono text-[11px] text-slate-300 overflow-x-auto">
                            {val.unified_diff}
                          </pre>
                        )}
                        {val.valid && (
                          <button
                            type="button"
                            disabled={busyIssue === iss.issue_id}
                            onClick={() => handleApprove(iss.issue_id)}
                            className="w-full py-1.5 rounded-md bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white font-medium cursor-pointer active:scale-[0.99] disabled:cursor-not-allowed"
                          >
                            {busyIssue === iss.issue_id ? "Applying Patch..." : "Approve & Apply Patch"}
                          </button>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Collapsible Live Agent Terminal */}
        <div className="border-t border-slate-800/80 bg-[#090b10]">
          <button
            onClick={() => setLogsOpen((o) => !o)}
            className="w-full px-3.5 py-2 flex items-center justify-between text-xs text-slate-300 hover:bg-slate-900/50"
          >
            <span className="inline-flex items-center gap-1.5 font-medium">
              <Terminal className="h-3.5 w-3.5 text-indigo-400" />
              Agent Console ({logs.length})
            </span>
            {logsOpen ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronUp className="h-3.5 w-3.5" />}
          </button>
          {logsOpen && (
            <div className="px-3.5 pb-3 font-mono text-[11px] max-h-40 overflow-y-auto space-y-0.5">
              {logs.map((lg, i) => (
                <div key={i} className={lg.level === "ERROR" ? "text-rose-400" : "text-slate-400"}>
                  <span className="text-indigo-400">[{lg.stage}]</span> {lg.message}
                </div>
              ))}
              {logs.length === 0 && <div className="text-slate-600">No agent logs yet.</div>}
              <div ref={logsEndRef} />
            </div>
          )}
        </div>
      </aside>
    </div>
  );
}
