import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { Loader2 } from "lucide-react";
import { AuthPanel } from "./components/AuthPanel";
import { Layout } from "./components/Layout";
import { api } from "./lib/api";
import { useAppStore } from "./lib/store";
import { CreateProjectPage } from "./pages/CreateProjectPage";
import { DashboardPage } from "./pages/DashboardPage";
import { ModuleWorkspacePage } from "./pages/ModuleWorkspacePage";
import { ProjectDetailsPage } from "./pages/ProjectDetailsPage";
import { StandardsRegistryPanel } from "./features/standards-registry";

export function App() {
  const { token, user, route, setUser, clearSession } = useAppStore();

  const healthQ = useQuery({
    queryKey: ["health"],
    queryFn: api.health,
    refetchInterval: 30000,
    retry: false,
  });

  const modulesQ = useQuery({
    queryKey: ["modules-status"],
    queryFn: api.modulesStatus,
    retry: false,
  });

  const meQ = useQuery({
    queryKey: ["auth-me", token],
    queryFn: () => api.me(token!),
    enabled: Boolean(token && !user),
    retry: false,
  });

  useEffect(() => {
    if (meQ.data) setUser(meQ.data);
    if (meQ.isError) clearSession();
  }, [meQ.data, meQ.isError, setUser, clearSession]);

  if (token && !user && meQ.isLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-950 text-sm text-slate-400">
        <Loader2 className="mr-2 h-4 w-4 animate-spin" /> Restoring authenticated session…
      </div>
    );
  }

  if (!token || !user) {
    return <AuthPanel />;
  }

  const modules = modulesQ.data?.modules ?? [];

  return (
    <Layout health={healthQ.data} modules={modules}>
      {route.view === "dashboard" && <DashboardPage modules={modules} />}
      {route.view === "create-project" && <CreateProjectPage />}
      {route.view === "standards" && <StandardsRegistryPanel />}
      {route.view === "project-detail" && <ProjectDetailsPage projectId={route.projectId} />}
      {route.view === "module" && (
        <ModuleWorkspacePage module={modules.find((m) => m.id === route.moduleId)} />
      )}
    </Layout>
  );
}

export default App;
