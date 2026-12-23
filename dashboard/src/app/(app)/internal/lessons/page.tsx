import Link from "next/link";
import { requireTeam } from "@/lib/auth";
import { sql } from "@/lib/db";
import { phase3Ready } from "@/lib/schema";
import { words } from "@/lib/draft-labels";
import { Badge, Card, ComingOnline, CardHeader, Empty, Stat, Td, Th, fmtDate } from "@/components/ui";
import { EditLabel, LessonEditor } from "./controls";

// Team only. Every reviewed draft, its lesson (correctable), and the DP5 labels: is this edit a real signal?
export default async function LessonsPage() {
  await requireTeam();
  if (!(await phase3Ready())) return <ComingOnline title="Lessons">This page fills in once the Phase 3 database update is applied.</ComingOnline>;
  const [[s], rows] = await Promise.all([
    sql`
      select count(*)::int as reviewed,
             count(*) filter (where action = 'approved' and recipient_change = 'none')::int as untouched,
             count(*) filter (where action = 'edited')::int as edited, count(*) filter (where action = 'rejected')::int as rejected,
             count(*) filter (where cosmetic)::int as cosmetic, count(*) filter (where recipient_change <> 'none')::int as recipient,
             round(avg(disagreement_score), 1) as score,
             percentile_cont(0.5) within group (order by extract(epoch from review_submitted_at - review_opened_at)) as median_s,
             count(*) filter (where lesson is not null)::int as lessons,
             count(*) filter (where lesson is not null and lesson_source = 'inferred')::int as accepted,
             count(*) filter (where lesson_status = 'flagged')::int as flagged,
             (select count(*)::int from edit_labels) as labelled,
             (select count(*)::int from edit_labels e join feedback_records f on f.id = e.feedback_id
               where (e.label = 'noise') = f.cosmetic) as agree,
             (select count(*)::int from edit_labels where labels_correct is not null) as label_checks,
             (select count(*)::int from edit_labels where labels_correct) as labels_right
      from feedback_records`,
    sql`
      select f.*, d.company_id, c.name as company, l.label, l.labels_correct
      from feedback_records f join drafts d on d.id = f.draft_id join companies c on c.id = f.company_id
      left join edit_labels l on l.feedback_id = f.id order by f.review_submitted_at desc limit 200`,
  ]);
  const pct = (a: number, b: number) => (b ? `${Math.round((a / b) * 100)}%` : "—");
  return (
    <div className="space-y-6">
      <div className="grid gap-3 md:grid-cols-5">
        <Stat label="Reviewed" value={s.reviewed} hint={`${s.untouched} untouched · ${s.edited} edited · ${s.rejected} rejected`} />
        <Stat label="Average disagreement" value={s.score ?? "—"} hint={`untouched approvals ${pct(s.untouched, s.reviewed)}`} />
        <Stat label="Median review time" value={s.median_s == null ? "—" : `${Math.round(s.median_s)} s`} hint="opened → submitted" />
        <Stat label="Recipient changed" value={pct(s.recipient, s.reviewed)} hint="how often Hunter's contact was wrong" />
        <Stat label="Lessons accepted as written" value={pct(s.accepted, s.lessons)} hint={`${s.flagged} flagged for the team`} />
      </div>
      <div className="grid gap-3 md:grid-cols-3">
        <Stat label="DP5: edits labelled" value={s.labelled} hint="label 30–50 to measure the cosmetic rule" />
        <Stat label="DP5: cosmetic rule agrees" value={pct(s.agree, s.labelled)} hint={`${s.cosmetic} marked cosmetic`} />
        <Stat label="DP5: change labels right" value={pct(s.labels_right, s.label_checks)} />
      </div>
      <Card>
        <CardHeader title="Reviewed drafts and their lessons" sub="Lessons are written by Gemini from the reviewer's reason and note. Cosmetic edits get none and are never retrieved." />
        {rows.length === 0 ? <Empty>No reviewed drafts yet.</Empty> : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="border-b border-line bg-canvas">
                <tr><Th>Draft</Th><Th>Review</Th><Th>Why</Th><Th>Changed</Th><Th className="w-80">Lesson</Th><Th>Signal or noise?</Th></tr>
              </thead>
              <tbody className="divide-y divide-line align-top">
                {rows.map((r) => (
                  <tr key={r.id}>
                    <Td><Link href={`/companies/${r.company_id}/drafts/${r.draft_id}`} className="text-brand underline">{r.company}</Link>
                      <div className="text-xs text-muted">{words(r.contact_level)} · {words(r.stage)} · {words(r.angle)}</div></Td>
                    <Td className="whitespace-nowrap"><Badge tone={r.action === "rejected" ? "red" : r.action === "edited" ? "amber" : "green"}>{r.action}</Badge>
                      <div className="text-xs text-muted">{r.reviewer_role} · {fmtDate(r.review_submitted_at, true)}</div></Td>
                    <Td>{r.reason ? <b>{words(r.reason)}</b> : "—"}<div className="text-xs">{r.note}</div>
                      {r.recipient_change !== "none" ? <Badge tone="amber">{words(r.recipient_change)}</Badge> : null}</Td>
                    <Td className="whitespace-nowrap">{Number(r.disagreement_score)}%
                      <div className="text-xs text-muted">{(r.change_labels as string[]).map(words).join(", ")}</div>
                      {r.cosmetic ? <Badge>cosmetic ({r.cosmetic_source})</Badge> : null}
                      {r.gemini_cosmetic != null ? <div className="text-xs text-muted">Gemini: {r.gemini_cosmetic ? "cosmetic" : "meaningful"}</div> : null}</Td>
                    <Td>
                      {r.lesson ? <p>{r.lesson}</p> : <p className="text-muted">{r.lesson_status === "flagged" ? `Flagged: ${r.lesson_flag}` : r.lesson_status === "pending" ? "Being written…" : r.lesson_status === "failed" ? `Failed: ${r.lesson_flag}` : "No lesson"}</p>}
                      {r.lesson_edited_by ? <p className="text-xs text-muted">corrected by {r.lesson_edited_by}</p> : null}
                      {r.action !== "approved" && !r.cosmetic ? <LessonEditor id={r.id} lesson={r.lesson} /> : null}
                    </Td>
                    <Td>{r.action === "edited" ? <EditLabel id={r.id} label={r.label} labelsCorrect={r.labels_correct} /> : null}</Td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
