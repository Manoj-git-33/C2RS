import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Search } from "lucide-react";
import { c2rsApi } from "../services/api";
import type { MigrationRow } from "../types/c2rs";

export function HistoryPage() {
  const [items, setItems] = useState<MigrationRow[]>([]);
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("ALL");

  useEffect(() => {
    c2rsApi.listMigrations({ status, search }).then((res) => setItems(res.items)).catch(() => {});
  }, [status, search]);

  return (
    <div className="max-w-7xl mx-auto space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <h1 className="text-2xl font-semibold text-slate-100">Migration History</h1>
        <div className="flex items-center gap-3">
          <div className="relative">
            <Search className="h-4 w-4 text-slate-400 absolute left-3 top-2.5" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search project or ID..."
              className="pl-9 pr-3 py-2 rounded-lg bg-slate-900 border border-slate-800 text-sm text-slate-100 focus:outline-none focus:border-indigo-500"
            />
          </div>
          <select
            value={status}
            onChange={(e) => setStatus(e.target.value)}
            className="px-3 py-2 rounded-lg bg-slate-900 border border-slate-800 text-sm text-slate-100"
          >
            <option value="ALL">All Statuses</option>
            <option value="COMPLETED">Completed</option>
            <option value="RUNNING">Running</option>
            <option value="NEEDS_MANUAL_REVIEW">Needs Manual Review</option>
            <option value="FAILED">Failed</option>
          </select>
        </div>
      </div>

      <div className="rounded-xl border border-slate-800 bg-slate-900/70 overflow-hidden">
        <table className="w-full text-left text-sm">
          <thead className="bg-slate-950/60 text-xs uppercase text-slate-400">
            <tr>
              <th className="px-5 py-3">Project</th>
              <th className="px-5 py-3">ID</th>
              <th className="px-5 py-3">Type</th>
              <th className="px-5 py-3">Status</th>
              <th className="px-5 py-3">Classification</th>
              <th className="px-5 py-3">Duration</th>
              <th className="px-5 py-3 text-right">Open</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/70">
            {items.map((row) => (
              <tr key={row.id} className="hover:bg-slate-800/30">
                <td className="px-5 py-3 font-medium text-slate-200">{row.project_name}</td>
                <td className="px-5 py-3 font-mono text-xs text-slate-400">{row.id}</td>
                <td className="px-5 py-3 text-slate-400 capitalize">{row.input_type}</td>
                <td className="px-5 py-3 text-xs">{row.status}</td>
                <td className="px-5 py-3 text-xs text-slate-300">{row.classification || "—"}</td>
                <td className="px-5 py-3 text-slate-400">{row.duration_seconds != null ? `${row.duration_seconds}s` : "—"}</td>
                <td className="px-5 py-3 text-right">
                  <Link to={`/migrations/${row.id}`} className="text-xs text-indigo-400 hover:text-indigo-300">
                    Workspace →
                  </Link>
                </td>
              </tr>
            ))}
            {items.length === 0 && (
              <tr>
                <td colSpan={7} className="px-5 py-8 text-center text-slate-400">
                  No matching migration records.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
