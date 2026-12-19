import { useEffect, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import {
  AlertTriangle,
  CheckCircle2,
  Circle,
  Code2,
  Copy,
  Download,
  FileText,
  FlaskConical,
  Loader2,
  Play,
  ShieldCheck,
  Terminal,
  Wrench,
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

type TabId = "progress" | "issues" | "code" | "tests" | "verification";

const STAGE_LABELS: Record<string, string> = {
  environment_check: "Environment Check",
  c_analysis: "C Analysis",
  migration_planning: "Migration Planning",
  rust_generation: "Rust Code Generation",
  compilation: "Compilation",
  automated_testing: "Automated Testing",
  verification: "Verification",
  report_generation: "Report Generation",
};

export function WorkspacePage() {
  const { id = "" } = useParams();
  const [tab, setTab] = useState<TabId>("progress");
  const [statusData, setStatusData] = useState<(MigrationRow & { stages: StageItem[] }) | null>(null);
  const [logs, setLogs] = useState<{ level: string; stage: string; message: string; timestamp: string }[]>([]);
  const [issues, setIssues] = useState<CSourceIssue[]>([]);
  const [codeData, setCodeData] = useState<{ c_files: CodeFile[]; rust_files: CodeFile[]; dependency_graph: any } | null>(null);
  const [selectedCIdx, setSelectedCIdx] = useState(0);
  const [selectedRIdx, setSelectedRIdx] = useState(0);
  const [testData, setTestData] = useState<{ compilation: any; test_suite: any } | null>(null);
  const [verData, setVerData] = useState<{ verification: any; analysis: any; record: any } | null>(null);
  const [customTexts, setCustomTexts] = useState<Record<string, string>>({});
  const [validations, setValidations] = useState<Record<string, SolutionValidationResult>>({});
  const [busyIssue, setBusyIssue] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const logsEndRef = useRef<HTMLDivElement | null>(null);

  const loadAll = async () => {
    try {
      const [st, lg, iss, cd, ts, vr] = await Promise.all([
        c2rsApi.getStatus(id),
        c2rsApi.getLogs(id),
        c2rsApi.getIssues(id),
        c2rsApi.getCode(id),
        c2rsApi.getTests(id),
        c2rsApi.getVerification(id),
      ]);
      setStatusData(st);
      setLogs(lg.logs);
      setIssues(iss.issues);
      setCodeData(cd);
      setTestData(ts);
      setVerData(vr);
    } catch (e: any) {
      setErrorMsg(e.message);
    }
  };

  useEffect(() => {
    if (!id) return;
    loadAll();
    const es = new EventSource(`/api/migrations/${id}/events`);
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
              stage: parsed.stage || "system",
              message: parsed.message,
              timestamp: parsed.timestamp || new Date().toISOString(),
            },
          ]);
        }
        c2rsApi.getStatus(id).then(setStatusData).catch(() => {});
        if (parsed.stage === "done" || parsed.stage === "error") {
          loadAll();
          es.close();
        }
      } catch {
        // ignore keepalive parse errors
      }
    };
    return () => es.close();
  }, [id]);

  useEffect(() => {
    logsEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [logs]);

  const handleStart = async () => {
    setErrorMsg(null);
    try {
      await c2rsApi.startMigration(id);
      await loadAll();
    } catch (e: any) {
      setErrorMsg(e.message);
    }
  };

  const handleValidate = async (issueId: string, optionId?: string) => {
    setBusyIssue(issueId);
    setErrorMsg(null);
    try {
      const res = await c2rsApi.submitCorrection(id, {
        issue_id: issueId,
        option_id: optionId,
        user_solution_text: optionId ? undefined : customTexts[issueId] || "",
      });
      setValidations((prev) => ({ ...prev, [issueId]: res }));
      const refreshed = await c2rsApi.getIssues(id);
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
      const res = await c2rsApi.approveCorrection(id, {
        issue_id: issueId,
        proposed_full_code: val.proposed_full_code,
        user_solution_text: customTexts[issueId],
      });
      setIssues(res.remaining_issues);
      setValidations((prev) => {
        const copy = { ...prev };
        delete copy[issueId];
        return copy;
      });
      const cd = await c2rsApi.getCode(id);
      setCodeData(cd);
    } catch (e: any) {
      setErrorMsg(e.message);
    } finally {
      setBusyIssue(null);
    }
  };

  const handleSkip = async (issueId: string) => {
    await c2rsApi.skipIssue(id, issueId);
    const refreshed = await c2rsApi.getIssues(id);
    setIssues(refreshed.issues);
  };

  const tabs: { id: TabId; label: string; icon: any; badge?: number }[] = [
    { id: "progress", label: "Live Progress", icon: Terminal },
    { id: "issues", label: "C Issues & Correction", icon: Wrench, badge: issues.length },
    { id: "code", label: "Code Comparison", icon: Code2 },
    { id: "tests", label: "Compilation & Tests", icon: FlaskConical },
    { id: "verification", label: "Verification & Report", icon: ShieldCheck },
  ];

  const activeC = codeData?.c_files?.[selectedCIdx];
  const activeR = codeData?.rust_files?.[selectedRIdx];

  return (
    <div className="max-w-7xl mx-auto space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <div>
          <div className="flex items-center gap-3">
            <h1 className="text-xl font-semibold text-slate-100">
              {statusData?.project_name || id}
            </h1>
            <span className="px-2.5 py-0.5 rounded-full text-xs font-medium bg-indigo-500/20 text-indigo-300 border border-indigo-500/30">
              {statusData?.status || "LOADING"}
            </span>
            {statusData?.classification && (
              <span className="px-2.5 py-0.5 rounded-full text-xs font-medium bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
                {statusData.classification}
              </span>
            )}
          </div>
          <div className="text-xs text-slate-400 mt-1 font-mono">
            ID: {id} • Type: {statusData?.input_type || "—"} • Duration:{" "}
            {statusData?.duration_seconds != null ? `${statusData.duration_seconds}s` : "—"}
          </div>
        </div>

        <div className="flex items-center gap-2">
          {statusData?.status !== "RUNNING" && (
            <button
              onClick={handleStart}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-sm font-medium"
            >
              <Play className="h-4 w-4" />
              {statusData?.status === "CREATED" ? "Run Migration" : "Re-run Migration"}
            </button>
          )}
          {codeData && codeData.rust_files.length > 0 && (
            <a
              href={c2rsApi.downloadProjectUrl(id)}
              className="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg border border-slate-700 hover:bg-slate-800 text-slate-200 text-sm font-medium"
            >
              <Download className="h-4 w-4" />
              Download Rust ZIP
            </a>
          )}
        </div>
      </div>

      {errorMsg && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-950/30 px-4 py-3 text-sm text-rose-300">
          {errorMsg}
        </div>
      )}

      <div className="flex flex-wrap gap-2 border-b border-slate-800 pb-2">
        {tabs.map(({ id: tid, label, icon: Icon, badge }) => (
          <button
            key={tid}
            onClick={() => setTab(tid)}
            className={`inline-flex items-center gap-2 px-3.5 py-2 rounded-lg text-sm font-medium transition-colors ${
              tab === tid
                ? "bg-slate-800 text-indigo-300 border border-slate-700"
                : "text-slate-400 hover:text-slate-200 hover:bg-slate-900"
            }`}
          >
            <Icon className="h-4 w-4" />
            {label}
            {badge !== undefined && badge > 0 && (
              <span className="px-1.5 py-0.2 rounded-full text-xs bg-amber-500/20 text-amber-300">{badge}</span>
            )}
          </button>
        ))}
      </div>

      {tab === "progress" && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
          <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
            <h2 className="text-sm font-semibold text-slate-200">Migration Stages</h2>
            <div className="space-y-2">
              {(statusData?.stages || []).map((st) => (
                <div
                  key={st.key}
                  className="flex items-center justify-between px-3 py-2 rounded-lg bg-slate-950/70 border border-slate-800/80 text-sm"
                >
                  <div className="flex items-center gap-2.5">
                    {st.status === "completed" && <CheckCircle2 className="h-4 w-4 text-emerald-400" />}
                    {st.status === "running" && <Loader2 className="h-4 w-4 text-indigo-400 animate-spin" />}
                    {st.status === "failed" && <XCircle className="h-4 w-4 text-rose-400" />}
                    {st.status === "pending" && <Circle className="h-4 w-4 text-slate-600" />}
                    <span className="text-slate-200">{STAGE_LABELS[st.key] || st.key}</span>
                  </div>
                  <span className="text-xs text-slate-400 capitalize">{st.status}</span>
                </div>
              ))}
              {(!statusData?.stages || statusData.stages.length === 0) && (
                <div className="text-xs text-slate-400">Click "Run Migration" to start stage execution.</div>
              )}
            </div>
          </div>

          <div className="lg:col-span-2 rounded-xl border border-slate-800 bg-slate-950 flex flex-col overflow-hidden">
            <div className="px-4 py-2.5 border-b border-slate-800 flex items-center justify-between bg-slate-900/60">
              <span className="text-xs font-semibold text-slate-300">Live Backend Logs</span>
              <button
                onClick={() => navigator.clipboard.writeText(logs.map((l) => `[${l.level}] ${l.message}`).join("\n"))}
                className="inline-flex items-center gap-1 text-xs text-slate-400 hover:text-slate-200"
              >
                <Copy className="h-3.5 w-3.5" />
                Copy
              </button>
            </div>
            <div className="p-4 font-mono text-xs space-y-1 max-h-96 overflow-y-auto">
              {logs.map((lg, i) => (
                <div key={i} className={lg.level === "ERROR" ? "text-rose-400" : "text-slate-300"}>
                  <span className="text-slate-500">[{lg.timestamp.slice(11, 19)}]</span>{" "}
                  <span className="text-indigo-400">[{lg.stage}]</span> {lg.message}
                </div>
              ))}
              {logs.length === 0 && <div className="text-slate-500">Waiting for migration events...</div>}
              <div ref={logsEndRef} />
            </div>
          </div>
        </div>
      )}

      {tab === "issues" && (
        <div className="space-y-4">
          {issues.length === 0 ? (
            <div className="rounded-xl border border-emerald-500/30 bg-emerald-950/20 p-6 text-sm text-emerald-300">
              No blocking C source issues detected. Ready for migration.
            </div>
          ) : (
            issues.map((iss) => {
              const val = validations[iss.issue_id];
              return (
                <div key={iss.issue_id} className="rounded-xl border border-slate-800 bg-slate-900/70 p-5 space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2.5">
                      <AlertTriangle className="h-4 w-4 text-amber-400" />
                      <span className="font-mono text-xs text-slate-400">{iss.issue_id}</span>
                      <span className="font-semibold text-slate-100">{iss.category}</span>
                      <span className="px-2 py-0.5 rounded text-xs bg-amber-500/20 text-amber-300">
                        {iss.severity} / {iss.confidence}
                      </span>
                    </div>
                    <span className="text-xs px-2.5 py-0.5 rounded-full bg-slate-800 text-slate-300 border border-slate-700">
                      {iss.status}
                    </span>
                  </div>

                  <div className="text-xs text-slate-400">{iss.explanation_where}</div>
                  {iss.code_snippet && (
                    <pre className="p-3 rounded-lg bg-slate-950 border border-slate-800 font-mono text-xs text-slate-200 overflow-x-auto">
                      {iss.code_snippet}
                    </pre>
                  )}
                  <div className="text-sm text-slate-300 space-y-1">
                    <p><strong>What:</strong> {iss.explanation_what}</p>
                    <p><strong>Why dangerous:</strong> {iss.explanation_why_dangerous}</p>
                    <p><strong>Conditions:</strong> {iss.explanation_conditions}</p>
                  </div>

                  {iss.suggestions.length > 0 && (
                    <div className="space-y-2">
                      <div className="text-xs font-semibold uppercase text-slate-400">Suggested Corrections</div>
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                        {iss.suggestions.map((sug) => (
                          <div key={sug.option_id} className="rounded-lg border border-slate-800 bg-slate-950 p-3 space-y-2">
                            <div className="text-sm font-medium text-slate-200">{sug.title}</div>
                            <div className="text-xs text-slate-400">{sug.description}</div>
                            <pre className="p-2 rounded bg-slate-900 font-mono text-xs text-emerald-300 overflow-x-auto">
                              {sug.proposed_code}
                            </pre>
                            <button
                              disabled={busyIssue === iss.issue_id}
                              onClick={() => handleValidate(iss.issue_id, sug.option_id)}
                              className="px-3 py-1.5 rounded bg-indigo-600 hover:bg-indigo-500 text-xs text-white font-medium"
                            >
                              Validate Option {sug.option_id}
                            </button>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  <div className="pt-2 border-t border-slate-800 space-y-2">
                    <label className="block text-xs font-medium text-slate-300">
                      Or Provide Your Own Solution (e.g. "Return 0 when the denominator is zero.")
                    </label>
                    <div className="flex gap-2">
                      <input
                        type="text"
                        value={customTexts[iss.issue_id] || ""}
                        onChange={(e) => setCustomTexts((p) => ({ ...p, [iss.issue_id]: e.target.value }))}
                        placeholder="Describe your C fix..."
                        className="flex-1 px-3 py-2 rounded-lg bg-slate-950 border border-slate-800 text-sm text-slate-100"
                      />
                      <button
                        disabled={busyIssue === iss.issue_id || !(customTexts[iss.issue_id] || "").trim()}
                        onClick={() => handleValidate(iss.issue_id)}
                        className="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-xs text-white font-medium"
                      >
                        Validate Custom Fix
                      </button>
                      <button
                        onClick={() => handleSkip(iss.issue_id)}
                        className="px-3 py-2 rounded-lg border border-slate-700 hover:bg-slate-800 text-xs text-slate-300"
                      >
                        Skip
                      </button>
                    </div>
                  </div>

                  {val && (
                    <div
                      className={`rounded-lg border p-4 space-y-3 ${
                        val.valid ? "border-emerald-500/40 bg-emerald-950/20" : "border-rose-500/40 bg-rose-950/20"
                      }`}
                    >
                      <div className="text-sm font-medium text-slate-100">{val.summary}</div>
                      {val.changes_behaviour && (
                        <div className="text-xs text-amber-300">Behaviour Note: {val.behaviour_change_note}</div>
                      )}
                      {val.unified_diff && (
                        <pre className="p-3 rounded bg-slate-950 font-mono text-xs text-slate-200 overflow-x-auto">
                          {val.unified_diff}
                        </pre>
                      )}
                      {val.valid && (
                        <button
                          onClick={() => handleApprove(iss.issue_id)}
                          className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-medium"
                        >
                          Approve &amp; Apply to Working Copy
                        </button>
                      )}
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      )}

      {tab === "code" && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div className="rounded-xl border border-slate-800 bg-slate-950 overflow-hidden flex flex-col">
            <div className="px-4 py-2.5 border-b border-slate-800 bg-slate-900/70 flex items-center justify-between">
              <span className="text-xs font-semibold text-slate-300">Original C Source</span>
              <select
                value={selectedCIdx}
                onChange={(e) => setSelectedCIdx(Number(e.target.value))}
                className="bg-slate-950 border border-slate-700 rounded px-2 py-1 text-xs text-slate-200"
              >
                {(codeData?.c_files || []).map((f, idx) => (
                  <option key={f.relative_path} value={idx}>
                    {f.relative_path}
                  </option>
                ))}
              </select>
            </div>
            <pre className="p-4 text-xs font-mono text-slate-300 overflow-auto max-h-[540px]">
              {activeC?.content || "No C source available."}
            </pre>
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-950 overflow-hidden flex flex-col">
            <div className="px-4 py-2.5 border-b border-slate-800 bg-slate-900/70 flex items-center justify-between">
              <span className="text-xs font-semibold text-indigo-300">Generated Rust Code</span>
              <div className="flex items-center gap-2">
                <select
                  value={selectedRIdx}
                  onChange={(e) => setSelectedRIdx(Number(e.target.value))}
                  className="bg-slate-950 border border-slate-700 rounded px-2 py-1 text-xs text-slate-200"
                >
                  {(codeData?.rust_files || []).map((f, idx) => (
                    <option key={f.relative_path} value={idx}>
                      {f.relative_path}
                    </option>
                  ))}
                </select>
                {activeR && (
                  <a
                    href={c2rsApi.downloadProjectUrl(id, activeR.relative_path)}
                    className="text-xs text-indigo-400 hover:text-indigo-300"
                  >
                    Download
                  </a>
                )}
              </div>
            </div>
            <pre className="p-4 text-xs font-mono text-emerald-200 overflow-auto max-h-[540px]">
              {activeR?.content || "Run migration to generate Rust code."}
            </pre>
          </div>
        </div>
      )}

      {tab === "tests" && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <div className="text-xs text-slate-400">C Compile (GCC)</div>
              <div className="text-lg font-semibold mt-1">
                {testData?.test_suite?.c_compiled ? "SUCCESS" : "FAILED / N/A"}
              </div>
            </div>
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <div className="text-xs text-slate-400">Rust Compile (rustc)</div>
              <div className="text-lg font-semibold mt-1">
                {testData?.compilation?.compiled ? "SUCCESS" : "FAILED / N/A"}
              </div>
            </div>
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <div className="text-xs text-slate-400">Differential Tests</div>
              <div className="text-lg font-semibold mt-1">
                {testData?.test_suite ? `${testData.test_suite.passed_tests}/${testData.test_suite.total_tests}` : "—"}
              </div>
            </div>
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <div className="text-xs text-slate-400">Branch Coverage</div>
              <div className="text-lg font-semibold mt-1">
                {testData?.test_suite?.branch_coverage
                  ? `${testData.test_suite.branch_coverage.coverage_percent}%`
                  : "—"}
              </div>
            </div>
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-900/70 overflow-hidden">
            <table className="w-full text-left text-sm">
              <thead className="bg-slate-950/60 text-xs uppercase text-slate-400">
                <tr>
                  <th className="px-4 py-3">Test</th>
                  <th className="px-4 py-3">Category</th>
                  <th className="px-4 py-3">Classification</th>
                  <th className="px-4 py-3">C Output</th>
                  <th className="px-4 py-3">Rust Output</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {(testData?.test_suite?.results || []).map((r: any, idx: number) => (
                  <tr key={idx}>
                    <td className="px-4 py-3 font-medium text-slate-200">{r.test_case.name}</td>
                    <td className="px-4 py-3 text-xs text-slate-400">{r.test_case.category}</td>
                    <td className="px-4 py-3 text-xs">
                      <span className="px-2 py-0.5 rounded-full bg-slate-800 border border-slate-700 text-slate-200">
                        {r.equivalence_classification || (r.behaviourally_equivalent ? "BEHAVIOUR_PRESERVED" : "MISMATCH")}
                      </span>
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-slate-300 truncate max-w-[200px]">
                      {r.c_outcome.stdout}
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-emerald-300 truncate max-w-[200px]">
                      {r.rust_outcome.stdout}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "verification" && (
        <div className="space-y-4">
          {verData?.verification ? (
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-5 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-lg font-semibold text-slate-100">
                    Verification: {verData.verification.status}
                  </h2>
                  <div className="text-xs text-slate-400 mt-0.5">
                    Classification: {verData.verification.behaviour_classification} • Level:{" "}
                    {verData.verification.verification_level || "N/A"}
                  </div>
                </div>
                <a
                  href={c2rsApi.downloadMarkdownReportUrl(id)}
                  className="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg border border-slate-700 hover:bg-slate-800 text-xs text-slate-200"
                >
                  <FileText className="h-4 w-4" />
                  Download Markdown Report
                </a>
              </div>

              <div className="grid grid-cols-2 md:grid-cols-5 gap-3 text-xs">
                {Object.entries(verData.verification.checklist || {}).map(([k, v]) => (
                  <div key={k} className="p-3 rounded-lg bg-slate-950 border border-slate-800">
                    <div className="text-slate-400 capitalize">{k.replace(/_/g, " ")}</div>
                    <div className="font-semibold text-slate-100 mt-1">{String(v)}</div>
                  </div>
                ))}
              </div>

              {verData.verification.unverified_notes?.length > 0 && (
                <div className="rounded-lg border border-amber-500/30 bg-amber-950/20 p-3 text-xs text-amber-200 space-y-1">
                  <div className="font-semibold">Verification &amp; Safety Notes:</div>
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
            </div>
          ) : (
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-6 text-sm text-slate-400">
              Verification results will appear after migration completes.
            </div>
          )}
        </div>
      )}
    </div>
  );
}
