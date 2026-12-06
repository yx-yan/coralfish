import { Navigate, Route, Routes, useLocation, useParams, useSearchParams } from "react-router";
import { AgentFocus } from "./app/focus/AgentFocus";
import { AppLayout } from "./app/AppLayout";
import { ProjectsHome } from "./app/ProjectsHome";
import { StudioShell } from "./app/StudioShell";
import { UiKit } from "./app/UiKit";

/** Old addresses keep working: `/next/...` (the v2 preview) and the classic pages `/p/:pid/<page>`,
 * which now live in the studio's sheets. A classic file link opens the Files sheet at that file. */
function FromNext() {
  const { pathname, search } = useLocation();
  return <Navigate to={(pathname.replace(/^\/next/, "") || "/") + search} replace />;
}

function FromClassic() {
  const { pid } = useParams();
  const [params] = useSearchParams();
  const page = useLocation().pathname.split("/")[3];
  const file = page === "files" ? `?file=${encodeURIComponent(params.get("path") ?? "")}` : "";
  return <Navigate to={`/p/${pid}${file}`} replace />;
}

export default function App() {
  return (
    <Routes>
      <Route element={<AppLayout />}>
        <Route index element={<ProjectsHome />} />
        <Route path="kit" element={<UiKit />} />
        <Route path="p/:pid" element={<StudioShell />} />
        <Route path="p/:pid/a/:aid" element={<AgentFocus />} />
      </Route>
      <Route path="/p/:pid/*" element={<FromClassic />} />
      <Route path="/next/*" element={<FromNext />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
