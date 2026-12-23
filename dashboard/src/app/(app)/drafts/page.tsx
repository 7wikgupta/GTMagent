import Link from "next/link";
import { requireViewer } from "@/lib/auth";
import { sql } from "@/lib/db";
import { DRAFT_STATUS } from "@/lib/draft-labels";
import { Badge, Card, CardHeader, Empty, Td, Th, cx } from "@/components/ui";

const FILTERS = {
  pending: { label: "Pending", statuses: ["pending"] },
  sent: { label: "Sent", statuses: ["sent_approved", "sent_edited"] },
  failed: { label: "Send failed", statuses: ["send_failed"] },
  rejected: { label: "Rejected", statuses: ["rejected"] },
} as const;
type Filter = keyof typeof FILTERS;

function age(d: Date) {
  const h = Math.floor((Date.now() - new Date(d).getTime()) / 3_600_000);
  return h < 1 ? "under an hour" : h < 24 ? `${h} h` : `${Math.floor(h / 24)} d`;
}

export default async function DraftsPage({ searchParams }: { searchParams: Promise<{ f?: string }> }) {
  await requireViewer();
  const counts = Object.fromEntries((await sql`select status, count(*)::int as n from drafts group by status`)
    .map((r) => [r.status, r.n as number]));
  const n = (f: Filter) => FILTERS[f].statuses.reduce((s, x) => s + (counts[x] ?? 0), 0);
  // Empty filters are hidden (D22); pending is the default when it has anything.
  const shown = (Object.keys(FILTERS) as Filter[]).filter((f) => n(f) > 0);
  const { f } = await searchParams;
  const active: Filter = f && f in FILTERS && n(f as Filter) > 0 ? (f as Filter) : shown[0] ?? "pending";
  const rows = await sql`
    select d.id, d.company_id, d.subject, d.status, d.created_at, to_jsonb(d) ->> 'replaces_draft_id' as replaces_draft_id, c.name as company,
           k.first_name, k.last_name, k.position
    from drafts d join companies c on c.id = d.company_id join contacts k on k.id = d.contact_id
    where d.status in ${sql([...FILTERS[active].statuses])} order by d.created_at ${active === "pending" ? sql`asc` : sql`desc`}`;
  return (
    <Card>
      <CardHeader title="Drafts to review" sub="Approve, edit or reject each draft. In test mode every email goes to the test inbox." />
      {shown.length > 1 ? (
        <div className="flex flex-wrap gap-2 border-b border-line px-5 py-3 text-sm">
          {shown.map((k) => (
            <Link key={k} href={`/drafts?f=${k}`} className={cx("rounded-full border px-3 py-1", k === active ? "border-brand bg-brand-soft font-medium" : "border-line hover:bg-canvas")}>
              {FILTERS[k].label} · {n(k)}
            </Link>
          ))}
        </div>
      ) : null}
      {rows.length === 0 ? (
        <Empty>No drafts yet. Draft an email from a qualified company&apos;s page.</Empty>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead className="border-b border-line bg-canvas">
              <tr><Th>Company</Th><Th>Contact</Th><Th>Subject</Th><Th>Age</Th><Th>Status</Th></tr>
            </thead>
            <tbody className="divide-y divide-line">
              {rows.map((r) => {
                const st = DRAFT_STATUS[r.status] ?? DRAFT_STATUS.pending;
                return (
                  <tr key={r.id} className="hover:bg-canvas">
                    <Td className="font-medium">{r.company}</Td>
                    <Td>{[r.first_name, r.last_name].filter(Boolean).join(" ")}<div className="text-xs text-muted">{r.position ?? "—"}</div></Td>
                    <Td><Link href={`/companies/${r.company_id}/drafts/${r.id}`} className="text-brand underline">{r.subject}</Link>
                      {r.replaces_draft_id ? <span className="ml-2"><Badge tone="brand">Redraft</Badge></span> : null}</Td>
                    <Td className="whitespace-nowrap">{age(r.created_at)}</Td>
                    <Td><Badge tone={st.tone}>{st.label}</Badge></Td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
