import type { Tone } from "@/components/ui";

// What the dashboard shows for each company state. "contact_pending" is derived:
// status = qualified and contact_status = pending (D8; the stored status keeps
// a person's decision untouched).
export const STATUS: Record<string, { label: string; tone: Tone }> = {
  qualified: { label: "Qualified", tone: "green" },
  flagged: { label: "Flagged", tone: "amber" },
  dropped: { label: "Dropped", tone: "red" },
  waiting_for_credits: { label: "Waiting for credits", tone: "grey" },
  queued: { label: "Queued", tone: "grey" },
  contact_pending: { label: "Contact pending", tone: "blue" },
};

export function displayStatus(status: string, contactStatus: string): string {
  if (status === "qualified" && contactStatus === "pending") return "contact_pending";
  return status;
}

export const RUN_STATE: Record<string, { label: string; client: string; tone: Tone }> = {
  completed: { label: "Completed", client: "Completed", tone: "green" },
  stopped_no_credits: { label: "Stopped: out of credits", client: "Paused: daily limit reached", tone: "red" },
  failed: { label: "Failed: error", client: "Didn't finish — our team is on it", tone: "grey" },
  running: { label: "Running", client: "Running", tone: "blue" },
};

// Statuses a person may set by hand (D19). System-only states are excluded.
export const SETTABLE = ["qualified", "flagged", "dropped"] as const;
