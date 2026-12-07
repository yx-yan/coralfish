/** One phrase for a workflow's state, for the drawer header. */
export function workflowPhrase(status: string, phase: string): string {
  switch (status) {
    case "running":
      return phase === "staffing"
        ? "Staffing"
        : phase === "judging"
          ? "Checking if done"
          : phase.charAt(0).toUpperCase() + phase.slice(1).replace("_", " ");
    case "waiting_approval":
      return "Waiting for you";
    case "waiting_job":
      return "Running an experiment";
    case "waiting_input":
      return "Waiting for a relayed reply";
    case "paused":
      return "Paused";
    case "failed":
      return "Failed";
    case "completed":
      return "Done";
    case "cancelled":
      return "Stopped";
    default:
      return status;
  }
}
