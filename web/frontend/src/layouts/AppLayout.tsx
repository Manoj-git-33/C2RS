import { NavLink, Outlet } from "react-router-dom";
import { Cpu, FolderClock, Settings, Sparkles, TerminalSquare } from "lucide-react";

const railItems = [
  { to: "/", label: "AI Agent Studio", icon: TerminalSquare },
  { to: "/history", label: "History & Reports", icon: FolderClock },
  { to: "/settings", label: "Settings", icon: Settings },
];

export function AppLayout() {
  return (
    <div className="flex h-screen overflow-hidden bg-[#0b0e14] text-slate-100">
      {/* Slim IDE Activity Rail */}
      <aside className="w-14 shrink-0 border-r border-slate-800/80 bg-[#090b10] flex flex-col items-center py-3 justify-between">
        <div className="flex flex-col items-center gap-3">
          <div
            title="C2RS AI Agent Studio"
            className="h-9 w-9 rounded-xl bg-gradient-to-br from-indigo-500/30 to-violet-500/20 border border-indigo-500/40 flex items-center justify-center text-indigo-300"
          >
            <Sparkles className="h-4 w-4" />
          </div>
          <div className="w-6 h-px bg-slate-800 my-1" />
          {railItems.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              end={to === "/"}
              title={label}
              className={({ isActive }) =>
                `h-10 w-10 rounded-xl flex items-center justify-center transition-colors ${
                  isActive
                    ? "bg-indigo-600/25 text-indigo-300 border border-indigo-500/40"
                    : "text-slate-500 hover:text-slate-200 hover:bg-slate-800/60"
                }`
              }
            >
              <Icon className="h-4 w-4" />
            </NavLink>
          ))}
        </div>

        <div
          title={`User: ${localStorage.getItem("c2rs_user_id") || "local-dev"}`}
          className="h-8 w-8 rounded-full bg-slate-800 border border-slate-700 flex items-center justify-center text-[11px] font-semibold text-slate-300"
        >
          {(localStorage.getItem("c2rs_user_id") || "LD").slice(0, 2).toUpperCase()}
        </div>
      </aside>

      <div className="flex-1 flex flex-col min-w-0 overflow-hidden">
        {/* Compact IDE Title Bar */}
        <header className="h-10 shrink-0 border-b border-slate-800/80 bg-[#0d1117] px-4 flex items-center justify-between text-xs">
          <div className="flex items-center gap-2.5">
            <span className="font-semibold tracking-wide text-slate-200">C2RS</span>
            <span className="text-slate-600">/</span>
            <span className="text-slate-400">Autonomous C-to-Rust Migration Agent</span>
          </div>
          <div className="flex items-center gap-2 text-slate-400">
            <Cpu className="h-3.5 w-3.5 text-emerald-400" />
            <span>LibClang · GCC · Rustc</span>
          </div>
        </header>

        <main className="flex-1 min-h-0 overflow-hidden">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
