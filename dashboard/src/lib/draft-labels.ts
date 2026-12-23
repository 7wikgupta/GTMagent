// Words for the ids used in drafts. Safe for both server and browser code.
export type DraftSource = { type: string; id: string; text?: string; quote?: string | null; url?: string | null; date?: string | null; about?: string };
export type DraftSentence = { position: number; text: string; role: string; sources: DraftSource[]; why: string };
export type SignalRow = { id: string; priority: number; matched: boolean; won: boolean; triggers: DraftSource[] };

const SPECIAL: Record<string, string> = {
  series_a: "Series A", series_b: "Series B", series_c: "Series C", cto: "CTO", ceo: "CEO", ai_governance: "AI governance", ai_product: "AI product", opt_out: "Opt-out",
  hackernews: "Hacker News", youtube: "YouTube", news: "Google News", web: "Web search", jobs: "Job board",
};
export function words(id: string | null | undefined): string {
  if (!id) return "—";
  return SPECIAL[id] ?? (id.charAt(0).toUpperCase() + id.slice(1)).replaceAll("_", " ");
}

export const PERSONALISATION: Record<string, string> = {
  person: "opener from the contact's own words",
  company: "opener from company news",
  evidence_only: "evidence only",
};

export function sourceKind(s: DraftSource): string {
  if (s.type === "research_fact") return s.about === "person_professional" ? "Research: published by the contact" : "Research: company";
  return { evidence: "Company evidence", value_point: "Pitch: value point", pitch: "Pitch: what Sprinto does", proof_point: "Pitch: proof point",
    stage_framing: "Stage framing", contact_framing: "Contact framing", template: "Fixed line" }[s.type] ?? words(s.type);
}

/** Links come from search results, so only real web addresses become links. */
export function webUrl(u: string | null | undefined): string | null {
  return u && /^https?:\/\//i.test(u) ? u : null;
}

/** Review status of a draft (Phase 3). */
export const DRAFT_STATUS: Record<string, { label: string; tone: "amber" | "green" | "red" | "grey" }> = {
  pending: { label: "Pending review", tone: "amber" },
  sent_approved: { label: "Sent · approved", tone: "green" },
  sent_edited: { label: "Sent · edited", tone: "green" },
  rejected: { label: "Rejected", tone: "red" },
  send_failed: { label: "Send failed", tone: "red" },
};
