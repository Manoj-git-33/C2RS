import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { FileCode, FolderArchive, Play, Upload, X } from "lucide-react";
import { c2rsApi } from "../services/api";

export function NewMigrationPage() {
  const navigate = useNavigate();
  const [mode, setMode] = useState<"single" | "project">("single");
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<string>("");
  const [projectName, setProjectName] = useState<string>("");
  const [targetPlatform, setTargetPlatform] = useState<string>("host");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleFileSelect = async (picked: File | null) => {
    setError(null);
    setFile(picked);
    setPreview("");
    if (!picked) return;
    if (!projectName) {
      setProjectName(picked.name.replace(/\.(c|zip)$/i, ""));
    }
    if (mode === "single" && picked.name.toLowerCase().endsWith(".c")) {
      const text = await picked.text();
      setPreview(text);
    }
  };

  const handleStart = async (autoRun: boolean) => {
    if (!file) {
      setError("Please select a `.c` file or `.zip` project archive first.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const form = new FormData();
      form.append("file", file);
      form.append("input_type", mode);
      if (projectName.trim()) form.append("project_name", projectName.trim());
      form.append("target_platform", targetPlatform);
      const uploaded = await c2rsApi.uploadMigration(form);
      if (autoRun) {
        await c2rsApi.startMigration(uploaded.migration.id);
      }
      navigate(`/migrations/${uploaded.migration.id}`);
    } catch (e: any) {
      setError(e.message || "Failed to upload migration.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-slate-100">New C-to-Rust Migration</h1>
        <p className="text-sm text-slate-400 mt-1">
          Upload an individual C file or a complete ZIP project archive, inspect detected C issues, and migrate.
        </p>
      </div>

      <div className="grid grid-cols-2 gap-3">
        <button
          type="button"
          onClick={() => {
            setMode("single");
            setFile(null);
            setPreview("");
          }}
          className={`p-4 rounded-xl border text-left flex items-center gap-3 transition-colors ${
            mode === "single"
              ? "border-indigo-500 bg-indigo-950/30 text-slate-100"
              : "border-slate-800 bg-slate-900/60 text-slate-400 hover:border-slate-700"
          }`}
        >
          <FileCode className="h-5 w-5 text-indigo-400" />
          <div>
            <div className="font-medium text-sm">Mode A — Single C File</div>
            <div className="text-xs text-slate-400">Upload a standalone `.c` source file</div>
          </div>
        </button>

        <button
          type="button"
          onClick={() => {
            setMode("project");
            setFile(null);
            setPreview("");
          }}
          className={`p-4 rounded-xl border text-left flex items-center gap-3 transition-colors ${
            mode === "project"
              ? "border-indigo-500 bg-indigo-950/30 text-slate-100"
              : "border-slate-800 bg-slate-900/60 text-slate-400 hover:border-slate-700"
          }`}
        >
          <FolderArchive className="h-5 w-5 text-indigo-400" />
          <div>
            <div className="font-medium text-sm">Mode B — Complete C Project (ZIP)</div>
            <div className="text-xs text-slate-400">Multi-file `.c` + `.h` archive with nested dirs</div>
          </div>
        </button>
      </div>

      <div className="rounded-xl border border-dashed border-slate-700 bg-slate-900/50 p-6 text-center">
        <Upload className="h-8 w-8 text-slate-400 mx-auto mb-2" />
        <p className="text-sm text-slate-300">
          {mode === "single" ? "Select a `.c` source file (max 2 MB)" : "Select a `.zip` C project archive (max 10 MB)"}
        </p>
        <input
          type="file"
          accept={mode === "single" ? ".c" : ".zip"}
          onChange={(e) => handleFileSelect(e.target.files?.[0] ?? null)}
          className="mt-4 text-xs text-slate-400 file:mr-4 file:py-2 file:px-4 file:rounded-lg file:border-0 file:bg-indigo-600 file:text-white hover:file:bg-indigo-500 cursor-pointer"
        />
        {file && (
          <div className="mt-4 inline-flex items-center gap-3 px-3 py-1.5 rounded-lg bg-slate-800 border border-slate-700 text-xs text-slate-200">
            <span>{file.name}</span>
            <span className="text-slate-400">{(file.size / 1024).toFixed(1)} KB</span>
            <button onClick={() => handleFileSelect(null)} className="text-slate-400 hover:text-rose-400">
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )}
      </div>

      {preview && (
        <div className="rounded-xl border border-slate-800 bg-slate-950 overflow-hidden">
          <div className="px-4 py-2 border-b border-slate-800 text-xs text-slate-400">
            Source Preview ({file?.name})
          </div>
          <pre className="p-4 text-xs font-mono text-slate-300 max-h-64 overflow-auto">{preview}</pre>
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4 rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <div>
          <label className="block text-xs text-slate-400 mb-1">Project Name</label>
          <input
            type="text"
            value={projectName}
            onChange={(e) => setProjectName(e.target.value)}
            placeholder="e.g. calculator"
            className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-800 text-sm text-slate-100 focus:outline-none focus:border-indigo-500"
          />
        </div>
        <div>
          <label className="block text-xs text-slate-400 mb-1">Target Platform ABI</label>
          <select
            value={targetPlatform}
            onChange={(e) => setTargetPlatform(e.target.value)}
            className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-800 text-sm text-slate-100 focus:outline-none focus:border-indigo-500"
          >
            <option value="host">Host Native ABI (Auto-detected)</option>
            <option value="x86_64-pc-windows-msvc">Windows x86_64 (LLP64)</option>
            <option value="x86_64-pc-linux-gnu">Linux x86_64 (LP64)</option>
          </select>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-950/30 px-4 py-3 text-sm text-rose-300">
          {error}
        </div>
      )}

      <div className="flex items-center gap-3">
        <button
          disabled={busy || !file}
          onClick={() => handleStart(true)}
          className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white text-sm font-medium transition-colors"
        >
          <Play className="h-4 w-4" />
          {busy ? "Uploading..." : "Start Migration"}
        </button>
        <button
          disabled={busy || !file}
          onClick={() => handleStart(false)}
          className="px-4 py-2.5 rounded-lg border border-slate-700 hover:bg-slate-800 disabled:opacity-50 text-slate-200 text-sm font-medium transition-colors"
        >
          Scan C Errors First
        </button>
      </div>
    </div>
  );
}
