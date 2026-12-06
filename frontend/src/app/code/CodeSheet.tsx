import { CodePage } from "@/pages/Code";
import { Button } from "@/ui/Button";
import { CloseIcon } from "@/ui/icons";
import { Sheet } from "@/ui/Sheet";

/** Code & runs in the studio (docs/redesign-v2.md 4): branches written by coding agents (diff, delete)
 * and every test or experiment run. Opened from the sidebar or a run card. */
export function CodeSheet({ open, onClose }: { open: boolean; onClose: () => void }) {
  return (
    <Sheet open={open} onClose={onClose} label="Code & runs" className="max-w-[960px]">
      <div className="relative max-h-[84vh] overflow-y-auto p-5 sm:p-7">
        <Button
          variant="ghost"
          size="icon"
          className="absolute top-2 right-2"
          aria-label="Close"
          onClick={onClose}
        >
          <CloseIcon />
        </Button>
        <h2 className="mb-1 pr-12 font-display text-[24px]">Code &amp; runs</h2>
        <p className="mb-5 text-[13px] text-ros-muted">
          Branches written by coding agents, and every test or experiment run. Coralfish never merges: you do,
          with git.
        </p>
        <CodePage embedded />
      </div>
    </Sheet>
  );
}
