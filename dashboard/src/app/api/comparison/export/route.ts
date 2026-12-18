import { sql } from "@/lib/db";
import { comparisonAccess } from "../guard";

const esc = (v: unknown) => {
  const s = v == null ? "" : typeof v === "object" ? JSON.stringify(v) : String(v);
  return /[",\n]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s;
};

export async function GET() {
  const a = await comparisonAccess();
  if ("deny" in a) return a.deny;
  const rows = await sql`
    select to_char(r.run_date,'YYYY-MM-DD') as run_date, c.name as company, c.domain, fc.url, q.key as question,
           fc.bf->>'ok' as bf_ok, fc.bf->>'error' as bf_error, fc.bf->>'ms' as bf_ms, fc.bf->>'chars' as bf_chars,
           fc.bf->>'footer_present' as bf_footer, fc.bf->>'links' as bf_links, fc.bf->>'credits' as bf_credits,
           fc.ours->>'ok' as ours_ok, fc.ours->>'error' as ours_error, fc.ours->>'ms' as ours_ms, fc.ours->>'chars' as ours_chars,
           fc.ours->>'footer_present' as ours_footer, fc.ours->>'links' as ours_links,
           q.value->'betterfetch'->>'rule' as bf_rule, q.value->'betterfetch'->'answer' as bf_answer, q.value->'betterfetch'->'quotes' as bf_quotes,
           q.value->'ours'->>'rule' as ours_rule, q.value->'ours'->'answer' as ours_answer, q.value->'ours'->'quotes' as ours_quotes,
           q.value->>'agree' as agree, fc.disagreement, cc.bf_status, cc.ours_status, l.verdict as label
    from fetch_comparisons fc
    join runs r on r.id = fc.run_id join companies c on c.id = fc.company_id
    cross join lateral jsonb_each(fc.questions) q
    left join company_comparisons cc on cc.run_id = fc.run_id and cc.company_id = fc.company_id
    left join comparison_labels l on l.comparison_id = fc.id and l.question_id = q.key
    order by r.run_date desc, c.name, fc.url, q.key`;
  const cols = rows.columns.map((c) => c.name);
  const csv = [cols.join(","), ...rows.map((r) => cols.map((c) => esc(r[c])).join(","))].join("\n");
  return new Response(csv, {
    headers: {
      "Content-Type": "text/csv; charset=utf-8",
      "Content-Disposition": `attachment; filename="fetcher-comparison-${new Date().toISOString().slice(0, 10)}.csv"`,
    },
  });
}
