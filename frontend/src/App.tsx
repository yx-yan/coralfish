import { lazy, Suspense } from "react";
import { Navigate, Outlet, Route, Routes } from "react-router";
import { ProjectsHome } from "./app/ProjectsHome";
import { useTheme } from "./theme/useTheme";

const StudioShell = lazy(() => import("./app/StudioShell").then((m) => ({ default: m.StudioShell })));
const AgentFocus = lazy(() => import("./app/focus/AgentFocus").then((m) => ({ default: m.AgentFocus })));

function Layout() {
  useTheme();
  return (
    <div className="h-dvh bg-ros-bg font-ui text-[14.5px] text-ros-ink antialiased">
      <Suspense fallback={<div className="h-full bg-ros-bg" />}>
        <Outlet />
      </Suspense>
    </div>
  );
}

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<ProjectsHome />} />
        <Route path="p/:pid" element={<StudioShell />} />
        <Route path="p/:pid/a/:aid" element={<AgentFocus />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
