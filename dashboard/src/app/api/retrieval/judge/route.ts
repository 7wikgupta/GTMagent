import { apiViewer } from "@/lib/auth";
import { phase3Ready } from "@/lib/schema";
import { sql } from "@/lib/db";

// Team only (DP4): mark a retrieved lesson relevant or not for the draft it was retrieved for.
export async function POST(req: Request) {
  const a = await apiViewer(true);
  if ("deny" in a) return a.deny;
  if (!(await phase3Ready())) return Response.json({ error: "Review and sending are coming online soon." }, { status: 503 });
  const b = await req.json().catch(() => null);
  const uuid = /^[0-9a-f-]{36}$/;
  if (!uuid.test(b?.logId ?? "") || !uuid.test(b?.feedbackId ?? "") || typeof b?.relevant !== "boolean") {
    return Response.json({ error: "Bad request." }, { status: 400 });
  }
  const [ok] = await sql`select 1 from retrieval_logs where id = ${b.logId} and results @> ${sql.json([{ feedback_id: b.feedbackId }])}`;
  if (!ok) return Response.json({ error: "That lesson wasn't retrieved here." }, { status: 404 });
  await sql`insert into retrieval_judgments (retrieval_log_id, feedback_id, relevant, judged_by)
            values (${b.logId}, ${b.feedbackId}, ${b.relevant}, ${a.viewer.email})
            on conflict (retrieval_log_id, feedback_id) do update set relevant = excluded.relevant,
              judged_by = excluded.judged_by, judged_at = now()`;
  return Response.json({ ok: true });
}
