import cfg from "@/generated/config.json";
import { apiViewer } from "@/lib/auth";
import { phase3Ready } from "@/lib/schema";
import { sql } from "@/lib/db";
import { checkEdit, loadDraft } from "@/lib/review/service.ts";

// Live checks while editing. The same function runs again, server-side, when the reviewer sends (D72).
export async function POST(req: Request, { params }: { params: Promise<{ id: string }> }) {
  const a = await apiViewer();
  if ("deny" in a) return a.deny;
  if (!(await phase3Ready())) return Response.json({ error: "Review and sending are coming online soon." }, { status: 503 });
  const { id } = await params;
  if (!/^[0-9a-f-]{36}$/.test(id)) return Response.json({ error: "Draft not found." }, { status: 404 });
  const b = await req.json().catch(() => null);
  if (!b || typeof b.subject !== "string" || typeof b.body !== "string" || typeof b.recipient !== "object") {
    return Response.json({ error: "Bad request." }, { status: 400 });
  }
  const d = await loadDraft(sql, id);
  if (!d) return Response.json({ error: "Draft not found." }, { status: 404 });
  const r = { name: String(b.recipient.name ?? ""), role: b.recipient.role ? String(b.recipient.role) : null, email: String(b.recipient.email ?? "") };
  return Response.json(checkEdit(d, { subject: b.subject.slice(0, 500), body: b.body.slice(0, 10_000), recipient: r }, cfg.review));
}
