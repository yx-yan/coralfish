import { ManualPage } from "@/pages/Manual";
import { Button } from "@/ui/Button";
import { CloseIcon } from "@/ui/icons";
import { Sheet } from "@/ui/Sheet";

/** Manual Chat in the studio (docs/redesign-v2.md 4): copy each waiting prompt into the vendor's
 * official web app and paste the answer back; the workflow continues on import. */
export function ManualSheet({
  open,
  onClose,
  agentId,
}: {
  open: boolean;
  onClose: () => void;
  agentId?: string;
}) {
  return (
    <Sheet open={open} onClose={onClose} label="Manual Chat" className="max-w-[860px]">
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
        <h2 className="mb-1 pr-12 font-display text-[24px]">Manual Chat</h2>
        <p className="mb-5 text-[13px] text-ros-muted">
          Relay prompts through the official ChatGPT, Claude or Gemini web apps yourself. No API, no browser
          automation, no extra cost.
        </p>
        <ManualPage embedded agentId={agentId} />
      </div>
    </Sheet>
  );
}
