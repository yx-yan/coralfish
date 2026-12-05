import { Navigate, Route, Routes } from "react-router";
import { AgentFocus } from "./app/focus/AgentFocus";
import { NextLayout } from "./app/NextLayout";
import { ProjectsHome } from "./app/ProjectsHome";
import { StudioShell } from "./app/StudioShell";
import { UiKit } from "./app/UiKit";
import { Layout } from "./components/Layout";
import { useProjects } from "./lib/queries";
import { ActivityPage } from "./pages/Activity";
import { AgentsPage } from "./pages/Agents";
import { ApprovalsPage } from "./pages/Approvals";
import { ChatPage } from "./pages/Chat";
import { CodePage } from "./pages/Code";
import { DashboardPage } from "./pages/Dashboard";
import { FilesPage } from "./pages/Files";
import { ManualPage } from "./pages/Manual";
import { MemoryPage } from "./pages/Memory";
import { SettingsPage } from "./pages/Settings";
import { TasksPage } from "./pages/Tasks";

function Home() {
  const { data, error } = useProjects();
  if (error) return <div className="p-6 text-sm text-red-600">Cannot reach the backend: {String(error)}</div>;
  if (!data) return <div className="p-6 text-sm text-zinc-500">Loading…</div>;
  if (!data.length) return <div className="p-6 text-sm">No projects.</div>;
  return <Navigate to={`/p/${data[0].id}/chat`} replace />;
}

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<Home />} />
      <Route path="/p/:pid" element={<Layout />}>
        <Route index element={<Navigate to="chat" replace />} />
        <Route path="dashboard" element={<DashboardPage />} />
        <Route path="chat" element={<ChatPage />} />
        <Route path="tasks" element={<TasksPage />} />
        <Route path="approvals" element={<ApprovalsPage />} />
        <Route path="manual" element={<ManualPage />} />
        <Route path="agents" element={<AgentsPage />} />
        <Route path="code" element={<CodePage />} />
        <Route path="files" element={<FilesPage />} />
        <Route path="memory" element={<MemoryPage />} />
        <Route path="activity" element={<ActivityPage />} />
        <Route path="settings" element={<SettingsPage />} />
      </Route>
      {/* v2 screens (docs/redesign-v2.md), beside the old ones until step 10. */}
      <Route path="/next" element={<NextLayout />}>
        <Route index element={<ProjectsHome />} />
        <Route path="kit" element={<UiKit />} />
        <Route path="p/:pid" element={<StudioShell />} />
        <Route path="p/:pid/a/:aid" element={<AgentFocus />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
