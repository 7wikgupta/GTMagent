import { apiViewer } from "@/lib/auth";
import { phase3Ready } from "@/lib/schema";
import { sql } from "@/lib/db";
import { dispatchWorkflow } from "@/lib/ops";

// Team only: correct a lesson. The feedback job then re-embeds it (no new Gemini lesson is written).
export async function POST(req: Request, { params }: { params: Promise<{ id: string }> }) {
  const a = await apiViewer(true);
  if ("deny" in a) return a.deny;
  if (!(await phase3Ready())) return Response.json({ error: "Review and sending are coming online soon." }, { status: 503 });
  const { id } = await params;
  const b = await req.json().catch(() => null);
  const lesson = typeof b?.lesson === "string" ? b.lesson.replace(/\s+/g, " ").trim() : "";
  if (!/^[0-9a-f-]{36}$/.test(id) || !lesson || lesson.split(" ").length > 40) {
    return Response.json({ error: "A lesson is one sentence, up to 40 words." }, { status: 400 });
  }
  const [r] = await sql`
    update feedback_records set lesson = ${lesson}, lesson_source = 'team', lesson_edited_by = ${a.viewer.email},
      lesson_flag = null, lesson_status = 'pending', embedding = null, search_text = null
    where id = ${id} and action in ('edited', 'rejected') and not cosmetic returning id`;
  if (!r) return Response.json({ error: "Not found, or this record takes no lesson." }, { status: 404 });
  await dispatchWorkflow(process.env.GITHUB_FEEDBACK_WORKFLOW_FILE ?? "feedback.yml", { feedback_id: id }, "Lesson re-embed");
  return Response.json({ ok: true });
}
