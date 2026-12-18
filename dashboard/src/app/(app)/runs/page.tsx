import { requireViewer } from "@/lib/auth";
import { sql } from "@/lib/db";
import { RUN_STATE } from "@/lib/status";
import { Badge, Card, CardHeader, Empty, Td, Th, fmtDate } from "@/components/ui";

type RunRow = {
  id: string;
  run_date: string;
  status: string;
  found: number;
  qualified: number;
  flagged: number;
  dropped: number;
  waiting: number;
};

const PLACEHOLDER: Omit<RunRow, "id"> = {
  run_date: "2026-01-01", status: "completed", found: 0, qualified: 0, flagged: 0, dropped: 0, waiting: 0,
};

export default async function RunsPage() {
  const viewer = await requireViewer();
  const fullHistory = viewer.role === "team" || viewer.plan === "paid";
  const [latest] = await sql<RunRow[]>`
    select id, to_char(run_date,'YYYY-MM-DD') as run_date, status, found, qualified, flagged, dropped, waiting
    from runs where status <> 'running' order by started_at desc limit 1`;
  // D20: free-plan clients never receive older runs' real data. We send only
  // how many there are and render placeholder rows behind a blur.
  let older: RunRow[] = [];
  let olderCount = 0;
  if (fullHistory) {
    older = await sql<RunRow[]>`
      select id, to_char(run_date,'YYYY-MM-DD') as run_date, status, found, qualified, flagged, dropped, waiting
      from runs where status <> 'running' order by started_at desc offset 1 limit 200`;
  } else {
    const [{ n }] = await sql<{ n: number }[]>`select greatest(count(*)::int - 1, 0) as n from runs where status <> 'running'`;
    olderCount = Math.min(n, 8);
  }
  const contact = process.env.UPGRADE_CONTACT_URL ?? "mailto:sales@example.com?subject=Upgrade%20lead%20discovery";
  const label = (s: string) => (viewer.role === "team" ? RUN_STATE[s]?.label : RUN_STATE[s]?.client) ?? s;

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader title="Latest run" />
        {!latest ? (
          <Empty>No runs yet.</Empty>
        ) : (
          <div className="grid grid-cols-2 gap-3 p-5 md:grid-cols-6">
            <div className="col-span-2">
              <div className="text-xs uppercase tracking-wide text-muted">Date</div>
              <div className="mt-1 text-xl font-semibold">{fmtDate(latest.run_date)}</div>
              <div className="mt-1"><Badge tone={RUN_STATE[latest.status]?.tone}>{label(latest.status)}</Badge></div>
            </div>
            {(["found", "qualified", "flagged", "dropped"] as const).map((k) => (
              <div key={k}>
                <div className="text-xs uppercase tracking-wide text-muted">{k}</div>
                <div className="mt-1 text-xl font-semibold">{latest[k]}</div>
              </div>
            ))}
          </div>
        )}
      </Card>
      <Card>
        <CardHeader title="Earlier runs" />
        {fullHistory ? (
          older.length ? <RunTable rows={older} label={label} /> : <Empty>No earlier runs.</Empty>
        ) : olderCount === 0 ? (
          <Empty>No earlier runs yet.</Empty>
        ) : (
          <div className="relative">
            <div className="locked-blur" aria-hidden>
              <RunTable rows={Array.from({ length: olderCount }, (_, i) => ({ ...PLACEHOLDER, id: `p${i}` }))} label={() => "Completed"} />
            </div>
            <div className="absolute inset-0 flex items-center justify-center">
              <div className="rounded-xl border border-line bg-white px-6 py-5 text-center shadow-lg">
                <p className="font-medium">See every run</p>
                <p className="mt-1 text-sm text-muted">Your plan includes the latest run. Contact us to upgrade.</p>
                <a href={contact} className="mt-3 inline-block rounded-lg bg-brand px-3 py-1.5 text-sm font-medium text-white">Contact us to upgrade</a>
              </div>
            </div>
          </div>
        )}
      </Card>
    </div>
  );
}

function RunTable({ rows, label }: { rows: RunRow[]; label: (s: string) => string }) {
  return (
    <table className="w-full">
      <thead className="border-b border-line bg-canvas">
        <tr><Th>Date</Th><Th>Result</Th><Th>Found</Th><Th>Qualified</Th><Th>Flagged</Th><Th>Dropped</Th></tr>
      </thead>
      <tbody className="divide-y divide-line">
        {rows.map((r) => (
          <tr key={r.id}>
            <Td>{fmtDate(r.run_date)}</Td>
            <Td><Badge tone={RUN_STATE[r.status]?.tone}>{label(r.status)}</Badge></Td>
            <Td>{r.found}</Td><Td>{r.qualified}</Td><Td>{r.flagged}</Td><Td>{r.dropped}</Td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
