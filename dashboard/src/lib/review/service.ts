// Review, send and capture, against the database. Route handlers call these with the real client and mailer;
// tests call them with an embedded Postgres and a fake mailer. Nothing here runs in the browser.
import type { Sql } from "postgres";
import { parseAllowlist, isAllowed, type Allowlist } from "../mail/allowlist.ts";
import { compose, messageIdFor, senderFrom, type Sender } from "../mail/compose.ts";
import { SendBlocked } from "../mail/guard.ts";
import { guardedSend, type Mailer } from "../mail/transport.ts";
import { capture } from "./capture.ts";
import { editChecks, type Check, type ClaimWarning } from "./checks.ts";
import { isReason, noteProblem } from "./reasons.ts";
import { firstName, recipientProblems, type Recipient } from "./recipient.ts";
import type { RawSentence } from "./sentences.ts";
import type { Fixed } from "./text.ts";

export type Env = Record<string, string | undefined>;
export type Deps = {
  sql: Sql;
  mailer: Mailer | null;
  env: Env;
  fixed: Fixed;
  /** Starts the lesson job. Must never throw; a missed one is picked up by the daily sweep. */
  dispatchLesson: (feedbackId: string) => Promise<void>;
  alert: (title: string, lines: string[]) => Promise<void>;
};
export type Reviewer = { id: string; email: string; name: string | null; role: "client" | "team" };
export type Fail = { ok: false; status: number; error: string; checks?: Check[] };

const SENT = { approved: "sent_approved", edited: "sent_edited" } as const;
const STUCK = "10 minutes";

// ── the test inbox ──────────────────────────────────────────────────────────

/** Throws AllowlistError on a bad TEST_INBOX_ALLOWLIST (instrumentation.ts also checks it at start-up). */
export const allowlistOf = (env: Env): Allowlist => parseAllowlist(env.TEST_INBOX_ALLOWLIST);

export async function testInbox(sql: Sql, env: Env): Promise<{ address: string | null; source: "dashboard" | "env" | null; allowed: boolean }> {
  const [row] = await sql<{ value: string }[]>`select value from app_settings where key = 'test_inbox'`;
  const address = row?.value ?? env.TEST_INBOX_ADDRESS?.trim() ?? null;
  return { address: address || null, source: row ? "dashboard" : address ? "env" : null,
    allowed: !!address && isAllowed(address, allowlistOf(env)) };
}

const sendingEnabled = (env: Env) => env.SENDING_ENABLED === "true";

/** Why nothing can be sent right now, or null. Checked before a review is recorded, and again at send time. */
export async function sendBlocker(d: Pick<Deps, "sql" | "env" | "mailer" | "fixed">): Promise<string | null> {
  if (!sendingEnabled(d.env)) return "Sending is turned off right now.";
  const inbox = await testInbox(d.sql, d.env);
  if (!inbox.address) return "No test inbox is set, so nothing can be sent.";
  if (!inbox.allowed) return "The test inbox isn't on the allowlist, so nothing can be sent.";
  if (!senderFrom(d.env, d.fixed.senderLine) || !d.mailer) return "The sending mailbox isn't set up yet.";
  return null;
}

// ── loading a draft for review ──────────────────────────────────────────────

export async function loadDraft(sql: Sql, draftId: string) {
  const [d] = await sql`
    select d.*, k.first_name, k.last_name, k.position, k.email, k.match_type, c.name as company, c.domain, c.last_run_id,
           t.decision, (select f.value from evidence_facts f join evidence e on e.id = f.evidence_id
                        where e.company_id = d.company_id and f.field = 'buyer' order by e.created_at desc limit 1) as buyer
    from drafts d join contacts k on k.id = d.contact_id join companies c on c.id = d.company_id
    left join draft_traces t on t.draft_id = d.id where d.id = ${draftId}`;
  if (!d) return null;
  const sentences = await sql<DraftSentenceRow[]>`
    select position, role, text, sources from draft_sentences where draft_id = ${draftId} order by position`;
  return { ...d, sentences: [...sentences] } as Draft;
}
type DraftSentenceRow = Omit<RawSentence, "sources"> & { sources: { type: string; text?: string; quote?: string }[] };
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type Draft = Record<string, any> & { sentences: DraftSentenceRow[] };

export const originalRecipient = (d: Draft): Recipient => ({
  name: [d.first_name, d.last_name].filter(Boolean).join(" "), role: d.position ?? null, email: d.email,
});

/** Everything the draft was built from: a new term found nowhere in here gets a warning. */
export function knownText(d: Draft, r: Recipient): string {
  const src = d.sentences.flatMap((s) => s.sources.flatMap((x) => [x.text ?? "", x.quote ?? ""]));
  return [d.subject, d.body, d.company, d.domain, r.name, r.role ?? "", d.position ?? "", ...src].join("\n");
}

export type Edit = { subject: string; body: string; recipient: Recipient };

export function checkEdit(d: Draft, e: Edit, fixed: Fixed): { checks: Check[]; warnings: ClaimWarning[]; recipientWarning: string | null } {
  const r = editChecks({ subject: e.subject, body: e.body, firstName: firstName(e.recipient.name), fixed, known: knownText(d, e.recipient) });
  const rp = recipientProblems(e.recipient, d.domain);
  const checks = [...r.blocking, { id: "recipient", label: "A valid recipient", ok: !rp.block, problem: rp.block }];
  return { checks, warnings: r.warnings, recipientWarning: rp.warn };
}

// ── submitting a review ─────────────────────────────────────────────────────

export type Submit = Edit & {
  decision: "send" | "reject";
  reason?: string | null;
  note?: string | null;
  warningsShown?: string[];     // lines the reviewer was warned about while editing
  blockingSeen?: string[];      // blocking checks that failed while editing (fixed before sending)
};

class Conflict extends Error {}

async function reviewedBy(sql: Sql, draftId: string) {
  const [r] = await sql`select coalesce(u.name, u.email) as who from feedback_records f join users u on u.id = f.reviewer_id
                        where f.draft_id = ${draftId}`;
  return r?.who as string | undefined;
}

export async function submitReview(deps: Deps, draftId: string, who: Reviewer, s: Submit) {
  const { sql, fixed } = deps;
  const d = await loadDraft(sql, draftId);
  if (!d) return { ok: false, status: 404, error: "Draft not found." } satisfies Fail;
  if (d.status !== "pending") {
    const by = await reviewedBy(sql, draftId);
    return { ok: false, status: 409, error: by ? `Already reviewed by ${by}.` : "This draft was already reviewed." } satisfies Fail;
  }
  const reject = s.decision === "reject";
  const original = originalRecipient(d);
  const final: Recipient = reject ? original : {
    name: (s.recipient?.name ?? "").trim(), role: s.recipient?.role?.trim() || null, email: (s.recipient?.email ?? "").trim(),
  };
  const cap = capture({ subject: d.subject, body: d.body, sentences: d.sentences },
    reject ? null : { subject: s.subject ?? "", body: s.body ?? "" }, reject, original, final, fixed);
  const needsWhy = cap.action !== "approved" || cap.recipientChange !== "none";
  if (needsWhy) {
    if (!isReason(s.reason)) return { ok: false, status: 422, error: "Pick a reason." } satisfies Fail;
    const np = noteProblem(s.note);
    if (np) return { ok: false, status: 422, error: np } satisfies Fail;
  }

  let check: ReturnType<typeof checkEdit> | null = null;
  let inbox: string | null = null;
  let sender: Sender | null = null;
  if (!reject) {
    check = checkEdit(d, { subject: s.subject, body: s.body, recipient: final }, fixed);
    const failed = check.checks.filter((c) => !c.ok);
    if (failed.length) return { ok: false, status: 422, error: "Fix the problems shown before sending.", checks: check.checks } satisfies Fail;
    const blocked = await sendBlocker(deps);
    if (blocked) return { ok: false, status: 409, error: blocked } satisfies Fail;
    inbox = (await testInbox(sql, deps.env)).address;
    sender = senderFrom(deps.env, fixed.senderLine);
  }

  const cosmeticChip = s.reason === "typo_formatting" && cap.action !== "rejected";
  const lessonStatus = cap.action === "approved" || cosmeticChip ? "none" : "pending";
  const decision = (d.decision ?? {}) as { signal_id?: string };
  const context = {
    contact_level: d.contact_level ?? "fallback", stage: d.stage, buyer: d.buyer ?? null, signal_id: d.signal_id ?? decision.signal_id ?? null,
    angle: d.angle, value_point_id: d.value_point_id, proof_point_id: d.proof_point_id, personalisation: d.personalisation,
    research_fact_ids: d.research_fact_ids, evidence_ids: d.evidence_ids, prompt_version: d.prompt_version, model: d.model,
    redraft_of: d.replaces_draft_id ?? null, contact_match: { match_type: d.match_type ?? null },
  };
  const shown = new Set(s.warningsShown ?? []);
  const kept = check?.warnings ?? [];
  const editChecksRecord = {
    blocking_fixed: (s.blockingSeen ?? []).filter((id) => typeof id === "string").slice(0, 20),
    warnings: kept.map((w) => ({ ...w, shown: shown.has(w.line), kept: true })),
    warnings_removed: [...shown].filter((l) => !kept.some((w) => w.line === l)).slice(0, 20),
    recipient_warning: check?.recipientWarning ?? null,
  };
  const [{ opened_at: openedAt } = { opened_at: null }] = await sql`
    select opened_at from review_opens where draft_id = ${draftId} and user_id = ${who.id}`;
  const status = cap.action === "rejected" ? "rejected" : SENT[cap.action];

  let feedbackId: string, sendRow: { id: string; message_id: string } | null = null;
  try {
    [feedbackId, sendRow] = await sql.begin(async (tx) => {
      const moved = await tx`update drafts set status = ${status} where id = ${draftId} and status = 'pending' returning id`;
      if (!moved.length) throw new Conflict();
      const [f] = await tx`
        insert into feedback_records (draft_id, company_id, contact_id, draft_job_id, research_run_id, run_id,
          final_subject, final_body, action, reason, note, cosmetic, cosmetic_source, sentence_changes, diff,
          scored_words_raw, scored_words_final, words_changed_share, disagreement_score, original_recipient,
          final_recipient, recipient_change, contact_level, stage, angle, context, edit_checks, lesson_status,
          reviewer_id, reviewer_role, review_opened_at)
        values (${draftId}, ${d.company_id}, ${d.contact_id}, ${d.job_id}, ${d.research_run_id}, ${d.last_run_id},
          ${reject ? null : s.subject}, ${reject ? null : s.body}, ${cap.action}, ${needsWhy ? s.reason! : null},
          ${needsWhy ? s.note!.trim() : null}, ${cosmeticChip}, ${cosmeticChip ? "reviewer" : null},
          ${tx.json(cap.sentenceChanges)}, ${tx.json(cap.diff ?? {})}, ${cap.scoredWordsRaw}, ${cap.scoredWordsFinal},
          ${cap.share}, ${cap.score}, ${tx.json(original)}, ${tx.json(final)}, ${cap.recipientChange},
          ${context.contact_level}, ${d.stage}, ${d.angle}, ${tx.json(context)}, ${tx.json(editChecksRecord)},
          ${lessonStatus}, ${who.id}, ${who.role}, ${openedAt})
        returning id`;
      await tx`
        insert into email_variants (draft_id, feedback_id, prompt_version, model, angle, signal_id, hook_type,
          value_point_id, proof_point_id, stage, contact_level, lessons_used, redraft_of, edited)
        values (${draftId}, ${f.id}, ${d.prompt_version}, ${d.model}, ${d.angle}, ${context.signal_id}, ${d.personalisation},
          ${d.value_point_id}, ${d.proof_point_id}, ${d.stage}, ${context.contact_level}, ${tx.json([])},
          ${d.replaces_draft_id ?? null}, ${cap.action === "edited"})`;
      let row: { id: string; message_id: string } | null = null;
      if (!reject && sender && inbox) {
        [row] = await tx<{ id: string; message_id: string }[]>`
          insert into email_sends (draft_id, feedback_id, intended_recipient, intended_name, sent_to, from_address,
            reply_to, message_id, subject, body)
          values (${draftId}, ${f.id}, ${final.email}, ${final.name}, ${inbox}, ${sender.address}, ${sender.replyTo},
            ${messageIdFor(crypto.randomUUID(), sender)}, ${s.subject}, ${s.body})
          returning id, message_id`;
      }
      await tx`update contacts set outreach_status = ${reject ? "rejected" : "sending"} where id = ${d.contact_id}`;
      return [f.id as string, row];
    });
  } catch (e) {
    if (e instanceof Conflict) {
      const by = await reviewedBy(sql, draftId);
      return { ok: false, status: 409, error: by ? `Already reviewed by ${by}.` : "This draft was already reviewed." } satisfies Fail;
    }
    throw e;     // nothing was recorded, so nothing is sent (no record, no send)
  }

  if (lessonStatus === "pending") await deps.dispatchLesson(feedbackId);
  const delivery = sendRow ? await deliver(deps, draftId) : null;
  return { ok: true as const, status, feedbackId, score: cap.score, action: cap.action, delivery };
}

// ── delivery ────────────────────────────────────────────────────────────────

/** Sends the claimed row (state 'sending') through the guard. Marks it sent, or failed with the reason. */
async function deliver(deps: Deps, draftId: string): Promise<{ state: "sent" | "failed"; error: string | null }> {
  const { sql, env } = deps;
  const [row] = await sql`select * from email_sends where draft_id = ${draftId} and state = 'sending'`;
  if (!row) return { state: "failed", error: "Nothing to send." };
  try {
    const inbox = await testInbox(sql, env);          // re-read at send time, and re-checked by the guard
    const sender = senderFrom(env, deps.fixed.senderLine);
    if (!sender || !deps.mailer) throw new SendBlocked("The sending mailbox isn't set up yet.");
    const msg = compose({ sender, toName: row.intended_name, inbox: inbox.address ?? "", subject: row.subject,
      body: row.body, messageId: row.message_id });
    const sent = await guardedSend(deps.mailer, msg, { inbox: inbox.address, allowlist: allowlistOf(env), enabled: sendingEnabled(env) });
    await sql`update email_sends set state = 'sent', sent_at = now(), updated_at = now(), error = null, sent_to = ${inbox.address},
              provider_response = ${sent.response.slice(0, 300)} where id = ${row.id}`;
    await sql`update contacts set outreach_status = 'sent' where id = (select contact_id from drafts where id = ${draftId})`;
    return { state: "sent", error: null };
  } catch (e) {
    const error = e instanceof SendBlocked ? e.message : `The email couldn't be sent (${(e as Error).name ?? "error"}).`;
    await sql.begin(async (tx) => {
      await tx`update email_sends set state = 'failed', error = ${error}, updated_at = now() where id = ${row.id}`;
      await tx`update drafts set status = 'send_failed' where id = ${draftId}`;
      await tx`update contacts set outreach_status = 'send_failed' where id = (select contact_id from drafts where id = ${draftId})`;
    });
    return { state: "failed", error };
  }
}

/** Retry after a failure, with the same text and Message-ID. A send stuck for 10 minutes can be retried by the team. */
export async function retrySend(deps: Deps, draftId: string, who: Reviewer) {
  const blocked = await sendBlocker(deps);
  if (blocked) return { ok: false, status: 409, error: blocked } satisfies Fail;
  const claimed = await deps.sql.begin(async (tx) => {
    const [r] = await tx`
      update email_sends set state = 'sending', attempts = attempts + 1, updated_at = now()
      where draft_id = ${draftId} and (state = 'failed' or (${who.role === "team"} and state = 'sending'
                                       and updated_at < now() - ${STUCK}::interval))
      returning feedback_id`;
    if (!r) return false;
    await tx`update drafts d set status = case f.action when 'edited' then 'sent_edited' else 'sent_approved' end
             from feedback_records f where f.id = ${r.feedback_id} and d.id = ${draftId}`;
    return true;
  });
  if (!claimed) return { ok: false, status: 409, error: "This email isn't waiting for a retry." } satisfies Fail;
  return { ok: true as const, delivery: await deliver(deps, draftId) };
}

// ── team settings: the test inbox (D60) ────────────────────────────────────

export async function changeTestInbox(deps: Deps, who: Reviewer, address: string) {
  const a = address.trim().toLowerCase();
  if (!isAllowed(a, allowlistOf(deps.env))) {
    return { ok: false, status: 400, error: "Not an approved test address. Ask someone with deploy access to add it." } satisfies Fail;
  }
  const old = (await testInbox(deps.sql, deps.env)).address;
  await deps.sql.begin(async (tx) => {
    await tx`insert into app_settings (key, value, updated_by) values ('test_inbox', ${a}, ${who.email})
             on conflict (key) do update set value = excluded.value, updated_by = excluded.updated_by, updated_at = now()`;
    await tx`insert into test_inbox_changes (old_address, new_address, changed_by) values (${old}, ${a}, ${who.email})`;
  });
  await deps.alert("Test inbox changed", [`${old ?? "(none)"} → ${a}`, `by ${who.email}`]);
  return { ok: true as const, address: a };
}

export async function sendTestEmail(deps: Deps, who: Reviewer) {
  const blocked = await sendBlocker(deps);
  if (blocked) return { ok: false, status: 409, error: blocked } satisfies Fail;
  const inbox = (await testInbox(deps.sql, deps.env)).address!;
  const sender = senderFrom(deps.env, deps.fixed.senderLine)!;
  const messageId = messageIdFor(crypto.randomUUID(), sender);
  const msg = compose({ sender, toName: "", inbox, subject: "Delivery check", messageId,
    body: "This is a one-line delivery check from the lead dashboard's sending setup." });
  try {
    await guardedSend(deps.mailer!, msg, { inbox, allowlist: allowlistOf(deps.env), enabled: sendingEnabled(deps.env) });
    await deps.sql`insert into test_inbox_checks (address, sent_by, ok, message_id) values (${inbox}, ${who.email}, true, ${messageId})`;
    return { ok: true as const, address: inbox };
  } catch (e) {
    const error = e instanceof SendBlocked ? e.message : `The check email couldn't be sent (${(e as Error).name}).`;
    await deps.sql`insert into test_inbox_checks (address, sent_by, ok, error) values (${inbox}, ${who.email}, false, ${error})`;
    return { ok: false, status: 502, error } satisfies Fail;
  }
}
