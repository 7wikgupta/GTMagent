import { apiViewer } from "@/lib/auth";
import { draftJob } from "@/lib/drafts";

export async function GET(_req: Request, { params }: { params: Promise<{ id: string }> }) {
  const a = await apiViewer();
  if ("deny" in a) return a.deny;
  const { id } = await params;
  const job = /^[0-9a-f-]{36}$/.test(id) ? await draftJob(id, a.viewer.role === "team") : null;
  return job ? Response.json(job) : Response.json({ error: "Not found" }, { status: 404 });
}
