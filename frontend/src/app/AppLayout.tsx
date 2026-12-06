import { Outlet } from "react-router";

/** Frame for every screen: theme, fonts and the page background (docs/redesign-v2.md 5). */
export function AppLayout() {
  return (
    <div className="ros-theme-fade h-full overflow-auto bg-ros-bg font-ui text-[14px] text-ros-ink">
      <Outlet />
    </div>
  );
}
