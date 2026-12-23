import Link from "next/link";
import { notFound } from "next/navigation";
import { requireViewer } from "@/lib/auth";
import { sql } from "@/lib/db";
import cfg from "@/generated/config.json";
import { DRAFT_STATUS, words, type DraftSentence, type SignalRow } from "@/lib/draft-labels";
import { sendBlocker } from "@/lib/review/service.ts";
import { reviewDeps } from "@/lib/review/deps.ts";
import { phase3Ready } from "@/lib/schema";
import { Badge, fmtDate } from "@/components/ui";
import { DraftReview } from "./draft-review";

const UUID = /^[0-9a-f-]{36}$/;

export default async function DraftPage({ params }: { params: Promise<{ id: string; draftId: string }> }) {
  const viewer = await requireViewer();
  const { id, draftId } = await params;
  if (!UUID.test(id) || !UUID.test(draftId)) notFound();
  const team = viewer.role === "team";
  // Only the signal list is read from the trace here: prompts and dropped facts are team only.
  const [d] = await sql`
    select d.*, k.first_name, k.last_name, k.position, k.email, c.name as company, t.decision->'signals' as signals,
           (select count(*)::int from drafts x where x.contact_id = d.contact_id) as drafts_so_far
    from drafts d join contacts k on k.id = d.contact_id join companies c on c.id = d.company_id
    left join draft_traces t on t.draft_id = d.id where d.id = ${draftId} and d.company_id = ${id}`;
  if (!d) notFound();
  const sentences = await sql<DraftSentence[]>`
    select position, text, role, sources, why from draft_sentences where draft_id = ${draftId} order by position`;
  const ready = await phase3Ready();     // review and sending arrive with migration 003
  const [f] = !ready ? [] : await sql`
    select f.*, coalesce(u.name, u.email) as reviewer, s.state as send_state, s.error as send_error, s.sent_at, s.attempts
    from feedback_records f join users u on u.id = f.reviewer_id left join email_sends s on s.draft_id = f.draft_id
    where f.draft_id = ${draftId}`;
  const pending = d.status === "pending";
  if (pending && ready) {
    await sql`insert into review_opens (draft_id, user_id) values (${draftId}, ${viewer.id}) on conflict do nothing`;
  }
  const blocked = !pending ? null : ready ? await sendBlocker(reviewDeps()) : "Review and sending are coming online soon.";
  const name = [d.first_name, d.last_name].filter(Boolean).join(" ");
  const status = DRAFT_STATUS[d.status] ?? DRAFT_STATUS.pending;
  const companyHref = `/companies/${id}`;
  return (
    <div className="space-y-5">
      <Link href={companyHref} className="text-sm text-brand">← {d.company}</Link>
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-2xl font-semibold">Draft to {name}</h1>
        <Badge tone={status.tone}>{status.label}</Badge>
        {d.personalisation === "evidence_only" ? <Badge>Evidence only</Badge> : null}
        {d.replaces_draft_id ? <Badge tone="brand">Redraft</Badge> : null}
        <span className="text-sm text-muted">
          {d.position ?? "—"}, <Link href={`${companyHref}#evidence`} className="text-brand underline">{d.company}</Link> · drafted {fmtDate(d.created_at, true)}
        </span>
        {team ? <Link href={`/internal/traces/${d.id}`} className="ml-auto text-sm font-medium text-brand">Full trace (team) →</Link> : null}
      </div>
      <DraftReview
        view={{
          to: `${name} <${d.email}>`, subject: d.subject, body: d.body, wordCount: d.word_count, sentences: [...sentences],
          signals: (d.signals ?? []) as SignalRow[], angle: words(d.angle),
          framing: [words(d.stage), d.contact_level ? words(d.contact_level) : null].filter(Boolean).join(" · "),
        }}
        panel={{
          draftId, subject: d.subject, body: d.body, companyName: d.company, companyHref: `${companyHref}#evidence`,
          original: { name, role: d.position ?? null, email: d.email },
          // Clients see a neutral line; the team sees what's missing.
          blocked: blocked && !team && ready ? "Sending isn't available right now. Please try again later." : blocked,
        }}
        reviewed={f ? {
          status: d.status, action: f.action, reason: f.reason, note: f.note, score: Number(f.disagreement_score),
          reviewer: f.reviewer, reviewerRole: f.reviewer_role, submittedAt: new Date(f.review_submitted_at).toISOString(),
          recipientChange: f.recipient_change, finalRecipient: f.final_recipient, finalSubject: f.final_subject,
          finalBody: f.final_body, diff: f.diff ?? {}, lesson: team ? f.lesson : null, lessonStatus: f.lesson_status, team,
          send: f.send_state ? { state: f.send_state, error: f.send_error, sentAt: f.sent_at ? new Date(f.sent_at).toISOString() : null, attempts: f.attempts } : null,
          canRedraft: d.status === "rejected" && d.drafts_so_far < cfg.maxDraftsPerContact, contactId: d.contact_id, companyHref,
        } : null}
      />
    </div>
  );
}
