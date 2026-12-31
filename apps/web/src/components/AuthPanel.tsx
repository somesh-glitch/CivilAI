import { useState } from "react";
import { Building2, Loader2, ShieldAlert } from "lucide-react";
import { api, ApiError } from "../lib/api";
import { useAppStore } from "../lib/store";
import type { UserRole } from "../lib/types";

export function AuthPanel() {
  const { setSession, notify } = useAppStore();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [role, setRole] = useState<UserRole>("OWNER");
  const [licenseRef, setLicenseRef] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const res =
        mode === "login"
          ? await api.login({ email, password })
          : await api.register({
              email,
              password,
              full_name: fullName,
              global_role: role,
              license_ref: role === "ENGINEER" && licenseRef.trim() ? licenseRef.trim() : null,
            });
      setSession(res.access_token, res.user);
      notify("success", mode === "login" ? "Signed in" : "Account created", `Welcome, ${res.user.full_name} (${res.user.global_role}).`);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "Authentication failed.";
      setError(msg);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-slate-950 px-4 py-12">
      <div className="w-full max-w-md rounded-2xl border border-slate-800 bg-slate-900/90 p-7 shadow-2xl">
        <div className="mb-6 flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-cyan-500/15 text-cyan-300 ring-1 ring-cyan-500/40">
            <Building2 className="h-6 w-6" />
          </div>
          <div>
            <h1 className="text-xl font-semibold tracking-tight text-slate-100">CivilAI</h1>
            <p className="text-xs text-slate-400">Unified Civil Engineering Platform</p>
          </div>
        </div>

        <div className="mb-5 grid grid-cols-2 rounded-lg border border-slate-800 bg-slate-950 p-1 text-xs font-medium">
          <button
            type="button"
            onClick={() => {
              setMode("login");
              setError(null);
            }}
            className={`rounded-md py-2 transition ${mode === "login" ? "bg-slate-800 text-slate-100" : "text-slate-400 hover:text-slate-200"}`}
          >
            Sign In
          </button>
          <button
            type="button"
            onClick={() => {
              setMode("register");
              setError(null);
            }}
            className={`rounded-md py-2 transition ${mode === "register" ? "bg-slate-800 text-slate-100" : "text-slate-400 hover:text-slate-200"}`}
          >
            Create Account
          </button>
        </div>

        {error && (
          <div className="mb-4 rounded-lg border border-rose-500/50 bg-rose-950/60 px-3 py-2 text-xs text-rose-200">
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          {mode === "register" && (
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-300">Full Name</label>
              <input
                type="text"
                required
                minLength={2}
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="Jane Doe"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 outline-none focus:border-cyan-500"
              />
            </div>
          )}

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-300">Email Address</label>
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="name@company.com"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 outline-none focus:border-cyan-500"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-300">Password</label>
            <input
              type="password"
              required
              minLength={8}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Minimum 8 characters"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 outline-none focus:border-cyan-500"
            />
          </div>

          {mode === "register" && (
            <>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-300">Platform Role</label>
                <select
                  value={role}
                  onChange={(e) => setRole(e.target.value as UserRole)}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 outline-none focus:border-cyan-500"
                >
                  <option value="OWNER">Project Owner (cannot approve safety-critical calcs)</option>
                  <option value="ENGINEER">Civil / Structural Engineer</option>
                  <option value="COORDINATOR">BIM / GIS Coordinator</option>
                  <option value="ESTIMATOR">Cost Estimator</option>
                  <option value="VIEWER">Read-Only Viewer</option>
                </select>
              </div>

              {role === "ENGINEER" && (
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-300">
                    License Reference (optional)
                  </label>
                  <input
                    type="text"
                    value={licenseRef}
                    onChange={(e) => setLicenseRef(e.target.value)}
                    placeholder="e.g., PE-123456"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 outline-none focus:border-cyan-500"
                  />
                </div>
              )}
            </>
          )}

          <button
            type="submit"
            disabled={loading}
            className="flex w-full items-center justify-center gap-2 rounded-lg bg-cyan-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-cyan-500 disabled:opacity-60"
          >
            {loading && <Loader2 className="h-4 w-4 animate-spin" />}
            {mode === "login" ? "Sign In to CivilAI" : "Create CivilAI Account"}
          </button>
        </form>

        <div className="mt-6 flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-950/40 p-3 text-[11px] text-amber-200">
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
          <span>
            Accounts are persisted in PostgreSQL with Argon2 hashing and JWT authentication.
            CivilAI does not fabricate engineering inputs or structural calculations.
          </span>
        </div>
      </div>
    </div>
  );
}
