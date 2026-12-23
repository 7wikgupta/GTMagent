import { apiViewer } from "@/lib/auth";
import { phase3Ready } from "@/lib/schema";
import { sql } from "@/lib/db";

// Team only (DP5): label a reviewed edit as a meaningful signal or noise, and whether its change labels are right.
export async function POST(req: Request) {
  const a = await apiViewer(true);
  if ("deny" in a) return a.deny;
  if (!(await phase3Ready())) return Response.json({ error: "Review and sending are coming online soon." }, { status: 503 });
  const b = await req.json().catch(() => null);
  if (!/^[0-9a-f-]{36}$/.test(b?.feedbackId ?? "") || !["meaningful", "noise"].includes(b?.label)
      || !(b.labelsCorrect === null || typeof b.labelsCorrect === "boolean")) {
    return Response.json({ error: "Bad request." }, { status: 400 });
  }
  await sql`insert into edit_labels (feedback_id, label, labels_correct, labelled_by)
            values (${b.feedbackId}, ${b.label}, ${b.labelsCorrect}, ${a.viewer.email})
            on conflict (feedback_id) do update set label = excluded.label, labels_correct = excluded.labels_correct,
              labelled_by = excluded.labelled_by, labelled_at = now()`;
  return Response.json({ ok: true });
}
