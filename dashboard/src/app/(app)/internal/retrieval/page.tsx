import Link from "next/link";
import { requireTeam } from "@/lib/auth";
import { sql } from "@/lib/db";
import { phase3Ready } from "@/lib/schema";
import { words } from "@/lib/draft-labels";
import { Badge, Card, ComingOnline, CardHeader, Empty, Td, Th, fmtDate } from "@/components/ui";
import { Judge, RunAgain } from "./controls";

type Cand = { feedback_id: string; semantic_rank: number | null; text_rank: number | null; similarity: number; text_score: number;
  fused: number; boosts: string[]; reviewer_role: string; angle: string; stage: string; lesson: string; dropped: string | null };

// Team only (DP4): which past lessons retrieval would give a draft, and why (both ranks). Not used in drafting yet (D75).
export default async function RetrievalPage({ searchParams }: { searchParams: Promise<{ draft?: string }> }) {
  await requireTeam();
  if (!(await phase3Ready())) return <ComingOnline title="Retrieval">This page fills in once the Phase 3 database update is applied.</ComingOnline>;
  const { draft } = await searchParams;
  const [drafts, weeks] = await Promise.all([
    sql`select d.id, d.subject, c.name as company, d.created_at, (select count(*)::int from retrieval_logs r where r.draft_id = d.id) as logs
        from drafts d join companies c on c.id = d.company_id order by d.created_at desc limit 50`,
    sql`select date_trunc('week', j.judged_at)::date as week, count(*)::int as judged, count(*) filter (where j.relevant)::int as relevant
        from retrieval_judgments j group by 1 order by 1 desc limit 12`,
  ]);
  const id = draft && /^[0-9a-f-]{36}$/.test(draft) ? draft : drafts[0]?.id;
  const [log] = id ? await sql`select * from retrieval_logs where draft_id = ${id} order by created_at desc limit 1` : [];
  const judged = log ? Object.fromEntries((await sql`select feedback_id, relevant from retrieval_judgments where retrieval_log_id = ${log.id}`)
    .map((j) => [j.feedback_id, j.relevant as boolean])) : {};
  const results = (log?.results ?? []) as Cand[];
  const cands = (log?.candidates ?? []) as Cand[];
  return (
    <div className="space-y-6">
      <Card>
        <CardHeader title="Retrieval precision by week" sub="Share of retrieved lessons the team judged relevant (DP4)." />
        {weeks.length ? (
          <table className="w-full text-sm"><thead className="border-b border-line bg-canvas"><tr><Th>Week of</Th><Th>Judged</Th><Th>Relevant</Th><Th>Precision</Th></tr></thead>
            <tbody className="divide-y divide-line">{weeks.map((w) => <tr key={String(w.week)}><Td>{fmtDate(w.week)}</Td><Td>{w.judged}</Td><Td>{w.relevant}</Td><Td>{Math.round((w.relevant / w.judged) * 100)}%</Td></tr>)}</tbody></table>
        ) : <Empty>No judgments yet. Mark the lessons below relevant or not.</Empty>}
      </Card>
      <Card>
        <CardHeader title="What retrieval returns for a draft" sub="Hard filter: same contact level, edited or rejected, last 90 days, has a lesson, not cosmetic. Client lessons first." right={id ? <RunAgain draftId={id} /> : null} />
        <div className="flex flex-wrap gap-2 border-b border-line px-5 py-3 text-sm">
          {drafts.map((d) => (
            <Link key={d.id} href={`/internal/retrieval?draft=${d.id}`} className={`rounded-full border px-3 py-1 ${d.id === id ? "border-brand bg-brand-soft font-medium" : "border-line"}`}>
              {d.company}: {d.subject} {d.logs ? "" : "(no run yet)"}
            </Link>
          ))}
        </div>
        {!log ? <Empty>No retrieval has run for this draft. New drafts run it automatically; use “Run retrieval again” for older ones.</Empty> : (
          <div className="space-y-4 p-5 text-sm">
            <p className="text-muted">Ran {fmtDate(log.created_at, true)} ({log.trigger}) · level <b>{words(log.params.contact_level)}</b> · k {log.params.k} · min similarity {log.params.min_similarity} · RRF {log.params.rrf_k} · {cands.length} candidates</p>
            {results.length ? (
              <table className="w-full"><thead className="border-b border-line bg-canvas"><tr><Th>Lesson</Th><Th>Meaning rank</Th><Th>Words rank</Th><Th>Similarity</Th><Th>Fused</Th><Th>Relevant?</Th></tr></thead>
                <tbody className="divide-y divide-line align-top">{results.map((r) => (
                  <tr key={r.feedback_id}><Td>{r.lesson}<div className="text-xs text-muted">{r.reviewer_role} · {words(r.angle)} · {words(r.stage)} {r.boosts.length ? `· boosted: ${r.boosts.join(", ")}` : ""}</div></Td>
                    <Td>{r.semantic_rank ?? "—"}</Td><Td>{r.text_rank ?? "—"}</Td><Td>{r.similarity}</Td><Td>{r.fused}</Td>
                    <Td><Judge logId={log.id} feedbackId={r.feedback_id} relevant={judged[r.feedback_id] ?? null} /></Td></tr>))}
                </tbody></table>
            ) : <p>No lessons returned.</p>}
            {cands.length > results.length ? (
              <details><summary className="cursor-pointer text-brand">All {cands.length} candidates</summary>
                <ul className="mt-2 space-y-1">{cands.map((c) => <li key={c.feedback_id}>{c.lesson} <span className="text-muted">· ranks {c.semantic_rank ?? "—"}/{c.text_rank ?? "—"} · sim {c.similarity} · fused {c.fused}</span> {c.dropped ? <Badge>{c.dropped}</Badge> : null}</li>)}</ul>
              </details>
            ) : null}
          </div>
        )}
      </Card>
    </div>
  );
}
