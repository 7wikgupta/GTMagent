import { notFound } from "next/navigation";
import Link from "next/link";
import { requireViewer } from "@/lib/auth";
import { sql } from "@/lib/db";
import { evidenceFor } from "@/lib/queries";
import { displayStatus, STATUS } from "@/lib/status";
import { Badge, Card, CardHeader, fmtDate } from "@/components/ui";
import { EvidenceTrail } from "@/components/evidence-trail";
import { contactDraftStates, draftReadiness } from "@/lib/drafts";
import { ContactDraft } from "./contact-draft";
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
  const drafting = await contactDraftStates(contacts.map((k) => k.id as string), viewer.role === "team");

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
          <div className="md:col-span-2 scroll-mt-6" id="evidence">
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
        <CardHeader
          title="Contacts and outreach"
          sub="Drafts are written on request, from this company's evidence and the last 30 days of research. Nothing is sent."
        />
        {contacts.length ? (
          <ul className="divide-y divide-line">
            {contacts.map((k) => (
              <li key={k.id} className="flex flex-wrap items-start gap-4 p-5">
                <div className="min-w-60 flex-1 text-sm">
                  <div className="text-base font-semibold">{[k.first_name, k.last_name].filter(Boolean).join(" ") || "—"}</div>
                  <div>{k.position ?? "—"} · {k.email}</div>
                  <div className="text-xs text-muted">
                    Hunter confidence {k.confidence ?? "—"}% · {k.match_type === "fallback" ? "fallback match (no role in the POC list found)" : k.matched_tier}
                  </div>
                </div>
                <ContactDraft
                  contactId={k.id}
                  companyId={id}
                  initial={drafting[k.id] ?? null}
                  notReady={draftReadiness(viewer.role)}
                  allowed={c.status === "qualified"}
                />
              </li>
            ))}
          </ul>
        ) : (
          <p className="p-5 text-sm text-muted">
            {c.status === "flagged" ? "No contact yet: looked up when the flag is cleared."
              : c.contact_status === "pending" ? "Contact lookup pending: retried on the next run."
              : c.contact_status === "not_found" ? "No contact found."
              : "No contact (only qualified companies get a lookup)."}
          </p>
        )}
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
