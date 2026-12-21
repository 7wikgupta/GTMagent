import Link from "next/link";
import { requireTeam } from "@/lib/auth";
import { sql } from "@/lib/db";
import { words } from "@/lib/draft-labels";
import { Badge, Card, CardHeader, Empty, fmtDate, Td, Th } from "@/components/ui";

export default async function Traces() {
  await requireTeam();
  const rows = await sql`
    select j.id, j.state, j.created_at, j.error_detail, c.name as company, d.angle, d.personalisation, t.job_id is not null as traced
    from draft_jobs j join companies c on c.id = j.company_id
    left join drafts d on d.job_id = j.id left join draft_traces t on t.job_id = j.id
    order by j.created_at desc limit 100`;
  return (
    <Card>
      <CardHeader title="Draft traces" sub="Team only. How each draft was made, including failed attempts." />
      {rows.length ? (
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead><tr><Th>Company</Th><Th>Started</Th><Th>Result</Th><Th>Angle</Th><Th>Opener</Th><Th /></tr></thead>
            <tbody className="divide-y divide-line">
              {rows.map((r) => (
                <tr key={r.id}>
                  <Td className="font-medium">{r.company}</Td>
                  <Td>{fmtDate(r.created_at, true)}</Td>
                  <Td>
                    <Badge tone={r.state === "pending" ? "green" : r.state === "draft_failed" ? "red" : "blue"}>
                      {r.state === "pending" ? "Draft saved" : words(r.state)}
                    </Badge>
                    {r.error_detail ? <div className="mt-1 max-w-md text-xs text-muted">{r.error_detail}</div> : null}
                  </Td>
                  <Td>{words(r.angle)}</Td>
                  <Td>{words(r.personalisation)}</Td>
                  <Td>{r.traced ? <Link className="text-brand underline" href={`/internal/traces/${r.id}`}>Open trace</Link> : null}</Td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <Empty>No drafts yet.</Empty>}
    </Card>
  );
}
