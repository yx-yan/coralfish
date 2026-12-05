import { Outlet } from "react-router";

/** Frame for the v2 screens (docs/redesign-v2.md). They live under /next until step 10 replaces the
 * old pages. */
export function NextLayout() {
  return (
    <div className="ros-theme-fade h-full overflow-auto bg-ros-bg font-ui text-[14px] text-ros-ink">
      <Outlet />
    </div>
  );
}
