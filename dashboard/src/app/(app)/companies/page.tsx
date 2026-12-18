import Link from "next/link";
import { requireViewer } from "@/lib/auth";
import { evidenceFor, listCompanies, runDates, statusCounts } from "@/lib/queries";
import { displayStatus, STATUS } from "@/lib/status";
import { Badge, Card, CardHeader, Empty, Td, Th, cx } from "@/components/ui";
import { EvidenceTrail } from "@/components/evidence-trail";

const FILTER_ORDER = ["qualified", "contact_pending", "flagged", "dropped", "waiting_for_credits", "queued"];

export default async function CompaniesPage({ searchParams }: { searchParams: Promise<{ status?: string; date?: string }> }) {
  await requireViewer();
  const sp = await searchParams;
  const status = sp.status && FILTER_ORDER.includes(sp.status) ? sp.status : undefined;
  const date = sp.date && /^\d{4}-\d{2}-\d{2}$/.test(sp.date) ? sp.date : undefined;
  const [rows, counts, dates] = await Promise.all([listCompanies({ status, date }), statusCounts(), runDates()]);
  const { evidence, pages } = await evidenceFor(rows.map((r) => r.id));

  const qs = (p: Record<string, string | undefined>) => {
    const u = new URLSearchParams();
    for (const [k, v] of Object.entries({ status, date, ...p })) if (v) u.set(k, v);
    const s = u.toString();
    return s ? `?${s}` : "";
  };
  // D22: only show a filter when at least one company has that status.
  const filters = FILTER_ORDER.filter((s) => (counts[s] ?? 0) > 0);

  return (
    <Card>
      <CardHeader
        title="Companies"
        sub="Every shortlisted company with its status and the evidence behind it."
        right={
          <form className="flex items-center gap-2 text-sm" action="/companies">
            {status ? <input type="hidden" name="status" value={status} /> : null}
            <label htmlFor="date" className="text-muted">Run date</label>
            <select id="date" name="date" defaultValue={date ?? ""} className="rounded-md border border-line px-2 py-1">
              <option value="">All dates</option>
              {dates.map((d) => (
                <option key={d} value={d}>{d}</option>
              ))}
            </select>
            <button className="rounded-md border border-line px-2 py-1">Apply</button>
          </form>
        }
      />
      <div className="flex flex-wrap gap-2 border-b border-line px-5 py-3">
        <Link href={`/companies${qs({ status: undefined })}`} className={cx("rounded-full px-3 py-1 text-sm", !status ? "bg-brand text-white" : "bg-canvas")}>
          All
        </Link>
        {filters.map((s) => (
          <Link key={s} href={`/companies${qs({ status: s })}`} className={cx("rounded-full px-3 py-1 text-sm", status === s ? "bg-brand text-white" : "bg-canvas")}>
            {STATUS[s].label} <span className="opacity-70">({counts[s]})</span>
          </Link>
        ))}
      </div>
      {rows.length === 0 ? (
        <Empty>No companies match these filters yet.</Empty>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead className="border-b border-line bg-canvas">
              <tr>
                <Th>Run date</Th>
                <Th>Company</Th>
                <Th>Status</Th>
                <Th>Rank</Th>
                <Th>Point of contact</Th>
                <Th>Evidence</Th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {rows.map((c) => {
                const ds = displayStatus(c.status, c.contact_status);
                const st = STATUS[ds] ?? { label: ds, tone: "grey" as const };
                return (
                  <tr key={c.id}>
                    <Td className="whitespace-nowrap text-muted">{c.run_date ?? "—"}</Td>
                    <Td>
                      <Link href={`/companies/${c.id}`} className="font-medium hover:text-brand">{c.name}</Link>
                      <div className="text-xs text-muted">
                        <a href={`https://${c.domain}`} target="_blank" rel="noreferrer" className="hover:underline">{c.domain}</a>
                        {c.funding_stage ? ` · ${c.funding_stage.replace("_", " ")}` : ""}
                      </div>
                    </Td>
                    <Td>
                      <Badge tone={st.tone}>{st.label}</Badge>
                      {c.status_set_by === "user" ? <div className="mt-1 text-xs text-muted">set by a reviewer</div> : null}
                      {c.status === "qualified" && c.rank === 2 ? <div className="mt-1 text-xs text-amber-800">with flags</div> : null}
                    </Td>
                    <Td>{c.rank ?? "—"}</Td>
                    <Td className="max-w-[18rem]"><ContactCell c={c} /></Td>
                    <Td className="w-[28rem]">
                      <details>
                        <summary className="cursor-pointer text-sm text-brand">Show evidence</summary>
                        <div className="mt-2">
                          <EvidenceTrail evidence={evidence.filter((e) => e.company_id === c.id)} pages={pages.filter((p) => p.company_id === c.id)} />
                        </div>
                      </details>
                    </Td>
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

function ContactCell({ c }: { c: Awaited<ReturnType<typeof listCompanies>>[number] }) {
  if (c.contact_email) {
    return (
      <div className="text-sm">
        <div className="font-medium">{c.contact_name ?? "—"}</div>
        <div className="text-muted">{c.contact_position ?? "—"}</div>
        <div className="truncate">{c.contact_email}</div>
        <div className="text-xs text-muted">
          Confidence {c.contact_confidence ?? "—"}%{c.contact_match === "fallback" ? " · fallback match" : ""}
        </div>
      </div>
    );
  }
  if (c.status === "flagged") {
    return <p className="text-sm text-muted">No contact yet: looked up when the flag is cleared. Outreach can&apos;t be sent until then.</p>;
  }
  if (c.contact_status === "pending") return <p className="text-sm text-muted">Contact lookup pending: retried on the next run.</p>;
  if (c.contact_status === "not_found") return <p className="text-sm text-muted">No contact found.</p>;
  return <span className="text-sm text-muted">—</span>;
}
