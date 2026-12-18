import "server-only";
import { sql } from "./db";

export async function fetcherSummary() {
  const rows = await sql<{ fetcher: string; pages: number; success: number; avg_ms: number; avg_chars: number; footer: number; credits: number }[]>`
    with x as (
      select 'betterfetch' as fetcher, bf as f from fetch_comparisons
      union all select 'ours', ours from fetch_comparisons)
    select fetcher, count(*)::int as pages,
           round(avg(case when (f->>'ok')::boolean then 1 else 0 end) * 100)::int as success,
           round(avg(nullif(f->>'ms','')::numeric))::int as avg_ms,
           round(avg(case when (f->>'ok')::boolean then (f->>'chars')::numeric end))::int as avg_chars,
           round(avg(case when (f->>'ok')::boolean then case when (f->>'footer_present')::boolean then 1 else 0 end end) * 100)::int as footer,
           coalesce(sum((f->>'credits')::int), 0)::int as credits
    from x group by fetcher order by fetcher`;
  return rows;
}

/** Agreement per Evidence Map question and on final status, per run (= over time). */
export async function agreementByRun() {
  const perQ = await sql<{ run_id: string; run_date: string; question: string; total: number; agree: number }[]>`
    select fc.run_id, to_char(r.run_date,'YYYY-MM-DD') as run_date, q.key as question,
           count(*)::int as total, sum(case when (q.value->>'agree')::boolean then 1 else 0 end)::int as agree
    from fetch_comparisons fc join runs r on r.id = fc.run_id, jsonb_each(fc.questions) q
    group by fc.run_id, r.run_date, q.key order by r.run_date desc`;
  const status = await sql<{ run_id: string; run_date: string; total: number; agree: number }[]>`
    select cc.run_id, to_char(r.run_date,'YYYY-MM-DD') as run_date, count(*)::int as total,
           sum(case when cc.agree then 1 else 0 end)::int as agree
    from company_comparisons cc join runs r on r.id = cc.run_id group by cc.run_id, r.run_date order by r.run_date desc`;
  return { perQ, status };
}

export type Disagreement = {
  id: string;
  url: string;
  company: string;
  run_date: string;
  bf: Record<string, unknown>;
  ours: Record<string, unknown>;
  questions: Record<string, { betterfetch: Side; ours: Side; agree: boolean }>;
  labels: Record<string, string>;
  bf_raw_path: string | null;
  ours_raw_path: string | null;
};
export type Side = { answer: Record<string, unknown>; quotes: Record<string, string | null>; rule: string };

export async function disagreements(limit = 100) {
  return sql<Disagreement[]>`
    select fc.id, fc.url, c.name as company, to_char(r.run_date,'YYYY-MM-DD') as run_date, fc.bf, fc.ours, fc.questions,
           fc.bf_raw_path, fc.ours_raw_path,
           coalesce((select jsonb_object_agg(l.question_id, l.verdict) from comparison_labels l where l.comparison_id = fc.id), '{}') as labels
    from fetch_comparisons fc join companies c on c.id = fc.company_id join runs r on r.id = fc.run_id
    where fc.disagreement order by fc.created_at desc limit ${limit}`;
}

/** Accuracy on reviewed disagreements, from the ground-truth labels. */
export async function labelAccuracy() {
  const [r] = await sql<{ total: number; bf: number; ours: number; both_wrong: number }[]>`
    select count(*)::int as total,
           sum(case when verdict = 'betterfetch' then 1 else 0 end)::int as bf,
           sum(case when verdict = 'ours' then 1 else 0 end)::int as ours,
           sum(case when verdict = 'both_wrong' then 1 else 0 end)::int as both_wrong
    from comparison_labels`;
  return r;
}
