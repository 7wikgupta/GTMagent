import { apiViewer } from "@/lib/auth";
import { sql } from "@/lib/db";
import { domainSearch, HunterQuotaExhausted, pickContact } from "@/lib/hunter";
import { SETTABLE } from "@/lib/status";

/**
 * D19 + D11: a person changes a company's status (audited). Clearing a flag or
 * otherwise moving a company to qualified triggers the Hunter contact lookup
 * right away; if Hunter has no credits the contact is marked pending and the
 * next pipeline run retries it.
 */
export async function POST(req: Request, { params }: { params: Promise<{ id: string }> }) {
  const a = await apiViewer();
  if ("deny" in a) return a.deny;
  const { viewer } = a;
  const { id } = await params;
  if (!/^[0-9a-f-]{36}$/.test(id)) return Response.json({ error: "Bad id" }, { status: 400 });

  const body = await req.json().catch(() => null);
  const to = body?.to as string;
  const note = typeof body?.note === "string" ? body.note.slice(0, 1000).trim() || null : null;
  if (!(SETTABLE as readonly string[]).includes(to)) {
    return Response.json({ error: "Status must be qualified, flagged or dropped" }, { status: 400 });
  }

  const result = await sql.begin(async (tx) => {
    const [c] = await tx`select id, domain, status, rank, contact_status from companies where id = ${id} for update`;
    if (!c) return { error: "Company not found", code: 404 };
    if (c.status === to) return { error: "Company already has that status", code: 400 };
    const rank = to === "qualified" ? (c.rank ?? 1) : to === "flagged" ? (c.rank ?? 3) : null;
    await tx`update companies set status = ${to}, rank = ${rank}, status_set_by = 'user', status_updated_at = now(),
               status_reason = ${note ?? `Set to ${to} by ${viewer.email}`} where id = ${id}`;
    await tx`insert into status_changes (company_id, from_status, to_status, changed_by, user_id, note)
             values (${id}, ${c.status}, ${to}, ${viewer.email}, ${viewer.id}, ${note})`;
    return { from: c.status as string, domain: c.domain as string, contactStatus: c.contact_status as string };
  });
  if ("error" in result) return Response.json({ error: result.error }, { status: result.code });

  let message = `Status changed to ${to}.`;
  if (to === "qualified" && result.contactStatus !== "found") {
    message += " " + (await lookupContact(id, result.domain));
  }
  return Response.json({ ok: true, message });
}

async function lookupContact(id: string, domain: string): Promise<string> {
  try {
    const emails = await domainSearch(domain);
    const c = pickContact(emails);
    if (!c) {
      await sql`update companies set contact_status = 'not_found' where id = ${id}`;
      return "No contact found for this company.";
    }
    await sql`insert into contacts (company_id, first_name, last_name, position, email, confidence, seniority,
                                    department, match_type, matched_tier)
              values (${id}, ${c.first_name}, ${c.last_name}, ${c.position}, ${c.email}, ${c.confidence},
                      ${c.seniority}, ${c.department}, ${c.match_type}, ${c.matched_tier})
              on conflict (company_id, email) do update set position = excluded.position,
                confidence = excluded.confidence, found_at = now()`;
    await sql`update companies set contact_status = 'found' where id = ${id}`;
    return `Contact found: ${[c.first_name, c.last_name].filter(Boolean).join(" ") || c.email}.`;
  } catch (e) {
    await sql`update companies set contact_status = 'pending' where id = ${id}`;
    if (e instanceof HunterQuotaExhausted) return "Contact lookup is pending: it will be retried on the next run.";
    console.error("hunter_lookup_failed", e);
    return "Contact lookup is pending: it will be retried on the next run.";
  }
}
