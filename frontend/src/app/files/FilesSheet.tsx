import { FilesPage } from "@/pages/Files";
import { Button } from "@/ui/Button";
import { CloseIcon } from "@/ui/icons";
import { Sheet } from "@/ui/Sheet";

/** The read-only file viewer that stays in the app (docs/redesign-v2.md 4): the project folder and,
 * when attached, the repository; upload into the workspace. Opened from the sidebar or a file card. */
export function FilesSheet({ path, onClose }: { path: string | null | undefined; onClose: () => void }) {
  const open = path !== undefined;
  return (
    <Sheet open={open} onClose={onClose} label="Files" className="max-w-[1100px] overflow-hidden">
      <div className="flex h-[84vh] flex-col">
        <div className="flex items-center px-5 pt-4 pb-2 sm:px-6">
          <h2 className="font-display text-[24px]">Files</h2>
          <Button variant="ghost" size="icon" className="ml-auto" aria-label="Close" onClick={onClose}>
            <CloseIcon />
          </Button>
        </div>
        {/* A new key per opening: a file card opens the sheet at its own file. */}
        {open && <FilesPage key={path ?? ""} embedded initialPath={path ?? undefined} />}
      </div>
    </Sheet>
  );
}
