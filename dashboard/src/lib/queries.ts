import "server-only";
import { sql } from "./db";

export type CompanyRow = {
  id: string;
  name: string;
  domain: string;
  status: string;
  contact_status: string;
  rank: number | null;
  flags: string[];
  status_reason: string | null;
  status_set_by: string;
  funding_stage: string | null;
  funding_amount: string | null;
  source_url: string | null;
  last_run_id: string | null;
  run_date: string | null;
  contact_name: string | null;
  contact_position: string | null;
  contact_email: string | null;
  contact_confidence: number | null;
  contact_match: string | null;
};

export async function listCompanies(f: { status?: string; date?: string }) {
  const statusCond =
    f.status === "contact_pending"
      ? sql`c.status = 'qualified' and c.contact_status = 'pending'`
      : f.status
        ? sql`c.status = ${f.status}`
        : sql`true`;
  const dateCond = f.date ? sql`r.run_date = ${f.date}` : sql`true`;
  return sql<CompanyRow[]>`
    select c.id, c.name, c.domain, c.status, c.contact_status, c.rank, c.flags, c.status_reason, c.status_set_by,
           c.funding_stage, c.funding_amount, c.source_url, c.last_run_id, to_char(r.run_date, 'YYYY-MM-DD') as run_date,
           nullif(trim(coalesce(ct.first_name,'') || ' ' || coalesce(ct.last_name,'')), '') as contact_name,
           ct.position as contact_position, ct.email as contact_email, ct.confidence as contact_confidence,
           ct.match_type as contact_match
    from companies c
    left join runs r on r.id = c.last_run_id
    left join lateral (select * from contacts x where x.company_id = c.id order by x.found_at desc limit 1) ct on true
    where ${statusCond} and ${dateCond}
    order by r.run_date desc nulls last,
             case c.status when 'qualified' then 0 when 'flagged' then 1 when 'waiting_for_credits' then 2
                           when 'queued' then 3 else 4 end,
             c.rank nulls last, c.name
    limit 500`;
}

export async function statusCounts() {
  const rows = await sql<{ s: string; n: number }[]>`
    select case when status = 'qualified' and contact_status = 'pending' then 'contact_pending' else status end as s,
           count(*)::int as n
    from companies group by 1`;
  return Object.fromEntries(rows.map((r) => [r.s, r.n])) as Record<string, number>;
}

export async function runDates() {
  const rows = await sql<{ d: string }[]>`
    select distinct to_char(run_date, 'YYYY-MM-DD') as d from runs order by d desc limit 60`;
  return rows.map((r) => r.d);
}

export type EvidenceItem = {
  company_id: string;
  question_id: string;
  question: string;
  result: string;
  note: string | null;
  outcome: string | null;
  facts: { field: string; value: unknown; quote: string | null; source_url: string | null; provenance: string }[];
};
export type PageFetch = { company_id: string; url: string; label: string; for_questions: string[]; ok: boolean; error_detail: string | null };

/** Evidence trail for each company's latest assessment. */
export async function evidenceFor(companyIds: string[]) {
  if (!companyIds.length) return { evidence: [] as EvidenceItem[], pages: [] as PageFetch[] };
  const evidence = await sql<EvidenceItem[]>`
    select e.company_id, e.question_id, e.question, e.result, e.note, e.outcome,
           coalesce(json_agg(json_build_object('field', f.field, 'value', f.value, 'quote', f.quote,
                    'source_url', f.source_url, 'provenance', f.provenance)) filter (where f.id is not null), '[]') as facts
    from evidence e
    join companies c on c.id = e.company_id and c.last_run_id = e.run_id
    left join evidence_facts f on f.evidence_id = e.id
    where e.company_id in ${sql(companyIds)}
    group by e.id order by e.created_at`;
  const pages = await sql<PageFetch[]>`
    select p.company_id, p.url, p.label, p.for_questions, p.ok, p.error_detail
    from page_fetches p join companies c on c.id = p.company_id and c.last_run_id = p.run_id
    where p.company_id in ${sql(companyIds)} order by p.created_at`;
  return { evidence, pages };
}
