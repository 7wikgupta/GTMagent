import { sql } from "@/lib/db";
import { comparisonAccess } from "../guard";

export async function POST(req: Request) {
  const a = await comparisonAccess();
  if ("deny" in a) return a.deny;
  const b = await req.json().catch(() => ({}));
  if (!/^[0-9a-f-]{36}$/.test(b.comparisonId ?? "") || typeof b.questionId !== "string" ||
      !["betterfetch", "ours", "both_wrong"].includes(b.verdict)) {
    return Response.json({ error: "Bad request" }, { status: 400 });
  }
  await sql`insert into comparison_labels (comparison_id, question_id, verdict, labeled_by)
            values (${b.comparisonId}, ${b.questionId.slice(0, 64)}, ${b.verdict}, ${a.viewer.email})
            on conflict (comparison_id, question_id) do update set verdict = excluded.verdict,
              labeled_by = excluded.labeled_by, created_at = now()`;
  return Response.json({ ok: true });
}
