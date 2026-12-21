import Link from "next/link";
import { notFound } from "next/navigation";
import { requireViewer } from "@/lib/auth";
import { sql } from "@/lib/db";
import { words, type DraftSentence, type SignalRow } from "@/lib/draft-labels";
import { Badge, fmtDate } from "@/components/ui";
import { DraftView } from "./draft-view";

const UUID = /^[0-9a-f-]{36}$/;

export default async function DraftPage({ params }: { params: Promise<{ id: string; draftId: string }> }) {
  const viewer = await requireViewer();
  const { id, draftId } = await params;
  if (!UUID.test(id) || !UUID.test(draftId)) notFound();
  // Only the signal list is read from the trace here: prompts and dropped facts are team only.
  const [d] = await sql`
    select d.*, k.first_name, k.last_name, k.position, k.email, c.name as company, t.decision->'signals' as signals
    from drafts d join contacts k on k.id = d.contact_id join companies c on c.id = d.company_id
    left join draft_traces t on t.draft_id = d.id where d.id = ${draftId} and d.company_id = ${id}`;
  if (!d) notFound();
  const sentences = await sql<DraftSentence[]>`
    select position, text, role, sources, why from draft_sentences where draft_id = ${draftId} order by position`;
  const name = [d.first_name, d.last_name].filter(Boolean).join(" ");
  return (
    <div className="space-y-5">
      <Link href={`/companies/${id}`} className="text-sm text-brand">← {d.company}</Link>
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-2xl font-semibold">Draft to {name}</h1>
        <Badge tone="amber">Pending review</Badge>
        {d.personalisation === "evidence_only" ? <Badge>Evidence only</Badge> : null}
        <span className="text-sm text-muted">{d.position ?? "—"}, {d.company} · drafted {fmtDate(d.created_at, true)}</span>
        {viewer.role === "team" ? (
          <Link href={`/internal/traces/${d.id}`} className="ml-auto text-sm font-medium text-brand">Full trace (team) →</Link>
        ) : null}
      </div>
      <DraftView
        to={`${name} <${d.email}>`} subject={d.subject} body={d.body} wordCount={d.word_count}
        sentences={[...sentences]} signals={(d.signals ?? []) as SignalRow[]}
        angle={words(d.angle)} framing={[words(d.stage), d.contact_level ? words(d.contact_level) : null].filter(Boolean).join(" · ")}
      />
    </div>
  );
}
