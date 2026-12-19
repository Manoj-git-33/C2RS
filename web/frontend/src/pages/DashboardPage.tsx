import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  CheckCircle2,
  Clock,
  FolderGit2,
  Plus,
  ShieldAlert,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import { c2rsApi } from "../services/api";
import type { DashboardStats } from "../types/c2rs";

export function DashboardPage() {
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    c2rsApi.dashboard().then(setStats).catch((e) => setError(e.message));
  }, []);

  if (error) {
    return (
      <div className="rounded-xl border border-rose-500/30 bg-rose-950/30 p-4 text-rose-300 text-sm">
        Failed to load dashboard: {error}
      </div>
    );
  }

  const cards = [
    { label: "Total Migrations", value: stats?.total_migrations ?? 0, icon: FolderGit2, color: "text-indigo-400" },
    { label: "Successful", value: stats?.successful_migrations ?? 0, icon: CheckCircle2, color: "text-emerald-400" },
    { label: "Failed", value: stats?.failed_migrations ?? 0, icon: XCircle, color: "text-rose-400" },
    { label: "Verified", value: stats?.verified_migrations ?? 0, icon: ShieldCheck, color: "text-sky-400" },
    { label: "Safety Improvements", value: stats?.safety_improvements ?? 0, icon: ShieldAlert, color: "text-amber-400" },
    { label: "Avg Duration", value: `${stats?.average_migration_time_seconds ?? 0}s`, icon: Clock, color: "text-purple-400" },
  ];

  return (
    <div className="space-y-6 max-w-7xl mx-auto">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-slate-100">Migration Overview</h1>
          <p className="text-sm text-slate-400 mt-1">
            Real-time metrics from stored C2RS migration, verification, and safety records.
          </p>
        </div>
        <Link
          to="/new"
          className="inline-flex items-center gap-2 px-4 py-2.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-sm font-medium transition-colors shadow-lg shadow-indigo-600/20"
        >
          <Plus className="h-4 w-4" />
          New Migration
        </Link>
      </div>

      <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-4">
        {cards.map(({ label, value, icon: Icon, color }) => (
          <div key={label} className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
            <div className="flex items-center justify-between text-xs text-slate-400">
              <span>{label}</span>
              <Icon className={`h-4 w-4 ${color}`} />
            </div>
            <div className="mt-2 text-2xl font-semibold text-slate-100">{value}</div>
          </div>
        ))}
      </div>

      <div className="rounded-xl border border-slate-800 bg-slate-900/70 overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-800 flex items-center justify-between">
          <h2 className="text-sm font-semibold text-slate-200">Recent Migration Activity</h2>
          <Link to="/history" className="text-xs text-indigo-400 hover:text-indigo-300">
            View all history →
          </Link>
        </div>
        {!stats || stats.recent_migrations.length === 0 ? (
          <div className="p-8 text-center text-sm text-slate-400">
            No migrations recorded yet. Click <span className="text-indigo-400">+ New Migration</span> to start.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="bg-slate-950/60 text-xs uppercase text-slate-400">
                <tr>
                  <th className="px-5 py-3">Project Name</th>
                  <th className="px-5 py-3">Input Type</th>
                  <th className="px-5 py-3">Date</th>
                  <th className="px-5 py-3">Status</th>
                  <th className="px-5 py-3">Duration</th>
                  <th className="px-5 py-3 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {stats.recent_migrations.map((row) => (
                  <tr key={row.id} className="hover:bg-slate-800/30">
                    <td className="px-5 py-3 font-medium text-slate-200">{row.project_name}</td>
                    <td className="px-5 py-3 text-slate-400 capitalize">{row.input_type}</td>
                    <td className="px-5 py-3 text-slate-400 text-xs">
                      {new Date(row.created_at).toLocaleString()}
                    </td>
                    <td className="px-5 py-3">
                      <span className="px-2 py-0.5 rounded-full text-xs font-medium bg-slate-800 text-slate-200 border border-slate-700">
                        {row.status}
                      </span>
                    </td>
                    <td className="px-5 py-3 text-slate-400">
                      {row.duration_seconds != null ? `${row.duration_seconds}s` : "—"}
                    </td>
                    <td className="px-5 py-3 text-right">
                      <Link
                        to={`/migrations/${row.id}`}
                        className="text-xs font-medium text-indigo-400 hover:text-indigo-300"
                      >
                        View Results
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
