import "server-only";
import cfg from "@/generated/config.json";
import type { Role } from "./auth";
import { sql } from "./db";

export const ACTIVE = ["queued", "researching", "drafting"];
const STALE = "10 minutes"; // draft.yml's own time limit; after this a silent job has died

/** Null when drafting may run. The team sees the field names, clients a neutral line. */
export function draftReadiness(role: Role): string | null {
  const blockers = cfg.pitchBlockers as string[];
  if (!blockers.length) return null;
  return role === "team" ? `Fill in the pitch file first: ${blockers.join(", ")}` : "Our team is finishing setup for drafting.";
}

export type SourceProgress = { source: string; search: string; state: string; results: number };
export type DraftJobView = {
  id: string;
  state: "queued" | "researching" | "drafting" | "pending" | "draft_failed";
  progress: { sources?: SourceProgress[]; facts_kept?: number; angle?: string; why?: string; research_status?: string };
  error: string | null;
  detail: string | null; // team only
  draft: { id: string; subject: string; words: number; personalisation: string } | null;
};

/** Latest job per contact, as this viewer may see it. */
export async function contactDraftStates(contactIds: string[], team: boolean): Promise<Record<string, DraftJobView>> {
  if (!contactIds.length) return {};
  const rows = await jobs(sql`j.id in (select distinct on (contact_id) id from draft_jobs
    where contact_id in ${sql(contactIds)} order by contact_id, created_at desc)`, team);
  return Object.fromEntries(rows.map((r) => [r.contactId, r.view]));
}

export async function draftJob(id: string, team: boolean): Promise<DraftJobView | null> {
  return (await jobs(sql`j.id = ${id}`, team))[0]?.view ?? null;
}

async function jobs(where: ReturnType<typeof sql>, team: boolean) {
  const rows = await sql`
    select j.id, j.contact_id, j.state, j.progress, j.error, j.error_detail,
           j.heartbeat_at < now() - ${STALE}::interval as stale,
           d.id as draft_id, d.subject, d.word_count, d.personalisation
    from draft_jobs j left join drafts d on d.job_id = j.id where ${where}`;
  return rows.map((r) => {
    const dead = r.stale && ACTIVE.includes(r.state);
    const view: DraftJobView = {
      id: r.id,
      state: dead ? "draft_failed" : r.state,
      progress: r.progress ?? {},
      error: dead ? "This took too long and stopped." : r.error,
      detail: team ? (dead ? "No sign of life from the job for 10 minutes." : r.error_detail) : null,
      draft: r.draft_id ? { id: r.draft_id, subject: r.subject, words: r.word_count, personalisation: r.personalisation } : null,
    };
    return { contactId: r.contact_id as string, view };
  });
}

/** Creates a job for a contact, or says why not. A dead job is closed first so it can't block a retry. */
export async function createDraftJob(contactId: string, requestedBy: string): Promise<{ jobId: string } | { error: string; status: number }> {
  const [k] = await sql`
    select k.id, k.company_id, c.status, exists (select 1 from drafts d where d.contact_id = k.id) as has_draft
    from contacts k join companies c on c.id = k.company_id where k.id = ${contactId}`;
  if (!k) return { error: "Contact not found.", status: 404 };
  if (k.status !== "qualified") return { error: "Only qualified companies can be drafted for.", status: 409 };
  if (k.has_draft) return { error: "This contact already has a draft.", status: 409 };
  await sql`update draft_jobs set state = 'draft_failed', error = 'This took too long and stopped.', finished_at = now()
            where contact_id = ${contactId} and state in ${sql(ACTIVE)} and heartbeat_at < now() - ${STALE}::interval`;
  const [n] = await sql`select count(*)::int as n from draft_jobs where created_at > now() - interval '24 hours'`;
  if (n.n >= cfg.maxDraftsPerDay) return { error: "Today's drafting limit is reached. Try again tomorrow.", status: 429 };
  const [job] = await sql`
    insert into draft_jobs (contact_id, company_id, requested_by) values (${contactId}, ${k.company_id}, ${requestedBy})
    on conflict do nothing returning id`;
  return job ? { jobId: job.id } : { error: "A draft is already being written for this contact.", status: 409 };
}
