// The data contract between the public /live page and the Phase 4 agent.
// Row types mirror pipeline/src/pipeline/db/migrations/004_live.sql; the agent writes these tables, /live reads them.
// All times are stored as timestamptz (UTC) and shown in IST.

export const REPLY_LABELS = ["interested", "not_interested", "ambiguous", "confirms", "counter_proposes", "unsubscribe"] as const;
export type ReplyLabel = (typeof REPLY_LABELS)[number];

export const THREAD_STATUSES = ["active", "waiting", "meeting_booked", "escalated", "closed", "unsubscribed"] as const;
export type ThreadStatus = (typeof THREAD_STATUSES)[number];

export const MEETING_STATUSES = ["none", "proposed", "booked", "cancelled"] as const;
export type MeetingStatus = (typeof MEETING_STATUSES)[number];

/** threads: one per prospect conversation, carrying the agent's state object. */
export type ThreadRow = {
  id: string;
  company_id: string;
  contact_id: string;
  draft_id: string | null;
  first_message_id: string;              // Message-ID of our first email (email_sends.message_id)
  status: ThreadStatus;
  reply_status: ReplyLabel | "none";
  calendar_checked: boolean;
  times_proposed: string[];              // ISO timestamps offered to the prospect
  reply_round: number;
  meeting_status: MeetingStatus;
  crm_logged: boolean;
  created_at: string;
  updated_at: string;
};

/** messages: every email in and out. */
export type MessageRow = {
  id: string;
  thread_id: string;
  direction: "outbound" | "inbound";
  subject: string;
  body: string;
  sent_at: string;                       // sent (outbound) or received (inbound)
  message_id: string;
  in_reply_to: string | null;
};

/** agent_readings: the agent's reading of one inbound message. */
export type AgentReadingRow = {
  id: string;
  message_id: string;                    // messages.id of the inbound message
  label: ReplyLabel;
  reason: string;
  quote: string;                         // the exact words it relied on, copied from the message
  confidence: number;                    // 0–1
  created_at: string;
};

export const ACTION_KINDS = ["step", "silent", "escalated"] as const;
/** agent_actions: the action log, including steps where the agent chose to stay silent or escalate. */
export type AgentActionRow = {
  id: string;
  thread_id: string | null;
  at: string;
  step: string;                          // tool or step, e.g. "read_reply", "check_calendar", "send_reply"
  result: string;                        // e.g. "Interested", "3 slots free", "Booked Thu 26 Dec 15:00 IST"
  kind: (typeof ACTION_KINDS)[number];
};

/** meetings: one per booked meeting. */
export type MeetingRow = {
  id: string;
  thread_id: string;
  starts_at: string;
  invite_sent: boolean;
  calendar_event_id: string | null;
  calendar_status: "tentative" | "confirmed" | "cancelled";
  created_at: string;
};

// ── What GET /api/live returns. Only fields safe for a public page. ─────────────────────────────
export type Section<T> = { available: true; items: T } | { available: false };

export type OutreachStatus = "not_drafted" | "draft_ready" | "sent" | "replied" | "meeting_booked";

export type LiveCompany = {
  id: string;
  name: string;
  stage: string | null;
  status: "qualified" | "flagged" | "dropped";
  reason: string | null;
  sources: string[];                     // public evidence links
  contact: { name: string; role: string | null; email: string } | null;   // email masked: p***@domain
  outreach: OutreachStatus;
};

export type LiveDraft = { id: string; subject: string; contact: string; role: string | null; company: string; createdAt: string };

export type LiveMessage = {
  id: string; direction: "outbound" | "inbound"; subject: string; body: string; at: string;
  reading: { label: ReplyLabel; reason: string; quote: string; confidence: number | null } | null;
};
export type LiveThread = { id: string; company: string; contact: string; status: string; lastAt: string; messages: LiveMessage[] };
export type LiveAction = { id: string; at: string; step: string; result: string; kind: "step" | "silent" | "escalated"; company: string | null };
export type LiveMeeting = { id: string; who: string; company: string; startsAt: string; inviteSent: boolean; calendarStatus: string };

export type LiveSnapshot = {
  generatedAt: string;
  counters: {
    emailsSent: number | null;
    replies: number | null;
    meetingsBooked: number | null;
    avgReplySeconds: number | null;
    disagreement: { score: number; drafts: number } | null;
  };
  companies: Section<LiveCompany[]>;
  review: Section<LiveDraft[]>;
  conversations: Section<LiveThread[]>;
  actions: Section<LiveAction[]>;
  meetings: Section<LiveMeeting[]>;
};
