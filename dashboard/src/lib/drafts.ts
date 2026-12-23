import "server-only";
import cfg from "@/generated/config.json";
import type { Role } from "./auth";
import { sql } from "./db";
import { dispatchWorkflow, githubConfig } from "./ops";
import { phase3Ready } from "./schema";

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
  draft: { id: string; subject: string; words: number; personalisation: string; status: string } | null;
  canRedraft: boolean;   // the draft was rejected and the contact has fewer than 2 drafts (D74)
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
           d.id as draft_id, d.subject, d.word_count, d.personalisation, d.status as draft_status,
           (select count(*)::int from drafts x where x.contact_id = j.contact_id) as drafts_so_far
    from draft_jobs j left join drafts d on d.job_id = j.id where ${where}`;
  return rows.map((r) => {
    const dead = r.stale && ACTIVE.includes(r.state);
    const view: DraftJobView = {
      id: r.id,
      state: dead ? "draft_failed" : r.state,
      progress: r.progress ?? {},
      error: dead ? "This took too long and stopped." : r.error,
      detail: team ? (dead ? "No sign of life from the job for 10 minutes." : r.error_detail) : null,
      draft: r.draft_id ? { id: r.draft_id, subject: r.subject, words: r.word_count, personalisation: r.personalisation,
        status: r.draft_status } : null,
      canRedraft: r.draft_status === "rejected" && r.drafts_so_far < cfg.maxDraftsPerContact,
    };
    return { contactId: r.contact_id as string, view };
  });
}

/**
 * Creates a job for a contact, or says why not. A dead job is closed first so it can't block a retry.
 * With `replaces`, it's a redraft after a reject (D74): at most 2 drafts per contact.
 */
export async function createDraftJob(contactId: string, requestedBy: string, replaces: string | null = null
): Promise<{ jobId: string } | { error: string; status: number }> {
  const [k] = await sql`
    select k.id, k.company_id, c.status,
           (select count(*)::int from drafts d where d.contact_id = k.id) as drafts,
           (select d.id from drafts d where d.contact_id = k.id order by d.created_at desc limit 1) as latest,
           (select d.status from drafts d where d.contact_id = k.id order by d.created_at desc limit 1) as latest_status
    from contacts k join companies c on c.id = k.company_id where k.id = ${contactId}`;
  if (!k) return { error: "Contact not found.", status: 404 };
  if (k.status !== "qualified") return { error: "Only qualified companies can be drafted for.", status: 409 };
  if (replaces) {
    if (k.latest !== replaces || k.latest_status !== "rejected") return { error: "Only the latest, rejected draft can be redrafted.", status: 409 };
    if (k.drafts >= cfg.maxDraftsPerContact) return { error: `This contact already has ${cfg.maxDraftsPerContact} drafts.`, status: 409 };
  } else if (k.drafts) return { error: "This contact already has a draft.", status: 409 };
  await sql`update draft_jobs set state = 'draft_failed', error = 'This took too long and stopped.', finished_at = now()
            where contact_id = ${contactId} and state in ${sql(ACTIVE)} and heartbeat_at < now() - ${STALE}::interval`;
  const [n] = await sql`select count(*)::int as n from draft_jobs where created_at > now() - interval '24 hours'`;
  if (n.n >= cfg.maxDraftsPerDay) return { error: "Today's drafting limit is reached. Try again tomorrow.", status: 429 };
  const ready = await phase3Ready();     // replaces_draft_id arrives with migration 003
  if (replaces && !ready) return { error: "Redrafting is coming online soon.", status: 409 };
  const [job] = ready
    ? await sql`
      insert into draft_jobs (contact_id, company_id, requested_by, replaces_draft_id)
      values (${contactId}, ${k.company_id}, ${requestedBy}, ${replaces})
      on conflict do nothing returning id`
    : await sql`
      insert into draft_jobs (contact_id, company_id, requested_by)
      values (${contactId}, ${k.company_id}, ${requestedBy})
      on conflict do nothing returning id`;
  return job ? { jobId: job.id } : { error: "A draft is already being written for this contact.", status: 409 };
}

// ── Who runs the job (D104) ─────────────────────────────────────────────────
// The worker picks up queued jobs within seconds. GitHub Actions starts only when the worker is offline,
// or when a job is still queued after FALLBACK_AFTER (the worker is up but not drafting). The pipeline's
// claim is atomic, so a job never runs twice.
const WORKER_FRESH = "60 seconds";   // the worker beats every 30 s
const FALLBACK_AFTER = "30 seconds";

async function workerOnline(): Promise<boolean> {
  try {
    const r = await sql`select 1 from agent_heartbeat where id = 1 and beat_at > now() - ${WORKER_FRESH}::interval`;
    return r.length > 0;
  } catch {
    return false;      // no heartbeat table yet: treat as offline
  }
}

async function dispatch(jobId: string): Promise<void> {
  // The workflow's logs are public, so it only gets the job id.
  const r = await dispatchWorkflow(githubConfig().draftWorkflow, { job_id: jobId }, "Draft email");
  if (!r.ok) {
    await sql`update draft_jobs set state = 'draft_failed', error = 'Drafting couldn''t be started. Please try again later.',
              error_detail = ${`${r.reason}: ${r.detail}`}, finished_at = now() where id = ${jobId} and state = 'queued'`;
  }
}

/** Right after the job is created: leave it to the worker if it's online, else start GitHub Actions. */
export async function startDraftJob(jobId: string): Promise<void> {
  if (await workerOnline()) return;
  await sql`update draft_jobs set progress = progress || '{"dispatched": true}'::jsonb where id = ${jobId}`;
  await dispatch(jobId);
}

/** On each progress check: a job still queued after FALLBACK_AFTER goes to GitHub Actions, once. */
export async function fallbackIfStuck(jobId: string): Promise<void> {
  const got = await sql`
    update draft_jobs set progress = progress || '{"dispatched": true}'::jsonb
    where id = ${jobId} and state = 'queued' and created_at < now() - ${FALLBACK_AFTER}::interval
      and progress->>'dispatched' is null
    returning id`;
  if (got.length) await dispatch(jobId);
}
