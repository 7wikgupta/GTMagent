import { notFound } from "next/navigation";
import Link from "next/link";
import { requireViewer } from "@/lib/auth";
import { sql } from "@/lib/db";
import { evidenceFor } from "@/lib/queries";
import { displayStatus, STATUS } from "@/lib/status";
import { Badge, Card, CardHeader, fmtDate } from "@/components/ui";
import { EvidenceTrail } from "@/components/evidence-trail";
import { StatusForm } from "./status-form";

export default async function CompanyDetail({ params }: { params: Promise<{ id: string }> }) {
  const viewer = await requireViewer();
  const { id } = await params;
  if (!/^[0-9a-f-]{36}$/.test(id)) notFound();
  const [c] = await sql`select c.*, to_char(r.run_date,'YYYY-MM-DD') as run_date from companies c
                        left join runs r on r.id = c.last_run_id where c.id = ${id}`;
  if (!c) notFound();
  const [contacts, events, changes, trail] = await Promise.all([
    sql`select * from contacts where company_id = ${id} order by found_at desc`,
    sql`select * from funding_events where company_id = ${id} order by coalesce(published_at, created_at) desc`,
    sql`select * from status_changes where company_id = ${id} order by created_at desc limit 50`,
    evidenceFor([id]),
  ]);
  const ds = displayStatus(c.status, c.contact_status);
  const st = STATUS[ds] ?? { label: ds, tone: "grey" as const };
  const contact = contacts[0];

  return (
    <div className="space-y-6">
      <Link href="/companies" className="text-sm text-brand">← Companies</Link>
      <Card>
        <CardHeader
          title={<span className="flex items-center gap-3">{c.name} <Badge tone={st.tone}>{st.label}</Badge></span>}
          sub={<a href={`https://${c.domain}`} target="_blank" rel="noreferrer" className="underline">{c.domain}</a>}
          right={<div className="text-right text-sm text-muted">Last assessed {c.run_date ?? "—"}<br />Rank {c.rank ?? "—"}</div>}
        />
        <div className="grid gap-6 p-5 md:grid-cols-3">
          <div className="md:col-span-2">
            <h3 className="mb-2 text-sm font-semibold">Why this status</h3>
            {c.status_reason ? <p className="mb-3 text-sm">{c.status_reason}</p> : null}
            {(c.flags as string[]).length ? (
              <ul className="mb-3 list-disc pl-5 text-sm text-amber-900">
                {(c.flags as string[]).map((f, i) => <li key={i}>{f}</li>)}
              </ul>
            ) : null}
            <EvidenceTrail evidence={trail.evidence} pages={trail.pages} />
          </div>
          <div className="space-y-6">
            <section>
              <h3 className="mb-2 text-sm font-semibold">Point of contact</h3>
              {contact ? (
                <div className="rounded-lg border border-line p-3 text-sm">
                  <div className="font-medium">{[contact.first_name, contact.last_name].filter(Boolean).join(" ") || "—"}</div>
                  <div className="text-muted">{contact.position ?? "—"}</div>
                  <div>{contact.email}</div>
                  <div className="text-xs text-muted">
                    Hunter confidence {contact.confidence ?? "—"}% · {contact.match_type === "fallback" ? "fallback match (no role in the POC list found)" : contact.matched_tier}
                  </div>
                </div>
              ) : c.status === "flagged" ? (
                <p className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
                  No contact yet: looked up when the flag is cleared. Outreach can&apos;t be sent to this company until then.
                </p>
              ) : c.contact_status === "pending" ? (
                <p className="text-sm text-muted">Contact lookup pending: retried on the next run.</p>
              ) : c.contact_status === "not_found" ? (
                <p className="text-sm text-muted">No contact found.</p>
              ) : (
                <p className="text-sm text-muted">No contact (only qualified companies get a lookup).</p>
              )}
            </section>
            <section>
              <h3 className="mb-2 text-sm font-semibold">Change status</h3>
              <StatusForm id={id} current={c.status} />
              <p className="mt-2 text-xs text-muted">Signed in as {viewer.email}. Every change is logged.</p>
            </section>
            <section>
              <h3 className="mb-2 text-sm font-semibold">Funding news</h3>
              <ul className="space-y-2 text-sm">
                {events.map((e) => (
                  <li key={e.id}>
                    <a href={e.article_url} target="_blank" rel="noreferrer" className="text-brand underline">{e.article_title}</a>
                    <div className="text-xs text-muted">{e.source} · {fmtDate(e.published_at)} · {e.round?.replace("_", " ") ?? "stage not stated"}</div>
                  </li>
                ))}
              </ul>
            </section>
          </div>
        </div>
      </Card>
      <Card>
        <CardHeader title="Status history" />
        <ul className="divide-y divide-line">
          {changes.length === 0 ? <li className="px-5 py-4 text-sm text-muted">No changes yet.</li> : null}
          {changes.map((h) => (
            <li key={h.id} className="px-5 py-3 text-sm">
              <span className="font-medium">{STATUS[h.from_status]?.label ?? h.from_status ?? "—"} → {STATUS[h.to_status]?.label ?? h.to_status}</span>
              <span className="text-muted"> · {h.changed_by} · {fmtDate(h.created_at, true)}</span>
              {h.note ? <div className="text-muted">{h.note}</div> : null}
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}
