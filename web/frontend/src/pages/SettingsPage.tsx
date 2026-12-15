import { useEffect, useState } from "react";
import { CheckCircle2, Server, XCircle } from "lucide-react";
import { c2rsApi } from "../services/api";

export function SettingsPage() {
  const [health, setHealth] = useState<{ status: string; environment_ready: boolean; llm_provider: string } | null>(null);
  const [userId, setUserId] = useState(localStorage.getItem("c2rs_user_id") || "local-dev");
  const [apiToken, setApiToken] = useState(localStorage.getItem("c2rs_api_token") || "");
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    c2rsApi.health().then(setHealth).catch(() => {});
  }, []);

  const handleSave = () => {
    localStorage.setItem("c2rs_user_id", userId.trim() || "local-dev");
    if (apiToken.trim()) localStorage.setItem("c2rs_api_token", apiToken.trim());
    else localStorage.removeItem("c2rs_api_token");
    setSaved(true);
    setTimeout(() => setSaved(false), 2000);
  };

  return (
    <div className="max-w-2xl mx-auto space-y-6">
      <h1 className="text-2xl font-semibold text-slate-100">Platform Settings</h1>

      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-5 space-y-3">
        <div className="flex items-center gap-2 text-sm font-semibold text-slate-200">
          <Server className="h-4 w-4 text-indigo-400" />
          Backend &amp; Toolchain Health
        </div>
        {health ? (
          <div className="text-sm text-slate-300 space-y-1">
            <div className="flex items-center gap-2">
              {health.environment_ready ? (
                <CheckCircle2 className="h-4 w-4 text-emerald-400" />
              ) : (
                <XCircle className="h-4 w-4 text-rose-400" />
              )}
              <span>Toolchain Ready: {health.environment_ready ? "YES" : "NO"}</span>
            </div>
            <div className="text-xs text-slate-400">Configured LLM Provider: {health.llm_provider}</div>
          </div>
        ) : (
          <div className="text-xs text-slate-400">Connecting to FastAPI backend...</div>
        )}
      </div>

      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-5 space-y-4">
        <h2 className="text-sm font-semibold text-slate-200">Workspace Identity &amp; API Auth</h2>
        <div>
          <label className="block text-xs text-slate-400 mb-1">User ID (`X-User-Id`)</label>
          <input
            type="text"
            value={userId}
            onChange={(e) => setUserId(e.target.value)}
            className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-800 text-sm text-slate-100"
          />
        </div>
        <div>
          <label className="block text-xs text-slate-400 mb-1">Optional API Token (`X-Api-Token`)</label>
          <input
            type="password"
            value={apiToken}
            onChange={(e) => setApiToken(e.target.value)}
            placeholder="Leave blank if C2RS_WEB_API_TOKEN is not set"
            className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-800 text-sm text-slate-100"
          />
        </div>
        <button
          onClick={handleSave}
          className="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-sm font-medium"
        >
          {saved ? "Saved!" : "Save Settings"}
        </button>
      </div>
    </div>
  );
}
