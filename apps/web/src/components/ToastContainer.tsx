import { AlertCircle, Bell, CheckCircle2, Info, X } from "lucide-react";
import { useAppStore } from "../lib/store";

export function NotificationsDrawer() {
  const { notifications, notificationsOpen, setNotificationsOpen, dismissNotification, clearNotifications } =
    useAppStore();

  if (!notificationsOpen) return null;

  return (
    <div className="fixed right-4 top-16 z-50 w-80 max-w-[calc(100vw-2rem)] rounded-xl border border-slate-700 bg-slate-900 shadow-2xl">
      <div className="flex items-center justify-between border-b border-slate-800 px-4 py-3">
        <div className="flex items-center gap-2 text-sm font-medium text-slate-100">
          <Bell className="h-4 w-4 text-cyan-400" />
          Notifications ({notifications.length})
        </div>
        <div className="flex items-center gap-2">
          {notifications.length > 0 && (
            <button
              type="button"
              onClick={clearNotifications}
              className="text-xs text-slate-400 hover:text-slate-200"
            >
              Clear
            </button>
          )}
          <button
            type="button"
            onClick={() => setNotificationsOpen(false)}
            aria-label="Close notifications"
            className="text-slate-400 hover:text-slate-100"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      </div>

      <div className="max-h-80 overflow-y-auto p-2">
        {notifications.length === 0 ? (
          <p className="p-4 text-center text-xs text-slate-400">No notifications yet.</p>
        ) : (
          <div className="space-y-2">
            {notifications.map((n) => (
              <div
                key={n.id}
                className="flex items-start gap-2.5 rounded-lg border border-slate-800 bg-slate-950/70 p-2.5 text-xs"
              >
                {n.kind === "success" && <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />}
                {n.kind === "error" && <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />}
                {n.kind === "warning" && <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />}
                {n.kind === "info" && <Info className="mt-0.5 h-4 w-4 shrink-0 text-sky-400" />}
                <div className="min-w-0 flex-1">
                  <div className="font-medium text-slate-100">{n.title}</div>
                  <div className="mt-0.5 text-slate-400">{n.message}</div>
                  <div className="mt-1 text-[10px] text-slate-500">{n.timestamp}</div>
                </div>
                <button
                  type="button"
                  onClick={() => dismissNotification(n.id)}
                  aria-label="Dismiss notification"
                  className="text-slate-500 hover:text-slate-200"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
