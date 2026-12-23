import { apiViewer } from "@/lib/auth";
import { draftJob, fallbackIfStuck } from "@/lib/drafts";

export async function GET(_req: Request, { params }: { params: Promise<{ id: string }> }) {
  const a = await apiViewer();
  if ("deny" in a) return a.deny;
  const { id } = await params;
  if (!/^[0-9a-f-]{36}$/.test(id)) return Response.json({ error: "Not found" }, { status: 404 });
  await fallbackIfStuck(id).catch((e) => console.error("draft_fallback_failed", (e as Error).name));
  const job = await draftJob(id, a.viewer.role === "team");
  return job ? Response.json(job) : Response.json({ error: "Not found" }, { status: 404 });
}
