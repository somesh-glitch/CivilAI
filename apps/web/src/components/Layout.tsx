import {
  Bell,
  BookOpen,
  Box,
  Building2,
  Calculator,
  CalendarClock,
  Camera,
  CheckSquare,
  Database,
  FileText,
  FolderPlus,
  GitBranch,
  LayoutDashboard,
  LogOut,
  Map as MapIcon,
  Menu,
  ShieldAlert,
  Sparkles,
  X,
} from "lucide-react";
import { useAppStore } from "../lib/store";
import type { HealthResponse, ModuleStatusInfo } from "../lib/types";
import { ReadinessBadge } from "./ReadinessBadge";
import { NotificationsDrawer } from "./ToastContainer";

const MODULE_ICONS: Record<string, typeof Box> = {
  bim: Box,
  gis: MapIcon,
  structural: Calculator,
  photogrammetry: Camera,
  qto_cost: Database,
  schedule_4d: CalendarClock,
  ai_assistant: Sparkles,
  coordination: GitBranch,
  validation: CheckSquare,
  reporting: FileText,
};

interface LayoutProps {
  health?: HealthResponse;
  modules: ModuleStatusInfo[];
  children: React.ReactNode;
}

export function Layout({ health, modules, children }: LayoutProps) {
  const {
    user,
    route,
    mobileNavOpen,
    setMobileNavOpen,
    notifications,
    notificationsOpen,
    setNotificationsOpen,
    navigate,
    clearSession,
  } = useAppStore();

  const dbConnected = health?.dependencies.database.status === "CONNECTED";

  const sidebarContent = (
    <div className="flex h-full flex-col bg-slate-900">
      <div className="flex items-center justify-between border-b border-slate-800 px-4 py-4">
        <button
          type="button"
          onClick={() => navigate({ view: "dashboard" })}
          className="flex items-center gap-2.5 text-left"
        >
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-cyan-500/15 text-cyan-300 ring-1 ring-cyan-500/40">
            <Building2 className="h-5 w-5" />
          </div>
          <div>
            <div className="text-sm font-semibold tracking-tight text-slate-100">CivilAI</div>
            <div className="text-[11px] text-slate-400">Engineering Platform</div>
          </div>
        </button>
        <button
          type="button"
          className="rounded p-1 text-slate-400 hover:text-slate-100 lg:hidden"
          onClick={() => setMobileNavOpen(false)}
          aria-label="Close navigation"
        >
          <X className="h-5 w-5" />
        </button>
      </div>

      <nav className="flex-1 space-y-5 overflow-y-auto px-3 py-4 text-xs">
        <div className="space-y-1">
          <div className="px-2 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
            Workspace
          </div>
          <button
            type="button"
            onClick={() => navigate({ view: "dashboard" })}
            className={`flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 font-medium transition ${
              route.view === "dashboard"
                ? "bg-cyan-500/15 text-cyan-200 ring-1 ring-cyan-500/30"
                : "text-slate-300 hover:bg-slate-800"
            }`}
          >
            <LayoutDashboard className="h-4 w-4" />
            Project Dashboard
          </button>
          <button
            type="button"
            onClick={() => navigate({ view: "create-project" })}
            className={`flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 font-medium transition ${
              route.view === "create-project"
                ? "bg-cyan-500/15 text-cyan-200 ring-1 ring-cyan-500/30"
                : "text-slate-300 hover:bg-slate-800"
            }`}
          >
            <FolderPlus className="h-4 w-4" />
            New Project
          </button>
          <button
            type="button"
            onClick={() => navigate({ view: "standards" })}
            className={`flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 font-medium transition ${
              route.view === "standards"
                ? "bg-cyan-500/15 text-cyan-200 ring-1 ring-cyan-500/30"
                : "text-slate-300 hover:bg-slate-800"
            }`}
          >
            <BookOpen className="h-4 w-4" />
            IS / BIS Standards
          </button>
        </div>

        <div className="space-y-1">
          <div className="px-2 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
            Engineering Modules
          </div>
          {modules
            .filter((m) => m.id !== "projects")
            .map((m) => {
              const Icon = MODULE_ICONS[m.id] ?? Box;
              const active = route.view === "module" && route.moduleId === m.id;
              return (
                <button
                  key={m.id}
                  type="button"
                  onClick={() => navigate({ view: "module", moduleId: m.id })}
                  className={`flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-left transition ${
                    active
                      ? "bg-cyan-500/15 text-cyan-200 ring-1 ring-cyan-500/30"
                      : "text-slate-300 hover:bg-slate-800"
                  }`}
                >
                  <span className="flex min-w-0 items-center gap-2">
                    <Icon className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                    <span className="truncate">{m.name.split("&")[0].trim()}</span>
                  </span>
                  <span
                    className={`h-2 w-2 shrink-0 rounded-full ${
                      m.readiness === "WORKING"
                        ? "bg-emerald-400"
                        : m.readiness === "PROTOTYPE"
                          ? "bg-sky-400"
                          : m.readiness === "UNAVAILABLE"
                            ? "bg-rose-400"
                            : "bg-slate-500"
                    }`}
                    title={m.readiness}
                  />
                </button>
              );
            })}
        </div>
      </nav>

      <div className="border-t border-slate-800 p-3">
        <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-2.5 text-[11px]">
          <div className="font-medium text-slate-200">{user?.full_name}</div>
          <div className="truncate text-slate-400">{user?.email}</div>
          <div className="mt-1.5 flex items-center justify-between">
            <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-semibold text-cyan-300">
              {user?.global_role}
            </span>
            <button
              type="button"
              onClick={clearSession}
              className="inline-flex items-center gap-1 text-[11px] text-slate-400 hover:text-rose-300"
            >
              <LogOut className="h-3 w-3" /> Sign Out
            </button>
          </div>
        </div>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-slate-950 text-slate-100">
      {/* Desktop sidebar */}
      <aside className="hidden w-64 shrink-0 border-r border-slate-800 lg:block">{sidebarContent}</aside>

      {/* Mobile sidebar drawer */}
      {mobileNavOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div className="w-64 border-r border-slate-800">{sidebarContent}</div>
          <button
            type="button"
            className="flex-1 bg-black/60"
            onClick={() => setMobileNavOpen(false)}
            aria-label="Close overlay"
          />
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        {/* Global Engineering Safety Banner */}
        <div className="flex items-center gap-2 border-b border-amber-500/30 bg-amber-950/50 px-4 py-1.5 text-[11px] text-amber-200">
          <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
          <span>
            <strong>ENGINEERING NOTICE:</strong> CivilAI never fabricates inputs or calculation outputs.
            All safety-critical work requires independent review by a qualified civil/structural engineer.
          </span>
        </div>

        {/* Header */}
        <header className="sticky top-0 z-30 flex items-center justify-between border-b border-slate-800 bg-slate-900/80 px-4 py-3 backdrop-blur sm:px-6">
          <div className="flex items-center gap-3">
            <button
              type="button"
              className="rounded-lg border border-slate-700 p-1.5 text-slate-300 hover:bg-slate-800 lg:hidden"
              onClick={() => setMobileNavOpen(true)}
              aria-label="Open navigation"
            >
              <Menu className="h-5 w-5" />
            </button>
            <div className="flex items-center gap-2 text-xs">
              <ReadinessBadge readiness={dbConnected ? "WORKING" : "UNAVAILABLE"} />
              <span className="hidden text-slate-400 sm:inline">
                {health
                  ? `API v${health.version} · PostgreSQL ${health.dependencies.database.status} · PostGIS ${health.dependencies.database.postgis}`
                  : "Connecting to API..."}
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setNotificationsOpen(!notificationsOpen)}
              aria-label="Notifications"
              className="relative rounded-lg border border-slate-700 bg-slate-800/70 p-2 text-slate-200 hover:bg-slate-700"
            >
              <Bell className="h-4 w-4" />
              {notifications.length > 0 && (
                <span className="absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-cyan-500 px-1 text-[10px] font-bold text-slate-950">
                  {notifications.length}
                </span>
              )}
            </button>
          </div>
        </header>

        <NotificationsDrawer />

        <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6">{children}</main>
      </div>
    </div>
  );
}
